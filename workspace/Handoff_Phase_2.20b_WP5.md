# Handoff — Phase 2.20b WP-5 `access_edit` Implementation

## Kontext

Du bist Claude und arbeitest mit Mirko (Gepetto) an **Gepetto OS**. Phase 2.20b: MCP Toolset Erweiterung. Tranche 1 (WP-0a bis WP-4) ist abgeschlossen. Du implementierst jetzt **WP-5: `access_edit`** — das komplexeste Tool der Phase.

Branch: `feature/2.20-target-structure` im Gepetto Repo.

## Schlüsseldokumente (LIES DIESE ZUERST)

1. `D:\Lab\workspace\master.md` (v1.10.4) — Projektregeln, aktueller Stand
2. `D:\Lab\workspace\Phase_2.20b_MCP_Toolset_Concept.md` (v1.0.0) — Approved Konzept
3. `D:\Lab\workspace\Phase_2.20b_Tranche2_WP5_WP6_Plan.md` (v1.1) — **DETAILPLAN für WP-5 + WP-6, Triangle Review approved**
4. `D:\Lab\workspace\MCP_Tool_Rules.md` — Docstring-Standard für MCP Tools

## Zustand nach Tranche 1

| Metrik | Wert |
|--------|------|
| MCP Tools | 9 (7 Read + 2 Write) |
| Tests | 276 passed (Config 30 + EC 164 + M2 82) |
| Branch | `feature/2.20-target-structure` |

## Quelldateien für WP-5

| Datei | Pfad | Was ändern |
|-------|------|------------|
| File Ops | `Gepetto/EC/file_service/file_ops.py` | `EditOperation` dataclass, `edit_file()`, `_generate_diff()`, size/binary guards |
| MCP Adapter | `Gepetto/EC/file_service/adapters/mcp_adapter.py` | `handle_edit()` (dual flow: dry_run + write), input validation, tool registration |
| Access Service | `Gepetto/EC/file_service/access_service.py` | Add `"edit"` to file-exists check |
| Policy Engine | `Gepetto/M2/policy/policy_engine.py` | Add `"edit": "write"` to action_map |
| Tests | `Gepetto/EC/file_service/tests/test_mcp_edit.py` | ~16 neue Tests |

## WP-5 Kerndesign (aus Triangle Review)

### Architektur
- **Layer 1** (`file_ops.py`): `edit_file()` — pure Logik, schreibt NICHT auf Disk. Validiert, berechnet `content_after`, generiert Diff.
- **Layer 2** (`mcp_adapter.py`): `handle_edit()` — Governance. Zwei Flows:
  - `dry_run=True`: `check_access("read_preview", path)` → Session-Gate → Preview zurück
  - `dry_run=False`: `check_access("edit", path)` → Validation → `create_request(content=content_after)` → Poll
- **Layer 3** (`main()`): Tool-Registration mit ToolAnnotations

### Kritische Regeln
- **Multiple matches = FEHLER.** `old_text` muss unique sein.
- **Alle Edits atomar.** Validation-Fehler in einem Edit → ALLE abgelehnt.
- **Plain-text only.** Kein Regex.
- **Max 1MB.** Dateien über 1MB → Fehler.
- **Binary check.** Binärdateien (Null-Byte) → Fehler.
- **Validation VOR pending_confirmation.** Fehlerhafte Edits erzeugen keinen pending Request.

### dry_run Governance-Shortcut
> Pragmatic governance reuse for Phase 2.20b: dry-run previews use the existing `read_preview` access path to enforce session gating without introducing a separate preview action into the policy model. Audit entries distinguish via `tool: "access_edit"` + `dry_run: true`.

### Input-Typ
- **Preferred:** Typed Pydantic-Modell in Tool-Signatur (prüfen ob FastMCP das kann)
- **Fallback:** `list[dict]` + strikte Validation am Adapter-Eingang

## Commits (3-er Split)

```
feat(file-ops): add edit_file with atomic validation, diff, and size guard (WP-5a)
feat(mcp): add access_edit tool with dry_run and governance flows (WP-5b)
test(mcp): add 16 tests for access_edit (WP-5c)
```

## Empfohlener Start

1. Lies `master.md` + `Phase_2.20b_Tranche2_WP5_WP6_Plan.md`
2. Lies `file_ops.py` (dort einfügen: `EditOperation`, `edit_file()`, `_generate_diff()`)
3. Starte mit WP-5a: Core-Logik in `file_ops.py`

## Workflow-Regeln (Reminder)

- **Mirko führt alle Git-Befehle aus.** Claude gibt exakte Copy-Paste-Befehle.
- **Commit-Format:** `type(scope): description`, `--no-verify`
- **Test-Befehl:** `.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 -v`
- **Neue MCP Tools:** Nach `Workspace/MCP_Tool_Rules.md` Standard erstellen
- **Research:** Web-Recherche NUR durch Perplexity/Gemini. Claude nutzt NICHT web_search/web_fetch für Research.
- **Escalation:** Konzeptionelle Änderungen → Mirko fragen, nicht eigenständig entscheiden
- **Keine Dateien erstellen ohne vorherige Diskussion und Approval**

## Was NICHT in dieser Session machen

- WP-6 (`access_delete`) — blocked auf Live-Test + content=None Gate
- Read-Flow Helper Refactoring — deferred
- Merge/Tag — erst nach WP-5 + Live-Test
