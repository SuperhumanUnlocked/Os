# BL-065 — Test-Suite Audit & Cleanup

**Arbeitskonzept v1.0** · operativ · Bootstrap-Orientierung für neue Chat-Instanz
`Type: TEST/REF · Scope: CROSS · Size: L (XL-Risiko) · Branch: feature/bl-065 (Sammel)`

Test-Suite verschlanken & lesbar machen: tote Tests raus, Schicht-Redundanz konsolidieren, Verantwortlichkeit dokumentieren. **Nicht** „weniger Tests", sondern lesbare Verantwortung. Berührt nur Tests, kein Produktivcode.

---

## 1. Regelwerk (unveränderlich)

**Phasen-Achsen:**
- **P1** = Test↔Code (lokal, file-rein): tote Tests + Hygiene + Schnitt. Trifft keine Redundanz-Entscheidung, erntet aber P2-Kandidaten in die Coverage Map / Observation Ledger (kein Drop).
- **P2** = Test↔Test (cross-reference, pfad-basiert): Schicht-Redundanz-Entscheidung auf der in P1 vorbefüllten Coverage Map.
- **P3** = nur Befund-Register. Hardening-Umsetzung erst nach Komplexitäts-Entscheid (§3). Logik je AP identisch (Analyse→Vorschlag→Triangle→Reparatur), ob Folge-AP oder eigenes BL.

**Asymmetrie P1/P2:** P1 schneidet (file-rein), P2 entscheidet Redundanz (cross-file). P1 erntet P2-Material beim ohnehin nötigen semantischen Lesen mit — kein Redundanz-Drop, bevor der ganze Pfad gelesen ist.

**Test Responsibility Model** — jeder Test trägt eine Schicht:

| Layer | Verantwortung |
|---|---|
| L1 | Unit / pure logic |
| L2 | Domain-Contract / DTO / Result |
| L3 | Router / Orchestrierung |
| L4 | Adapter / HTTP-MCP-Wire |
| L5 | Integration / Workflow |
| L6 | Regression-Pin / historischer Bug |

Redundanz *zwischen* Schichten ist nicht automatisch Redundanz (gleiche Assertion, anderer Schutzauftrag). Drop nur, wenn der Schutzauftrag auf gleicher/höherer Schicht erhalten bleibt.

**Dead-Trigger Drop — alle 5:** (1) Prod-Konsument weg · (2) Route/API-Surface weg/retired · (3) kein UI/Worker/MCP/HTTP-Pfad nutzt die Semantik · (4) kein Folge-BL braucht den Pin als Übergangsschutz · (5) Name/Docstring/Assertion beweist *diesen* toten Pfad. Grep ist notwendig, nicht hinreichend (UI/Config pytest-blind).

**Redundanz Drop — alle 4:** (1) gleiche Verhaltensregel · (2) gleiche Schicht · (3) gleicher Failure-Mode inkl. Setup/Fixture-Äquivalenz · (4) benannter kanonischer Replacement-Test. Sonst konsolidieren via Parametrisierung (Edge-Cases auf Logik-Schicht, Wire-Test auf 1-Pfad-Durchstich ausdünnen).

**Mutations-Frage pro Drop:** „Welche Codeänderung fängt dieser Test, und fängt der Replacement sie auch?" Keine Antwort → behalten. **Im Zweifel: behalten.**

**Kommentar-Hygiene (P1, subtraktiv, risikolos):** Kommentare = Orientierung für AI-Leser (Claude/lokales LLM), nicht für Compliance-Auditor. Raus: Was-Kommentare (Code-Dopplung), Regulierungs-Ballast. Behalten/knapp: das *Warum*. V1.4-Header bleibt. Fehlende Orientierung → Ledger, nicht nachdokumentieren.

**Grenzen:** Keine >1000-LOC-Splits in P1/P2 (→ BL-066). Coverage in P2 nur konsolidierungs-absichernd; echte Lücken → additiver Abschluss-Pass.

---

## 2. Pflicht-Artefakte (kein Drop ohne)

- **Deletion Ledger** — pro Drop: Datei · Test · Klasse · Grund · Evidence · Replacement · Layer · Risiko · Operator-OK.
- **Canonical Coverage Map** — pro WL-Pfad: „Verhalten X kanonisch in Datei Y / Test Z auf Layer N."
- **Observation Ledger** — Befunde außerhalb der laufenden Phase: Datei · Test · Tag (`→P2`/`→Coverage`/`→BL-066`) · Ein-Zeilen-Grund. Notiz, keine Aktion. Aufnahme nur mit Tag + Grund.

---

## 3. AP-Plan (Untercluster wegen Tool-Budget)

**Schnitt-Regel:** ≤ ~8 Files oder ~2000 LOC pro AP; Riesen (>1000 LOC) solo. Bei Budget-Druck weiter splitten — Gate dokumentiert Stand. Pro AP: Analyse (inkl. P2-Kandidaten-Ernte in die Coverage Map) → Abstimmung → file-reine Commits → Full-Suite-Gate → Netto-Bilanz → Ledger.

**AP-0:** Branch `feature/bl-065` anlegen · Backlog-Eintrag reklassifizieren · Coverage-Baseline + Suite-Laufzeit messen (pytest-cov).

**Phase 1 — Test↔Code, Hotspots zuerst:**

| AP | Untercluster | Files | LOC |
|---|---|---|---|
| 1 | file_service · MCP-Tools (reads/multi/search/tree/writes/delete/edit) | 7 | ~1100 |
| 2 | file_service · mcp_governance (JIT-freshness Dead-Trigger-Verdacht) | 1 | 947 |
| 3 | file_service · DTO-Tests (4×) | 4 | ~1610 |
| 4 | file_service · Core (file_ops/write_executor/path_resolver/client_settings/bootstrap/startup) | 6 | ~2070 |
| 5 | file_service · ops_authz + ops_sessions_wire | 2 | ~790 |
| 6 | file_service · http_adapter (Riese) | 1 | 1410 |
| 7 | file_service · workspace_root_per_client (Riese) | 1 | 1393 |
| 8 | M2/flow · router_read/write/poll/skeleton | 4 | ~1940 |
| 9 | M2/flow · confirmation_hub/action_registry/operation_result/validation/pending_store | 5 | ~1660 |
| 10 | M2/tests (8×, AP-Titel-Pins prüfen) | 8 | ~2200 |
| 11 | M2/identity + policy | 3 | ~800 |
| 12 | router · api/bootstrap/config/health (api_clients/heavy_status/profiles/bootstrap/config_loader/health) | 6 | ~2030 |
| 13 | router · Sprint-2-Altlast (chat_integration/engine/ollama/ollama_lifecycle) + dtos/dto_factory/ui_param/s2_registry | 8 | ~2700 |
| 14+ | redundanz-arme Cluster: je 1 AP pro Cluster (workerbee, registry, MK, persistence, config+tests); worker_loop 1278 solo | — | — |

**Phase 2 — Test↔Test, Kern WL-2 + WL-3:**

| AP | Inhalt |
|---|---|
| P2-a | WL-2 Write: in P1 vorbefüllte Coverage Map prüfen, fehlende Schichten nachlesen → Redundanz-Befund |
| P2-b | WL-2 Reparatur: Konsolidierung, file-reine Commits, behaltende Seite vor Drop |
| P2-c | WL-3 Poll: lesen → Befund |
| P2-d | WL-3 Reparatur |
| P2-e | Coverage-Abschluss-Pass (additiv, aus Register) |

**Gate nach WL-3 (Scope-Entscheidung):** hoher Netto-Effekt → WL-1/4/5/6 als BL-065b · mäßig → zurück zu BL-071.

**Stop/Go nach P1-Hotspots & jedem WL-Pfad:** Suite grün · Netto-Bilanz · Ledger komplett · Coverage Map aktuell · Operator-OK. Unsicherheit steigt → Fallback report-only.

**Phase 3 & Hardening-Entscheid (nach P2):** Qualitäts-Findings aus dem Observation Ledger bewerten. **Wenige/simpel** → Folge-APs in BL-065 (Sammel-Branch trägt sie). **Viele/komplex** → eigenes BL (saubere Erfolgs-Klammer — Hardening ist umschreibend, nicht subtraktiv, verwässert sonst die Drop-Bilanz). Jeder Hardening-AP thematisch: ein Schwerpunkt komplett, Analyse → Vorschlag → Triangle → Reparatur.

---

## 4. Baseline & Metriken

Gate = **Full-Suite grün** + Netto-Bilanz pro AP (`X gedroppt, Y ergänzt → netto Z` + Datei-Liste). Erfolg gemessen an Vorher/Nachher: **Branch-Coverage %** (stabil = sauber geschnitten, Abfall = zu tief) + **Suite-Laufzeit**. Start-Baseline (2026-06-07): **1880 grün · Branch-Coverage 69 % · 40,75 s** (8646 Stmts / 2210 Branches). Mess-Setup: `--cov=Gepetto` + `.coveragerc` (branch=True; tests/conftest/venv omit) — Nachher-Pass mit identischem Setup.

---

## 5. Redundanz-Watchlist (P2-Eingang)

| ID | Pfad | Schichten | P2 |
|---|---|---|---|
| **WL-2** | Write/Delete/Edit | mcp_writes/delete/edit · router_write · write_executor · http_adapter | **Kern** |
| **WL-3** | Poll/Pending | router_poll · confirmation_hub · pending_store · startup_maintenance · mcp_governance | **Kern** |
| WL-1 | Read | mcp_reads/multi/search/tree · router_read · granular_actions | später |
| WL-4 | DTO-Contract | dtos_ui ×2 · 3 Wrapper · dto_factory · ui_param_schema · dtos_ui_profiles · dto_discipline | später |
| WL-5 | Profiles-API | api_profiles · profiles_api · ap10_m2_routing | später |
| WL-6 | /ops/* Wire | ops_authz · ops_sessions_wire · http_adapter · workspace_root_per_client | später |

---

## 6. Phase-0 Map (Orientierung, abgeschlossen)

87 Files, ~32.700 LOC, 0 Skips/xfails (alles aktiv → semantisch lesen, nicht greppen).

| Cluster | Files | LOC | |
|---|---|---|---|
| EC/file_service | 22 | ~9.300 | Hotspot |
| M2 (flow/identity/policy/tests) | 20 | ~6.600 | Hotspot |
| EC/router | 14 | ~4.700 | Cutover-Pin + Sprint-2-Altlast |
| EC/workerbee | 9 | ~3.500 | redundanz-arm |
| persistence | 5 | ~2.800 | redundanz-arm |
| MK/governance | 7 | ~2.300 | redundanz-arm |
| EC/registry | 7 | ~2.600 | redundanz-arm |
| tests + config | 2 | ~780 | isoliert |

Schwergewichte >800 LOC: http_adapter 1410 · workspace_root_per_client 1393 · worker_loop 1278 · mcp_governance 947 · registry/store 890 · confirmation_hub 852 · router_write 828.

---

## 7. Handoff & Chat-Übergabe

Bei abgeschlossenem AP/Teilaspekt oder wesentlicher Erkenntnis → **Handoff-Artefakt** aktualisieren (separates, kurzes Artefakt, kein Narrativ). Inhalt:
- **Bootstrap-Verweis:** dieses Konzept, master.md §6, BacklogMaster BL-065-Card.
- **Projektübersicht:** AP-Status (erledigt / offen / nächster), aktuelle Baseline (Test-Zahl + Coverage %), offene Entscheidungen, Stand der 3 Ledger.
- Token/AI-freundlich, nur Essenz.

---

## 8. Bootstrap (neue Instanz)

1. Lies: dieses Konzept · letztes Handoff · master.md §6 · BL-065-Card.
2. Tool-Setup: `git_set_working_dir path="D:\Lab" includeMetadata=True` · gepetto-access default · pytest: `.\Gepetto\venv\Scripts\python.exe -m pytest <dirs> -v --basetemp=C:\Temp\pytest-gepetto` aus `D:\Lab`.
3. Kein Code vor Freigabe. Mini-IST read-only vor Edits. Mirko committet.