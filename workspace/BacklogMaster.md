# Gepetto OS — Backlog Master

**Version:** v0.53.0  
**Date:** 2026-05-14  
**Maintainer:** Mirko Kubin  
**Ref:** Master.md → Section 6 (Deferred/Backlog replaced by this document)

**v0.53.0 changes (2026-05-14):** **BL-066 closed 2026-05-14** — 4 mechanische APs erfolgreich (PIII-4 `pre_fill_workspace_root_bl051`, PIII-3 `migrate_from_yaml`-Cluster, PIII-12 `policies_dir`-Resolution-Chain, PIII-6 `S2ProfilesClient`), Tests 1715 → 1590 (−125), 5 Commits auf `feature/bl-066-cleanup`. Bonus-Cleanup während AP-3: 4 stale `Phase 2.20`-Marker gedropped (separater `chore`-Commit). BL-066 Detail-Card entfernt gemäss §0. **PIII-15 verlässt BL-066** (falsche Forward-Reserve auf BL-001 Epoptis korrigiert — Epoptis ist XL-Vision für System-Telemetry/Audit, nicht für operatives Confirmation-Access-Audit; semantisches Wort-Matching war Fehl-Andock). **Neu BL-067 (Post-BL-051 Operations-Surface Cleanup — Sondierung)** in Cluster I, bündelt PIII-15 (file_service tote API-Surface + `/ops/audit`-Stub) + neuen Andock-Befund A1 (`Gepetto/M2/admin.py` 340 LOC standalone-CLI + `test_admin_cli.py` 347 LOC, Operations-Pfad parallel zu `/ops/*`-HTTP-Endpoints seit BL-051). Beide thematisch **Reste der Pre-BL-051-Operations-Surface** ohne klaren Owner. Maturity `SONDIERUNG`, Form-Entscheidung (Triangle-Pflicht ja/nein) wird durch Sondierungs-Pass entschieden. **Branch `feature/bl-066-cleanup` bleibt offen** als Sammel-Branch für Post-BL-051-Aufräumarbeiten — BL-067 (und ggf. weitere) laufen auf demselben Branch, konsolidierter Live-Smoke + ein `--no-ff`-Merge am Schluss. Sammel-Branch-Konvention dokumentiert in Memory #13.

**v0.52.3 changes (2026-05-13):** Neu **BL-066 (Post-BL-051 Dead-Code & One-Shot-Migration Sweep)** in Cluster I, aufgekommen während BL-053 Phase-III Belastbarkeits-Prüfung Stufe 3 (Cluster-Bildung der Reste). Bündelt 5 PIIIs (PIII-3, 4, 6, 12, 15) zu einem Paket-BL wegen Triangle/Smoke/Test-Baseline-Synergie. Maturity IDEA, Strategic Sequence Position TBD bis eigener Sondierungschat nach BL-053-Closure (deshalb NICHT in master.md §6 Phase-A-Tabelle eingefügt). Vorbedingung Triangle: Architektur-Entscheidung zu `ops_get_audit`-Stub (PIII-15).

**v0.52.2 changes (2026-05-13):** **BL-052** erweitert um Input-Block aus BL-053 Phase III (PIII-17 Epoptis-AC-Beschreibungs-Schichten + Mini-Item `ACCESS_CLIENT_ID`, PIII-18 Spark-Repo-Inventar mit `tools/`/`docs/`-Sediment-Verdacht, FACT_SHEET-Doppel, >1000-LOC-Files). Stichwort-Dichte, kein Prosa-Audit-Trail.

**v0.52.1 changes (2026-05-13):** Andock-Notizen aus BL-053 Phase-III Belastbarkeits-Prüfung integriert. **BL-055** erweitert um Input aus PIII-1 (`RegistryTooling` Konsumenten-Lücke; Option-γ koppelt Reconstructability mit Privatisierung der `RegistryStore`-Write-Methoden). **BL-058** erweitert um Input aus PIII-11 (`mcp_adapter.py` 1836 LOC über Refactor-Schwelle; Concept-Phase soll File-Split-Frage mit-entscheiden) plus LOC-Drift-Fix im "Affected Files"-Block (1599 → 1836).

**v0.52.0 changes (2026-05-13):** New item **BL-065 (Test-Suite Plausibility & Sinnhaftigkeits-Audit)** added to Cluster F. Aufgekommen 2026-05-13 während BL-053 Phase-III Watch-Item-Review: Watch-Item "`test_s2_registry.py` Cutover-Pin-Konsolidierung" aus AP-I-6 wurde verworfen zugunsten eines breiteren Audits der gesamten Test-Suite (1715 Tests). Trigger: viele Tests stammen aus Sprint-Phasen vor dem Assessment-Center-Konzept und enthalten Cutover-Pins, Sprint-Spezifika, Smoke-Reste oder Redundanzen, die produktiv keinen Wert mehr liefern. Scope: jeden Test mit der Frage "lebt das noch sinnvoll, oder ist es Sprint-Pin/Cutover-Pin/dead-trigger/Redundanz?". Type RESEARCH (produziert Befunde, ggf. spawnt Folge-BLs für identifizierte Test-Cluster). Triangle-pflichtig wegen Test-Suite als einzige automatisierte Verifikations-Linie. Strategic-Sequence-Position offen, wird beim BL-053 Phase-III Konzept-Pass einsortiert.

**v0.51.0 changes (2026-05-11):** **BL-053 form changed** — von "Detail Card + Concept-on-demand" auf **Handoff-resident** (lebt im Chat, nicht als persistentes Concept-File). Scope-Erweiterung von ursprünglich "Documentation Refresh Sweep, M" auf **drei-phasiges Programm**: Phase I Fact-Sheet-Refresh + Inventar-Aufbau (D1 Code-Leichen, D2 BL/Phase-Kommentare, D3 Files >1000 Zeilen, D4 Drift) über 12 APs (AP-I-1 bis AP-I-12, kleinste Module zuerst, Spark gleichwertig zu Gepetto); Phase II mechanisches Aufräumen pro Modul mit Eskalations-Triggern; Phase III strukturelle Refactors als eigene BLs pro D3-File (Triangle-pflichtig). Lebens-Definition (Vier-Pfad-Check) und Eskalations-Trigger T1–T7 im Handoff. Triangle-Review für BL-053 selbst skipped (Operator-Entscheidung 2026-05-11; methodisches Aufräum-Programm, nicht architekturkritisch). Doku-Freeze hebt sich bei Phase-I-Closure (nicht erst Phase III). Maturity bleibt READY. Status: not started.

**v0.50.0 changes (2026-05-11):** **BL-05Z (fc_parser Backfill + Consumer Path) absorbed into BL-050 (Profile Generator).** Operator-Entscheidung 2026-05-11 nach Code-Survey: `fc_parser` ist heute eine vorbereitete DB-Spalte ohne Konsumenten. Produktive Quellen für FC-Parser-Werte sind heute (a) `Spark/profiles/*_start.sh` mit hardcoded `--tool-call-parser <wert>` (Spark-Modelle) und (b) `Gepetto/EC/workerbee/profiles/execution_profiles.yaml` `parser:`-Feld (S5-Worker-Preflight auf Windows). Spark-Agent liest `execution_profiles.yaml` NICHT — der Datenfluss zum Container-Start hat keinen Berührungspunkt mit dem YAML. Entscheidung über Backfill vs. Spalten-Drop kann nicht eigenständig gefällt werden, weil sie an die DB→Skript+Spec-Pipeline gebunden ist, die BL-050 baut. **Mechanik:** BL-05Z Detail-Card gelöscht, Cluster-I-Zeile entfernt, Strategic Sequence Phase A re-numbered (A1=BL-053, A2=BL-05V, A3=BL-05X, A4=BL-063; Phase A shrinks from 5 to 4 entries). **Current sequence head: BL-053.** BL-050 Detail-Card erweitert um `fc_parser`-Eintrag in §Why IDEA (Konsument-Pfad-Frage absorbiert: Backfill aus YAML + Shell-Skripten vs. Spalten-Drop vs. anderes Datenmodell — Concept-Pass entscheidet).

**v0.49.0 changes (2026-05-11):** **BL-05W closed 2026-05-11** — ersatzlos entfernt gemäss §0 Document Rules. Operator decision: dropped concept (Option α). Implementation: Migration 005 (native SQLite `ALTER TABLE clients DROP COLUMN active_profile_id`), seed 001 column synchronised, MK production code drops (`Client` dataclass field, `MKStore` row mapper, `GovernanceTooling.set_active_profile` method + `clear_slot` reset SQL + 3 docstrings, CLI subcommand `client set-profile` + `cmd_client_set_profile` + dispatcher + display block + module docstring), test drops across 7 files (MK `test_tooling.py` `TestSetActiveProfile` class + parametrize entry + clear_slot setup/assertion; MK `test_cli.py` `TestClientSetProfile` class + show null-dash assertion + header docstring; MK `test_persistence_integration.py` column set + seed-null test; S1 `test_ops_authz.py` + `test_workspace_root_per_client.py` negative-leakage assertions; Router `test_api_clients.py` + `test_dto_factory.py` `Client` kwarg). Tests 1732→1715 (−17). Pre-migration: DB-Backup created + NULL-count guard returned 0. Live-Smoke verified: `client show internal_0` no longer displays `active_profile_id` line; `client set-profile` rejected with argparse `invalid choice` (rc=2); `client clear external_2` rc=0. Single commit on master, tag `v1.57.0`. **Strategic Sequence Phase A re-numbered:** sequence head moves from BL-05W to BL-05Z (fc_parser Backfill, S/M); Phase A shrinks from 6 to 5 entries.

**v0.48.0 changes (2026-05-11):** **BL-05Y closed 2026-05-11** — ersatzlos entfernt gemäss §0 Document Rules. Implementation across 5 APs: AP-2a M²→S1 file relocation (BL-057 absorbed), AP-2b 18 wrapper DTOs (S1 ops_clients/pending/sessions), AP-3a/b/c S2 DTO Relocation (Heavy 5 classes, Ollama 4 classes + 3 new daemon DTOs with adapter-pattern for `/status`, `api/models.py` drain + dead-code cleanup), AP-4 DTO Discipline Hook (`Gepetto/tests/test_dto_discipline.py`, AST-based, 27 Class-A endpoints + 1 count guard, parametrised). Tests 1617→1732 (+115). Live-Smoke verified across all touched surfaces (Ollama lifecycle+chat, vLLM worker lifecycle, file read/summarize). Merged to master with `--no-ff`, tag `v1.56.0`. BL-053 enriched with three Concept §A.2 drift catch-ups discovered during execution. **Strategic Sequence Phase A re-numbered:** sequence head moves from BL-05Y to BL-05W (Legacy Profile-Binding Retire, S); Phase A shrinks from 7 to 6 entries.

**v0.47.0 changes (2026-05-10):** **BL-05Y Concept v2.0 produced** — Verdichtung von v1.0 plus IST-Verification (Phase 2). Triangle-Pass-3-Korrekturen (ChatGPT 2026-05-10) integriert: Header-V1.4-Konformität wiederhergestellt, Test-Move-Reste entfernt, `HeavyResolvePreviewResponse` komplett aus dem Scope entfernt, `/api/chat` von Class A nach Class C verschoben. Zwei Backlog-Verpflichtungen aus BL-05Y v2.0 §A.7 jetzt eingearbeitet: **(1) BL-064 erweitert** um Absorption von `/api/heavy/resolve-preview` Multi-Shape Discipline (Discriminated-Union-Schema); Operator-Decision OQ-B γ verschiebt Multi-Shape-Endpoint aus BL-05Y. **(2) BL-053 ergänzt** um Catch-Up-Eintrag: Q6 Coding-Invariants-Promotion der DTO-Discipline-Hook-Regel als sub-rule in `Coding_Invariants.md`. BL-05Y selbst bleibt READY/M+/A1, kein Status-Change. BL-057 war bereits in v0.46.0 entfernt.

**v0.46.0 changes (2026-05-08):** **BL-05Y Concept v1.0 persisted** as `workspace/BL-05Y_Concept.md` after Triangle Pass 1 + Pass 2 (ChatGPT + Gemini + DeepSeek) and Coding Invariants Check (7 PASS, 3 PARTIAL accepted by Operator: #2 Semantic Ownership, #3 Observable Encapsulation `NEEDS-EPOPTIS-CONTRACT`, #4 No Cross-Domain Shortcuts). **BL-05Y scope expanded** from "DTO Discipline Hook (S, OPS)" to **"UI DTO Contract Normalization + Ops Endpoint Realignment + Discipline Hook (M+, REF/OPS)"** — absorbs BL-057 per Operator decision Option B 2026-05-08. **BL-057 (S1 Ops Endpoint Ownership Realignment) removed** from active backlog (absorbed into BL-05Y AP-2a). Detail Card replaced; Cluster I row updated; Strategic Sequence Phase A re-numbered (A3 was BL-057, removed; sequence shrinks from 8 to 7 entries). Concept covers 5 APs after Lifecycle Step 5: AP-1 mechanical inventory verification, AP-2a physical relocation M²→S1, AP-2b S1 ops + relocated M² wrapper DTOs (14 explicit), AP-3 S2 DTO relocation, AP-4 Pytest discipline hook with allowlist, AP-5 closure.

**v0.45.0 changes (2026-05-08):** **BL-061 (M² UI-DTO Layer) closed 2026-05-08** — ersatzlos entfernt gemäss §0 Document Rules ("Done items are removed, not archived"). Implementation: Pydantic-Modul `Gepetto/M2/dtos/ui/profiles.py` mit `UnifiedProfileDTO` (12 Felder für `/api/profiles`) und `WorkerModelDTO` (6 Felder für `/api/worker/models`); 3 Endpoints umgestellt; Pytest 1604 → 1617 (+13 Tests, alle grün); Live-Smoke 2026-05-08 verifiziert: beide Endpoints liefern korrektes Schema, OpenAPI-Schema unter `/m2/docs` typisiert. Phase A re-nummeriert: BL-05Y wird neuer A1-Sequence-Head. BL-064 Dependencies-Vermerk auf BL-061 closed aktualisiert.

**v0.44.0 changes (2026-05-08):** BL-061 Pre-Build IST-Lese 2026-05-08 ergab Scope-Schnitt. Original-Scope (3 DTOs: Profiles + WorkerModels + Execute) reduziert auf 2 DTOs (Profiles + WorkerModels) — `ExecuteResponseDTO` ausgegliedert in **neue BL-064 (M² /execute Response Contract)**, weil `/execute`-Output Multi-Shape ist (3 Erfolgs-Varianten via `forward_to_s5`/`normalize_s2_response`, 4 Error-Codes mit Schema-Drift) und Cross-Service-Verträge zu S2/S5 berührt, die nicht mit-entschieden wurden. BL-064 ist `ARCH`-Type, Triangle-pflichtig, IDEA-Maturity. Strategic-Sequence-Einordnung deferred bis BL-061-Closure (Operator-Entscheidung 2026-05-08).

**v0.43.0 changes (2026-05-08):** Backlog-Hygiene-Pass post-BL-051-closure. **BL-048 (WITHDRAWN 2026-04-30)**, **BL-049 (MERGED INTO BL-051 AP-5)** und **BL-059 (RESOLVED — verifiziert 2026-05-08)** ersatzlos entfernt gemäss §0 Document Rules ("Done items are removed, not archived"). BL-059-Verifikation: Code-Lese in `access_service.py:131` zeigt `WORKSPACE_ROOT_CHANGE_REJECT_REASON = "rejected_workspace_change"` als spezifische Konstante (gesetzt während BL-051 AP-6 `df35c4f` per Concept v0.8.4 §2.5 / Gemini-Pass-1 #4); Test-Pin in `test_workspace_root_per_client.py:506` aktiv. Original-Befund F10 ("Reason ist generisch `Request rejected`, nicht von Operator-Reject unterscheidbar") ist damit aufgelöst — Operator-Reject liefert `"manually_rejected"`, Auto-Reject-on-Root-Change liefert `"rejected_workspace_change"`, Diskriminierbarkeit gegeben. Cluster-A-Restspur ("empty after BL-047 closure 2026-04-30") und Cluster-C-Notiz zu BL-048/049 ebenfalls entfernt. **BL-058-Drift behoben:** war seit v0.40.0 mit Detail-Card aber nicht in der Cluster-I-Tabelle in §2 — jetzt ergänzt. **Strategic Sequence Phase A re-nummeriert:** A1=BL-061 (war A2), A2=BL-05Y (war A3) etc.; A10 entfällt. Sequence-Head wechselt von BL-059 auf BL-061 (M² UI-DTO Layer).

**v0.42.0 changes (2026-05-08):** Neu **BL-060 (PathResolver — I/O-Komponenten Workspace-stateless)** in Cluster I, aufgekommen bei BL-051 AP-11d Pre-Build Code-Survey 2026-05-08. AP-11d retired die operative Workspace-Achse (Endpoint-Router, tote Methoden in `access_service.py`), aber `self.workspace_root` als Bootstrap-Anker für I/O-Komponenten (`FileOperations`, `WriteExecutor`, `ConfirmationHub`) bleibt erhalten. BL-060 löst diese Architektur-Schuld via zentralem `PathResolver`, der `(client_id, requested_path) → AbsolutePath` macht; I/O-Komponenten werden dann Workspace-stateless. Triangle-Review-Pflicht. Sequence-Position #3 (Catch-Up post-BL-051), primärer Folge-AP nach BL-051-Closure.

**v0.41.0 changes (2026-05-06):** **BL-036 (Multi-device setup) konkretisiert** von vager Vision zur Backend-Konsolidierungs-Architektur. Aufgekommen während BL-051 AP-10.5c P3 (Backend-IST-Lese 2026-05-06): Backend ist heute strukturell single-client (RuntimeManager-Singleton, Heavy-Endpoints ohne `slot_id`, Agent-URL hardcoded aus Config). Operator-Entscheidung 2026-05-06: AP-10.5c-Scope geschrumpft auf Frontend-only mit n=1 plus Migration-007-Backfill; Backend-Per-Client-Architektur wandert in BL-036, das von vager Vision zur konkreten BL aufgewertet wird. Triangle-Review-Pflicht vor Concept-Schreibung. ProArt P16 als Erst-Konsument. Strategic Sequence Position TBD nach BL-051-Closure.

**v0.40.0 changes (2026-05-05):** Two new catch-up items added to Cluster I, both surfaced during BL-051 AP-10.5b: **BL-058 (MCP/HTTP Adapter S1-Routing-Erzwingung)** addresses Smoke-Finding F3 — MCP-Adapter kann heute (Behauptung aus Handoff, nicht code-verifiziert) Tool-Calls auch dann ausführen, wenn der S1-Service down ist, weil keine HTTP-Trennung zwischen Adapter und S1-Bibliothek existiert; das umgeht Audit/Tracking. **BL-059 (ConfirmationHub Reason-String generisch für Auto-Reject)** addresses F10 — niedrige Priorität, Reason-String-Asymmetrie bei Auto-Reject-on-Root-Change. Strategic Sequence #3 catch-up list ergänzt um BL-058 + BL-059. ID-Bereich V–Z gefüllt; numerische IDs gewählt analog zu BL-057.

**v0.39.0 changes (2026-05-03):** New catch-up item BL-057 (S1 Ops Endpoint Ownership Realignment) added to Cluster I. Aufgekommen während BL-051 AP-3 (2026-05-03): DTOs für Pending/Sessions liegen sauber in S1 (`Gepetto/EC/file_service/dtos/ui/sessions.py`), aber die Endpoints, die sie servieren werden, liegen physisch in M² (`Gepetto/M2/flow/http_endpoints_ops_pending.py`, `Gepetto/M2/identity/http_endpoints_ops_sessions.py`). ID-Bereich V–Z war gefüllt; numerische ID gewählt, weil der Trigger erst während Implementation entstand (nicht während Concept-Reservierung). Strategic Sequence #3 catch-up list ergänzt um BL-057.

**v0.38.0 changes (2026-05-02):** Sync mit BL-051 Concept v0.8.3 (Repository-Surface-Pragmatismus + ChatGPT-Pass-6 Mini-Fixes + Gemini-Pass-1 Resolutions). BL-051-Detail-Card Concept-Status und Triangle-Resolutions auf v0.8.3 aktualisiert. Strategic Sequence #2 Concept-Versions-Verweis aktualisiert.

**v0.37.0 changes (2026-05-02):** New catch-up item BL-05V (`GovernanceTooling`-Aufteilung) added to Cluster I, reflecting v0.8.2-Patch in BL-051 Concept (Repository-Surface in MK pragmatically uses Import-Guard instead of new `ClientGovernanceStore` class). Strategic Sequence #3 catch-up list ergänzt um BL-05V.

---

## 0. Document Rules

- Single source of truth for all backlog items.
- Master.md Section 6 retains only: Current Phase, Branch, Last Completed, Blockers.
- Items leave this document only by: promotion to WP (→ Strategic Plan) or deletion.
- Done items are removed, not archived.
- Tables > Prose. If it's not scannable → fix it.
- Every item MUST have a Detail Card (Section 3). A row without card = incomplete.
- All content in English.

### Intake Gate (before assigning a BL-ID)

Every new item MUST pass these checks before receiving a BL-number:

| # | Check | How |
|---|-------|-----|
| 1 | **Not a duplicate** | Search Section 2 titles + Section 3 cards for overlapping scope. If overlap found: merge into existing item, do not create new. |
| 2 | **Not already done** | Check Master.md Section 6 "Last Completed" and Phase3_Strategic_Plan.md history. If completed in a prior WP: reject. |
| 3 | **Not covered by active WP** | If a current WP already addresses this: add as note to that WP, not as backlog item. |
| 4 | **Actionable** | Item must describe a concrete change or investigation. Vague observations ("UI could be better") go to Icebox (Section 4), not the Backlog. |
| 5 | **Owner identified** | Is this a Gepetto team item, an external dependency (NVIDIA bugreport), or a Mirko-only task (Notion export)? Tag accordingly. |

**Merge rule:** If a new finding enriches an existing item (e.g., better root cause analysis for an existing BUG), update the existing Detail Card — do NOT create a second item.

**Retirement rule:** Items that have been IDEA for >60 days without any analysis move to Icebox. Items in Icebox for >90 days without promotion are deleted. **Exceptions — never auto-retire:**
- Items with Scope `ARCH` (Target Architecture commitments like Epoptis, CORDIS)
- Items with Type `BUG` and an external dependency (e.g., waiting for NVIDIA fix)
- Items explicitly tagged `PROTECTED` in their Detail Card

Protected items are reviewed manually during backlog triage, not auto-expired.

---

## 1. Taxonomy

| Dimension | Values | Purpose |
|-----------|--------|---------|
| **Module** | `EC` · `M2` · `MK` · `EPOPTIS` · `CORDIS` · `SPARK` · `INFRA` · `CROSS` | Where in Target Architecture |
| **Component** | `S0`–`S5` · `UI` · `Agent` · `—` | Granular location (within Module) |
| **Type** | `BUG` · `REF` · `FEAT` · `NEW` · `OPS` · `SPIKE` · `RESEARCH` | What kind of change |
| **Scope** | `LOCAL` · `CROSS` · `ARCH` | Blast radius |
| **Size** | `S` · `M` · `L` · `XL` | Effort (S < 1d, M ~days, L > 1w, XL = split first) |
| **Maturity** | `IDEA` · `INSUFFICIENT` · `READY` | Can it start tomorrow? |
| **Date** | ISO date | When identified or last verified |

### Type Definitions

| Code | Meaning | Detail Card requires |
|------|---------|---------------------|
| `BUG` | Fix broken behavior | Symptom, Precondition, Expected Behavior, Reproduction |
| `REF` | Restructure without behavior change | Current State, Target State, Affected Files |
| `FEAT` | New capability in existing component | Goal, Acceptance Criteria, Affected Components |
| `NEW` | New module or service | Vision, Scope Boundary, Dependencies |
| `OPS` | Infrastructure / DevOps / Housekeeping | Current State, Action, Verification |
| `SPIKE` | Time-boxed investigation (1–2 days, specific question) | Question, Success Criteria, Time-Box |
| `RESEARCH` | Open exploration, may produce multiple findings/options | Topic, Motivation, Expected Output Format |

### Scope Definitions

| Code | Meaning | Implication |
|------|---------|-------------|
| `LOCAL` | Single component | Claude can execute autonomously |
| `CROSS` | Multiple components / modules | Needs coordination, possibly breakout session |
| `ARCH` | Affects invariants or Target Architecture | Requires Triangle Review |

### Maturity Definitions

| Code | Meaning | Implication |
|------|---------|-------------|
| `IDEA` | Raw idea, no analysis performed | Needs investigation before plannable |
| `INSUFFICIENT` | Partially analyzed, Detail Card incomplete or outdated | Needs targeted review before promotion to READY |
| `READY` | Fully analyzed, acceptance criteria clear, Detail Card complete | Can be promoted to WP immediately |

---

## 2. Backlog (clustered)

### Cluster A — Refactoring Sprint (small, fast, low-risk)

*(empty)*

### Cluster B — UI/UX Polish

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-026 | System prompt / bootstrap visible + editable in UI | EC | UI | FEAT | CROSS | M | IDEA | 2026-03-24 |

### Cluster C — Governance & Security

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-037 | Security audit for Gepetto OS | CROSS | — | SPIKE | CROSS | M | IDEA | 2026-03-24 |

### Cluster D — Spark Housekeeping

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-018 | NVIDIA bugreport: Scout+rc7 MoE deadlock SM121 | SPARK | — | BUG | LOCAL | S | INSUFFICIENT | 2026-03-20 |
| BL-019 | Phi-4-reasoning-plus: vLLM model handle + reasoning timeout | SPARK | — | BUG | LOCAL | M | INSUFFICIENT | 2026-04-17 |
| BL-020 | Consolidate model caches (two cache dirs) | SPARK | — | OPS | LOCAL | S | INSUFFICIENT | 2026-03-24 |
| BL-021 | Clean old containers (vLLM 26.01, TRT rc2) | SPARK | — | OPS | LOCAL | S | INSUFFICIENT | 2026-03-24 |
| BL-039 | Automated LLM container update checks | SPARK | Agent | FEAT | LOCAL | M | IDEA | 2026-03-24 |

### Cluster E — Architecture Evolution (Triangle Review)

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-001 | Epoptis: Observer subsystem (telemetry, audit, anomaly) | EPOPTIS | — | NEW | ARCH | XL | INSUFFICIENT | 2026-03-24 |
| BL-014 | CORDIS rebuild (dialectical knowledge base) | CORDIS | — | RESEARCH | ARCH | XL | IDEA | 2026-03-24 |
| BL-029 | Domain restructuring: EC Router→M2, Spark Agent→EC? | CROSS | — | RESEARCH | ARCH | XL | IDEA | 2026-03-24 |
| BL-036 | Multi-device setup (second device, laptop workflow) | INFRA | — | NEW | ARCH | XL | IDEA | 2026-03-24 |
| BL-041 | EC/Router streaming (reduced scope — discovery + direct connect absorbed by BL-046) | EC | S2 | RESEARCH | ARCH | L | IDEA | 2026-04-20 |
| BL-050 | Profile Generator Infrastructure (DB → Script + Spec-YAML) | EC | S0 | NEW | CROSS | L | IDEA | 2026-04-29 |
| BL-052 | Phase 4.1.1 Reactivation: Profile + Runtime Refresh | CROSS | — | OPS | CROSS | L | IDEA | 2026-04-29 |

### Cluster F — Infrastructure, Data & Services

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-006 | Git Service (Phase 2.9.5) | EC | — | NEW | CROSS | L | INSUFFICIENT | 2025-xx-xx |
| BL-016 | Spark Wave 3: 14 new profiles | SPARK | Agent | OPS | LOCAL | L | INSUFFICIENT | 2026-03-20 |
| BL-017 | SGLang runtime integration | SPARK | Agent | SPIKE | CROSS | L | IDEA | 2026-03-24 |
| BL-042 | ChatGPT as client via MCP or HTTP | EC | S1 | FEAT | CROSS | M | IDEA | 2026-03-24 |
| BL-054 | Database Resilience & Recovery Strategy | INFRA | — | SPIKE | CROSS | M | IDEA | 2026-05-01 |
| BL-055 | Registry Seed / Reconstructability | EC | S0 | NEW | CROSS | M | IDEA | 2026-05-01 |
| BL-056 | Schema Change Generator (Migration + Dataclass + Store + Tests) | INFRA | — | NEW | CROSS | L | IDEA | 2026-05-01 |
| BL-065 | Test-Suite Plausibility & Sinnhaftigkeits-Audit | CROSS | — | RESEARCH | CROSS | M | IDEA | 2026-05-13 |

### Cluster G — Research & Spikes

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-028 | Research: alternative tool access for local LLMs (beyond HTTP) | EC | S1 | RESEARCH | CROSS | M | IDEA | 2026-03-24 |

### Cluster H — Documentation

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-053 | Documentation Refresh Sweep (post-BL-051) | CROSS | — | OPS | CROSS | M | READY | 2026-05-08 |

### Cluster I — Catch-Up from BL-051 (deferred-trigger-on-BL-051-closure)

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-05V | `GovernanceTooling`-Aufteilung (separate Repository-Klassen für MK-Schreibflächen) | MK | — | REF | LOCAL | M | IDEA | 2026-05-02 |
| BL-05X | Storage Consolidation (Pending JSONL → SQLite) | EC | S1 | REF | CROSS | M | IDEA | 2026-05-01 |
| BL-058 | MCP/HTTP Adapter S1-Routing-Erzwingung | EC | S1 | REF | CROSS | M | IDEA | 2026-05-05 |
| BL-060 | PathResolver — I/O-Komponenten Workspace-stateless | EC | S1 | REF | CROSS | M | IDEA | 2026-05-08 |
| BL-064 | M² /execute Response Contract | M2 | — | REF | CROSS | M | IDEA | 2026-05-08 |
| BL-067 | Post-BL-051 Operations-Surface Cleanup — Sondierung | CROSS | — | REF | CROSS | M | SONDIERUNG | 2026-05-14 |

---

## 2a. Strategic Sequence (Re-Sequenced 2026-05-08, post BL-051 closure)

The execution order was re-organized 2026-05-08 after BL-051 closure with explicit goal of fast backlog reduction: smallest/most mechanical items first, strategic architecture items after. The previous closure-list (BL-047 closed 2026-04-30, BL-051 closed 2026-05-08, BL-046 retention removed 2026-05-08) is preserved in commit history and master.md.

*Phase A — Operative Cohort (Quick-Win, smallest first):*

| # | BL | Effort | Charakter |
|---|----|--------|-----------|
| A1 | BL-053 | M | Documentation Refresh Sweep |
| A2 | BL-05V | M | GovernanceTooling-Aufteilung (nur wenn produktiv nötig) |
| A3 | BL-05X | M | Storage Consolidation (JSONL→SQLite) |
| A4 | BL-063 | M | Correlation ID Discipline (Cross-Service) |

*Phase B — Strategic Architecture Items (after Phase A or parallel from A7+):*

| # | Item | Form |
|---|------|------|
| B1 | BL-060 | PathResolver — I/O-Komponenten Workspace-stateless (Triangle) |
| B2 | BL-058 | MCP/HTTP Adapter S1-Routing-Erzwingung (Triangle, Sicherheit) |
| B3 | BL-062 | Identity & Trust Model (Triangle, hängt teils an B2) |
| B4 | BL-055 → BL-054 → BL-056 | Database Resilience Sequence |
| B5 | BL-036 | Multi-device setup (XL, eigener Concept-Pass + Triangle) |
| B6 | BL-050 + BL-052 gekoppelt | Profile Generator + Phase 4.1.1 Reactivation |

*Off-Strategic-Sequence (langfristige Vision, kein heute geplanter Trigger):* BL-014 (CORDIS rebuild), BL-029 (Domain restructuring), BL-041 (EC/Router streaming).

Sequence is binding for ordering decisions; items can split into multiple WPs if scope warrants, but the relative order does not change without explicit re-decision. **Current sequence head: A1 (BL-053).**

**Open sequence question:** **BL-036 (Multi-device setup)** wurde 2026-05-06 von vager Vision zur konkreten Backend-Konsolidierungs-BL aufgewertet. Triangle-Review-Pflicht vor Concept-Schreibung. Position B5 ist eine Setzung; je nach Wert-Druck könnte BL-036 nach vorne gezogen werden (z.B. wenn ProArt produktiv werden soll).

---

## 3. Detail Cards

### BL-001 — Epoptis: Observer subsystem

**Type:** `NEW` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Vision:** Pure Observer for Gepetto OS — telemetry collection, audit trail, anomaly detection. No registry responsibility (moved to S0 in WP 3.4).
- **Scope Boundary:** Strand 1 (System Inventory — what's running, health status) + Strand 2 (Nervous System — event streams, anomaly alerts). NOT a control plane.
- **Strand 1 Concrete Ideas:** File/service dependency database — map which service depends on which files, configs, and other services. Foundation for impact analysis.
- **Strand 2 Toolchain Ideas:** LSP server integration, linter, structure analyzer, Mermaid diagram generation, other static analysis tools. → RESEARCH needed to evaluate which tools exist and which are useful.
- **Dependencies:** S0 Registry (✅ satisfied since WP 3.4). Needs access to all service health endpoints.
- **Why INSUFFICIENT:** Architecture for event collection undefined (push vs pull?). Storage backend undecided. XL — must be broken into sub-WPs.

---

### BL-006 — Git Service (Phase 2.9.5)

**Type:** `NEW` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2025-xx-xx

- **Why INSUFFICIENT:** Spec predates current architecture. Needs fresh IST analysis.

---

### BL-014 — CORDIS rebuild (dialectical knowledge base)

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Dependencies:** BL-001 (Epoptis first). No analysis yet.

---

### BL-016 — Spark Wave 3: 14 new profiles

**Type:** `OPS` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-20

- **Why INSUFFICIENT:** Profile list not documented. Which models, which runtimes, priority order undefined.

---

### BL-017 — SGLang runtime integration

**Type:** `SPIKE` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Question:** Can SGLang complement vLLM? Container downloaded, untested. 1-day spike.

---

### BL-018 — NVIDIA bugreport: Scout+rc7 MoE deadlock

**Type:** `BUG` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-20

- **External dependency.** Bugreport status unknown.

---

### BL-019 — Phi-4-reasoning-plus: vLLM model handle + reasoning timeout

**Type:** `BUG` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-04-17

- **Original Issue:** fp8 kv-cache produces garbage on vLLM. **Resolved:** Root cause was wrong model variant — `nvidia/Phi-4-reasoning-plus-FP4` is TRT-only, nicht für vLLM. NVIDIA Playbook hatte den Handle selbst falsch dokumentiert (Forum-Korrektur bestätigt). vLLM-Profil auf `nvidia/Phi-4-reasoning-plus-NVFP4` umgestellt.
- **Verbleibendes Problem:** Phi-4-reasoning-plus denkt exzessiv lang (17+ Minuten für einfache Chat-Anfragen). S2 Router Upstream-Timeout (504) bevor Antwort kommt. Betrifft sowohl vLLM (NVFP4) als auch TRT (FP4).
- **Root Cause:** Phi-4-reasoning-plus erzeugt ~50% mehr Tokens als Phi-4-reasoning (laut Microsoft). Ohne `max_tokens`-Begrenzung und ohne `</think>`-Handling auf Client-Seite sind die Reasoning-Ketten praktisch endlos.
- **Empfohlene Maßnahmen (aus Research):**
  - `max_tokens` auf 1024–2048 begrenzen
  - Kein `--reasoning-parser` verwenden (kein Phi-4-Parser in vLLM vorhanden)
  - `<think>` als normalen Text behandeln, clientseitig trennen
  - Optional: Stop-Sequence `</think>` setzen
  - System-Prompt mit klarer Thought/Solution-Trennung (Microsoft-Muster)
- **Betroffene Profile:** `vllm-phi4-fp4` (jetzt NVFP4), `trt-phi4-fp4`
- **Verdict:** conditional (excessive reasoning time, requires max_tokens limits)
- **Why INSUFFICIENT:** Fix erfordert Änderungen an S2 Router (Timeout-Erhöhung oder Streaming), Worker-System-Prompt, und ggf. UI (Think-Block-Darstellung). Konzeptentscheidung nötig.

---

### BL-020 — Consolidate model caches

**Type:** `OPS` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24

- **Why INSUFFICIENT:** Which directories? Need Spark filesystem inspection.

---

### BL-021 — Clean old containers

**Type:** `OPS` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24

- **Why INSUFFICIENT:** Need cross-check Registry DB + profile scripts against container images.

---

### BL-026 — System prompt / bootstrap visible + editable in UI

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-04-12

- **Goal:** Operator can view/modify Worker system prompt from Workbench UI. Governance question: should operators override MK instructions?
- **Constraint (Triangle 2026-04-12):** Only context *additions* to system prompt, never MK-core-prompt replacement. Operator must not bypass `worker_governance.yaml` security directives.
- **Deferred:** Will be addressed as part of the broader LLM Memory Handling concept. Not a standalone UI feature.

---

### BL-028 — Research: alternative tool access for local LLMs

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Topic:** Alternatives to HTTP adapter: direct function calling, gRPC, WebSocket, shared-memory, Unix sockets, API endpoints.
- **Expected Output:** Comparison document with recommendation.

---

### BL-029 — Domain restructuring: EC Router→M2, Spark Agent→EC?

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Topic:** Router placement in M2 domain? Spark Agent under EC? Target Architecture validation needed.

---


### BL-036 — Multi-device setup (second device, laptop workflow)

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-05-06 | `PROTECTED`

- **Vision:** Multi-Client-Architektur produktiv machen — zweites Device (ProArt P16) deploybar, Operator-Workflow "neuer Client = DB-Eintrag + Agent-Deployment + Profile in DB" funktioniert ohne Code-Änderungen am Backend. Erste Device parallel zur zweiten läuft als Single-Active-pro-Client. ProArt ist Test-Case und produktiver Konsument.
- **Genesis:** BL-036 stand seit Phase 3.4 als vage "second device, laptop workflow"-Vision im Backlog. **Während BL-051 AP-10.5c (UI Per-Client-Restructure)** wurde 2026-05-06 sichtbar, dass das Backend heute strukturell single-client ist (RuntimeManager-Singleton, `/heavy/*`-Endpoints ohne `slot_id`-Argument, Agent-URL hardcoded aus Config statt DB). AP-10.5c hat den Frontend-Code Multi-Client-strukturiert vorbereitet (Akkordeon-pro-Client, n=1 funktional), aber die Backend-Architektur muss in einem eigenen, Triangle-reviewten BL umgesetzt werden. BL-036 wird damit von vager Vision zur konkreten Backend-Konsolidierung mit ProArt als Erst-Konsumenten.
- **Operator-Workflow nach BL-036-Closure:**
  1. Operator legt neuen Client in `governance.db.clients` an (CLI oder UI)
  2. Operator deployed Agent auf der Device (manuell oder über Deployment-Skript)
  3. Profile für neuen Client in `registry.db.runtime_instances` (manuell oder via BL-050 Profile-Generator)
  4. UI-Akkordeon erscheint automatisch für neuen Client — **kein Code-Eingriff**
- **Anticipated scope (placeholder, not authoritative — to be Triangle-reviewed):**
  - **DB-Schema-Erweiterung `governance.db.clients`:** Agent-Adressierbarkeit. Vorläufige Vorschläge (Triangle-Frage):
    - **Variante α:** `agent_url TEXT` (eine Spalte mit voller URL)
    - **Variante β:** `agent_host TEXT` + `agent_port INTEGER` (zwei Spalten, expliziter)
    - **Variante γ:** Eigene Tabelle `agents` mit `client_id`, `host`, `port`, `health_url` (falls Konfiguration komplexer wird)
  - **`RuntimeManager` Singleton → Per-Client-Map:** S2-Service-Bootstrap erzeugt einen `RuntimeManager` pro `is_bound`-Slot. Heute eine Instanz, nach BL-036 Map `slot_id → RuntimeManager`.
  - **Heavy-Endpoints werden `slot_id`-aware:** `POST /api/heavy/{slot_id}/load`, `POST /api/heavy/{slot_id}/stop`, `GET /api/heavy/{slot_id}/status` (oder ähnliche Schema-Variante — Triangle-Frage). Heutige `/api/heavy/*`-Endpoints werden retired oder als shorthand auf den ersten Slot weitergeleitet.
  - **`/api/clients/{slot_id}/status` (existiert bereits, AP-7 7-γ) wird primäre Polling-Quelle:** Frontend pollt diese statt heutiger globaler `/heavy/status`. DTO `ClientRuntimeStatusDTO` muss um Health-Check-Felder und `last_error` erweitert werden, die heute nur in `RuntimeStatusUiDTO` leben.
  - **DB-First-Status-Read:** `runtime_instances.runtime_status` wird kanonische Source-of-Truth für Lifecycle-Status. RuntimeManager-Memory-State wird Read-Through-Cache, nicht Source. Eliminiert die heute bestehende doppelte Wahrheit zwischen Memory und DB (BL-046 §Phase 4.1.1 Reactivation-Tech-Debt).
  - **Frontend-Polling-Migration:** RuntimeLaunch-Panel iteriert über bound visible Clients, pollt pro Client `/api/clients/{slot_id}/status`. Akkordeon-pro-Client-Struktur aus AP-10.5c bleibt unverändert — nur die Datenquelle wechselt.
  - **Agent-Deployment-Workflow:** Dokumentation oder Skript für "neuer Client = neuer Agent". Triangle-Frage: Skript-only, CLI-Subcommand, oder UI-Trigger?
  - **ProArt-Hardware-Integration:** ARM64 / GB10 / 128GB UMA. Agent-Build für ARM64 (heute Spark-Agent ist x86_64). Profile-Templates für ProArt-Hardware-Klasse.
  - **Single-Active-pro-Client:** UI-Regel bleibt (aus AP-10.5c P1). Backend-Erzwingung pro `RuntimeManager`-Instanz, nicht global.
- **Why IDEA:**
  - Architektur-Entscheidungen (DB-Schema-Variante α/β/γ, Endpoint-Schema, DB-First-Read-Strategie) sind Triangle-Review-pflichtig vor Code-Phase
  - Konkreter Sub-AP-Schnitt entsteht aus Triangle-Review-Ergebnissen
  - ProArt-Hardware-Spezifika sind heute nicht eindeutig dokumentiert (ARM64-Agent-Build, Profile-Template-Format für GB10)
- **Dependencies:**
  - **BL-051 fully merged** (Pflicht): AP-10.5c Frontend muss Multi-Client-strukturiert ready sein, AP-11/AP-12 Cleanup muss durch sein. Ohne BL-051-Closure wird Backend-Refactor in BL-036 von altem Code-Ballast belastet.
  - **BL-058 NICHT Pflicht aber synergetisch:** F3-MCP-Adapter-S1-Routing-Erzwingung wird in BL-058 adressiert. Wenn BL-058 vor BL-036 läuft, ist die Sicherheits-Architektur sauber. Wenn BL-036 zuerst, muss F3 separat verifiziert werden.
  - **BL-050 nicht Pflicht aber synergetisch:** Profile-Generator macht den "Profile für neuen Client"-Schritt komfortabel. Ohne BL-050 muss Operator Profile manuell in DB anlegen.
- **Estimated Aufwand:** XL. Mehrere AP-Pakete:
  - DB-Schema-Erweiterung + Migration
  - RuntimeManager-Refactor + Bootstrap-Änderung
  - Heavy-Endpoint-Schema-Änderung
  - DTO-Erweiterung (`ClientRuntimeStatusDTO`)
  - Frontend-Polling-Migration
  - ProArt-Hardware-Integration (ARM64-Agent, Profile-Templates)
  - Pytest-Erweiterungen (Multi-Client-Szenarien)
  - Live-Smoke mit ProArt als Test-Case
- **Triangle-Review-Pflicht:** **JA, vor Concept-Schreibung.** ChatGPT + Gemini + DeepSeek. Architekturfragen die Triangle entscheiden soll: DB-Schema-Variante, Endpoint-URL-Schema, RuntimeManager-Map vs. anderes Modell, DB-First-Read-Mechanik, Agent-Deployment-Trigger.
- **Not in scope:**
  - Multi-Device-Profile-Routing innerhalb desselben Models (wenn ein Modell auf mehreren Devices laufen könnte) — spätere Phase
  - Worker-Routing zwischen Devices — BL-051 hatte das für S5 vorbereitet, produktive Aktivierung ist eigene Phase
  - Agent-Auto-Discovery / mDNS / Service-Discovery — explizite DB-Eintrag-Variante ist die einfachere
  - Multi-Operator (mehrere Operator-UIs gleichzeitig) — separate Sicherheits-Frage
- **Strategic Sequence Position:** **TBD** — zu entscheiden nach BL-051-Closure. Erwartete Position zwischen BL-051-Closure und BL-055/054/056 (Database Resilience), oder parallel dazu. Operator-Entscheidung 2026-05-06.
- **Carry-over from earlier vision:** Original vision (Phase 3.4 Era) bezog sich auf BL-002 und WP-3.4.1 als Vorbedingungen. Beide sind heute durch BL-046 Slice 1+2 und BL-051 abgedeckt; BL-036 erbt damit den vollen post-BL-051-Kontext.

---

### BL-037 — Security audit for Gepetto OS

**Type:** `SPIKE` | **Maturity:** `IDEA` | **Last verified:** 2026-04-12

- **Question:** Security vulnerabilities? Network exposure, auth gaps, injection vectors. 1-2 day spike.
- **Status:** Deferred — waiting on full functioning workbench / external-ready state. Not actionable until Gepetto is feature-complete for external access scenarios.

---

### BL-039 — Automated LLM container update checks

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Auto-detect new container versions for vLLM/TRT/SGLang on Spark. Alert or auto-download.
- **Why IDEA:** No analysis on NGC API / Docker Hub tag polling.

---

### BL-041 — EC/Router streaming (reduced scope)

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-04-20 | `PROTECTED`

- **Topic:** Streaming (SSE/WebSocket) for long-running LLM responses.
- **Motivation:** Current request/response requires full response before display. Streaming improves UX for reasoning-heavy models.
- **Scope reduction (2026-04-20):** The original scope covered three topics — streaming, direct UI-to-EC connect, and service discovery. The latter two are now **absorbed by BL-046** (Public-Safe-Discovery via direct EC endpoints with curated DTOs). BL-041 retains only the streaming aspect, which is a transport-layer question independent of BL-046's data architecture work.
- **Dependencies:** Related to BL-036.

---

### BL-050 — Profile Generator Infrastructure (DB → Script + Spec-YAML)

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-04-29

- **Strategic coupling (decided 2026-04-29):** BL-050 and BL-052 (Phase 4.1.1 Reactivation) are **executed as a coupled pair** at sequence position #6. The Generator is built and immediately deployed as the productive tool for the Profile + Runtime Refresh use case. This avoids two failure modes: (a) building the Generator on hypotheses without a real use case, then waiting weeks for first productive use, and (b) running 4.1.1 with three manual layers (per Slice-2-Übergangsklausel) and then having no productive trigger left to test the Generator on. The coupling makes the Generator's Round-trip-Verifikation a real Live-Smoke and gives 4.1.1 the tooling it would otherwise force into manual mode. BL-052 acts as fallback if the Generator design proves blocked: 4.1.1 can always retreat to the manual three-layer mode under the Slice-2-Übergangsklausel.
- **Trigger:** Originally Charter §11 Slice 3, deferred during BL-046 Slice 2 planning (2026-04-26) to reduce Slice-2 complexity. Additional trigger: when profile count > ~50 OR Multi-Device (ProArt productive) OR drift incidents between Script/Spec and DB-Row become recurring. **Scope expanded 2026-04-27** to include Spec-YAML generation — see Charter v0.7.6 KR-14 transitional clause.
- **Vision:** Strategy-Pattern-Generator per Runtime (vLLM, TensorRT, SGLang). Reads a `runtime_instances` row from `EC/registry.db`, produces **two outputs in a single pass**: (1) a runnable shell script on the target device, (2) a Spark-Agent spec-YAML for the resolver. Idempotent. Hand-edit detection (warns or overwrites — TBD).
- **Why two outputs in one generator:** Both are derived artifacts from the same DB row, both consume the same runtime-specific configuration (`cli_flags`, `quirks`, KV-cache fields, context bounds). Splitting into two generators would duplicate the runtime-strategy dispatch and the DB-read path. Single Profile-Generator with two output emitters per runtime keeps the responsibility unified.
- **Charter Reference:** KR-14 ("unidirectional data flow: Tooling → DB → Generator → Script + Spec-YAML"). Charter §3.2: "The shell script on the device and the Spark-Agent spec YAML are derived artifacts in the target state, generated from the DB row by BL-050's Profile-Generator."
- **Slice-2-Übergangs-Klausel (refined v0.7.6):** Until BL-050 is executed, three layers coexist: (1) Spec YAML on Spark, **manually maintained**; (2) Shell script on device, **manually maintained**; (3) Registry DB row, single source of truth for reads. Value-level overrides (KV-cache, max-context, dtype) flow via UI → Spark-Agent Resolver → script argv — no script edit needed, no spec-YAML edit needed. Structural changes (new overridable, new constraint, new argv slot, new default) require operator to edit script + spec-YAML + DB row in parallel during the transitional period. BL-050 eliminates this remaining risk. **Coupling note:** BL-052 (Phase 4.1.1) explicitly tests both modes — Generator-driven path becomes primary, Slice-2-Übergangsklausel manual path remains as documented fallback.
- **Scope:**
  - Strategy-Handler per Runtime: `VllmGenerator`, `TrtGenerator`, `SGLangGenerator`. Each consumes the runtime-specific `cli_flags` JSON (validated via Pydantic schemas from BL-046 Slice 2 — already in `tooling.py`) and produces **both** the canonical `*.sh` script template **and** the canonical `*.yaml` spec template.
  - Generator-Library: `Gepetto/EC/registry/generator/` with `base.py` (abstract Strategy with two emit methods: `emit_script()` and `emit_spec()`), `vllm.py`, `trt.py`, `sglang.py`.
  - Resurrection of `spec_generator.py` logic: helper functions + result-dataclasses preserved during Phase 2.3 are reused in the spec emitter. The Phase-2.3 `NotImplementedError` stubs in `generate_spec`, `generate_specs`, `verify_specs` get reactivated, possibly via the new generator package.
  - **Concept-Frage offen:** `overridables`, `exec_template.argv`, `expansion`, `metadata` from the old `agent_spec` JSON — wo leben die in der Spaltenwelt? Drei Optionen (siehe BL-046 Slice 2 Compact Concept v0.3 Phase 3.7 historical note before deletion): (a) neue Spalte `extras_json` als Catch-all, (b) aus `cli_flags`/`quirks` strukturell ableiten + neue Spalte für `argv`, (c) drei separate neue Spalten. Triangle-Review-pflichtig.
  - **`fc_parser` Konsument-Pfad (absorbed from BL-05Z 2026-05-11):** DB-Spalte `runtime_instances.fc_parser` existiert seit BL-046 Slice 2, ist heute 22/22 NULL, hat keinen produktiven Reader. Produktive Quellen heute: `Spark/profiles/*_start.sh` hardcoded `--tool-call-parser <wert>` (Spark) und `Gepetto/EC/workerbee/profiles/execution_profiles.yaml` `parser:`-Feld (S5-Worker-Preflight, Windows). Spark-Agent liest die YAML nicht. Concept-Pass entscheidet: (a) DB-Spalte als Single-Source-of-Truth backfillen aus heutigen Werten und Generator emittiert `--tool-call-parser ${FC_PARSER}` in Skript; (b) Spalte droppen, Parser bleibt in `cli_flags`-JSON; (c) anderes Datenmodell. Symmetrische Frage für andere YAML-Felder (`parser`, `vllm_flags`, `kv_cache_dtype`, `quirks`) — Konsistenz mit dem gewählten Pfad pflicht.
  - CLI integration: `python -m Gepetto.EC.registry.cli generate-profile <runtime_profile_id> [--output-script <path>] [--output-spec <path>] [--verify]`. Default deploys both into the corresponding `Spark/profiles/` and `Spark/agent/specs/` directories.
  - Deployment mechanism: Decision Push (Windows-Host → Device via SSH/SCP) vs. Pull (Device polls/pulls from shared mount). Multi-Device-relevant.
  - Hand-edit detection: Hash-Compare. Operator-Warnung bei Drift. Optional: Force-Overwrite.
  - Round-trip-Test: existing manually-curated scripts + spec-YAMLs ↔ generator output. Initial 22 Profile als Verify-Set für beide Outputs.
  - **Coupled-execution scope:** Concept + Implementation produce the Generator; BL-052 then uses it to refresh profiles + runtimes end-to-end. Generator pain points discovered during BL-052 are fixed in-line where small, otherwise documented as Catch-Up items.
- **Affected Components:** `EC/registry/` (generator package + tests), `Spark/profiles/` (script deployment target), `Spark/agent/specs/` (spec-YAML deployment target), `ProArt/profiles/` (when multi-device active), `master.md` §3 (Golden Path: regenerate profile script + spec).
- **Why IDEA:**
  - Generator-Templates noch nicht designt (per Runtime ein Jinja2-Template? Inline Python-String-Format? Zwei Templates pro Runtime?)
  - Datenmodell-Frage für `overridables`/`exec_template`/`expansion`/`metadata` offen (siehe oben).
  - Deployment-Mechanismus offen: Push vs. Pull. Multi-Device-Implikationen unklar.
  - Hand-edit-Strategie offen: Hard-Overwrite (Charter-konform, aber Operator-feindlich) vs. Warn-and-skip vs. Three-way-Merge.
  - Round-trip-Verifikation nötig: kann der Generator die heute manuell gepflegten Scripts + Spec-YAMLs byte-genau reproduzieren? Wenn nein, sind die Artefakte oder die DB-Rows die richtige Quelle?
- **Dependencies:**
  - BL-046 Slice 2 fully merged (`v1.53.0`) ✅. Specifically: `cli_flags` JSON-Field + Pydantic-Schemas pro Runtime + `created_via` Provenance + helper functions in `spec_generator.py` (preserved during Phase 2.3 stub).
  - BL-051 fully merged (consumer migration done — Generator can assume UI consumes via DTOs, not raw fields).
  - BL-052 executed in coupled mode (Generator's productive use case).
- **Estimated Aufwand:** L. Vergleichbar zu Slice 1 oder Slice 2 (~2-3 Wochen wenn produktiv). Scope-Erweiterung von 2026-04-27 (Spec-YAML zusätzlich zu Script) addiert moderaten Aufwand — die Strategy-Skeletons existieren ohnehin pro Runtime, Spec-Emitter ist eine zusätzliche Methode pro Strategy.
- **Not in Scope:**
  - UI-Edit-Workflow für Profile (eigenes FEAT)
  - Auto-Profile-Discovery aus laufenden Containern (Reverse-Engineering)
  - Multi-Tenant-Generator (mehrere `EC/registry.db` parallel)
- **Strategic Sequence Position:** #6a in the post-BL-046 strategic sequence (see §2a). Coupled with BL-052 (#6b).

---

### BL-052 — Phase 4.1.1 Reactivation: Profile + Runtime Refresh

**Type:** `OPS` | **Maturity:** `IDEA` | **Last verified:** 2026-04-29

- **Stub note (2026-04-29):** This is a stub entry. The detailed scope is intentionally deferred to the moment when BL-052 becomes current (after BL-051 close-out). The stub records the strategic intent, the coupling with BL-050, and the historical link to the unfinished Phase 4.1.1 work, so that none of this context is reconstructed from memory at execution time.
- **Vision:** End-to-end refresh of LLM models, runtime profiles, and container images on the Spark deployment, using the BL-050 Profile-Generator as the productive tool. First real exercise of the BL-046 DB-truth + BL-051 UI-consumer-DTO + BL-050 Generator chain in a single use case.
- **Genesis:** Phase 4.1.1 ("LLM Assessment Center, erster Epoptis-Bewohner") was the originally-scheduled next phase before BL-032 broke out and pulled focus into the data architecture rebuild (BL-046). The Phase 4.1.1 documents (`WP_4.1.1_Assessment_Center.md`, `WP_4.1_Second_Node.md`) remain in the active workspace and are the starting reference for the reactivation scope.
- **Coupling with BL-050:** Per the strategic sequence decision of 2026-04-29, BL-050 (Profile Generator) and BL-052 (4.1.1 Reactivation) are executed as a coupled pair at sequence position #6. BL-050 builds the Generator; BL-052 deploys it productively for the first time. Without this coupling, either BL-050 ends up built on hypothesis (no productive use case for weeks) or BL-052 ends up executed manually (defeating the purpose of having a Generator). The coupling is the synthesis. See BL-050 Detail Card → "Strategic coupling".
- **Anticipated scope (placeholder, not authoritative):**
  - Update model handles to current NVFP4 conventions (resolves residual FP4→NVFP4 references that BL-047 explicitly did NOT clean up).
  - Refresh container images per Section 4 of master.md (vLLM, TRT, SGLang) to current pinned versions.
  - Re-import affected `runtime_instances` rows via Generator round-trip.
  - Verify all currently-deployed profiles produce green smoke.
  - Discover and document any DB-structure weaknesses that only surface under real refresh load (this is the operator-stated value-driver for the reactivation: stress-test of the BL-046 backend in actual use).
  - Catch-up on any FP4→NVFP4 stale references in tests/docstrings exposed by the refresh.
- **Why IDEA:**
  - Detailed scope deliberately deferred until execution time (per stub-style policy agreed 2026-04-29).
  - Generator behavior (BL-050) not yet known — actual scope will adapt to what the Generator produces or fails to produce.
  - Phase 4.1.1 documents may need updating to reflect the BL-046 + BL-051 architecture changes; that update is part of BL-052 execution, not pre-work.
- **Dependencies:**
  - BL-051 fully merged (UI consumer migration done).
  - BL-050 implementation ready to deploy (Generator is the productive tool for this BL).
  - All four catch-up sources merged and stable (BL-047, BL-048, BL-049, any organic Catch-Up BL).
- **Estimated Aufwand:** L. Comparable to a Slice-level effort. Mostly OPS work (run the Generator, refresh profiles, re-deploy, verify), but with discovery overhead that is hard to estimate up front — this is the first end-to-end productive use of the new architecture.
- **Not in scope:**
  - Multi-Device productive (ProArt rollout — separate item).
  - Adding new LLM models beyond the current refresh set.
  - Container update automation (BL-039).
- **Strategic Sequence Position:** #6b in the post-BL-046 strategic sequence (see §2a). Coupled with BL-050 (#6a).
- **Input from BL-053 Phase III (2026-05-13):**
  - **Epoptis AC (PIII-17):** drei Beschreibungs-Schichten unharmonisiert (Phase-4.1.1-Konzept / Assessment Catalog / Block-Kommentare in `Gepetto/Epoptis/assessment/assessments/`). Mini-Item: `assessment/config.py` `ACCESS_CLIENT_ID = "internal_2"` als Modul-Konstante → CLI-Flag oder Device-Profile.
  - **Spark-Repo (PIII-18):** AP-I-11 ohne Code-Touch geschlossen. `agent/` + `specs/` + `profiles/` = Production. `tools/` (~240k) + `docs/` (~182k) = Sediment-Verdacht. Konkret: 3 parallele Model-Matrix-Docs in `docs/`, FACT_SHEET-Doppel (`Spark/agent/FACT_SHEET.md` vs. `workspace/FACT_SHEET_SparkAgent.md`), Sprint-Spuren in `tools/` (phase1/phase2-Skripte, parity-Skripte, `benchmark_results_2025-12-08.json`), >1000-LOC-Files `tools/benchmark_trtllm.py` (~37k) + `tools/benchmark_vllm.py` (~36k). Cleanup bundled mit Agent-Restarts im 4.1.1-Vollzug.

---

### BL-053 — Documentation Refresh Sweep (post-BL-051)

**Type:** `OPS` | **Maturity:** `IDEA` | **Last verified:** 2026-04-30

- **Trigger:** BL-051 closure. Until then, all Fact Sheets are frozen per master.md §6 Documentation Freeze rule.
- **Form (2026-05-11):** Handoff-resident, nicht als persistentes Concept-File. Drei Phasen (I Doku-Refresh + Inventar, II mechanisches Cleanup, III Refactor-BLs). 12 APs in Phase I. Phase-II-AP-Liste wird in AP-I-12 erstellt. Phase-III-BLs entstehen aus D3 + D1-escalated. Lebens-Definition und Eskalations-Trigger im Handoff. Triangle-Review für BL-053 selbst skipped.
- **Vision:** Sweep of all Fact Sheets (`workspace/FACT_SHEET_*.md`, `Gepetto/**/FACT_SHEET.md`) against the post-BL-051 code state. Re-establish documentation truth after the BL-046 + BL-047 + BL-048 + BL-049 + BL-051 cumulative changes.
- **Known inconsistencies that will be resolved here (Catch-Up log):**
  - `Gepetto/EC/registry/FACT_SHEET.md` (lines 43–48, 161): references to `python -m Gepetto.EC.registry.admin <cmd>`. The `admin.py` compat shim was dropped 2026-04-30 inline with BL-047 closure work; references must be replaced by `python -m Gepetto.EC.registry.cli <cmd>`.
  - `Gepetto/EC/registry/FACT_SHEET.md` (line 47–48): `generate-specs` examples. The function is a `NotImplementedError` stub since BL-046 Slice 2 Phase 2.3, awaiting BL-050 reactivation. Either remove examples or annotate as "deferred to BL-050".
  - **From BL-05Y (added 2026-05-10):** Q6 Coding-Invariants-Promotion. BL-05Y delivers `Gepetto/tests/test_dto_discipline.py` with header comment documenting the rule it enforces (UI-stable endpoints must declare `response_model` from `Gepetto.{EC.file_service|EC.router|M2}.dtos.ui.*`). BL-053 promotes this rule to a sub-rule in `workspace/Coding_Invariants.md` v1.0 — placement under either Invariant #1 (Interface First) or #8 (Deterministic Contracts), to be decided during BL-053 execution. NOT a new 11th invariant.
  - **From BL-05Y closing (added 2026-05-11):** three Concept §A.2 drifts surfaced during execution, all cosmetic (no code impact, code is authoritative):
    1. Class-A endpoint count: Concept says 28, actual is 27 (S2 was double-counted at 13 instead of 12).
    2. S2 path drift: Concept lists `GET /api/clients/{slot_id}/runtime/status`, actual is `GET /api/clients/{slot_id}/status` (no `runtime/` segment).
    3. M² path/function drift: Concept lists `/m2/api/profiles` with `get_profiles_endpoint`, actual is `/api/profiles` with `get_profiles` (the `/m2/` prefix comes from Caddy, not FastAPI).
  - Further inconsistencies expected from BL-051 UI Consumer Boundary Rebuild (S1 / S2 / M² endpoint descriptions, DTO contracts).
  - Further inconsistencies expected from BL-048 + BL-049 (auth and confirmation flow behaviour).
- **Why IDEA now:** Full inconsistency inventory only constructible after BL-051 closes. Pre-categorization would be speculation.
- **Why READY when BL-051 closes:** Sweep methodology is mechanical — each Fact Sheet diffed against current code, discrepancies enumerated, content rewritten.
- **Affected Files:**
  - `workspace/FACT_SHEET_S1_AccessService.md`
  - `workspace/FACT_SHEET_S2_Router.md`
  - `workspace/FACT_SHEET_S3_UI.md`
  - `workspace/FACT_SHEET_M2.md`
  - `workspace/FACT_SHEET_S5_WorkerBee.md`
  - `workspace/FACT_SHEET_SparkAgent.md`
  - `workspace/FACT_SHEET_Config.md`
  - `Gepetto/EC/registry/FACT_SHEET.md`
  - Any further Fact Sheets that exist at BL-051 closure time.
- **Estimated Aufwand:** M. Mostly mechanical write-work after the diff is established. Diff itself can be partly tooled (grep for now-stale names, classes, endpoint paths).
- **Dependencies:** BL-051 fully merged. BL-048 + BL-049 also merged (so the AccessService / ops authz chapters reflect the post-normalization state).
- **Not in scope:**
  - Adding new Fact Sheets for components without one today.
  - Documentation tooling (auto-generation from code, doc CI).
  - User-facing documentation (README, tutorials).
- **Strategic Sequence Position:** Outside the binding sequence. Triggers automatically on BL-051 closure.

---

### BL-05V — `GovernanceTooling`-Aufteilung (separate Repository-Klassen für MK-Schreibflächen)

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-02

- **Trigger:** BL-051 closure. Catch-Up reserved during Concept v0.8.2-Patch (2026-05-02 Operator-Plausibilitäts-Lauf).
- **Background:** BL-051 v0.8.1 plante mechanische Repository-Surface-Trennung in MK über neue Klasse `ClientGovernanceStore` (Triangle Pass 2 Resolution: ChatGPT-Punkt-3 + DeepSeek-Punkt-2c). v0.8.2-Patch (Operator-Resolution 2026-05-02) hat diese Trennung in MK auf Import-Guard reduziert: `GovernanceTooling` bleibt einzige MK-Schreibfläche, S2 wird mechanisch via Import-Guard-Test ferngehalten. Begründung: keine konkreten neuen Konsumenten in BL-051; im Solo-Operator-Kontext liefert Import-Guard gleichwertige Sicherheit ohne Klassen-Mehrkosten. EC Registry-Trennung (`RuntimeLifecycleStore` als eigene Klasse) bleibt mechanisch wie geplant.
- **Question:** Wann (wenn überhaupt) wird die mechanische Aufteilung von `GovernanceTooling` in mehrere Repository-Klassen tatsächlich nötig?
- **Trigger-Bedingungen für Aktivierung (mindestens eine):**
  - **(a) Mehrere konkurrierende Schreibflächen:** Ein neuer EC- oder M²-Konsument muss MK-Daten schreiben, der semantisch klar getrennt von S1/Ops ist (z.B. ein Spark-Agent-getriebener Auto-Provisioning-Pfad).
  - **(b) `GovernanceTooling` zu fett:** Datei überschreitet ~600 Zeilen oder hat mehr als ~10 Schreibmethoden — das Refactor-Trigger-Limit nach `master.md` §2 (1000 Zeilen ist die formale Grenze, aber MK-Tooling als zentrale Sicherheits-Surface verdient strengere Disziplin).
  - **(c) Multi-User-Konzept aktiviert:** Wenn aus Solo-Operator-Setup ein Multi-User-System wird, ist Klassen-Trennung als zusätzliche Sicherungsschicht angezeigt (Veto-Dokumentation §8.11 erwähnt diesen Fall explizit als Anlass für eigenes Konzept).
  - **(d) Triangle Review eines Folge-BLs fordert es:** Wenn ChatGPT/DeepSeek/Gemini bei einem konkreten Folge-Konzept die Aufweichung als Risiko markieren und einen konkreten Konsumenten-Anlass aufzeigen.
- **Two outcomes possible:**
  - **(a) Aktivierung:** Eine oder mehrere Trigger-Bedingungen erfüllt. Aufteilung in `ClientGovernanceStore` (Trust + Workspace-Boundary) + ggf. `MigrationTooling` (`migrate_from_yaml` und Migrations-Helfer). Aufwand laut v0.8.2-Erwägung: 6–8h über 1–2 Sessions, berührt 8 Import-Sites (3 Produktion + 5 Tests), inklusive Tests-Refactor und Methoden-Kapselung-Tests.
  - **(b) Permanent ge-veto-t:** Keine Trigger-Bedingung erfüllt nach 12+ Monaten. Item wird aus dem Backlog gelöscht (gemäß Retirement-Rule). Import-Guard bleibt als primärer Schutz.
- **Affected Files (preliminary, falls Aktivierung):**
  - NEU: `Gepetto/MK/governance/governance_store.py` (oder als Sub-Modul) — `ClientGovernanceStore`
  - NEU (optional): `Gepetto/MK/governance/migration_tooling.py` — `MigrationTooling` mit `migrate_from_yaml`
  - EDIT: `Gepetto/MK/governance/tooling.py` — schrumpft auf bestehende Trust-Schreiber, oder wird ganz retired
  - EDIT: `Gepetto/MK/governance/cli.py` — 7 Subcommands neu verdrahtet auf neue Klassen-Surface
  - EDIT: `Gepetto/MK/governance/testing.py` — `SlotActivation`-Mechanik anpassen
  - EDIT (3 Produktion): `Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py` (1 Aufruf-Site)
  - EDIT (5 Tests): `test_tooling.py` (~30 Stellen), `test_client_settings.py`, `test_http_adapter.py`, `test_mcp_governance.py`, `test_cli.py`, `test_yaml_migration.py`
  - NEU: Methoden-Kapselung-Tests pro neue Klasse, Import-Guard-Tests für neue Klassen
- **Why this is its own BL:** Aufwand 6–8h pro Aktivierung, berührt 8+ Files, betrifft Test-Refactor in S1- und MK-Tests. Wäre zu groß für einen In-Flight-AP. Kann nur mit klarem Trigger-Anlass produktiv ausgeführt werden — vorausschauende Aufteilung ohne Konsumenten ist YAGNI.
- **Not in scope:**
  - Mechanische Repository-Surface-Trennung in EC Registry (das ist BL-051 AP-2 Scope, mit eigener Klasse `RuntimeLifecycleStore`).
  - `MKStore` (Read-Aggregat) — bleibt unberührt.
- **Strategic Sequence Position:** Outside the binding sequence. Triggert nicht automatisch auf BL-051 closure (im Gegensatz zu BL-053). Aktiviert nur bei mindestens einer der oben gelisteten Trigger-Bedingungen.
- **Dependencies:** BL-051 fully merged (damit `GovernanceTooling.set_workspace_root` als Schreib-Surface produktiv ist und dieselbe Klasse zur Aufteilung steht).

---

### BL-05X — Storage Consolidation (Pending JSONL → SQLite)

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-01

- **Trigger:** BL-051 closure. Catch-Up reserved during Concept v0.4 Triangle (2026-05-01). All three reviewers (ChatGPT, DeepSeek, Gemini) agreed: out of BL-051 scope, separate BL.
- **Motivation:** IST-Analysis BL-051 §3.3 documented three storage forms for sessions/pending operations:
  - `access.db.sessions` (SQLite)
  - `access.db.session_requests` (SQLite)
  - `pending_queue.jsonl` + `pending_payloads/` (filesystem, JSONL append-log + payload files)
  Two pending concepts in two different storage backends. UI code that renders a unified Pending list (Governance Panel) must traverse two engines.
- **Vision:** Migrate the JSONL+filesystem pending storage to a SQLite table (e.g., `access.db.pending_writes`), aligned with the existing two SQLite-based session tables. Single backend, single transactional model.
- **Why its own BL:** The migration is non-trivial (event-log semantics + payload files), orthogonal to BL-051's UI/Governance focus, and would have inflated BL-051 scope significantly.
- **Affected Components (preliminary):**
  - `Gepetto/EC/file_service/confirmation_hub.py` (in-memory state, pending_queue.jsonl writer)
  - `Gepetto/EC/file_service/pending_payloads/` (filesystem)
  - New SQLite table + migration in `access.db`
  - UI code in `governance-panel.js` (potentially simplified once unified)
- **Estimated effort:** M. Storage migration with payload-file handling, plus tests for transactional semantics.
- **Why IDEA:** Migration design (event-log nachbilden vs. anderes Pattern) needs concept work. Question whether to migrate existing in-flight pending operations or only new ones requires Operator decision.
- **Dependencies:** BL-051 closure (so new architecture is stable).
- **Strategic Sequence Position:** Outside the binding sequence.

---

### BL-058 — MCP/HTTP Adapter S1-Routing-Erzwingung

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-05

- **Trigger:** Smoke-Finding F3 aus BL-051 AP-10.5b Pre-Smoke (2026-05-04, kritisch eingestuft, als Carry-Over bestätigt). Behauptung aus dem AP-10.5b-Handoff (Block 3c-Code-Lese): Der MCP-Adapter ruft `AccessService.check_access` direkt in-process auf, nicht über HTTP zu S1. Daraus folgt: wenn der S1-FastAPI-Service down ist, während der MCP-Adapter-Prozess weiter läuft (separate Prozesse, separate Lifecycles), können MCP-Tool-Calls auf Auto-Approve weiterhin ausgeführt werden. Audit-Logging und Policy-Re-Checks finden in dieser Konstellation nicht statt, weil der S1-Prozess, der das Logging und die zentrale Policy-Auswertung macht, nicht läuft. Das ist ein Sicherheits-Gap: Operator hat keine Möglichkeit, MCP-Aktivität zu tracken, wenn Gepetto down ist.
- **Verification status:** Behauptung steht als Code-Lese-Notiz im Handoff, ist **nicht** durch Live-Test reproduziert worden. Erste Aufgabe in einem zukünftigen AP wäre die IST-Verifikation: MCP-Adapter-Prozess läuft, S1-Service stoppen, beobachten ob MCP-Tool-Calls weiter durchgehen.
- **Question:** Wie soll der Daten-Flow zwischen MCP-Adapter und S1 strukturiert werden, damit S1 zwingend Single Point of Audit/Policy ist?
- **Architectural shape (preliminary, not authoritative):**
  - **Soll-Eigenschaft 1:** S1 ist alleinige Policy- und Audit-Stelle. Beide Adapter (HTTP + MCP) sind reine Wire-Clients dagegen.
  - **Soll-Eigenschaft 2:** S1-down = beide Adapter blocken hart, kein Adapter-internes Fallback.
  - **Soll-Eigenschaft 3:** Symmetrie zwischen HTTP- und MCP-Pfad in Bezug auf Authoritativität von S1 (Option A aus AP-10.5b-Concept v0.8.9 ist die Basis).
  - Konkrete Implementations-Variante (HTTP-Client gegen S1-FastAPI vs. RPC-ähnliche Variante mit eigenem Wire-Format vs. Domain-Socket) ist Concept-Entscheidung, nicht hier.
- **Affected Files (preliminary, falls Aktivierung):**
  - EDIT: `Gepetto/EC/file_service/adapters/mcp_adapter.py` (1836 Zeilen, Stand 2026-05-13) — in-process `AccessService`-Aufrufe ersetzt durch HTTP-Calls gegen S1-Endpoints.
  - EDIT: MCP-Adapter-Bootstrap — keine `AccessService`-Bibliotheks-Instanziierung mehr im MCP-Prozess.
  - EDIT: Polling-Logik (`_poll_for_session`, `_poll_for_write_approval`) — muss über HTTP-Endpoints gegen S1 polling betreiben statt in-process. Eventuell entstehen dafür neue S1-Endpoints (`/ops/sessions/{id}/poll`, `/ops/pending/{id}/poll`).
  - NEW: Tests für S1-down-Verhalten beider Adapter (HTTP-Adapter hängt vom S1-Prozess strukturell ab; ob er heute schon korrekt fail-closed ist, ist im Rahmen dieses BLs zu verifizieren).
  - DOCS: Sicherheits-Section in Target_Architecture.md oder eigenes Sicherheits-Dokument: "S1 ist Single Point of Audit; Adapter sind nicht Audit-autonom".
- **Estimated effort:** M–L. Reine Code-Verschiebung wäre S, aber Polling-Logik mit Pending-Session-/Write-Approval-Workflows über HTTP statt in-process aufzubauen erfordert sorgfältige Test-Coverage. Triangle-Review-pflichtig.
- **Why this is its own BL:** Touches die Sicherheits-Architektur an einer Stelle, die bisher unterspezifiziert war (in-process-Bibliotheks-Coupling als Implementation, ohne dass die Architektur-Dokumentation die Implikationen für S1-down-Szenarien festhält). Eigenes BL erlaubt sauberen Triangle-Review-Pass und IST-Verifikation als ersten Schritt, bevor Code geschrieben wird.
- **Not in scope:**
  - Refactor von `mcp_adapter.py` aus File-Size-Gründen (>1000 Zeilen). Das gehört zu BL-053 (Documentation Refresh Sweep), wo Code ohnehin gelesen wird.
  - Audit-Log-Format-Änderungen in S1.
  - Multi-Process-Isolation-Diskussion auf OS-Ebene (Container, User-IDs etc.).
- **Dependencies:** **BL-051 fully merged** (Pflicht, weil AccessDecision-Vertrag aus AP-10.5b stabil sein muss als Grundlage). Beste Position: nach AP-11 (Cleanup), weil dort alter Code retired wird und neue Strukturierung präziser ansetzen kann.
- **Strategic Sequence Position:** Sequence #3 (Catch-Up post-BL-051), zusammen mit BL-05V/W/X/Y/Z/BL-057. Aktiviert auf BL-051 closure. **Hohe Priorität innerhalb der Catch-Up-Cohort** wegen Sicherheits-Charakter.
- **Input from BL-053 Phase III (PIII-11, 2026-05-13):** `mcp_adapter.py` ist 1836 LOC und damit über master.md §2 Refactor-Schwelle (~1000). BL-058 fasst alle 11 `handle_*`-Methoden grundlegend an (HTTP-Cutover) und baut die Polling-Logik strukturell um. Concept-Phase soll entscheiden, ob File-Split (mögliche Achsen: Read- vs Write-Handler-Mixin, Polling-Modul, Diagnostics+Audit-Helper-Modul) im selben Surgical Event mitgemacht wird oder als separater Folge-BL nach BL-058-Closure spawned. σ-Pivot-Argument für gleichzeitig: HTTP-Cutover ist der Konsument, der das Refactoring fachlich erzwingt. Argument für separat: BL-058 ist bereits Sicherheits-kritisch und Triangle-pflichtig — Aufpumpen könnte Sequence-Position destabilisieren.

---

### BL-060 — PathResolver — I/O-Komponenten Workspace-stateless

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-08

- **Trigger:** Aufgekommen bei BL-051 AP-11d Pre-Build Code-Survey 2026-05-08. AP-11d retired die operative Workspace-Achse (Endpoint-Router `/ops/workspace/*`, tote Methoden `apply_workspace_root_change`/`_update_workspace_root_in_config`/`_is_within_workspace`/`get_workspace_root`). Aber: `self.workspace_root` als Service-Attribut bleibt als Bootstrap-Anker für `FileOperations`, `WriteExecutor`, `ConfirmationHub`, weil diese Komponenten heute single-instance sind und beim Service-Start ein `workspace_root`-Konstruktor-Argument verlangen. service.yaml `workspace.root` und `GEPETTO_WORKSPACE_ROOT` ENV bleiben deshalb als Bootstrap-Quelle. Konzeptionell schwach: BL-051 §2.7 S3 sagt "per-Client-Root IST die Boundary", aber auf der I/O-Ausführungsebene gibt es noch einen globalen Workspace-Begriff.
- **Goal:** Zentrale `PathResolver`-Komponente macht `(client_id, requested_path) → AbsolutePath | RejectionReason`. `check_access` ruft `PathResolver` auf statt selbst Pfad-Resolution zu machen. `FileOperations`/`WriteExecutor`/`ConfirmationHub` werden Workspace-stateless — sie nehmen nur absolute Pfade, kein `workspace_root`-Konstruktor-Argument mehr. `self.workspace_root`, service.yaml `workspace.root`, `GEPETTO_WORKSPACE_ROOT` ENV final retired.
- **Why this is its own BL:** Architektur-Entscheidung über Komponenten-Vertrag (I/O-Komponenten kennen keinen Workspace mehr). Triangle-Review-Pflicht. Nicht in BL-051 hineinquetschen, weil AP-11/12 Aufräum- und Closure-Phase ist und dieser Refactor eigene Concept-Schreibung plus Test-Surface-Anpassung erfordert.
- **Affected Files (preliminary):**
  - NEW: `Gepetto/EC/file_service/path_resolver.py` (zentrale Komponente)
  - EDIT: `Gepetto/EC/file_service/access_service.py` (`self.workspace_root` weg, `_is_within_client_root` in `PathResolver` migriert, `check_access` Step 0b umgestellt)
  - EDIT: `Gepetto/EC/file_service/file_ops.py` (Konstruktor-Signatur ohne `workspace_root`)
  - EDIT: `Gepetto/EC/file_service/write_executor.py` (analog)
  - EDIT: `Gepetto/EC/file_service/confirmation_hub.py` (`workspace_root`-Attribut weg)
  - EDIT: `Gepetto/config/loader.py` (`GEPETTO_WORKSPACE_ROOT` ENV-Mapping weg)
  - DELETE: `workspace.root`-Field aus `service.yaml.example` und `service.yaml.template`
  - EDIT: Tests in `test_granular_actions.py`, `conftest.py`, weitere File-Service-Tests (ENV-Fixture-Cleanup)
- **Estimated effort:** M. Triangle-Review-Pflicht (Architektur-Entscheidung). Code-Änderung vergleichbar mit AP-11a oder AP-11c, aber zusätzliche Concept-Phase davor.
- **Not in scope:**
  - Änderung am per-Client-Workspace-Modell selbst (`governance.db.clients.workspace_root` bleibt unverändert).
  - Pfad-Resolution-Caching oder Performance-Optimierung (eigenes BL falls nötig).
- **Dependencies:** **BL-051 fully merged.** Verlangt insbesondere AP-11d-Closure (operative Achse retired) und AP-12/13/14-Closure (Process-Doc v2.0 plus Live-Smoke), damit der IST-Stand sauber definiert ist gegen den BL-060 ansetzt.
- **Strategic Sequence Position:** Sequence #3 (Catch-Up post-BL-051), primärer Folge-AP nach BL-051-Closure. Erwartete Reihenfolge innerhalb #3: BL-060 vor BL-053 (Documentation Refresh Sweep), weil BL-060 Code ändert das in BL-053-Doku-Refresh ohnehin gelesen wird.

---

### BL-064 — M² /execute Response Contract

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-08

- **Trigger:** Aufgekommen 2026-05-08 bei BL-061 Pre-Build IST-Lese. Original-BL-061-Scope umfasste auch `ExecuteResponseDTO`; während Code-Lese in `Gepetto/M2/service.py` zeigte sich, dass `/execute` keine einheitliche Response-Form hat: drei Erfolgs-Varianten (S5-Worker via `forward_to_s5`, S2-Heavy-Chat via `normalize_s2_response`, Ollama-Pass-Through via `normalize_s2_response`), vier Error-Codes (`missing_model_id` 400, `model_not_found` 404, `registry_unavailable` 503, `execution_routing_failed` 503/400) mit nicht-uniformem Feld-Set. Zwei Helper (`forward_to_s5`, `normalize_s2_response`) leben in Cross-Service-Modulen und ihre Schemas sind nicht in M² mit-entschieden. **Erweitert 2026-05-10 (aus BL-05Y v2.0 §A.7):** absorbiert `/api/heavy/resolve-preview` Multi-Shape Discipline. Der S2-Endpoint `POST /api/heavy/resolve-preview` (`Gepetto/EC/router/api/heavy.py`) gibt heute drei distinkte Shapes zurück (Agent-OK / agent_down / agent_error) und ist damit dasselbe Discriminated-Union-Problem-Muster wie `/execute` und `/chat`. Operator-Decision OQ-B γ (BL-05Y v2.0) verschiebt diesen Endpoint aus BL-05Y in BL-064.
- **Motivation:** Anders als `/api/profiles` und `/api/worker/models` (rein M²-owned Aggregat-Reads) ist `/execute` ein Routing-Endpoint, dessen Response-Schema strukturell von S2 und S5 mitbestimmt wird. Ein `ExecuteResponseDTO` würde diese Verträge implizit fixieren, ohne dass S2/S5-Owner mit-entschieden haben. Vereinheitlichung der vier Error-Codes gehört zu Verhalten, nicht zu reinem REF.
- **Goal:** Concept-Pass + Triangle-Review für ein Response-Vertrags-Modell, das (a) Erfolgs-Shapes von S5/S2/Ollama als diskriminierte Union abbildet, (b) Error-Shapes vereinheitlicht (uniformes `error`/`reason`/`correlation_id`-Feld-Set), (c) keine S2/S5-Internals leakt, (d) `correlation_id` durchgängig macht (Synergie mit BL-063), **(e) Discriminated-Union-Schema für `/api/heavy/resolve-preview` mitnimmt** (drei Shapes: Agent-OK, agent_down, agent_error). Implementation als zweite Phase nach Concept-Approval.
- **Risk Axis:** K (Konsistenz/Encapsulation über Service-Grenzen), R (Resilience: Error-Shape-Drift macht UI-Fehlerbehandlung brüchig).
- **Affected Files (preliminary, abhängig von Concept):**
  - NEW: `Gepetto/M2/dtos/ui/execute.py` mit `ExecuteResponseDTO` (Discriminated Union) und `ExecuteErrorDTO`
  - EDIT: `Gepetto/M2/service.py` (`/execute`-Handler vereinheitlicht, alle `JSONResponse`-Returns auf DTO-Konstrukte)
  - EDIT: ggf. `forward_to_s5`-Helper für Schema-Compliance
  - EDIT: ggf. `normalize_s2_response` für Schema-Compliance
  - **EDIT (added 2026-05-10):** `Gepetto/EC/router/api/heavy.py` `/resolve-preview`-Handler vereinheitlicht; NEW `HeavyResolvePreviewResponseDTO` als Discriminated Union in `Gepetto/EC/router/dtos/ui/runtime.py` (oder eigenes Modul)
  - NEW: Tests für alle Response-Shapes plus Error-Pfade (inkl. `/resolve-preview` drei Shapes)
- **Estimated effort:** M. Concept-Pass 1 Session, Triangle-Review 1 Session, Implementation 1–2 Sessions. Cross-Service-Vertrag rechtfertigt Triangle.
- **Why this is its own BL:** Original-BL-061-Scope war "mechanisches REF mit Pattern-Vorbild aus S1/S2". `/execute` ist kein mechanisches Refactor — Multi-Shape-Response erfordert Discriminated Union, Error-Vereinheitlichung ist Verhaltensänderung, Cross-Service-Verkettung erfordert Triangle. In ein S-Item gequetscht wäre das ein Scope-Lecker.
- **Not in scope:**
  - Änderungen an `forward_to_s5`-Bundle-Schema oder S5-Worker-Vertrag (eigenes BL).
  - Änderungen am Routing-Algorithmus (`decide_route`).
  - Streaming-Responses (BL-041).
- **Dependencies:** **BL-051 fully merged**, **BL-061 closed** (DTO-Pattern in M² etabliert, dient als Grundlage). Synergie mit **BL-063** (Correlation ID Discipline) — wenn BL-063 vor BL-064 läuft, kann der DTO `correlation_id` als Pflichtfeld führen.
- **Strategic Sequence Position:** Phase B (deferred bis BL-061-Closure war Bedingung; BL-061 closed 2026-05-08). Operator-Re-Sequencing folgt später („flexibel arbeiten“).

---

### BL-062 — Identity & Trust Model

**Type:** `ARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-05-08

- **Trigger:** Aufgekommen bei BL-051 AP-12 Code-Survey 2026-05-08 (Befunde S-10, S-11 in `workspace/Governance_Process.md` v2.0). Zwei verbundene Trust-Lücken im IST-Stand: **(S-10)** `internal_0` (Gepetto_UI) trägt alle vier Authz-Flags (`governance_authorized`, `worker_authorized`, `registry_authorized`, `ollama_authorized` — obwohl `ollama_authorized=0` heute, das ist nur Default). Wer `X-Client-Id: internal_0` an Ops-Endpoints sendet, hat Vollzugriff. Trust-Modell: Header-basiert, ohne Signatur. Bei Multi-Device (BL-036) schickt ProArt `X-Client-Id: internal_0`, ist aber nicht der Original-Bootstrap. Zwei Maschinen, eine Identität. **(S-11)** External-Client-Identität kommt als `X-Client-Id` aus dem MCP-Adapter, ohne Signatur, ohne Replay-Schutz. Implizites Trust auf den Adapter selbst. Bei Hinzunahme weiterer External-Adapter (Cursor, weitere MCP-Varianten) skaliert das Modell schlecht.
- **Background:** BL-058 (MCP/HTTP Adapter S1-Routing-Erzwingung) adressiert einen Teil davon (S1 als Single-Point-of-Audit, beide Adapter sind reine Wire-Clients), aber **nicht** die Identitäts-Authentifizierung an sich. BL-058 erzwingt, dass der Adapter über S1 geht; BL-062 erzwingt, dass der Adapter beweisen kann, **wer** er ist.
- **Goal:** Klarer Identitäts-Vertrag pro Client-Slot. Optionen für das Concept: signierte Tokens (HMAC oder Public-Key), bestimmte Bootstrap-Mechanik für `internal_0` mit Maschinen-Bindung, Adapter-spezifische Sub-Identitäten (z.B. `external_1.adapter_id=claude_desktop_xyz`). Triangle-Review entscheidet, welche Variante.
- **Risk Axis:** C (sich ändernde Clients) primär. Trust-Modell ist zentral für Multi-Device und Multi-External-Adapter.
- **Affected Files (preliminary, abhängig von Concept-Entscheidung):**
  - EDIT: `Gepetto/EC/file_service/adapters/http_common.py` (`extract_client_id` und Validierungs-Pfad)
  - EDIT: `Gepetto/EC/file_service/adapters/mcp_adapter.py` (Identitäts-Übergabe an S1)
  - NEW: Identitäts-Provisioning-Mechanik (CLI-Subcommand, Token-Store, je nach Variante)
  - EDIT: `Gepetto.MK.governance.bootstrap` falls `internal_0`-Initialisierung Maschinen-bindend wird
  - DOCS: Sicherheits-Section in `Target_Architecture.md` oder eigenes Sicherheits-Dokument
- **Estimated effort:** M. Triangle-Review-Pflicht (Sicherheits-Architektur).
- **Why this is its own BL:** Cross-cutting Sicherheits-Thema, betrifft sowohl Bootstrap-Identität (internal_0) als auch External-Adapter-Trust. Eigenes BL erlaubt sauberen Concept-Schreibungs-Pass plus Triangle-Review, bevor Code geschrieben wird.
- **Not in scope:**
  - Encryption/TLS auf Wire-Ebene (orthogonal, eigenes BL).
  - Audit-Log-Format-Änderungen (BL-058 oder eigenes BL).
- **Dependencies:** **BL-051 fully merged**, **BL-036 Concept ready** (Multi-Device-Design beeinflusst Identitäts-Modell), idealerweise **BL-058 abgeschlossen oder co-designed** (S1 als Single-Point-of-Audit als Voraussetzung für sinnvolle Identitäts-Verifikation).
- **Strategic Sequence Position:** Sequence #3 (Catch-Up post-BL-051), hohe Priorität innerhalb der Cohort wegen Sicherheits-Charakter und Kopplung zu BL-036.

---

### BL-063 — Correlation ID Discipline

**Type:** `ARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-05-08

- **Trigger:** Aufgekommen bei BL-051 AP-12 Code-Survey 2026-05-08 (Befund S-15 in `workspace/Governance_Process.md` v2.0). Nur S1 setzt durchgängig Correlation-IDs. M² und S2 haben keine durchgängige Propagation. Bei verteilten Workflows (`/execute` → S2 → Spark-Agent → Container) ist Tracing nicht durchgängig. `Target_Architecture.md` §14 fordert es; v1.0 §8.1 hatte es als deferred markiert; BL-051 hat es nicht angegangen.
- **Goal:** Jede UI-Operation trägt eine Correlation-ID, die durch alle Services propagiert wird (UI → M² → S5/S2 → Spark-Agent → Container). Format und Propagations-Mechanik (HTTP-Header? Request-Body-Field?) als Concept zu klären. Empfänger-Services geben die ID in Logs, Audit-Einträge und ggf. Response-Headers zurück.
- **Risk Axis:** R (Resilience/Reconstructability), K (Konsistenz über Service-Boundary).
- **Affected Files (preliminary):**
  - EDIT: `Gepetto/EC/file_service/*` (S1 hat schon partielle Implementation; Vereinheitlichung)
  - EDIT: `Gepetto/M2/service.py` (`/execute`, `/api/profiles`, `/api/worker/models` propagation)
  - EDIT: `Gepetto/EC/router/api/*` (S2 propagation)
  - EDIT: `Gepetto/EC/workerbee/*` (S5 propagation)
  - EDIT: Spark-Agent (Spark-Repo) für End-to-End-Trace
  - DOCS: `Target_Architecture.md` §14 konkretisiert, ggf. neues Doku-Stk für Tracing-Konvention
- **Estimated effort:** M. Touches alle Services. Triangle-Review-optional (mechanisches Pattern, aber Cross-Service-Reichweite rechtfertigt einen Review-Pass).
- **Why this is its own BL:** Cross-Service-Querschnitt. Nicht in einen anderen BL absorbierbar, weil es keinen "Tracing-Owner"-Service gibt; alle Services sind betroffen.
- **Not in scope:**
  - Distributed-Tracing-Backend (Jaeger, Tempo etc.) — das wäre eine Epoptis-Frage und eigenes BL.
  - Log-Aggregation (eigenes BL, ggf. Teil von Epoptis).
- **Dependencies:** **BL-051 fully merged** (DTO-Verträge stabil als Anker). Synergisch mit BL-058 (S1-Audit) und BL-062 (Identity — IDs können mit Identity-Tokens kombiniert werden).
- **Strategic Sequence Position:** Sequence #3 (Catch-Up post-BL-051), mittlere Priorität.

---

### BL-042 — ChatGPT as client via MCP or HTTP

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Integrate ChatGPT as client. `chatgpt_desktop` exists in `clients.yaml` as forward reservation (kept during BL-011 cleanup). This would bring it to life.
- **Why IDEA:** ChatGPT MCP support status unknown. Research needed.

---

### BL-054 — Database Resilience & Recovery Strategy

**Type:** `SPIKE` | **Maturity:** `IDEA` | **Last verified:** 2026-04-30 | `PROTECTED`

- **Motivation:** Gepetto OS now depends critically on two SQLite databases as Single-Source-of-Truth: `Gepetto/MK/governance/data/governance.db` (clients, slots, policies) and `Gepetto/EC/registry/data/registry.db` (runtime profiles, capabilities, KV-cache, sedcards). Today there is no automatic backup, no corruption detection, no recovery workflow, and no defined fail-mode. Operator unease is well-calibrated: Single-User architecture amplifies the risk because there is no second copy of the same truth running anywhere.
- **Question:** What is the right resilience and recovery strategy for these two databases? "Self-Repair" is deliberately NOT in the title — the right answer might be controlled fail-closed + manual restore from snapshot, not automated repair. SPIKE-first prevents premature commitment to a sexy-but-wrong solution.
- **Sub-questions to clarify before committing to any implementation:**
  1. **Taxonomy:** What classes of failure exist? SQLite header corruption, missing tables, schema drift (DB schema does not match expected version), data drift (rows present but invariants violated), Foreign-Key cross-DB inconsistency (registry references a non-existent client_id), missing migrations, complete file loss. Which are realistic, which are theoretical?
  2. **Detection:** How does Gepetto know a DB is corrupt? At service startup only? Continuous? On every transaction? `bootstrap.check()` covers the schema-version 6-state table but explicitly does NOT classify corruption (cf. `Gepetto/persistence/bootstrap.py` docstring).
  3. **Backup strategy:** Periodic file-snapshots? How many generations, where, rotation policy? Pre-destructive snapshots already exist in `RegistryTooling._auto_export()` (pre-import, pre-delete) but only as JSON of `runtime_instances`, not full DB. Is a `.db.bak` rotation worth the disk cost?
  4. **Recovery decision-tree:** What gets auto-repaired (if anything), what triggers fail-closed, what requires operator intervention? Granularity: per-DB, per-table, per-row?
  5. **Operator UX:** When Gepetto detects "DB corrupt at startup", what are the next 3 steps the operator sees? Restore-from-backup CLI command, diagnostic dump, escalation path?
  6. **Cross-DB integrity:** When `registry.runtime_instances.client_id` references a `governance.clients.client_id` that is missing (cross-DB FK is application-level, not SQL-enforced), is that corruption or just inconsistency? How is it surfaced and resolved?
- **Expected output of the SPIKE:** A short concept document (2–3 pages) that classifies failure modes, recommends a backup/recovery strategy with concrete cost-benefit, and produces zero or more follow-up `NEW` BL items for actual implementation. The SPIKE itself does NOT build anything.
- **Time-box:** 1–2 sessions of analysis. If the SPIKE balloons, the scope is wrong and needs re-cutting.
- **Dependencies:** None hard. Best run after BL-055 closes (Git-Tracked-Seed als Restore-Quelle macht Recovery-Pfad reproduzierbar). Could run earlier if a corruption incident occurs.
- **Why IDEA:** Resilience strategy is not a one-call decision — it touches backup discipline, operator workflow, fail-mode policy, and possibly cross-DB consistency rules. Concept design pending.
- **Not in scope (of this SPIKE):**
  - Implementation of any backup or recovery mechanism.
  - SQLite-internal corruption diagnostics tooling (this is library territory).
  - Multi-Device replication (separate concern, see BL-036).
- **Strategic Sequence Position:** Strategic Sequence #4 (Database Resilience Sequence, second slot). Promoted 2026-05-01 from "outside binding sequence" to second slot in Resilience-Sequence after BL-055.

---

### BL-055 — Registry Seed / Reconstructability

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-04-30 | `PROTECTED`

- **Trigger:** Architectural gap surfaced 2026-04-30. `Gepetto/MK/governance/seeds/001_all_slots.sql` provides Git-tracked reconstructability for the seven client slots. `Gepetto/EC/registry/` has no equivalent seed mechanism — the ~22 profile rows in `registry.db` exist only in the binary database file, not in any Git-tracked artefact.
- **Implication:** If `registry.db` is lost or corrupted, today's recovery requires manual reconstruction from operator memory or from external backups (e.g. `Z_Archiv\BL-046_Slice2_Compact_backup\registry_dump.sql`, which is not a maintained artefact). The unidirectional "DB as truth, derived artefacts in Git" architecture rests on a foundation that itself is not Git-reconstructible. This is the missing bottom safety layer.
- **Vision:** A canonical, Git-tracked seed/export format for `runtime_instances` rows. Re-running the seed on an empty migrated DB produces the operator's curated profile set bit-identically.
- **Three options for Concept-phase comparison:**
  - **α (SQL seeds):** Like MK governance — raw `INSERT` statements in `Gepetto/EC/registry/seeds/NNN_<desc>.sql`, manually maintained. Pro: same pattern as MK, same tooling (`persistence/seed.py` already supports it). Contra: 49 columns per row, several JSON-string fields, hand-writing SQL is error-prone and unreviewable.
  - **β (DB-export script generates SQL):** A CLI command exports current `runtime_instances` to SQL, which is committed. Pro: hand-writing avoided. Contra: roundtrip still through brittle SQL; JSON fields stay opaque in diffs.
  - **γ (JSON + Pydantic, preferred direction):** Use the existing `RegistryTooling.export_snapshot()` JSON format as canonical seed. Re-import via `RegistryTooling.import_instances()` after migrations. Pro: human-readable diffs, Pydantic validation on read, reuses existing tooling, JSON fields stay structured. Contra: deviates from MK's SQL-seed pattern — introduces a second seed paradigm in the codebase. **Triangle-Review-pflichtig** during Concept phase.
- **Coupling with BL-050 (Profile Generator):** BL-050 builds the Generator DB→Script+Spec. BL-055 builds DB→Seed (Git). Both are derived-artefact pipelines from the same source. Concept phase of BL-050 must decide explicitly: include BL-055 as scope expansion, declare it prerequisite, or run separately as follow-up. Decision recorded in BL-050 Detail Card as Reconstructability Watchpoint.
- **Affected Components:**
  - `Gepetto/EC/registry/seeds/` (new directory)
  - `Gepetto/EC/registry/cli.py` (new `seed-export` / `seed-import` subcommands, or reuse `export` / `import`)
  - `Gepetto/persistence/seed.py` (potentially extend to support JSON-format seeds, if option γ wins)
  - `master.md` §3 (Golden Path: re-seed an empty DB)
- **Why IDEA:** Three real options exist with different tradeoffs. Decision is concept-level, not just implementation. JSON-vs-SQL precedent affects future seed work in any new domain.
- **Estimated Aufwand:** M. Mostly tooling work plus initial seed file generation from current DB state.
- **Dependencies:** None hard. Logical successor to BL-046 Slice 2 (current registry schema is stable). Concept phase coordinates with BL-050 Concept phase via the Watchpoint.
- **Not in scope:**
  - Backup/recovery mechanics (BL-054 territory).
  - Cross-DB consistency tooling.
  - MK governance seed evolution (already exists, separate concern).
- **Strategic Sequence Position:** Strategic Sequence #4 (Database Resilience Sequence, first slot). Promoted 2026-05-01 from Catch-Up to dedicated sequence position because BL-051 surfaced concrete need for Reconstructability as foundation for BL-054 plus BL-056.
- **Input from BL-053 Phase III (PIII-1, 2026-05-13):** `RegistryTooling` Write-Surface hat heute nur `cli.py` als Production-Konsument; S2 Router schreibt direkt über `RegistryStore` und umgeht damit Pydantic-Validation, Cross-DB-FK-Check und Auto-Backup. Concept-Phase BL-055 soll die vier Reaktionen mit-bewerten: α Status Quo, β Import-Guard-Test gegen weiteren Drift, γ Write-Methoden auf `RegistryStore` privatisieren (zwingt zukünftige Konsumenten durch `RegistryTooling`), δ eigener Refactor-BL mit Triangle. Option γ aus dem Hauptblock (JSON-Seeds via `import_instances()`) würde `RegistryTooling` als zweiten Production-Konsument etablieren und damit die Konsumenten-Lücke organisch schließen — γ und Konsumenten-Frage sind gekoppelt zu betrachten.

---

### BL-056 — Schema Change Generator (Migration + Dataclass + Store + Tests)

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-05-01 | `PROTECTED`

- **Trigger:** Architectural observation surfaced 2026-05-01 during BL-051 Concept v0.8 discussion. BL-046 Slice 2 plus BL-051 zeigen, dass jede Schema-Änderung mehrere synchrone Code-Files anfasst: Migration-File (`Gepetto/<module>/migrations/NNN_<desc>.sql`), Dataclass (`models.py`), Store-Mapper (`store.py`), CLI-Args (`cli.py`), Tests (Migration-Idempotenz, Schema-Check, Dataclass-Roundtrip). Aufwand pro Schema-Änderung: ~1 Session manuell, plus Risiko von Drift zwischen Files (Spalte in Migration aber nicht in Dataclass, oder umgekehrt).
- **Vision:** Spec-driven Code-Synthese. Operator schreibt eine Schema-Änderungs-Spezifikation (Format TBD — Pydantic-Modell? Schema-YAML? Dataclass-Annotation mit `@migration` decorator?), Generator produziert Migration-File plus Dataclass-Update plus Store-Mapper-Update plus Test-Skelett synchron.
- **Open Questions for Concept-phase:**
  1. **Spec-Format:** Pydantic-Modell als Single-Source-of-Truth (DB-Schema **abgeleitet** aus Pydantic), oder umgekehrt (Pydantic abgeleitet aus Schema-YAML)? Triangle-Review-pflichtig.
  2. **Migration-Generation:** Generator schreibt SQL aus Spec-Diff (alte Spec vs. neue Spec), oder Operator schreibt SQL und Generator validiert nur Konsistenz?
  3. **Idempotency:** Wie verhält sich der Generator bei Re-Run? Idempotent-deterministisch (gleiche Spec → identisches Ergebnis) ist Pflicht.
  4. **Backwards-Compatibility:** Existierende BL-046/BL-051-Migrations bleiben Hand-geschrieben — Generator ist nur für neue Schema-Änderungen ab BL-056-Closure?
  5. **Cross-Module-Coordination:** Schema-Änderung in `governance.db` berührt manchmal Code in `M2/`, `EC/router/`, `EC/file_service/`. Generator deckt nur den DB-Owner-Pfad ab oder propagiert auch in Konsumenten?
- **Coupling with BL-050 (Profile Generator) plus BL-055 (Reconstructability):** Drei Generator-Themen. BL-050 erzeugt Profile-Daten aus DB-Inhalt. BL-055 erzeugt Git-Tracked-Seed aus DB. BL-056 erzeugt Code aus Schema-Spec. Architektonisch verwandt (alle drei sind "derived artefact pipelines"), aber jedes adressiert anderen Aspekt. Concept-Phase muss klären, ob ein gemeinsames Generator-Framework existiert oder drei separate.
- **Risk:** Generator-Pattern multipliziert Komplexität, wenn der Generator selbst schlechter geschrieben ist als manueller Code. BL-056 Concept-Phase muss explizit fragen: rechtfertigt die Schema-Änderungs-Frequenz einen Generator? BL-046 plus BL-051 in 6 Monaten = zwei Schema-Sprünge. Wenn Frequenz nach BL-051-Closure stabil bleibt, ist der Generator Overkill. Wenn weiter ansteigt, ist er essentiell.
- **Affected Components (preliminary):**
  - `Gepetto/persistence/generator/` (new directory, central generator)
  - `Gepetto/<module>/schemas/` per DB-Owner-Module (governance, registry)
  - `Gepetto/<module>/migrations/` (existierender MigrationRunner bleibt; Generator produziert Files dahin)
  - `Gepetto/<module>/models.py`, `store.py` (Generator updates)
- **Why IDEA:** Spec-Format-Entscheidung plus Generator-vs-Manual-Tradeoff sind Concept-Level-Fragen, nicht Implementation. Triangle-Review-pflichtig.
- **Estimated Aufwand:** L. Concept-Phase 1–2 Sessions, dann Implementation 3–5 Sessions je nach Spec-Format-Entscheidung.
- **Dependencies:** BL-055 closed (Reconstructability als Sicherheitsnetz für Generator-erzeugte Schema-Änderungen). BL-051 closed (Patterns gelernt: was tut sich pro Schema-Änderung tatsächlich, was ist mechanisierbar).
- **Not in scope:**
  - Migrations-Runner-Erweiterung (BL-046 hat den; bleibt unberührt).
  - Code-Generation außerhalb des Schema-Änderungs-Use-Cases.
  - Pydantic-Schema-Validierung in API-Boundaries (das ist DTO-Disziplin, BL-05Y-Territorium).
- **Strategic Sequence Position:** Strategic Sequence #4 (Database Resilience Sequence, third slot). Promoted 2026-05-01 from "new item, not yet sequenced" to third slot in Resilience-Sequence after BL-054.

---

### BL-065 — Test-Suite Plausibility & Sinnhaftigkeits-Audit

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-05-13

- **Trigger:** Aufgekommen 2026-05-13 während BL-053 Phase-III Watch-Item-Review. Watch-Item aus AP-I-6 (`test_s2_registry.py` Cutover-Pin-Konsolidierung, 3 Methoden als Cutover-Pins für Lifecycle-Store-Migration nach abgeschlossenem Cutover) sollte ursprünglich "bei nächster Test-Suite-Pflege" mitgezogen werden. Operator-Beobachtung: viele Tests stammen aus Sprint-Phasen vor dem Assessment-Center-Konzept (BL-046, BL-051, früher) und enthalten ähnliche Cutover-Pins, Sprint-Spezifika, Smoke-Reste oder Redundanzen. Watch-Item zu eng — das ist kein punktuelles Cleanup, sondern ein systematisches Audit-Thema.
- **Topic:** Plausibilitäts- und Sinnhaftigkeits-Audit der gesamten Pytest-Suite (1715 Tests Stand 2026-05-13) in `Gepetto/`-Repo. Pro Test die Frage: lebt das noch sinnvoll, oder ist es Sprint-Pin / Cutover-Pin / Dead-Trigger / Redundanz?
- **Motivation:** Die Test-Suite ist die einzige automatisierte Verifikations-Linie der Codebase. Tests, die produktiv keinen Wert mehr liefern (z.B. Cutover-Pins nach abgeschlossenem Cutover, Smoke-Tests für längst gedroppte Endpoints, redundante Coverage durch BL-Hilfs-Tests), belasten den Pytest-Lauf, verschleiern echte Coverage-Lücken und erschweren das Lesen der Suite für neue Änderungen. Ein systematischer Pass kann die Suite verschlanken und gleichzeitig Lücken identifizieren, wo Coverage fehlt.
- **Sub-questions to clarify before commitment:**
  1. **Audit-Methodik:** File-by-File walk-through, oder Cluster-basiert (Sprint-Pins zuerst, dann Redundanzen, dann Smoke-Reste)? Stichprobe oder Vollabdeckung?
  2. **Bewertungs-Kriterien:** Was qualifiziert einen Test als "nicht mehr sinnvoll"? Beispiele: prüft Cutover-Pfad ohne aktiven Konsumenten; prüft Endpoint/Methode, die nicht mehr existiert; dupliziert Coverage eines anderen Tests; Sprint-spezifisch ohne Generalisierungs-Wert.
  3. **Coverage-Lücken:** Audit findet vermutlich nicht nur tote Tests, sondern auch Bereiche mit unzureichender Coverage. Wie werden Lücken klassifiziert und priorisiert?
  4. **Spawning-Strategie:** Audit produziert vermutlich N Cluster (Drop-Kandidaten, Konsolidierungs-Kandidaten, Coverage-Lücken). Jeder Cluster ein Folge-BL, oder gemeinsamer Cleanup-BL nach Audit?
  5. **Risk-Profil:** Test-Drop ist riskant — ein Test kann unentdeckte Regressionen verhindern, deren Fehlen niemand bemerkt bis das Verhalten produktiv bricht. Welche Schwelle für "sicher droppbar" vs. "unsicher, behalten"?
- **Expected Output:** Audit-Bericht (vermutlich 2-3 Seiten) mit klassifizierten Befunden: (a) Liste der droppbaren Tests mit Begründung, (b) Liste der konsolidierbaren Test-Cluster mit Vorschlag, (c) Liste identifizierter Coverage-Lücken mit Priorität. Aus dem Bericht entstehen 0..N Folge-BLs für die konkrete Umsetzung. Der Audit selbst entfernt keine Tests.
- **Triangle-Review-Pflicht:** Ja. Test-Suite ist die einzige automatisierte Verifikations-Linie. Audit-Methodik und Drop-Kriterien sollten reviewt sein, bevor Drops ausgeführt werden.
- **Affected Components:**
  - `Gepetto/config/tests/`, `Gepetto/EC/**/tests/`, `Gepetto/M2/tests/`, `Gepetto/persistence/tests/`, `Gepetto/MK/**/tests/`, `Gepetto/tests/` (alle 1715 Pytest-Files in Scope)
  - Folge-BLs greifen je nach Cluster auf einzelne Test-Dateien zu
- **Estimated Aufwand:** M für den Audit-Bericht (1-2 Sessions mit Cluster-orientiertem Walkthrough). Folge-BLs sind separat geschnitten.
- **Dependencies:** Keine harten. Logisch sinnvoll nach BL-053-Closure, weil Phase-I die Sprint-Lehre aus dem Production-Code entfernt hat — die Test-Side-Bereinigung ist der Spiegel davon.
- **Why IDEA:** Audit-Methodik, Bewertungs-Kriterien und Risk-Schwelle sind Concept-Level-Fragen, nicht Implementation. Pre-Audit-Triangle-Review nötig.
- **Not in scope:**
  - Drops oder Konsolidierungen selbst (Folge-BLs)
  - Live-Smoke-Test-Strategie (separater Aspekt; Pytest != Live-System per Phase-4.3-Smoke-Lehre)
  - Pytest-Infrastructure-Refactors (z.B. Fixture-Konsolidierung) — das wäre separates Hygiene-Item
- **Strategic Sequence Position:** TBD. Wird beim BL-053 Phase-III Konzept-Pass einsortiert.

---

### BL-067 — Post-BL-051 Operations-Surface Cleanup (Sondierung)

**Type:** `REF` | **Maturity:** `SONDIERUNG` | **Scope:** `CROSS` | **Last verified:** 2026-05-14

- **Trigger:** Zwei thematisch verwandte Befunde ohne Owner-BL nach BL-066-Closure.
  - **PIII-15 (aus BL-066 ausgegliedert):** `AccessService.get_active_sessions()` und `AccessService.cleanup_expired_sessions()` Wrapper-Methoden ohne Konsumenten (`access_service.py:1215, 1219`). `get_confirmation_hub()` + `get_audit_logger()` in `http_deps.py` (Depends-Provider, kein Endpoint nutzt). 14 tote Top-Level-Imports in `Gepetto/EC/file_service/http_adapter.py` (`extract_client_id`, `validate_client_id_for_ip`, `decision_to_http`, `normalize_path`, `extract_and_validate_ops_client`, `get_confirmation_hub`, `get_audit_logger`, `get_access_service`, `FileOperations`, `ClientLimits`, `PathValidationError`, `ConfirmationHub`, `AuditLogger`, `BaseModel`). `ops_get_audit` 501-Stub an `/ops/audit` (`http_adapter.py:230`).
  - **A1 (gefunden 2026-05-14 während BL-066 AP-3 Final-Sweep):** `Gepetto/M2/admin.py` (340 LOC, Status "Active") + `Gepetto/M2/tests/test_admin_cli.py` (347 LOC). Standalone-CLI gegen `AccessService` mit Subcommands `list`, `show`, `show-payload`, `show-context`, `approve`, `reject`, `cleanup`, `sessions`. 6 von 8 Subcommands überlappen mit `/ops/*`-HTTP-Endpoints (etabliert in BL-051). `show-payload`/`show-context` sind Unique-CLI-Capabilities (Payload-File-Inspection vom Filesystem). Greift unter Wrapper-Layer durch (direkt auf `confirmation_hub.state[id]` + `session_manager.list_active_sessions()`), Encapsulation-Boundary-Verstoss. Self-Doku-Inkonsistenz: Help-Output referenziert `access_admin.py` (nie existiert/umbenannt).
- **Gemeinsamer Nenner:** Reste der Pre-BL-051-Operations-Surface. Vor BL-051 lief Confirmation-Management über CLI + Helper-Methoden; seit BL-051 über `/ops/*`-HTTP-Endpoints + UI-Governance-Panel. Niemand hat den alten Pfad explizit retired.
- **Verifikations-Fragen (Sondierungs-Pass beantwortet):**
  1. Wird `admin.py` von Start-Scripts oder externen Tools aufgerufen? (Grep `.ps1`/`.sh`/`.md` repo-weit.)
  2. Wird das CLI von der Workbench-UI noch genutzt (z.B. via Subprocess)?
  3. Hat das UI-Governance-Panel äquivalente Preview-Tiefe wie `show-payload`/`show-context` (Payload-File-Inspection vor Approval)?
  4. Welche Wrapper-Methoden in `access_service.py` haben tatsächlich KEINE Konsumenten — weder Production-Code noch `admin.py`?
- **Architektur-Frage (vor Cleanup-Entscheidung):** `ops_get_audit`-Stub vervollständigen vs. droppen? Operations-Surface gesamt retiren (Wrapper + Depends-Provider + CLI + tote Imports + Stub) oder ausbauen (Audit-Stub vervollständigen, CLI als headless-Fallback behalten, Wrapper wieder anschliessen)? Davon hängt die gesamte Drop-Reihenfolge ab.
- **Form-Entscheidung (offen, nach Sondierung):**
  - Wenn Sondierung ergibt "alles tot, mechanisch" → Triangle-Review skipped, chat-resident Handoff, BL-066-ähnlicher Modus mit AP-Sequenz auf demselben Branch.
  - Wenn Sondierung echte Architektur-Frage bestätigt → strikter Lifecycle (Concept-Schreibung, Triangle-Review ChatGPT+Gemini, Coding Invariants Check, Governance Process Check, persistiertes `workspace/BL-067_*.md`).
- **Branch:** `feature/bl-066-cleanup` (Sammel-Branch, bleibt offen nach BL-066-Closure). Memory #13 dokumentiert die Sammel-Branch-Konvention.
- **Dependencies:** BL-066 closed (✓). Prä-Sondierung greift nicht in andere BLs ein.
- **Strategic Sequence Position:** TBD nach Sondierungs-Pass. Nicht in master.md §6 Phase-A-Tabelle eingefügt bis Form-Entscheidung gefallen ist.
- **Estimated effort:** S–M nach Sondierung (S wenn mechanischer Drop, M wenn Architektur-Refactor mit Audit-Endpoint-Vervollständigung).
- **Not in scope:**
  - File-Size-Refactoring von `access_service.py` (>1000 LOC, gleiche Begründung wie BL-066: kein eigener Refactor-BL gerechtfertigt; nach BL-060-Touch neu bewerten).
  - `mcp_adapter.py`-Refactor (→ BL-058 Concept-Phase).
  - Tatsachen-Audit der `/ops/*`-Endpoint-Surface jenseits von `ops_get_audit` (→ falls Sondierung weitere Befunde liefert, separater BL).

---

## 4. Icebox

Unstructured ideas. Not yet classified. Moves to Section 2 + 3 when clarified.

- UI: Dark mode / theme support (someday)
- M²: Multi-session support for parallel Worker executions?
- Monitoring: Simple health-check dashboard (all services at a glance)
- CROSS: Unified error response format across all services
