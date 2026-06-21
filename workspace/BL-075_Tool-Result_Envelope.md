# BL-075 — Tool-Result Envelope & Governed Loop Control

**Concept Version:** 1.3 — Triangle-approved (2 Runden: ChatGPT + Gemini, beide Go), persistiert 2026-06-20 (aus Draft v0.3); v1.1/v1.2 = AP-1-IST-Refinement, v1.3 = AP-5-IST-Refinement (kein Re-Review)
**Date:** 2026-06-20
**Author:** Claude (IST + Draft)
**Type:** ARCH · Scope CROSS · Size L · Triangle-Pflicht: erfüllt
**Envelope-Linie:** bestehender `routed_results`-Vertrag → **BL-075** → BL-064. Läuft **vor** BL-026.

**v1.1-Refinement (AP-1-IST, 2026-06-20):** AP-1 auf reine Worker-Vertrags-Typen in `result_envelope.py` reduziert. IST-Befund: `failure_class`+`reason` sind auf `routed_results` schon First-Class; `terminal_scope` ist worker-policy-abgeleitet (gehört nicht zu S1/M²); der Worker leitet `failure_class` aus dem bereits vorhandenen `reason`-Token via data-driven `reason_map` ab → **kein S1-/`routed_results`-Eingriff in BL-075**. AP-7 zu **S1-Contract-Cleanup-IST** geschärft (zwei benannte Items), damit der S1-Wire nicht vergessen wird.

**v1.2-Präzisierung (AP-1-Vertragsentscheidungen, 2026-06-21):** Drei Feldentscheidungen gegen den Concept-Buchstaben festgelegt (Triangle-Input ChatGPT): (1) Boundary = **ein** kanonischer Member `WORKSPACE_BOUNDARY_VIOLATION`; Wire-Varianten in AP-2 via `reason_map` gemappt (verhindert Budget-Bypass eine Etage tiefer). (2) Legacy `status` bleibt 3-wertig; das neue 4-wertige `outcome` (`success`/`denied`/`error`/`rejected`) wird in AP-1 **additiv** eingeführt, derivations-gekoppelt an `failure_class` (kein frei setzbares Feld). (3) `RetryPolicy.reason` = `str`, kein `RetryReason`-Enum bis ein Konsument darauf schaltet. §3.1/§3.3/§3.5/§5/§6 entsprechend geschärft.

**v1.3-Schärfung (AP-5-IST, 2026-06-21):** Replace-Fläche von „nur empty_turns/identical migrieren“ auf die **ganze Fehler-Fläche** korrigiert (IST schlägt Konzept-Buchstaben). Drei Write-Domain-Member ergänzt: `write_failed` (Pending-Hub-`domain`-Bucket **und** sync `operation_failed`-Grab-Bag — ein Member, weil der Hub `reason_code` droppt und `domain` auf dem Poll-Pfad irreduzibel coarse ist), `write_integrity_error` (Target-Drift), `ownership_violation` (Anti-IDOR, task-terminal). `consecutive_errors` voll retired (kein Backstop, jeder Fehlerpfad typisiert); Rejected typisiert + task-terminal-kurzgeschlossen. §3.5/§5 entsprechend.

---

## 1. Context

Das Tool-Ergebnis, das der lokale Worker-LLM pro Turn sieht, ist heute informell und lossy: HTTP-Status mit Semantik vermischt, Fehlerklasse als Substring, `retryable` als überladener Boolean. Die Loop-Control darauf ist rein heuristisch + modell-kooperativ und gegen Boundary-Denials strukturell blind (BL-060-Burn). BL-075 hebt das Tool-Ergebnis auf einen typisierten, versionierten Vertrag und baut darauf eine server-seitige, autoritative Loop-Control.

**Konsumenten (σ-Pivot):** BL-026 erbt Taxonomie + `terminal_scope`; BL-064 adoptiert das Envelope-Muster (M²→S2/S5).
**Abgrenzung:** `correlation_id` = Owner BL-063; BL-075 nutzt lokal `trace_ref`.

---

## 2. IST-Befund (code-verifiziert, 2026-06-20)

**2.1 Datenfluss** — Worker (S5) ruft S1 direkt per HTTP (`worker_loop.execute_tool_call`), nicht über M²-OperationRouter. S1-Endpoints nutzen intern den Router + `routed_results`, rendern über `http_common.routed_read_to_http`.

**2.2 Envelope heute** — `ToolResultEnvelope`: `status` (`success`/`error`/`rejected`), `trace_ref`, `data`, `error_type`, `message`. Keine Fehlerklasse.

**2.3 Doppelter Signalverlust** — (a) `routed_read_to_http` rendert `outcome="denied"` → HTTP 403 mit `reason` (Token, z. T. prefixed `workspace_boundary_violation: …`), **ohne `failure_class`-Feld**. (b) `worker_loop.execute_tool_call` kollabiert jeden Nicht-200/202 in generischen `TOOL_HTTP_ERROR` und ignoriert den `reason` im Body. → Beide Hälften kollabieren zu **einem** worker-seitigen Fix (AP-2): der ACL liest den Body + leitet `failure_class` aus dem `reason`-Token ab, statt zu kollabieren. **Kein S1-Eingriff dafür nötig** (der `reason` liegt schon vor).

**2.4 `retryable`** advisorisch — keine Loop-Logik konsumiert es.

**2.5 Governance-Gap** — `StagnationTracker()` mit hartcodierten Defaults (`3/3/2`); `GovernanceBundle.Limits` trägt die `stagnation_detection`-Schwellen **nicht**; Grep: null Produktiv-Leser. Totes Config. **Card-Korrektur:** `worker_policy.yaml` ist **nicht NEU**.

**2.6 BL-060-Burn** — out-of-boundary 403 → `error`, `consecutive_errors=1`; eingestreuter Erfolg resetet; variierter Pfad entkommt `identical_calls`; Loop bis `max_turns=15`.

**2.7 Taxonomie-IST** — Resolver kennt vier Codes (`outside_client_root`, `invalid_path`, `root_missing`, `root_not_directory`), **kein `file_not_found`** → out-of-root immer als `outside_client_root` vor FS-Zugriff gestoppt; **kein „out-of-root not-found".** In-root `file_not_found` heute inkonsistent (Read-Gate `denied` / Write-Executor `error`). `DecisionStatus` enthält bereits `"error"`, Existenzprüfung sitzt im Gate → Solution B wäre Relabel, kein Gate-Refactor (→ AP-7).

**2.8 Bestehende Bausteine** — `routed_results.py` trägt `failure_class`+`reason` First-Class (bereits vorhanden, **kein BL-075-Edit**); `_REJECT_MESSAGES`-Keys = task-terminale Taxonomie; `make_rejected_envelope` schon „excluded from stagnation".

---

## 3. Design

### 3.1 Typisierter Vertrag (Envelope-Erweiterung)
`outcome` (success/denied/error/rejected) · `failure_class` (geschlossenes Enum) · `terminal_scope` (none/call/task) · `retry` (§3.3) · `remediation` · `schema_version` · `trace_ref`.

**Invarianten by-construction:** Die Taxonomie-Tabelle (§3.5) ist Single Source. Envelope-Konstruktion leitet `outcome`, `terminal_scope` **und** `retry` aus der `failure_class` ab — widersprüchliche Zustände (`task` + `retry.allowed=true`, oder `outcome` ≠ kanonisches Outcome der Klasse) sind nicht konstruierbar. `outcome` ist **kein frei setzbares Feld**: der Success-Pfad setzt `outcome=success` direkt, Fehler-Pfade leiten es aus der Klasse ab. Legacy `status` (3-wertig `success`/`error`/`rejected`) bleibt unberührt. Keine Konventions-Invariante, die brechen kann.

### 3.2 Single Anti-Corruption-Decode-Layer (AP-2)
Eine testbare Einheit mappt S1-Wire-Response → typisiertes Domain-Outcome; Modell-Projektion, Loop-Controller, Audit konsumieren das typisierte Objekt. **Data-driven (Code-Basis + governter Override, Schnitt-Entscheidung 2026-06-21):** Der ACL liest eine Datentabelle, keine prozedurale if/else-Map in der Decode-Funktion — das meint „nicht in ACL-Python". Die *bekannten* S1-`reason`s mappt eine modul-level `reason_map`-Basistabelle (Geschwister von `canonical_outcome`, AP-2); die governte `worker_policy.yaml` (§3.4) legt Override/Erweiterung additiv darüber (AP-3), sodass Ops neue S1-Gründe ohne S5-Redeploy mappt. `failure_class → terminal_scope` ist statische §3.5-Projektion (Code); `retry`/`budget` sind governance-tunebar (YAML).
**Kein S1-Eingriff nötig (IST v1.1):** der `denied`-403-Body trägt den `reason`-Token heute schon; der ACL leitet `failure_class` daraus ab. `terminal_scope` ist worker-abgeleitet, nicht S1/M²-eigen. Der saubere typisierte-`failure_class`-auf-dem-Wire ist bewusst aufgeschoben → AP-7 (Item a).
**Unknown-Fallback:** unbekannte Wire-Klasse → Sentinel `UNKNOWN`, behandelt als **Kompatibilitäts-Alarm** (§3.5), Audit feuert, kein Crash.

### 3.3 `retry`-Schema
`allowed: bool` · `kind: none|immediate|backoff|after_operator_action` · `max_attempts: int|null` · `backoff_ms: int|null` · `reason: str` (kein `RetryReason`-Enum bis ein Konsument darauf schaltet; Maschinensteuerung läuft ausschließlich über `failure_class`+`terminal_scope`+Policy).
`after_operator_action` ist **projektions-deskriptiv** (für Modell/User-Anzeige) — es hält den Worker-Loop **nie** am Leben. Der einzige sanktionierte Wait-State ist das bestehende Pending-Confirmation-202-Poll-Protokoll.

### 3.4 Governed Loop Control — eine Fläche, drei Sektionen
Governte `worker_policy.yaml`, über AP-3s unified Bundle-Transport zu S5:

1. `reason_map` — governter Override/Erweiterung der Code-Basis-Tabelle (§3.2): S1-`reason`-String → `failure_class`, sodass Ops neue Gründe ohne Redeploy mappt (Basis der bekannten Reasons lebt als Code-Tabelle)
2. `failure_class_actions` — `failure_class` → `{retry, budget}` (`terminal_scope` ist statische §3.5-Projektion, §3.2 — strukturell, **kein** governance-Knopf; das Tuning „wie streng" lebt im `budget`)
3. `turn_degeneration` — `max_empty_turns`, `max_identical_signature` (nicht-semantische Checks; **`empty_turns` ist kein `failure_class`-Event** und gehört bewusst in eine eigene Sektion, nicht in die Tabelle)

**Drei Budgets**, gekapselt in *einem in-memory* `LoopControlState`-Objekt pro Task (Kohäsion + Testbarkeit, **keine** Serialisierung/Persistenz bis ein konkreter Konsument existiert — σ-Pivot):

| Budget | Reset durch Erfolg? | Fängt |
|--------|---------------------|-------|
| `same_failure_class_budget` | **nein** | Boundary-Denials mit variierten Pfaden (der BL-060-Kern) |
| `same_call_signature_budget` | teilweise | identische Tool-Args |
| `transient_retry_budget` | nein, pro Tool/Klasse | `s1_unavailable`, Timeout |

Abbruch: `TERMINAL_DENIAL_LOOP`. Der semantische Controller liest alle drei Sektionen; es gibt **einen** Mechanismus, der `StagnationTracker` ist als Autorität abgelöst (§5 AP-5).

### 3.5 Taxonomie (gepinnt, ein kanonisches Outcome je Klasse)

| failure_class | outcome | terminal_scope | Budget |
|---|---|---|---|
| `operator_rejected`, `client_root_changed`, `client_root_unverifiable`, `rejected_workspace_change`, `ownership_violation` | **`rejected`** | `task` | — (sofort Stopp) |
| `workspace_boundary_violation` (kanonisch; Wire-Varianten `outside_client_root` / prefixed `workspace_boundary_violation: …` → AP-2 `reason_map`) | `denied` | `call` | N=2, success-resilient |
| `file_not_found` (in-root) | eigene Domänenklasse (Option C, via `reason_map`) | `call` | N=3 |
| `path_validation_error`, `invalid_path`, `not_a_directory`, `is_directory`, `unsupported_action`, `unknown_tool`, `invalid_json` | `error` | `call` | N=3 |
| `write_failed` (Pending-`domain`-Bucket + sync `operation_failed`-Grab-Bag), `write_integrity_error` (Target-Drift) | `error` | `call` | `same_call_signature` — `write_failed` N=2, `write_integrity_error` N=3 |
| `s1_unavailable`, `hub_unavailable`, `limits_unavailable`, `hash_unavailable`, `tool_timeout` | `error` | `none` | `transient_retry_budget` |
| **`UNKNOWN`** (Sentinel) | `error` | `call` | **max_attempts=1**; Remediation: „nicht denselben Call wiederholen — Argumente anpassen oder stoppen" |

- Alle vier Reject-Klassen → **`rejected`** (kein Slash): code-aligned, laufen heute schon durch `make_rejected_envelope`. Grenzfall `client_root_unverifiable` (argumentierbar `error`) — Default `rejected` zur Erhaltung des Ist-Verhaltens; Umklassifizierung nur als bewusste Entscheidung.
- `denied` bleibt reserviert für Governance/Boundary-Refusals.
- `file_not_found` = **Option C** über `reason_map` (kein S1-Eingriff); forward-kompatibel zu Solution B — landet B, fliegt der `reason_map`-Eintrag raus, Domänenmodell identisch.
- **Write-Domain (AP-5):** `write_failed` ist der gemeinsame Member für den Pending-Hub-`domain`-Bucket **und** den sync `operation_failed`-Grab-Bag — kein Split-Brain, weil der Hub auf dem Poll-Pfad `reason_code` droppt und `domain` dort irreduzibel coarse ist (enthält u.a. interrupted-mid-execution = unknown-state → **kein** transient/none). `same_call_signature` kappt identische Re-Submits (Double-Apply-Schutz); ein korrigierter anderer Write läuft. `ownership_violation` (Anti-IDOR, fremder Pending-Request) ist task-terminal — `rejected` via `_REJECTED_CLASSES`, kommt aber über den `failed`-Poll-Pfad (legacy `status="error"`, `outcome="rejected"`; Verhalten korrekt via `terminal_scope=task`-Kurzschluss). Sync-`path_validation_error`/`is_directory`/`not_a_directory` (denied-Wire) und sync `operation_failed` (error-Wire) sind über `reason_map`/`_FAILURE_CLASS_MAP` typisiert statt UNKNOWN.
- `UNKNOWN` ist **kein** „du kannst korrigieren"-Signal, sondern Kompatibilitäts-Alarm: genau ein angepasster Versuch, dann Stopp.

### 3.6 Audit
Typisierte **pre-Epoptis** Audit-Events auf terminale Denials. Epoptis bleibt Future-Owner des Sink-/Event-Contracts (Target Architecture: Epoptis beobachtet, entscheidet nicht).

---

## 4. Entschiedene Punkte (Triangle 2 Runden + Operator)

| Frage | Entscheidung |
|---|---|
| Replace/Augment | **Replace verbindlicher End-State**, Augment-first gebaut; **keine Off-Ramp** — `empty_turns` als `turn_degeneration`-Sektion designt; Schutz = Regression-Smoke (AP-6) |
| Decode-Verortung | Worker-Decode; Mapping data-driven in YAML; **kein S1-Eingriff in BL-075** (Worker leitet `failure_class` aus vorhandenem `reason` ab) |
| Taxonomie | `file_not_found` = Option C; `outside_client_root` N=2; Reject-Klassen → `rejected`; UNKNOWN restriktiv; Write-Domain (AP-5) = `write_failed`/`write_integrity_error`/`ownership_violation` |
| Budget N | Boundary N=2, allg. call N=3, transient separat; success-resilient |
| State-Form | `LoopControlState` in-memory, gekapselt, **ohne** Serialisierung (σ-Pivot) |
| Versionierung | `schema_version`-Feld |
| S1-Wire (typed `failure_class` auf denied) + Solution B | nicht in BL-075 — beide read-only in AP-7 bewertet; Ergebnis = **fix-now-or-defer je Item** (Default-Home BL-064/069, weil `/execute` dort sowieso angefasst wird; Item b trägt Anti-Enumeration-Frage) |

---

## 5. AP-Breakdown

| AP | Inhalt |
|----|--------|
| **AP-0** | Branch `feature/bl-075` |
| **AP-1** | Typisierter Vertrag **nur in `result_envelope.py`**: closed Enums (`FailureClass` inkl. `UNKNOWN`, `Outcome`, `TerminalScope`, `RetryKind`), `RetryPolicy`-DTO, `ToolResultEnvelope` um `outcome`/`failure_class`/`terminal_scope`/`retry`/`remediation`/`schema_version` erweitert (Legacy `status` 3-wertig unberührt; `outcome` derivations-gekoppelt an `failure_class`), `__post_init__`-Invariante (`task` ⇒ kein aktiver Retry; `outcome` konsistent zur Klasse). **Kein S1-/`routed_results`-Eingriff** (failure_class+reason dort schon First-Class; terminal_scope worker-only). |
| **AP-2** | Anti-Corruption-Decode-Layer (testbare Einheit, data-driven `reason_map` aus dem vorhandenen Body-`reason`, Option-C-Split, UNKNOWN-Fallback); pre-Epoptis Audit-Events; ersetzt den `TOOL_HTTP_ERROR`-Kollaps |
| **AP-3** | Governance-Gap-Fix: unified governter Loop-Policy-Transport (YAML→M²→Bundle→S5) mit allen drei Sektionen; ersetzt hartcodierte Tracker-Defaults |
| **AP-4** | Semantische Failure-Class-Control + drei Budgets in `LoopControlState`; Kurzschluss vor dem Degenerations-Check (BL-060-Fix, isoliert smoke-bar) |
| **AP-5** | **Replace-Abschluss (verbindlich, ganze Fehler-Fläche):** alle untypisierten Fehlerpfade (read + write-infra + 3 neue Write-Domain-Member) typisiert über den einen Decode-Trichter (`decoded_from_class` für body-lose Pfade); `StagnationTracker`→`turn_degeneration.py` (success-keyed `identical_signature` + `empty_turns`); `consecutive_errors` voll retired (kein Backstop); Rejected task-terminal-kurzgeschlossen. Toter Code im selben Commit. |
| **AP-6** | **Live-Smoke `smoke_bl075.py`:** (a) Semantic-Stop (Boundary N+1, transient per Policy); (b) Regression (empty turns, identical success). **task-terminal-Live deferred** (σ-Pivot): seltene Prod-Vorbedingung (belegter Client, gesetzter Root geht auf Platte verloren), teuer zu stellen, geringer Mehrwert — unit-gedeckt (`test_reject_family_stops_immediately` + decode/scope-Tests), und der Wire ist via Boundary-Sibling (`access_service._resolution_error_reason`) in (a) live grün; nur der lokale `terminal_scope=task`-Zweig bleibt live-ungeprüft (trivial, unit-getestet). Re-Aktivierungs-Rezeptur im `[2]`-Kommentar des Harness; re-eval beim ersten echten Prod-Vorkommen. |
| **AP-7** | **S1-Contract-Cleanup-IST (read-only, kein Code):** bewertet zwei zusammengehörige S1-Wire-Verbesserungen, die BL-075 selbst nicht umsetzt (Worker-Scope). **(a) Typed `failure_class` auf dem `denied`-Wire** — heute trägt der 403-`denied`-Body nur `reason` (z. T. prefixed, `workspace_boundary_violation: …`); der Worker leitet die Klasse via `reason_map` ab. Verbesserung: S1 setzt `failure_class` direkt auf dem denied-`RoutedReadResult` **und** rendert es in `routed_read_to_http` (denied-Branch), sodass alle Konsumenten (Worker, MCP-Adapter, `/execute`) einen reinen Token lesen statt `reason` zu parsen. **(b) Solution B** — `file_not_found` (in-root) von `denied` → `error`/`not_found` umetikettieren (`DecisionStatus` kennt `error`, Existenzprüfung sitzt im Gate → Relabel, kein Gate-Refactor). **Enumeration je Item:** Set-/Relabel-Sites, `_ROUTED_ERROR_STATUS`-Map (`file_not_found→404`), in-root Wire-Wechsel 403→404, MCP-/`/execute`-Konsumenten, Test-Surface. **Output:** Bericht + **fix-now-or-defer-Empfehlung je Item.** Default-Home BL-064/069, weil `/execute` dort als eigene Fläche den Wire ohnehin anfasst → Konsument einmal kohärent (Vorziehen in BL-075 nur per Triangle-Scope-Nicken). Item (b) trägt die Anti-Enumeration-Frage (403→404 verrät Existenz) → eher Defer, nicht an den Merge koppeln. |
| **AP-8** | Merge (`--no-ff`) + Docs: master.md §6; BacklogMaster-Korrekturen (worker_policy.yaml nicht NEU + Governance-Gap-Befund); AP-7-Empfehlung je Item verankern (Home folgt Analyse) |

**Sequenz:** AP-3 vor AP-4. AP-7 nach AP-6.

---

## 6. Affected Files (preliminary)

| File | Rolle | AP |
|------|-------|----|
| `Gepetto/EC/workerbee/result_envelope.py` | Envelope-Erweiterung (`outcome`/`failure_class`/`terminal_scope`/`retry`/`remediation`/`schema_version`), Enums (`FailureClass`/`Outcome`/`TerminalScope`/`RetryKind`), `RetryPolicy`-DTO, by-construction-Invariante | 1 |
| `Gepetto/EC/workerbee/worker_loop.py` | Decode-Layer, Projektion, Loop-Control, `LoopControlState`, Tracker-Retire | 2,4,5 |
| `Gepetto/EC/workerbee/turn_degeneration.py` (ersetzt `stagnation.py`) | success-keyed `identical_signature` + `empty_turns`; `stagnation.py` gelöscht | 5 |
| `Gepetto/M2/flow/routed_results.py` | **unverändert in BL-075** (`failure_class`+`reason` schon First-Class; `terminal_scope` worker-only) | — |
| `Gepetto/EC/file_service/adapters/http_common.py` | **nur AP-7-Lese-Ziel** (denied-Renderer = Site für S1-Wire-Item a) | 7 |
| `Gepetto/MK/policies/worker_policy.yaml` | drei Sektionen (`reason_map`, `failure_class_actions`, `turn_degeneration`) | 3,4,5 |
| Bundle-Transport (M²→S5) | `GovernanceBundle`-Erweiterung | 3,4 |
| `Gepetto/EC/file_service/access_service.py` | **nur Lese-Ziel der AP-7-Analyse** (Solution-B-Sites), kein Edit in BL-075 | 7 |
| Tests | Vertrag, Decode, Taxonomie, Budgets, Transport, Degeneration | alle |

---

## 7. Dependencies
`routed_results.py` existiert (BL-070/071/072 merged). Vor BL-026; feeds BL-064 (inkl. AP-7-Entscheidungen). `correlation_id` = BL-063.

---

## 8. Risks & Fallback
- **pytest-blinder Worker-Loop:** Verhaltensbeweis am Live-Smoke (AP-6, beide Smoke-Klassen nicht-verhandelbar).
- **Taxonomie-Falschzuordnung:** konservative Budgets + gepinnte Outcomes §3.5.
- **Budget-Kalibrierung:** governed in YAML, ohne Code-Change justierbar.
- **`reason`-Token-Parsing im ACL:** kleiner Mini-Preis bis S1-Wire-Item a (AP-7) landet — aber YAML-Config (`reason_map`), kein fragiler Code.
- **Fallback:** AP-1+AP-2+AP-3 eigenständig wertvoll (sauberer Vertrag + Decode + lebende Governance), falls AP-4/AP-5 in der Umsetzung blockieren.

---

## 9. Coding-Invariants / Governance-Process (4b/4c — vor Umsetzung)
Encapsulation/DTO-Mandat (typisierter Vertrag über S1↔S5); Governance-Process (Loop-Policy MK-owned, governed, versioniert — kein S5-Self-Write); Invarianten by-construction statt Konvention.

---

## 10. Testing Checklist
Scoped Tests pro AP. **Full-Suite-Gate** (1894-Baseline) als Commit-Gate jedes AP. Smoke (AP-6): Semantic-Stop + Regression getrennt.

---

## 11. Handoff
Branch `feature/bl-075`, Sammel-fähig, ein `--no-ff`-Merge nach AP-6. AP-7 produziert den S1-Contract-Cleanup-Bericht (Item a S1-Wire + Item b Solution B), AP-8 verankert die Entscheidung in BL-064/069. Pflicht-Read pro Impl-AP: dieses Concept (+ `routed_results`/`access_service`/`http_common`-IST für AP-7).
