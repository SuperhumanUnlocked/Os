"""
File scanner with include/exclude rules, directory pruning, and text normalization.
WP-2: Deterministic matching + safe normalization + dual SHA1.

Contracts:
- match_rules(path, rules) -> (bool, reason)
- normalize_text(raw_bytes) -> (text, metadata)
- calc_sha1(text, raw_bytes) -> (sha1_norm, sha1_raw)
- scan_directory(root, rules, limit=None) -> list[Path]
"""

from __future__ import annotations
import hashlib
import os
from pathlib import Path
from typing import Tuple, Dict, List
import fnmatch
import unicodedata

# -----------------------------
# Helpers
# -----------------------------

def _norm_path(p: Path) -> str:
    # absolute, forward slashes, lowercase for case-insensitive matching on Windows
    return str(p.resolve()).replace("\\", "/")

def _split_rules(rules: Dict) -> Dict:
    """
    Normalize rules dict into:
      - include_globs: list[str]
      - exclude_globs: list[str]
      - exclude_dirs:  set[str]   # directory names (not globs) to prune before traversal
    """
    include_globs = [g.strip() for g in rules.get("include", []) if g.strip()]
    raw_ex = [g.strip() for g in rules.get("exclude", []) if g.strip()]

    exclude_globs: List[str] = []
    exclude_dirs: set[str] = set()

    for pat in raw_ex:
        # Treat "foo/" as a directory name to prune early
        if pat.endswith("/"):
            exclude_dirs.add(pat.rstrip("/"))
        else:
            exclude_globs.append(pat)

    return {
        "include_globs": include_globs,
        "exclude_globs": exclude_globs,
        "exclude_dirs": exclude_dirs,
    }

def _any_match_globs(path_str: str, patterns: List[str]) -> bool:
    # Full-path matching using fnmatch
    for pat in patterns:
        if fnmatch.fnmatch(path_str, pat) or fnmatch.fnmatch(Path(path_str).name, pat):
            return True
    return False

# -----------------------------
# Public API
# -----------------------------

def match_rules(filepath: Path, rules: Dict) -> Tuple[bool, str]:
    """
    Decide if file should be processed based on include/exclude rules.

    Matching semantics (deterministic):
      1) Build candidate set from includes (glob against full path and basename)
      2) If file not included by any include -> not_included
      3) If included, check excludes (glob) -> excluded:<pattern>
      4) Otherwise included:<pattern>

    Directory pruning is handled by scan_directory(). This function just decides per file.
    """
    cfg = _split_rules(rules)
    path_str = _norm_path(filepath).lower()

    # Include check
    inc_hit = None
    for pat in cfg["include_globs"]:
        if fnmatch.fnmatch(path_str, pat.lower()) or fnmatch.fnmatch(Path(path_str).name, pat.lower()):
            inc_hit = pat
            break
    if not inc_hit:
        return (False, "not_included")

    # Exclude check
    for pat in cfg["exclude_globs"]:
        if fnmatch.fnmatch(path_str, pat.lower()) or fnmatch.fnmatch(Path(path_str).name, pat.lower()):
            return (False, f"excluded:{pat}")

    return (True, f"included:{inc_hit}")

def normalize_text(raw_bytes: bytes) -> Tuple[str, Dict]:
    """
    Normalize file content: BOM-aware UTF-8 -> UTF-8 -> CP1252 -> Latin-1.
    Convert CRLF to LF. Detect binary by NUL or high ratio of control chars.

    Returns:
      text: normalized string ('' if binary)
      metadata: {
        'encoding': 'utf-8-sig'|'utf-8'|'cp1252'|'latin-1'|None,
        'bom': bool,
        'crlf_count': int,
        'lf_count': int,
        'binary': bool,
        'unprintable_ratio': float
      }
    """
    meta = {
        "encoding": None,
        "bom": False,
        "crlf_count": 0,
        "lf_count": 0,
        "binary": False,
        "unprintable_ratio": 0.0,
    }

    # Binary quick check
    if b"\x00" in raw_bytes:
        meta["binary"] = True
        return ("", meta)

    # Try decodings
    text = None
    tried = []
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw_bytes.decode(enc, errors="strict")
            meta["encoding"] = enc
            break
        except UnicodeDecodeError:
            tried.append(enc)
            continue

    if text is None:
        meta["binary"] = True
        return ("", meta)

    if meta["encoding"] == "utf-8-sig":
        meta["bom"] = True

    # Count CRLF then normalize to LF
    meta["crlf_count"] = text.count("\r\n")
    if meta["crlf_count"] > 0:
        text = text.replace("\r\n", "\n")
    meta["lf_count"] = text.count("\n")

    # Unprintable control chars ratio (excluding common whitespace)
    total = len(text) if len(text) > 0 else 1
    unprintables = sum(1 for ch in text if _is_control_char(ch))
    meta["unprintable_ratio"] = unprintables / total
    if meta["unprintable_ratio"] > 0.2:
        # 20%+ control chars is highly suspicious
        meta["binary"] = True
        return ("", meta)

    # Unicode normalize to NFC for stable hashing/search
    text = unicodedata.normalize("NFC", text)
    return (text, meta)

def _is_control_char(ch: str) -> bool:
    # Allow standard whitespace; flag other Cc category codepoints
    if ch in ("\n", "\t", " "):
        return False
    cat = unicodedata.category(ch)
    return cat == "Cc"

def calc_sha1(text: str, raw_bytes: bytes) -> Tuple[str, str]:
    """
    Dual SHA1: normalized text and raw bytes. Change detection uses normalized hash.
    """
    sha1_normalized = hashlib.sha1(text.encode("utf-8")).hexdigest()
    sha1_raw = hashlib.sha1(raw_bytes).hexdigest()
    return (sha1_normalized, sha1_raw)

def scan_directory(root: Path, rules: Dict, limit: int | None = None) -> List[Path]:
    """
    Recursively scan directory and return matching files.

    - Prunes excluded directories BEFORE descending (fast).
    - Applies match_rules per file.
    - limit controls max number of returned files (for quick trials).

    Notes:
      - root is resolved; matching is done on normalized lowercase forward-slash paths.
      - exclude entries ending with '/' are treated as directory names to prune.
      - exclude_globs still apply to full path and basename for files.
    """
    root = root.resolve()
    cfg = _split_rules(rules)
    results: List[Path] = []

    # os.walk for in-place directory pruning
    for dirpath, dirnames, filenames in os.walk(root):
        # Normalize dirpath once
        dirpath_norm = dirpath.replace("\\", "/").lower()

        # Prune directories by name (not glob) early
        # mutate dirnames in-place to stop os.walk from descending into them
        pruned = []
        for d in list(dirnames):
            if d in cfg["exclude_dirs"]:
                pruned.append(d)
                dirnames.remove(d)
        # Optionally, also support glob excludes that target directories:
        # if any exclude_glob matches the full directory path, prune it
        for d in list(dirnames):
            d_full = f"{dirpath_norm}/{d}".lower()
            if _any_match_globs(d_full, [g.lower() for g in cfg["exclude_globs"]]):
                pruned.append(d)
                dirnames.remove(d)

        # Walk files
        for fname in filenames:
            p = Path(dirpath) / fname
            should, _reason = match_rules(p, rules)
            if should:
                results.append(p.resolve())
                if limit and len(results) >= limit:
                    return results

    return results
