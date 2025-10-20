from __future__ import annotations
from pathlib import Path
import hashlib, json, re

CHUNKS = Path(r"D:\ai\rag_theater\data\chunks")
CATALOG = CHUNKS / "catalog.json"

_space_re = re.compile(r"[ \t]+")

def normalize_text(raw: str) -> str:
    # 1) BOM wird durch utf-8-sig bereits entfernt, falls vorhanden
    # 2) Zeilenenden vereinheitlichen
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    # 3) Zeilen trims + Mehrfach-Spaces reduzieren
    lines = []
    for line in raw.split("\n"):
        line = line.strip()
        line = _space_re.sub(" ", line)
        lines.append(line)
    # 4) Leere Kopf-/Fußzeilen entfernen
    text = "\n".join(lines).strip()
    return text

def digest_of_file(p: Path) -> str:
    try:
        raw = p.read_text(encoding="utf-8-sig", errors="replace")
    except Exception:
        # Fallback: binär lesen, dann dekodieren mit 'utf-8' tolerant
        raw = p.read_bytes().decode("utf-8", errors="replace")
    norm = normalize_text(raw)
    h = hashlib.sha1(norm.encode("utf-8"))
    return h.hexdigest()

def main():
    CHUNKS.mkdir(parents=True, exist_ok=True)
    files = sorted([p for p in CHUNKS.glob("chunk_*.txt") if p.is_file()])
    print(f"[INFO] scanning {len(files)} chunk files")

    # Duplikaterkennung über normalisierte Inhalte
    seen = {}
    removed = 0
    kept = []
    for p in files:
        d = digest_of_file(p)
        if d in seen:
            try:
                p.unlink()
                removed += 1
                print(f"  - removed duplicate (normalized match): {p.name}")
            except Exception as e:
                print(f"  ! failed to remove {p}: {e}")
        else:
            seen[d] = p
            kept.append(p)

    # Katalog neu schreiben
    kept = sorted([str(p) for p in kept])
    CATALOG.write_text(json.dumps(kept, indent=2), encoding="utf-8")
    print(f"[DONE] removed={removed}  remaining={len(kept)}")
    print(f"[CATALOG] {CATALOG}")

if __name__ == "__main__":
    main()
