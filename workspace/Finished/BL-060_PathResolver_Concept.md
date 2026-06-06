# BL-060 — PathResolver: I/O-Komponenten Workspace-stateless

**v0.8 — Concept**
**Cluster:** Write-Pipeline Consolidation (BL-060 → BL-071 → BL-072), Sammel-Branch `feature/bl-060`
**Type:** REF/ARCH · Scope CROSS · Triangle-Pflicht: JA

---

## 1. Goal

Eine zentrale `PathResolver`-Komponente wird die **einzige** Stelle, die einen Request-Pfad gegen die **per-Client-Boundary** zu einem absoluten, validierten Pfad auflöst. Schichtung:

- `AccessService` resolved `client_id → client.workspace_root` (hält den Governance-Zugriff).
- `PathResolver` resolved `(client_root, requested_path) → ResolvedPath | PathResolutionError` — **governance-frei**, isoliert testbar.
- `FileOperations`, `WriteExecutor`, `ConfirmationHub` werden **Workspace-stateless**: sie konsumieren `ResolvedPath`, kennen keinen `workspace_root` mehr.

Der globale `self.workspace_root`, `GEPETTO_WORKSPACE_ROOT` ENV und `service.yaml workspace.root` werden final retired.

**Warum:** Authz und Ausführung resolven heute gegen zwei verschiedene Roots — Integritätsnaht (Detail §2.1). Target §12 ordnet die Trennung zu: *MK definiert → M² evaluiert → S1 validiert technisch* — `PathResolver` ist die technische Validierung (S1/EC), nicht die Policy-Evaluation (M²).

---

## 2. IST (Mini-IST 2026-06-02)

### 2.1 Kern-Krankheit — zwei Roots
- Authz: `check_access` (Z973) + `_is_within_client_root` (Z850) gegen `client.workspace_root`. Globaler Root wird hier bewusst NICHT konsultiert (Z863). NULL-Client-Root → **deny** (Z1046–47).
- Ausführung: `file_ops.resolve_and_validate_path(workspace_root, path)` (Z98) gegen globalen `self.workspace_root`; `confirmation_hub` Z770 baut eigene `FileOperations(global)` und re-resolved den Pending-Pfad ebenfalls global.

→ Der globale Root hat nach Z1046 **keine Authz-Rolle** mehr (Factsheet Z145 behauptet noch „fallback when NULL" — Code dementiert das); er ist reines Execution-Resolution-Artefakt. Entfernung daher sauberer als die Card vermutete (in Concept-Phase final verifizieren).

### 2.2 Komponenten-Abhängigkeit von `workspace_root`

| Komponente | Ort | Tiefe | Nutzung |
|---|---|---|---|
| `file_ops.py` | EC/file_service | **schwer** | `resolve_and_validate_path` (Z98); `self.workspace_root` (Z191); **~13 Call-Sites** entpacken heute schon `abs_path, rel_path = resolve_and_validate_path(self.workspace_root, path)`; `relative_to(root)` fürs Output (3×) |
| `confirmation_hub.py` | **M2/flow** | mittel | `payload_dir` **separat** im Konstruktor (Z69, = `data_dir/pending_payloads`); `workspace_root.parent` für Payload-Relativierung (Z682); eigene `FileOperations(global)` zum Re-Resolve (Z770) |
| `write_executor.py` | EC/file_service | **dünn** | nur `workspace_root.parent` als Payload-Basis (1×); Ziel-Resolution an file_ops delegiert |

### 2.3 Anker + `reload_config` (Z533–574)
`self.workspace_root` aus `GEPETTO_WORKSPACE_ROOT` ENV bzw. `service.yaml workspace.root` (Z270–280). `reload_config` reloaded `service.yaml` **und** re-instanziiert file_ops/write_executor + re-wired hub — der Rebuild existiert **nur** wegen möglichem Root-Wechsel. **Live via MCP** `_ensure_config_freshness` (Z228, fail-open); HTTP nie (Z93). Per-Client-Auto-Approve-Flags fasst reload_config nicht an (live aus governance.db).

### 2.4 Maintenance-Block (orthogonal, AP-1)
`_run_pending_store_maintenance`/`_reconcile_stale_approved`/`_sweep_orphan_payloads`/`_sweep_batch` + Konstanten = **Z366–531 (~165 Z)**, self-contained, `workspace_root` null mal. Extraktion schrumpft 1407 → ~1240.

---

## 3. Target / Design

### 3.1 `PathResolver` (neu, `Gepetto/EC/file_service/path_resolver.py`)
Governance-freie Leaf-Komponente, **reine Boundary** (keine Operations-/Existenz-Semantik). `resolve(client_root, requested_path) → ResolvedPath | PathResolutionError`. Absorbiert die Boundary-Logik aus `file_ops.resolve_and_validate_path` + `_is_within_client_root`.

Prüft: `client_root` gültig/Directory · requested_path syntaktisch akzeptabel · `(client_root/requested_path).resolve()` bleibt innerhalb `client_root.resolve()`. **Symlink-Escape** fällt durch resolve-dann-Containment (`.resolve()` folgt dem Link → Ziel außerhalb ⇒ `outside_client_root`), auch wenn das Ziel **nicht existiert**. **Target-Existenz prüft die Operation** (file_ops), nicht der Resolver.

```
@dataclass(frozen=True)
ResolvedPath:    absolute: Path; relative: str; client_root: Path
@dataclass(frozen=True)
PathResolutionError: code: Literal["outside_client_root","invalid_path","root_missing","root_not_directory"]; requested_path: str; client_root: str|None; detail: str
```
`client_root` reist als **Provenance** mit. file_ops nutzt `absolute` (I/O) + `relative` (Single-Target-Output) und — **nur** für die drei Enumerations-Methoden (`list_directory`, `search_content`, `directory_tree`) — `client_root`, um **bereits enumerierte Kinder** fürs Output zu relativieren. Regel: *file_ops darf `client_root` ausschließlich zur Output-Relativierung enumerierter Kinder nutzen, **nie** zur Re-Resolution eines Request-Pfads oder zur Rekonstruktion eines Zielpfads.*

**Observability:** Boundary-Rejects sind sicherheitsrelevant — `boundary_rejected`, `symlink_escape_rejected` als strukturierte Service-Events geloggt/emittiert (`NEEDS-EPOPTIS-CONTRACT`, bis Epoptis einen Event-Contract hat).

### 3.2 `file_ops` stateless
Konstruktor ohne `workspace_root`. Methoden nehmen `ResolvedPath`. Die ~13 `resolve_and_validate_path(self.workspace_root, ...)`-Aufrufe **entfallen** (Boundary wandert in PathResolver) → netto weniger Code. Operationale **Target-Existenz-Checks** (read→muss, write-new→darf nicht, delete→muss) bleiben pro Methode in file_ops.

### 3.3 `write_executor` + `confirmation_hub` stateless + OQ-3-Drift-Gate
- `workspace_root` raus. **Payload-Basis:** der bereits existierende `data_dir/pending_payloads` (access_service Z320, workspace-unabhängig, Hub bekommt ihn schon) wird **auch in WriteExecutor injiziert** — `workspace_root.parent` fällt. **Keine neue Config.**
- **Späte Auflösung in EC (Carrier = Primitiv):** Die hub-eigene `FileOperations(global)`-Re-Resolution in `_verify_target_pre_hash` **entfällt**. Die Auflösung passiert **genau einmal beim Ausführungs-Eintritt** im `WriteExecutor` via `PathResolver` gegen den **aktuellen** Client-Root — late-bound, weil das Drift-Modell genau das fordert (ein request-zeitlich aufgelöster Pfad wäre beim Approve potenziell stale). Der Carrier ist **primitiv**: `_record_to_executor_event` trägt `current_client_root` (Path/str); `requested_path` liegt schon im Record. Der Hub hält **weder PathResolver noch `ResolvedPath`** → kein M²→EC-Import (EC→M² ist die etablierte Kante via `access_service`; die Gegenrichtung wäre Schichtungs-Inversion). `ResolvedPath` bleibt EC-intern.
- **Target-Pre-Hash wandert Hub→EC (eigene Pre-Mutation-Phase):** Die Zieldatei-Integritätsprüfung braucht `ResolvedPath.absolute` und gehört dorthin, wo der absolute Pfad lebt. WriteExecutor-Pipeline: `resolve → verify target pre-hash → mutate`. Mismatch → **deterministisches, klassifiziertes Pre-Mutation-Result** (`failure_class="integrity"` + `expected`/`actual`/`path`) **vor** jeder Mutation; der Hub mappt das auf **dieselbe** `failed`/`integrity`-Form wie heute (verhaltens-erhaltend — `failed`→`rejected` ist bewusst nicht Teil von BL-060). Generische Executor-Fehler (`PermissionError`, Disk-Full, …) bleiben `domain`. **Payload-Hash bleibt im Hub** (braucht nur `payload_dir`, keinen Root). Trennung: *Hub verifiziert, was er hält (Payload); EC verifiziert, was er anfasst (Zieldatei)*. Adjazenz von resolve/pre-hash/write in EC schließt das heutige TOCTOU-Fenster (Hub-Step-4 → Executor) Richtung null.
- **OQ-3 Drift-Gate (Hub = reines Gate, M² evaluiert):** Der Request-Snapshot besteht aus `path` + `client_id` — **beide bereits getypte Spalten** in `pending_writes` (BL-05X) — plus dem neuen **`client_root_at_request`**. **Kein** absoluter Pfad wird persistiert (sonst läge ein stale Zielpfad im Record). Beim Approval vergleicht der Hub den aktuellen Client-Root (vom M²-Caller geliefert) gegen den Snapshot — **normalisierter String-Compare** (`os.path.normcase` + `normpath` auf beiden Seiten, rein lexikalisch, kein Filesystem-Zugriff, **kein** PathResolver): Mismatch → reject `client_root_changed` (deterministische Rejection, `outcome=rejected`, **kein** `failed`, **nicht retryable**, observable Governance-Drift-Event). Normalisierung killt falsch-positive `client_root_changed` durch kosmetische Root-Differenzen (Slash/Case/Trailing-Sep); die Fehlerrichtung bliebe ohnehin konservativ. Der Hub braucht dafür **weder PathResolver noch `ResolvedPath`** → kein M²→EC-Coupling, kein Import-Zyklus (§12: M² evaluiert das Gate, S1 validiert technisch im EC-Ausführungspfad).
- **`client_root_at_request` = neue getypte Spalte** in `pending_writes` (`TEXT`, **DB-nullable**, kein DEFAULT) — **nicht** in einem untypisierten Blob. Begründung: der Konsument (das Drift-Gate) entsteht in BL-060 selbst, σ-Pivot lizenziert kein Deferring; ein Governance-Contract-Feld in JSON zu legen wäre genau die „zweite/untypisierte Wahrheit", die BL-060 kuriert. Wert für neue Records = der in `check_access` aufgelöste `client.workspace_root`, durchgereicht in den Create-Request. **`client_id`/`requested_path` brauchen nichts** — sind bereits Spalten `client_id`/`path`.
- **App-layer NOT-NULL (statt DB-NOT-NULL):** der Store-`create()`-INSERT **lehnt NULL/leer** `client_root_at_request` ab (echter Store-Fehler, getestet). Garantie für **neue** Records lebt im Write-Pfad, nicht in einem DB-Constraint. Die DB-Spalte bleibt nullable, **nur** um Legacy-Rows ein ehrliches NULL zu erlauben.
- **Kein Real-Wert-Backfill (Backfill-Falle vermieden):** der request-zeitliche per-Client-Root ist für Legacy-Rows nirgends gespeichert (genau deshalb die Spalte); zum Migrationszeitpunkt existiert nur der *aktuelle* MK-Root. Ihn als Snapshot zu schreiben würde bei bereits gedrifteten Rows „kein Drift" **lügen** und das Gate fälschlich durchwinken. Rekonstruktion des echten Request-Roots ist unmöglich. **Daher: Legacy-Rows bleiben NULL** = ehrliches „unverifizierbar" → Approval-Reject `client_root_unverifiable`. Population praktisch leer (Solo + Feature-Branch + ephemere Pending-Rows).
- **Drift-Signal = per-Client-Root-String, nicht Revision:** das existierende `get_current_root_revision()` ist **global** (eine `workspace_config`-Zeile) → würde Pendings unbeteiligter Clients bei fremder Root-Änderung fälschlich als `client_root_changed` rejecten. Der per-Client-Root-String ist das funktional korrekte Signal; ein per-Client-Revisionszähler wäre Netto-Neu-Infra ohne anderen Konsumenten (σ-Pivot: nicht bauen). **AP-4a-IST:** Vokabular mit existierendem `WORKSPACE_ROOT_CHANGE_REJECT_REASON` (Session-Revision-Pfad) reconcilen, keine Kollision/Dopplung.
- **Reject-Ownership:** die Entscheidung (`client_root_changed`/`client_root_unverifiable`) trifft der **Hub**; persistiert via `store.reject(reason)` → `result_json {"reason": ...}`, Status `rejected` — konsistent mit dem bestehenden Reject-Pfad. Beide sind deterministische Rejections, **nicht `failed`, nicht retryable**.
- **Ownership:** `client_root_at_request` ist **M²-Flow-State** (Approval-Queue-Integrität), **keine** zweite Root-Wahrheit — autoritativ bleibt der MK-Governance-Root.

**Migration-003-Semantik:**

| Zustand | Verhalten |
|---|---|
| Neuer Record ohne/leer Snapshot | Store-Insert lehnt ab (getestet) — nie persistierbar |
| Legacy-Record (NULL) | Approval → reject `client_root_unverifiable` |
| Snapshot == aktueller Root (normalisiert) | Drift-Gate pass → Ausführung |
| Snapshot ≠ aktueller Root (normalisiert) | Approval → reject `client_root_changed` |
| Aktueller Root fehlt am Approval | Sub-Fall `client_root_unverifiable` (kein Vergleichswert; `check_access` deniet upstream `no_workspace_assigned`) |

### 3.4 `access_service`-Rewire + `reload_config`/Freshness-Retirement
Konstruktor baut PathResolver statt `self.workspace_root`. `check_access` resolved `client_id → client_root`, ruft PathResolver und transportiert das Ergebnis in `AccessDecision`:
- `AccessDecision.resolved_path: ResolvedPath | None` (gesetzt bei allow read/auto-write) + `resolution_error: PathResolutionError | None` (bei Boundary-deny). Denied/session-Decisions tragen keinen `resolved_path`. (Exakte `AccessDecision`-Shape an AP-3.)

`self.workspace_root` entfernt. `reload_config` wird **ganz retired**: einziger Live-Effekt war der Root-Hot-Swap; `timeout` wird beim Reload schon heute nicht neu angewendet → propagiert nichts mehr. `service.yaml` **bleibt** (HTTP-Binding, sessions, confirmations, logging) — nur der `workspace:`-Block fällt; künftig Bootstrap-Read, kein Runtime-Reload. `_ensure_config_freshness` entfällt → `OperationRouter` **einmal** beim Adapter-Init gebaut, symmetrisch zu HTTP (Z93).

**Design-Entscheidung:** Router ist statisch — dynamische Operations-/Handler-Änderungen erfordern Neustart. (sessions/logging waren ohnehin nie hot-reloadbar; reload_config re-applizierte real nur `workspace.root`.)

| Config-Bereich | Live-Reload nötig nach BL-060? |
|---|---|
| workspace.root | — (Feld retired) |
| file_ops / write_executor / hub | nein (stateless) |
| sessions.timeout | nein (Bootstrap-Read, war nie hot-reloadbar) |
| per-client auto-approve/policy | nein (live aus governance.db) |

### 3.5 Config-Drop (lockstep, „cleanup in same commit")
`loader.py` ENV-Mapping, `service.yaml(.template)` `workspace:`-Block (Datei bleibt), `Start_Gepetto_Workbench.ps1` ENV-Export (Z126/166), Factsheets — alle im selben AP wie die Consumer-Entfernung. Keine Deprecation-Phase: alle Referenzen liegen in `D:\Lab`, kein externes CI / kein Fremd-Konsument → read-but-ignore wäre Risk-Theater. **Mit gelöscht** (don't-touch-twice): die toten `ops.visible_client_ids`/`approve_client_ids` + Erklär-Kommentar (`access_service` Z965–67) + die zwei stale Referenzen darauf (Factsheet-Zeile, UI-JSDoc `ui/js/services/access-client.js` Z47) — repo-weit grep-verifiziert (1364 Dateien) kein Code-Reader. `ops.enabled` bleibt (lebender Toggle).

### 3.6 Read-Ausführungspfad + Router-Layering (gebundene Ausnahme)
Der einzige Aufrufer der file_ops-Read-Methoden ist `OperationRouter._dispatch_read` (M²/flow), nicht EC. `route_read` ruft `check_access` → die `AccessDecision` trägt bereits die flachen Strings `client_workspace_root` + `resolved_path` + `requested_path_kind`. Der Router resolved daher **einmal am Dispatch-Eintritt** via `path_resolver.resolve(decision.client_workspace_root, params.path)` → frischer `ResolvedPath` → an stateless file_ops. Auf dem Allow-Pfad praktisch immer Erfolg; ein Fehler dort = Root-Race zwischen check_access und Dispatch → existierender `race_after_access_check`-Deny-Zweig.

**Layering — gebundene Ausnahme (nicht „Konzept-Treue"):** M²-Flow hält keine I/O-DTOs, **außer** der Dispatch-Schicht an der exakten Ausführungs-Nahtstelle. Der `OperationRouter` darf einen `ResolvedPath` bauen, weil er ohnehin auf Modulebene aus `EC.file_service` importiert (`AccessService`, `FileOperations`); `path_resolver` ist dieselbe Kante, nicht neu. Der `ResolvedPath` ist **lokal, nicht-persistent, nicht-wire, nie in Hub- oder Pending-State**. Der **Hub** hält weiterhin nie einen `ResolvedPath` (Drift-Gate via normalisiertem String-Compare, §3.3). Die Ausnahme ist bewusst eng gezogen, damit kein späterer Knoten `ResolvedPath` in M²-Event-Payloads hängt.

**Exception-Mapping nach Wegfall von `resolve_and_validate_path`:** `PathResolutionError` (Wert-Rückgabe des Resolvers) wird beim Router-Resolve auf den bestehenden `race_after_access_check`-Deny gemappt. `PathValidationError` (Exception) **bleibt** als file_ops-interne **operationale** Fehlerklasse erhalten, nicht als Boundary-Signal — Boundary läuft jetzt ausschließlich über den Resolver. Die Router-`except PathValidationError`-Zweige bleiben als Defense-in-Depth für operationale Races.

---

## 4. Affected Files

- NEW `path_resolver.py` (`ResolvedPath`, `PathResolutionError`, `resolve`)
- NEW `pending_maintenance.py` (AP-1 Extraktion)
- EDIT `access_service.py` (Konstruktor, `check_access` → `AccessDecision.resolved_path`/`resolution_error`, `_is_within_client_root` weg, `reload_config` raus, `self.workspace_root` weg, Maintenance-Delegat)
- EDIT `file_ops.py` (stateless; 13 Call-Sites + Konstruktor + Output via `ResolvedPath.relative`; `resolve_and_validate_path` weg)
- EDIT `write_executor.py` (Payload-Basis `data_dir/pending_payloads` injiziert, `workspace_root` weg; Pipeline `resolve (PathResolver) → verify target pre-hash → mutate`; nimmt `current_client_root` aus dem Executor-Event; gibt strukturiertes Pre-Mutation-Integritäts-Result zurück; `_calculate_hash` + Pre-Hash-Logik aus dem Hub übernommen)
- EDIT `M2/flow/confirmation_hub.py` (stateless; Drift-Gate via **normalisiertem** Root-String-Compare (`normcase`+`normpath`); `_verify_target_pre_hash` + hub-eigene `FileOperations(global)` **gelöscht** → EC; `_record_to_executor_event` trägt `current_client_root`; Executor-Result-Mapping um Integritäts-Zweig erweitert (Pre-Hash-Mismatch → `failed`/`integrity` statt `domain`); Payload-Hash-Prüfung bleibt; Metadaten-Snapshot, Drift-/Legacy-Reject via `store.reject(reason)`; **kein** PathResolver/`ResolvedPath`-Import → kein M²→EC-Zyklus)
- NEW `EC/file_service/migrations/003_pending_client_root.sql` (`ALTER TABLE ADD COLUMN client_root_at_request TEXT`, **nullable, kein DEFAULT, kein Real-Wert-Backfill** — Legacy-Rows bleiben NULL → `client_root_unverifiable`)
- EDIT `M2/flow/stores/pending_store.py` (`PendingWriteRequest` + Record: Feld `client_root_at_request`)
- EDIT `M2/flow/stores/sqlite_pending_store.py` (Insert trägt + **lehnt NULL/leer ab** (app-layer NOT-NULL, getestet) + Row-Mapping der neuen Spalte)
- EDIT `adapters/mcp_adapter.py` (`_ensure_config_freshness` raus, `OperationRouter` build-once)
- EDIT `config/loader.py`, `service.yaml(.template)`, `Start_Gepetto_Workbench.ps1` (Config-Drop, lockstep)
- EDIT `ui/js/services/access-client.js` (stale `visible_client_ids`-Kommentar Z47 — AP-6b)
- VERIFY `adapters/http_common.py`, `adapters/http_endpoints_*` (Symmetrie nach `ResolvedPath`-Transport)
- EDIT Tests: `file_service/tests/*` (Signaturen, ENV-Fixtures, Resolver, Drift/Legacy), `test_mcp_governance.py` (Freshness-Test raus)
- DOCS: `config/FACT_SHEET.md`, `access-service-factsheet.md`

---

## 5. AP-Schnitt (producer-first, kein Zwischenbruch)

Jeder AP **löscht den ersetzten Alt-Code im selben Commit** (kein deferred Cleanup, kein toter Code):

- **AP-0** Branch `feature/bl-060`
- **AP-1** Maintenance-Block (4 Methoden + Konstanten) **verschiebt** nach `pending_maintenance.py`; Originale in `access_service` gelöscht, nur Trigger-Call bleibt als Delegat
- **AP-2** `PathResolver` + `ResolvedPath` + `PathResolutionError` (reine Boundary, Symlink-Containment) + Unit-Tests
- **AP-3** `check_access` erzeugt/transportiert `ResolvedPath` in `AccessDecision` (Producer) → **löscht `_is_within_client_root`** (einziger Caller war check_access, verifiziert); file_ops bedient übergangsweise noch alten Pfad → **Suite bleibt grün**
- **AP-4a** (additiv, file_ops unberührt, Executor bleibt stateful) — Migration `003`: `ADD COLUMN client_root_at_request TEXT` (nullable, kein DEFAULT, **kein** Real-Wert-Backfill); `PendingWriteRequest`/Record-Feld; Store-`create()`-Insert trägt + **lehnt NULL/leer ab** (app-layer NOT-NULL, getestet); Store-Row-Mapping; Carrier `_record_to_executor_event` trägt `current_client_root` (Primitiv); **Drift-Gate im Hub** (normalisierter String-Compare → `client_root_changed`; NULL → `client_root_unverifiable`; beide via `store.reject(reason)`, `rejected`, nicht `failed`, nicht retryable); **AP-4a-IST:** `WORKSPACE_ROOT_CHANGE_REJECT_REASON`-Vokabular reconcilen. **kein** PathResolver/`ResolvedPath` im Hub. + Tests (Drift, Legacy, Rejection-Klasse). → Suite grün.
- **AP-4b** (atomarer Flip) — `file_ops` stateless: Konstruktor ohne `workspace_root`; alle Methoden nehmen `ResolvedPath` (`.absolute` I/O, `.relative` Single-Target-Output, `.client_root` nur Kind-Relativierung in list/search/tree). **Löscht** `resolve_and_validate_path` (standalone) + `validate_and_resolve_path` (Methode) + `self.workspace_root`. **Alle Caller atomar migrieren:** Read-Dispatch (Router resolved gegen `decision.client_workspace_root`); route_write Dispatch + Pre-Hash (`resolved.absolute` statt `validate_and_resolve_path`); `WriteExecutor` resolved gegen den AP-4a-Carrier (Pipeline `resolve → pre-hash → mutate`, Payload-Basis `data_dir/pending_payloads` injiziert, `workspace_root` + `workspace_root.parent` raus). **Löscht** hub-eigenes `FileOperations(global)` + `_verify_target_pre_hash` (Pre-Hash + `_calculate_hash` wandern in EC; Hub-Mapping reproduziert `failed`/`integrity`, generische Fehler `domain`); Payload-Hash bleibt im Hub. Stale Boundary-Tests in `test_file_ops.py` entfernen (leben in path_resolver-Tests aus AP-2). → Suite grün.

  **AP-4b interne Arbeitsreihenfolge** (ein Commit, aber strikte Sequenz, sonst Waldbrand mit Stacktraces): (1) file_ops-Signaturen auf `ResolvedPath`; (2) Router Read-Dispatch resolve-before-call; (3) Router Write auto/pending Dispatch resolve-before-call; (4) WriteExecutor Carrier + `resolve → pre-hash → mutate`; (5) Hub Pre-Hash entfernen, Mapping erhalten; (6) alte Resolver-Funktionen löschen; (7) Tests reparieren + alte Boundary-Tests entfernen.

  **Inner-Loop-Testset** (Feedback beim Editieren): `path_resolver` + `operation_router` + `file_ops` + `write_executor` + `confirmation_hub`. **Commit-Gate bleibt die volle Suite** (Memory #24) — das Set ersetzt das Gate nicht, es verkürzt nur die Schleife.

  **AP-4b Anti-Regressions-Matrix** (muss explizit grün, AP-4b ist zu groß für implizit): (1) Read-Pfad `route_read → PathResolver → file_ops.read_*`; (2) Write-auto `route_write auto → ResolvedPath → file_ops`; (3) Pending-Approve `Hub Drift-Gate → ExecutorEvent(current_client_root) → WriteExecutor resolve`; (4) Pre-Hash-Mismatch im Executor → keine Mutation, `failed`/`integrity`; (5) Enumerations-Methoden → Kind-Pfade relativ zu `resolved.client_root`; (6) Boundary-Deny weiterhin `workspace_boundary_violation`; (7) Global-Root-Irrelevanz für Read und Write.
- **AP-6a** (Runtime/Root-Retirement) **löscht** `reload_config`, `_ensure_config_freshness` + Router-Rebuild-Zweig, `AccessService.self.workspace_root`, `GEPETTO_WORKSPACE_ROOT`-Reads (Z271/553); Config-Drop loader + `service.yaml workspace:`-Block + Start-Script-Export. `OperationRouter` build-once. **Andock (AP-1-Review):** `service.workspace_root` hat >1 Konsument — auch der `test_config_loading()`-Harness am Dateiende (pytest-blind) liest es; `workspace_root`-Grep über die ganze Datei, nicht nur `__init__` („letzter Konsument" wäre sonst untergezählt).
- **AP-6b** (tote ops-yaml + Docs) **löscht** `ops.visible_client_ids`/`approve_client_ids` + Erklär-Kommentar Z965–67 + die zwei stale Referenzen (Factsheet-Zeile, UI-JSDoc `access-client.js` Z47)
- **AP-7** Comment-Hygiene des gesamten file_service-/Access-Bereichs — redaktionell, **file-by-file**: **alle** Kommentare/Docstrings (nicht nur BL-getaggte) auf Mehrwert + Orientierung trimmen, Token senken wo sie nichts tragen. Drei Ziel-Klassen: **zu lang/verbose** (HI-Tutorial, Audit-Trail, `Process:`-/`Args:`-Wände) → kompakt; **veraltet** → present-tense gegen den IST; **inhaltlich falsch** → korrigiert. Rubrik: nur IST/Zukunft, AI- statt HI-formuliert; Funktions-Docstrings ≤2–3 Z, Klassen-Docstrings 1 Z (Schubladenbeschriftung); keine Provenienz/Audit/Triangle-Refs. **Guardrail: keine Logik-/Fehlertext-/Contract-Änderung** — Identifier und Test-Namen bleiben. Verify-first vor jedem semantischen Fix gegen den echten Code. **Scope:** alles am file_service-Access — `EC/file_service` inkl. `adapters/` + Tests, plus Hub + Stores im M²-Write-Pfad; `access_service.py` als Hauptlast. Anker: (a) `confirmation_hub.py` Header + Klassen-Docstring „dict returns" → realer Mix (get/approve/reject `OperationResult`, `get_pending_requests` `List[Dict]`, create `str`, cleanup `int`); (c) `test_confirmation_hub.py` Modul-Docstring Item 4 „rejects" → Executor-`failed`/`integrity`.
- **AP-8** Full-Suite grün + master/docs + Live-Smoke + Merge

**Bewusste Übergangs-Duplikation AP-2→AP-4b:** PathResolver und file_ops' alter Resolve-Pfad existieren parallel (beide *live*, kein toter Code) — der Producer-first-Bridge, der in AP-4b kollabiert.

Unit-Tests wandern mit ihrem Komponenten-AP („checks pass per AP"). AP-6 = zwei Sub-Commits (6a/6b), ein AP. AP-5 (alt) ist in AP-4a/AP-4b aufgelöst — die Lücke bei AP-5 ist beabsichtigt.

---

## 6. Testing

Per-AP: betroffene Unit-Tests grün. Zusätzlich Pflicht-Szenarien:
1. **Global-Root-Irrelevanz:** ENV `GEPETTO_WORKSPACE_ROOT` → Fake-Root, Client-Root anderswo → Op nur via Client-Root erfolgreich; Pfad außerhalb Client-Root bleibt reject trotz gesetztem ENV; **Assert: `AccessService` hat kein `workspace_root`-Attribut mehr** (Zombie-State-Guard).
2. **Symlink-Boundary:** `client_root/sub/link → outside` (Ziel nicht-existent) → reject `outside_client_root` nach `.resolve()`.
3. **Pending-Approval nach Root-Change:** Pending → Root ändern → Approval → reject `client_root_changed`.
4. **In-Flight-Legacy:** Pending ohne (bzw. mit korruptem) `client_root_at_request` → Approval → reject `client_root_unverifiable` (Backfill macht „fehlt" im Normalbetrieb quasi unmöglich; Test erzwingt den Gürtel-Fall).
5. **Rejection-Klasse:** `client_root_changed`/`client_root_unverifiable` sind `rejected`, nicht `failed`, nicht retryable.
6. **Relative-Output stabil:** gleicher relativer Pfad wie vorher, aus `ResolvedPath.relative`.
7. **Config-Retirement:** `service.yaml` ohne `workspace:` bootet sauber.
8. **Target-Pre-Hash im Executor:** Pending mit `target_pre_hash` → Zieldatei vor Approval ändern → Approval → Executor resolved gegen `current_client_root`, erkennt Mismatch **vor** Mutation → **keine** Mutation, Ergebnis `failed`/`integrity` (nicht `domain`).

AP-8: Full-Suite-Pfad grün (Baseline **1857**, Stand AP-3); Live-Smoke (Read + Write/Delete + Boundary-Reject + Auto-Approve, MCP + HTTP). Pro-AP: Szenarien 3/4/5 (Drift/Legacy/Rejection-Klasse) landen in AP-4a; die AP-4b-Anti-Regressions-Matrix (§5) ist das Pro-AP-Gate für den Flip.

---

## 7. Dependencies

- **BL-051 fully merged** ✅.
- Cluster: **BL-060 zuerst** → BL-071 → BL-072. Gemeinsamer Sammel-Branch.
- **BL-036-Andock:** OQ-3 *Eskalations-Policy* (Multi-Operator/Multi-Device) — Mechanismus ist in BL-060 fertig, nur die UX-Variante (reject vs. prompt) bleibt dort offen.