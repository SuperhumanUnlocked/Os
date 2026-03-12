# Gepetto MCP Toolset Erweiterung — Finales Konzept

**Status:** APPROVED (Mirko D1–D6 + Triangle Review Korrekturen eingearbeitet)
**Version:** v1.0.0
**Date:** 2026-03-12
**Phase:** 2.20b
**Branch:** `feature/2.20-target-structure`
**Triangle Review:** ChatGPT ✅ Gemini ✅ Claude ✅

---

## Entscheidungen

| # | Frage | Entscheidung |
|---|-------|-------------|
| D1 | Edit: Split oder Single? | **A2: Single `access_edit` mit `dry_run`** |
| D2 | Delete? | **Ja, als WP nach Edit. Zeitpunkt offen.** |
| D3 | Content Search? | **Ja** |
| D4 | Scope 2.20b? | **Alles außer Edit + Delete zuerst. Edit + Delete danach entscheiden.** |
| D5 | create_directory? | **YAGNI — nicht bauen** |
| D6 | list_with_sizes? | **`access_list` um `size`-Feld erweitern, kein neues Tool** |

---

## Design-Prinzipien

> Gepetto bevorzugt wenige, klar unterscheidbare Tools mit starker Governance vor maximaler API-Breite.

> Gepetto-access ist governance-first, nicht parity-first. fs-local ist Referenz, nicht Kopierziel.

> Write-like structural mutation tools (`edit`, `move`, `delete`) durchlaufen IMMER den pending_confirmation Flow.

---

## Toolset nach Phase 2.20b (Ziel: 12 Tools)

### Read Tools (readOnlyHint: true, openWorldHint: false)

| # | Tool | Beschreibung | Neu/Bestehend |
|---|------|-------------|---------------|
| 1 | `access_list` | Verzeichnisinhalt + Dateigrößen | Bestehend (+ `size`-Feld) |
| 2 | `access_read_preview` | Erste N Zeilen | Bestehend |
| 3 | `access_read_tail` | Letzte N Zeilen | Bestehend |
| 4 | `access_read_range` | Zeilenbereich (1-based) | Bestehend |
| 5 | `access_tree` | Rekursiver Directory-Tree | **NEU** |
| 6 | `access_read_multi` | Batch-Read mehrerer Dateien | **NEU** |
| 7 | `access_search_content` | Textsuche in Dateiinhalten (grep) | **NEU** |

### Write Tools (readOnlyHint: false, openWorldHint: false)

| # | Tool | destructive | idempotent | Neu/Bestehend |
|---|------|-------------|------------|---------------|
| 8 | `access_write` | true | false | Bestehend |
| 9 | `access_append` | false | false | Bestehend |
| 10 | `access_edit` | true | false | **NEU** |

### Deferred (nach 2.20b, Zeitpunkt offen)

| # | Tool | destructive | idempotent | Bedingung |
|---|------|-------------|------------|-----------|
| 11 | `access_delete` | true | false | Nach Edit fertig, dann entscheiden |
| 12 | `access_move` | true | false | Nächste Phase |

### Bewusst nicht gebaut

| Tool | Grund |
|------|-------|
| `create_directory` | YAGNI — `access_write` erstellt Parents automatisch |
| `list_with_sizes` | Kein eigenes Tool — `access_list` liefert `size` bereits |
| `search_files` (Glob) | Eigener Use-Case (Dateinamen-Pattern), aber gegenüber tree/search_content derzeit nicht priorisiert |
| `get_file_info` | Selten gebraucht, `access_list` liefert Basis-Metadata |
| `copy_file` | Kann über read+write simuliert werden |
| `list_allowed_directories` | N/A — Gepetto hat festen `workspace_root` |
| Regex-Edit | Zu riskant, nicht deterministisch |

---

## ToolAnnotations

Alle Tools erhalten MCP ToolAnnotations im `@mcp.tool()` Decorator.

**Korrektur nach ChatGPT-Review:** `idempotentHint` für Write-Tools konservativ auf `false`:
- `access_write`: Aufruf erzeugt Audit-Einträge + Pending-Requests = Seiteneffekte
- `access_edit`: Zweiter identischer Aufruf findet `oldText` nicht mehr
- `access_append`: Offensichtlich nicht idempotent

| Tool | readOnly | destructive | idempotent | openWorld |
|------|----------|-------------|------------|-----------|
| `access_list` | true | — | — | false |
| `access_read_preview` | true | — | — | false |
| `access_read_tail` | true | — | — | false |
| `access_read_range` | true | — | — | false |
| `access_tree` | true | — | — | false |
| `access_read_multi` | true | — | — | false |
| `access_search_content` | true | — | — | false |
| `access_write` | false | true | false | false |
| `access_append` | false | false | false | false |
| `access_edit` | false | true | false | false |
| `access_delete`* | false | true | false | false |
| `access_move`* | false | true | false | false |

*deferred

---

## Tool-Signaturen

### access_tree

```python
def access_tree(
    path: Annotated[str, Field(description="Relative workspace path")] = ".",
    max_depth: int = 3,
    exclude_patterns: list[str] = ["__pycache__", ".git", "node_modules", "venv"],
) -> dict:
    """Recursive directory tree. Set max_depth to limit traversal."""
```

**Harte Limits:**
- `max_depth` default 3
- `max_entries` default 1000 — Abbruch wenn erreicht, Response enthält `truncated: true`
- `exclude_patterns` als Default gesetzt, überschreibbar

### access_read_multi

```python
def access_read_multi(
    paths: Annotated[list[str], Field(description="List of relative workspace paths")],
    lines: int = 80,
) -> dict:
    """Read first N lines of multiple files. Returns partial results on per-file errors."""
```

### access_search_content

```python
def access_search_content(
    query: Annotated[str, Field(description="Text to search for in file contents")],
    path: str = ".",
    file_pattern: str = "*",
    max_results: int = 20,
    context_lines: int = 2,
) -> dict:
    """Search for text within files (grep-like). Skips binary files."""
```

**Harte Limits & Safety:**
- `max_results` default 20, hart begrenzt (Abbruch bei Erreichen, walk-order, early stop)
- `max_file_size_bytes` = 1MB — größere Dateien werden übersprungen
- Binärdateien: erste 1024 Bytes lesen, bei `\x00` → skip (robuster als Extension-Liste, Gemini-Vorschlag)
- Ergebnis: `[{path, line_number, line_content, context_before[], context_after[]}]`
- Sortierung: Walk-Reihenfolge (filesystem order), kein Ranking

### access_edit

```python
@dataclass
class EditOperation:
    old_text: str
    new_text: str

def access_edit(
    path: Annotated[str, Field(description="Relative workspace path")],
    edits: Annotated[list[dict], Field(description="List of {old_text, new_text} replacements")],
    dry_run: bool = False,
) -> dict:
    """Apply search-and-replace edits. Set dry_run=True to preview changes without writing."""
```

**Design-Regeln (Triangle Review konsensiert):**
- Intern wird `list[dict]` zu `list[EditOperation]` validiert (stark typisiert)
- **Multiple Matches = FEHLER.** Wenn `old_text` mehr als einmal vorkommt → Abbruch, kein stiller First-Match. LLM muss mehr Context liefern bis Match unique ist. (ChatGPT + Gemini einig)
- Alle Edits atomar (alle oder keiner)
- `dry_run=True` returns: `{status, path, preview_edits: [{old_text, new_text, line_number, matches_found}], diff: "unified diff string"}`
- `dry_run=False` → pending_confirmation → Approval → Execute
- Kein Regex. Plain-text only.
- Leere `edits` Liste = Fehler
- Datei existiert nicht = Fehler (kein auto-create)

### access_delete (deferred)

```python
def access_delete(
    path: Annotated[str, Field(description="Relative workspace path to file")],
) -> dict:
    """Delete a file. Requires human approval. Directories not supported."""
```

Nur Dateien, keine Verzeichnisse. `destructiveHint: true`.

---

## Governance-Flows

| Tool-Typ | Flow |
|----------|------|
| Read (list, tree, read_*, search_content) | `check_access(client, action, path)` → Session-Gate → Execute → Audit |
| Write (write, append, edit, delete, move) | `check_access(client, action, path)` → Zone-Policy → pending_confirmation → Poll → Audit |
| Edit dry_run | `check_access(client, "edit", path)` → Session-Gate only → Execute preview → Audit (als dry_run markiert) |

---

## Architektur-Notizen

**Read-Flow Helper:** Wenn nach WP-2/3/4 drei oder mehr Read-Tools denselben Session-Gate + Audit Flow haben, wird ein shared Helper in `mcp_adapter.py` extrahiert. Kein Copy-Paste von achtmal derselben Governance-Logik.

**ToolAnnotations Verifikation:** Falls FastMCP die Annotations per API reflektierbar macht → mindestens ein Smoke-Test der prüft, dass die registrierten Tools korrekte Annotations tragen. Falls nicht reflektierbar → manuelle Verifikation via MCP Inspector.

---

## Work Packages — Implementierungsreihenfolge

Strategie: **Einfach → Mittel → Komplex.** Schnelle Wins zuerst.

### Tranche 1: Sofort (2.20b Kern)

| Reihenfolge | WP | Tool | Komplexität | ~Tests |
|---|---|---|---|---|
| 1 | WP-0a | ToolAnnotations (alle Tools) | Einfach | 0 |
| 2 | WP-0b | Test-Reorganisation (conftest + split) | Mittel | 0 (Migration) |
| 3 | WP-1 | `access_list` Size-Feld | Einfach | ~2 |
| 4 | WP-2 | `access_tree` | Einfach | ~7 |
| 5 | WP-3 | `access_read_multi` | Einfach | ~6 |
| 6 | WP-4 | `access_search_content` | Mittel | ~10 |

### Tranche 2: Danach entscheiden

| Reihenfolge | WP | Tool | Komplexität | ~Tests |
|---|---|---|---|---|
| 7 | WP-5 | `access_edit` | Komplex | ~15 |
| 8 | WP-6 | `access_delete` | Mittel | ~8 |

---

## Test-Reorganisation (WP-0b)

### Problem

`test_mcp_adapter.py` ist 33KB mit ~30 Tests in einer einzigen Klasse. Kein `conftest.py`.

### Lösung: Split nach Domäne + Shared Fixtures

```
Gepetto/EC/file_service/tests/
├── conftest.py                          # NEU: Shared fixtures
├── test_file_ops.py                     # Bestehend — bleibt
├── test_write_executor.py               # Bestehend — bleibt
├── test_http_adapter.py                 # Bestehend — TODO: analog splitten
├── test_mcp_reads.py                    # NEU: list, read_preview, read_tail, read_range
├── test_mcp_writes.py                   # NEU: write, append
├── test_mcp_governance.py               # NEU: session, zone deny, JIT reload, polling
├── test_mcp_tree.py                     # NEU: WP-2
├── test_mcp_read_multi.py              # NEU: WP-3
├── test_mcp_search_content.py          # NEU: WP-4
├── test_mcp_edit.py                     # NEU: WP-5
└── test_mcp_delete.py                   # NEU: WP-6 (deferred)
```

### Testplan

| WP | Neue Tests | Kumuliert (ab 249) |
|----|-----------|-------------------|
| WP-0a | 0 | 249 |
| WP-0b | 0 (Migration) | 249 |
| WP-1 | ~2 | ~251 |
| WP-2 | ~7 | ~258 |
| WP-3 | ~6 | ~264 |
| WP-4 | ~10 | ~274 |
| WP-5 | ~15 | ~289 |
| WP-6 | ~8 | ~297 |

---

## Voraussetzung

WP-0a klärt als erstes ob FastMCP 2.14.0 den `annotations` Parameter im `@mcp.tool()` Decorator unterstützt. Falls nicht → Version-Upgrade oder Workaround ermitteln.
