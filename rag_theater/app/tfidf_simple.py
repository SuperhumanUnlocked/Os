# D:\ai\rag_theater\app\tfidf_simple.py
from __future__ import annotations
from pathlib import Path
from typing import List, Tuple, Dict, Optional
import json
import math
import re
from collections import Counter

# rudimentäres Tokenizing inkl. deutscher Umlaute/Ziffern
_token_re = re.compile(r"[A-Za-zÄÖÜäöüß0-9]+")

def _tokenize(text: str) -> List[str]:
    return _token_re.findall(text.lower())

class SimpleTfidfRanker:
    """
    Minimal TF-IDF mit Kosinus-Ähnlichkeit.
    Pure-Python, keine externen Dependencies. Gut genug für ein paar tausend Chunks.
    Optional: min_score, um Treffer mit zu kleinem Score zu filtern.
    """
    def __init__(self, catalog_path: Path, min_score: Optional[float] = None):
        self.catalog_path = Path(catalog_path)
        self.min_score = min_score
        self.paths: List[str] = []
        self.docs: List[str] = []
        self.doc_tf: List[Counter] = []         # per-doc term frequencies
        self.df: Dict[str, int] = {}            # document frequency
        self.idf: Dict[str, float] = {}         # inverse doc frequency
        self.doc_norm: List[float] = []         # L2-Norm des tf-idf Vektors

    def _load_catalog(self) -> List[str]:
        if not self.catalog_path.exists():
            return []
        try:
            return json.loads(self.catalog_path.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _read_text(self, p: str) -> str:
        try:
            return Path(p).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return ""

    def build(self) -> None:
        # Katalog laden
        self.paths = self._load_catalog()
        self.docs = [self._read_text(p) for p in self.paths]

        # TF/DF aufbauen
        self.doc_tf = []
        self.df.clear()
        for text in self.docs:
            toks = _tokenize(text)
            tf = Counter(toks)
            self.doc_tf.append(tf)
            for t in set(tf.keys()):
                self.df[t] = self.df.get(t, 0) + 1

        # IDF mit add-one smoothing
        N = max(1, len(self.docs))
        self.idf = {}
        for t, df in self.df.items():
            self.idf[t] = math.log((N + 1) / (df + 1)) + 1.0

        # Dokument-Normen vorab berechnen
        self.doc_norm = []
        for tf in self.doc_tf:
            s = 0.0
            for t, f in tf.items():
                w = f * self.idf.get(t, 0.0)
                s += w * w
            self.doc_norm.append(math.sqrt(s) if s > 0 else 1.0)

    def search(self, query: str, top_k: int = 3) -> List[Tuple[str, str, float]]:
        if not self.paths:
            self.build()
        if not self.paths:
            return []

        # Query-Vektor
        q_tf = Counter(_tokenize(query))
        q_weights: Dict[str, float] = {t: f * self.idf.get(t, 0.0) for t, f in q_tf.items()}
        q_norm = math.sqrt(sum(w*w for w in q_weights.values())) or 1.0

        # Kosinus-Ähnlichkeit
        sims: List[Tuple[int, float]] = []
        for i, tf in enumerate(self.doc_tf):
            dot = 0.0
            # sparsches Dot-Produkt über Query-Terme
            for t, qw in q_weights.items():
                if t in tf:
                    dot += qw * (tf[t] * self.idf.get(t, 0.0))
            sim = dot / (q_norm * self.doc_norm[i]) if self.doc_norm[i] else 0.0
            sims.append((i, sim))

        # Sortieren, top_k nehmen
        sims.sort(key=lambda x: x[1], reverse=True)
        if top_k is not None:
            sims = sims[:top_k]

        # Ergebnisse bauen und optional min_score filtern
        res: List[Tuple[str, str, float]] = []
        for idx, score in sims:
            if self.min_score is not None and score < self.min_score:
                continue
            path = self.paths[idx]
            text = self.docs[idx]
            snippet = text[:400]
            res.append((path, snippet, float(score)))
        return res
