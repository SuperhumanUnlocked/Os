import re, sys
from pathlib import Path

def nodes(dsl_text):
    # grab both container/component declarations
    pat = re.compile(r'^\s*(container|component)\s+"([^"]+)"', re.MULTILINE)
    return {m.group(2) for m in pat.finditer(dsl_text)}

def load(p):
    return Path(p).read_text(encoding="utf-8")

planned = load("docs/architecture/planned.dsl")
observed = load("docs/architecture/observed.dsl")

p = nodes(planned)
o = nodes(observed)

missing = sorted(p - o)
unexpected = sorted(o - p)

out = Path("docs/architecture/drift.md")
out.write_text(
    "# Drift Report\n\n"
    f"**Missing in observed (exists in planned): {len(missing)}**\n\n"
    + "\n".join(f"- {x}" for x in missing) + "\n\n"
    f"**Unexpected in observed (not in planned): {len(unexpected)}**\n\n"
    + "\n".join(f"- {x}" for x in unexpected) + "\n",
    encoding="utf-8"
)
print(f"Drift written: {out}")
