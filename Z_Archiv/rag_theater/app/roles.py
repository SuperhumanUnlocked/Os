from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple
import json
import re
import datetime


@dataclass
class Payload:
    """Generic carrier moving through the pipeline."""
    meta: Dict[str, Any]
    data: Any


class SecurityGuard:
    def process(self, p: Payload) -> Payload:
        p.meta.setdefault("security", {"level": "L1", "decision": "allow"})
        print("🛡️  SecurityGuard: allow (stub)")
        return p


class Collector:
    def process(self, p: Payload) -> Payload:
        src = p.meta.get("source")
        if not src:
            raise ValueError("Collector: missing 'source' in meta")
        src_path = Path(src)
        if src_path.exists() and src_path.is_file():
            p.data = src_path.read_text(encoding="utf-8", errors="ignore")
            print(f"📥 Collector: loaded local file '{src_path.name}'")
        else:
            p.data = p.data or f"Demo text from source={src}"
            print("📥 Collector: demo text (stub)")
        return p


class Cleaner:
    def process(self, p: Payload) -> Payload:
        txt = str(p.data or "")

        # 1) Strip common BOMs at start (UTF-8, UTF-16 LE/BE)
        # \ufeff = UTF-8/UTF-16 BOM char; remove any leading BOMs/NULLs/whitespace
        txt = txt.lstrip("\ufeff\ufeff\ufeff\000 \t\r\n")

        # 2) Basic sanity: must have some content
        txt = txt.strip()
        if len(txt) < 10:
            raise ValueError("Cleaner: text too short or unreadable (stub check)")

        # 3) Normalize whitespace
        txt = re.sub(r"\s+", " ", txt)

        p.data = txt
        print("🧹 Cleaner: basic normalization done (BOM-safe)")
        return p


class Archivist:
    def __init__(self, root: Path):
        self.root = root

    @staticmethod
    def _new_item_id() -> str:
        now = datetime.datetime.now()
        # item_YYYYMMDD_HHMMSS_mmm
        return "item_" + now.strftime("%Y%m%d_%H%M%S_") + f"{int(now.microsecond/1000):03d}"

    def process(self, p: Payload) -> Payload:
        self.root.mkdir(parents=True, exist_ok=True)
        item_id = self._new_item_id()
        raw_dir = self.root / "stage"
        raw_dir.mkdir(parents=True, exist_ok=True)
        raw_path = raw_dir / f"{item_id}.txt"
        raw_path.write_text(str(p.data), encoding="utf-8")
        p.meta["item_id"] = item_id
        p.meta["archive_path"] = str(raw_path)
        print(f"🗄️  Archivist: stored raw snapshot at {raw_path}")
        return p


class DocumentSlicer:
    def __init__(self, chunks_dir: Path, max_chars: int = 800):
        self.chunks_dir = chunks_dir
        self.max_chars = max_chars

    def process(self, p: Payload) -> Payload:
        text = str(p.data)
        item_id = p.meta.get("item_id", "item_unknown")
        chunks: List[str] = []
        i = 0
        while i < len(text):
            end = min(i + self.max_chars, len(text))
            chunks.append(text[i:end])
            i = end
        self.chunks_dir.mkdir(parents=True, exist_ok=True)
        out_paths: List[str] = []
        for idx, ch in enumerate(chunks):
            outp = self.chunks_dir / f"chunk_{item_id}_{idx:04d}.txt"
            outp.write_text(ch, encoding="utf-8")
            out_paths.append(str(outp))
        p.meta["chunks"] = out_paths
        print(f"✂️  DocumentSlicer: produced {len(out_paths)} chunk(s) for {item_id}")
        return p


class Indexer:
    """Phase 1: persist a simple catalog of chunk paths on disk for the retriever."""
    def __init__(self, chunks_dir: Path):
        self.chunks_dir = chunks_dir
        self.catalog_path = self.chunks_dir / "catalog.json"

    def process(self, p: Payload) -> Payload:
        existing: List[str] = []
        if self.catalog_path.exists():
            try:
                existing = json.loads(self.catalog_path.read_text(encoding="utf-8"))
            except Exception:
                existing = []
        new_catalog = list(dict.fromkeys(existing + p.meta.get("chunks", [])))  # dedupe, keep order
        self.chunks_dir.mkdir(parents=True, exist_ok=True)
        self.catalog_path.write_text(json.dumps(new_catalog, indent=2), encoding="utf-8")
        p.meta["indexed"] = True
        p.meta["catalog_path"] = str(self.catalog_path)
        print(f"🔎 Indexer: catalog now tracks {len(new_catalog)} chunk(s)")
        return p


class Cartographer:
    def process(self, p: Payload) -> Payload:
        p.meta["vector_index"] = "skipped"
        print("🧭 Cartographer: skipped (stub)")
        return p


class QueryGuide:
    """Very small keyword retriever: counts query term matches per chunk."""
    def __init__(self, catalog_path: Path, max_candidates: int = 3):
        self.catalog_path = catalog_path
        self.max_candidates = max_candidates

    @staticmethod
    def _tokenize(text: str) -> List[str]:
        return re.findall(r"[A-Za-zÄÖÜäöüß0-9]+", text.lower())

    def retrieve(self, question: str) -> List[Tuple[str, str, int]]:
        if not self.catalog_path.exists():
            return []
        try:
            paths: List[str] = json.loads(self.catalog_path.read_text(encoding="utf-8"))
        except Exception:
            paths = []
        q_tokens = set(self._tokenize(question))
        scored: List[Tuple[str, str, int]] = []  # (path, snippet, score)
        for pth in paths:
            try:
                txt = Path(pth).read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            tokens = self._tokenize(txt)
            score = sum(1 for t in tokens if t in q_tokens)
            snippet = txt[:400]
            scored.append((pth, snippet, score))
        scored.sort(key=lambda x: (x[2], x[0]), reverse=True)
        nonzero = [s for s in scored if s[2] > 0]
        top = (nonzero or scored)[: self.max_candidates]
        return top


class ArtCritic:
    def rerank(self, candidates: List[Tuple[str, str, int]]) -> List[Tuple[str, str, int]]:
        return candidates


class StageDesigner:
    def build_context(self, candidates: List[Tuple[str, str, int]]) -> str:
        parts = []
        for path, snippet, score in candidates:
            parts.append(f"[source: {path} | score: {score}]\n{snippet}")
        return "\n\n---\n\n".join(parts)


class Answerer:
    def answer(self, context: str, question: str) -> str:
        return f"(draft) Using context:\n{context}\n\nQ: {question}\nA: [stub-draft]"
