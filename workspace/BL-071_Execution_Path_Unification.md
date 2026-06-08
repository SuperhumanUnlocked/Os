# BL-071 — Konzept: Execution-Pfad-Unifizierung

**v0.3** · Konzept-Triangle approved (ChatGPT + Gemini: Freigabe mit Änderungen, eingearbeitet) · persistiert in AP-0
**Type:** REF · **Scope:** CROSS (M² Router ↔ EC file_service) · **Branch:** feature/bl-071 · **Sequence:** nach BL-070 (✓), vor BL-072

---

## 1. Kontext & Ziel

Dieselbe logische Write-Operation läuft heute auf zwei Execution-Wegen (auto direkt via `file_ops` im Router, pending via Hub→`WriteExecutor`). Drift-Quelle: Mutations-Mechanik doppelt, edit→write dreifach, Exception-Mapping in zwei Vokabularen. Ziel: **ein** Execution-Core in EC, dünne Adapter für die zwei Aufrufer-Welten (Hub-Event vs. Router-Content).

**Nicht-Ziel:** Wire-Vokabular-Konsolidierung (→ BL-05Z), Router-Split >1000 LOC (→ BL-072), Approval-Workflow-Unification (→ BL-072). BL-071 ändert **keine** äußere Action-Semantik und kein Response-Vokabular am Wire.

---

## 2. IST (verifiziert per Coderead, 2026-06-08)

**Zwei Pfade unter `route_write` (`operation_router.py:575`):**
- `allow` → `_dispatch_auto_approve_write` (648): resolved selbst, ruft **direkt** `file_ops.write_file/append_file/delete_file`. Kein pre-hash. Exception→Router-Vokabular (siehe Mapping §3.4).
- `pending_confirmation` → `_dispatch_pending_write` (722): staged via `confirmation_hub.create_request`.
- edit: `_dispatch_edit` (824) materialisiert `content_after` via `file_ops.edit_file` (pure), dann Zweig 4a (`allow`, direkter write) / 4b (`pending`, staged).

**Executor & Aufruf:**
- `WriteExecutor.execute(request)` (`write_executor.py:64`): P0 resolve → P1 target-pre-hash → P2 mutate. Liest `payload_file`, **nie `payload_hash`** (Hub-Sache). edit→write_file an einer Stelle.
- Einziger Caller: `confirmation_hub.py:352`. Event von `_record_to_executor_event` (616) aus dem PendingRecord gebaut. Hub übersetzt Executor-Result → `OperationResult` (354–410).

**Wiring:** `WriteExecutor(file_ops=...)` in `access_service.py:282`, in den Hub injiziert. `OperationRouter.__init__` (`:326`) nimmt `access_service, file_ops, confirmation_hub` — **keinen WriteExecutor**. Konstruiert: `http_adapter.py:82` + `:245`, `mcp_adapter.py:156`, + Test-Fixtures.

**Probe-2:** `payload_hash`-Konsumenten nur in der Pending-Lineage (`pending_writes`-Row, `_record_to_executor_event`, `PendingRequestDetailDTO.payload_hash` — bereits `Optional`). Kein Post-Exec-Listener, den der auto-Pfad speist → auto ohne `payload_hash` sicher.

---

## 3. Plan — Option C (Execution-Core + Adapter)

**Begründung (Options-Triangle):** Der EC-`WriteExecutor` bleibt workflow-agnostisch. A (`payload_file XOR content`) zwingt M²-Aufrufer-Wissen in EC; B (synthetic Temp-File) zahlt I/O im latenzkritischen auto-Pfad. C trennt: ein content-agnostischer Core, zwei Adapter als Übersetzer.

### 3.1 Execution-Core (`_execute_core`)
Macht **P0 resolve + P1 pre-hash + P2 mutate** — vollständiger Execution-Weg, nicht nur Mutation. Nimmt `action`, `path`, `current_client_root`, `content: str | None`, `target_pre_hash: str | None`. Resolve passiert hier (nicht in den Adaptern → kein doppeltes resolve). P1 wird übersprungen, wenn `target_pre_hash is None`. edit→write-Mapping lebt **hier, einmalig**. Kennt weder Hub noch Router noch payload_file/payload_hash.

### 3.2 Adapter
- **`execute_from_event` (pending):** = heutige `execute()`-Logik. Liest content aus `payload_file` in den Speicher, reicht `current_client_root` + `target_pre_hash` aus dem Event durch, ruft den Core. **Temp-File-Read + anschließendes Cleanup bleiben hier.** `_record_to_executor_event` **bleibt im Hub** — der Executor kennt nur die fertige Event-Shape, nie PendingRecord.
- **`execute_from_content` (auto):** nimmt content-in-memory, `target_pre_hash=None`, ruft den Core. Kein Temp-File, keine Hash-Berechnung.

### 3.3 ExecutorResult-Contract (Core-Rückgabe)
```
success (write/append/edit):  { status: "success", bytes_written: int }
success (delete):             { status: "success", action: "delete", bytes_deleted: int }
error:                        { status: "error",
                                failure_class: "integrity" | "domain",
                                reason_code: "path_validation" | "file_not_found"
                                            | "is_directory" | "operation_failed",
                                error: str,            # human-readable
                                details: dict }        # optional (z.B. pre-hash expected/actual)
```
**Erweiterung ggü. heute:** `reason_code` (typisiert) wird neu eingeführt. Heute trägt der auto-Pfad diese Granularität implizit über den Python-Exception-Typ; der Core fängt die Exceptions und klassifiziert sie in `reason_code`, damit **beide Adapter Felder statt Strings konsumieren** (kein Substring-Parsing). `failure_class` bleibt für den Hub (`integrity`/`domain`); `reason_code` für den Router.

### 3.4 Router-Anbindung + Mapping
`_dispatch_auto_approve_write` und `_dispatch_edit`-4a rufen `execute_from_content` statt `file_ops.*`. Direkter `file_ops`-Schreibaufruf fällt im selben Commit. Der Router-Adapter mappt das Core-Result → `RoutedWriteResult`:

| Core-Result | Router-outcome | reason | diagnostics |
|---|---|---|---|
| `status=success` | `success` | — | `data=raw` |
| `error, reason_code=path_validation` | `denied` | `_R_PATH_VALIDATION_ERROR` | `race_after_access_check=True` |
| `error, reason_code=file_not_found` | `denied` | `_R_FILE_NOT_FOUND` | `race_after_access_check=True` |
| `error, reason_code=is_directory` | `denied` | `_R_IS_DIRECTORY` | `race_after_access_check=True` |
| `error, reason_code=operation_failed` | `error` | `_FC_OPERATION_FAILED` | `details` |
| `error, failure_class=integrity` | `error` | `_FC_OPERATION_FAILED` | (defensiv: in auto unerreichbar, da `target_pre_hash=None` — definiert gemappt, nie ungefangen) |

Das heutige `denied`/`race_after_access_check`-Verhalten bleibt damit byte-genau erhalten. Hub-seitiges Mapping (Core-Result → `OperationResult`) bleibt unverändert (konsumiert `failure_class`).

### 3.5 edit-Semantik
Router materialisiert `content_after` weiterhin (Diff für Approval, Router-Verantwortung), übergibt `action="edit"` + `content_after` an `execute_from_content`. Der Core mappt edit→write_file. **`action="edit"` bleibt als requested action erhalten** (Diagnostics/Audit/Tests sehen weiter den Edit-Ursprung); technisch ist die Mutation ein materialized write. BL-071 ändert keine äußere Action-Semantik.

### 3.6 Vertragsentscheidung (fixiert): α
Der Router bekommt den **Execution-Adapter-Contract als vierte Konstruktor-Dependency** (`execute_from_content`). Begründung: ehrliche, sichtbare Abhängigkeit (Interface First); Unit-Tests mocken den Executor direkt statt einen ganzen `AccessService`. **β verworfen** (Zugriff via `access_service.write_executor` = verstecktes Durchgreifen, Law-of-Demeter-Verletzung, M² kriecht durch EC-Objektgraphen).

---

## 4. AP-Schnitt

| AP | Inhalt | Gate |
|----|--------|------|
| **AP-0** | Branch `feature/bl-071` + dieses Konzept persistieren. | — |
| **AP-1** | `WriteExecutor`: `_execute_core` (P0+P1+P2, `reason_code`) extrahieren; `execute_from_event` (= heutige `execute()`-Logik inkl. payload_file-Read + Cleanup) + `execute_from_content`. `_record_to_executor_event` **bleibt im Hub**; Hub-Caller (`confirmation_hub.py:352`) auf `execute_from_event` umstellen — **selber Commit**. `test_write_executor.py` + `test_confirmation_hub.py` anpassen. file-rein. | Full-Suite grün |
| **AP-2** | Router: `WriteExecutor` als 4. Dependency (3 Prod-Konstruktoren + Fixtures), `_dispatch_auto_approve_write` + `_dispatch_edit`-4a auf `execute_from_content`; direkter `file_ops`-Schreibaufruf fällt **selber Commit**; Mapping-Tabelle §3.4 implementieren; Invariant-Kommentar `target_pre_hash=None`. Router-Write-Tests anpassen. | Full-Suite grün |
| **AP-3** | Test-Konsolidierung (Detail §6). | Full-Suite grün |
| **AP-last** | Live-Smoke (§6, Pflicht-Minimum). Merge `--no-ff`. master.md §6 + Card aktualisieren, Handoff. | Smoke grün |

**Schnitt-Logik:** AP-1 additiv bis auf den Hub-Caller (gleicher Commit → kein toter Pfad). AP-2 schaltet den auto-Pfad um, droppt den direkten `file_ops`-Write. Jeder AP einzeln Full-Suite-gated (master.md §2).

---

## 5. Affected Files

- `Gepetto/EC/file_service/write_executor.py` — `_execute_core` + `execute_from_event` + `execute_from_content` (AP-1)
- `Gepetto/M2/flow/confirmation_hub.py` — Caller `execute()` → `execute_from_event` (AP-1; `_record_to_executor_event` unverändert)
- `Gepetto/M2/flow/operation_router.py` — 4. Dependency, auto-Pfad → Content-Adapter, `file_ops`-Write-Drop, Mapping §3.4 (AP-2)
- `Gepetto/EC/file_service/adapters/http_adapter.py` (`:82`, `:245`), `Gepetto/EC/file_service/adapters/mcp_adapter.py` (`:156`) — Router-Konstruktor (AP-2)
- `Gepetto/EC/file_service/tests/test_write_executor.py` — Core-/Adapter-Tests (AP-1, AP-3)
- `Gepetto/M2/flow/tests/test_confirmation_hub.py` — Caller-Anpassung (AP-1)
- `Gepetto/M2/flow/tests/test_operation_router_write.py` (+ skeleton/poll/read wegen Konstruktor-Signatur) — auto-dispatch → Contract (AP-2, AP-3)

---

## 6. Invarianten, Tests & Smoke

**Invariant-Kommentar (AP-2, am `execute_from_content`/`None`-Aufruf):** auto-Writes laufen synchron nach der Access-Decision; kein Approval-/Queue-Fenster → kein `target_pre_hash`. Wird der Pfad je async/queued/retried, muss der Caller einen pre-hash liefern.

**Test-Split (AP-3):**
- *Router-Test behält:* `allow` ruft `execute_from_content`; `pending` ruft `create_request`; Router ruft **kein** `file_ops.write/append/delete` direkt; Mapping ExecutorResult → `RoutedWriteResult` (alle Zeilen §3.4); edit-auto übergibt materialized `content_after`.
- *Executor-Test übernimmt:* write/append/delete-Mutation; edit→write; resolve-fail; file-not-found / is-directory; pre-hash present/absent/mismatch.
- *Integrationstest ergänzt:* write-new auto → `None`; write-new pending → staged `None`; existing-file pending → staged hash gesetzt; auto + pending erzeugen bei gleichem content dieselbe finale Datei. (Schließt die additive L4-Lücke `write-new→None`.)
- Test-Drops nur nach Coverage-Map-Abgleich (keine Lösch-Orgie).

**Live-Smoke (AP-last):**
- *Pflicht-Minimum:* write auto · edit auto · write pending · delete pending (lokales Modell, Tool-Feedback- + Approval-Pfad real verifiziert).
- *Optional:* append/delete auto · append/edit pending.

Full-Suite **1880 grün** als Gate jedes AP.

---

## 7. Handoff-Anker

- **Bootstrap-Reads:** dieses Konzept, master.md §6, BacklogMaster BL-071-Card.
- **Test-Command:** master.md §3 Golden Path (Full-Suite, nicht scoped) als Commit-Gate jedes AP.
- **Stand bei AP-0-Abschluss:** Branch `feature/bl-071` offen, Konzept persistiert. Nächster Schritt: AP-1 (Execution-Core + zwei Adapter, Hub-Caller-Umstellung im selben Commit) — wartet auf Go.
