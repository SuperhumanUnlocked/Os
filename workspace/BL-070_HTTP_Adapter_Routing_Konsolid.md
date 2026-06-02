# BL-070 — HTTP-Adapter Routing-Konsolidierung in M² Hub

**Branch:** `feature/bl-05y` (Sammel-Container; BL-070 ist letzter BL darauf, kein Folge-BL nutzt den Branch weiter)
**Type:** ARCH — berührt Authz-Architektur (AP-B) und Hub-Boundary (AP-A)

---

## 1. Kontext & Ziel

BL-058 hat die **MCP-Seite** der Adapter-Konsolidierung geliefert: `OperationRouter` (`Gepetto/M2/flow/operation_router.py`) ist der M²-Routing-Knoten mit `route_read` / `route_write` / `route_poll`. Jede Methode kapselt die vollständige Routing-Sequenz und gibt ein strukturiertes `Routed*Result` zurück; der MCP-Adapter ist dünn (ruft `route_*`, serialisiert, pollt transport-spezifisch).

BL-070 ist die **symmetrische HTTP-Seite**. Der HTTP-Adapter (`http_endpoints_fileops.py`) zeigt das Vor-BL-058-Muster: jeder der 11 Endpoints dupliziert die volle Routing-Sequenz inline.

BL-058 OQ-1 ist entschieden: Routing lebt in `M2/flow/`. AP-4 OQ-1 hält fest: *"HTTP-Adapter symmetrisch in BL-070. Pro Adapter-Prozess eine Router-Instanz, geteilter SQLite-Zustand."*

**Drei Krankheiten in einem BL:** (1) HTTP-Thinness (Kern), (2) Worker-Authz-Lücke, (3) Action-Klassifikation verstreut. Nicht-Scope: Approval-Workflow-Unification → BL-072, Router-LOC-Refactor → BL-072, Strang-4-Execution-Pfad → BL-071.

---

## 2. IST-Analyse

### 2.1 HTTP-Thinness (Strang 1)

`http_endpoints_fileops.py` (781 Zeilen, 11 Endpoints). Jeder Read-Handler dupliziert inline:

```
extract_client_id → validate_client_id_for_ip → svc.check_access(...)
→ if decision.status != "allow": decision_to_http(...)
→ svc.get_client_limits(...) → try: svc.file_ops.X(...)
→ except PathValidationError / FileNotFoundError / Exception
```

Write-Handler (`access_write` / `access_append` / `access_edit` / `access_delete`) tragen zusätzlich die auto-approve-vs-pending-Fork inline. `route_read` / `route_write` kapseln die Sequenz inkl. Fork bereits.

### 2.2 Worker-Authz-Lücke (Strang 2)

`worker_authorized` ist eine voll existierende Authz-Capability: eigene Spalte in `clients` (`migrations/001_initial_schema.sql:29`, `INTEGER NOT NULL DEFAULT 0` — ohne `CHECK (... IN (0,1))`-Constraint, anders als `read_auto_approve`/`write_auto_approve`/`visible_in_ui`/`allow_full_file`), Feld in `ClientGovernance` (`models.py:49`), gelesen in `store.py:133`, via CLI exponiert. Im Seed (`seeds/001_all_slots.sql`) gesetzt für zwei Slots: `internal_0` (Bootstrap-Admin "Gepetto_UI", `visible_in_ui=0`, trägt alle drei Admin-Rollen `worker`+`gov`+`registry`) und `internal_2` (reiner Worker). **Aber kein Endpoint prüft sie.** Worker ist eine Capability, kein fest verdrahteter Slot.

Bug: `http_common.extract_and_validate_ops_client` gated alle `/ops/*` auf `governance_authorized`. Worker (`authz=worker`, kein `gov`) fällt durch → kann seinen eigenen pending request nicht über `GET /ops/pending/{id}` lesen.

`/ops/pending/*`-Endpoints sind bereits dünn (BL-05Y AP-4 hat sie auf Hub-Konsum + `OperationResult` umgestellt). Hier wird nur Authz angefasst, nicht Routing.

### 2.3 Action-Klassifikation verstreut (Strang 3)

Fünf hardcoded Stellen (Konsistenz nur per `# Keep in sync`-Kommentar):

1. `VALID_ACTIONS` frozenset — `access_service.py:98` (12 Einträge inkl. `edit_dry_run`)
2. `is_read_action` Tuple — `access_service.py:1202`
3. Write-Branch Tuple `("write","append","edit","delete")` — `access_service.py:1287`
4. MCP-Tool-Decorators — `mcp_adapter.py`, 11× `@mcp.tool(annotations=ToolAnnotations(...))`
5. HTTP-Endpoint-Routes — `http_endpoints_fileops.py`, 11× `@router.post(...)`

Plus BL-058-Inline-Param-Mapping im Router (`_READ_PARAM_TYPES` / `_WRITE_PARAM_TYPES`).

**Designrelevante IST-Befunde:**

- **`action_name → file_ops.method` ist NICHT 1:1.** `edit_dry_run` und `edit` mappen beide auf `file_ops.edit_file` (verschiedene Routing-Pfade: edit_dry_run via `route_read`, edit via `route_write`). Konsequenz: `file_ops_method`-Beziehung lebt **nicht** in der Registry, sondern bleibt in den Router-Dispatch-Helpern.
- **`read_multi` ist im Router heute deferred** (`operation_router.py:114, 362-363, 440, 474-478, 613`): `route_read("read_multi")` returnt explizit `outcome=error, failure_class=_FC_UNSUPPORTED_ACTION, reason=_R_READ_MULTI_DEFERRED`. HTTP-Handler muss aggregieren.
- **MCP-Tools sind decorierte Closures mit typisierter Signatur** (FastMCP-Schema-Inferenz). Annotations-Daten leben im `mcp_adapter.py` als statisches Mapping, **nicht in der M²-Registry** (Layering: M² darf keine MCP-Framework-Typen kennen).

---

## 3. Lösung — vier AP-Cluster, Reihenfolge C0 → C → A → B

AP-C0 stellt eine im Drift verlorene Whole-File-Read-Fähigkeit wieder her (additiv, ungeguarded) und schafft die Voraussetzung, dass `read` in AP-C ein funktionales Registry-Member wird — ohne Löschung, ohne Sonderfall. AP-C ist danach schlankes Klassifikations-Fundament. Mit drei Feldern in ActionSpec (siehe AP-C.1) klein genug, dass es vor AP-A keine Risiko-Inflation darstellt.

### AP-0 — Branch

Kein neuer Branch. `feature/bl-05y` (Sammel-Container). BL-070 ist der letzte BL auf diesem Branch — nach `--no-ff`-Merge in `master` wird der Sammel-Container nicht weitergenutzt.

### AP-A-0 — Prerequisites: Router-Vokabel-Enumeration & Renderer-Tabelle

**Mini-Gate vor AP-A.1.** Bevor HTTP-Handler dünn werden, muss die `Routed*Result → HTTP`-Übersetzung gegen die echten Router-Vokabeln gebaut werden.

**Aufgabe:**
1. Aggregiere aus `operation_router.py` alle `outcome`-Werte (`success`/`denied`/`pending_confirmation`/`error`), alle `_R_*`-Reason-Konstanten und alle `_FC_*`-Failure-Class-Konstanten.
2. Verifiziere durch Code-Suche, an welchen Stellen jede Kombination konstruiert wird.
3. Finalisiere die Renderer-Tabelle unten gegen das Aggregat. TBDs auflösen.

**Finalisierte Mapping-Tabelle (AP-A-0 — gegen `operation_router.py` + `access_service.py` verifiziert):**

Primärer Diskriminator ist `outcome`. `reason` differenziert `denied`, `failure_class` differenziert `error`. (`outcome`, `failure_class` und `reason` sind im Router orthogonale Felder: `failure_class` erscheint ausschließlich auf `outcome=error`, `denied` trägt nie `failure_class` sondern `reason`.)

| `outcome` | Diskriminator | HTTP Status | Body-Shape |
|---|---|---|---|
| `success` | — | 200 OK | `{status:"success", data:...}` |
| `pending_confirmation` (write) | — | **202 Accepted** | `{status:"pending", request_id:...}` |
| `session_required` (read) | `reason=no_active_session_pending_approval` | **202 Accepted** | `{status:"session_required", meta:{request_created, requested_at, poll...}}` |
| `denied` | `reason=session_request_recently_denied` | 403 Forbidden | `{status:"denied", reason, meta:{retry_after_seconds}}` |
| `denied` | `reason=workspace_boundary_violation` / `no_workspace_assigned` | 403 Forbidden | `{status:"denied", reason}` |
| `denied` | `reason=file_not_found` / `path_not_found` / `not_a_file` / `not_a_directory` / `is_directory` | 403 Forbidden | `{status:"denied", reason}` |
| `denied` | `reason=unknown_client` / `unoccupied_slot` / `unknown_action` | 403 Forbidden | `{status:"denied", reason}` |
| `error` | `failure_class=edit_invalid` / `edit_validation_failed` | **422 Unprocessable Entity** | `{status:"error", edit_details:[...]}` |
| `error` | `failure_class=s1_unavailable` / `limits_unavailable` / `hub_unavailable` / `hash_unavailable` | 503 Service Unavailable | `{status:"error", reason}` |
| `error` | `failure_class=unsupported_action` | 400 Bad Request | `{status:"error", reason}` |
| `error` | `failure_class=operation_failed` / `access_decision_error` / `action_param_mismatch` / `unexpected_pending_on_read` / `unexpected_session_required_on_write` | 500 Internal Server Error | `{status:"error", reason}` |
| `error` | unmapped `failure_class` (defensiver Default) | 500 Internal Server Error | `{status:"error", reason}` |

**Status-Code-Begründungen:**
- **Pending → 202 Accepted**: HTTP-Semantik präzise ("Anfrage akzeptiert, noch nicht abgeschlossen"). Body-Shape (`{status:"pending"}`) bleibt — Adapter-Symmetrie meint Body, nicht Status-Code. Client-Kompat (heutige Clients prüfen 2xx generisch, nicht hartcodiert `==200`) wird in AP-Z Smoke verifiziert.
- **session_required → 202 Accepted**: Bewusste Symmetrieentscheidung. `session_required` (read) ist der funktionale Spiegel von `pending_confirmation` (write): die Anfrage ist nicht abgelehnt, sondern ein asynchroner Session-Workflow wurde initiiert (`request_created=True`), der Client pollt bis zur Operator-Entscheidung. 403 wäre eine Falschaussage (keine Ablehnung), 409 unnötig schief. Abgegrenzt von `session_request_recently_denied` (echtes `denied` mit `retry_after_seconds` → 403).
- **not_found-Familie → 403 Forbidden (nicht 404)**: Bewusste Abweichung von REST-Purismus. Der Router klassifiziert `file_not_found`/`path_not_found`/`not_a_file`/`not_a_directory`/`is_directory` als `outcome=denied` mit `reason`, nicht als `error`. Der HTTP-Renderer deutet die Router-Semantik nicht um (denied → 403, einheitlich). Zusätzlich Anti-Enumeration: einheitliches 403 verhindert Filesystem-Enumeration über Status-Code-Differenzen. Der exakte Grund (`file_not_found` etc.) bleibt im JSON-Payload erhalten — semantische Klarheit ohne Status-Code-Leak.
- **edit_invalid → 422 Unprocessable Entity**: Validierungs-Fehler darf keinen 200 OK liefern. Body-Shape unverändert.
- **unsupported_action → 400 + defensiver 500-Default**: Der Renderer ist eine reine Funktion `Routed*Result → HTTP` und darf keinen `failure_class`-Wert ohne Mapping haben. `read_multi` wird im Aggregator-Handler (AP-A.2) abgefangen, bevor `route_read("read_multi")` je aufgerufen wird; das 400-Mapping ist defensiver Fallback, falls eine nicht-routbare Action den Renderer doch erreicht. Jede unbekannte `error`-failure_class fällt auf 500 zurück — kein "sieht das nie"-Loch.

### AP-C0 — Drift-Repair: Whole-File-Read wiederherstellen (`read`)

**Precondition vor AP-C. Additiv, ungeguarded** — kein Behavior-Guard, AP-C0 fügt bewusst eine Fähigkeit hinzu; der Guard greift erst ab AP-C.

**IST-Befund:** `read` ist in `access_service.py` als gültige Read-Action vollständig klassifiziert (`VALID_ACTIONS` Z.98, `is_read_action` Z.1202), hat aber **keine Execution-Seite**: keine `file_ops`-Methode, kein Router-Eintrag, kein Adapter-Tool. Drift — die monolithische „lies die Datei“-Operation wurde in `read_preview`/`read_tail`/`read_range` zerlegt, die Governance-Klassifikation von `read` blieb, die Ausführung verschwand. Heute liest man eine ganze Datei nur als Workaround über `read_preview` mit großem `lines`-Wert (nutzbar nur, weil `max_lines=0=unlimited` im Seed).

**Designentscheidung (kein Gate):** Das Governance-Modell ist binär — read vs. write, Read unterscheidet sich nur im Session-Workflow, unter Auto-Approve sind beide identisch. Es kennt keine Unterscheidung *innerhalb* von Read. Ein Whole-File-Read ist darum keine privilegiertere Read-Variante, sondern eine gewöhnliche Read-Action. Kein Extra-Gate; `read_file` läuft über denselben Read-Session-Workflow wie preview/tail/range.

- **C0.1** `file_ops.read_file(path, limits)`: liest alle Zeilen, respektiert `max_bytes` (Truncation-Marker wie bei allen Reads), ignoriert `max_lines` (das *ist* der Sinn von „ganze Datei“; `max_lines` bleibt der Pagination-Knopf für preview, `max_bytes` der harte Sicherheits-Deckel). Spiegelt `read_preview` minus Zeilen-Slicing.
- **C0.2** `ReadFileParams(ReadParams)` mit `path: str` in `operation_router.py`.
- **C0.3** `operation_router`: `"read" → ReadFileParams` in `_READ_PARAM_TYPES` + Dispatch-Zweig in `_dispatch_read` (`self._file_ops.read_file(params.path, limits)`).
- **C0.4** `mcp_adapter`: Tool `access_read(path)` + `handle_read` (ruft `route_read("read", ReadFileParams(path))`, rendert wie die anderen Read-Tools).
- **C0.5** Tests: `file_ops.read_file`-Unit (voller Read + byte-Truncation), `route_read("read")`-Routing, MCP-`access_read`.

**Kein `access_service`-Touch:** `read` ist dort bereits als Read klassifiziert — nur die Execution-Seite fehlte.

**Kein HTTP-Touch hier:** der dünne HTTP-Read-Handler für `read` entsteht in AP-A zusammen mit der Umstellung aller Read-Handler auf `route_read`.

**Schema-Hygiene-Notiz (`allow_full_file`):** Die Spalte `allow_full_file` (`clients`, `migrations/001_initial_schema.sql:20`, `INTEGER NOT NULL DEFAULT 0 CHECK IN (0,1)`) war offensichtlich als Gate für genau diese Whole-File-Fähigkeit gedacht, überlebte aber den Drift, während die Action verschwand. Mit der Kein-Gate-Entscheidung (Binär-Modell) gatet sie nichts und widerspricht dem read/write-Modell — bestätigte Drift-Residue. **Nicht in AP-C0 migrieren** (Schema-Migration mit CHECK-Constraint, eigener Lifecycle). Dockt als Schema-Hygiene-Kandidat in BL-062 III.

### AP-C — Action-Registry (`M2/flow/`)

**Behavior-Guard:** AP-C ist reine Klassifikations-Substitution. Keine semantische Verhaltensänderung erlaubt. Wenn Tests rot werden, muss die Ursache reine Referenz-/Import-/Registry-Umstellung sein. Jede semantische Drift stoppt AP-C, bevor sie committed wird. Ziel ist Code-Konsolidierung bei identischem Verhalten.

**Atomarer Commit:** C.1 + C.2 + C.3 + C.4 + C.5 zusammen, damit keine Adoption-Drift zwischen Konsumenten entsteht.

- **C.1** `ActionSpec`-Dataclass + Registry-Modul (`Gepetto/M2/flow/action_registry.py`). Drei Felder:

  ```python
  @dataclass(frozen=True)
  class ActionSpec:
      name: str
      category: ActionCategory  # READ | WRITE
      params_type: type[BaseParams]
  ```

  Bewusst ausgelassen:
  - `mcp_annotations` — Layering: M²/flow darf keine MCP-Framework-Typen kennen. Annotations leben im Adapter (C.4).
  - `file_ops_method` — Mapping nicht 1:1 (siehe §2.3), würde Layering brechen (Callable: M²→EC Import) oder string-dispatch erzeugen. Dispatch bleibt in Router-Helpern.
  - `requires_confirmation` — tautologisch zu `category == WRITE` heute. Vorrats-Feld gegen Schema-Hygiene-Prinzip (BL-062 III).

- **C.2** `access_service.py` — drei Substitutionen via Registry-Lookup, im selben Commit:
  - `VALID_ACTIONS` (Z. 98) → `frozenset(REGISTRY.keys())`
  - `is_read_action` Tuple (Z. 1202) → `REGISTRY[action].category == ActionCategory.READ`
  - Write-Branch Tuple (Z. 1287) → `REGISTRY[action].category == ActionCategory.WRITE`

  Hardcoded Stellen + `# Keep in sync`-Kommentare fallen.

  **Registry-Key-Set & Behavior-Guard (IST-verifiziert):** Das Key-Set = die routebaren Router-Actions (inkl. `read` nach AP-C0, inkl. `read_multi`). `VALID_ACTIONS = frozenset(REGISTRY.keys())` weitet die gate-akzeptierte Menge um `read_multi` — inert: `handle_read_multi` aggregiert per-Pfad über `route_read("read_preview")`, `check_access("read_multi")` wird nie aufgerufen (verifiziert), also wird `is_read_action` für `read_multi` nie ausgewertet. `read` ist nach AP-C0 ein funktionales Member. Kein observabler Verhaltens-Shift → Guard grün.

- **C.3** Router-Param-Maps (`operation_router.py`): `_READ_PARAM_TYPES` und `_WRITE_PARAM_TYPES` → `REGISTRY[action].params_type`. Nur `params_type` aus der Registry; `file_ops_method` bleibt in den Dispatch-Helpern explizit. Inline-Maps fallen.

- **C.4** MCP-Decorators (`mcp_adapter.py`): separates statisches `_MCP_ANNOTATIONS: dict[str, ToolAnnotations]` **im Adapter**, kein Generator (FastMCP-Signatur-Inferenz bleibt intakt). 11× `@mcp.tool(annotations=_MCP_ANNOTATIONS["action_name"])`. 11 hartcodierte `ToolAnnotations(...)`-Inline-Calls fallen.

- **C.5** Registry-Konsistenz-Tests (neu, `Gepetto/M2/flow/tests/test_action_registry.py`):
  - jede registrierte Action hat unique `name`
  - jede Action hat `params_type` gesetzt
  - READ/WRITE-Partition vollständig
  - jeder MCP-Annotations-Key im Adapter entspricht einer Registry-Action (Drift-Schutz)

  **Test-only-Boundary:** Der MCP-Annotations-vs-Registry-Konsistenztest ist Test-only. M²-Runtime importiert weder MCP-Adapter noch MCP-Framework-Typen. Der Test darf den Adapter laden (Drift-Schutz), aber Production-Code in `M2/flow/` bleibt MCP-frei.

### AP-A — HTTP-Thinness (`http_endpoints_fileops.py`)

- **A.1** `OperationRouter`-Instanz im HTTP-Adapter-Bootstrap anlegen (symmetrisch zu MCP, BL-058 AP-4 OQ-1). Geteilter SQLite-Zustand, eine Instanz pro Adapter-Prozess. IST-Check vor Implementation: wo genau dockt die Instanz an (`http_adapter.py` / `http_deps.py` / `http_app_factory.py`)?

  **Lifecycle-Frage (Symmetrie zu BL-058 MCP AP-4):** Kann HTTP-AccessService/file_ops zur Laufzeit reloaden (z.B. Config-Reload via Governance-CLI)? Wenn ja: Router muss am selben Trigger neu gebaut werden, damit keine stale `file_ops`-Referenz im Router lebt. Wenn nein: statischen Lifecycle dokumentieren. Mini-IST-Check vor Implementation pflicht.

- **A.2** Read-Handler (`list`, `read_preview`, `read_tail`, `read_range`, `tree`, `search_content`) → `route_read`. Handler rendern `RoutedReadResult` via `routed_read_to_http` (neuer Renderer in `http_common.py`, siehe Mapping-Tabelle in AP-A-0).

  **`read_multi` ist Sonderfall — Aggregator-Pfad:** Router supportet `read_multi` heute nicht (deferred, siehe §2.3). Handler iteriert über die `paths`-Liste, ruft `route_read("read_preview", ...)` pro Pfad, aggregiert Ergebnisse (inkl. partieller Fehler) in die gewohnte `read_multi`-HTTP-Response-Shape.

- **A.3** Write-Handler (`write`, `append`, `delete`) → `route_write`. Auto/pending-Fork verschwindet. Renderer `routed_write_to_http`.

  **`edit` Sonderpfad:** der HTTP-Handler verzweigt anhand `dry_run`-Payload-Flag. Explizites Param-Repacking im Handler-Body — kein Verlass auf FastAPI/Pydantic-Magie aus Endpoint-Annotations. Konkret: der Handler empfängt einen generischen Request-Body, prüft `body.dry_run`, packt manuell in `EditDryRunParams` (für `route_read`) oder `EditParams` (für `route_write`) um, dann Router-Aufruf. Beide Pfade liefern strukturell kompatible Success-Shapes; Error-Shapes dürfen abweichen (dry_run hat `edit_details`, non-dry hat `executed_hash`).

- **A.4** Sweep im selben Commit: duplizierte Inline-Routing-Logik in allen 11 Handlern fällt. `decision_to_http` / `diagnostics_dict` gegrept:
  - Wenn nur noch HTTP-intern und durch neue Renderer ersetzt → droppen.
  - Wenn nach AP-A nur noch in `ops_pending`-Endpoints konsumiert und nicht intentional von AP-B benötigt: als Post-BL-070-Cleanup-Kandidat markieren (Backlog-Notiz unter BL-069).

  **Local-Cohesion-Watch:** `http_common.py` wächst durch BL-070 (drei neue Renderer + Worker-Self-Read-Funktion). Wenn nach BL-070 > 500 LOC, als Post-BL-070-Split-Kandidat markieren (Backlog-Notiz).

- **A.5** Test-Strategie: HTTP-Endpoint-Tests reduziert auf Wire-Transport (Status-Code-Mapping aus finalisierter Tabelle, Header-Extraktion, Renderer-Konsistenz für edit_dry_run vs edit, **202-Konsumtion durch Test-Clients**). Routing-Verhalten ist schon in den `route_*`-Tests des Routers abgedeckt.

### AP-B — Worker-Authz (`http_common.py`)

- **B.1** Authz-Schleuse trennen: separate Funktion `extract_and_validate_worker_self_read` parallel zur governance-Schleuse `extract_and_validate_ops_client` (bleibt unverändert). Capability-basiert, keine `if client_id == "internal_2"`-Checks im Code.

- **B.2** `GET /ops/pending/{id}`: Worker-Pfad — `client.worker_authorized=1` + Owner-Match erlaubt Read des eigenen Requests, auch ohne `governance_authorized`.

  **Owner-Match-Quelle (Anti-Spoof-Klausel):** Der Owner-Match nutzt **den im Hub-/Store-Datensatz persistierten `client_id`-Wert** des `PendingRequest`, niemals einen vom Wire-Body oder Query-Parameter gelieferten Owner. Eigentum ist eine persistierte Eigenschaft des Requests, kein client-deklariertes Feld. Match läuft konkret gegen `pending_request_store.get(id).client_id`.

  **Audit-Event (Observable Encapsulation):** Worker-Self-Read trägt ein strukturiertes Audit-Log-Event (Pfad-Entscheidung worker vs governance, Erfolg/Failure, Anti-IDOR-Sichtbarkeit). Event-Schema folgt der etablierten Audit-Konvention; `NEEDS-EPOPTIS-CONTRACT` falls noch unspezifiziert.

  **Trust-Vererbung:** `declared_client_id` aus Layer 1 (`extract_client_id`) ist die per Header übermittelte Identität, keine kryptografisch verifizierte. AP-B vererbt das Trust-Niveau der bestehenden Identitäts-Schicht (siehe BL-062 S-11), ohne es zu erhöhen oder zu senken. Verschärfung der Identitäts-Verifikation ist Sache von BL-062.

  Funktioniert capability-basiert für alle Träger (`internal_2` rein, `internal_0` dual, künftige Worker-Vergaben). Für `internal_0` redundant zum governance-Pfad, aber konsistent: falls governance versehentlich entzogen wird, bleibt der Self-Read funktionsfähig.

- **B.3** Tests:
  - (a) Pure-worker (`internal_2`) liest eigenen Request → 200.
  - (b) Pure-worker liest fremden Request → 403.
  - (c) Pure-worker liest unbekannte Request-ID → **identische Response zu (b)** (gleicher Status, gleiche Body-Shape). Anti-IDOR: kein Information-Leak, ob die ID existiert.
  - (d) Non-worker non-gov (frischer `external_1`) → 403.
  - (e) Dual-Träger (`internal_0`) liest eigenen Request → 200 via worker-Pfad; liest fremden Request → 200 via governance-Pfad.
  - (f) Worker versucht `POST /ops/pending/{id}/decision` (Approval) → 403. Selbst-Approval bleibt unmöglich.

### AP-Z — Docs + Merge

- Fact Sheets (`access-service-factsheet.md`, `M2/FACT_SHEET.md`) auf Registry + dünne HTTP-Handler + 202-für-pending aktualisieren.
- `master.md` §6: BL-070 closed, Last-Completed-Tabelle aktualisieren.
- BacklogMaster: BL-070-Card löschen (closed = deleted), BL-071 und BL-072 auf `IDEA`/ready prüfen, ggf. `diagnostics_dict`-Cleanup-Notiz + `http_common.py`-LOC-Watch unter BL-069 docken.
- **Live-Smoke:**

| Smoke | Muss enthalten |
|---|---|
| HTTP read | success + boundary denied |
| HTTP write | auto-approve (200) + pending (**202**, 2xx-generic von Test-Client konsumiert) |
| HTTP edit | non-dry (auto/pending) + dry_run (success + edit_invalid → **422**) |
| HTTP poll | pending → terminal Übergang |
| Worker-Self-Read | (a) eigener Request 200, (b) fremder Request + (c) unbekannte ID identische Response, (e) governance-Pfad parallel funktioniert |
| Parallel Adapters | MCP erzeugt pending request, HTTP-Worker pollt ihn (oder umgekehrt) — Cross-Adapter-Sichtbarkeit über shared SQLite verifiziert; sicherstellen dass beide Adapter strikt auf dieselbe physische `access.db` zugreifen |
| F3-ish | HTTP `route_read` mit simulierter AccessService-Failure → 503, falls instrumentierbar (sonst dokumentieren als Gap) |
| Client-Kompat | bekannte HTTP-Clients (Claude Desktop, ggf. Cursor, ggf. UI) konsumieren 202 sauber |

- `--no-ff`-Merge `feature/bl-05y` → `master`. Branch wird nach Merge nicht weitergenutzt.

---

## 4. Affected Files

| Datei | AP | Art |
|---|---|---|
| `Gepetto/EC/file_service/file_ops.py` | C0.1 | NEW METHOD (`read_file` — alle Zeilen, byte-gedeckelt) |
| `Gepetto/M2/flow/operation_router.py` | C0.2/C0.3 | EDIT (`ReadFileParams` + `"read"`-Routing/Dispatch) |
| `Gepetto/EC/file_service/adapters/mcp_adapter.py` | C0.4 | EDIT (Tool `access_read` + `handle_read`) |
| `Gepetto/EC/file_service`-Tests + `M2/flow/tests` | C0.5 | NEW/EDIT (read_file unit, route_read("read"), MCP access_read) |
| `Gepetto/M2/flow/action_registry.py` | C.1 | NEW (ActionSpec + Registry, 3 Felder) |
| `Gepetto/EC/file_service/access_service.py` | C.2 | EDIT (3 Stellen → Registry-Lookup) |
| `Gepetto/M2/flow/operation_router.py` | C.3 | EDIT (Param-Maps → Registry; file_ops_method-Mapping bleibt in Dispatch) |
| `Gepetto/EC/file_service/adapters/mcp_adapter.py` | C.4 | EDIT (`_MCP_ANNOTATIONS` Mapping im Adapter, M² importiert keine MCP-Typen) |
| `Gepetto/M2/flow/tests/test_action_registry.py` | C.5 | NEW (inkl. Test-only Konsistenz-Check) |
| `Gepetto/EC/file_service/adapters/http_endpoints_fileops.py` | A.2/A.3/A.4 | EDIT (dünn, alle 11 Handler) |
| `Gepetto/EC/file_service/adapters/http_common.py` | A (Renderer) / B | EDIT (`routed_*_to_http` Renderer + Worker-Self-Read-Funktion + Audit-Event) |
| HTTP-Adapter-Bootstrap (`http_adapter.py` / `http_deps.py`) | A.1 | EDIT (Router-Instanz, Lifecycle-Frage geklärt, exakte Datei via IST) |
| `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py` | B.2 | EDIT (Worker-Read-Pfad parallel zur governance-Schleuse, Owner-Match aus Store) |
| Tests (HTTP fileops, http_common, ops_pending) | A.5 / B.3 | EDIT/NEW |
| Fact Sheets | Z | EDIT |