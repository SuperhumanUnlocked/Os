# BL-053 Phase III Collector

**Form:** Persistent file, repo-resident
**Purpose:** Sammelt komplexe Befunde aus BL-053 Phase I, die eigene BLs werden (Triangle-pflichtig). BL-053 produziert nur die Liste, nicht die Ausführung.
**Pflicht-Read:** Vor BL-053 AP-I-12 (Phase-I-Closure). Davor nur bei Bedarf.

---

## PIII-1 — `RegistryTooling`-Konsumenten-Lücke (aus AP-I-1)

Pydantic-validated Write-Surface wird heute nur von `cli.py` importiert. S2 Router schreibt direkt über `RegistryStore`, umgeht damit Validation, Cross-DB-FK-Check, Auto-Backup.

Vier mögliche Reaktionen: α Status Quo, β Import-Guard-Test, γ Write-Methoden auf `RegistryStore` privatisieren, δ eigener BL mit Triangle. Eigener BL nach BL-053-Closure, Sequenz-Position offen.

---

## PIII-2 — `RuntimeLifecycleStore` ohne produktiven Konsumenten (aus AP-I-1)

Klasse existiert vollständig getestet, aber keiner ruft sie auf. S2 schreibt heute direkt über `RegistryStore.update_status`. Klasse wartet auf Cutover.

Frage für eigenen BL: jetzt S2 cutten oder Klasse zurückbauen?

---

## PIII-3 — `migrate_from_yaml` Cluster (aus AP-I-4)

`migrate_from_yaml` + 7 Internal Helper + CLI `migrate-from-yaml` + `test_yaml_migration.py` (~850 LOC). One-shot migration, Quelle (`clients.yaml`) retired 2026-04-26. Cascading Drop, T1+T4+T7. Eigener BL, Triangle-pflichtig (T1 — CLI-Operator-Surface ändert sich).

Konstanten `_YAML_TO_SLOT`, `_VALID_CONFIRMATION_VALUES`, `_GUARDED_SLOTS` in `tooling.py` cascading. Innerhalb AP-I-4 bewusst unangetastet gelassen, damit Drop später als einheitlicher Akt geschehen kann.

---

## PIII-4 — `pre_fill_workspace_root_bl051` (aus AP-I-4)

`pre_fill_workspace_root_bl051` + CLI `pre-fill-workspace-root-bl051` + Tests in `test_bootstrap.py`. One-shot, idempotente Re-Runs liefern empty plans. T1+T4+T7. Eigener BL, Triangle-pflichtig. Funktion trägt `_bl051`-Suffix im Namen (anti-pattern für Refactoring).

---

## PIII-5 — Test-File-Rename-Cluster aus AP-Ära (aus AP-I-7)

Drei Test-Files tragen alte Sprint-AP-Namen im Filenamen:
- `Gepetto/M2/tests/test_ap10_m2_routing.py` (AP-10 M2 Routing)
- `Gepetto/M2/tests/test_dynamic_endpoint.py` (Title "AP-5")
- `Gepetto/M2/tests/test_messages_passthrough.py` (AP-11)

pytest-Discovery-Surface ändert sich bei Rename → T1-Kandidat. Niedrigste Prio, kein BL-Slot nötig solange Filenamen niemanden stören; ggf. zusammen mit anderen Test-Hygiene-Themen in einer Sammel-Refactor-Welle.

---

## PIII-6 — `S2ProfilesClient` ist toter Konsument (aus AP-I-7)

`Gepetto/M2/clients/s2_profiles_client.py` definiert die Klasse vollständig (~80 LOC, eigener `dataclass`-basierter Vertrag, httpx-Client für 3 S2-Endpoints). Importiert in `service.py`, einmal instanziiert als `app.state.s2_client = S2ProfilesClient(s2_url)` — **nirgends gelesen oder aufgerufen**. `_build_profiles_from_registry` in service.py baut Profile heute direkt aus `RegistryStore`; der ursprüngliche S2-Client-Pfad ist obsolet.

Header-Summary trägt veralteten "stepping stone"-Claim (Drop in BL-053 bewusst zurückgehalten).

Trigger: T4 (cascading — Klasse + `clients/`-Direktorie + Import in service.py + `state.s2_client`-Zeile + ggf. `s2_url`-Setup falls nur dieser Client `s2_url` nutzt). Eigener BL, Triangle-pflichtig.

Watch-Item: prüfen ob `app.state.s2_base_url` andere Konsumenten hat — wenn ja bleibt das, nur der Client-Teil geht weg.

---

## PIII-7 — `runtime-launch-panel.js` >1000 LOC (aus AP-I-8)

Single-Class-Orchestrator in `Gepetto/EC/ui/js/panels/runtime-launch-panel.js` ist 1124 Zeilen (Stand post-AP-I-8) und damit über der Refactor-Schwelle von master.md §2 ("Any source file exceeding ~1000 lines goes on the refactor list"). Bereits in 3 Files aufgeteilt (Panel + Renderer-Mixin + Overrides-Mixin); weitere Trennung wäre möglich (z.B. Status-Polling-Mixin, Slot-Lifecycle-Mixin, Button-/Collapse-Handler-Mixin), aber kein akuter Schmerz. Trigger: T5. Niedrigste Prio. Refactor-BL Triangle-pflichtig, da Panel der Orchestrator für Heavy + Ollama + per-Slot-State ist und ein Split die Mixin-Grenzen neu ziehen muss.

---

## PIII-8 — `Gepetto/EC/ui/docs/IST-Analysis.md` (aus AP-I-8)

~200 LOC IST-Snapshot vom 2025-12-15. Beschreibt die UI als Single-File-SPA (`index.html` 617 Zeilen, hardcoded `API_BASE = 'http://spark-509a.local:8000'`, keine LocalStorage, keine Config-Externalisierung). Aktuelle UI hat 21 Files, Config-Layer, vier Service-Clients, drei Panels, slot-bound state. Komplett historischer Sprint-Snapshot, kein lebender Inhalt mehr. Drop-Kandidat als Ganzes. Trigger: T7 (analog — reines Doku-File, kein Test, aber komplexe historische Substanz). Eigenes BL nicht zwingend; könnte zusammen mit PIII-9 als Sammel-Drop laufen.

---

## PIII-9 — `Gepetto/EC/ui/docs/Layout-Approval-Contract.md` (aus AP-I-8)

v1.2.0 vom 2025-12-29, deklariert sich als "binding". Beschreibt WP-D-UI-Layout-Vertrag mit drei Panels Chat/Pending/Settings ("ONLY these 3 in WP-D!"). Aktuelles UI hat Chat/Governance/RuntimeLaunch mit komplett anderer Pending-Panel-Struktur (Side-by-Side List+Detail vs heutige Request-Cards). Vertrag ist faktisch obsolet; Drop oder Refresh. Trigger: T7. Eng gekoppelt an PIII-8 (gemeinsamer Sammel-Drop).

---

## PIII-10 — `access_service.py` >1000 LOC (aus AP-I-9)

`Gepetto/EC/file_service/access_service.py` ist ~1303 Zeilen und damit über der Refactor-Schwelle von master.md §2. Beherbergt heute mindestens fünf Verantwortlichkeiten: Konfig-Loader (`_load_yaml` + `reload_config`), per-Client-Boundary-Check (`_is_within_client_root`), zentrale Gatekeeper-Methode (`check_access`, Steps 0–5), Workspace-Root-Mutator + Preview (`apply_workspace_root_change_for_client` / `preview_workspace_root_change_for_client`), und Client-Limit-Resolver (`get_client_limits`). Trigger T5. Refactor-BL Triangle-pflichtig — `check_access` ist die einzige Authorization-Surface, jeder Split muss die Reihenfolge der Decision-Steps invariant halten.

---

## PIII-11 — `mcp_adapter.py` >1000 LOC (aus AP-I-9)

`Gepetto/EC/file_service/adapters/mcp_adapter.py` ist ~1846 Zeilen und damit mit Abstand das größte File des Moduls. Single-Class-Orchestrator `MCPAdapter` mit 11 `handle_*`-Methoden (List/Tree/SearchContent/ReadMulti/ReadPreview/ReadTail/ReadRange für Read; Write/Append/Edit/Delete für Schreib-Ops), JIT-Config-Freshness, Session-Polling, Write-Polling, Diagnostics-Helper, Audit-Logging-Funnel. Trigger T5. Mögliche Splits: Read- vs Write-Handler-Mixin, Polling-Modul, Diagnostics+Audit-Helper-Modul. Triangle-pflichtig — Konsumenten sind externe MCP-Clients (Claude Desktop, ChatGPT Desktop), Wire-Format und Tool-Annotations dürfen sich nicht ändern.

---

## PIII-12 — Dead `policies_dir`-Parameter-Kette (aus AP-I-9)

Konstruktor-Parameter `policies_dir` lebt in `AccessService.__init__`, `create_app`, allen Test-Fixtures, plus ENV-Var `GEPETTO_POLICIES_DIR` und `_load_yaml(filename, from_policies=False)`-Branch. Grep bestätigt: `from_policies=True` wird im gesamten Codebase nirgendwo aufgerufen. Der Branch + die ganze Parameter-Kette sind toter Konstruktor-Surface, übrig aus PolicyEngine-Ära (retired BL-051 AP-11a). Test-Kommentar in `test_http_adapter.py` Z. 449–451 referenziert das explizit als „will be cleaned up in AP-11b/d" — wurde nicht erledigt. Trigger T1 (Konstruktor-Signatur ändert sich) + T3 (Test-Fixtures müssen folgen). Eigener BL, klein. Triangle nicht zwingend (mechanisch + lokal), aber empfohlen wegen Konstruktor-Surface-Touch.

---

## PIII-13 — `tests/test_workspace_root_per_client.py` >1000 LOC (aus AP-I-9)

`Gepetto/EC/file_service/tests/test_workspace_root_per_client.py` ist ~1300 Zeilen. Test-Subject ist die BL-051 AP-6 per-Client-Workspace-Root-Surface, organisiert in mehreren Test-Klassen (`TestAccessCheckPerClientBoundary`, `TestApplyWorkspaceRootChangeForClient`, `TestApplyWorkspaceRootPathValidation` ~7 Tests, `TestAccessDecisionDiagnostics` ~4 Tests, `TestApprovalModeOutcome` ~6 Tests, weitere). Trigger T5. T7 möglich — manche Klassen könnten in dedizierte Files wandern (z.B. `test_apply_workspace_root_path_validation.py`, `test_access_decision_diagnostics.py`), das wäre eher Test-Refactor als Logik-Refactor. Niedrigere Prio als PIII-10/11.

---

## PIII-14 — `tests/test_http_adapter.py` >1000 LOC (aus AP-I-9)

`Gepetto/EC/file_service/tests/test_http_adapter.py` ist 1389 Zeilen. Kombiniert mindestens fünf disjunkte Test-Subjects: `TestHealthEndpoint`, `TestOpsEndpointsStubs` (Phase 2.6), `TestOpsReadEndpoints` (/ops/pending Lese-Pfad), `TestOpsActionEndpoints` (approve/reject), `TestHttpResponseDiagnostics` (BL-051 AP-10.5b F1/F6/F7). Natürlicher Split entlang Ops-vs-FileOps-vs-Diagnostics. Trigger T5. Niedrigere Prio als PIII-10/11 (Test-Refactor, kein Production-Code).

---

## PIII-15 — Tote API-Surface + unfertige Architektur-Reste in EC/file_service (aus AP-I-9)

Mehrere zusammenhängende Befunde ohne aufgefundene Konsumenten im D:\Lab-Tree, deren Drop architektonische Entscheidungen impliziert:

**Public Methoden ohne Konsumenten:**
- `AccessService.get_active_sessions()` (access_service.py:1215) und `AccessService.cleanup_expired_sessions()` (access_service.py:1219) — Wrapper-Methoden auf `session_manager.*`. Kein Grep-Treffer außerhalb der Definitionen.
- `http_deps.py` `get_confirmation_hub()` und `get_audit_logger()` — Depends-Provider. Importiert in `http_adapter.py` (Top-Level-Import) aber von keinem Endpoint via `Depends(...)` aufgerufen.

**Tote Top-Level-Imports in http_adapter.py:** 14 Symbole importiert aber im File-Body nirgends genutzt: `extract_client_id`, `validate_client_id_for_ip`, `decision_to_http`, `normalize_path`, `extract_and_validate_ops_client`, `get_confirmation_hub`, `get_audit_logger`, `get_access_service`, `FileOperations`, `ClientLimits`, `PathValidationError`, `ConfirmationHub`, `AuditLogger`, `BaseModel`. Mechanisch lokal entfernbar, aber semantisch unklar — könnten Vorbereitungs-Imports für den noch unfertigen `ops_get_audit`-Stub sein (siehe unten).

**Unfertiger Architektur-Stub `ops_get_audit`:** http_adapter.py definiert `ops_get_audit()` als Stub (Z. 230), gibt 501 zurück mit Nachricht `"Ops endpoint stub (Commit 1)"`. Wird via `_register_ops_routes` als `/ops/audit` registriert. Aus dem FS-Stand 2026-04-12 war ein vollständiges Audit-Endpoint geplant. Drop oder Vervollständigung ist eine Architektur-Entscheidung, nicht Phase-II-Material.

Trigger: T1 (alle Items sind Teil der öffentlichen API von `AccessService`, `http_deps` bzw. `http_adapter`) + T3 (Imports könnten Vorbereitungs-Imports für den Stub sein — stille Drop-Entscheidung würde diese Intention verlieren). Eigener BL, Triangle-pflichtig. Der BL muss zuerst klären ob `ops_get_audit` vervollständigt oder verworfen wird; die Drop-Entscheidung für Imports/Methoden hängt davon ab.

---

## PIII-16 — DocID-Format-Vereinheitlichung (aus AP-I-9b)

Workspace-weiter Befund: V1.4-Header-`DocID`-Werte folgen aktuell drei nebeneinander gewachsenen Formaten ohne Konvention. Stichprobe über `Gepetto/` (155 Files mit `# DocID:`-Treffer in Python-Quelldateien, davon erste 100 klassifiziert; `Spark/` noch nicht ausgewertet):

- **Format A — opaker Hex** (16- oder 32-stellig, maschinenlesbar aber semantisch leer): `a1b2c3d4e5f6789001config0init0001`, `f1e2d3c4b5a6978890abcdef12345678`, `acc1000005e5f6789012345678901234567890ab`. Dominiert in `config/`, `EC/file_service/` Production, `M2/identity/`. Stichproben-Anteil ~50%.
- **Format B — funktionaler Slug** (lesbar, kein BL-Tag): `ops-clients-001`, `router-bootstrap-001`, `wb-pkg-001`, `s2-test-registry-001`, `m2-service-001`. Dominiert in `EC/workerbee/`, `EC/router/`, neueren `M2/`-Files. Stichproben-Anteil ~35%.
- **Format C — BL-Tag-Slug** (Closed-BL-Referenz im DocID): `bl051-ap3-dtos-init-001`, `bl05y-ap2biii-test-dtos-001`, `bl051-ap7-beta-test-dto-factory-001`, `test-bl051-ap4-ui-param-schema-001`, `bl061-dtos-init-001`. Dominiert in den `dtos/`-Unterbäumen (S1, Router, M2). Stichproben-Anteil ~15%. Das ist das problematischste Format — es trägt das gleiche "Closed-BL-Token im Code"-Problem wie frühere Inline-Kommentar-Tags, nur tief im V1.4-Header verankert.

Die Soll-Konvention ist offen. Drei Kandidaten als Diskussionsanker:
- **K1**: Funktionaler Slug aus Component-Pfad ableiten (`ec.file_service.dtos.ui.governance` → `s1-dtos-ui-governance-001`). BL-Tags raus, Hex raus.
- **K2**: Opaker Hex behalten als Identifier-without-meaning, aber Format-Länge vereinheitlichen (z.B. immer 32-Zeichen) und Generierungsregel fixieren.
- **K3**: Status Quo akzeptieren, nur Format C migrieren (BL-Tag-Slugs → funktionale Slugs), A+B leben weiter.

Trigger: T1 (DocID ist V1.4-Header-Vertrag) + T7 (workspace-weit, viele Files). Triangle-pflichtig — Konvention betrifft jede Code- und Test-Datei mit V1.4-Header. Der BL muss zuerst die Soll-Konvention beschließen, dann eine Migration mit Migrationsplan und Rückwärts-Kompatibilitäts-Erwartung (sind DocIDs irgendwo extern referenziert?) entwerfen. Spark-Tree muss in IST-Bestandsaufnahme ergänzt werden.

---

## PIII-17 — Epoptis AC: Beschreibungs-Schichten konsolidieren (BL-052-Kontext, aus AP-I-10)

Das Assessment Center hat heute drei aktive Beschreibungs-Quellen, die nicht harmonisiert sind:
- Phase-4.1.1-Konzept in `workspace/` (Hintergrund + Plan)
- LLM Assessment Catalog in `workspace/` (Test-Definitionen)
- Block-Kommentare in den 5 Code-Files unter `Gepetto/Epoptis/assessment/assessments/` (Methodik + Quirks, eng am Code)

Der Vollzug von Phase 4.1.1 wurde abgebrochen, bevor diese drei Schichten sich gegeneinander gesetzt haben. Bei BL-052-Reaktivierung wird sich im Praxiseinsatz zeigen, welche Schicht welche Audience trägt — Operator-Anleitung vs. Spec vs. Code-nahe-Methodik. Erst dann ist eine Konsolidierung (z.B. Operator-README, schlanker Catalog, ausgedünnte Code-Block-Kommentare) sinnvoll.

AP-I-10 hat in BL-053 bewusst nur mechanische Sprint-Lehre entfernt (Spike-Provenance-Stempel, Triangle-Review-Stempel, Closed-BL-Token, Roadmap-Notizen) und die inhaltlichen Beschreibungs-Blöcke unangetastet gelassen. Eine Konsolidierung ohne aktive Nutzung des AC würde Material vernichten, das im 4.1.1-Vollzug gebraucht wird.

Trigger: T7 (Doku) + T2 (multi-file textual). **Kein eigener BL** — eingebetteter Arbeitsschritt innerhalb BL-052. Triangle-pflichtig nur, falls bei der Konsolidierung die Test-Definitionen verändert werden (sonst rein redaktionell).

---

## PIII-18 — Spark-Repo komplett auf BL-052 verschoben (BL-052-Kontext, aus AP-I-11)

Das Spark-Repo (`D:\Lab\Spark`) wurde in AP-I-11 als BL-053-Sweep-Ziel **bewusst zurückgestellt**. AP-I-11 wurde ohne Code-Touch geschlossen.

Begründung:
- **Operations-Overhead**: Jede Spark-Änderung erfordert separate Repo-Operationen (`D:\Lab\Spark` ist eigener Repo `gepetto-spark`, Branch `main`), `git stash` auf der Spark-Seite, ggf. `bash profiles/install_profiles.sh`, dann `sudo systemctl restart spark-agent`. Für reinen Kommentar-Cleanup ist dieser Aufwand nicht gerechtfertigt.
- **σ-Pivot**: Der echte Cleanup-Konsument ist der 4.1.1-Vollzug, der zeigt welche `tools/`, `docs/` und Skripte tatsächlich noch gebraucht werden vs. Phase-3-Sediment sind. Cleanup an Material, das im 4.1.1-Reopening sowieso konsolidiert oder archiviert wird, ist Negativ-Wert.
- **Bundled Restart**: Im 4.1.1-Vollzug läuft der Spark-Agent ohnehin in aktiver Iteration. Restarts fallen sowieso an, Cleanups können sich an die produktive Arbeit anhängen.

Inventar-Stand 2026-05-13 (5 Sub-Domänen):

| Sub-Domain | Charakter | Lebt nachweislich? |
|---|---|---|
| `Spark/agent/` (13 Python + Tests + FACT_SHEET + uvicorn.service + requirements) | Spark Agent HTTP-Service | Ja (Production-Komponente, v0.5.0, master.md §4) |
| `Spark/agent/specs/` (16 YAML) | Runtime-Spec-Files | Ja (Source of Truth, master.md §3) |
| `Spark/profiles/` (18 Shell + README) | Per-Profile Start/Stop-Skripte | Ja (Source of Truth für Spark deployment, master.md §3) |
| `Spark/tools/` (20 Files: Python + Shell, ~240k Bytes) | Benchmark-Skripte, Load-Tests | Verdacht: pre-Assessment-Center-Ära, teilweise obsolet |
| `Spark/docs/` (8 Markdown, ~182k Bytes, davon `Spark_Model_Matrix_Tensor_v2.0.md` allein 59k) | Benchmark-Checklists, 3 parallele Model-Matrix-Docs | Verdacht: Phase-3-Sediment, mehrere Versionen koexistieren |
| `Spark/Archiv/` | bereits archiviert | Tot |

Auffällige Sprint-Spuren (nicht erschöpfend):
- `tools/run_phase1_e1_minimal.sh`, `tools/run_phase2_role_reality.sh` (Phasen-Namen im Filename)
- `tools/run_trtllm_qwen32b_parity.sh`, `run_vllm_qwen32b_parity.sh`, `run_vllm_qwen32b_verification.sh` (spezifische Sprint-Test-Läufe)
- `tools/test_load_time.sh` + `tools/test_load_time_fixed.sh` (Original + Fixup-Variante)
- `tools/benchmark_results_2025-12-08.json` (Dezember-2025-Result-Datei)
- `tools/benchmark_trtllm.py` (~37k), `tools/benchmark_vllm.py` (~36k) — über 1000-LOC-Refactor-Schwellwert
- 3 parallele Model-Matrix-Docs (`Spark_Model_Matrix.md`, `Spark_Model_Matrix_vLLM.md`, `Spark_Model_Matrix_Tensor_v2.0.md`) plus 1 archivierte v1

FACT_SHEET-Doppel-Befund: `Spark/agent/FACT_SHEET.md` (4.5k Bytes) **und** `workspace/FACT_SHEET_SparkAgent.md` (laut master.md §4 Component Registry). Beide existieren, Konsistenz/Überschneidung unklar. Klärung im 4.1.1-Reopening (welches gilt als Master, welches retiren).

Was im 4.1.1-Reopening getan werden sollte:
- **`agent/` + `specs/` + `profiles/`**: regulärer BL-053-Sweep-Pass (Sprint-Lehre raus), bundled mit produktiven Agent-Restarts
- **`tools/`**: jedes File auf „lebt nach AC-Praxistest noch?" prüfen; Sprint-spezifische Skripte nach `Spark/Archiv/` oder löschen
- **`docs/`**: Model-Matrix-Konsolidierung (3 Versionen → eine), 4.1.1-relevante Operations-Guides aktualisieren
- **FACT_SHEET-Doppel**: einen als Master deklarieren, anderen retiren
- **>1000-LOC-Files** (`tools/benchmark_trtllm.py`, `tools/benchmark_vllm.py`): Refactor-Entscheidung im Kontext der AC-Anwendung

Trigger: T7 (Doku) + T1 (FACT_SHEET-Doppel = Vertragsfläche) + T5 (>1000-LOC-Files). **Kein eigener BL** — eingebetteter Arbeitsschritt innerhalb BL-052. Triangle-pflichtig nur für die FACT_SHEET-Doppel-Auflösung und ggf. einzelne Refactor-Entscheidungen.

---

## Watch-Items (niedrige Prio, kein eigener BL)

**`inspect-schema` CLI-Subcommand** (aus AP-I-4)
Eng gekoppelt an PIII-4 (gemeinsam in BL-051 AP-1 entstanden). Reines Diagnose-Tool, könnte bleiben falls Operator-Wert hat; bei PIII-4-Closure neu bewerten.

**`test_s2_registry.py` Cutover-Pin-Konsolidierung** (aus AP-I-6)
`TestStatusWriteBack` enthält 3 Methoden, die explizit als Cutover-Pins für die Lifecycle-Store-Migration entstanden. Cutover abgeschlossen — könnten zu einfacheren Contract-Tests konsolidiert werden. Bei nächster Test-Suite-Pflege mitziehen.

**V1.4-Header-Migration für 2 SQLite-Stores in M²** (aus AP-I-7)
`Gepetto/M2/identity/stores/sqlite_session_store.py` und `Gepetto/M2/identity/stores/sqlite_session_request_store.py` tragen das alte "6-Eyes-Workflow"-Header-Format statt V1.4. Funktional intakt (status: production), aber außerhalb der V1.4-Maturity-Drift-Konvention. Bei zukünftiger FS-/Header-Sweep mitziehen.

**`ACCESS_CLIENT_ID`-Hardcoding in Epoptis AC** (aus AP-I-10)
`Gepetto/Epoptis/assessment/config.py` setzt `ACCESS_CLIENT_ID = "internal_2"` als Modul-Konstante. Soll-Zustand: aus CLI-Flag oder Device-Profile ableiten, damit das AC auch für andere Slot-IDs (z.B. `internal_3`) ohne Code-Edit laufen kann. Mechanisch klein, lokal. Bei BL-052 mitziehen, wenn der zweite Device praktisch hinzukommt.

**Master-Component-Registry-Spalte heisst "Fact Sheet" — Schema-Mismatch für Module mit anderer Doku-Form** (aus AP-I-10)
`workspace/master.md` §4 Component Registry hat eine Spalte "Fact Sheet". Module wie das Epoptis Assessment Center werden vermutlich keine FACT_SHEET.md tragen, sondern eine Operator-README (Anleitung statt Spec). Spalten-Name passt nicht zur Heterogenität der Modul-Hauptdokumente. Niedrig. Bei nächster Master-Doku-Pflege mitüberlegen.
