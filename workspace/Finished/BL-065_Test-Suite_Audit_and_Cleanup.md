# BL-065 — Test-Suite Audit & Cleanup

**Arbeitskonzept v1.0** · operativ · Bootstrap-Orientierung für neue Chat-Instanz
`Type: TEST/REF · Scope: CROSS · Size: L (XL-Risiko) · Branch: feature/bl-065 (Sammel)`

Test-Suite verschlanken & lesbar machen: tote Tests raus, Schicht-Redundanz konsolidieren, Verantwortlichkeit dokumentieren. **Nicht** „weniger Tests", sondern lesbare Verantwortung. Berührt nur Tests, kein Produktivcode.

---

## 1. Regelwerk (unveränderlich)

**Drei Achsen (nicht zwei):**
- **Tot** (Dead-Trigger, alle 5) — relational zu „Bedarf": nichts braucht den Test mehr. Schnitt-Achse P1.
- **Redundant** (Drop, alle 4) — relational zu „Deckung": ein anderer Test deckt dieselbe Verhaltensregel auf gleicher/höherer Schicht. **Nur innerhalb eines Verhaltenspfads möglich** — der Redundanz-Graph ist block-diagonal (ein Write-Test und ein Profiles-Test sind strukturell unvergleichbar). 1880×1880 kollabiert auf „innerhalb jedes WL".
- **Wirksam** (das Substrat der anderen beiden, erste Klasse) — **lokal**, pro Test: fängt dieser Test überhaupt eine Mutation? Die Frage liegt schon unter jedem Redundanz-Drop (deckt der Replacement, was dieser fängt?) — Wirksamkeit verschmutzt die Bilanz also nicht, sie trägt sie. Als *eigenständige* Achse fängt sie zusätzlich, was Tot/Redundanz strukturell nicht sehen: ein lebender, einzigartiger, aber wertloser Test (assertion-los, übermockt, tautologisch).

**Phasen:** **P1** (Test↔Code, file-rein) ✓ abgeschlossen. Danach **eine Konsolidierungs-Phase** (vormals P2+P3, integriert): Redundanz + Wirksamkeit gemeinsam, weil beide beim selben Lesen anfallen. Zwei Tracks, weil die Achsen verschieden partitionieren (Detail §3).

**Ernte-Asymmetrie:** P1 hat Redundanz-Kandidaten in die Coverage Map geerntet (ohne Drop). Die Konsolidierungs-Phase erntet Wirksamkeits-Befunde beim ohnehin nötigen Lesen mit — kein Redundanz-Drop, bevor der ganze Pfad gelesen ist.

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

**Mutations-Frage (bidirektional):** Beim Redundanz-Drop defensiv: „Welche Codeänderung fängt dieser Test, und fängt der Replacement sie auch?" — keine Antwort → behalten (Keep-Guard). Aktiv pro lebendem Test: „fängt dieser Test überhaupt eine Mutation?" — keine → **Wirksamkeits-Befund** (nicht „unantastbar", sondern Wertlos-Kandidat: Assertion härten, Mock entfernen, oder Drop wenn anderswo wirksam gedeckt). **Im Zweifel beim Redundanz-Drop: behalten. Beim Wirksamkeits-Befund: notieren, nicht raten.**

**Verifikations-Protokoll (Wirksamkeits-Achse).** „Suite grün" ist gegen einen falschen Wirksamkeits-Drop blind — drum eine eigene, falsifizierbare Schranke statt Augenmaß:
- **Hand-Mutation = Pflicht-Gate vor jedem Wirksamkeits-Drop/-Fix.** Das vom Test benannte Verhalten in der Produktion absichtlich mutieren (lokal, nicht committed) → nur diesen Test laufen → **rot = wirksam, behalten** (Augenmaß lag falsch); **grün = der Test verfehlt seinen eigenen Vertrag → Drop/Strengthen.** Mutation zurück. Verifikation nie überspringen.
- **mutmut/cosmic-ray = Discovery-Sweep, fall-zu-fall.** Findet *ungeflaggte* Lücken (wertlos-aussehende Tests; Stellen wo kein Test eine Mutation fängt) — was die Hand-Mutation prinzipiell nicht sieht (sie feuert nur auf Verdächtige). Objektiver Trigger = Cluster-Dichte/Kritikalität: Hotspots (file_service, M2) ja; dünne Cluster (Track B) nein. Datengetrieben am Paket-Gate.

Hand-Mutation beweist „verfehlt *seine* Mutation", nicht „verfehlt alle" — für Drop-Entscheide der richtige Maßstab (mutiere, was der Test benennt). Triage-Signale: assertion-los, asserts-the-mock, übermockt-bis-failsicher, tautologisch.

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

**Phase 1 — Test↔Code, Hotspots zuerst (✓ abgeschlossen: 19 APs, 10 Cluster, 0 Test-Drops, 42 tote Importe, Baseline 1880 stabil):**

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

**Konsolidierungs-Phase — Redundanz + Wirksamkeit (integriert):**

**AP-Einheit = ein Verhalten = ein geschlossener Sub-Cluster** (alle Schichten genau eines Verhaltens). Analyse **und** Reparatur in derselben AP, ein file-reiner Commit, Full-Suite-Gate. Klein genug für Self-Containment, groß genug dass der Redundanz-Befund im Paket fällt (Partner nicht außerhalb). Ein Verhalten, nicht eine Datei (eine Datei allein hat den Partner nicht), nicht ein ganzer WL-Pfad (zu groß). Coverage-Map-Zeilen sind die vorab enumerierten Sub-Cluster.

Zwei Tracks (Redundanz relational → nur innerhalb Pfad; Wirksamkeit lokal → jeder Test):

*Track A — verwandte Pfade (Redundanz + Wirksamkeit), nach Dichte (Coverage-Map-Einträge: WL-2=9 · WL-3=7 · WL-6=6 · WL-4=4 · WL-1=2 · WL-5=2):*

| Paket | Verhalten | Geschlossenes Set (Schichten) |
|---|---|---|
| W-hash | target_pre_hash Lifecycle | router create-forward → executor approve-check → hub map (L3 / L3 / L3·L5) |
| W-purity | Edit-Purity no-mutation | file_ops L1 · router L3 · http_adapter L4 |
| W-decision | auto-vs-pending 200/202 + no-side-effect Wire | client_settings L3 · http_adapter L4 |
| W-dispatch | route_write Dispatch → file_ops | operation_router_write · write_executor L3 |
| (WL-3 Poll) | bei Poll-Eintritt aus Coverage Map schneiden | router_poll · confirmation_hub · pending_store · startup_maintenance · mcp_governance |
| R-gate | check_access existence/type **vor** session-gate | granular_actions L3·L5 · route_read L3 · MCP read-tools L4 |
| (WL-4/5/6) | datengetrieben nach Gate | — |

AP-Einheit = Pfad-Verhalten, nicht Datei; Files erscheinen mehrfach (http_adapter in W-decision/W-purity + WL-3 + WL-6) → pro Paket nur die zugehörigen Test-Klassen lesen.

*Track B — unverwandte Cluster (Wirksamkeit-only, kein Cross-Ref, per-File):* workerbee · registry · MK · persistence · config+tests (P1-belegt redundanz-frei: 0 WL-Einträge geerntet) **+** der einschichtige Read-Rest (7-action-Dispatch · meta-defensive-copy · diagnostics · edit_dry_run no-mutate, alle router_read-lokal → kein Partner). Hand-Mutation-Gate pro Drop wie überall; mutmut-Discovery hier *nicht* (dünn) — Findung über P1-Signale + Hand-Verifikation.

**WL-7-Kandidat:** `forward_*`-Familie (execution_router · ap10_m2_routing · messages_passthrough · dynamic_endpoint; S2/S5-Execution-Forward, gemeinsames httpx-Mock) — außerhalb WL-1–6, Observation-geerntet. Als Track-A-Paket führen oder fallen lassen — Entscheid bei Eintritt.

**Reihenfolge:** Track A nach Dichte (W-Pakete → Poll → Read/WL-4/5/6), Track B parallel/Filler.

**Gate nach jedem Paket:** Suite grün · Netto-Bilanz (Drop/Fix/Keep + Datei-Liste) · Ledger komplett · Coverage Map aktuell · Operator-OK. Unsicherheit steigt → Fallback report-only. Scope-Cut datengetrieben paketweise.

**Feststehende Entscheidungen (Triangle-Fragen aufgelöst):** (1) Wirksamkeit ist Substrat, kein separater Kontaminant — Bilanz bleibt sauber via getrennter Drop/Fix/Keep-Zählung. (2) Rigor kommt aus dem Verifikations-Protokoll (§1), nicht aus Augenmaß: Hand-Mutation als Pflicht-Gate, mutmut als fall-zu-fall-Discovery nach Cluster-Dichte. (3) **Alles in BL-065** — kein Ausweich-BL; volles Mutation-Testing hier erlaubt, Track B wird hier fertig.

---

## 4. Baseline & Metriken

Gate = **Full-Suite grün** + Netto-Bilanz pro AP (`X gedroppt, Y ergänzt → netto Z` + Datei-Liste). Erfolg gemessen an Vorher/Nachher: **Branch-Coverage %** (stabil = sauber geschnitten, Abfall = zu tief) + **Suite-Laufzeit**. Start-Baseline (2026-06-07): **1880 grün · Branch-Coverage 69 % · 40,75 s** (8646 Stmts / 2210 Branches). Mess-Setup: `--cov=Gepetto` + `.coveragerc` (branch=True; tests/conftest/venv omit) — Nachher-Pass mit identischem Setup.

---

## 5. Redundanz-Watchlist (P2-Eingang)

| ID | Pfad | Schichten | P2 |
|---|---|---|---|
| **WL-2** | Write/Delete/Edit | mcp_writes/delete/edit · router_write · write_executor · http_adapter | **Kern** |
| **WL-3** | Poll/Pending | router_poll · confirmation_hub · pending_store · startup_maintenance · mcp_governance | **Kern** |
| WL-1 | Read | mcp_reads/multi/search/tree · router_read · granular_actions | R-gate-Paket + Rest→Track B |
| WL-4 | DTO-Contract | dtos_ui ×2 · 3 Wrapper · dto_factory · ui_param_schema · dtos_ui_profiles · dto_discipline | später |
| WL-5 | Profiles-API | api_profiles · profiles_api · ap10_m2_routing | später |
| WL-6 | /ops/* Wire | ops_authz · ops_sessions_wire · http_adapter · workspace_root_per_client | später |
| WL-7? | S2/S5-Execution-Forward | execution_router · ap10_m2_routing · messages_passthrough · dynamic_endpoint (forward_*-Familie) | Kandidat |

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