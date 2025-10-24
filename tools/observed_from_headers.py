import re, sys, json
from pathlib import Path

ROOT = Path(".")
OUT = Path("docs/architecture/observed.dsl")

def extract_header(text):
    m = re.search(r"^---\n(.*?)\n---", text, re.DOTALL | re.MULTILINE)
    if not m: return None
    block = {}
    # naive YAML parse for core keys to stay dependency-free
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            block[k.strip()] = v.strip().strip('"').strip("'")
    return block

def scan():
    comps = []
    for p in ROOT.rglob("*"):
        if not p.is_file(): continue
        if any(s in p.parts for s in [".git","venv",".pytest_cache","__pycache__"]):
            continue
        try:
            t = p.read_text(encoding="utf-8", errors="ignore")
        except:
            continue
        h = extract_header(t)
        if not h: continue
        if "Component" in h and "Layer" in h:
            comps.append({
                "path": str(p).replace("\\","/"),
                "component": h["Component"],
                "layer": h["Layer"],
                "owner": h.get("Owner",""),
                "system": h.get("System",""),
            })
    return comps

def emit_dsl(comps):
    lines = []
    lines.append('workspace "GepettoOS Observed" "Auto-derived from headers" {')
    lines.append("  model {")
    lines.append('    softwareSystem "GepettoOS" as geppetto {')
    for c in comps:
        lines.append(f'      component "{c["component"]}" as "{c["component"]}" "{c["layer"]} | {c["path"]}"')
    lines.append("    }")
    lines.append("  }")
    lines.append('  views {')
    lines.append('    component geppetto { include *; autolayout lr }')
    lines.append('  }')
    lines.append("}")
    return "\n".join(lines)

if __name__ == "__main__":
    comps = scan()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(emit_dsl(comps), encoding="utf-8")
    print(f"observed.dsl written with {len(comps)} components")
