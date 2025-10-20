# D:\ai\rag_theater\app\run_pipeline.py
from __future__ import annotations
from pathlib import Path
import json
import argparse

from app.config_utils import pick_model
from app.roles import (
    Payload, SecurityGuard, Collector, Cleaner, Archivist,
    DocumentSlicer, Indexer, Cartographer, ArtCritic, StageDesigner
)
from app.tfidf_simple import SimpleTfidfRanker
from app.answerers import LocalAnswerer

DATA_ROOT = Path(r"D:\ai\rag_theater\data")


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--q", "--question", dest="question",
                   default="indexing retrieval confirms chunk catalog")
    p.add_argument("--model", dest="model_override", default=None,
                   help="Override answerer model, e.g. qwen2.5:7b-instruct")
    return p.parse_args()


def main():
    args = parse_args()

    # Ensemble
    guard = SecurityGuard()
    collector = Collector()
    cleaner = Cleaner()
    archivist = Archivist(DATA_ROOT)
    slicer = DocumentSlicer(DATA_ROOT / "chunks", max_chars=400)
    indexer = Indexer(DATA_ROOT / "chunks")
    carto = Cartographer()
    critic = ArtCritic()
    stage = StageDesigner()

    # Dynamische Modellauswahl für den Answerer (config-first)
    answerer_model = pick_model(
        role="answerer",
        default_prefer=[
            "qwen2.5:7b-instruct",
            "llama3.2-vision:11b",
        ],
    )
    answerer = LocalAnswerer(model=args.model_override or answerer_model)

    # raw/
    raw_dir = DATA_ROOT / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    # Auto-ingest
    sources = sorted([p for p in raw_dir.glob("*") if p.is_file()])
    if sources:
        print(f"\n[INFO] Found {len(sources)} source file(s) in {raw_dir}")
        for s in sources:
            print(f"  - {s.name}")

    ingested_items = 0
    for src in sources:
        p = Payload(meta={"source": str(src)}, data=None)
        p = guard.process(p)
        p = collector.process(p)
        p = cleaner.process(p)
        p = archivist.process(p)
        p = slicer.process(p)
        p = indexer.process(p)
        p = carto.process(p)
        ingested_items += 1

    # Dedup pass (optional)
    try:
        from tools.dedupe_chunks import main as dedupe_main
        print("Dedupe: running normalized duplicate removal")
        dedupe_main()
    except Exception as e:
        print(f"[WARN] Dedupe skipped: {e}")

    # Catalog state
    catalog_path = DATA_ROOT / "chunks" / "catalog.json"
    catalog_size = 0
    if catalog_path.exists():
        try:
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
            catalog_size = len(catalog)
        except Exception:
            catalog = []

    # Retrieval via TF-IDF
    question = args.question
    ranker = SimpleTfidfRanker(catalog_path, min_score=0.05)
    ranker.build()
    candidates = ranker.search(question, top_k=3)
    ranked = critic.rerank(candidates)  # passthrough
    context = stage.build_context(ranked)

    # Local LLM answer
    try:
        final = answerer.answer(context, question)
    except Exception as e:
        final = f"[Answer error: {e}]\n\n(draft)\n{context}"

    # Summary
    print("\n================= SUMMARY =================")
    print(f"Ingested items: {ingested_items}")
    print(f"Catalog chunks: {catalog_size}")

    print("\n================= RESULT =================")
    print(final)


if __name__ == "__main__":
    main()

