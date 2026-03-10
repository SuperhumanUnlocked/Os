"""
---
Header_Standard: "V1.3"
Title: "Context-Aware Snippet Extractor"
DocType: "Code"
System: "Gepetto"
Component: "Gepetto.CORDIS.Tools.SnippetExtractor"
FilePath: "Gepetto/CORDIS/tools/snippet_extractor.py"
Layer: "Data"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: "Extracts context-aware snippets from markdown/code files for FTS5 indexing with priority scoring, heading sanitization, and budget enforcement."
DocID: "a1f3c8e2d9b4a6f1c3e8d2a9f4b1c7e3"
Visibility: "Visible"
Calls: []
DependsOn: []
---
snippet_extractor.py
WP-2: Context-aware snippet extraction for FTS5 indexing.

Public API:
- extract_snippets(text, file_type, per_snippet_max=350, total_budget=1000) -> list[str]

Extraction priority (highest to lowest):
1. Markdown headings (H1-H3) with following body
2. Code fences with nearby commentary
3. TODO/FIXME/NOTE/WARNING/IMPORTANT markers
4. Simple lists near headings
5. Fallback: sentence-wise sliding window

Includes:
- Sanitization for heading bodies (strip emphasis, collapse whitespace)
- Level diversity guard (max 2 snippets per H-level)
"""

from __future__ import annotations
import re
from typing import List, Dict, Optional

_WEIGHTS = {
    "h1": 1.0,
    "h2": 0.9,
    "h3": 0.8,
    "code": 0.75,
    "marker": 0.7,
    "list": 0.6,
    "para": 0.5,
}

_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+)$", re.MULTILINE)
_CODE_FENCE_RE = re.compile(r"```[\w]*\n(.*?)\n```", re.DOTALL)
_MARKER_RE = re.compile(r"^\s*(?:TODO|FIXME|NOTE|WARNING|IMPORTANT):.*$", re.IGNORECASE | re.MULTILINE)
_LIST_RE = re.compile(r"^[ \t]*[-*+]\s+.+$", re.MULTILINE)
_SENTENCE_RE = re.compile(r"([^.!?]+[.!?])\s+")
_ABBREV = ("e.g.", "i.e.", "etc.", "Dr.", "Mr.", "Mrs.", "Ms.", "Prof.", "vs.", "Fig.", "cf.")

def _sanitize_heading_body(text: str) -> str:
    t = text.strip()
    t = re.sub(r"^(\*\*|__|\*|_)+", "", t)
    t = re.sub(r"(\*\*|__|\*|_)+$", "", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip()

def _truncate_at_word(s: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(s) <= limit:
        return s
    cut = s[:limit]
    sp = cut.rfind(" ")
    return (cut[:sp] + "…") if sp > 0 else cut + "…"

def _protect_abbrev(text: str) -> str:
    protected = text
    for abbr in _ABBREV:
        protected = protected.replace(abbr, abbr.replace(".", "<DOT>"))
    return protected

def _unprotect_abbrev(text: str) -> str:
    return text.replace("<DOT>", ".")

def _split_sentences(paragraph: str) -> List[str]:
    if not paragraph.strip():
        return []
    protected = _protect_abbrev(paragraph)
    sentences: List[str] = []
    last_end = 0
    for m in _SENTENCE_RE.finditer(protected):
        sentences.append(m.group(1))
        last_end = m.end()
    tail = protected[last_end:].strip()
    if tail:
        sentences.append(tail)
    return [_unprotect_abbrev(s).strip() for s in sentences if s.strip()]

def _iter_md_blocks(text: str) -> List[Dict]:
    blocks: List[Dict] = []

    # Headings with following body until next heading
    for m in _HEADING_RE.finditer(text):
        level = len(m.group(1))
        heading_text = m.group(2).strip()
        start = m.end()
        next_h = _HEADING_RE.search(text, start)
        end = next_h.start() if next_h else len(text)
        body_raw = text[start:end].strip()
        full = heading_text if not body_raw else f"{heading_text}\n{body_raw}"
        blocks.append({"type": f"h{level}", "text": full, "level": level, "pos": m.start()})

    # Code fences with up to 2 lines of nearby comment context above
    for m in _CODE_FENCE_RE.finditer(text):
        code = m.group(1).strip()
        pos = m.start()
        before = text[:pos].splitlines()[-3:]
        comment_before = [ln for ln in before if ln.strip().startswith(("#", "//", ";", ">"))]
        if comment_before:
            code = "\n".join(comment_before[-2:]) + "\n" + code
        blocks.append({"type": "code", "text": code, "level": None, "pos": pos})

    # Markers like TODO/FIXME/NOTE/…
    for m in _MARKER_RE.finditer(text):
        line_start = text.rfind("\n", 0, m.start()) + 1
        line_end = text.find("\n", m.end())
        if line_end == -1:
            line_end = len(text)
        marker_text = text[line_start:line_end].strip()
        blocks.append({"type": "marker", "text": marker_text, "level": None, "pos": m.start()})

    # Simple lists near headings (within 200 chars after a heading start)
    for m in _LIST_RE.finditer(text):
        pos = m.start()
        near_heading = False
        for b in blocks:
            if b["type"].startswith("h") and b["pos"] <= pos <= b["pos"] + 200:
                near_heading = True
                break
        if not near_heading:
            continue
        line_start = text.rfind("\n", 0, pos) + 1
        line_end = text.find("\n", m.end())
        if line_end == -1:
            line_end = len(text)
        list_line = text[line_start:line_end].strip()
        blocks.append({"type": "list", "text": list_line, "level": None, "pos": pos})

    return blocks

def _score_blocks(blocks: List[Dict]) -> List[Dict]:
    scored = []
    for b in blocks:
        w = _WEIGHTS.get(b["type"], _WEIGHTS["para"])
        scored.append({"w": w, "pos": b["pos"], "block": b})
    scored.sort(key=lambda x: (-x["w"], x["pos"]))
    return scored

def extract_snippets(
    text: str,
    file_type: str,
    per_snippet_max: int = 350,
    total_budget: int = 1000
) -> List[str]:
    if not text or not text.strip():
        return []

    snippets: List[str] = []
    total = 0
    seen: set[str] = set()

    if file_type == "md":
        scored = _score_blocks(_iter_md_blocks(text))
        level_counts = {"h1": 0, "h2": 0, "h3": 0}

        for item in scored:
            b = item["block"]
            s = b["text"]
            btype = b["type"]

            if btype in ("h1", "h2", "h3"):
                if level_counts[btype] >= 2:
                    continue
                head, _, body = s.partition("\n")
                head = _sanitize_heading_body(head)
                # Strip leading numerals from heading (e.g., "1 Purpose" -> "Purpose")
                head = re.sub(r'^\s*\d+[.)]?\s+', '', head)
                if body.strip():
                    room = max(0, per_snippet_max - len(head) - 1)
                    body_part = _first_n_sentences(body, room)
                    s = (head + "\n" + body_part).strip() if body_part else head
                else:
                    s = head
                level_counts[btype] += 1
            else:
                s = s.strip()

            s = _truncate_at_word(s, per_snippet_max)
            norm = s.strip()
            if not norm or norm in seen:
                continue
            if total + len(s) > total_budget:
                break
            snippets.append(s)
            seen.add(norm)
            total += len(s)

        if not snippets:
            sentences = _split_sentences(text)
            for sent in sentences:
                sent = _truncate_at_word(sent, per_snippet_max)
                if not sent:
                    continue
                if total + len(sent) > total_budget:
                    break
                snippets.append(sent)
                total += len(sent)
    else:
        sentences = _split_sentences(text)
        for sent in sentences:
            sent = _truncate_at_word(sent, per_snippet_max)
            if not sent:
                continue
            if total + len(sent) > total_budget:
                break
            snippets.append(sent)
            total += len(sent)

    if not snippets and text.strip():
        snippets = [_truncate_at_word(text.strip(), min(per_snippet_max, total_budget))]
    return snippets

def _first_n_sentences(paragraph: str, limit: int, max_sents: int = 3) -> str:
    sents = _split_sentences(paragraph)
    out: List[str] = []
    cur = 0
    for s in sents[:max_sents]:
        nxt = s if not out else " " + s
        if cur + len(nxt) > limit:
            break
        out.append(nxt if not out else nxt[1:])
        cur += len(nxt)
    text = " ".join(out).strip()
    # Strip leading list numerals like "1 " or "1. " or "1) "
    text = re.sub(r'^\s*\d+[.)]?\s+', '', text)
    return _truncate_at_word(text, limit) if text else _truncate_at_word(paragraph.strip(), limit)
