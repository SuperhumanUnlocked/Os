# test_ranking.py
from pathlib import Path
from app.tfidf_simple import SimpleTfidfRanker

CATALOG = Path(r"D:\ai\rag_theater\data\chunks\catalog.json")
QUERY = "indexing retrieval confirms chunk catalog"
TOP_K = 5
MIN_SCORE = 0.05  # alles darunter wird rausgefiltert

def main():
    if not CATALOG.exists():
        raise SystemExit(f"[ERROR] catalog.json not found: {CATALOG}")

    ranker = SimpleTfidfRanker(CATALOG, min_score=MIN_SCORE)
    ranker.build()
    results = ranker.search(QUERY, top_k=TOP_K)

    if not results:
        print("[INFO] no results above threshold; try lowering MIN_SCORE")
        return

    print("\n=== RANKED RESULTS ===")
    for i, (path, snippet, score) in enumerate(results, 1):
        print(f"{i:>2}. score={score:.4f} | {path}")
        # Snippet hübsch, einzeilig und nicht zu lang
        snippet_one_line = " ".join(snippet.strip().split())
        if len(snippet_one_line) > 140:
            snippet_one_line = snippet_one_line[:137] + "..."
        print(f"    {snippet_one_line}")

if __name__ == "__main__":
    main()
