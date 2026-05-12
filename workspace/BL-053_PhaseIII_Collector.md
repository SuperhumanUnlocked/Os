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

## Watch-Items (niedrige Prio, kein eigener BL)

**`inspect-schema` CLI-Subcommand** (aus AP-I-4)
Eng gekoppelt an PIII-4 (gemeinsam in BL-051 AP-1 entstanden). Reines Diagnose-Tool, könnte bleiben falls Operator-Wert hat; bei PIII-4-Closure neu bewerten.

**`test_s2_registry.py` Cutover-Pin-Konsolidierung** (aus AP-I-6)
`TestStatusWriteBack` enthält 3 Methoden, die explizit als Cutover-Pins für die Lifecycle-Store-Migration entstanden. Cutover abgeschlossen — könnten zu einfacheren Contract-Tests konsolidiert werden. Bei nächster Test-Suite-Pflege mitziehen.

**V1.4-Header-Migration für 2 SQLite-Stores in M²** (aus AP-I-7)
`Gepetto/M2/identity/stores/sqlite_session_store.py` und `Gepetto/M2/identity/stores/sqlite_session_request_store.py` tragen das alte "6-Eyes-Workflow"-Header-Format statt V1.4. Funktional intakt (status: production), aber außerhalb der V1.4-Maturity-Drift-Konvention. Bei zukünftiger FS-/Header-Sweep mitziehen.
