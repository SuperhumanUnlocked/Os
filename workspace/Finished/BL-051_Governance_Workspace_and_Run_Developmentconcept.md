# BL-051 — Governance, Workspace and Runtime UI Rebuild: Concept

**Version:** v0.8.14 (AP-11d Pre-Build — Scope-Schärfung, Bootstrap-Anker als Carry-Over)
**Date:** 2026-05-06
**Author:** Claude (with Triangle Review feedback from ChatGPT, DeepSeek, Gemini; Operator-Plausibilitäts-Korrekturen 2026-05-01 + 2026-05-02; ChatGPT-Pass-3/4/5 Schärfungen + Pass-6 Mini-Fixes; DeepSeek-Pass-3/4 Bug-Fixes + Warnung; Gemini-Pass-1 Resolutions; Operator-Scope-Korrektur 2026-05-04 × 2)
**Review 1:** ChatGPT — pass 1 ✅, pass 2 ✅, pass 3 ✅, pass 4 ✅, pass 5 ✅ (Repository-Surface in MK), pass 6 ✅ (5 Mini-Fixes vor AP-1 übernommen)
**Review 2:** DeepSeek — pass 1 ✅, pass 2 ✅, pass 3 ✅, pass 4 ⚠️ (warnt vor Aufweichung in MK; Operator-Resolution: Import-Guard ist gleichwertige Versicherung)
**Review 3:** Gemini — pass 1 ⚠️ (3 strukturelle Risiken; davon 2 abgelehnt mit Begründung, 2 als Klarstellung in §2.5 übernommen — siehe §8 Triangle-Resolutions-Log)
**Operator-Plausibilitäts-Lauf:** 2026-05-01 — Coding-Invariants-Check ausgeführt; Inv #2 (Semantic Ownership) Operator-Korrektur → Lifecycle-State zukunftsfähig je-Profile statt je-Client (Option X)
**v0.8-Patch (Operator-Korrektur 2026-05-01):** Migration-Pattern bleibt In-place auf BL-046-`MigrationRunner` (Shadow-DB-Pattern abgelehnt nach Triangle-Review-Konsultation — hypothetische Risiken adressieren keine konkreten DB-Operationen in BL-051; mehr Mechanik = mehr Fragilität). Statt Shadow-DBs: explizite File-Backup-Disziplin als R10 in §6 plus formalisierter Backup-Schritt vor jeder Schema-Migration.
**v0.8.1-Patch (ChatGPT-Pass-4 + DeepSeek-Pass-3, 2026-05-01):** Sechs Bug-Fixes + Klarstellungen. (1) AP-11c Verification: `active_profile_id` muss bleiben, bug fix in inspect-schema-Kommentar. (2) AP-1 Pre-fill: Migration ist schema-only, Pre-fill via Python-Bootstrap-Step (SQL kann keine YAML lesen). (3) AP-2 Verification: Count-Check vorher/nachher (Schutz gegen Drift zwischen IST-Snapshot und Migration). (4) R10 Tag-Naming-Klarstellung. (5) Pre-v0.4-Persist-Phase Referenzen aktualisiert (Phase abgeschlossen 2026-05-01 mit BacklogMaster v0.36.0). (6) Version-Bump.
**v0.8.2-Patch (Operator-Plausibilitäts-Lauf 2026-05-02 — Repository-Surface in MK):** AP-1 erhält **keine** neue `ClientGovernanceStore`-Klasse. Workspace-Root-Schreibmethode wird in der bestehenden `GovernanceTooling` als `set_workspace_root` implementiert. Begründung: `GovernanceTooling` ist bereits die operatornahe MK-Schreibfläche, die S1-Endpoints für `set_approval`, `set_display_name` etc. produktiv nutzen. Eine separate Wrapper-Klasse für nur eine Methode wäre entweder inkonsistent (eine Methode in der neuen Klasse, sechs andere in der alten) oder ein Schritt Richtung vollständiger `GovernanceTooling`-Aufteilung — die wäre 6–8h Arbeit ohne konkreten heutigen Konsumenten-Anlass. Mechanischer Schutz gegen falschen Konsumenten-Zugriff wird in MK über **Import-Guard-Test** erreicht: `Gepetto/EC/router/**` darf `GovernanceTooling` nicht importieren (S2 ist nicht der Akteur, der Trust/Boundary schreibt). S1/Ops-Endpoints dürfen weiter aus `GovernanceTooling` importieren. Triangle Pass 2 (mechanische Repository-Surface) bleibt für EC Registry voll erhalten (`RuntimeLifecycleStore` als eigene Klasse in AP-2). In MK: gleichwertige Sicherheit über Import-Guard, ohne Klassen-Mehrkosten. Vollständige `GovernanceTooling`-Aufteilung wird als Catch-Up-Item BL-05V erfasst falls real mehrere konkurrierende MK-Schreibflächen entstehen.
**v0.8.3-Patch (ChatGPT-Pass-6 + Gemini-Pass-1, 2026-05-02):** Fünf Mini-Fixes vor AP-1-Code-Phase plus zwei Klarstellungen aus Gemini-Review. (1) `bootstrap.py --check` aus AP-1 Verification entfernt — das war Phantom-Befehl; statt dessen `inspect-schema` + Test-Run als reale Verifikation. (2) Neuer CLI-Subcommand `inspect-schema` wird in AP-1 mit-implementiert (`PRAGMA table_info(clients)`-Dump; AP-11c braucht es ohnehin). (3) `pre_fill_workspace_root_bl051(dry_run: bool = True)` Default-True für Mutation-Disziplin. (4) `workspace_root = NULL` semantisch geklart: bedeutet „keine aktive Workspace-Boundary, `check_access` lehnt ab“. (5) §9 Handoff von v0.6/TA-v1.2 auf v0.8.3/TA-v1.3 bereinigt. Plus Gemini-Klarstellungen: (6) Single-Active-Invariante — Port-Kollision-Klartext ergänzt (`runtime_instances.port` ist eindeutig pro Profile, Bind-Konflikt schlägt sauber fehl). (7) Workspace-Root-Wechsel-Workflow — Pending-Write-Invalidation explizit dokumentiert.
**v0.8.4-Patch (Option D — UI Step-Konvention, 2026-05-03):** UI-Stufung (`step` für `kv_cache_budget`, `max_context`, `worker_context`) ist heute im Spark Agent `ui_schema` materialisiert. BL-051 zieht den UI-Vertrag in die DTO-Schicht. **Entscheidung:** `step` ist **keine** persistente Profile-Eigenschaft — keine DB-Spalte. **Aber** auch kein UI-Hardcode (Drift-Risiko). `step` lebt in einer serverseitigen Konstante in `Gepetto/EC/router/ui_param_schema.py` (NEU in AP-4) und wird über `RuntimeProfileDTO` an die UI geliefert. UI rendert ausschließlich nach DTO. AP-4 erweitert `RuntimeProfileDTO` um `kv_cache_budget_ui_step`, `max_context_ui_step`, `worker_context_ui_step`. Falls in Zukunft profilabhängige Steps nötig sind: eigenes BL plus DB-Spalte. AP-7 Validation: `value` gegen `min/max` zwingend; Step-Alignment empfohlen mit float-safer Vergleichslogik (Decimal oder Integer-Skalierung statt naivem Float-Modulo). AP-2 unberührt. Begründung in §2.3 + §AP-4.
**v0.8.5-Patch (Operator-Scope-Korrektur 2026-05-04 — AP-10.5 deferred UI Restructure):** Neuer AP-10.5 (Sub 2.4 UI Runtime-Launch-Panel Per-Client Restructure) zwischen AP-10 und AP-11a eingefügt. Hintergrund: Backend ist seit AP-7 7-γ vollständig per-Client-Slot. Heutiges Runtime-Launch-Panel ist nach Runtime-Typ gruppiert (drei Cards: vllm/tensorrt/ollama). Chat-Panel (AP-9) und Governance-Panel (AP-10) werden in BL-051 auf Per-Client-Pattern umgebaut; ohne AP-10.5 bliebe das Runtime-Panel als einziger UI-Konsument im alten Modell zurück — widerspricht dem **Kein-Übergangscode**-Prinzip aus §2.6. **Bewusst deferred** bis nach AP-10, weil der Per-Client-Pattern in JS erst durch AP-9 + AP-10 stabilisiert wird; Sub-AP-Schnitt von AP-10.5 entsteht aus diesen Lehren statt spekulativ vor-festzulegen. AP-8 selbst bleibt eng auf DTO-Migration des heutigen Card-Modells (kein Strukturumbau). Triangle-Review nicht für v0.8.5-Patch (Operator-überstimmt: AP-10.5 ist Konsistenz-Angleichung an die per-Client-Architektur, kein neuer Design-Vorschlag); Triangle-Review verbindlich für die spätere Konkretisierung von AP-10.5 (Sub-AP-Schnitt nach AP-10 mit ChatGPT + Gemini/DeepSeek). Nebeneffekt: AP-10.5 bereitet die UI auf den künftigen Client `internal_1` (ASUS ProArt) und spätere Runtime-Optionen (z.B. SGLang) vor, ohne erneuten Strukturumbau.
**v0.8.6-Patch (Operator-Scope-Korrektur 2026-05-04 — AP-10.5 absorbiert DB-Daten-Backfill, AP-9 Cleanup-Items aus AP-8-Abfall):** Zwei post-AP-8-Erweiterungen. (1) **AP-10.5 absorbiert DB-Daten-Backfill** der `runtime_instances` UI-Bound-Spalten. AP-8-Live-Verifikation 2026-05-04 deckte Lücke auf: Migration 007 hat `kv_cache_dtype_ui_value`/`kv_cache_dtype_allowed` (TRT) und `kv_cache_budget_ui_min`/`max_context_ui_min`/`worker_context_limit`/`worker_context_ui_value` (vLLM) als nullable hinzugefügt, aber kein Backfill geschrieben. DTO-Factory skippt unrenderable Rows still — Profile-Listing-Endpoint liefert leere Liste. Operator-Entscheidung gegen Mini-WP-Backfill zwischen AP-8 und AP-9: Backfill gehört zur Per-Client-Restructure, weil Datenkonsumtion und Quelle-der-Wahrheit-Frage (Spark-Agent-YAML-Specs vs. Defaults vs. operatorgesetzt) in derselben Operation entschieden werden müssen wie die UI-Architektur. Erweiterte AP-10.5-Scope-Liste in §AP-10.5: Per-Client-State-Buckets, Per-Client-LocalStorage-Schema, Public-API-Refactor (`getActiveRuntime`/`getActiveModelId`/`isReady` multi-client), Heavy-Resolve-Preview-Pfad-Klarheit. Plus Carried-Over-Vorlage-Tabelle, was aus AP-8-Code wiederverwendbar ist (Slider-Mechanik, `resolveDtoBounds`, PUT-Plumbing, geteilter Debounce, Spec-Format) vs. wegzuwerfen (Drei-Card-Struktur, single-client State, LocalStorage-Keys ohne client_slot-Präfix). (2) **AP-9 Cleanup-Items aus AP-8-Abfall.** AP-8 hat drei Adapter/Stubs erzeugt, die in AP-9 zu retiren sind: `getWorkerInfo()`-Adapter-Stub im Runtime-Launch-Panel (ChatView-Coupling), `m2-client.js` Datei + Import (post-ChatView-Migration redundant), `getOverrideKey()`-Identity-Shim plus zugehörige Section-Header und JSDoc. Plus DTO-Sweep-Vorbedingung: vor AP-9-Frontend-Cutover prüfen, ob ChatView-relevante Sedcard-Felder im `ClientRuntimeStatusDTO`/`RuntimeStatusUiDTO` enthalten sind — falls Lücke, kleiner Backend-Patch analog Pre-AP-8 als eigener Sub-AP. Triangle-Review nicht für v0.8.6-Patch (Operator-überstimmt: AP-10.5-Backfill ist Konsequenz-Anschluss an AP-8-Live-Befund, AP-9-Cleanups sind mechanische Folge der AP-8-Implementation); Triangle-Review verbindlich für AP-10.5-Sub-AP-Schnitt-Finalisierung.
**v0.8.8-Patch (AP-10 Closure 2026-05-04 — Governance-Panel UI auf typisierte DTOs):** Sub 2.4 UI Schritt: Governance-Panel konsumiert jetzt `GovernanceClientDTO` direkt aus `GET /ops/clients`. **G1 erledigt:** `display_name` aus DTO statt `client_id` als Klartext, `client_type` aus DTO statt `getClientType()`-Map. Die hardcoded Map (`claude_desktop`/`chatgpt_desktop`/`spark_llm`/`gepetto_ui`) war seit BL-046 Slice 1 stillschweigend tot — alle echten Slot-IDs (`internal_*`/`external_*`) gaben `'unknown'` zurück. **G2 erledigt:** `clients.filter(c => c.is_bound)` blendet ungebundene Slots aus; nur Slots mit `display_name IS NOT NULL` werden gerendert. **G5 erledigt:** Per-Client-Workspace-Root-Editor in 5. Tabellenspalte mit `Change…`-Button, der `showWorkspaceRootChangeModal(slotId, currentRoot)` öffnet. Modal mit Live-Preview on-blur/on-Enter via `accessClient.previewClientWorkspaceRoot()`, Apply-Button bleibt disabled bis Preview vorliegt. Banner zeigt `WorkspaceRootChangePreviewDTO`-Felder: betroffene Session-IDs, Pending-Session-Request-Invalidierung, Pending-Write-Request-Reject-IDs. Apply triggert `accessClient.updateClientWorkspaceRoot()` plus Refresh aller drei Sections. **Section 4 entfernt:** Globaler Workspace-Root-Editor inkl. `handleSetRoot()`, `boundSetRoot`-Plumbing und `getWorkspaceCurrent()`-Aufruf in `renderContent()` retired. `accessClient.setWorkspaceRoot()` und `accessClient.getWorkspaceCurrent()` bleiben im access-client (kein UI-Caller mehr; Concept sagt nichts zu Backend-Endpoint-Retire). **`access-client.js` erweitert:** zwei neue Methoden `previewClientWorkspaceRoot(slotId, body)` (POST `/ops/clients/{slot_id}/workspace_root/preview`) und `updateClientWorkspaceRoot(slotId, body)` (PUT `/ops/clients/{slot_id}/workspace_root`). Backend (AP-6) unverändert konsumiert. **Operator-Entscheidung 2026-05-04 (Modal-Variante ii):** Live-Preview on-blur/on-Enter statt zweistufigem Preview-Button-Flow. Concept-Wortlaut "vor Commit" gewahrt durch disabled-Apply-Gate bis Banner gerendert ist. **Smoke deferred bis nach AP-10.5** (Profile-Dropdown rendert datenseitig leer, kein vollwertiger Smoke vor DB-Backfill möglich). 1676 Tests grün (UI-only WP). Tag `bl051-pre-AP-10.5` nach Commits.

**v0.8.7-Patch (AP-9 Closure-Korrektur 2026-05-04 — m2-client retire-list refinement):** Wortlaut-Fehler in v0.8.6 §AP-9 Cleanup-Liste korrigiert. v0.8.6 schrieb pauschal `m2-client.js Datei löschen` plus `<script>`-Import-Tag in index.html. Live-Code-Verifikation während AP-9-Implementation zeigte: `M2Client.execute()` ist der zementierte Send-Pfad für ChatView (AD-3.2 — *"All conversation execution requests flow through M² via a unified `/execute` endpoint"*, multi-device-roadmap-rationale aus WP 3.1 v0.6). Eine Datei-Löschung würde Send-Pfad sprengen und AD-3.2 implizit revidieren. **Korrigierte Cleanup-Liste:** (a) `m2-client.js` als Datei **bleibt** — Status-Owner für conversation execution. (b) `<script src="js/services/m2-client.js">`-Tag in index.html **bleibt** — ChatView konsumiert weiter. (c) **Tote Helfer in `m2-client.js`** werden retired: `M2Client.getProfiles()` (post-AP-8 abgelöst von `RuntimeClient.getProfiles()`) und `M2Client.getHealth()` (kein Caller). Header und Design-Block aktualisiert: Profile-Discovery ist jetzt RuntimeClient-Verantwortung; M2Client behält nur conversation execution via `/m2/execute`. **Option β (vollständige Send-Pfad-Migration weg von M2) ist explizit kein AP-9-Scope und auch kein BL-051-Scope** — das wäre eine AD-3.2-Revision (M² als unified conversation execution boundary aufgeben), erfordert Triangle-Review-Zyklus, Multi-device-Roadmap-Re-Evaluation und ein eigenes BL nach AP-10.5. AP-10.5-Per-Client-Restructure könnte das Argument für Option β frisch entstehen lassen, falls Per-Client-Routing-Kompetenz im Frontend ohnehin entsteht und M² dadurch nur noch verzögernd wirkt — aber das ist eine post-AP-10.5-Frage, nicht heute. Triangle-Review nicht für v0.8.7-Patch (Operator-überstimmt: ist Wortlaut-Korrektur, keine Design-Änderung; AD-3.2 wird bestätigt, nicht geändert).

**v0.8.14-Patch (AP-11d Pre-Build 2026-05-08):** §AP-11d-Body geschärft auf die im AP-11a-Handoff deferierten Items. AP-11d retired die operative Workspace-Achse: tote Methoden in `access_service.py` (`apply_workspace_root_change`, `_update_workspace_root_in_config`, `_is_within_workspace`, `get_workspace_root`), kompletter Endpoint-Router `/ops/workspace/*`, `test_workspace_management.py` (5 Tests). **Bootstrap-Anker bleibt:** `self.workspace_root`, service.yaml `workspace.root`, `GEPETTO_WORKSPACE_ROOT` ENV — als interner Service-Boot-Anker für I/O-Komponenten. Vollständige Auflösung via zentralem `PathResolver` in Folge-BL nach BL-051-Closure (BacklogMaster-Eintrag separat). Triangle-Review nicht für v0.8.14-Patch (Operator-Entscheidung 2026-05-08).

**v0.8.13-Patch (AP-10.5d Closure 2026-05-06 — Cross-Tab-Smoke + Carry-Over-Inventur):** AP-10.5-Tab-für-Tab-Cycle (Chat / Governance / RuntimeLaunch) abgeschlossen. **Cross-Tab-Smoke 2026-05-06:** alle drei Tabs gemeinsam live verifiziert — Chat-Tab Initialzustand (OFF/⚪/disabled-Input), RuntimeLauncher-Profile-Wechsel reflektiert in Chat (READY/🟢/editable-Input + Modellname in Status-Text), Runtime-Stop reflektiert in Chat (zurück OFF/⚪/disabled), Worker-Bee End-to-End mit Qwen3-14B-NVFP4, Governance-Workspace-Root-Wechsel wirkt in Chat-MCP-Operationen, Slot-Filter-Konsistenz (Governance: internal+external, RuntimeLauncher: nur internal, Chat: bind an internal_2), LocalStorage-Persistenz pro Slot (`gepetto.rtl.${slot}.*`-Keys halten über Hard-Refresh). Keine Cross-Tab-Inkonsistenzen. Pytest-Vollsuite 1717 grün (UI-only Cycle, kein Code-Test-Delta). **Carry-Over-Inventur:** F3 (MCP-Adapter Sicherheits-Architektur) wandert als eigenes BL nach BL-051-Closure mit Triangle-Review-Pflicht. F10 (ConfirmationHub Reason-String generisch für Auto-Reject-on-Root-Change) als BL-Item low priority. F8 (Doppel-Reject-Inzident TC1.1) bleibt als nicht-reproduzierbare Smoke-Note ohne BL — bei zukünftiger Ähnlichkeitsbeobachtung wieder aufgreifen. **Catch-Up-Items aus AP-10.5c:** (a) `toSlotPrefix()`-Helper-Duplikation in `chat-panel.js` und `runtime-launch-panel.js` → BL-053 (Documentation Refresh Sweep) Konsolidierung in `slot-utils.js`; (b) `runtime-launch-overrides.js` Header-Kommentar referenziert AP-8-Zustand → BL-053 Doku-Refresh; (c) σ-Seeding pauschale Defaults aus AP-10.5c P7-1 → BL-050 (Profile Generator) muss profilspezifische UI-Bound-Werte liefern; (d) Diagnose-Snippet-Pattern (Network-Trace + DTO/Backend-`last_error`-Lese) → BL-053 als wiederverwendbares Tool dokumentieren; (e) DB-Backup `Z_Archiv\BL-051_AP-10.5c_sigma_seeding_backup\` bleibt erhalten gemäss R10 Backup-Disziplin. **Closure-Verdict:** AP-10.5 als Tab-für-Tab vertical slicing erfolgreich abgeschlossen (AP-10.5a Chat / AP-10.5b Governance / AP-10.5c RuntimeLaunch / AP-10.5d Closure). Frontend ist jetzt vollständig per-Client strukturiert; n=1-Annahmen (`heavyClient.getStatus()`-global, `RUNTIME_OPTIONS`-Modul-Konstante, `break`-nach-erstem-Slot im Polling-Pfad) sind dokumentiert und fallen mit BL-036 (Multi-device setup, Backend-Per-Client-Architektur). Tag `bl051-pre-AP-11a` nach Closure-Commit. **Nächster AP:** AP-11a (Retire PolicyEngine Code Path). Triangle-Review nicht für v0.8.13-Patch (Operator-überstimmt: ist Closure-Dokumentation der bereits live-verifizierten Tab-Cycle-Vollständigkeit, keine Architektur-Entscheidung).

**v0.8.12-Patch (AP-10.5c P7-2..P7-5 Closure 2026-05-06 — Frontend Per-Client-Restructure):** P7-2 (Frontend-State-Restrukturierung), P7-3 (Render-Pfad-Umbau), P7-4 (Public-API-Reformulierung), P7-5 (Hardcoding-Auflösung + DOM-Selektoren) zusammen in einem Operator-Schnitt durchgezogen (kein Übergangscode-Pfad). Drei Dateien rewritten: `runtime-launch-panel.js` (~900 LOC), `runtime-launch-renderer.js` (~530 LOC), `runtime-launch-overrides.js` (~360 LOC). Plus zwei chirurgische Edits in `chat-view.js` und `chat-view-renderer.js` (Slot-Argument an `getActiveModelId`-Aufruf-Stellen). **Strukturelle Änderungen:** Top-Level ist jetzt eine Akkordeon-Section pro Client-Slot (`<details class="runtime-card-details">`-Element) statt drei Top-Level-Cards pro Runtime-Typ. Innerhalb jedes Akkordeons wählt der Operator zuerst die Runtime (`<select id="runtime-select-${slot}">`), dann das Profile, dann die Parameter. Buttons (Start/Stop) liegen außerhalb des `<details>` als Geschwister, damit sie beim Einklappen sichtbar bleiben. Single-Active-pro-Client UI-Regel: während ein Runtime des Slots im Zustand READY/STARTING/CHECKING/WARMING ist, sind Runtime-Selektor und Sibling-Start-Buttons gesperrt; Cross-Slot-Lanes sind unabhängig. **State-Schema:** Alle State-Buckets (`selectedProfiles`, `selectedRuntime`, `runtimeStates`, `overrideState`, `_previousStates`, `_errorRefreshRetries`, `_ollamaModelsLoaded`, `lastSavedReadyProfile`, `pendingRuntime`) bekommen `[slot]`-Schicht außen. Lazy-Init via `_ensureSlotState()` nach `_loadClientSlots()`. LocalStorage-Keys aller `gepetto.rtl.*`-Familien um `${slot}.`-Segment erweitert; alte Keys verfallen bewusst (kein Migrations-Pfad). Neuer Bucket `selectedRuntime[slot]` mit Persistenz `gepetto.rtl.${slot}.runtime` (Operator-Entscheidung Q2 2026-05-06). **Public-API-Vertrag:** `getActiveRuntime(slotId)`, `getActiveModelId(slotId)`, `isReady(slotId)` mit verpflichtendem Slot-Argument (Operator-Entscheidung Q3 2026-05-06); ChatView-Konsumtion in 3 Stellen umgestellt auf `panel.slotId`-Argument. **DOM-Selektor-Schema:** Alle Selektoren Slot-präfixiert (`btn-start-${slot}-${rt}`, `profile-select-${slot}-${rt}`, `param-group-${slot}-${rt}`, `effective-launch-${slot}-${rt}`, `${slot}-${rt}-${paramId}`); composite Bindestrich-Keys für alle `boundXxxHandlers`-Maps. `runtime-card`-CSS-Klasse erhalten für CSS-Vererbung. **Slot-Filter (Operator-Korrektur 2026-05-06):** RuntimeLauncher filtert auf `is_bound && visible_in_ui && client_id.startsWith('internal_')`. Externe Clients (Claude Desktop, ChatGPT) sind keine Runtime-Hosts — sie konsumieren Runtimes auf internen Slots. Governance Panel behält seinen Filter `is_bound && visible_in_ui` (extern-konfigurierbar). **Tech-Debt entdeckt und gefixt: `worker_context`-Vertragsbruch (latent seit AP-8):** Spark-Agent-Resolver lehnt `worker_context` als Override ab — die Spec-YAMLs definieren `overridables: [kv_cache_budget, max_context, kv_cache_dtype]` (drei Keys), während das Frontend seit AP-8 vier Keys für Override-Body und PUT/DTO-State verwendete. Solange der Operator den `worker_context`-Slider nie anfasste, blieb der State `null` und wurde von `getApiOverrides` weggefiltert; sobald er einmal angefasst oder aus LocalStorage restauriert wurde, schickte das Frontend ihn ans `/heavy/load`-Endpoint, und der Resolver lehnte mit `UNSUPPORTED_OVERRIDE` ab. **Fix:** Aufspaltung in zwei Konstanten-Listen: `CANONICAL_OVERRIDE_KEYS` (drei Keys, ohne `worker_context`) für `/heavy/load` und `/heavy/resolve-preview` Body, `PERSISTABLE_OVERRIDE_KEYS` (vier Keys, mit `worker_context`) für UI-State, LocalStorage und PUT `/api/profiles/{id}` Body. `worker_context_ui_value` ist eine DB-persistierte Profile-Property, kein Container-Start-Override; das Frontend respektiert diese Trennung jetzt. **UX-Korrektur:** `updateAccordionTitles()` Format reduziert auf `"I2 Spark · vLLM"` (statisch-grünes Emoji entfernt, Modellname-Doppelung entfernt) auf Operator-Wunsch — Statuslampe vorne trägt das Farbsignal, Modellname lebt im Profile-Dropdown. **Diagnose-Disziplin:** während P7-Phase mehrere Diagnose-Schritte mit Network-Trace-Snippets durchgeführt (DB-State, DTO-Vergleich, Backend-`last_error`-Lese). Pattern bewährt sich bei Frontend-Backend-Vertrags-Divergenzen; sollte als Catch-Up-Item in BL-053 (Documentation Refresh Sweep) als wiederverwendbares Diagnose-Snippet dokumentiert werden. **Smoke 2026-05-06:** Live-Verifikation mit vllm-llama8b-fp4 + worker-capable Qwen3-14B-NVFP4 erfolgreich; Akkordeon einklappbar, Runtime-Wechsel rendert Body neu, Start/Stop funktional, ChatView greift via Slot-Argument korrekt zu. **Tech-Debt-Items aus diesem Run:** (a) `toSlotPrefix()`-Helper ist in `ChatPanel` und `RuntimeLaunchPanel` dupliziert (identische Implementierung) — Catch-Up-Item nach BL-051-Closure, kleines Modul z.B. `slot-utils.js`; (b) `runtime-launch-overrides.js` Header-Kommentar referenziert noch teilweise AP-8-Zustand statt AP-10.5c — Catch-Up bei BL-053. Triangle-Review nicht für v0.8.12-Patch (Operator-überstimmt: ist Closure-Dokumentation der bereits durchgeführten und live-verifizierten Frontend-Restructure, keine Architektur-Entscheidung; `worker_context`-Splittung ist mechanische Anpassung an die seit AP-8 gültige Spark-Agent-`overridables`-Liste).

**v0.8.11-Patch (AP-10.5c P7-1 σ-Pivot 2026-05-06 — Daten-Seeding via SQL statt Backfill-Apparat):** Während P5-Plan-Schreibung (CLI-Subcommand `backfill-007` mit Spark-Specs-YAML-Loader, Pydantic-Validation, Triangle-Review-integriert, ~500 LOC + Tests + Fixtures) hat Operator gefragt: "Wie aufwendig wenn wir das Backend gleich sauber implementieren?" Antwort führte zur Erkenntnis: die Lücke ist **eine einmalige Daten-Befüllung von 22 Bestandsdaten-Rows**, keine Architektur-Lücke. Die Verknüpfung `runtime_profile_id` (PK in `runtime_instances` = Filename in `Spark/agent/specs/*.yaml` = API-Argument in `/heavy/load`) funktioniert seit BL-002 vollständig. **Operator-Entscheidung 2026-05-06:** Pragmatisches SQL-Seeding statt Backfill-Apparat. Drei kleine Python-Skripte (sqlite3, idempotent via `WHERE col IS NULL`, non-destructive) gegen `Gepetto/EC/registry/data/registry.db`: (1) 6 UI-Bound-Spalten pauschal aus `runtime_specs.v0.json`-Defaults (vllm: kv_budget=0.70, tensorrt: kv_budget=0.15, beide: kv_budget_min=0.10, max_context=4096, max_context_min=2048, worker_context=0); (2) `kv_cache_dtype_allowed=["auto"]` plus `kv_cache_dtype_ui_value="auto"` für 6 TRT-Rows mit NULL-Allowed-Liste (sachgerecht: TRT akzeptiert ohnehin nur `auto`); (3) `worker_context_limit = context_ui_max` für 11 Rows mit NULL-Cap (sachlich: worker context kann logisch nicht größer sein als Context-Cap, Pattern aus den 5 funktionierenden vLLM-Rows abgeleitet). **Ergebnis:** vor Seeding lieferte `GET /api/profiles` `[]`, nach Seeding 16 Profile (10 vLLM + 6 TRT, Ollama by-design ausgeschlossen), Smoke 2026-05-06 verifiziert. DB-Backup vor Run, Skripte nach Verifikation gelöscht (Snapshot in AP-10.5c-Handoff dokumentiert). **Tech-Debt für BL-050 (Profile Generator):** profilspezifische Werte statt Pauschal-Defaults, echte `kv_cache_dtype_allowed`-Listen aus Assessment Center, echte `worker_context_limit`-Werte aus `worker_governance.yaml`-Nachfolger. Operator-Korrektur einzelner Werte heute über UI (`PUT /api/profiles/{id}` aus AP-7). **OQ2 (Quelle-der-Wahrheit) obsolet** — durch σ-Pivot ohne Spark-Specs-Loader gelöst. **OQ4/OQ5** ✅ erledigt im P2-Block (Slot-Argument verpflichtend, alte LocalStorage-Keys verfallen). **P6 Triangle-Review für σ-Seeding übersprungen** (Operator-überstimmt: Daten-Operation mit klarer Verfallszeit, keine Architektur-Festlegung). **Konsequenz für AP-10.5c:** P7-1 (Backfill) erledigt; P7-2 bis P7-5 (Frontend-State-Restrukturierung, Render-Pfad-Umbau, Public-API-Reformulierung, Hardcoding-Auflösung + DOM-Selektoren) bleiben gemäss P2-Block in AP-10.5c-Handoff. Triangle-Review nicht für v0.8.11-Patch (Operator-überstimmt: ist Pivot-Dokumentation der bereits durchgeführten Daten-Operation, keine Plan-Änderung mehr).

**v0.8.10-Patch (AP-10.5c Scope-Schärfung 2026-05-06 — Backend-Per-Client wandert zu BL-036):** AP-10.5c-P1 (Frontend-Bedürfnisanalyse) und P3 (Backend-IST-Lese) ergaben gemeinsam, dass der ursprüngliche AP-10.5c-Scope ("Frontend Per-Client-Restructure plus Migration-007-Backfill") erweitert werden müsste auf eine **substantielle Backend-Per-Client-Architektur-Änderung**, damit der Operator-Workflow "neuer Client = DB + Agent + Profile, kein Code-Eingriff" nach BL-051-Closure funktioniert. Konkret betroffen: RuntimeManager-Singleton → Per-Client-Map, `/api/heavy/*`-Endpoints `slot_id`-aware, Agent-URL aus DB statt Config, `ClientRuntimeStatusDTO` erweitert um Health-Check + last_error, DB-First-Status-Read als Eliminierung der doppelten Wahrheit zwischen RuntimeManager-Memory und `runtime_instances.runtime_status`. **Operator-Entscheidung 2026-05-06:** AP-10.5c bleibt im ursprünglichen Scope (Frontend-only mit n=1 plus Backfill); Backend-Per-Client-Architektur wandert in **BL-036 (Multi-device setup)**, das von vager Vision zur konkreten Backend-Konsolidierungs-BL aufgewertet wird. Triangle-Review-Pflicht für BL-036 vor Concept-Schreibung. **Konsequenz für AP-10.5c:** Frontend-Code wird Multi-Client-strukturiert gebaut (Iteration über Client-Liste aus `GovernanceClientDTO`-Filter `is_bound && visible_in_ui`, Akkordeon-Render-Funktion pro Client), funktioniert mit n=1 sofort, beim BL-036-Rollout muss am Frontend-Code nichts mehr geändert werden. **Konsequenz für BL-051:** AP-10.5c bleibt schließbar in vernünftiger Zeit. AP-11/AP-12 (PolicyEngine-Retire, Cleanup) bleiben unverändert die folgenden Sub-APs. Triangle-Review nicht für v0.8.10-Patch (Operator-überstimmt: ist Scope-Korrektur und BL-Aufteilung, kein Architektur-Vorschlag; Triangle-Review wandert zu BL-036).

**v0.8.9-Patch (AP-10.5b Closure 2026-05-05 — Diagnostizierbarkeits-Block F1+F5+F6+F7, UI-Visibility-Filter G3, Mode-Mapping-Klarstellung F9):** AP-10.5b adressierte vier Smoke-Befunde aus dem Pre-AP-10.5b-Smoke (Tag `bl051-pre-AP-10.5b`) in einem kohärenten Diagnostizierbarkeits-Block plus den UI-Visibility-Befund G3, der während des Closure-Pre-Smoke entdeckt wurde.

**K9 Diagnostizierbarkeits-Prinzip (neu):** Antworten an Konsumenten müssen genug Diagnose-Information tragen, dass Fehlerursachen korrekt zuzuordnen sind. Schmale Status-Strings ohne Resolver-Kontext erzeugen falsche Schlussfolgerungen — z.B. ist `denied/file_not_found` ohne `client_workspace_root` und `resolved_path` nicht von "Datei gelöscht" vs. "Pfad wird gegen anderen Root resolved als der Konsument denkt" unterscheidbar. Konsequenz: `AccessDecision` und alle Adapter (HTTP + MCP) reichen sechs Diagnose-Felder durch — `client_id`, `resolved_path`, `client_workspace_root`, `requested_path_kind`, `approval_mode`, `approval_outcome` — sowohl auf Erfolgs- als auch auf Nicht-Erfolgs-Pfaden. Die Felder sind additiv: bestehende `reason`-Strings bleiben unverändert.

**F5 erledigt (Eager Path Validation):** `apply_workspace_root_change_for_client` validiert den vorgeschlagenen Pfad **vor** dem Idempotenz-Check (auch `new_root == current_root`), wirft `WorkspaceRootValidationError` mit strukturiertem Reason-Code (`workspace_root_not_found`, `workspace_root_not_directory`, `workspace_root_invalid`), Endpoint mappt zu HTTP-400 mit `{"error": reason, "message": detail}`. Side-Effect-Reihenfolge verbindlich: Slot-Validation → Pfad-Validation → Idempotenz → Side-Effects → DB-Write. Validation darf einen kaputten Root nicht durch `changed=false` konservieren.

**F6/F7 erledigt (Resolver-Diagnose):** `AccessDecision` erweitert um `resolved_path`, `client_workspace_root`, `requested_path_kind`. `_is_within_client_root` gibt 4-Tupel statt 3-Tupel zurück. `check_access` setzt die Felder an allen Resolver-Stage-Returns. Operator/Konsument können jetzt Asymmetrie absolut/relativ nach Root-Wechsel direkt am Tool-Response erkennen statt zu rätseln.

**F1 erledigt (Approval-Mode/Outcome):** `AccessDecision` um `approval_mode` (`auto`|`session`|`workflow`|`none`) und `approval_outcome` (`approved`|`denied`|`rejected`|`pending`|`not_applicable`) erweitert. **Architektur-Entscheidung Option I (ChatGPT-bestätigt 2026-05-05):** `AccessDecision` ist Single Source of Truth; HTTP- und MCP-Adapter reichen die Felder durch, interpretieren keine Reason-Strings. **Architektur-Entscheidung Option A (2026-05-05):** HTTP-Adapter wird gleichberechtigt zu MCP — keine Governance-Unterscheidung zwischen intern und extern, Spark-LLM (`internal_2`) und Claude (`external_1`) erhalten dieselbe Diagnose-Information. **ChatGPT-Schärfung O6:** `session_request_recently_denied` → `workflow + denied` (nicht `rejected`). `rejected` ist exklusive ConfirmationHub-Konvention für Operator-Reject von Write-Confirmations.

**F4 zurückgezogen:** Banner-Race-Condition-Befund aus Pre-Smoke wurde nach Reanalyse als Operator-Erwartungs-Korrektur behandelt; Banner bleibt unverändert.

**F9 Mapping-Klarstellung (Live-Smoke 2026-05-05):** Live-Verifikation TC1.5 ergab: Read+Approve-via-Workflow liefert im Tool-Response `approval_mode=session`, `approval_outcome=approved` (nicht `workflow+approved`). Begründung: `_poll_for_session` ruft nach Operator-Approve `check_access` erneut auf; der Re-Check sieht die soeben erzeugte Session und entscheidet über Session-Hit, **nicht** über Workflow. Mode beschreibt damit **finalen check_access-Pfad zum allow**, nicht die Operator-Aktionsklasse. Konsistent mit TC1.6 (gleicher Read 5s später, gleicher Mode/Outcome) — aus Konsumenten-Sicht ist beides "Session ist aktiv, Read frei". Workflow-Aspekt der initialen Operator-Aktion ist im Audit-Log und im UI-Section-2-Eintrag dokumentiert. **Pytest-Test C2 (`test_decision_mode_outcome_for_session_required`) bleibt korrekt** — er testet den initialen Decision-Call (`workflow+pending`), nicht den post-Approve-Re-Check. Plan-Mapping-Tabelle in §Paket-3 ist um diese Zeile erweitert.

**G3 erledigt (UI-Visibility-Filter, Pre-Closure-Smoke 2026-05-05):** Governance-Panel zeigte vier Slots (Claude, ChatGPT, Gepetto UI, Spark) trotz nur zwei operationell-aktiver Konsumenten. Befund: `is_bound = display_name IS NOT NULL` ist nicht das passende Filter-Kriterium — ein Slot kann gebunden sein und trotzdem **nicht** im Operator-UI erscheinen sollen, weil er System-Client (`internal_0` Gepetto UI) oder inaktiver Platzhalter (`external_2` ChatGPT) ist. **Lösung:** DB-Schema hatte `clients.visible_in_ui INTEGER NOT NULL DEFAULT 1` bereits seit Migration 001; Backend-Modell `Client` ebenfalls. Lücke war nur in `GovernanceClientDTO` (Feld nicht durchgereicht) und im Frontend-Filter (kannte das Feld nicht). Patch: DTO um `visible_in_ui: bool` erweitert, DTO-Builder reicht durch, Frontend-Filter `c.is_bound && c.visible_in_ui`. Operator-DB-UPDATE setzt `internal_0` und `external_2` auf 0. Backend-Verhalten unverändert — System-Client funktioniert weiter, Operator sieht ihn nur nicht im Konfigurations-UI. **Die zwei Felder sind orthogonal:** `is_bound` = "Slot hat Identität", `visible_in_ui` = "Operator soll konfigurieren können". Vier-Ecken-Matrix vom DTO-Test abgesichert.

**Smoke-Befund F8 (beobachtet, nicht reproduzierbar):** Beim allerersten Reject in TC1.1 erforderte das UI eine doppelte Reject-Aktion. Nach diesem ersten Inzident reproduzierte sich das Verhalten in keinem weiteren TC, obwohl sieben weitere Reject/Approve-Aktionen folgten. Hypothesen: UI-Refresh-Edge nach MCP-Restart, Polling-Race auf erstem Connect, oder Browser-State aus Pre-Smoke-Zustand. Code-Lese bestätigt einen einzigen `confirmation_hub.create_request`-Aufruf pro Tool-Call — keine Doppelerzeugung im Code-Pfad. **Eingeordnet als Smoke-Note** ohne BL-Item; Anker für künftige Ähnlichkeitsbeobachtungen.

**Smoke-Befund F10 (minor, Carry-Over):** ConfirmationHub `reason`-String für Auto-Reject-on-Root-Change (TC4) ist generisch (`Request rejected`) und nicht von Operator-Reject (TC1.1) unterscheidbar. Workaround: `client_workspace_root` zeigt implizit den alten Root, was Konsumenten als Diskriminator nutzen können. **BL-Item nach AP-10.5d**, low priority.

**F3 (MCP-Adapter Sicherheits-Architektur) bleibt Carry-Over** — Adapter operiert in-process auf eigener `AccessService`-Instanz, eigener `MKStore`, eigener `ConfirmationHub`, eigenem Audit-Log; spricht **nicht** über HTTP zu S1. Dokumentiert als BL-Item nach AP-10.5d-Closure mit Triangle-Review-Pflicht und eigener Sicherheits-Smoke (TC5-Variante).

**Live-Smoke-Coverage AP-10.5b:** Voller Smoke + F5-Cases (TC1.1–1.9, TC2.1–2.7, TC3.1–3.2, TC4, F5.1–5.3) durchgeführt 2026-05-05. Alle vier Mode-Werte (`auto`/`session`/`workflow`/`none`) und drei Outcome-Werte (`approved`/`denied`/`rejected`) live verifiziert; `pending` durch Polling sofort aufgelöst und nur in Pytest-HTTP-Test verifiziert. F5-Inline-Error-Surface (Backend `WorkspaceRootError` → Frontend `instanceof + status===400` → Inline-Element unter Pfadfeld) live verifiziert mit Backend-Message-Durchreichung; Modal bleibt offen, Input-Änderung cleart Inline-Error, Recovery-Pfad funktioniert. Pytest-Baseline 1715 → 1717 nach G3 (+2 DTO-Tests, +1 Drift-Sicherung erweitert, +1 HTTP-Diagnostics, +6 mode/outcome, +4 Resolver-Diagnostics, +7 Eager-Validation, +2 MCP-Diagnostics). Tag `bl051-pre-AP-10.5c` nach Closure-Commit.

Triangle-Review nicht für v0.8.9-Patch (Operator-überstimmt: F1/F5/F6/F7-Block ist Diagnostizierbarkeits-Anschluss an konkrete Smoke-Befunde, F9 ist Mapping-Klarstellung aus Live-Verhalten, G3 ist UI-Konsistenz-Erweiterung in der bestehenden G-Reihe). ChatGPT-Pass-7 begleitete Paket 3 (Mode/Outcome-Mapping, O6-Schärfung, HTTP-Symmetrie Option A) in Echtzeit während der Code-Phase. F3-Carry-Over bleibt Triangle-Review-pflichtig für eigenes BL nach AP-10.5d.
**Implementation:** Claude
**Testing:** Mirko (live smoke), Claude (pytest)

---

## 1. Plan-Zustand (Quality Gate)

**Ziel:** Governance-Steuerung — von der UI bis ins Filesystem — wird auf eine einzige autoritative Quelle gestellt: die Datenbank, mit semantisch sauberer Owner-Trennung. **MK Governance** (`governance.db.clients`) besitzt Trust-Flags und Workspace-Boundary. **EC Registry** (`registry.db.runtime_instances`) besitzt Profile-Eigenschaften und Runtime-Lifecycle-Status pro Profil. Jede UI-konsumierte Information passiert eine typisierte DTO-Schicht. Pfad-Sensitivität als eigenständige Achse fällt weg.

**Warum:** Heute leben dieselben Werte parallel in DB, YAML, ENV und MCP-Config. Das erzeugt Drift, macht den UI-Code defensiv und blockiert Folge-BLs (BL-050 Profile Generator, BL-052 Phase 4.1.1 Reactivation). Ein einzelner Truth-Holder pro Wert plus DTO-stable Boundaries plus enge Repository-Schreib-Surface ist die Voraussetzung für jede produktive Erweiterung der Governance-Surface.

Jedes Arbeitspaket muss nachweisbar auf dieses Ziel einzahlen. Wenn nicht — raus oder eigenes BL.

---

## 2. Design

### 2.1 Drei-Achsen-Modell

- **Client-Trust (Read):** `governance.db.clients.read_auto_approve` — pro Client. Heute sauber.
- **Client-Trust (Write):** `governance.db.clients.write_auto_approve` — pro Client. Heute sauber.
- **Workspace-Boundary:** `governance.db.clients.workspace_root` — pro Client. Heute global in `service.yaml`. BL-051 zieht in DB.
- ~~Pfad-Sensitivität~~: `zones.yaml`, `policy_role`, `PolicyEngine` — entfällt.

### 2.2 Daten-Modell — semantische Trennung

**`governance.db.clients` — Trust- und Boundary-State pro Client (variabel, von UI-User editierbar):**
- bestehend: `read_auto_approve`, `write_auto_approve`, `governance_authorized`, weitere Trust-Flags
- NEU: `workspace_root TEXT` (nullable) — per-Client Filesystem-Root
- ENTFÄLLT: `policy_role` (destruktive Migration in AP-11c)
- BLEIBT unverändert: `active_profile_id` (existierende Spalte, manuelles Operator-Binding via CLI `client set-profile`, heute 7/7 NULL). Klärung des Status (verworfener Plan oder schlafende Funktion?) gehört in eigenen BL — siehe Catch-Up §9 BL-05W.
- **NICHT in `clients`:** Runtime-Lifecycle-Spalten. Lifecycle ist je-Profil-Eigenschaft (siehe `runtime_instances` unten und §2.5 Single-Active-Invariante).

**`runtime_instances` — LLM-Parameter und Lifecycle pro Device pro Profile:**
- bestehend: `worker_capable` (Bool), `runtime_status` (heute Setup-Status), technische Bounds (`*_max_technical`), Slider-Obergrenzen (`*_ui_max`), `kv_cache_dtype_allowed`, `worker_context_limit`, `client_id` (Profile-zu-Slot-Bindung)
- NEU: `runtime_status TEXT` Werteliste-Erweiterung um Lifecycle-Werte (`OFF` / `LOADING` / `RUNNING` / `ERROR`). Heutiger Setup-Status-Wertebereich wird in der gleichen Spalte geführt; Migration definiert die kompatible Werteliste. Single-Writer ist S2 via `RuntimeLifecycleStore` (siehe §2.5).
- NEU: `runtime_status_since TEXT` (nullable) — Timestamp der letzten Lifecycle-Transition
- NEU: `kv_cache_budget_ui_value INTEGER` — UI-gewählter Wert
- NEU: `kv_cache_budget_ui_min INTEGER` — UI-Slider-Untergrenze
- NEU: `kv_cache_dtype_ui_value TEXT` — UI-gewählter Wert (gegen `kv_cache_dtype_allowed` validiert)
- NEU: `max_context_ui_value INTEGER` — UI-gewählter Wert
- NEU: `max_context_ui_min INTEGER` — UI-Slider-Untergrenze
- NEU: `worker_context_ui_value INTEGER` — UI-gewählter Wert (gegen `worker_context_limit` als Cap validiert)
- bestehend bleibt unverändert: `kv_cache_dtype_allowed` ist authoritative Allowed-Liste, gefüllt vom Assessment Center, UI rendert + validiert dagegen — DB ist Single-Source-of-Truth, NICHT der Spark Agent live

**Owner-Trennung im Klartext:**

| State | Owner-Domain | DB | Repository (Schreib-Surface) | Schutzmechanismus gegen Fremd-Zugriff |
|---|---|---|---|---|
| Trust-Flags (read/write/governance) | MK Governance | `governance.db.clients` | `GovernanceTooling` (bestehend) | Import-Guard-Test (`Gepetto/EC/router/**` darf nicht importieren) |
| Workspace-Root pro Client | MK Governance | `governance.db.clients` | `GovernanceTooling.set_workspace_root` (NEU in AP-1) | Import-Guard-Test (gleicher wie oben) |
| Profile-Definition (LLM-Parameter, Bounds, UI-Values) | EC Registry | `registry.db.runtime_instances` | `RuntimeInstanceStore` (bestehend, erweitert) | Klassen-Surface (keine Lifecycle-Methoden) |
| Runtime-Lifecycle pro Profile | EC Registry | `registry.db.runtime_instances` | `RuntimeLifecycleStore` (NEU in AP-2) | Eigene Klasse plus Import-Guard-Test (`Gepetto/MK/**` darf `RuntimeLifecycleStore` nicht importieren) |

### 2.3 DTO-Schichten

Pro UI-konsumierendem Service ein `dtos/ui/`-Paket. Pydantic, contract-stable.

- **S1 Access:** `GovernanceClientDTO`, `WorkspaceRootChangePreviewDTO`, `PendingRequestDTO`, `ActiveSessionDTO`
- **S2 Router:** `RuntimeProfileDTO`, `ClientRuntimeStatusDTO` (komponiert aus per-Profile Lifecycle-Daten + read-only Trust-Anteilen — siehe Feldliste in AP-4 und Klartext in §2.5), `RuntimeStatusUiDTO` (Mediator für `/heavy/status`)
- **M²:** ggf. `OpsBundleDTO` falls Phase-4.3.F-Befund das fordert

**UI-Rendering-Metadaten (v0.8.4 Option D):** Für jeden numerischen UI-Parameter (`kv_cache_budget`, `max_context`, `worker_context`) liefert `RuntimeProfileDTO` `value`, `min`, `max` und `step`. **DB persistiert nur** `value`, `min`, `max` (siehe §2.2). **`step` kommt aus serverseitiger Konstante** `Gepetto/EC/router/ui_param_schema.py` (NEU in AP-4) — das ist UI-Rendering-Konvention, keine Profile-Eigenschaft. Begründung: Heute liefert der Spark Agent `step` global mit Default `0.05`; pro-Profile-Variation existiert de facto nicht. DB-Spalte wäre Overkill, UI-Hardcode wäre Drift-Anfälligkeit. S2-DTO als Single-Source-of-Truth für UI-Vertrag ist der saubere Schnitt: DB für persistente Wahrheit, DTO für UI-Vertrag, UI als reiner Renderer. Falls profilabhängige Steps in Zukunft nötig werden: eigenes BL plus DB-Spalte.

### 2.4 Endpoint-Surface

Alle neuen Write-Endpoints folgen zwei Querschnittsregeln:
1. **Idempotent:** PUT/POST mit identischem Payload erzeugt keine Side-Effects (keine Sessions löschen, keine Status-Schreibung, keine Lifecycle-Reaktion).
2. **Correlation-ID-fähig:** akzeptieren und propagieren `X-Correlation-Id`.

**Neu in S1:**
- `PUT /ops/clients/{slot_id}/workspace_root` (JSON-Body `{"workspace_root": "..."}`) — per-Client setzen
- `POST /ops/clients/{slot_id}/workspace_root/preview` (JSON-Body `{"workspace_root": "..."}`) — Change-Preview, gleicher Field-Name. Begründung POST statt GET: Windows-Pfade in URL-Parametern sind schmerzhaft (Backslash + Doppelpunkt + Encoding); JSON-Body ist sauberer und derselbe Vertrag wie Set

**Geändert in S1:**
- `GET /ops/clients` — typisiert via `GovernanceClientDTO`
- `check_access` Step 0: prüft gegen `client.workspace_root`

**Retired in S1:**
- `POST /ops/workspace/set` — globaler Endpoint fällt weg (AP-11d)

**Neu in S2:**
- `GET /router/api/clients/{slot_id}/status` — typisiert via `ClientRuntimeStatusDTO`
- `PUT /router/api/profiles/{profile_id}` — UI-Value-Updates für KV-Cache (Value+Min), Max-Context (Value+Min), DType (Value), Worker-Context (Value)
- `GET /router/api/profiles` — typisiert via `RuntimeProfileDTO`

**Geändert in S2:**
- `GET /router/api/heavy/status` — Mediator-DTO statt Pydantic-internal-Leakage

### 2.5 Workflow-Regeln

- **Workspace-Root-Wechsel:** invalidiert nur Sessions des betroffenen Clients (heute global). **Plus (v0.8.3-Patch Gemini-Pass-1 #4):** Pending-Write-Requests in `pending_queue.jsonl`, die diesem Client zugeordnet und noch nicht ausgeführt sind, werden ebenfalls invalidiert (status → `rejected_workspace_change`, Payload aus `pending_payloads/` gelöscht). Bereits laufende `WriteExecutor`-Operationen werden nicht hart abgebrochen — sie schließen ihren atomaren File-Write ab; folge-Operations greifen dann auf den neuen Root, da `check_access` Schritt 0 die DB-Boundary jeweils frisch liest. Dieses Window ist kurz (einzelner File-Write), und ein hartes Abbrechen wäre mit einer Race-Condition gegen Filesystem-Operationen verbunden, die keine zusätzliche Sicherheit gegen den Vor-Wechsel-autorisierten Write bietet.
- **Change-Preview:** liefert betroffene Session-IDs **plus betroffene Pending-Request-IDs** vor Commit (heute pauschaler Warntext).
- **MCP-Config-Authority:** DB ist autoritativ. `claude_desktop_config.json` ist Bootstrap-Hint, keine Truth.
- **Ops-Authz Single-Source:** nur `MKStore.governance_authorized`. YAML-Mirror entfällt.
- **DType Allowed-Liste Authority:** `runtime_instances.kv_cache_dtype_allowed` (befüllt vom Assessment Center) ist autoritativ. UI rendert daraus, Spark Agent liefert keine konkurrierende Liste.
- **Active-Runtime-Lifecycle-Writer:** S2 Single-Writer via Repository-Methode `runtime_lifecycle_store.update_runtime_lifecycle(runtime_profile_id, status, since)`. Schreibt auf `runtime_instances` (EC Registry), nicht auf `clients`.
- **Repository-Surface-Disziplin (zweistufig in v0.8.2):**
  - **MK Governance (Trust + Boundary):** Schreibzugriff bleibt in der bestehenden `GovernanceTooling` (`Gepetto/MK/governance/tooling.py`). Konsumiert von S1/Ops-Endpoints (heute schon für `set_approval` etc.). AP-1 ergänzt eine Methode `set_workspace_root`. Schutz gegen falsche Konsumenten erfolgt **nicht** über Klassen-Trennung, sondern über **Import-Guard-Test:** `Gepetto/EC/router/**` darf `GovernanceTooling` nicht importieren. S2 ist nicht der Akteur, der Trust/Boundary schreibt — Workspace-Root wird über S1/Ops gesetzt, nicht über den Runtime-Router.
  - **EC Registry (Profile + Lifecycle):** Mechanische Klassen-Trennung wie geplant. `RuntimeInstanceStore` (bestehend, erweitert in AP-2) für Profile-Definition; **NEU `RuntimeLifecycleStore`** (in `Gepetto/EC/registry/runtime_lifecycle_store.py`) für Lifecycle-Spalten. Konsumiert von S2. Import-Guard-Test stellt sicher, dass `Gepetto/MK/**` `RuntimeLifecycleStore` nicht importiert (Cross-DB-Disziplin) und dass `Gepetto/EC/file_service/**` `RuntimeLifecycleStore` nicht importiert (S1 hat dort nichts zu suchen).
  - **Begründung der zweistufigen Strategie:** EC Registry hat in BL-051 einen konkreten neuen Konsumenten (S2 als Lifecycle-Writer) — eine eigene Klasse zu konzipieren ist dort thematisch begründet. MK Governance hat keinen neuen Konsumenten — `GovernanceTooling` wird heute schon von S1 produktiv genutzt; eine zusätzliche Wrapper-Klasse für nur `set_workspace_root` wäre entweder inkonsistent (Inseln in der Schreibfläche) oder Auftakt zu einem 6–8h-Refactor ohne Anlass. Der Import-Guard liefert im Solo-Operator-Kontext gleichwertige Sicherheit ohne diese Mehrkosten. Vollständige `GovernanceTooling`-Aufteilung wird als Catch-Up-Item BL-05V erfasst, aktivierbar wenn mehrere MK-Schreibflächen real auftauchen.
- **Single-Active-Invariante (UI-state-machine):** „Ein Profil pro Client gleichzeitig aktiv“ ist heute eine UI-Disziplin: der Start-Button für Profile eines Clients ist deaktiviert, solange ein anderes Profil dieses Clients `RUNNING` ist. Backend (S2) kennt **kein** Enforcement dieser Invariante — es schreibt jeden Lifecycle-Wert, den die UI anfordert. Begründung: zukunftsfähig für Multi-LLM-pro-Device (sehr leistungsstarke Hardware kann mehrere Modelle parallel laden); Lockerung später per UI-Anpassung ohne Schema-Migration. **Klartext (ChatGPT-Pass-3):** Non-UI-Caller (curl, Tests, alter Endpoint, automatischer Runner) können mehrere Profile parallel starten — das ist akzeptiert. Operative Sicherheit (genug VRAM/RAM, kein Port-Konflikt) wird zur Runtime-Capacity-Check delegiert: wenn die Hardware das nicht kann, schlägt der zweite Container-Start sauber fehl, und S2 setzt `runtime_status='ERROR'`. Kein 409-Soft-Guard im Backend. **Klartext zu Port-Kollision (v0.8.3-Patch Gemini-Pass-1 #2):** `runtime_instances.port` ist pro Profile eindeutig konfiguriert (eine Spalte, ein Wert pro Row). Zwei verschiedene Profile haben zwei verschiedene Ports — ein paralleler Start zweier Profile desselben Clients führt nicht zu Port-Konflikt. Konfiguriert ein Operator zwei Profile mit gleichem Port (Konfigurationsfehler), schlägt der zweite Container-Bind fehl mit `address already in use`, und S2 setzt `runtime_status='ERROR'` — sichtbarer Fehler statt stille Korruption.
- **DTO-Komposition (ChatGPT-Pass-3):** `ClientRuntimeStatusDTO` darf read-only Client-Metadaten enthalten, die die UI für Anzeige/Gating braucht (`client_id`, `display_name`). Es darf **keine** Governance-Decisions evaluieren (kein `can_start_runtime`, kein `worker_authorized`). Authorization-Decisions bleiben auf S1/M²/MK-eigenen Pfaden. Konkrete Feldliste in AP-4.
- **Stale-State-Cleanup beim Start:** S2 prüft beim Bootstrap alle `runtime_instances.runtime_status`-Werte. Inkonsistente Reste mit `LOADING`/`RUNNING` ohne lebenden Container nach Crash werden auf `OFF` gesetzt. Audit-Event-Spec folgt mit Epoptis-Konzept (`NEEDS-EPOPTIS-CONTRACT`).
- **Idempotenz-Garantie:** alle neuen Write-Endpoints idempotent (siehe §2.4 Querschnittsregel 1).

### 2.6 Phasen-Schnitt (Implementation Order)

Drei Phasen. Reihenfolge: erst nicht-disruptiv, dann disruptiv, dann Wiederherstellung. **Kein Übergangscode** — wo zwei Pfade kurz parallel existieren würden, ist Downtime akzeptiert.

- **Phase 1 — Schema additiv (AP-1, AP-2):** Migrations und Dataclasses, NULL-tolerant, keine Konsumenten. Produktivsystem unbeeinflusst.
- **Phase 2 — Umbau (AP-3 bis AP-11d, mit AP-10.5 deferred zwischen AP-10 und AP-11a):** DTO-Scaffold zuerst, dann Authz-Cleanup, dann Backend, dann UI (AP-8/9/10), dann UI-Konsistenzangleichung (AP-10.5), dann Retire (in vier Sub-APs gesplittet). System ist während AP-3 bis AP-11d teilweise nicht-funktional. Working-State-Tags `bl051-pre-AP-N` zwischen jedem AP als Rollback-Punkte.
- **Phase 3 — Wiederherstellung (AP-12 bis AP-14):** Process-Doc v2.0, Live-Smoke, Closure.

### 2.7 Konzeptionelle Schwächen (R2)

Strukturelle Schwächen der geplanten Endlösung — nicht Implementations-Risiken (siehe §6). Triangle hat zu mehreren Schwächen Stellung genommen; Resolutions sind eingearbeitet.

**S1 — Drei-Achsen-Modell ist YAGNI-getrieben, ohne Beweis dass YAGNI hält.**
Wir entfernen Pfad-Sensitivität, weil heute kein Use Case existiert. Falls in 12-24 Monaten ein Compliance-Anforderung auftaucht, muss die Achse wieder eingeführt werden.
**Mitigation:** Wiedereinführung wäre billig (additive Spalte `clients.path_role`, neue Tabelle `path_roles`, Predicate-Hook in `check_access` zwischen Step 0 und Step 1). Akzeptiert.

**S2 — S2 als Single-Writer für `active_runtime_status` ist ein Verfügbarkeits-Kopplungspunkt.**
Wenn S2 ausfällt, schreibt niemand mehr.
**Mitigation:** S2 ist ohnehin der Owner des Runtime-Lifecycles — sein Ausfall stoppt sowieso jede produktive Runtime-Operation. Single-Writer-Design macht keine neue kritische Abhängigkeit. Akzeptiert. Plus Stale-State-Cleanup beim Start (§2.5) deckt Crash-Recovery.

**S3 — Per-Client-Workspace-Root multipliziert die Konfigurationsfläche.**
Heute: 1 globaler Wert. Nach BL-051: bis zu 7 Werte (für 7 Slots). Operator-Fehler-Wahrscheinlichkeit steigt theoretisch.
**Mitigation:** AP-1 Migration `003` pre-füllt alle besetzten Slots mit dem aktuellen globalen Wert. AP-1 dokumentiert dabei eine **Security-Delta-Matrix** (siehe §3 IST-Differenz und AP-1), die zeigt, welche Schreibrechte sich pro Client ändern. UI-Change-Preview-Modal vor Commit. Operator hat volle Bewegungsfreiheit über Workspace-Roots — bewusste Entscheidung gegen technische Maximalleitplanken (kein „Safety Ceiling"), weil das Operator-Flexibilität für legitime Multi-Drive-Szenarien einschränken würde.

**Operator Responsibility Note (ChatGPT-Pass-3):** Ein governance-authorized Operator kann jeden Filesystem-Root zuweisen, der vom Prozess erreichbar ist (`C:\`, `/`, Netzlaufwerke, Benutzerprofile). Das ist beabsichtigt. Die Sicherheits-Boundary ist der zugewiesene per-Client-Root selbst, nicht eine globale Obergrenze. Verantwortung liegt beim Operator. Falls in Zukunft Multi-User-/Compliance-Kontext relevant wird, kommt ein eigenes Multi-User-Konzept mit kompletter Schwachstellen-Analyse — nicht punktuelle Vorausschau.

**S4 — Pending-Storage in JSONL bleibt unangetastet, obwohl IST §3.3 zeigt dass Sessions in SQLite, Pending-Writes in JSONL leben.**
**Triangle-Resolution (3:0 KONVERGENT):** OUT — separates Backlog-Item nach BL-051-Closure. Inkonsistenz ist real, aber orthogonal zum Governance/UI-Rebuild. Catch-Up-Liste enthält das Item.

**S5 — MCP-Config G6 als kulturelle Verbindlichkeit.**
**Mitigation:** S1 Step 0 erzwingt DB-Wahrheit; MCP-Config-Drift wird vom System ignoriert. Akzeptiert.

**S6 — DTO-Layer-Disziplin ist Konvention, kein Type-Check.**
**Triangle-Resolution (Mehrheit Catch-Up):** OUT — separates Backlog-Item nach BL-051-Closure. Pre-commit-Hook erfordert team-weite Pre-commit-Adoption (eigenes Setup-Thema). Catch-Up-Liste enthält das Item.

---

## 3. IST-Differenz

**Faktenbasis:** `workspace/BL-051_IST_Analysis.md` v1.1. Vollständige Drei-Quellen-Inventur (UI-Layer §2, DB-Schema §3 mit Live-Verifikation §3.6, Legacy Files §4) plus Cross-Reference §5 plus IST→AP-Zuordnung §8.

**Vollständigkeits-Check (mitlaufend):** Die Zuordnung jedes IST-Befundes zu einem Arbeitspaket lebt in `BL-051_IST_Analysis.md` §8. Wird mit v0.6 aktualisiert (Lifecycle-Owner-Wechsel: `clients.active_runtime_*` → `runtime_instances.runtime_status*`; Repository umbenannt `ClientRuntimeStateStore` → `RuntimeLifecycleStore` und in EC Registry verschoben).

**Plan-vs-IST-Differenz (Konflikt-Liste):**

| Differenz | IST-Sektion | Plan-Antwort | AP |
|---|---|---|---|
| Workspace-Root global (YAML+ENV+MCP-Drift) | §3.5 A, §5.2 K1 | per-Client DB-Spalte; DB authoritativ (kein Safety Ceiling — Operator-Entscheidung 2026-05-01) | AP-1, AP-6, AP-11d |
| Ops-Authz Doppel-Layer (DB + YAML) | §5.2 K2, K3 | YAML-Mirror retired | AP-5 |
| `policy_role` + PolicyEngine + zones.yaml | §5.5 | komplette Achse retired in vier Sub-APs | AP-11a, 11b, 11c |
| `clients.active_runtime_status/since/profile_id` fehlen | §3.5 A | Lifecycle-Spalten in `runtime_instances` (`runtime_status` Werteliste-Erweiterung + `runtime_status_since`); S2 Single-Writer via `RuntimeLifecycleStore` — nicht in `clients` (Operator-Korrektur 2026-05-01: Lifecycle ist je-Profil, zukunftsfähig für Multi-LLM-pro-Device) | AP-2, AP-7 |
| `clients.active_profile_id` 7/7 NULL, semantisch unklar | §3.6.1 | bleibt unangetastet (Operator-Binding-Spalte, andere Bedeutung als Lifecycle); Klärung in BL-05W Catch-Up | — |
| KV-Cache/DType/Max-Context/Worker-Context UI-volatil | §2.A, §5.1 P-3..P-6 | DB-persistent per Profile mit Value+Min, Bounds bestehend | AP-2, AP-7, AP-8 |
| `runtime_instances.fc_parser` 22/22 NULL, kein produktiver Reader | §3.6.2, §3.5 C | OUT — Catch-Up. (Verifiziert: kein Reader in S5/M²/UI; `worker_capable` Bool ist der echte Worker-Marker) | — |
| Sechs orphane Ollama-Rows in `runtime_instances` | §3.6.3, §3.5 C | DELETE in AP-11c — Ollama läuft live über Agent-Liste, DB-Rows nie konsumiert | AP-11c |
| `getClientType()` UI-Map liefert `'unknown'` für DB-Slots (G1) | §2.1.B | UI konsumiert `display_name` aus DTO | AP-10 |
| Alle 7 Slots ungefiltert gerendert (G2) | §2.1.B | UI filtert via `is_bound` (derived: `display_name IS NOT NULL`) | AP-10 |
| Gebundene System/Platzhalter-Slots im Operator-UI sichtbar (G3) | (Pre-AP-10.5c-Smoke 2026-05-05) | UI filtert zusätzlich via `visible_in_ui` (DB-Spalte seit Migration 001); orthogonal zu `is_bound` | AP-10.5b |
| Workspace-Root-Wechsel invalidiert ALLE Sessions (G5) | §2.5 | per-Client invalidation | AP-6 |
| MCP `claude_desktop_config.json` als parallele Quelle (G6) | §4.4, §5.2 K1 | dokumentiert als Bootstrap-Hint; DB erzwingt Wahrheit | AP-6 |
| Drei Storages für Sessions/Pending (zwei SQLite + JSONL) | §3.3 | unverändert; OUT für JSONL-Migration → Catch-Up-Backlog | — |
| Schreibrechte-Delta bei Workspace-Root-Pre-fill (Triangle Blocker 2) | (NEW Triangle-Befund) | Security-Delta-Matrix als AP-1-Output | AP-1 |
| Endpoint-Idempotenz nicht systematisch | (NEW Triangle-Befund) | Querschnittsregel in §2.4 + AP-Verification | AP-6, AP-7 |
| Correlation-ID-Propagation in neuen Endpoints | (NEW Triangle-Befund) | Querschnittsregel in §2.4 | AP-6, AP-7 |
| Stale `runtime_instances.runtime_status` nach S2-Crash | (NEW Triangle-Befund Gemini) | S2-Bootstrap-Cleanup auf EC Registry (§2.5) | AP-7 |

---

## 4. Arbeitspakete

### AP-0 — Feature Branch

**Action:** Open `feature/bl-051-governance-workspace-runtime` from `master` HEAD.

**Verification:** `git status` → clean, on new branch.

---

### AP-1 — Phase 1: MK Governance Schema additiv + Security-Delta

**Decision points implemented in this AP:** Q9 (Bootstrap pre-fill für besetzte Slots), Triangle Blocker 2 (Security-Delta-Matrix), Repository-Surface-Schutz für MK via Import-Guard (v0.8.2-Patch — `GovernanceTooling` erweitert statt neue Klasse).

**Scope-Korrektur 2026-05-01 (Operator-Plausibilitäts-Lauf):** Lifecycle-Spalten (`active_runtime_*`) wandern aus diesem AP heraus nach AP-2 (in `runtime_instances`). AP-1 fokussiert auf Workspace-Boundary + Trust-Repository-Surface in MK. Kein Lifecycle-State in `governance.db.clients`.

**What changes:**

- New migration `Gepetto/MK/governance/migrations/003_bl051_add_workspace_root.sql`:
  - **Schema-only:** `ALTER TABLE clients ADD COLUMN workspace_root TEXT NULL`
  - **Kein** Pre-fill in der Migration (SQL kann keine YAML lesen — v0.8.1 ChatGPT-Pass-4 Bug-Fix). Reservierte und besetzte Slots starten nach Migration mit `workspace_root = NULL`.
- New Python Pre-fill-Step `Gepetto/MK/governance/bootstrap.py::pre_fill_workspace_root_bl051(yaml_path, tooling, *, actor, dry_run: bool = True)`:
  - **Signatur:** `dry_run: bool = True` als Default — versehentliche Aufrufe ohne Argument mutieren nicht (v0.8.3-Patch ChatGPT-Pass-6 #5).
  - Wird nach der Migration ausgeführt via Operator-CLI-Subcommand (siehe CLI-Erweiterung unten). **Nicht** Teil eines automatischen Bootstrap-Pfads.
  - Liest `service.yaml.workspace.root` via existierendem Config-Loader.
  - Berechnet das Update-Plan: `SELECT client_id, display_name FROM clients WHERE display_name IS NOT NULL AND workspace_root IS NULL`.
  - Bei `dry_run=True`: gibt Plan zurück, kein DB-Schreiben.
  - Bei `dry_run=False`: führt aus via `tooling.set_workspace_root(slot, yaml_root, actor=actor)` pro Plan-Eintrag.
  - Loggt: `[pre-fill] dry_run=<bool>: 4 bound slots {would be|were} updated with workspace_root=<value>`.
  - **Reservierte Slots (3) bleiben NULL** — Boundary erst aktiviert wenn der Slot besetzt wird (durch separaten Operator-Schritt).
- **`workspace_root`-Semantik (v0.8.3-Patch ChatGPT-Pass-6 #4):** `workspace_root IS NULL` bedeutet **keine aktive Workspace-Boundary**. `check_access` Schritt 0 (später in AP-6) lehnt jeden Zugriff für Slots mit NULL-Boundary ab (`reason="no workspace assigned for client"`). Ein NULL-Wert ist nicht „unbeschränkter Zugriff“, sondern „Client nicht produktionsbereit“ — das ist die sichere Default-Lesart, die Reserved-Slot-Semantik abbildet.
- New CLI-Subcommands (v0.8.3-Patch ChatGPT-Pass-6 #2):
  - `python -m Gepetto.MK.governance.cli inspect-schema [--table NAME]` — dumps `PRAGMA table_info(<table>)` als Tabelle (Spalte | Typ | NOT NULL | Default | PK). Default-Table `clients`. Keine Diagnose-Logik darüber hinaus. AP-11c verwendet denselben Subcommand zur Schema-Verifikation.
  - `python -m Gepetto.MK.governance.cli pre-fill-workspace-root-bl051 [--service-yaml PATH] [--apply] [--actor NAME]` — Default `--service-yaml` resolved auf `Gepetto/EC/file_service/config/service.yaml`. Default ist Dry-Run (kein `--apply`-Flag). `--apply` plus `--actor` nötig für realen Schreibvorgang. Delegiert an `bootstrap.pre_fill_workspace_root_bl051(dry_run=not apply)`.
- Edit `Gepetto/MK/governance/models.py`:
  - `Client` dataclass gains `workspace_root: Optional[str]`
- Edit `Gepetto/MK/governance/store.py`:
  - SELECT lists, mappers updated für `workspace_root`
- Edit `Gepetto/MK/governance/tooling.py`:
  - **NEU:** Methode `set_workspace_root(slot, root, *, actor)` nach Muster `set_display_name`. Validiert Slot, lehnt leere/whitespace-only Strings ab (`None` als bewusster Clear erlaubt), schreibt `workspace_root`, `updated_at`, `updated_by` in einem UPDATE. Idempotent (gleicher Wert → kein Effekt durch sqlite3-Semantik). **v0.8.2-Patch:** keine neue `ClientGovernanceStore`-Klasse; Schreibmethode lebt zusammen mit den bestehenden Trust-Schreibern in `GovernanceTooling`. Schutz gegen falsche Konsumenten über Import-Guard-Test (siehe Tests unten).
- Hinweis Catch-Up: bestehende Spalte `active_profile_id` (heute 7/7 NULL, Operator-Binding via CLI) bleibt unverändert. Sie hat eine andere Bedeutung als die neuen Lifecycle-Spalten in `runtime_instances` und wird in BL-051 nicht angetastet. Klärung in eigenem Catch-Up-BL (BL-05W).
- New tests in `Gepetto/MK/governance/tests/`:
  - Migration idempotent
  - `set_workspace_root`-Verhalten: Slot-Validierung, leere/whitespace Strings ablehnen, `None` als Clear erlaubt, `updated_at`/`updated_by` korrekt gestempelt, Roundtrip mit Read via `MKStore`.
  - **Import-Guard-Test (v0.8.2):** prüft, dass `Gepetto/EC/router/**` keinen Import von `GovernanceTooling` enthält (statisches AST-Scanning auf Import-Statements). S1/Ops-Endpoints dürfen weiter importieren — der Guard ist Akteur-spezifisch. Der entsprechende Guard für `RuntimeLifecycleStore` lebt in AP-2.
- Schema-Drift-Check (DeepSeek R7): vor Migration `PRAGMA table_info(clients)` dump, Abgleich mit erwartetem Schema. Bei Diskrepanz Migration verweigert.

**Cleanup mit erledigt:** keine — additive AP, kein Cleanup-Anlass.

**AP-1 Output: Security-Delta-Matrix.**

Vor Commit dokumentiert AP-1 in einem Commit-Begleit-Dokument oder Migration-Kommentar:

| Client | Vorher Reads erlaubt | Vorher Writes erlaubt | Nachher Root | Nachher auto-approvals | Delta |
|---|---|---|---|---|---|
| internal_0 | global root | global root | (pre-fill) | unchanged | none |
| internal_2 | global root | global root | (pre-fill) | unchanged | none |
| external_1 | global root | global root | (pre-fill) | read=1, write=1, allow_full_file=1 | none |
| ... weitere besetzte Slots | | | | | |

Falls ein Delta `write erweitert` zeigt, AP-1 stoppt und Operator entscheidet: pre-fill enger setzen oder akzeptieren.

**Verification:**
```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests -v
# Schema-Drift-Check (v0.8.3-Patch: real existierender CLI-Subcommand)
.\Gepetto\venv\Scripts\python.exe -m Gepetto.MK.governance.cli inspect-schema
# Pre-fill dry-run (zeigt Plan, mutiert nicht)
.\Gepetto\venv\Scripts\python.exe -m Gepetto.MK.governance.cli pre-fill-workspace-root-bl051
```

**Commit:** `feat(governance): BL-051 AP-1 — add per-client workspace_root + GovernanceTooling.set_workspace_root + Import-Guard + Security-Delta-Matrix`

**State after AP:** Stable. New `workspace_root` column exists. `GovernanceTooling.set_workspace_root` als Schreibmethode in MK; S2 mechanisch ferngehalten via Import-Guard-Test. No consumers. System unchanged behaviorally. Security-Delta-Matrix dokumentiert.

---

### AP-2 — Phase 1: EC Registry Schema additiv + RuntimeLifecycleStore

**Decision points implemented:** Q3 (neue `_ui_value`-Spalten + `_min`-Spalten zusätzlich), Q5 (DB als deklarierte Allowed-Liste authoritativ — Bestätigung dass `kv_cache_dtype_allowed` bleibt), Q6 (Worker-Context-Trennung Limit als Cap, UI-Value separat), Operator-Korrektur 2026-05-01 (Lifecycle je-Profile in `runtime_instances`).

**Scope-Erweiterung 2026-05-01:** Dieser AP nimmt die Lifecycle-Spalten und das zweite Repository (`RuntimeLifecycleStore`) auf, die in v0.5 noch in AP-1 / `governance.db` lagen.

**Canonical Lifecycle-State Mapping (ChatGPT-Pass-3, v0.7):**

Heutige Werte in `runtime_instances.runtime_status` (IST §3.6.2): `idle` (21x), `loading` (1x). v0.6/v0.7 führt uppercase Lifecycle-Werte ein. Die Migration definiert **harte** Werte-Mapping-Regeln:

| Heutiger Wert | Canonical nach Migration | Bedeutung |
|---|---|---|
| `idle` | `OFF` | Profile gestartet werden könnte, läuft aber nicht |
| `loading` | `LOADING` | Container im Hochfahren |
| (kein heutiger Wert) | `RUNNING` | Container läuft, ready |
| (kein heutiger Wert) | `ERROR` | Letzter Lifecycle-Versuch fehlgeschlagen |
| NULL | `OFF` | Default für neu-eingefügte Rows ohne expliziten State |

**Migration 007 enthält:**
- `UPDATE runtime_instances SET runtime_status='OFF' WHERE runtime_status='idle' OR runtime_status IS NULL`
- `UPDATE runtime_instances SET runtime_status='LOADING' WHERE runtime_status='loading'`
- SQL-Kommentar: nach dieser Migration ist die Werteliste **abgeschlossen** auf `{OFF, LOADING, RUNNING, ERROR}`. Lowercase-Werte sind verboten.

**Validation in Tests:**
- Nach Migration: kein lowercase `runtime_status` in `runtime_instances` (`SELECT COUNT(*) WHERE runtime_status IN ('idle','loading','running','error') == 0`)
- `RuntimeLifecycleStore.update_runtime_lifecycle` akzeptiert nur canonical uppercase Werte (Pydantic-Enum oder Literal-Type-Hint)
- DTO `RuntimeProfileDTO.runtime_status` ist Enum, kein Free-Text
- UI verzweigt nur auf canonical Werte (kein `if status === 'idle'`-Code)

**What changes:**

- New migration `Gepetto/EC/registry/migrations/007_bl051_runtime_ui_values_and_lifecycle.sql`:
  - Adds `kv_cache_budget_ui_value INTEGER NULL`, `kv_cache_budget_ui_min INTEGER NULL`
  - Adds `kv_cache_dtype_ui_value TEXT NULL`
  - Adds `max_context_ui_value INTEGER NULL`, `max_context_ui_min INTEGER NULL`
  - Adds `worker_context_ui_value INTEGER NULL`
  - Adds `runtime_status_since TEXT NULL` — Timestamp der letzten Lifecycle-Transition
  - **Hinweis Spalte `runtime_status`:** existiert bereits (heute Setup-Status). Migration erweitert die Werteliste um Lifecycle-Werte (`OFF`, `LOADING`, `RUNNING`, `ERROR`) und dokumentiert den kompatiblen Wertebereich in einem SQL-Kommentar. Keine ALTER COLUMN nötig (TEXT bleibt TEXT).
  - Comments in SQL: `worker_context_limit` ist authoritativer Cap, `worker_context_ui_value` ist UI-gewählter Wert ≤ Cap
- Edit `Gepetto/EC/registry/models.py`:
  - `RuntimeInstance` dataclass gains new Optional fields (UI-Values, UI-Mins, `runtime_status_since`)
  - Code-Kommentar bei `fc_parser`: `# NOTE: fc_parser currently not backfilled, all rows NULL. Required before production worker-FC use. See Catch-Up backlog.`
- Edit `Gepetto/EC/registry/store.py`:
  - SELECT lists, mapper updated
  - **Repository-Surface-Disziplin (mechanisch) Teil 2:**
    - `RuntimeInstanceStore` (bestehend, erweitert) für Profile-Definition: `update_runtime_ui_values(profile_id, ...)` — S2 ruft das via PUT-Endpoint. Bounds-Spalten (`*_max_technical`, `*_ui_max`) und `kv_cache_dtype_allowed` werden vom Assessment Center geschrieben (nicht S2) via separater Methode `update_runtime_bounds(...)`.
    - **NEU `RuntimeLifecycleStore`** (in `Gepetto/EC/registry/runtime_lifecycle_store.py`) — verantwortlich nur für Lifecycle-Spalten (`runtime_status`, `runtime_status_since`). Methoden: `update_runtime_lifecycle(runtime_profile_id, status, since)`, `mark_runtime_off(runtime_profile_id)`, `read_lifecycle_for_client(client_id)` (Read-Helper für S2 Stale-Cleanup und DTO-Komposition). **Keine** UI-Value-Methoden, **keine** Bounds-Methoden, **keine** Trust-Methoden.
- New tests in `Gepetto/EC/registry/tests/`:
  - Migration idempotency
  - `kv_cache_dtype_ui_value` darf nur Werte aus `kv_cache_dtype_allowed`-JSON enthalten (Validation in tooling.py wird erweitert)
  - `worker_context_ui_value ≤ worker_context_limit` (Validation)
  - Repository-Surface: `update_runtime_ui_values` darf `kv_cache_dtype_allowed` nicht ändern (Schema-Test)
  - **Import-Guard-Test (Teil 2):** prüft, dass `Gepetto/EC/file_service/**` keinen Import von `RuntimeLifecycleStore` enthält (S1 hat dort nichts zu suchen). Plus prüft, dass `Gepetto/MK/**` keinen Import von `RuntimeLifecycleStore` enthält (Cross-DB-Disziplin). Verstoß = Test rot.
  - **Methoden-Kapselung-Test (Teil 2):** `RuntimeLifecycleStore` exposiert keine UI-Value-, Bounds- oder Trust-Methode (Reflexion).
  - Lifecycle-State-Roundtrip: `update_runtime_lifecycle` schreibt `runtime_status` und `runtime_status_since` atomar.

**Cleanup mit erledigt:** Code-Kommentar bei `fc_parser` als Catch-Up-Hinweis.

**Schema-Drift-Check:** wie AP-1 (`PRAGMA table_info(runtime_instances)`).

**Count-Check vor Migration (ChatGPT-Pass-4, v0.8.1):** Vor Migration-Ausführung wird der aktuelle Status-Verteilung gegen die IST-Snapshot-Erwartung verglichen:

```sql
-- Pre-Migration:
SELECT runtime_status, COUNT(*) FROM runtime_instances GROUP BY runtime_status;
```

Erwartete Verteilung laut IST-Snapshot (2026-04-30):

| Status | Count |
|---|---|
| `idle` | 21 |
| `loading` | 1 |
| (sonstige) | 0 |

Wenn die tatsächliche Verteilung von der erwarteten abweicht (z.B. wenn `pending` oder ein anderer Wert auftaucht): **Migration stoppt nicht automatisch**, aber Operator muss explizit bestätigen, dass das Mapping (`idle→OFF`, `loading→LOADING`, NULL→OFF) auch für unerwartete Werte gilt oder ob ein zusätzliches Mapping erforderlich ist. Begründung: IST-Snapshot ist Momentaufnahme; zwischen Snapshot und Migration können Tage liegen. Blindes Drueberfahren würde unerwartete Werte verlieren.

**Post-Migration Count-Check:**

```sql
-- Post-Migration:
SELECT runtime_status, COUNT(*) FROM runtime_instances GROUP BY runtime_status;
```

Erwartete Verteilung nach Mapping:

| Status | Count |
|---|---|
| `OFF` | 21 |
| `LOADING` | 1 |
| `RUNNING` | 0 |
| `ERROR` | 0 |
| (lowercase Werte) | 0 (sonst Test-Failure) |

**Verification:**
```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\EC\registry -v
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.cli inspect
```

**Commit:** `feat(registry): BL-051 AP-2 — add UI-values, lifecycle columns, RuntimeLifecycleStore + import-guard tests`

**State after AP:** Stable. Phase 1 complete.

**Working-State-Tag:** `bl051-pre-AP-3` after this commit.

---

### AP-3 — Sub 2.1: S1 DTO scaffold

**Decision points:** None — purely structural.

**What changes:**
- New `Gepetto/EC/file_service/dtos/__init__.py`, `dtos/ui/__init__.py`
- New `Gepetto/EC/file_service/dtos/ui/governance.py` — `GovernanceClientDTO` (carries `client_id`, `display_name`, `client_type`, `is_bound` (derived), `read_auto_approve`, `write_auto_approve`, `workspace_root`), `WorkspaceRootChangePreviewDTO` (carries `current_root`, `proposed_root`, `would_invalidate_active_session`, `affected_session_ids`)
- New `Gepetto/EC/file_service/dtos/ui/sessions.py` — `PendingRequestDTO`, `ActiveSessionDTO`
- New tests for each DTO — contract assertions (field presence, type stability)
- Plus: jeder DTO bekommt einen Beispiel-JSON-Response als Docstring oder eigene Beispiel-Datei (DeepSeek-Anmerkung 4): „naheliegende Shapes" reichen nicht, UI braucht verbindliche Vorlagen

**Cleanup mit erledigt:** none.

**Verification:**
```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\EC\file_service\dtos -v
```

**Commit:** `feat(s1): BL-051 AP-3 — UI DTO scaffold for governance and sessions`

**State after AP:** Stable. New code present, not yet consumed.

---

### AP-4 — Sub 2.1: S2 DTO scaffold

**Decision points:** None.

**What changes:**
- New `Gepetto/EC/router/dtos/__init__.py`, `dtos/ui/__init__.py`
- **NEU `Gepetto/EC/router/ui_param_schema.py` (v0.8.4 Option D):** Serverseitige UI-Rendering-Konstanten. Modul-Inhalt strikt minimal — `UI_PARAM_STEPS = {"kv_cache_budget": 0.05, "max_context": 1024, "worker_context": 1024}` plus Lookup-Helper. **Keine** Runtime-Resolution, **keine** DB-Reads, **keine** Spark-Agent-Calls — sonst wird das ein Mini-Resolver. Test in `Gepetto/EC/router/tests/test_ui_param_schema.py`: Werte stabil, Schlüssel matchen den Profile-Feldern (Reflexion gegen `RuntimeProfileDTO`).
- New `Gepetto/EC/router/dtos/ui/runtime.py` — `RuntimeProfileDTO` (carries profile-id, `client_id`, `kv_cache_budget_ui_value/min/max/step`, `kv_cache_dtype_ui_value/allowed`, `max_context_ui_value/min/max/step`, `worker_context_ui_value/limit/step`, `worker_capable`, `runtime_status`, `runtime_status_since`). **Step-Felder kommen aus `ui_param_schema.UI_PARAM_STEPS`**, nicht aus der DB. `ClientRuntimeStatusDTO` (Felder: `client_id`, `display_name` (read-only metadata aus MK), `active_profiles: List[ActiveProfileDTO]` mit Multi-Profile-Support — leer wenn nichts läuft, ein oder mehrere Einträge wenn Profile dieses Clients `RUNNING`/`LOADING`/`ERROR` sind. **Keine** Governance-Felder (`worker_authorized`, `can_start_runtime`, etc.) — die bleiben auf S1/M²-DTOs. ChatGPT-Pass-3-Klarstellung: DTO ist read-only-View für UI-Anzeige/Gating.), `ActiveProfileDTO` (Sub-DTO: `profile_id`, `runtime_status`, `runtime_status_since`), `RuntimeStatusUiDTO` (mediator)
- New tests (DTO + ui_param_schema)
- Beispiel-JSON-Responses pro DTO (zeigen `step`-Felder)

**Cleanup mit erledigt:** none.

**Verification:**
```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\EC\router\dtos -v
```

**Commit:** `feat(s2): BL-051 AP-4 — UI DTO scaffold for runtime profiles and client status`

**State after AP:** Stable. DTO scaffold complete. Phase-2-Sub-1 (DTO) abgeschlossen.

**Working-State-Tag:** `bl051-pre-AP-5` after this commit.

---

### AP-5 — Sub 2.2: Authz Cleanup (ex-BL-049)

**Decision points:** None — mechanical retirement. BacklogMaster-Anpassung erfolgt in der Pre-Persist-Phase 2026-05-01 (BacklogMaster v0.36.0 abgeschlossen, BL-049 als MERGED INTO BL-051 AP-5 dokumentiert).

**What changes:**
- Edit `Gepetto/EC/file_service/adapters/http_common.py` — remove `check_ops_visibility` helper
- Edit `Gepetto/M2/flow/http_endpoints_ops_pending.py` — drop visibility filter from list endpoint, drop visibility check from approve/reject (3 sites)
- Edit `Gepetto/M2/identity/http_endpoints_ops_sessions.py` — drop `approve_client_ids` checks (3 sites)
- Edit `Gepetto/M2/boundary/http_endpoints_ops_workspace.py` — drop `approve_client_ids` check (Endpoint retires in AP-11d)
- Edit `Gepetto/EC/file_service/config/service.yaml.example`, `service.yaml.template` — remove `http.ops.{approve,visible}_client_ids` blocks
- Rewrite `Gepetto/EC/file_service/tests/test_ops_authz.py` — 4 Tests rewritten als `governance_authorized`-only-Tests (YAML-Mirror-Tests gelöscht, nicht ersetzt)
- Edit `Gepetto/EC/file_service/tests/test_http_adapter.py` — fixture cleanup

**Cleanup mit erledigt:** YAML-Mirror-only-Tests gelöscht statt umgeschrieben. Disziplin: kein Doppeltest.

**Verification:**
```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\EC\file_service Gepetto\M2 -v
# Test count drops by ~4-6
```

**Commit:** `refactor(authz): BL-051 AP-5 — single-source ops authz via governance_authorized (ex-BL-049)`

**State after AP:** Stable.

**Working-State-Tag:** `bl051-pre-AP-6` after this commit.

---

### AP-6 — Sub 2.3: S1 Backend per-client workspace-root

**Decision points implemented:** Q4 (DB authoritativ), G5 (per-client invalidation), G6 (MCP-Config als Bootstrap-Hint), Querschnittsregeln Idempotenz + Correlation-ID.

**What changes:**

- Edit `Gepetto/EC/file_service/access_service.py`:
  - `check_access` Step 0 prüft gegen `client.workspace_root` (aus `MKStore`, bereits geladen). Reject if NULL with "no workspace assigned for client". Pfad-Canonicalisierung (Symlinks, Relative-Pfade) **vor** Containment-Check
  - New methods:
    - `apply_workspace_root_change_for_client(slot_id, new_root, correlation_id)` — prüft Idempotenz (gleicher Wert → keine Session-Invalidierung), invalidiert nur Sessions des betroffenen Clients
    - `preview_workspace_root_change_for_client(slot_id, proposed_root)` — returns `WorkspaceRootChangePreviewDTO`
- Edit `Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py`:
  - `GET /ops/clients` returns typed `GovernanceClientDTO`
  - New `PUT /ops/clients/{slot_id}/workspace_root` (JSON body, idempotent, Correlation-ID-fähig)
  - New `POST /ops/clients/{slot_id}/workspace_root/preview` (JSON body, gleicher Field-Name)
- New tests in `Gepetto/EC/file_service/tests/test_workspace_root_per_client.py`:
  - Step 0 per-client enforcement
  - Idempotenz: PUT mit gleichem Wert invalidiert keine Sessions
  - Preview liefert konkrete Session-IDs
  - Cross-Access-Block: `external_1` kann nicht auf Root von `internal_2` zugreifen

**Cleanup mit erledigt:** —

**Verification:**
```powershell
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\EC\file_service\tests\test_workspace_root_per_client.py -v
# Manual smoke
curl -X PUT http://127.0.0.1:8100/ops/clients/external_1/workspace_root `
     -H "X-Access-Client-Id: internal_0" -H "X-Correlation-Id: smoke-001" `
     -d '{"workspace_root":"D:\\Lab\\workspace"}'
curl -X POST http://127.0.0.1:8100/ops/clients/external_1/workspace_root/preview `
     -H "X-Access-Client-Id: internal_0" `
     -d '{"workspace_root":"D:\\Lab\\Gepetto"}'
```

**Commit:** `feat(s1): BL-051 AP-6 — per-client workspace-root with idempotent endpoints, correlation-id`

**State after AP:** S1 Backend complete. UI nicht migriert. System teilweise funktional: Backend bedient neuen + alten Pfad parallel (alte UI ruft alten globalen Pfad weiterhin).

**Working-State-Tag:** `bl051-pre-AP-7` after this commit.

---

### AP-7 — Sub 2.3: S2 Backend runtime endpoints + status writer + stale cleanup

**Decision points implemented:** Q8 (S2 Single-Writer via Repository-Methode — jetzt auf EC Registry, nicht MK), Phase-4.3 D/E/F absorption, Gemini-Detail (Stale-State-Cleanup beim Start), Querschnittsregeln Idempotenz + Correlation-ID, Operator-Korrektur 2026-05-01 (Lifecycle je-Profile).

**Pflichtpunkt aus AP-2 (v0.8.4-Patch, 2026-05-03 — Exclusive-Slot-Side-Effect):** `RegistryStore.update_status()` enthält heute eine Exclusive-Slot-Side-Effect-Logik: setzt andere Profile desselben Devices auf `OFF`, sobald ein Profile auf `RUNNING` geht. Das widerspricht §2.5 Single-Active-Invariante (Backend kennt **kein** Enforcement). In AP-2 wurde `RuntimeLifecycleStore` als Fassade über `update_status()` gebaut — der Side-Effect ist dadurch transparent in der neuen Surface mitlaufend. **AP-7 muss diesen Side-Effect aktiv prüfen und entfernen**, sobald S2 produktiv auf `RuntimeLifecycleStore.update_runtime_lifecycle()` umgestellt ist; sonst sagt das Concept Multi-Active und der Code prügelt heimlich auf single-active. Konkret: Beim S2-Cutover entweder `update_status()` privatisieren und die Exclusive-Slot-Logik entfernen, oder `RuntimeLifecycleStore` schreibt direkt SQL ohne Umweg über `update_status()`. Test-Pflicht: paralleles `RUNNING` zweier Profile desselben Clients darf den anderen nicht auf `OFF` demoten.

**What changes:**

- Edit `Gepetto/EC/router/service.py` (oder relevante Endpoint-Module):
  - New `GET /router/api/clients/{slot_id}/status` → `ClientRuntimeStatusDTO`
  - New `PUT /router/api/profiles/{profile_id}` für UI-Value-Updates (idempotent)
  - New `GET /router/api/profiles` → `RuntimeProfileDTO[]`
  - `GET /router/api/heavy/status` switches to mediator DTO `RuntimeStatusUiDTO`
- Edit `Gepetto/EC/router/runtime_lifecycle.py` (oder Äquivalent):
  - On every lifecycle transition, ruft `runtime_lifecycle_store.update_runtime_lifecycle(runtime_profile_id, status, since)`
  - **Mechanische Repository-Surface (zweistufig per v0.8.2):** S2-Code importiert `RuntimeLifecycleStore` aus `Gepetto/EC/registry/`, **nicht** `MKStore` und **nicht** `GovernanceTooling`. Schreibzugriff auf Trust-Flags oder Workspace-Root in `governance.db` ist durch Import-Guard-Test in AP-1 verhindert (`Gepetto/EC/router/**` darf `GovernanceTooling` nicht importieren). Cross-DB-Import-Guard in AP-2 verhindert dass `Gepetto/MK/**` `RuntimeLifecycleStore` importiert.
  - Idempotenz: gleicher State-Übergang (z.B. zwei `LOADING`-Events hintereinander) erzeugt keinen DB-Write
  - **Single-Active-Invariante NICHT enforced:** S2 schreibt jeden Lifecycle-Wert, den die UI anfordert. Mehrere `RUNNING`-Profile pro Client sind backend-seitig erlaubt (siehe §2.5 Single-Active-Invariante als UI-state-machine).
- Edit `Gepetto/EC/router/runtimes_loader.py`:
  - `RuntimeProfileDTO` populated mit Bounds + UI-Values
- New: `Gepetto/EC/router/bootstrap.py` (oder Erweiterung in `service.py` Startup):
  - Stale-State-Cleanup beim Start: prüft alle `runtime_instances.runtime_status` mit `LOADING`/`RUNNING` ohne korrespondierende laufende Runtime (Spark-Agent-Liste oder lokale Container-Probe) → setzt auf `OFF` via `RuntimeLifecycleStore.mark_runtime_off(...)`. Audit-Event-Spec folgt mit Epoptis-Konzept (`NEEDS-EPOPTIS-CONTRACT`).
- New tests in `Gepetto/EC/router/tests/`:
  - Endpoint-Tests
  - Lifecycle-Writer schreibt nur `runtime_status` und `runtime_status_since` (Repository-Surface-Test)
  - Stale-Cleanup-Test mit simuliertem Crash-State (LOADING/RUNNING ohne Container)
  - Idempotenz-Test
  - DTO-Komposition: `ClientRuntimeStatusDTO` wird aus `runtime_instances` (via `read_lifecycle_for_client`) + `clients` (via Trust-Read) komponiert

**Cleanup mit erledigt:** Phase-4.3.D (Health-Endpoint-Cleanup) wenn DTOs S2 Health betreffen — bewusst hier, weil derselbe Code-Pfad. Stale-State-Cleanup deckt Phase-4.3.E.

**Verification:**
```powershell
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\EC\router -v
# Manual smoke
curl http://127.0.0.1:8000/router/api/clients/internal_2/status
curl -X PUT http://127.0.0.1:8000/router/api/profiles/vllm-llama-32b `
     -H "X-Correlation-Id: smoke-002" `
     -d '{"kv_cache_dtype_ui_value":"fp8","max_context_ui_value":16384}'
```

**Commit:** `feat(s2): BL-051 AP-7 — runtime UI-value endpoints, S2 Single-Writer via RuntimeLifecycleStore, stale-state cleanup`

**State after AP:** S2 Backend complete. Backend-Phase abgeschlossen.

**Working-State-Tag:** `bl051-pre-AP-8` after this commit.

---

### AP-8 — Sub 2.4: UI Runtime-Launch-Panel

**Decision points implemented:** G3 (DType UI-stable), G4 (Worker-Context-Slider), K4 (Profile-Catalog-Single-Source).

**What changes:**

- Edit `Gepetto/EC/ui/js/panels/runtime-launch-panel.js` und Mixins:
  - Consume `RuntimeProfileDTO` via S2 `GET /router/api/profiles`
  - New sliders: KV-cache budget (min/value/max), max-context (min/value/max), worker-context (value/limit). New dropdown: KV-cache DType (allowed-Liste aus DB-Spalte, gerendert; UI validiert vor PUT)
  - Worker-Badge anzeigen für Profile mit `worker_capable=true` (aus DTO)
  - **Single-Active-Invariante (UI-state-machine, G7):** Start-Button pro Profile-Karte ist `disabled` solange irgendein Profile dieses Clients `runtime_status ∈ {LOADING, RUNNING}` hat. Heute schon Praxis; in BL-051 sauber gegen den DTO-Status ausgewertet (statt gegen abgeleitete UI-State-Variablen). Spätere Lockerung für Multi-LLM-Hardware: nur diese Disable-Logik anpassen, kein Schema-/Backend-Eingriff nötig.
  - Remove `heavyClient.getProfiles()` call site (K4)
- Edit `Gepetto/EC/ui/js/services/heavy-client.js`: `getProfiles()` Methode entweder gelöscht oder als legacy markiert
- Edit `Gepetto/EC/ui/js/services/runtime-client.js` (oder neu): Methoden für `PUT /router/api/profiles/{id}`, akzeptiert/sendet Correlation-ID

**Cleanup mit erledigt:** `getProfiles()` Caller-Site entfernt.

**Verification:** Browser-Smoke. Panel rendert, Slider sind responsive, Werte persistieren über Reload und Container-Restart. Worker-Badge sichtbar.

**Commit:** `feat(ui): BL-051 AP-8 — Runtime-Launch panel on RuntimeProfileDTO with worker-badge`

**Working-State-Tag:** `bl051-pre-AP-9` after this commit.

---

### AP-9 — Sub 2.4: UI Chat-Panel

**Decision points implemented:** K5 (Status-Fallback-Chain entfernt).

**What changes:**

- Edit `Gepetto/EC/ui/js/panels/chat-panel.js` und `chat-view.js`:
  - Status-Konsumption via `ClientRuntimeStatusDTO` (aus `GET /router/api/clients/{slot_id}/status`) und `RuntimeStatusUiDTO` (aus `/router/api/heavy/status` Mediator)
  - **Multi-Profile-aware:** `ClientRuntimeStatusDTO.active_profiles` ist eine Liste. Chat-Input-Gating: aktiv wenn mindestens ein Profile `runtime_status == RUNNING`. UI wählt das für den Chat zu nutzende Profile gemäss `active_profile_id` (Operator-Binding-CLI) wenn gesetzt, sonst das einzige `RUNNING`. Bei mehreren `RUNNING` ohne explizites Binding: erste Treffer + Warn-Indicator (zukunftsfähig für Multi-LLM-Hardware).
  - Remove `lastStatus.active_runtime || lastStatus.runtime` defensive Fallback-Chain
  - `chat-view.js` `_getActiveWorkerInfo()` (Z.~248ff): direkt auf `ClientRuntimeStatusDTO`/`RuntimeStatusUiDTO` umstellen, **nicht** mehr über `rtPanel.getWorkerInfo()`. Der Adapter-Stub aus AP-8 wird damit obsolet.

**Cleanup mit erledigt (defensive UI-Fallbacks entfernt sowie AP-8-Abfall):**

- `Gepetto/EC/ui/js/panels/runtime-launch-panel.js`: `getWorkerInfo()`-Adapter-Stub löschen (Section-Header `// === Worker Info Adapter (BL-051 AP-8 B1, retire in AP-9) ===` mit dem Method-Body komplett raus). Nach (1) hat ChatView keinen Caller mehr.
- `Gepetto/EC/ui/js/services/m2-client.js`: **Datei bleibt** — `M2Client.execute()` ist Send-Pfad für ChatView (AD-3.2). Korrigiert in v0.8.7-Patch. Tote Helfer (`getProfiles()`, `getHealth()`) werden entfernt; Header und JSDoc aktualisiert (Profile-Discovery ist jetzt RuntimeClient-Verantwortung).
- `Gepetto/EC/ui/index.html`: `<script src="js/services/m2-client.js">`-Tag **bleibt** (ChatView-Konsument). Korrigiert in v0.8.7-Patch.
- `Gepetto/EC/ui/js/panels/runtime-launch-overrides.js`: `getOverrideKey()`-Identity-Shim löschen, alle `this.getOverrideKey(paramId)`-Calls auf direkte `paramId`-Verwendung umbauen.
- Section-Header und JSDoc, die "Adapter for ChatView" oder "retire in AP-9" erwähnen (im Panel und Overrides), aufräumen.

**DTO-Sweep zu Beginn (vor Code-Schreiben):** Prüfen ob ChatView-relevante Sedcard-Felder (`model_family`, `parameter_count`, `default_max_tokens` etc.) im jetzigen `ClientRuntimeStatusDTO` / `RuntimeStatusUiDTO` enthalten sind. Falls Lücke: kleiner Backend-Patch analog Pre-AP-8-DTO-Patch (eigener Sub-AP), **vor** dem Frontend-Cutover.

**Verification:** Browser-Smoke. Chat-Input-Gating funktioniert auf Basis des typisierten Status. RuntimeLaunch-Panel weiterhin mit leerem Dropdown (löst sich erst in AP-10.5).

**Commit:** `feat(ui): BL-051 AP-9 — Chat panel on typed runtime status`

**Working-State-Tag:** `bl051-pre-AP-10` after this commit.

---

### AP-10 — Sub 2.4: UI Governance-Panel

**Decision points implemented:** G1 (display_name), G2 (is_bound filter), G5 (per-client root editor + preview modal), Q9 (UI muss Pre-fill-Realität widerspiegeln).

**What changes:**

- Edit `Gepetto/EC/ui/js/panels/governance-panel.js`:
  - Render `display_name` aus `GovernanceClientDTO` statt raw Slot-IDs
  - Filter Slots via `is_bound`; ungated Rendering aller 7 Slots fällt weg
  - Per-client Workspace-Root-Editor pro Client (heute ein globaler Editor)
  - Change-Preview-Modal mit Anzeige der konkreten Session-IDs vor Commit
  - Delete the hardcoded `getClientType()` map
- Edit `Gepetto/EC/ui/js/services/access-client.js`:
  - Methoden für per-client workspace-root + Preview (POST mit JSON-Body)

**Cleanup mit erledigt:** `getClientType()` map gelöscht. Globaler Workspace-Root-Editor entfernt.

**Verification:** Browser-Smoke. Panel rendert nur bound slots, jeder Slot mit eigenem Display-Name, jeder Slot hat eigenen Workspace-Root-Editor mit Preview-Modal.

**Commit:** `feat(ui): BL-051 AP-10 — Governance panel on GovernanceClientDTO with per-client root editor`

**State after AP:** UI-Migration komplett.

**Working-State-Tag:** `bl051-pre-AP-10.5` after this commit.

---

### AP-10.5 — Sub 2.4: UI Runtime-Launch-Panel Per-Client Restructure (deferred)

**Decision points implemented:** [TBD nach AP-9/AP-10-Lehren — Sub-AP-Schnitt entsteht aus Pattern-Stabilisierung in den vorgelagerten UI-APs]

**Status:** **deferred bis nach AP-10**. Dieser Block ist absichtlich grob — er beschreibt Scope und Rechtfertigung. Konkrete Sub-APs, Reihenfolge und Test-Plan werden post-AP-10 als Concept-Konkretisierung ergänzt, mit verbindlichem Triangle-Review (ChatGPT + Gemini/DeepSeek).

**Scope:** Restrukturierung des Runtime-Launch-Panels von runtime-typ-zentriert (drei Cards: vllm/tensorrt/ollama) auf client-zentriert (eine Card pro aktivem Client-Slot, mit Runtime-Wahl als Dropdown innerhalb der Card). Konsistent mit Chat-Panel-Per-Client-Tabs (AP-9) und Governance-Per-Client-Root-Selector (AP-10).

**Justification (§Step 2b Gate):**

| # | Gate-Frage | Antwort |
|---|---|---|
| 1 | Simplifies architecture? | **YES** — alle drei UI-Panels (Chat/Runtime/Governance) konvergieren auf dasselbe Per-Client-Modell. Eliminiert Modell-Drift zwischen Panels. |
| 2 | Eliminiert Komplexität (statt sie zu verschieben)? | **YES** — string-basierte Runtime-Erkennung (`profileId.startsWith('trt-')`) und parallele State-Buckets nach `runtime`-Typ entfallen ganz. |
| 3 | Unblocks downstream WP? | **YES** — zukünftiger Client `internal_1` (ASUS ProArt) wird strukturlos sichtbar; neue Runtimes (z.B. SGLang) erweitern Dropdown ohne UI-Strukturumbau. |
| 4 | Fixes demonstrated problem? | **YES** — AP-7-Backend ist per-Client-Slot, Runtime-Panel ignoriert das. Ohne AP-10.5 bleibt das Runtime-Panel als einziger UI-Konsument im alten Modell zurück — widerspricht **Kein-Übergangscode**-Prinzip (§2.6). |
| 5 | Resolves Target Architecture mismatch? | Indirekt — TA per Client; UI-Strukturkonvergenz als Konsequenz. |

**Why deferred (nicht als AP-8.5 sofort):** Per-Client-Pattern in JS muss in AP-9 (Chat-Panel) und AP-10 (Governance-Panel) erst stabilisiert werden — dann appliziert AP-10.5 den etablierten Pattern, statt einen neuen zu erfinden. Sub-AP-Schnitt von AP-10.5 spekulativ vor AP-9/AP-10 festzulegen würde reine Vermutungen materialisieren. AP-8 (Runtime-Panel DTO-Migration) bleibt eng und läuft ohne Strukturumbau, mit dem heutigen Drei-Card-Modell.

**What changes (high-level, no Sub-APs yet):**

- Per-Client-Card-Struktur: eine Card pro aktivem Client-Slot (`is_bound = display_name IS NOT NULL`)
- Runtime-Wahl per Dropdown innerhalb der Client-Card (Ollama / vLLM / TensorRT / künftig SGLang)
- Card zeigt aktuell ausgewählten Runtime-Typ-spezifische Felder (Slider, DType, Worker-Badge)
- Display-Name aus DTO (Klarname, kein Slot-ID)
- Single-Active (G7) bleibt bestehend, ausgewertet per Client
- LocalStorage-Schlüssel evtl. neu indiziert (von `gepetto.rtl.<runtime>` auf `gepetto.rtl.<client_id>.<runtime>`); Migration optional, alte Schlüssel dürfen verfallen

**Affected files (preliminary):**

- `Gepetto/EC/ui/js/panels/runtime-launch-panel.js` (Strukturumbau)
- `Gepetto/EC/ui/js/panels/runtime-launch-renderer.js` (Card-Layout)
- `Gepetto/EC/ui/js/panels/runtime-launch-overrides.js` (State-Schlüssel)
- `Gepetto/EC/ui/css/runtime-launch.css` (Layout)
- Möglicherweise `Gepetto/EC/ui/config/runtime_specs.v0.json` Retirement (Layout-Templates obsolet, falls Card-Struktur datengetrieben gerendert wird) — als Catch-Up-Punkt nach AP-10.5 erfassen

**Position im Phase-Schnitt:** Innerhalb Phase 2 (Umbau), nach AP-10 (UI-Migration komplett, alter Stand) und vor AP-11a (Retire PolicyEngine Code Path). Verschiebt AP-11a/b/c/d nicht.

**Out-of-Scope:**

- ES-Modules-Migration
- Vollständiges Component-Framework (z.B. Web Components, React) — bleibt Klasse + Mixin-Pattern
- Backend-Änderungen — AP-10.5 ist rein Frontend

**Verification:** Browser-Smoke. Pro aktivem Client-Slot eine Card, Runtime-Dropdown wechselt sichtbare Felder, Slider/DType/Worker-Badge weiterhin funktional, Single-Active-Disable greift per Client.

**Commit-Pattern (preliminary, finalisiert post-AP-10):** `feat(ui): BL-051 AP-10.5 — Runtime-Launch panel per-client restructure`

**Working-State-Tag:** `bl051-pre-AP-11a` after this commit.

---

#### AP-10.5 — Scope-Erweiterung 2026-05-04 (post-AP-8 Operator-Entscheidung)

Nach AP-8-Closure entdeckte Live-Verifikation eine Datenstruktur-Lücke, die in AP-10.5 mitzufassen ist statt als separater Mini-WP behandelt zu werden:

**Datenlage:** Nach Migration 007 sind die UI-Bound-Spalten `runtime_instances.kv_cache_dtype_ui_value`, `kv_cache_dtype_allowed`, `kv_cache_budget_ui_min`, `max_context_ui_min`, `worker_context_limit`, `worker_context_ui_value` als nullable hinzugefügt, aber nie für Bestandsdaten befüllt. Der DTO-Vertrag (`runtime_instance_to_profile_dto`, factory.py L78ff) fordert aber Non-NULL und skippt Rows mit leeren Bounds als unrenderable. Resultat post-AP-8: `/api/profiles` liefert leere Liste, Profile-Dropdown im RuntimeLaunch-Panel sichtbar leer.

**Warum hier und nicht als Mini-WP zwischen AP-8 und AP-9:** Backfill in eine Datenstruktur zu schreiben, deren UI-Konsumenten in AP-10.5 fundamental umstrukturiert werden, ist Zwischenwelt-Doktorerei. Der Per-Client-Restructure verändert die Datenkonsumtion (z.B. ob `worker_context_limit` per-Profile oder per-Client gilt), und die Quelle-der-Wahrheit-Frage (Spark-Agent-YAML-Specs vs. hardcoded Defaults vs. operatorgesetzte Werte) muss in derselben Operation entschieden werden wie die UI-Architektur, die diese Werte konsumiert.

**Erweiterte Scope-Liste (zusätzlich zur ursprünglichen UI-Restrukturierung):**

- **DB-Daten-Backfill** der `runtime_instances` UI-Bound-Spalten: für alle Bestands-Rows (TRT- und vLLM-Profile) die Spalten `kv_cache_dtype_ui_value`, `kv_cache_dtype_allowed`, `kv_cache_budget_ui_min`/`_max`, `max_context_ui_min`, `worker_context_limit`, `worker_context_ui_value` mit sinnvollen Werten füllen. Quelle der Wahrheit zu klären (Spark-Specs vs. Defaults vs. operatorgesetzt).
- **Per-Client-State-Buckets** in `runtime-launch-panel.js`: `selectedProfiles[client_slot][runtime_type]`, `runtimeStates[client_slot][runtime_type]`, `overrideState[client_slot][runtime_type]`. Heute (post-AP-8) noch ohne Client-Dimension.
- **Per-Client-LocalStorage-Schema:** `gepetto.rtl.${client_slot}.selected.${rt}` etc. statt heutiger `gepetto.rtl.selected.${rt}`. Migration alter Keys: optional, dürfen verfallen.
- **Public-API-Methoden neu denken:** `getActiveRuntime()`, `getActiveModelId()`, `isReady()` in `runtime-launch-panel.js` sind heute single-client. Multi-Client/Multi-Profile-Semantik definieren — ChatView (post-AP-9) ist der primäre Konsument.
- **Heavy-Resolve-Preview-Pfad-Klarheit:** Ob AP-10.5 das auch retired oder ob es in eigenem AP nach AP-10.5 lebt. Heute liefert `/api/heavy/resolve-preview` `effective.kv_cache_budget` etc., parallel zum AP-8 PUT-Pfad gegen `/api/profiles/{id}`. Doppelte Wahrheits-Quellen sind Tech-Debt.

**Carried over from AP-8 (wiederverwendbare Vorlage für AP-10.5-UI-Code):**

| Bestandteil | Status |
|---|---|
| Slider-Mechanik (`type: "number"` + DTO-Bounds + Spec-Fallback) | wiederverwendbar |
| `resolveDtoBounds()`-Helper im Renderer | wiederverwendbar |
| PUT-Plumbing (`executeProfilePut`, `runtimeClient.updateProfile`) | wiederverwendbar |
| Geteilter Debounce-Timer Resolve+PUT | wiederverwendbar |
| Spec-Format mit `_doc` + `fallback_*` + `disabled_when` | wiederverwendbar |
| `renderProfileDropdown` mit `🐝`-Badge | wiederverwendbar |
| Drei-Card-Struktur (vllm/tensorrt/ollama als oberste Ebene) | wegzuwerfen |
| `selectedProfiles[rt]`-State (single-client) | wegzuwerfen |
| LocalStorage-Keys ohne `client_slot`-Präfix | wegzuwerfen |

**Sub-AP-Schnitt:** finalisiert post-AP-10 mit Triangle-Review (ChatGPT + Gemini/DeepSeek). Der Backfill kann als erster Sub-AP vor der UI-Strukturarbeit stehen oder als letzter Sub-AP nach Stabilisierung der Per-Client-UI — ist Triangle-Review-Frage.

**Pflicht-Read für AP-10.5-Bootstrap:** post-AP-8-Handoff (`workspace/Finished/BL-051_AP-8_Handoff.md` falls dann archiviert; sonst Chat-Artefakt im Vorgänger-Chat).

---

### AP-11a — Sub 2.5: Retire PolicyEngine Code Path

**What changes:**

- Edit `Gepetto/EC/file_service/access_service.py`:
  - Step 3 (PolicyEngine call) entfernen
  - `zones_config` Loading entfernen
  - `unclassified_slot` Branch entfernen (kein `policy_role` mehr)
  - `apply_workspace_root_change` (global) und `_update_workspace_root_in_config` retiren — per-Client-Variante übernommen in AP-6
- Edit `Gepetto/EC/file_service/adapters/http_adapter.py`: PolicyEngine-Import entfernen

**Cleanup mit erledigt:** Globaler Workspace-Root-Code entfernt.

**Verification:**
```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\EC\file_service Gepetto\M2 -v
# Pre-retire grep sweep
Select-String -Path D:\Lab\Gepetto\**\*.py -Pattern "PolicyEngine|policy_engine\." | Where-Object {$_ -notmatch "test_policy_engine"}
# expect: nur die Datei test_policy_engine.py — wird in AP-11b gelöscht
```

**Commit:** `refactor(s1): BL-051 AP-11a — retire PolicyEngine code path in AccessService`

**State after AP:** PolicyEngine-Aufrufe weg, Datei lebt noch (bis AP-11b).

**Working-State-Tag:** `bl051-pre-AP-11b` after this commit.

---

### AP-11b — Sub 2.5: Delete PolicyEngine + zones.yaml + tests

**What changes:**

- DELETE `Gepetto/M2/policy/policy_engine.py`
- DELETE `Gepetto/M2/policy/tests/test_policy_engine.py`
- DELETE `Gepetto/M2/policy/` (Verzeichnis nach Inhalts-Löschung)
- DELETE `Gepetto/MK/policies/zones.yaml`
- Edit `Gepetto/M2/boundary/tests/test_workspace_management.py`: PolicyEngine-Asserts raus

**Cleanup mit erledigt:** Komplette Policy-Code-Basis und Test-Suite weg.

**Verification:**
```powershell
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests -v
# expect: green; test count reduced by PolicyEngine-Test-Suite
Test-Path D:\Lab\Gepetto\MK\policies\zones.yaml         # expect: False
Test-Path D:\Lab\Gepetto\M2\policy                       # expect: False
```

**Commit:** `refactor(governance): BL-051 AP-11b — delete PolicyEngine, zones.yaml, policy tests`

**Working-State-Tag:** `bl051-pre-AP-11c` after this commit.

---

### AP-11c — Sub 2.5: Drop policy_role + cleanup orphan Ollama rows

**Hinweis:** AP-Titel präzisiert in v0.7 (ChatGPT-Pass-3). `active_profile_id` wird **nicht** gedroppt — Klärung in BL-05W Catch-Up.

**What changes:**

- New migration `Gepetto/MK/governance/migrations/006_bl051_drop_policy_role.sql`:
  - `ALTER TABLE clients DROP COLUMN policy_role`
  - Hinweis: bestehende Spalte `active_profile_id` wird **nicht** gedroppt. Sie hat einen eigenen Mechanismus (CLI-Kommando `client set-profile`, Operator-Binding), dessen Status separat zu klären ist (Catch-Up BL-05W).
- **Precondition Ollama-Cleanup (ChatGPT-Pass-3):** Vor dem DELETE läuft ein Reference-Check:
  ```powershell
  Select-String -Path D:\Lab\Gepetto\**\*.py -Pattern "runtime.*ollama|ollama.*runtime_instances|runtime_instances.*ollama"
  ```
  Plus eine SELECT-Verifikation: alle `runtime_profile_id`-Werte der zu löschenden Rows extrahieren, gegen `Gepetto/**/*.py`, `Gepetto/**/*.yaml`, `Gepetto/**/*.json` greppen. Bei Treffer: AP-11c stoppt, Operator entscheidet.
- New migration `Gepetto/EC/registry/migrations/008_bl051_cleanup_ollama_rows.sql`:
  - `DELETE FROM runtime_instances WHERE runtime='ollama'` (6 orphan rows)
  - SQL-Kommentar: `-- BL-051: Ollama models are served live via Spark Agent list, not from runtime_instances. These 6 rows were never productively consumed. BL-050 (Profile Generator) will not re-create them.`
- Edit `Gepetto/MK/governance/models.py`: `policy_role` aus `Client`-Dataclass entfernen. `active_profile_id` bleibt unverändert.
- Edit `Gepetto/MK/governance/store.py`: `policy_role` aus SELECT/Mapping. `active_profile_id` bleibt unverändert.
- Edit `Gepetto/MK/governance/seeds/001_all_slots.sql`: `policy_role`-Werte aus INSERT
- Edit `Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py`: `policy_role` aus DTO/Response. **Plus:** lokale `ClientResponseDTO`-Klasse (BL-046-Vintage, seit AP-6 nicht mehr Response-Shape von `GET /ops/clients` — durch `GovernanceClientDTO` abgelöst) komplett löschen. Verifizierter unreferenzierter Stand seit AP-6: nur Definition + Docstring-Mention in derselben Datei. Vor Delete: grep-Sweep `Select-String -Path D:\Lab\Gepetto\**\*.py -Pattern "ClientResponseDTO"` als Sicherheits-Check; bei Treffer ausserhalb dieser Datei stoppt AP-11c.
- Edit `Gepetto/EC/file_service/tests/conftest.py`, `test_client_settings.py`: Fixture-Anpassungen

**Cleanup mit erledigt:** Tote Spalten weg, orphane Ollama-Rows weg.

**Verification:**
```powershell
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests -v
# Schema verify
.\Gepetto\venv\Scripts\python.exe -m Gepetto.MK.governance.cli inspect-schema
# Should not contain policy_role
# MUST still contain active_profile_id (NOT dropped — see BL-05W Catch-Up)
```

**Commit:** `refactor(governance,registry): BL-051 AP-11c — drop policy_role + retire orphan ollama rows`

**Working-State-Tag:** `bl051-pre-AP-11d` after this commit.

---

### AP-11d — Sub 2.5: Retire global workspace operative axis

**What changes:**

- Delete `Gepetto/M2/boundary/http_endpoints_ops_workspace.py` plus Router-Registration in `Gepetto/M2/service.py`
- Edit `Gepetto/EC/file_service/access_service.py`: entferne `apply_workspace_root_change`, `_update_workspace_root_in_config`, `_is_within_workspace`, `get_workspace_root`; `__main__` CLI-Block bereinigen
- Delete `Gepetto/M2/boundary/tests/test_workspace_management.py` (5 Tests, alle retired — 4 aktiv + 1 in AP-11a skipped)
- Edit `Gepetto/EC/file_service/config/service.yaml.example` + `service.yaml.template`: Header-Kommentar bei `workspace.root` umformulieren auf "Bootstrap-Anker für I/O-Komponenten — operativ ersetzt durch per-Client `governance.db.clients.workspace_root`". Field selbst bleibt.

**Bootstrap-Anker bleibt:** `self.workspace_root`, service.yaml `workspace.root`, `GEPETTO_WORKSPACE_ROOT` ENV. Folge-BL nach BL-051-Closure löst über `PathResolver` ab.

**Verification:**
```powershell
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK -v
Select-String -Path D:\Lab\Gepetto\EC\file_service\access_service.py -Pattern "apply_workspace_root_change\(|_update_workspace_root_in_config|_is_within_workspace|get_workspace_root"
# expect: 0 Treffer
```

**Commit:** `refactor(s1,m2): BL-051 AP-11d — retire global workspace operative axis`

**Tag:** `bl051-pre-AP-12`

---

### AP-12 — Phase 3: Promote Governance Process to v2.0

**Decision points implemented:** Q13 (Continuity-Versioning), Pfad-Konsolidierung.

**What changes:**

- Inhaltliche Aktualisierung des Process-Doc-Inhalts auf v2.0:
  - Drei-Achsen-Modell statt vier
  - Kein PolicyEngine, kein zones.yaml, kein `clients.policy_role`
  - per-Client `clients.workspace_root` als authoritativ (kein Safety Ceiling — Operator-Entscheidung 2026-05-01)
  - In BL-051 resolved Open Decisions als RESOLVED markiert; deferred ODs weiter als deferred markiert
  - Repository-Surface-Disziplin als Pattern dokumentiert
- v2.0 als Neuschrift in `workspace/Governance_Process.md` persistiert (kein `git mv` — das alte Dokument bleibt als Historie in `workspace/Finished/`, weil Inhalt und Struktur substantiell anders sind als v1.0; Operator-Entscheidung 2026-05-08)
- Header-Update: Titel ohne BL-Prefix, Versions-Block v2.0, Related-Block aktualisieren
- Reference-Sweep: `workspace/BacklogMaster.md`, `workspace/master.md` §6, `workspace/BL-046_Charter.md`, `workspace/BL-051_IST_Analysis.md` §7 Replaces-Block

**Cleanup mit erledigt:** Process-Doc landet konsistent im Wurzelverzeichnis (neben `Target_Architecture.md`, `Coding_Invariants.md`).

**Verification:** Manuelle Sichtung. Reference-Sweep verifizieren.

**Commit:** `docs(workspace): BL-051 AP-12 — promote Governance Process to v2.0`

---

### AP-13 — Phase 3: Live-Smoke

**What:** End-to-End-Verifikation aller drei UI-Panels gegen das migrierte System.

**Test-Liste siehe §7 Live-Smoke-Verification.** Mirko führt aus, Claude evaluiert.

**Commit:** keiner — reine Verifikation.

---

### AP-14 — Phase 3: Closure

**What changes:**

- Edit `workspace/BL-046_Charter.md` v0.9.0 (Closure-Notiz), then `git mv` to `workspace/Finished/BL-046_Charter_v0.9.0.md`
- Persist Concept v1.0: `workspace/BL-051_Concept.md` (final approved)
- Move `workspace/BL-051_IST_Analysis.md` → `workspace/Finished/BL-051_IST_Analysis_v1.X.md`
- Delete `workspace/BL-051_Pre_Concept_Analysis.md` (war Backup)
- Edit `workspace/master.md` §6 — Last Completed, Backlog-Hinweise
- Edit `workspace/BacklogMaster.md` — BL-051 als DONE, BL-053 auto-getriggert, **plus neue Catch-Up-Items angelegt** (siehe unten)
- Tag `v1.55.0`
- Merge `feature/bl-051-...` → `master` mit `--no-ff`

**Catch-Up-Items, die in AP-14 in BacklogMaster angelegt werden:**
- **BL-05W (Legacy Profile-Binding Retire):** Klärung Status der bestehenden `governance.db.clients.active_profile_id` plus CLI-Kommando `client set-profile` — verworfener Plan (dann: droppen + CLI entfernen) oder schlafende Funktion (dann: produktiver Schreibpfad definieren). Heute 7/7 NULL.
- **BL-05X (Storage Consolidation):** JSONL-Pending-Queue → SQLite einheitlich (S4 / OD-2 / Q14)
- **BL-05Y (DTO Discipline Hook):** Pre-commit-Hook für DTO-Imports in Endpoint-Files (S6 / Q15)
- **BL-05Z (fc_parser Backfill):** Spalte produktiv befüllen, Konsumpfad in S5/M² etablieren (Q10)

**Cleanup mit erledigt:** Pre-Concept-Analysis-Backup gelöscht. IST-Analysis archiviert. Charter geschlossen.

**Verification:**
```powershell
git log --oneline master..HEAD   # clean linear history of AP-1 to AP-14
git tag --list "v1.55*"           # v1.55.0 present
```

**Commit:** `docs: BL-051 complete + spawn catch-up backlog items`

**State after AP:** BL-051 abgeschlossen. BL-053 (Documentation Refresh) auto-getriggert. Catch-Up-Backlog enthält drei neue Items.

---

## 5. AP-Cross-Reference

Files, die in mehreren APs berührt werden — für Implementer-Navigation.

| File | APs |
|---|---|
| `Gepetto/MK/governance/models.py` | AP-1 (add `workspace_root`), AP-11c (remove `policy_role`) |
| `Gepetto/MK/governance/store.py` | AP-1 (add `workspace_root` mapping), AP-11c (remove `policy_role`) |
| `Gepetto/MK/governance/tooling.py` | AP-1 (add `set_workspace_root` method — v0.8.2-Patch: keine separate `ClientGovernanceStore`-Klasse) |
| `Gepetto/MK/governance/seeds/001_all_slots.sql` | AP-11c (remove `policy_role` columns) |
| `Gepetto/EC/registry/models.py` | AP-2 (UI-Values, Lifecycle-Felder, fc_parser comment) |
| `Gepetto/EC/registry/store.py` | AP-2 (`update_runtime_ui_values`, repository-surface) |
| `Gepetto/EC/registry/runtime_lifecycle_store.py` (NEU) | AP-2 (Setup `RuntimeLifecycleStore`) |
| `Gepetto/EC/file_service/access_service.py` | AP-6 (Step 0 per-client + new methods), AP-11a (Step 3 PolicyEngine + global apply removal) |
| `Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py` | AP-3 (DTO scaffold), AP-6 (DTO + new endpoints), AP-11c (`policy_role` removal + delete legacy `ClientResponseDTO`) |
| `Gepetto/EC/file_service/adapters/http_common.py` | AP-5 (remove `check_ops_visibility`) |
| `Gepetto/EC/file_service/adapters/http_adapter.py` | AP-11a (PolicyEngine import removal) |
| `Gepetto/EC/file_service/config/service.yaml.{example,template}` | AP-5 (`http.ops.*` removal), AP-11d (`workspace.root` removal) |
| `Gepetto/EC/file_service/tests/test_ops_authz.py` | AP-5 (rewrite as governance_authorized-only) |
| `Gepetto/EC/file_service/tests/test_http_adapter.py` | AP-5 (fixtures), AP-11a (PolicyEngine asserts) |
| `Gepetto/EC/file_service/tests/conftest.py` | AP-5, AP-11c (fixture updates) |
| `Gepetto/EC/router/service.py` | AP-7 (new endpoints + mediator DTO + bootstrap stale-cleanup) |
| `Gepetto/EC/router/runtime_lifecycle.py` | AP-7 (status writer via repository) |
| `Gepetto/EC/router/runtimes_loader.py` | AP-7 (DTO surface) |
| `Gepetto/EC/ui/js/panels/runtime-launch-panel.js` | AP-8, AP-10.5 |
| `Gepetto/EC/ui/js/panels/runtime-launch-renderer.js` | AP-8, AP-10.5 |
| `Gepetto/EC/ui/js/panels/runtime-launch-overrides.js` | AP-8, AP-10.5 |
| `Gepetto/EC/ui/js/services/runtime-client.js` (NEU) | AP-8 |
| `Gepetto/EC/ui/js/panels/chat-panel.js` + `chat-view.js` | AP-9 |
| `Gepetto/EC/ui/js/panels/governance-panel.js` | AP-10 |
| `Gepetto/EC/ui/js/services/heavy-client.js` | AP-8 (caller-site cleanup) |
| `Gepetto/EC/ui/js/services/access-client.js` | AP-10 (per-client root + preview) |
| `Gepetto/M2/flow/http_endpoints_ops_pending.py` | AP-5 (visibility filter + check removal) |
| `Gepetto/M2/identity/http_endpoints_ops_sessions.py` | AP-5 (`approve_client_ids` checks removal) |
| `Gepetto/M2/boundary/http_endpoints_ops_workspace.py` | AP-5 (authz cleanup), AP-11d (endpoint retire) |
| `Gepetto/M2/boundary/tests/test_workspace_management.py` | AP-11b (PolicyEngine asserts removal) |

---

## 6. Implementierungs-Risiko (R1)

| Risiko | Wahrscheinlichkeit | Gegenmaßnahme |
|---|---|---|
| Phase-1-Migration nicht-additiv durch Versehen | niedrig | Migration-Code-Review per Lesung; `inspect-schema`-CLI als Verification (v0.8.3-Patch); `dryRun` auf Test-DB; Schema-Drift-Check vor Migration |
| AP-6 per-client Step-0-Enforcement bricht externe Smokes | niedrig | OD-Bootstrap-Pre-fill für besetzte Slots = aktueller globaler Wert → Verhalten kompatibel; per-Client-Pre-fill garantiert keine Verschärfung |
| AP-11b Retire bricht Tests | niedrig | Pre-Retire grep-Sweep in AP-11a (vor Datei-Löschung); alle Hits in AP-11a-Commit fixen |
| AP zwischen 5 und 11d hängt | mittel | Working-State-Tags `bl051-pre-AP-N` zwischen jedem AP; Rollback auf letzten Tag |
| AP-8/9/10 UI-Panel kollabiert | niedrig | Panel-by-Panel-Disziplin; ein Panel zurückstellen ist möglich |
| AP-11c Migration `006` failed wegen Schema-Drift in Live-DB | niedrig | Schema-Drift-Check zu Beginn von AP-1, plus erneut zu Beginn von AP-11c |
| Repository-Surface-Disziplin unterlaufen (S2 ruft Methode anderen Owners) | mittel | Tests in AP-1 + AP-2: Import-Guard-Tests prüfen, dass S2 `RuntimeLifecycleStore` (EC Registry) importiert und nicht `GovernanceTooling` (MK); plus Methoden-Kapselung-Test für `RuntimeLifecycleStore`. v0.8.2-Patch: in MK über Import-Guard statt Klassen-Trennung (Solo-Operator-Äquivalenz). |
| Cross-DB-Import-Drift (`Gepetto/MK/**` importiert `RuntimeLifecycleStore` oder umgekehrt) | niedrig | Import-Guard-Test in AP-2 explizit dagegen; manueller Code-Review pro AP |
| **R10:** Schema-Migration korrumpiert produktive DB (governance.db AP-1, registry.db AP-2, beide AP-11c) | niedrig | **File-Backup-Disziplin vor jeder Schema-Migration:** Vor Ausführung von Migration N kopiere `governance.db` (bzw. `registry.db`) nach `Z_Archiv\BL-051_pre_AP-N\`. WAL/SHM-Files mitkopieren. Backup bleibt erhalten bis Smoke-Verification grün (AP-13). Erst dann darf Backup gelöscht werden — oder bleibt liegen für historische Nachvollziehbarkeit. Plus Working-State-Tag `bl051-pre-AP-N` als Code-Rollback-Punkt (parallel). Begründung: Shadow-DB-Pattern bringt für die konkreten BL-051-Operationen (additive Spalten, klar definiertes UPDATE-Mapping auf 22 Rows, Karteileichen-DELETE) keinen Sicherheitsgewinn gegenüber In-place-Migration plus File-Backup. Mehr Mechanik = mehr Fragilität. |

**Backups:** Tag `bl046-pre-phase5` (lokal) bleibt erhalten, File-Backup unter `Z_Archiv\BL-046_Slice2_Compact_backup\` bleibt erhalten.

**File-Backup-Disziplin BL-051 (R10, formalisiert):**

Vor jeder Schema-Migration in BL-051 (AP-1, AP-2, AP-11c) wird die betroffene DB komplett gesichert:

```
Z_Archiv\BL-051_pre_AP-1\governance.db (+ -wal, -shm)
Z_Archiv\BL-051_pre_AP-2\registry.db (+ -wal, -shm)
Z_Archiv\BL-051_pre_AP-11c\governance.db + registry.db (+ -wal, -shm)
```

Reihenfolge im AP:
1. AP-Code entwickeln (Migration-File, Dataclass, Store, Tests)
2. Test gegen Test-DB grün
3. Commit mit Code + Migration + Tests (`git commit --no-verify`)
4. Working-State-Tag `bl051-pre-AP-N` auf diesem Commit setzen — markiert den **Eingangs-Stand** zur produktiven Migration des AP. Bei Rollback: `git reset --hard bl051-pre-AP-N` plus DB-Restore aus Z_Archiv (v0.8.1 ChatGPT-Pass-4 Klarstellung)
5. Service-Stop (oder DB-Verbindungen schliessen)
6. `PRAGMA wal_checkpoint(TRUNCATE)` auf der DB
7. File-Copy nach `Z_Archiv\BL-051_pre_AP-N\`
8. Migration auf produktive DB ausführen (`MigrationRunner.migrate_up()` aus Library, oder über Persistence-CLI `python -m Gepetto.persistence migrate up --db governance`)
9. Für AP-1: Pre-fill-Step ausführen — zuerst dry-run (`python -m Gepetto.MK.governance.cli pre-fill-workspace-root-bl051`), dann `--apply --actor Mirko`
10. Für AP-2: Count-Check vorher/nachher prüfen
11. Schema-Verifikation via `python -m Gepetto.MK.governance.cli inspect-schema` plus pytest plus Smoke
12. Bei Erfolg: Service-Restart
13. Backup-Verzeichnis bleibt liegen bis AP-13 (Smoke grün). Danach Operator-Entscheidung: löschen oder als historische Spur behalten (Default: behalten, in Analogie zu BL-046-Backup-Politik).

Bei Fehlschlag in Schritt 8, 9, 10 oder 11:
1. Service-Stop
2. DB aus `Z_Archiv\BL-051_pre_AP-N\` zurückkopieren (inklusive WAL/SHM)
3. Code via `git reset --hard bl051-pre-AP-N` (zurück zum AP-Code-Commit-Stand vor Live-Migration)
4. Service-Restart
5. Migration-File / Pre-fill-Step / Count-Check fixen, Schritt 1 erneut

---

## 7. Live-Smoke-Verification (AP-13)

| # | Test | Erwartung | Status |
|---|---|---|---|
| 1 | Governance Panel laden | Nur bound Slots gerendert (G2); jeder Slot zeigt `display_name` (G1) | ⬜ |
| 2 | Per-Client Workspace-Root für `external_1` setzen auf `D:\Lab\workspace` | PUT 200; Preview-Modal zeigt betroffene Sessions; nur `external_1`-Sessions invalidiert | ⬜ |
| 3 | Per-Client Workspace-Root für `internal_2` setzen auf `D:\Lab\Gepetto` | Beide Clients haben unterschiedliche Roots; Cross-Access denied | ⬜ |
| 4 | Idempotenz: PUT mit gleichem Wert erneut | Keine Sessions invalidiert; HTTP 200 | ⬜ |
| 5 | Runtime-Launch: KV-Cache-DType für aktives Profile ändern | DType persistiert; nach Page-Reload sichtbar; nach Container-Restart erhalten; Worker-Badge bei `worker_capable=true` Profil sichtbar | ⬜ |
| 6 | Runtime-Launch: Worker-Context-Slider verstellen | Wert in DB persistiert; Validierung gegen `worker_context_limit` | ⬜ |
| 7 | Chat-Panel: Runtime via Runtime-Launch starten | Chat-Panel reflektiert `runtime_instances.runtime_status`-Change ohne Polling-Fallback; `ClientRuntimeStatusDTO.active_profiles` enthält das gestartete Profile mit `RUNNING` | ⬜ |
| 8 | Workspace-Root Preview vor Commit | Modal listet konkrete Session-IDs; Cancel preserviert State | ⬜ |
| 9 | Pfad außerhalb Client-Workspace zugreifen | S1 weist mit "path outside client workspace" ab | ⬜ |
| 10 | MCP `claude_desktop_config.json` weicht von DB-`workspace_root` für `external_1` ab | DB gewinnt | ⬜ |
| 11 | Nach AP-11d: produktive `service.yaml` ohne `workspace.root` und `http.ops.*_client_ids` | Bootstrap clean (nach manueller Operator-Bereinigung) | ⬜ |
| 12 | Nach AP-11c: Schema von `clients` enthält keine `policy_role` mehr; `active_profile_id` bleibt (eigene Catch-Up-Klärung BL-05W) | Schema-Inspection grün | ⬜ |
| 13 | Nach AP-11c: `runtime_instances` enthält keine `runtime='ollama'`-Rows | Count == 0 | ⬜ |
| 14 | S2 Crash-Recovery: simuliere Crash mit `LOADING`-Status in `runtime_instances.runtime_status`, restart S2 | Stale-State-Cleanup setzt auf `OFF` via `RuntimeLifecycleStore.mark_runtime_off`, Audit-Log enthält Cleanup-Eintrag (Format folgt mit Epoptis) | ⬜ |
| 15 | Correlation-ID propagiert: PUT mit `X-Correlation-Id: smoke-XX` | Audit-Log enthält die Correlation-ID | ⬜ |

---

## 8. Triangle Resolutions Log

Diese Sektion ist nach Triangle-Review-Closing post-mortem. Sie dokumentiert die Resolutions, die in v0.4 → v0.5 → v0.6 eingeflossen sind, für Coding-Invariants-Check und für die Abschluss-Disziplin.

| # | Triangle-Frage / Operator-Korrektur | Resolution | Eingearbeitet in |
|---|---|---|---|
| Q1 | Phase-2 Reihenfolge | DTO first (3:0 KONVERGENT) | §2.6, AP-3..11d |
| Q2 | Naming-A + Ownership Runtime-State | Trennung Trust/Boundary (in `clients`) vs. LLM-Parameter+Lifecycle (in `runtime_instances`); Repository-Surface enforced; ChatGPT „EC-owned table" abgelehnt; existierende `active_profile_id` bleibt unangetastet (eigene Bedeutung, Klärung in BL-05W) | §2.2, §2.5, AP-1, AP-2, AP-7 |
| Q3 | Naming-B UI-Spalten | Variant (a) neue `_ui_value` + `_min`-Spalten zusätzlich (3:0 KONVERGENT mit ChatGPT-Erweiterung) | §2.2, AP-2 |
| Q4 | OD-9 G6 DB authoritativ | Ja, DB ist Single-Source. Operator-Entscheidung gegen Workspace Safety Ceiling: keine technische Maximalleitplanke, weil Operator volle Bewegungsfreiheit braucht (Multi-Drive-Szenarien). | §2.2, AP-6 |
| Q5 | OD-10 DType allowed | DB-Spalte BLEIBT, Assessment Center Single-Writer, UI Reader+Validator. ChatGPT/DeepSeek/Gemini-Vorschläge alle korrigiert durch Faktenklärung | §2.2, §2.5, AP-2 |
| Q6 | OD-11 Worker-Context | Neue `worker_context_ui_value`-Spalte; bestehender `worker_context_limit` ist Cap | §2.2, AP-2 |
| Q7 | OD-2 JSONL→SQLite | OUT — Catch-Up-Backlog-Item BL-05X (3:0 KONVERGENT) | §2.7, AP-14 |
| Q8 | OD-6 Status-Writer | S2 Single-Writer via `RuntimeLifecycleStore` in EC Registry (ursprünglich MK; Operator-Korrektur 2026-05-01) | §2.5, AP-2, AP-7 |
| Q9 | OD-Bootstrap Pre-fill | Pre-fill für 4 besetzte Slots + Security-Delta-Matrix als AP-1-Output | AP-1 |
| Q10 | OD-fc-parser | OUT — Catch-Up-Backlog-Item BL-05Z. **Korrektur:** `worker_capable` Bool ist Worker-Marker, nicht `fc_parser` | AP-2 (Code-Comment), AP-14 (Backlog) |
| Q11 | OD-Ollama-Rows | IN Scope — DELETE in AP-11c | AP-11c |
| Q12 | Working-State-Tags | Ja, lokal-lightweight (3:0 KONVERGENT) | §2.6 |
| Q13 | Process-Doc v2.0 | Continuity (3:0 KONVERGENT) | AP-12 |
| Q14 | S4 JSONL-Trennung | OUT — Catch-Up-Backlog-Item BL-05X (gleich Q7) | §2.7, AP-14 |
| Q15 | DTO-Hook | OUT — Catch-Up-Backlog-Item BL-05Y | §2.7, AP-14 |
| Triangle Blocker 1 (ChatGPT) | Runtime-State Ownership MK vs. EC | abgelehnt mit Begründung Repository-Surface; deine Trennungslogik (Governance-State vs. LLM-Parameter) ist sauberer als ChatGPTs Vorschlag | §2.2, §2.5 |
| Triangle Blocker 2 (ChatGPT) | Security-Delta-Matrix vor Pre-fill | Übernommen — AP-1 Output | AP-1 |
| Triangle Blocker 3 (ChatGPT) | Workspace Safety Ceiling | **abgelehnt** mit Operator-Begründung 2026-05-01: ein technisches Maximum würde Operator-Bewegungsfreiheit für legitime Multi-Drive-Szenarien einschränken, ohne dass ein konkreter Anlass (Multi-User, Compliance-Vorgabe) existiert. YAGNI-Disziplin gleich wie bei der Pfad-Sensitivitäts-Achse. | §2.7 S3 |
| Triangle Blocker 4 (ChatGPT) | BL-049-Absorption-Prozess | Erledigt in der Pre-Persist-Phase 2026-05-01: BacklogMaster v0.36.0 dokumentiert BL-049 als MERGED INTO BL-051 AP-5 mit vollständigem Documentation Trail | (separate commit auf master 2026-05-01) |
| **Triangle Pass 2 — Repository-Surface mechanisch** (ChatGPT-Punkt-3 + DeepSeek-Punkt-2c) | Teilweise übernommen, in v0.8.2 zweistufig präzisiert: **EC Registry** mechanische Klassen-Trennung wie geplant (`RuntimeLifecycleStore` als eigene Klasse in `Gepetto/EC/registry/`, plus Cross-DB-Import-Guard). **MK Governance** ohne neue Klasse: `GovernanceTooling` wird um `set_workspace_root` erweitert; Schutz über Import-Guard-Test (`Gepetto/EC/router/**` darf nicht importieren). Begründung in v0.8.2-Patch: kein konkreter MK-Konsumenten-Anlass für Klassen-Mehrkosten heute; im Solo-Operator-Kontext liefert Import-Guard gleichwertige Sicherheit. | §2.5, AP-1, AP-2, AP-7 |
| **Triangle Pass 2 — Safety Ceiling Re-Evaluation-Trigger** (ChatGPT) | **abgelehnt** mit Operator-Begründung 2026-05-01: YAGNI-on-YAGNI in Solo-Operator-Konzept. Wenn Multi-User kommt, kommt komplettes Multi-User-Konzept mit eigener Schwachstellen-Analyse — nicht punktuelle Vorausschau. | — |
| **Triangle Pass 2 — M²-Pfad-Vorschau-Hinweis** (DeepSeek-Punkt-2b) | **abgelehnt:** Vorausschau-Kommentare zu Target-Architecture-Migration sind Spekulation, solange die Migration nicht entschieden ist. | — |
| ChatGPT Detail 5.5 | Preview als POST mit JSON | Übernommen | §2.4, AP-6 |
| ChatGPT Detail 5.6 | Idempotenz als harte Regel | Übernommen — Querschnittsregel | §2.4, §2.5, AP-6, AP-7 |
| ChatGPT Detail 5.7 | Correlation-IDs | Übernommen — Querschnittsregel + Smoke-Test | §2.4, AP-6, AP-7 |
| ChatGPT AP-Split | AP-11 in 11a/b/c/d | Übernommen | AP-11a..d |
| DeepSeek 3.4 | SQL-Comment für Ollama-Migration | Übernommen | AP-11c |
| DeepSeek 3.5 | Code-Comment für `fc_parser` | Übernommen | AP-2 |
| DeepSeek 3.6 | Manuelle service.yaml-Bereinigung explizit | Übernommen | AP-11d |
| DeepSeek R7 | Schema-Drift-Check vor Migrations | Übernommen | AP-1, AP-2 |
| Gemini Detail | S2 Stale-State-Cleanup beim Start | Übernommen | §2.5, AP-7 |
| **ChatGPT Pass 3 — AP-11c Titel-Widerspruch** | Übernommen — AP-Titel präzisiert auf „Drop policy_role + cleanup orphan Ollama rows“. `active_profile_id` wird nicht gedroppt (war Tippfehler/Restbestände aus früherer Iteration). Smoke #12 und Commit-Message waren bereits korrekt. | AP-11c |
| **ChatGPT Pass 3 — `runtime_status` Canonical-State-Mapping** | Übernommen — explizite Migration-Mapping-Tabelle (`idle→OFF`, `loading→LOADING`, NULL→OFF), Werteliste abgeschlossen auf `{OFF, LOADING, RUNNING, ERROR}`, Tests erzwingen kein-lowercase. | AP-2 |
| **ChatGPT Pass 3 — Ollama-Delete-Precondition** | Übernommen — Reference-Check (grep auf Code/YAML/JSON nach `runtime_profile_id`-Werten + Ollama-Pattern) vor DELETE. Bei Treffer: AP-11c stoppt. | AP-11c |
| **ChatGPT Pass 3 — `ClientRuntimeStatusDTO` Feldliste schärfen** | Übernommen — explizite Feldliste in AP-4 (`client_id`, `display_name` read-only, `active_profiles[]`); keine Governance-Felder; Klartext in §2.5 „read-only-View für UI-Anzeige/Gating“. | §2.3, §2.5, AP-4 |
| **ChatGPT Pass 3 — Operator Responsibility Note** | Übernommen — §2.7 S3 Mitigation erweitert um Klartext: Operator kann jeden erreichbaren Root zuweisen, Boundary ist der per-Client-Root selbst, kein globales Maximum. | §2.7 S3 |
| **ChatGPT Pass 3 — Soft-Guard 409 für parallele Starts** | **abgelehnt** — ChatGPTs Vorschlag eines `allow_parallel=true`-Override-Flags ist Backend-Single-Active-Logik mit Override, also genau das, was Operator-Veto 2026-05-01 ablehnt. ChatGPTs alternative Formulierung („Non-UI callers may start multiple profiles“) als Klartext-Block in §2.5 übernommen — ohne Soft-Guard, mit Hardware-Capacity-Check als Sicherheits-Backstop. | §2.5 (Klartext) |
| **ChatGPT Pass 3 — AP-2 in Sub-Checkpoints splitten** | **abgelehnt** — AP-2 ist thematisch kohärent (alles EC Registry Schema-Setup); ein Split AP-2a/2b wäre Bürokratie. | — |
| **ChatGPT Pass 3 — TA v1.2 Formulierung schärfen** | **teilweise abgelehnt** — ChatGPTs erste Hälfte (`define, mutate, or reinterpret policy`) wurde vom Operator schon zuvor explizit gegen die schon-akzeptierte Formulierung verworfen. ChatGPTs zweite Hälfte (Write-Access-Klarstellung) wird in TA v1.3 übernommen. | TA v1.3 (separate Mini-Task) |
| **Operator-Plausibilitäts-Lauf 2026-05-01 — Lifecycle-Owner je-Profile statt je-Client** | Operator-Korrektur: Lifecycle-Spalten wandern aus `governance.db.clients` (drei `active_runtime_*`-Spalten) nach `registry.db.runtime_instances` (`runtime_status` Werteliste-Erweiterung + `runtime_status_since`). `ClientRuntimeStateStore` umbenannt zu `RuntimeLifecycleStore` und in `Gepetto/EC/registry/` verschoben. Begründung: zukunftsfähig für Multi-LLM-pro-Device (sehr leistungsstarke Hardware kann mehrere Modelle parallel laden). Owner-Trennung sauber (MK = Trust+Boundary; EC Registry = Profile+Lifecycle). | §2.2, §2.5, AP-1, AP-2, AP-7, AP-9 |
| **Operator-Plausibilitäts-Lauf 2026-05-01 — Single-Active-Invariante UI-only** | Operator-Korrektur: „Ein Profil pro Client gleichzeitig aktiv“ bleibt UI-state-machine (Start-Button-Disable). Backend (S2) kennt **kein** Enforcement — schreibt jeden Lifecycle-Wert. Lockerung später per UI-Anpassung ohne Schema-Migration. Pragmatisch über TA-Reinheit gestellt. | §2.5, AP-7, AP-8, AP-9 |
| **Operator-Plausibilitäts-Lauf 2026-05-01 — TA §11/§6 Klarstellungs-Bedarf** | Coding-Invariants-Check Inv #4 hat aufgedeckt, dass TA §11 („EC services MUST NOT call MK directly“) und §6 („M² enforced System Governance“) im Wortlaut zu strikt sind. Heutige Praxis und Concept v0.6: EC liest MK-Daten über eng definierte Repository/Read-Interfaces, ohne Policy-Decisions zu treffen. Operator-Entscheidung: TA wird auf v1.2 angehoben mit Klarstellung „EC darf MK-Daten über eng definierte Repository-/Read-Interfaces konsumieren, aber keine Policy-Entscheidung selbst definieren“. Mini-Task außerhalb BL-051. | (TA v1.2 als separate Mini-Task) |
| **Operator-Plausibilitäts-Lauf 2026-05-02 — Repository-Surface in MK pragmatisch** (ChatGPT-Pass-5 akzeptiert, DeepSeek-Pass-4 ⚠️) | DeepSeek warnt vor Aufweichung der mechanischen Trennung in MK; ChatGPT akzeptiert Import-Guard als gleichwertig im Solo-Operator-Kontext. Operator-Resolution: keine `ClientGovernanceStore`-Klasse in AP-1; `GovernanceTooling.set_workspace_root` plus Import-Guard. EC Registry-Trennung bleibt mechanisch wie geplant. Vollständige `GovernanceTooling`-Aufteilung als Catch-Up BL-05V für den Fall dass mehrere konkurrierende MK-Schreibflächen real entstehen. | §2.2, §2.5, AP-1 |
| **ChatGPT-Pass-6 (2026-05-02) — 5 Mini-Fixes vor AP-1** | Übernommen ohne Diskussion: (1) `bootstrap --check` Phantom-Befehl entfernt; (2) `inspect-schema` Subcommand neu in AP-1 implementiert (CLI-Erweiterung); (3) `pre_fill_workspace_root_bl051(dry_run=True)` Default-True; (4) `workspace_root = NULL` semantisch geklart als „kein Zugriff“; (5) §9 Handoff bereinigt von v0.6/TA-v1.2-Drift. | Header v0.8.3-Patch, AP-1 What-changes + Verification, §2.5, §6 R10, §9 |
| **Gemini-Pass-1 (2026-05-02) — Punkt 1: Import-Guard als Anti-Pattern** | **abgelehnt** mit zwei Begründungen: (a) Import-Guard verifiziert die Architektur, ist nicht die Architektur — das Konzept-Pattern entspricht legitimer Test-Praxis. (b) Python-Importe sind statisch; ohne `from ...import GovernanceTooling`-Statement ist die Klasse nicht im Namespace, kein „Dependency-Injection-Leck“ möglich. Plus: ChatGPT-Pass-5 + DeepSeek-Pass-4 hatten den Trade-off bereits verhandelt. | — |
| **Gemini-Pass-1 (2026-05-02) — Punkt 2: Single-Active als Race-Condition** | **akzeptiert in eng** als Klarstellung in §2.5: `runtime_instances.port` ist eindeutig pro Profile, Bind-Konflikt schlägt mit `address already in use` sauber fehl. Konzept-Substanz unverändert (UI-only-Enforcement bleibt), aber Port-Kollision-Edge-Case explizit dokumentiert statt implizit über „Runtime-Capacity-Check“ abgehandelt. | §2.5 Single-Active-Invariante |
| **Gemini-Pass-1 (2026-05-02) — Punkt 3: `active_profile_id` Split-Brain** | **abgelehnt** mit Faktenklage: Spalte ist heute 7/7 NULL (IST-Analysis §3.6.1) und hat **keinen produktiven Reader**. Ein „Split-Brain“ erfordert mindestens zwei Datenquellen mit konkurrierenden Werten; eine immer-NULL-Spalte ist eine schlafende Karteileiche, kein Konflikt. BL-05W klärt sie thematisch fokussiert, nicht innerhalb von BL-051 erzwungen. | — |
| **Gemini-Pass-1 (2026-05-02) — Punkt 4: Workspace-Root-Wechsel-Race auf Pending Writes** | **akzeptiert** als neue Workflow-Regel in §2.5: Pending-Writes des betroffenen Clients werden bei Workspace-Root-Wechsel ebenfalls invalidiert (status → `rejected_workspace_change`, Payload gelöscht). Bereits laufende `WriteExecutor`-Operationen schließen ihren atomaren File-Write ab; folge-Operations greifen auf neuen Root via `check_access`-Re-Check. Hartes Abbrechen wäre Race gegen Filesystem ohne Sicherheitsgewinn. | §2.5 Workspace-Root-Wechsel |
| **Gemini-Pass-1 (2026-05-02) — Punkt 5: TA v1.3 als „Legalisierungs-Hack“** | **abgelehnt** mit zwei Begründungen: (a) TA-Updates auf Basis konkreter Implementierungs-Erkenntnisse sind genau der Sinn von Lifecycle-Step 4b (Coding Invariants Check); TA reagiert auf Realität. (b) S1 ruft `MKStore.list_clients` und `GovernanceTooling.set_approval` schon seit BL-046 Slice 1 — das ist nicht neu durch BL-051. Eine Architektur-Änderung dort (HTTP-API zwischen EC und MK, neuer Service) wäre viele Stunden Aufwand ohne Lösung eines konkreten Sicherheits-Problems. | — |
| **Coding-Invariants-Check Inv #3 (Observable Encapsulation)** | Audit-Event-Spec bewusst auf Eis bis Epoptis-Konzept existiert. `NEEDS-EPOPTIS-CONTRACT` als akzeptable Antwort gemäss `Coding_Invariants.md` v1.0. | §2.5, AP-7 |

---

## 9. Handoff

**Vor v0.8.3-Persistierung als v1.0 (separate Mini-Tasks, keine APs von BL-051):**

1. **TA-v1.3-Mini-Task** — dieser Mini-Task ist nicht mehr offen (TA wurde 2026-05-01 auf v1.3 angehoben mit EC↔MK Read+Write-Klarstellungen). ✅

2. **BacklogMaster-Anpassung** — v0.37.0 (2026-05-02) reflektiert v0.8.3-Stand: BL-049 als MERGED INTO BL-051 AP-5 dokumentiert, BL-051-Detail-Card synced, BL-05V (`GovernanceTooling`-Aufteilung) als Catch-Up-Item neu angelegt. ✅

3. **IST-Analysis Update** — noch offen: §8.10 muss die v0.8.2/v0.8.3-Repository-Surface-Pragmatismus reflektieren (Import-Guard statt `ClientGovernanceStore` in MK; `RuntimeLifecycleStore` in EC bleibt). Plus §8 OPEN-Einträge weiter pflegen.

**Für den Folge-Chat (v0.8.3 → v1.0 Persist + Branch-Status prüfen + AP-1-Start):**

1. **Was vorliegt:** v0.8.3 Concept (dieses Artefakt) post-Repository-Surface-Pragmatismus + ChatGPT-Pass-6 Mini-Fixes + Gemini-Pass-1 Resolutions. Alle 15 Open Questions resolved, alle Triangle-Plätze (3 Reviewer x 4-6 Passä) integriert oder mit dokumentierter Begründung abgelehnt. Coding-Invariants-Check ausgeführt (siehe §10). 14 APs mit AP-11-Split in 11a/b/c/d. Repository-Surface-Disziplin **zweistufig** (v0.8.2): EC Registry mechanisch in eigener Klasse `RuntimeLifecycleStore` plus Cross-DB-Import-Guard; MK Governance über Import-Guard auf bestehender `GovernanceTooling`. Lifecycle-State je-Profile (`runtime_instances.runtime_status`) zukunftsfähig für Multi-LLM-pro-Device. Single-Active-Invariante als UI-state-machine plus Port-Kollision-Klartext. Workspace-Root-Wechsel-Workflow inkl. Pending-Write-Invalidation. AP-1-Verification auf real existierende CLI-Subcommands gestellt.

2. **Was offen ist:**
   - IST-Analysis v1.4 → v1.5 Sync mit v0.8.3-Repository-Surface
   - Persist als `workspace/BL-051_Concept.md` v1.0
   - Branch-Status prüfen (`feature/bl-051-governance-workspace-runtime` ist offen, push-getrackt)
   - AP-1 starten

3. **Relevante Dateien:**
   - Concept (working): `workspace/BL-051_Governance_Workspace_and_Run_Developmentconcept.md` v0.8.3 (dieses Artefakt; wird in Step 5 als `workspace/BL-051_Concept.md` v1.0 persistiert)
   - Faktenbasis: `workspace/BL-051_IST_Analysis.md` v1.4 (→ v1.5 mit v0.8.3-Sync)
   - Process Spec: `workspace/Governance_Process.md` v2.0 (persistiert in AP-12; supersedes `workspace/Finished/BL-046_Governance_Process_v1.0.md`)
   - Charter: `workspace/BL-046_Charter.md` v0.8.0
   - Quality Gates: `workspace/Target_Architecture.md` v1.3, `workspace/Coding_Invariants.md` v1.0
   - Backlog: `workspace/BacklogMaster.md` v0.37.0

4. **Test-Baseline:** 1040 grün auf `master @ c456830`. Branch: `feature/bl-051-governance-workspace-runtime`. Last tag: `v1.53.0`. Nach BL-051 Closure: `v1.55.0`.

### Catch-Up-Backlog (entsteht bei AP-14)

- **BL-05V** (`GovernanceTooling`-Aufteilung) — v0.8.2-Patch: separate `ClientGovernanceStore`-/`MigrationTooling`-Klassen aus `GovernanceTooling` extrahieren, falls real mehrere konkurrierende MK-Schreibflächen entstehen oder das `GovernanceTooling` zu fett wird (~600+ Zeilen). Trigger-Bedingung dokumentieren, sonst nicht aktivieren (YAGNI-Disziplin).
- **BL-05W** (Legacy Profile-Binding Retire) — `active_profile_id` + CLI `client set-profile` Klärung
- **BL-05X** (Storage Consolidation) — JSONL → SQLite einheitlich
- **BL-05Y** (DTO Discipline Hook) — Pre-commit-Hook
- **BL-05Z** (fc_parser Backfill) — Spalte produktiv befüllen + Konsumpfad

### Breakout Sessions

Falls Coding-Invariants-Check eine Frage aufwirft, die einen eigenen Analyse-Zyklus braucht: Breakout in eigenem Chat, Naming `BL-051x` oder `BL-051Cx`, Result via Handoff zurück. Kein eigener Branch (BL-051 hat noch keinen).

---

## 10. Coding-Invariants-Check

Durchgeführt 2026-05-01 als Operator-Plausibilitäts-Lauf gegen `workspace/Coding_Invariants.md` v1.0. Verdicts gemäss §2.2 dort: ✅ PASS / ⚠️ PARTIAL / ❌ FAIL / 🟦 N/A.

| # | Invariant | Verdict | Notes / Rationale |
|---|-----------|:-------:|-------------------|
| 1 | Interface First | ✅ | DTO-Schichten an allen UI-Konsumboundaries (§2.3): `GovernanceClientDTO`, `WorkspaceRootChangePreviewDTO`, `RuntimeProfileDTO`, `ClientRuntimeStatusDTO` (mit `ActiveProfileDTO`-Liste), `RuntimeStatusUiDTO`. UI konsumiert nur DTOs aus `dtos/ui/`-Paketen, nie interne Pydantic-Klassen. AP-3 + AP-4 bauen DTO-Scaffolds als erste Phase-2-Aktion vor UI-Migration in AP-8/9/10. K4/K5 in §3 sind exakte Drift-Beispiele, die das Concept fixt. |
| 2 | Semantic Ownership | ✅ | Owner-Trennung sauber implementiert (§2.2 Tabelle): MK Governance besitzt Trust + Workspace-Boundary in `governance.db.clients` via `GovernanceTooling` (mit Import-Guard-Schutz). EC Registry besitzt Profile-Definition + Runtime-Lifecycle in `registry.db.runtime_instances` via `RuntimeInstanceStore` + `RuntimeLifecycleStore`. v0.8.2-Patch: zweistufige Repository-Surface-Strategie (Klassen-Trennung in EC, Import-Guard in MK) reflektiert die unterschiedliche Konsumenten-Lage — EC hat neuen Konsumenten S2, MK nicht. |
| 3 | Observable Encapsulation | ✅ | Audit-Event-Spec bewusst auf Eis bis Epoptis konzipiert ist. `NEEDS-EPOPTIS-CONTRACT` als akzeptable Antwort gemäss `Coding_Invariants.md` v1.0 §1. Concept dokumentiert in §2.5 (Stale-State-Cleanup) und AP-7 (Bootstrap-Cleanup), wo Audit-Events emittiert werden; Schema folgt mit Epoptis-BL. |
| 4 | No Cross-Domain Shortcuts | ⚠️ | Concept v0.8.2 manifestiert die heutige Praxis: EC-Services lesen MK-DB direkt (S1 über `MKStore` und `GovernanceTooling`, plus historisches `MKStore.governance_authorized` in M²-Endpoints). Das ist seit langem etabliert, aber wortwörtlich gegen TA §11 „EC services MUST NOT call MK directly“. **Operator-Resolution:** TA wird auf v1.3 angehoben mit Klarstellung „EC darf MK-Daten über eng definierte Repository-/Read-Interfaces konsumieren, aber keine Policy-Entscheidung selbst definieren“, plus Write-Access-Klarstellung. Concept v0.8.2 ist nach TA-v1.3 sauber. AP-1 erweitert die etablierte `GovernanceTooling`-Surface um `set_workspace_root` — konsistent mit der bestehenden Pattern. |
| 5 | Adapter at Boundaries | ✅ | Spark-Agent-HTTP-Calls aus S2 laufen über bestehende Adapter; keine Inline-HTTP-Calls in Business-Code. Concept fügt keine neuen externen Systemzugriffe hinzu. AP-11c entfernt sechs DB-Referenzen auf Ollama, deren tatsächlicher Adapter-Pfad korrekt im Spark Agent liegt — verbessert die Lage. |
| 6 | Thin Orchestration | ✅ | M² wird **dünner** (PolicyEngine retired, Step 3 entfernt, AP-11). S2 als Router gewinnt eine kleine neue Verantwortung (Lifecycle-State-Writer), aber das ist Routing-Lifecycle, nicht Domain-Logik. **Single-Active-Invariante NICHT in S2 enforced** — bleibt UI-state-machine, weil Backend-Enforcement gegen Multi-LLM-Zukunft-Flexibilität arbeitet (Operator-Korrektur). |
| 7 | Local Cohesion | ✅ | `GovernanceTooling` (Trust + Workspace-Root, mit Import-Guard gegen falsche Konsumenten), `RuntimeInstanceStore` (Profile-Definition), `RuntimeLifecycleStore` (Lifecycle-State, mit Methoden-Kapselung-Test) haben je eine klare Verantwortung. Bestehender `MKStore` schrumpft auf Read-Aggregat-Rolle. v0.8.2: Aufteilung von `GovernanceTooling` in mehrere Klassen ist als Catch-Up BL-05V notiert, nicht als BL-051-Scope. |
| 8 | Deterministic Contracts | ✅ | §2.4 Querschnittsregeln: Idempotenz für alle PUT/POST-Endpoints (gleicher Payload → keine Side-Effects), Correlation-ID-Propagation über `X-Correlation-Id`, Schema-Drift-Check vor Migrationen. Endpoint-Verträge mit Pydantic-DTOs typed. Sub-Aspect Idempotenz erfüllt; Smoke #4 + #15 verifizieren explizit. |
| 9 | Replaceable Implementations | ✅ | Workspace-Root als per-Client DB-Spalte (statt YAML/ENV/MCP-Drift) macht den Pfad replaceable per DB-Update ohne Code-Änderung. Per-Client-Granularität ermöglicht Multi-Drive-Szenarien. Lifecycle als per-Profile-Property ermöglicht Multi-LLM-Zukunft ohne Schema-Migration. Keine Hardcodes. |
| 10 | Architecture Before Convenience | ✅ | Concept v0.6 ist das Gegenteil von Convenience — es löst K1–K5 strukturell statt sie zu patchen. Triangle Pass 2 hat Repository-Surface von kulturell auf mechanisch verschärft. Operator-Plausibilitäts-Lauf hat Lifecycle-Owner zukunftsfähig je-Profile statt convenience-easy je-Client. Operator-Veto gegen Safety Ceiling ist YAGNI-Disziplin. Single-Active-UI-only ist die einzige Convenience-Konzession (statt Backend-Enforcement gegen TA-Reinheit), explizit dokumentiert in §2.5 und Triangle-Log. |

**Zusammenfassung: 9× ✅, 1× ⚠️, 0× ❌, 0× 🟦.** Das einzige PARTIAL (Inv #4) hat eine dokumentierte Operator-Resolution über TA-v1.2-Mini-Task vor BL-051-AP-1. Concept v0.6 ist nach TA-v1.2 sauber gegen alle 10 Invarianten.