#!/usr/bin/env python3
"""
Scans the repo for YAML front matter (HEADER.v1 and Epoptis signal defs),
then generates:
- docs/architecture/structurizr.dsl   (C4-ish overview)
- docs/architecture/system-graph.mmd  (Mermaid fallback)
- docs/architecture/build_report.json (what was parsed and why)

Rules:
- YAML front matter must appear at the very top of the file between --- lines.
- We look for keys defined by WP3 HEADER.v1. Minimal required here:
  Title, DocType, System, System_Ref, Component, Layer, Owner, Maturity, Summary.
- Optional: Calls, CalledBy, Dependencies, Tech, Related_ADRs.
- Epoptis signals: any YAML block containing signal_id and component is treated
  as a "Signal node" attached to its owner component with "emits" edges.

Assumptions:
- Single software system "GepettoOS" (fits your chapters). If you later have more,
  extend SYSTEM_NAME resolution from headers.

Safe defaults:
- If a header is missing or malformed, it is skipped and recorded in build_report.json.
"""

import os
import re
import json
import hashlib
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]  # repo root (D:/ai/)
SCAN_DIRS = [REPO_ROOT / "Gepetto"]  # Only scan Gepetto directory

# Path exclusion patterns (substring match)
EXCLUDE_PATTERNS = [
    "workspace/",
    "/docs/",
    "/data/",
    "/snapshots/",
    "__pycache__/",
    ".git/", "venv/", "Z_Archiv/",
]

# Binary/config file exclusions (glob patterns)
EXCLUDE_GLOBS = [
    "*.db", "*.sqlite", "*.sqlite3",
    "*.log", "*.lock", "*.tmp",
    "*.sql",
    "*.pyc", "*.pyo", "*.pyd",
]

# Documentation files - never parse, never diagram
SKIP_EXTENSIONS = {".md", ".rst"}

# Exact files to skip (no parsing, no counting)
SKIP_EXACT = {
    "Gepetto/CORDIS/tools/README.md",
}

# Meta/Registry files - parsed differently, don't flag as "unparsed"
META_OR_REGISTRY = {
    "System/gateway/config/headers.yaml",
    "System\\gateway\\config\\headers.yaml",  # Windows path variant
}

# Production DocTypes for architecture diagrams
PRODUCTION_DOCTYPES = {"Code", "Config", "Diagram", "ADR", "Spec", "Test", "CI"}

OUT_DIR = REPO_ROOT / "docs" / "architecture"
OUT_DIR.mkdir(parents=True, exist_ok=True)

DSL_PATH = OUT_DIR / "structurizr.dsl"
MRD_PATH = OUT_DIR / "system-graph.mmd"
RPT_PATH = OUT_DIR / "build_report.json"

# Layers to tags mapping (for coloring in views, optional)
LAYER_TAGS = {
    "Presentation": "Layer-Presentation",
    "Orchestration": "Layer-Orchestration",
    "Validation": "Layer-Validation",
    "Persistence": "Layer-Persistence",
    "Utility": "Layer-Utility",
    "Documentation": "Layer-Documentation",
}

# V1.3 Required Fields
REQUIRED_FIELDS = [
    "Header_Standard", "Title", "DocType", "System",
    "Component", "FilePath", "Layer", "Owner",
    "Maturity", "Status", "Summary", "DocID", "Visibility"
]

# Front matter und Varianten:
# 1) Fenced YAML irgendwo im File: --- ... ---
# 2) Kommentierter YAML-Header:   # --- ... ---  (Zeilen beginnen mit # oder # )
# 3) Docstring-Frontmatter:       """--- ... ---"""  oder '''--- ... ---'''
FM_FENCED_RE = re.compile(r'(?ms)^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)')
FM_DOCSTRING_RE = re.compile(r'(?ms)^[ \t]*[\'"]{3}\s*---\s*\r?\n(.*?)\r?\n---\s*[\'"]{3}')
# comment block (legacy collector): at least two consecutive comment lines
FM_COMMENT_RE = re.compile(r'(?ms)(?:^[ \t]*#.*\r?\n){2,}')
# marker to locate real headers in comments regardless of blank lines around them
COMMENT_HEADER_MARK_RE = re.compile(r'(?m)^[ \t]*#.*\bHeader_Standard\s*:', re.IGNORECASE)

def _excluded_by_path(p: Path) -> bool:
    """Check if path should be excluded from scanning."""
    s = p.as_posix()
    
    # Must be under SCAN_DIRS
    if not any(s.startswith(d.as_posix()) for d in SCAN_DIRS):
        return True
    
    # Exact file exclusions
    rel_path = s.replace(REPO_ROOT.as_posix() + "/", "")
    if rel_path in SKIP_EXACT:
        return True
    
    # Extension-based exclusions (docs)
    if p.suffix.lower() in SKIP_EXTENSIONS:
        return True
    
    # Check exclusion patterns (path contains token)
    if any(token in s for token in EXCLUDE_PATTERNS):
        return True
    
    # Check glob patterns
    from fnmatch import fnmatch
    if any(fnmatch(p.name, pat) for pat in EXCLUDE_GLOBS):
        return True
    
    return False

def read_text_safe(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return p.read_text(encoding="latin-1")
    except Exception:
        return ""

def _try_yaml(s: str):
    try:
        data = yaml.safe_load(s)
        return data if isinstance(data, dict) else None
    except Exception:
        return None

def _strip_comment_prefix(block: str) -> str:
    """
    Aggressively normalize comment lines so fenced markers and keys align at column 0.
    Turns '# ---' into '---' and '#   Header_Standard:' into 'Header_Standard:'.
    Also removes any leading indentation that survived before '#'.
    """
    out = []
    for line in block.splitlines():
        s = line.lstrip()                 # drop any leading spaces/tabs before '#'
        if s.startswith('#'):
            s = s[1:].lstrip()            # drop '#' then any following space
        out.append(s)
    return '\n'.join(out)

def _expand_comment_block(text: str, pos: int) -> tuple[int, int]:
    """
    Expand from 'pos' (anywhere on the 'Header_Standard' line) to include the
    contiguous region of comment OR blank lines above and below.
    Stops when a non-blank, non-comment line is encountered.
    Returns (start_index, end_index) slice bounds.
    """
    n = len(text)
    # find line start containing pos
    line_start = text.rfind('\n', 0, pos)
    line_start = 0 if line_start == -1 else line_start + 1
    # helpers
    def is_comment_or_blank(start_idx: int, end_idx: int) -> bool:
        line = text[start_idx:end_idx]
        stripped = line.lstrip()
        return stripped.startswith('#') or stripped == ''
    # expand up
    start = line_start
    i = start
    while True:
        prev_nl = text.rfind('\n', 0, i - 1)
        if prev_nl == -1:
            cand_start = 0
            cand_end = i - 1 if i > 0 else 0
        else:
            cand_start = text.rfind('\n', 0, prev_nl) + 1 if prev_nl != -1 else 0
            cand_end = prev_nl
        if cand_start < 0:
            break
        if cand_end < cand_start:
            break
        if not is_comment_or_blank(cand_start, cand_end):
            break
        start = cand_start
        i = cand_start
        if start == 0:
            break
    # expand down
    next_nl = text.find('\n', line_start)
    end = next_nl if next_nl != -1 else n
    j = end + 1
    while j <= n:
        nxt = text.find('\n', j)
        line_end = n if nxt == -1 else nxt
        if not is_comment_or_blank(j, line_end):
            break
        end = line_end
        if nxt == -1:
            break
        j = line_end + 1
    return (start, end)

def extract_front_matters(text: str):
    """Liefert Liste von (kind, payload, span) für gefundene Header."""
    hits = []
    # 1) Fenced YAML
    for m in FM_FENCED_RE.finditer(text):
        y = _try_yaml(m.group(1))
        hits.append(("fenced", y, m.span()))
    # 2) Docstring
    for m in FM_DOCSTRING_RE.finditer(text):
        y = _try_yaml(m.group(1))
        hits.append(("docstring", y, m.span()))
    # 3) Kommentarblöcke: erst vollständig normalisieren, dann fenced suchen
    seen = set()  # dedupe spans
    for m in FM_COMMENT_RE.finditer(text):
        raw_block = m.group(0)
        norm = _strip_comment_prefix(raw_block)
        added = False
        # Kommentierte fenced Frontmatter (# --- ... ---) nach dem Strippen
        for fm in re.finditer(r'(?ms)^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)', norm):
            y = _try_yaml(fm.group(1))
            span = m.span()
            if span not in seen:
                hits.append(("comment", y, span))
                seen.add(span)
            added = True
        # Fallback: ganzer normalisierter Kommentarblock als YAML versuchen
        if not added:
            y = _try_yaml(norm)
            span = m.span()
            if span not in seen:
                hits.append(("comment", y, span))
                seen.add(span)

    # 4) Marker-basierte Expansion: robust gegen Leerzeilen vor/nach dem Header
    for m in COMMENT_HEADER_MARK_RE.finditer(text):
        block_start, block_end = _expand_comment_block(text, m.start())
        span = (block_start, block_end)
        if span in seen:
            continue
        raw = text[block_start:block_end]
        norm = _strip_comment_prefix(raw)
        # Bevorzugt fenced im normalisierten Block, sonst gesamter Block
        match = re.search(r'(?ms)^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)', norm)
        y = _try_yaml(match.group(1)) if match else _try_yaml(norm)
        hits.append(("comment_expanded", y, span))
        seen.add(span)
    
    hits.sort(key=lambda t: t[2][0])
    return hits

def parse_first_valid_header(text: str):
    """Nimmt ersten YAML-Block mit Header_Standard."""
    for kind, payload, _ in extract_front_matters(text):
        if isinstance(payload, dict) and "Header_Standard" in payload:
            return payload
    return None

def load_registry_headers():
    """Yield (virtual_path, header_dict) from headers.yaml registries."""
    registry_paths = [
        "System/gateway/config/headers.yaml",
        # Future: "CORDIS/config/headers.yaml", "E3/config/headers.yaml"
    ]
    for root in SCAN_DIRS:
        for rel in registry_paths:
            reg = root / rel
            if not reg.exists():
                continue
            try:
                data = yaml.safe_load(reg.read_text(encoding="utf-8"))
            except Exception as e:
                print(f"[builder] Warning: failed to load registry {reg}: {e}")
                continue
            if not isinstance(data, list):
                print(f"[builder] Warning: registry {reg} must be a list")
                continue
            for hdr in data:
                if not isinstance(hdr, dict) or "FilePath" not in hdr:
                    continue
                virtual_path = REPO_ROOT / hdr["FilePath"]
                # Existenz-Check
                if not virtual_path.exists():
                    print(f"[builder] Warning: registry references non-existent file: {hdr['FilePath']}")
                    continue
                fm = dict(hdr)
                fm["_path"] = str(Path(hdr["FilePath"]))
                yield (virtual_path, fm)

def norm_id(name: str) -> str:
    """Structurizr identifier-friendly string."""
    base = re.sub(r'[^A-Za-z0-9_]', '_', name)
    if not re.match(r'^[A-Za-z_]', base):
        base = "C_" + base
    return base

def sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:8]

def make_struct_id(c: dict) -> str:
    """Generate unique stable ID for component using Component name + FilePath hash."""
    base = norm_id(c["Component"])
    unique = sha(c.get("FilePath", c.get("_path", "")))
    return f"{base}_{unique}"

def find_duplicate_components(components):
    """Find components with duplicate Component names."""
    from collections import defaultdict
    by_name = defaultdict(list)
    for c in components:
        by_name[c["Component"]].append(c["_path"])
    return {name: paths for name, paths in by_name.items() if len(paths) > 1}

def _load_meta_yaml_files(root: Path):
    """Load *.meta.yaml files as authoritative headers for non-commentable formats."""
    metas = []
    for mp in root.rglob("*.meta.yaml"):
        if _excluded_by_path(mp):
            continue
        try:
            data = yaml.safe_load(mp.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                continue
            fp = (data.get("FilePath") or "").replace("\\", "/")
            if not fp or not data.get("Component"):
                continue
            # defaults and normalization
            data["_path"] = fp
            if "Visibility" not in data:
                data["Visibility"] = "Visible"
            metas.append(data)
        except Exception as e:
            print(f"[builder] warn: meta load failed {mp}: {e}")
    return metas

def _merge_meta_overrides(components: list[dict], metas: list[dict]) -> list[dict]:
    """Merge meta.yaml overrides into components list (meta wins on collision)."""
    by_fp = {c.get("FilePath"): i for i, c in enumerate(components) if c.get("FilePath")}
    for meta in metas:
        fp = meta["FilePath"]
        if fp in by_fp:
            i = by_fp[fp]
            components[i] = {**components[i], **meta}  # meta wins
        else:
            components.append(meta)
            by_fp[fp] = len(components) - 1
    return components

def collect_headers(scan_dirs):
    """Collect headers from multiple scan directories."""
    components = []
    signals = []
    skipped = []
    debug = {
        "found_blocks": {"fenced": 0, "docstring": 0, "comment": 0, "comment_expanded": 0},
        "files_with_header_keyword_but_unparsed": [],
        "meta_yaml_loaded": 0
    }

    for root in scan_dirs:
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            # Path-based exclusions (workspace/, docs/, data/, binaries)
            if _excluded_by_path(p):
                continue

            text = read_text_safe(p)
            if not text:
                continue

            # Count raw hits for telemetry (only valid headers with Header_Standard)
            for kind, payload, _ in extract_front_matters(text):
                if isinstance(payload, dict) and "Header_Standard" in payload:
                    if kind in debug["found_blocks"]:
                        debug["found_blocks"][kind] += 1
            
            fm = parse_first_valid_header(text)
            if fm:
                # V1.3 Header check - all required fields must exist
                missing = [k for k in REQUIRED_FIELDS if k not in fm]
                if missing:
                    skipped.append({"path": str(p), "reason": f"missing fields {missing}"})
                    continue
                
                # Passed validation - add component (filtering happens at end)
                item = dict(fm)
                item["_path"] = str(p.relative_to(root))
                components.append(item)
                # Epoptis signal candidates inside this YAML
                if ("signal_id" in fm) and ("component" in fm):
                    sig = {
                        "signal_id": fm.get("signal_id"),
                        "component": fm.get("component"),
                        "unit": fm.get("unit"),
                        "aggregation": fm.get("aggregation"),
                        "sample_interval": fm.get("sample_interval") or fm.get("sampling"),
                        "_path": str(p.relative_to(root))
                    }
                    signals.append(sig)
            else:
                # Mark files where the keyword appears but parse failed
                # SKIP meta.yaml and registry files (parsed via different path)
                rel_path = str(p.relative_to(root))
                is_meta_or_registry = (
                    p.name.endswith(".meta.yaml") or
                    rel_path in META_OR_REGISTRY
                )
                if re.search(r'Header_Standard\s*:', text) and not is_meta_or_registry:
                    debug["files_with_header_keyword_but_unparsed"].append(rel_path)
                # Also allow "in-file" signal registry YAMLs without front matter fences
                if "signal_id:" in text and "component:" in text and "unit:" in text:
                    # very naive parse: try to load whole file as YAML
                    try:
                        data = yaml.safe_load(text)
                        if isinstance(data, dict) and "signal_id" in data and "component" in data:
                            signals.append({
                                "signal_id": data.get("signal_id"),
                                "component": data.get("component"),
                                "unit": data.get("unit"),
                                "aggregation": data.get("aggregation"),
                                "sample_interval": data.get("sample_interval") or data.get("sampling"),
                                "_path": str(p.relative_to(root))
                            })
                    except Exception:
                        pass

    # Add registry-provided headers FIRST (base layer)
    for virtual_path, fm in load_registry_headers():
        missing = [k for k in REQUIRED_FIELDS if k not in fm]
        if missing:
            skipped.append({"path": str(virtual_path), "reason": f"missing fields {missing}"})
        else:
            # Duplikat-Check
            if fm["_path"] not in {c["_path"] for c in components}:
                components.append(fm)
    
    # Load *.meta.yaml overrides AFTER registry (authoritative, meta wins)
    metas = []
    for root in scan_dirs:
        metas.extend(_load_meta_yaml_files(root))
    debug["meta_yaml_loaded"] = len(metas)
    
    # Merge meta.yaml into components (meta wins)
    components = _merge_meta_overrides(components, metas)
    
    # Apply final filters AFTER merge (DocType + Visibility only)
    # Extension filter already applied in _excluded_by_path()
    components = [
        c for c in components
        if c.get("Visibility", "Visible") == "Visible"
        and c.get("DocType") in PRODUCTION_DOCTYPES
    ]

    return components, signals, skipped, debug

def index_components(components):
    by_component = {}
    by_path = {}
    for c in components:
        by_component[c["Component"]] = c
        by_path[c["_path"]] = c
    return by_component, by_path

def derive_relationships(components, by_component):
    """
    Build relationships from Calls/CalledBy entries.
    Calls can be:
      - Component names (preferred)
      - File paths (try to resolve to a component by path ending)
      - Bare module names (best effort: match by suffix in Component)
    """
    rels = []
    # quick path index for heuristic
    path_index = {Path(c["_path"]).name: c["Component"] for c in components}

    for c in components:
        src = c["Component"]
        calls = c.get("Calls", []) or []
        if isinstance(calls, str):
            calls = [calls]
        for ref in calls:
            target_comp = None
            # direct component match
            if ref in by_component:
                target_comp = ref
            else:
                # try by filename
                fname = Path(str(ref)).name
                if fname in path_index:
                    target_comp = path_index[fname]
                else:
                    # try suffix match by dotted name end
                    for cand in by_component.keys():
                        if cand.endswith(ref):
                            target_comp = cand
                            break
            if target_comp and target_comp != src:
                rels.append((src, target_comp, "calls"))
    # dedupe
    rels = list({(a, b, t) for a, b, t in rels})
    return rels

def build_structurizr_dsl(components, signals, relationships):
    # Tags set
    tags = set()
    for c in components:
        layer = c.get("Layer")
        if layer in LAYER_TAGS:
            tags.add(LAYER_TAGS[layer])

    lines = []
    lines.append("workspace \"GepettoOS Architecture\" \"Auto-generated from headers\" {")
    lines.append("  model {")
    lines.append("    softwareSystem GepettoOS \"Gepetto Operating System\" {")
    # Components as Structurizr components in a fake container "Core"
    # Slightly bending C4; if you want container-level later, extend fields.
    lines.append("      container Core \"Core logical container\" {")
    # components
    for c in components:
        cid = make_struct_id(c)  # Use unique ID instead of norm_id
        title = c.get("Title", c["Component"]).replace('"', "'")
        descr = c.get("Summary", "").replace('"', "'")
        doc_type = c.get("DocType", "")
        layer = c.get("Layer", "")
        tag_list = ["Component"]
        if layer in LAYER_TAGS:
            tag_list.append(LAYER_TAGS[layer])
        if doc_type:
            tag_list.append(f"DocType-{doc_type}")
        tag_str = ", ".join(tag_list)
        lines.append(f'        component {cid} "{title}" "{descr}" "{tag_str}"')
    # signals as special components with tag "Signal"
    for s in signals:
        sid = norm_id(s["signal_id"])
        title = s["signal_id"]
        descr = f'unit={s.get("unit","")}, agg={s.get("aggregation","")}, interval={s.get("sample_interval","")}'
        lines.append(f'        component {sid} "{title}" "{descr}" "Signal"')
    # relationships: component -> component
    # Build mapping: Component name -> list of unique struct IDs
    ids_by_component = {}
    for c in components:
        comp_name = c["Component"]
        if comp_name not in ids_by_component:
            ids_by_component[comp_name] = []
        ids_by_component[comp_name].append(make_struct_id(c))
    
    for a, b, t in relationships:
        for aid in ids_by_component.get(a, []):
            for bid in ids_by_component.get(b, []):
                if aid != bid:  # Avoid self-loops
                    lines.append(f'        {aid} -> {bid} "{t}"')
    # relationships: component -> signal (emits)
    # attach each signal to its owner component when known
    for s in signals:
        owner = s.get("component")
        if owner:
            for aid in ids_by_component.get(owner, []):
                sid = norm_id(s["signal_id"])
                lines.append(f'        {aid} -> {sid} "emits"')
    lines.append("      }")  # end container
    lines.append("    }")    # end system
    lines.append("  }")      # end model

    # views
    lines.append("  views {")
    lines.append('    systemLandscape systemLandscape "Gepetto Landscape" {')
    lines.append("      include *")
    lines.append("      autoLayout")
    lines.append("    }")
    lines.append('    styles {')
    lines.append('      element "Signal" { shape RoundedBox; background #FFF8E1; color #3E2723; }')
    for layer, tag in LAYER_TAGS.items():
        color = {
            "Layer-Presentation": "#E3F2FD",
            "Layer-Orchestration": "#E8F5E9",
            "Layer-Validation": "#FFF3E0",
            "Layer-Persistence": "#F3E5F5",
            "Layer-Utility": "#ECEFF1",
            "Layer-Documentation": "#FFFDE7",
        }.get(tag, "#EEEEEE")
        lines.append(f'      element "{tag}" {{ background {color}; }}')
    lines.append("    }")
    lines.append("  }")
    lines.append("}")

    return "\n".join(lines)

def build_mermaid(components, signals, relationships):
    """Build improved Mermaid diagram with layer-based clustering and vertical layout."""
    lines = []
    
    # Theme and config
    lines.append("%%{init: {'theme':'neutral', 'themeVariables': {'fontSize':'14px'}}}%%")
    lines.append("graph TD")
    lines.append("")
    
    # Group components by Layer for subgraphs
    by_layer = {}
    for c in components:
        layer = c.get("Layer", "Other")
        if layer not in by_layer:
            by_layer[layer] = []
        by_layer[layer].append(c)
    
    # Group by System (Gepetto vs CORDIS)
    by_system = {}
    ids_by_component = {}  # Track unique IDs for relationships
    
    for c in components:
        system = c.get("System", "Other")
        if system not in by_system:
            by_system[system] = []
        by_system[system].append(c)
        
        # Build ID mapping for relationships
        comp_name = c["Component"]
        if comp_name not in ids_by_component:
            ids_by_component[comp_name] = []
        ids_by_component[comp_name].append(make_struct_id(c))
    
    # Render: System -> Layer -> Components
    for system, sys_components in sorted(by_system.items()):
        lines.append(f"    subgraph {system}[{system}]")
        
        # Group by layer within system
        sys_by_layer = {}
        for c in sys_components:
            layer = c.get("Layer", "Other")
            if layer not in sys_by_layer:
                sys_by_layer[layer] = []
            sys_by_layer[layer].append(c)
        
        for layer, layer_components in sorted(sys_by_layer.items()):
            lines.append(f"        subgraph {system}_{layer}[{layer}]")
            for c in layer_components:
                cid = make_struct_id(c)  # Use unique ID
                title = c.get("Title", c["Component"])
                # Shorten title for readability
                if len(title) > 40:
                    title = title[:37] + "..."
                lines.append(f'            {cid}["{title}"]')
            lines.append("        end")
        
        lines.append("    end")
        lines.append("")
    
    # Signals (if any)
    if signals:
        lines.append("    subgraph Signals[Epoptis Signals]")
        for s in signals:
            sid = norm_id(s["signal_id"])
            lines.append(f'        {sid}(["{s["signal_id"]}"])')
        lines.append("    end")
        lines.append("")
    
    # Relationships
    for a, b, _ in relationships:
        for aid in ids_by_component.get(a, []):
            for bid in ids_by_component.get(b, []):
                if aid != bid:  # Avoid self-loops
                    lines.append(f"    {aid} --> {bid}")
    
    for s in signals:
        owner = s.get("component")
        if owner:
            for aid in ids_by_component.get(owner, []):
                lines.append(f"    {aid} -.-> {norm_id(s['signal_id'])}")
    
    # Styling
    lines.append("")
    lines.append("    classDef presentation fill:#E3F2FD,stroke:#1976D2,stroke-width:2px")
    lines.append("    classDef orchestration fill:#E8F5E9,stroke:#388E3C,stroke-width:2px")
    lines.append("    classDef validation fill:#FFF3E0,stroke:#F57C00,stroke-width:2px")
    lines.append("    classDef data fill:#F3E5F5,stroke:#7B1FA2,stroke-width:2px")
    lines.append("    classDef storage fill:#E1F5FE,stroke:#0277BD,stroke-width:2px")
    
    return "\n".join(lines)

def main():
    components, signals, skipped, debug = collect_headers(SCAN_DIRS)
    
    # Find and report duplicate Component names
    duplicates = find_duplicate_components(components)
    debug["duplicate_components"] = duplicates
    if duplicates:
        print(f"\n⚠️  WARNING: {len(duplicates)} duplicate Component names found:", file=sys.stderr)
        for comp, paths in duplicates.items():
            print(f"  - {comp}: {len(paths)} files", file=sys.stderr)
            for p in paths:
                print(f"    • {p}", file=sys.stderr)
        print("\nℹ️  Using unique IDs for rendering (Component_hash)\n", file=sys.stderr)
    
    by_component, by_path = index_components(components)
    relationships = derive_relationships(components, by_component)

    dsl = build_structurizr_dsl(components, signals, relationships)
    mmd = build_mermaid(components, signals, relationships)

    DSL_PATH.write_text(dsl, encoding="utf-8")
    MRD_PATH.write_text(mmd, encoding="utf-8")

    report = {
        "summary": {
            "components_count": len(components),
            "signals_count": len(signals),
            "relationships_count": len(relationships),
            "skipped_count": len(skipped),
        },
        "skipped": skipped,
        "debug": debug,
        "outputs": {
            "structurizr_dsl": str(DSL_PATH.relative_to(REPO_ROOT)),
            "mermaid": str(MRD_PATH.relative_to(REPO_ROOT)),
        }
    }
    RPT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    main()
