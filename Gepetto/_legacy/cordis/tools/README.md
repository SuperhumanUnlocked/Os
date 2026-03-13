---
title: "WP-2 Ingestion CLI & Snippets - Technical Specification"
version: "1.0.0"
created: "2025-11-03"
updated: "2025-11-03"
status: "Specification"
authors: ["Claude Sonnet 4.5", "ChatGPT-4"]
---

# WP-2: Ingestion CLI & Snippets

**Purpose:** Populate CORDIS database with Gepetto project knowledge through deterministic, normalized file ingestion.

**Phase:** 2B - Gateway→Ollama Integration  
**Spec Reference:** Phase2_Detailed_Spec.md §11  
**Dependencies:** WP-1 ✅ (CORDIS Schema & Search operational)  
**Blocks:** WP-3 (Worker Bee needs populated CORDIS)

---

## 🎯 Goals

1. **Deterministic Ingestion:** Same files → same SHA1 → no phantom updates
2. **Normalized Processing:** UTF-8, LF line endings, BOM handling
3. **Intelligent Snippets:** Context-aware extraction, not blind truncation
4. **Change Detection:** SHA1 + mtime_utc tracking
5. **Fail-Safe:** Invalid headers → skip with reason, not crash

---

## 🏗️ Architecture

### Module Overview

```
tools/
├── ingest_gepetto.py        # CLI orchestrator (entry point)
├── file_scanner.py          # Include/Exclude + normalization
├── header_parser.py         # YAML extraction + validation
├── snippet_extractor.py     # Context-aware snippet generation
├── db_writer.py             # Upsert logic + trigger validation
└── reporting.py             # Dry-run reports + JSON output
```

### Data Flow

```
Files → Scanner → Normalizer → Header Parser → Snippet Extractor → DB Writer → Report
         ↓           ↓             ↓                ↓                  ↓          ↓
      Include/   UTF-8/LF/    Validate         ~250 chars        Upsert    JSON Stats
      Exclude     SHA1        Required         Context          Sources
                              Fields
```

---

## 📦 Module Specifications

### 1. file_scanner.py

**Purpose:** Deterministic file discovery with include/exclude rules, normalization, and hashing.

#### Functions

##### `match_rules(path: Path, rules: dict) -> tuple[bool, str]`

**Input:**
- `path`: Absolute file path
- `rules`: Parsed `ingest_rules.json` with keys: `include`, `exclude`, `fulltext`

**Output:**
- `(should_process: bool, reason: str)`

**Reasons:**
- `'included:*.md'` - Matched include pattern
- `'excluded:venv'` - Matched exclude pattern (directory)
- `'excluded:__pycache__'` - Matched exclude pattern (directory)
- `'excluded:*.log'` - Matched exclude pattern (file glob)
- `'binary'` - Binary file detected

**Behavior:**
1. **Directory Excludes First:** Check if any parent directory matches exclude patterns
2. **Include Match:** Check if file matches any include glob pattern
3. **File Exclude:** Check if filename matches exclude patterns
4. **Binary Detection:** Check for null bytes in first 8KB

**Example:**
```python
rules = {
    "include": ["**/*.md", "**/*.py"],
    "exclude": ["venv/", "__pycache__/", "*.log"]
}

# Test cases
assert match_rules(Path("D:/ai/workspace/Status.md"), rules) == (True, "included:*.md")
assert match_rules(Path("D:/ai/venv/lib/site.py"), rules) == (False, "excluded:venv")
assert match_rules(Path("D:/ai/test.log"), rules) == (False, "excluded:*.log")
```

---

##### `normalize_text(raw_bytes: bytes) -> tuple[str, dict]`

**Input:**
- `raw_bytes`: Raw file content as bytes

**Output:**
- `(normalized_text: str, metadata: dict)`

**Metadata:**
```python
{
    'encoding': 'utf-8' | 'latin-1' | 'cp1252',
    'bom': True | False,
    'crlf_count': int,        # Number of \r\n sequences found
    'lf_count': int,          # Number of \n (after normalization)
    'binary': True | False    # True if decoding failed
}
```

**Normalization Steps:**
1. **BOM Detection:** Strip UTF-8 BOM (0xEF 0xBB 0xBF) if present
2. **Encoding Detection:** Try UTF-8 → Latin-1 → CP1252 → mark as binary
3. **Line Endings:** Replace `\r\n` → `\n` (Windows → Unix)
4. **Preserve Content:** Do NOT strip trailing whitespace (source fidelity)

**Example:**
```python
# Windows file with BOM and CRLF
raw = b'\xef\xbb\xbfHello\r\nWorld\r\n'
text, meta = normalize_text(raw)

assert text == "Hello\nWorld\n"
assert meta['bom'] == True
assert meta['crlf_count'] == 2
assert meta['encoding'] == 'utf-8'
```

---

##### `calc_sha1(text: str, raw_bytes: bytes) -> tuple[str, str]`

**Input:**
- `text`: Normalized text (UTF-8, LF endings)
- `raw_bytes`: Original raw bytes (for forensics)

**Output:**
- `(sha1_normalized: str, sha1_raw: str)`

**Purpose:**
- `sha1_normalized`: Change detection (compare with DB)
- `sha1_raw`: Forensics/debug (stored in `meta_json`, not indexed)

**Example:**
```python
text = "Hello\nWorld\n"
raw = b"Hello\r\nWorld\r\n"

sha1_norm, sha1_raw = calc_sha1(text, raw)

# Different hashes due to line endings
assert sha1_norm != sha1_raw
assert sha1_norm == hashlib.sha1(text.encode('utf-8')).hexdigest()
```

---

### 2. header_parser.py

**Purpose:** Extract and validate YAML headers according to Template_Header_1.3.md standard.

#### Functions

##### `extract_header(text: str) -> tuple[dict | None, tuple[int, int] | None]`

**Input:**
- `text`: File content (normalized)

**Output:**
- `(header_dict: dict | None, (start_pos: int, end_pos: int) | None)`

**Behavior:**
1. **Standard YAML:** First `---\n...\n---` block
2. **Batch Wrapper:** Detect `:HEADER_YAML\n---\n...\n---\ngoto :EOF` pattern
3. **First Block Only:** Ignore subsequent YAML blocks
4. **None on Failure:** Return `(None, None)` if no valid header found

**Batch Wrapper Pattern:**
```batch
:HEADER_YAML
---
Header_Standard: "V1.3"
Title: "Example"
---
goto :EOF
```

**Example:**
```python
text = """---
Header_Standard: "V1.3"
Title: "Test File"
DocType: "Code"
---

# Content here
"""

header, (start, end) = extract_header(text)
assert header['Title'] == "Test File"
assert start == 0
assert end == text.index("---\n\n")
```

---

##### `validate_header(header: dict) -> tuple[bool, list[str]]`

**Input:**
- `header`: Parsed YAML dict

**Output:**
- `(is_valid: bool, violations: list[str])`

**Required Fields:**
```python
REQUIRED = [
    'Header_Standard',  # Must be "V1.3"
    'Title',
    'DocType',          # Code|Config|Diagram|ADR|Spec|Test|CI|Guide|Policy|Log|Philosophy|Overview|Data
    'System',           # Gepetto|CORDIS|E3|M2|Epoptis|MK|Infrastructure|Meta
    'Component',        # Regex: ^[A-Z][A-Za-z0-9]+(?:\.[A-Z][A-Za-z0-9]+){1,2}$
    'FilePath',         # Forward slashes only
    'Layer',            # Presentation|Orchestration|Validation|Data|Storage|Infrastructure
    'Owner',            # Required (Author is optional)
    'Maturity',         # Pattern: N - Label (e.g., "2 - Draft")
    'Status',           # Draft|Active|Frozen|Deprecated|Retired
    'Summary',          # ≤320 chars (after normalization)
    'DocID',            # Regex: ^[0-9a-f]{32,64}$ (lowercase hex)
    'Visibility',       # Visible|Hidden|Shadow|Synthetic
    'Calls',            # Array (can be empty)
    'DependsOn'         # Array (can be empty)
]

# Conditional required
if DocType in ['Code', 'Config', 'Diagram', 'ADR', 'Spec', 'Test']:
    REQUIRED.append('C4_Level')  # System|Container|Component
```

**Validation Rules:**

1. **DocID:** Strictly lowercase hex, 32-64 chars
   ```python
   DOCID_PATTERN = r'^[0-9a-f]{32,64}$'
   ```

2. **Component:** PascalCase with 2-3 segments
   ```python
   COMPONENT_PATTERN = r'^[A-Z][A-Za-z0-9]+(?:\.[A-Z][A-Za-z0-9]+){1,2}$'
   ```

3. **Summary:** ≤320 chars after normalization (LF, no BOM)
   ```python
   # Measure after normalize_text()
   assert len(header['Summary']) <= 320
   ```

4. **FilePath:** Only forward slashes
   ```python
   assert '\\' not in header['FilePath']
   ```

**Violations:**
```python
[
    'missing:DocID',
    'invalid:DocID (must be lowercase hex 32-64 chars)',
    'missing:Component',
    'invalid:Component (must match ^[A-Z][A-Za-z0-9]+(?:\.[A-Z][A-Za-z0-9]+){1,2}$)',
    'invalid:Summary (>320 chars: 450)',
    'missing:C4_Level (required for DocType=Code)',
    'invalid:FilePath (contains backslashes)'
]
```

**Example:**
```python
header = {
    'Header_Standard': 'V1.3',
    'Title': 'Test',
    'DocType': 'Code',
    'Component': 'Test.Module',  # Valid: 2 segments
    'DocID': 'abc123',           # INVALID: too short
    'Summary': 'x' * 400         # INVALID: too long
}

is_valid, violations = validate_header(header)
assert is_valid == False
assert 'invalid:DocID (must be lowercase hex 32-64 chars)' in violations
assert 'invalid:Summary (>320 chars: 400)' in violations
```

---

### 3. snippet_extractor.py

**Purpose:** Extract context-aware snippets for FTS5 indexing, avoiding blind truncation.

#### Functions

##### `extract_snippets(text: str, file_type: str, per_snippet_max: int = 350, total_budget: int = 1000) -> list[str]`

**Input:**
- `text`: Normalized file content
- `file_type`: Extension (`.md`, `.py`, `.ps1`, etc.)
- `per_snippet_max`: Max chars per individual snippet
- `total_budget`: Max total chars across all snippets

**Output:**
- `list[str]`: List of snippets, sum(len(s) for s in snippets) <= total_budget

**Extraction Strategy:**

**Priority Order:**
1. **Headlines + Context** (Markdown): `# Header` + 1-2 sentences below
2. **Code Blocks with Comments**: Function/class definitions + docstrings
3. **TODO/FIXME/NOTE**: Lines with these markers + 2 lines context
4. **Fallback**: Sentence-wise sliding window

**Rules:**
- **Word Boundaries:** Prefer cutting at space/punctuation
- **Ellipsis:** Add `…` suffix if truncated mid-sentence
- **Budget Enforcement:** Stop when `sum(snippets) >= total_budget`
- **No Duplicates:** Skip if snippet is substring of existing snippet

**Markdown Example:**
```python
text = """
# Introduction

This module handles authentication.
It supports OAuth2 and JWT tokens.

## Features

- Token validation
- User sessions
"""

snippets = extract_snippets(text, '.md', per_snippet_max=100, total_budget=300)

# Expected output (approximate):
# [
#   "Introduction\nThis module handles authentication. It supports OAuth2…",
#   "Features\n- Token validation\n- User sessions"
# ]
```

**Python Example:**
```python
text = '''
def authenticate(user: str, password: str) -> bool:
    """
    Validates user credentials against database.
    Returns True if valid, False otherwise.
    """
    # TODO: Add rate limiting
    return check_db(user, password)
'''

snippets = extract_snippets(text, '.py', per_snippet_max=150)

# Expected output:
# [
#   "def authenticate(user: str, password: str) -> bool:\n    \"\"\"\n    Validates user credentials…",
#   "# TODO: Add rate limiting"
# ]
```

**Full-Text Exception:**
```python
# For files in ingest_rules.json['fulltext']
if filepath in fulltext_list:
    if len(text) > 100_000:  # Hardcap
        text = text[:100_000]
        metadata['truncated'] = True
        metadata['original_size'] = len(original_text)
        metadata['truncated_at'] = 100_000
    return [text]  # Single full-text snippet
```

---

### 4. db_writer.py

**Purpose:** Upsert nodes/sources/edges with change detection and trigger validation.

#### Functions

##### `trigger_smoke_test(db_path: str) -> tuple[bool, str]`

**Purpose:** Validate FTS5 triggers are operational BEFORE first write.

**Test:**
1. Insert test source with `sdoc=999999`
2. Query `fts_docs` for matching row
3. Update test source text
4. Verify FTS updated
5. Delete test source
6. Verify FTS row deleted
7. Clean up

**Output:**
- `(passed: bool, message: str)`

**Example:**
```python
passed, msg = trigger_smoke_test("data/cordis_v2.db")

if not passed:
    raise RuntimeError(f"FTS5 triggers not working: {msg}")
```

---

##### `upsert_source(node_id: str, file_path: str, sha1_normalized: str, sha1_raw: str, mtime_utc: str, excerpt: str, full_text: str | None, metadata: dict) -> tuple[str, dict]`

**Input:**
- `node_id`: UUID (TEXT) from `nodes.id`
- `file_path`: Forward-slash path relative to repo root
- `sha1_normalized`: SHA1 of normalized text (change key)
- `sha1_raw`: SHA1 of raw bytes (forensics, stored in `meta_json`)
- `mtime_utc`: ISO8601 timestamp (e.g., `"2025-11-03T14:23:45Z"`)
- `excerpt`: Snippet text for FTS (~250 chars)
- `full_text`: Complete text if fulltext exception, else `None`
- `metadata`: Dict with `truncated`, `original_size`, `encoding`, etc.

**Output:**
- `(action: str, details: dict)`

**Actions:**
```python
'created'       # New source inserted
'updated_meta'  # Only mtime changed, no content change (no FTS update)
'updated_full'  # Content changed, FTS updated via trigger
'skipped'       # mtime + sha1_normalized unchanged
```

**Details Dict:**
```python
{
    'sdoc': int,              # AUTOINCREMENT ID (FTS rowid carrier)
    'id': str,                # UUID logical ID
    'sha1_old': str | None,   # Previous sha1 if updated
    'sha1_new': str,          # Current sha1
    'mtime_old': str | None,  # Previous mtime if updated
    'mtime_new': str          # Current mtime
}
```

**Upsert Logic:**
```python
# 1. Check if source exists (by file_path)
existing = db.execute("SELECT sdoc, id, sha1, mtime_utc FROM sources WHERE file_path = ?", (file_path,)).fetchone()

if not existing:
    # INSERT new source
    cursor = db.execute("""
        INSERT INTO sources (id, node_id, file_path, sha1, mtime_utc, excerpt, full_text, meta_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (uuid4(), node_id, file_path, sha1_normalized, mtime_utc, excerpt, full_text, json.dumps(metadata)))
    
    return ('created', {'sdoc': cursor.lastrowid, 'id': cursor.lastrowid})

else:
    sdoc, src_id, old_sha1, old_mtime = existing
    
    # 2. Check if changed
    if old_mtime == mtime_utc and old_sha1 == sha1_normalized:
        return ('skipped', {'sdoc': sdoc, 'id': src_id})
    
    elif old_sha1 == sha1_normalized:
        # 3. Meta-only update (mtime changed, content same)
        db.execute("UPDATE sources SET mtime_utc = ? WHERE sdoc = ?", (mtime_utc, sdoc))
        return ('updated_meta', {'sdoc': sdoc, 'id': src_id, 'mtime_old': old_mtime, 'mtime_new': mtime_utc})
    
    else:
        # 4. Full update (content changed)
        db.execute("""
            UPDATE sources 
            SET sha1 = ?, mtime_utc = ?, excerpt = ?, full_text = ?, meta_json = ?, updated_at = CURRENT_TIMESTAMP
            WHERE sdoc = ?
        """, (sha1_normalized, mtime_utc, excerpt, full_text, json.dumps(metadata), sdoc))
        
        # FTS updated automatically via trigger (references new.sdoc)
        
        return ('updated_full', {
            'sdoc': sdoc, 
            'id': src_id, 
            'sha1_old': old_sha1, 
            'sha1_new': sha1_normalized,
            'mtime_old': old_mtime,
            'mtime_new': mtime_utc
        })
```

---

##### `upsert_edges(src_component: str, calls: list[str], db) -> tuple[int, list[str]]`

**Purpose:** Create edges for `Calls` relationships, only if target nodes exist.

**Input:**
- `src_component`: Source component name (e.g., `"Gepetto.Security.Gateway"`)
- `calls`: List of target component names from header `Calls` field
- `db`: Database connection

**Output:**
- `(edges_created: int, unresolved_calls: list[str])`

**Logic:**
```python
edges_created = 0
unresolved = []

for target in calls:
    # Check if target node exists
    target_node = db.execute(
        "SELECT id FROM nodes WHERE component = ? AND system = ?", 
        (target, system)  # Parse system from Component
    ).fetchone()
    
    if target_node:
        # Insert edge (ignore duplicates via UNIQUE constraint)
        db.execute("""
            INSERT OR IGNORE INTO edges (id, src_node_id, dst_node_id, rel_type)
            VALUES (?, ?, ?, 'calls')
        """, (str(uuid4()), src_node_id, target_node['id']))
        edges_created += 1
    else:
        unresolved.append(target)

return (edges_created, unresolved)
```

**Example:**
```python
# Header has: Calls: ["Gepetto.Core.Logger", "CORDIS.Search.Engine"]

edges_created, unresolved = upsert_edges(
    "Gepetto.Security.Gateway", 
    ["Gepetto.Core.Logger", "CORDIS.Search.Engine"],
    db
)

# If CORDIS.Search.Engine node doesn't exist yet:
# edges_created = 1
# unresolved = ["CORDIS.Search.Engine"]
```

---

### 5. reporting.py

**Purpose:** Generate dry-run reports and JSON summaries.

#### Functions

##### `generate_dry_run_report(scanned: list[dict], db_state: dict) -> dict`

**Input:**
- `scanned`: List of file scan results
  ```python
  {
      'path': str,
      'should_process': bool,
      'reason': str,  # From match_rules()
      'header': dict | None,
      'header_valid': bool,
      'violations': list[str],
      'sha1_normalized': str,
      'mtime_utc': str,
      'snippets': list[str],
      'unresolved_calls': list[str],  # NEW: from edge creation
      'truncated': bool,               # NEW: from full-text processing
      'original_size': int | None      # NEW: if truncated
  }
  ```

- `db_state`: Current database state
  ```python
  {
      'sources_by_path': {
          'path': {'sha1': str, 'mtime_utc': str, 'sdoc': int}
      }
  }
  ```

**Output:**
```python
{
    'summary': {
        'would_create': int,
        'would_update': int,
        'would_skip': int,
        'invalid_headers': int,
        'excluded': int,
        'binary': int
    },
    'top_10_by_action': {
        'would_create': [(path, reason), ...],
        'would_update': [(path, reason), ...],  # reason: 'mtime_changed' | 'content_changed'
        'would_skip': [(path, reason), ...],    # reason: 'excluded:venv' | 'binary' | 'header_invalid'
        'invalid_headers': [(path, violations), ...]
    },
    'unresolved_calls': {
        'Gepetto.Security.Gateway': ['NonExistent.Component', ...],
        ...
    },
    'truncated_files': [
        {'path': str, 'original_size': int, 'truncated_at': 100000},
        ...
    ],
    'warnings': [str, ...],
    'exit_code': 0 | 1 | 2
}
```

**Exit Codes:**
- `0`: Success (or dry-run complete)
- `1`: General error (DB connection, file I/O)
- `2`: Invalid headers detected (only with `--fail-on-invalid`)

**Example:**
```python
report = generate_dry_run_report(scanned, db_state)

print(f"Would create: {report['summary']['would_create']}")
print(f"Invalid headers: {report['summary']['invalid_headers']}")

# Top 10 invalid
for path, violations in report['top_10_by_action']['invalid_headers'][:10]:
    print(f"  {path}: {', '.join(violations)}")

# Unresolved calls
if report['unresolved_calls']:
    print("\nWARNING: Unresolved component calls:")
    for src, targets in report['unresolved_calls'].items():
        print(f"  {src} → {targets}")

# Truncated files
if report['truncated_files']:
    print("\nINFO: Files truncated to 100k chars:")
    for item in report['truncated_files']:
        print(f"  {item['path']} ({item['original_size']} → 100000 chars)")
```

---

### 6. ingest_gepetto.py (CLI)

**Purpose:** Orchestrate all modules, provide CLI interface.

#### CLI Signature

```bash
python tools/ingest_gepetto.py \
  --root D:/ai/Gepetto \
  --rules config/ingest_rules.json \
  --dry-run | --apply \
  --snippet-budget 1000 \
  --per-snippet-max 350 \
  --json-out last_ingest.json \
  --fail-on-invalid \
  --limit 10 \
  --verbose
```

#### Arguments

| Flag | Type | Default | Description |
|------|------|---------|-------------|
| `--root` | path | Required | Root directory to scan |
| `--rules` | path | `config/ingest_rules.json` | Rules file |
| `--dry-run` | flag | False | Preview changes without writing |
| `--apply` | flag | False | Execute ingestion |
| `--snippet-budget` | int | 1000 | Max total chars per file |
| `--per-snippet-max` | int | 350 | Max chars per snippet |
| `--json-out` | path | None | JSON report output path |
| `--fail-on-invalid` | flag | False | Exit 2 if invalid headers found |
| `--limit` | int | None | Max files to process (testing) |
| `--verbose` | flag | False | Debug logging |

#### Orchestration Flow

```python
def main():
    # 1. Load rules
    rules = load_ingest_rules(args.rules)
    
    # 2. Trigger smoke test (if --apply)
    if args.apply:
        passed, msg = trigger_smoke_test(db_path)
        if not passed:
            sys.exit(1)
    
    # 3. Scan files
    scanned = []
    for path in scan_directory(args.root, rules, limit=args.limit):
        should_process, reason = match_rules(path, rules)
        
        if not should_process:
            scanned.append({'path': path, 'should_process': False, 'reason': reason})
            continue
        
        # 4. Read + normalize
        raw = path.read_bytes()
        text, meta = normalize_text(raw)
        
        if meta['binary']:
            scanned.append({'path': path, 'should_process': False, 'reason': 'binary'})
            continue
        
        # 5. Extract + validate header
        header, pos = extract_header(text)
        if not header:
            scanned.append({'path': path, 'should_process': False, 'reason': 'no_header'})
            continue
        
        is_valid, violations = validate_header(header)
        if not is_valid:
            scanned.append({
                'path': path,
                'should_process': False,
                'reason': 'header_invalid',
                'violations': violations
            })
            continue
        
        # 6. Extract snippets
        file_type = path.suffix
        snippets = extract_snippets(text, file_type, args.per_snippet_max, args.snippet_budget)
        
        # 7. Calculate hashes
        sha1_norm, sha1_raw = calc_sha1(text, raw)
        mtime_utc = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()
        
        scanned.append({
            'path': str(path),
            'should_process': True,
            'reason': reason,
            'header': header,
            'header_valid': True,
            'violations': [],
            'sha1_normalized': sha1_norm,
            'sha1_raw': sha1_raw,
            'mtime_utc': mtime_utc,
            'snippets': snippets,
            'metadata': meta
        })
    
    # 8. Generate report
    db_state = load_db_state() if args.apply else {}
    report = generate_dry_run_report(scanned, db_state)
    
    # 9. Apply changes (if --apply)
    if args.apply:
        for item in scanned:
            if item['should_process']:
                action, details = upsert_source(...)
                # Log action
    
    # 10. Output JSON
    if args.json_out:
        with open(args.json_out, 'w') as f:
            json.dump(report, f, indent=2)
    
    # 11. Exit
    if args.fail_on_invalid and report['summary']['invalid_headers'] > 0:
        sys.exit(2)
    
    sys.exit(0)
```

---

## 🧪 Test Plan

### test_normalize.py

```python
def test_bom_detection_utf8():
    """UTF-8 BOM should be stripped"""
    raw = b'\xef\xbb\xbfHello'
    text, meta = normalize_text(raw)
    assert text == "Hello"
    assert meta['bom'] == True

def test_crlf_to_lf():
    """Windows line endings should normalize to Unix"""
    raw = b'Line1\r\nLine2\r\n'
    text, meta = normalize_text(raw)
    assert text == "Line1\nLine2\n"
    assert meta['crlf_count'] == 2

def test_mixed_line_endings():
    """Mixed \r\n and \n should normalize consistently"""
    raw = b'Line1\r\nLine2\nLine3\r\n'
    text, meta = normalize_text(raw)
    assert text == "Line1\nLine2\nLine3\n"

def test_latin1_fallback():
    """Latin-1 chars should decode correctly"""
    raw = b'Caf\xe9'  # Latin-1 encoding
    text, meta = normalize_text(raw)
    assert text == "Café"
    assert meta['encoding'] == 'latin-1'

def test_binary_detection():
    """Binary files should be marked as binary"""
    raw = b'\x00\x01\x02\xff\xfe'
    text, meta = normalize_text(raw)
    assert meta['binary'] == True
```

### test_scanner.py

```python
def test_directory_exclude_before_crawl():
    """venv/ should be excluded before scanning its contents"""
    rules = {'include': ['**/*.py'], 'exclude': ['venv/']}
    path = Path("D:/ai/venv/lib/site.py")
    should_process, reason = match_rules(path, rules)
    assert should_process == False
    assert reason == 'excluded:venv'

def test_glob_include_patterns():
    """*.md should match markdown files"""
    rules = {'include': ['**/*.md'], 'exclude': []}
    path = Path("D:/ai/workspace/Status.md")
    should_process, reason = match_rules(path, rules)
    assert should_process == True
    assert reason == 'included:*.md'

def test_exclude_order_matters():
    """Excludes should be checked after includes"""
    rules = {'include': ['**/*.log'], 'exclude': ['*.log']}
    path = Path("D:/ai/test.log")
    should_process, reason = match_rules(path, rules)
    assert should_process == False
    assert reason == 'excluded:*.log'
```

### test_header_parser.py

```python
def test_extract_standard_yaml():
    """Standard YAML header should parse correctly"""
    text = "---\nTitle: Test\n---\n\nContent"
    header, pos = extract_header(text)
    assert header['Title'] == "Test"
    assert pos == (0, text.index("---\n\n"))

def test_extract_batch_wrapper():
    """Batch :HEADER_YAML wrapper should be recognized"""
    text = ":HEADER_YAML\n---\nTitle: Test\n---\ngoto :EOF\n\nContent"
    header, pos = extract_header(text)
    assert header['Title'] == "Test"

def test_first_block_only():
    """Only first YAML block should be parsed"""
    text = "---\nTitle: First\n---\n\n---\nTitle: Second\n---"
    header, pos = extract_header(text)
    assert header['Title'] == "First"

def test_validate_missing_docid():
    """Missing DocID should be flagged"""
    header = {'Header_Standard': 'V1.3', 'Title': 'Test'}  # DocID missing
    is_valid, violations = validate_header(header)
    assert is_valid == False
    assert 'missing:DocID' in violations

def test_validate_invalid_component():
    """Invalid Component format should be flagged"""
    header = {'Component': 'invalid-component'}  # Wrong format
    is_valid, violations = validate_header(header)
    assert 'invalid:Component' in violations

def test_validate_summary_too_long():
    """Summary >320 chars should be flagged"""
    header = {'Summary': 'x' * 400}
    is_valid, violations = validate_header(header)
    assert 'invalid:Summary (>320 chars: 400)' in violations

def test_docid_must_be_lowercase_hex():
    """DocID must be lowercase hex 32-64 chars"""
    # Valid
    header = {'DocID': 'a' * 32}
    is_valid, _ = validate_header(header)
    assert is_valid == True
    
    # Invalid: uppercase
    header = {'DocID': 'A' * 32}
    is_valid, violations = validate_header(header)
    assert 'invalid:DocID' in violations
    
    # Invalid: too short
    header = {'DocID': 'abc123'}
    is_valid, violations = validate_header(header)
    assert 'invalid:DocID' in violations
```

### test_snippets.py

```python
def test_markdown_headlines():
    """Headlines should be prioritized in snippets"""
    text = "# Introduction\n\nThis is important.\n\n# Details\n\nMore info."
    snippets = extract_snippets(text, '.md', per_snippet_max=50, total_budget=200)
    assert any('Introduction' in s for s in snippets)
    assert any('Details' in s for s in snippets)

def test_code_with_comments():
    """Code blocks with docstrings should be extracted"""
    text = 'def test():\n    """Docstring here"""\n    pass'
    snippets = extract_snippets(text, '.py', per_snippet_max=100)
    assert any('Docstring' in s for s in snippets)

def test_budget_limit():
    """Total snippet length should not exceed budget"""
    text = "word " * 1000
    snippets = extract_snippets(text, '.txt', per_snippet_max=100, total_budget=300)
    total_len = sum(len(s) for s in snippets)
    assert total_len <= 300

def test_word_boundaries():
    """Truncation should prefer word boundaries"""
    text = "This is a very long sentence that should be truncated properly"
    snippets = extract_snippets(text, '.txt', per_snippet_max=30)
    # Should cut at word boundary, not mid-word
    assert not any(s[-1].isalnum() and s[-2].isalnum() for s in snippets if not s.endswith('…'))

def test_truncate_with_ellipsis():
    """Mid-sentence truncation should add ellipsis"""
    text = "A" * 500
    snippets = extract_snippets(text, '.txt', per_snippet_max=100)
    assert any(s.endswith('…') for s in snippets)
```

---

## 📊 Acceptance Criteria

### Minimal Black-Box Tests

1. **First Run (Empty DB)**
   - Ingest `workspace/` directory
   - Assert: `sources_created > 0`
   - Assert: FTS search returns results
   - Assert: `db_size_mb > 0`

2. **No-Change Run**
   - Re-ingest same directory without modifications
   - Assert: `would_create = 0`
   - Assert: `would_update = 0`
   - Assert: `would_skip = all_files`

3. **Meta-Only Update (Touch)**
   - Touch file without changing content
   - Assert: `updated_meta = 1`
   - Assert: FTS unchanged

4. **Content Change**
   - Modify file content
   - Assert: `updated_full = 1`
   - Assert: FTS reflects new snippets

5. **Full-Text File**
   - Ingest Status.md (full-text exception)
   - Assert: `full_text IS NOT NULL`
   - Assert: FTS search finds content throughout file

6. **Excludes Work**
   - Assert: No files from `venv/` or `.git/` processed
   - Assert: Reason logged as `excluded:venv` or `excluded:.git`

7. **Windows Paths**
   - Assert: All `file_path` in DB use forward slashes
   - Assert: Backslashes only in redacted output (not in DB)

8. **Trigger Validation**
   - Delete a `sources` row manually
   - Assert: Corresponding `fts_docs` row deleted
   - Re-ingest file
   - Assert: `fts_docs` row recreated

---

## 🎯 ChatGPT Nachschärfungen (Final)

### 1. DocID Validation (Strict)
```python
DOCID_PATTERN = r'^[0-9a-f]{32,64}$'  # Lowercase hex only

# Examples
'a' * 32  # ✅ Valid
'A' * 32  # ❌ Invalid (uppercase)
'abc123'  # ❌ Invalid (too short)
```

### 2. Summary Length (After Normalization)
```python
def validate_summary(summary: str) -> bool:
    # Measure AFTER normalize_text()
    normalized = summary.replace('\r\n', '\n').strip()
    return len(normalized) <= 320
```

### 3. Dry-Run JSON Extensions
```python
{
    # ... existing fields ...
    
    'unresolved_calls': {
        'Gepetto.Security.Gateway': ['NonExistent.Component'],
        'CORDIS.Worker.Bee': ['Missing.Dependency']
    },
    
    'truncated_files': [
        {
            'path': 'docs/large_spec.md',
            'original_size': 150000,
            'truncated_at': 100000
        }
    ]
}
```

### 4. Trigger Smoke Test (Mandatory in Tests)
```python
def test_trigger_insert_search():
    """Insert → Search should work"""
    # ...

def test_trigger_update_search():
    """Update → Search should reflect changes"""
    # ...

def test_trigger_delete_search():
    """Delete → Search should remove entry"""
    # ...
```

### 5. CLI Exit Codes
```python
# Exit codes
0  # Success (or dry-run complete)
1  # General error (DB, I/O)
2  # Invalid headers (only with --fail-on-invalid)

# Example
if args.fail_on_invalid and report['summary']['invalid_headers'] > 0:
    sys.exit(2)
```

---

## 📚 References

- **Phase2_Detailed_Spec.md §11** - Ingestion CLI specification
- **Template_Header_1.3.md** - YAML header standard
- **ingest_rules.json** - Include/Exclude/Fulltext rules (single source of truth)
- **schema.sql** - CORDIS v2.0 database schema

---

**Version:** 1.0.0  
**Status:** Ready for Implementation  
**Next Step:** Create test skeletons in `tests/tools/`

---

**Maintainer:** Mirko Kubin  
**Created:** 2025-11-03  
**Last Updated:** 2025-11-03
