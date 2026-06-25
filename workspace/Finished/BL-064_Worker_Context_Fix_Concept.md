# Fixkonzept — Worker Context-Overflow & Tool-Flailing

> **SUPERSEDED (2026-06-24).** Die Overflow-/Flailing-Prämisse dieses Konzepts wurde per Live-Smoke
> **widerlegt** — der reale Bug war ein Tool-Schema↔HTTP-DTO-Contract-Mismatch, gefixt unter
> `Finished/BL-064_Contract_Fix_Concept.md` (Baseline jetzt **2093**, nicht 2051). Dieses File bleibt
> **nur** als Evidenz-/Folge-Quelle: §0–2 (Token-Mathematik) tragen das DiD-Item „S5 adaptives
> Output-Budget + Pre-Call-Context-Guard", F2 die History-Kompaktierung, F3 den BL-026-Pfad-Seed.
> Baseline / AP-Spine / Schließbedingung hierin sind **historisch** — nicht als aktives Konzept lesen.

**Status:** v0.2 — Triangle-reviewed (ChatGPT + Gemini), Änderungen gefaltet.
**Scope:** Lokaler vLLM-Worker (`internal_2`, Nemotron-Nano-30B-A3B-FP8) bricht beim Prompt
„read `d:\Lab\workspace\master.md` and summarize" mit vLLM-400 (Context-Overflow) ab, **ohne die
Datei je zu lesen**. Zusätzlich: UI zeigt `0 calls · 0 turns` trotz `tools=6 turns=8`.
**Schließbedingung BL-064:** „läuft wieder mindestens wie vor den letzten 3–4 BLs."
**Test-Baseline:** 2051 grün (`feature/bl-064`).

---

## 0. Token-Fluss & Quellen — was geht woher ans LLM

Grundlage: 8k-Smoke-Log (Run 23:06, Output = 8192). Der Worker schätzt mit der **4-Zeichen-pro-Token-
Heuristik** und zählt **nur den `messages`-Array** — nicht das mitgesendete Tool-Schema-Array. vLLM
tokenisiert real und zählt beides.

### 0.1 Konstanter Boden (jeder Turn erneut gesendet)

| Quelle | Datei | Zeichen | ~Tokens (÷4) | Wächst? |
|---|---|---|---|---|
| `system_prompt` | `MK/policies/worker_instructions.yaml` | 2923 | ~731 | nein |
| `codebase_overview` → `pre_task_context` | `MK/policies/worker_instructions.yaml` | 1003 | ~251 | nein |
| `workspace_info`-Injektion | `EC/workerbee/worker_loop.py` | ~150 | ~38 | nein |
| Task (User-Prompt) | UI-Eingabe | ~60 | ~15 | nein |
| **Bootstrap-Summe (geloggt)** | | **3926** | **~981** | nein |
| Tool-Schema-Array | `EC/workerbee/tool_schema.py` (`format_openai_tools`) | — | **~900–1500, NICHT von `estimate_tokens` gezählt** | nein (konstant, unsichtbar) |
| Output-Reservierung (`max_tokens`) | Profil `default_max_tokens` | — | 8192 bzw. 16384 (frisst Budget, kein Input) | — |

### 0.2 Wachsender Anteil (akkumuliert über Turns)

Jeder Tool-Call hängt zwei Blöcke an: die Assistant-Tool-Call-Nachricht (+ ggf. `<think>`) und das
Tool-Result. `access_tree` (Whole-Repo-Dump) dominiert: ~5000 Token je Aufruf, truncatet auf
`max_single_tool_result_chars = 12000` Zeichen bzw. voll, wenn kleiner. **Die History wird nie
gekürzt** — sie wächst bis zur Wand.

### 0.3 Per-Turn-Akkumulation (aus dem Log)

| Turn | Worker-Schätzung | Δ | Tool-Result injiziert |
|---|---|---|---|
| 1 | ≈1036 | — | (Bootstrap + Task) |
| 2 | ≈6036 | +5000 | `access_tree` |
| 3 | ≈8244 | +2208 | `access_search_content` |
| 4 | ≈12867 | +4623 | `access_tree` |
| 5 | ≈18261 | +5394 | `access_tree` |
| 6 | ≈22432 | +4171 | `access_tree` |
| 7 | ≈23678 | +1246 | `access_list` |
| **vLLM real (Turn 7)** | **24577 Input** | | (messages + Tool-Schema, echter Tokenizer) |

### 0.4 Budget-Mathematik & zwei blinde Flecken

- Context-Fenster **32768**, Output-Reservierung **8192** → Input-Decke = `32768 − 8192 = 24576`.
- Realer Input Turn 7: **24577** → exakt **1 Token drüber** → HTTP 400.
- **Blinder Fleck 1 — Tool-Schema:** Lücke Schätzung (23678) vs. vLLM-real (24577) = +899. Das ist
  primär das pro Turn mitgesendete Tool-Schema-Array. Der Worker „sieht" es nicht und fragt starr
  volle 8192 Output an.
- **Blinder Fleck 2 — Heuristik-Ratio (Gemini):** Die 4-Zeichen/Token-Regel gilt für englische Prosa.
  Bei JSON/Pfaden/Code (genau das, was `access_tree` ausspuckt) ist die reale Ratio eher **2,5–3
  Zeichen/Token**. Der Worker **unterschätzt** die History bei großen Tool-Outputs also systematisch
  noch stärker, als die Tabelle oben zeigt. → MARGIN muss großzügig sein.
- **Truncation verzögert nur (Gemini):** `max_single_tool_result_chars = 12000` ≈ 3000–4000 Token.
  Bei 6× Tree-Dump bist du allein über die Results bei >18000 Token. Das Limit verhindert den Overflow
  nicht, es schiebt ihn.

**Kernaussage:** Der Boden (~981 sichtbar + ~900–1500 unsichtbare Tool-Schemas) ist harmlos. Der
Overflow entsteht durch **akkumulierte `access_tree`-Results** — und die entstehen nur, weil das
Modell flailt (P2), statt die genannte Datei direkt zu lesen.

---

## 1. IST — drei *getrennte* Probleme (live verifiziert)

### Root-Sanity (Failing Run)

```
workspace_root              = d:\Lab
Requested absolute path     = d:\Lab\workspace\master.md   (liegt INNERHALB des Roots)
Canonical relative expected = workspace/master.md
S1 direct-read expectation  = allowed (absolute-im-Root; Smoke-Protokoll TC1.9)
```

→ Der Pfad ist legal und direkt lesbar. Das Flailing ist *nicht* durch einen ungültigen Pfad
verursacht, sondern durch die Regel-Widersprüche (P2).

### P1 — Context wächst durch Tool-Loop; statischer Output-Cap, kein Clamp
Turn-1 lean (1036). Wachstum rein durch Tool-Results. Truncation funktioniert, verzögert aber nur.
`call_llm` fragt **starr** `profile.max_tokens` an; **kein** Per-Turn-Clamp, **keine** Pre-Call-
Overflow-Prüfung → blinder vLLM-400. `estimate_tokens` zählt das Tool-Schema-Array nicht und nutzt
eine für Code/JSON zu optimistische Ratio.

### P2 — Modell flailt wegen widersprüchlicher Pfad-/Tool-Regeln (Kern-Befund)
`MK/policies/worker_instructions.yaml` (v1.0.0):
- Tool-Strategy **Regel #1: „access_tree (depth 2-3) first"** — harte Reihenfolge.
- PATHS: „If not in `access_tree` or `access_list` output, it does not exist." → erzwingt Tree-Check
  *vor* jedem Read.
- ABSOLUTE PATHS: „pass it exactly as given to the tool."

**Gegenläufig** injiziert `EC/workerbee/worker_loop.py` (`workspace_info`):
„*All tool paths MUST be relative to this root. Do NOT use absolute system paths.*"

→ **Handlungswiderspruch über zwei Dateien.** Bei einem absoluten Pfad „orientiert" sich das Modell
per `access_tree` (4×), findet `workspace/master.md` im Gegen-Tree nicht zuverlässig und **liest die
Datei nie**. Der Overflow ist die *Folge*.

### P3 — UI `0 calls · 0 turns`: Diagnose punktgenau, aber Live-Beweis ausstehend
Verifizierte Kette *auf Disk*: Worker emittiert `total_turns`/`total_tool_calls`/`tool_call_log`
(`_result_to_dict = dataclasses.asdict`); M² `/execute` routet `llm_error` korrekt auf
`ExecuteWorkerResultDTO.from_payload` → Daten landen unter `result.diagnostics.*`. **M²-Contract ist
sauber.** Offen bleibt: ist der *laufende* M²-Prozess auf diesem Stand (Disk-grün ≠ Live-grün)?
Erst Betriebs-Probe, dann ggf. UI-JS-Repoint.

---

## 2. Root Cause (ein Satz je Problem)

- **P1:** Kein adaptives Token-Budget — Worker hält Bootstrap + alle Tool-Turns und fragt unverändert
  vollen Output an, ohne Pre-Call-Guard; `estimate_tokens` ist blind für Tool-Schema und Code-Ratio.
- **P2:** „access_tree first" + „existiert nur im Tree" + cross-file Absolut/Relativ-Widerspruch
  zwingen das Modell in eine Orientierungs-Schleife statt Direkt-Read.
- **P3:** Telemetrie korrekt produziert + projiziert; Anzeige-Lücke ist UI-Render-Pfad oder Stale-Deploy.

---

## 3. Vorgeschlagene Fixes

### F1 — Pre-Call-Guard + adaptives Output-Budget (S5) — *harte Verzweigung, kein Clamp-Trick*

```
available_output = context_limit - estimated_input - MARGIN

if available_output < MIN_OUTPUT:
    terminate CONTEXT_LIMIT (Teil-Diagnostics, KEIN vLLM-Call)
else:
    effective_max_tokens = min(profile.max_tokens, available_output)
```

- `clamp(..., floor=MIN_OUTPUT)` ist **verboten** — es zöge bei zu vollem Kontext auf MIN_OUTPUT hoch
  und erzeugte genau den Overflow, den es verhindern soll.
- `context_limit` kommt aus dem **Profil-/Runtime-Vertrag**, nicht hart aus „32768".
- `estimated_input` muss `tool_schema_tokens` **mit einrechnen** (einmal je Toolset geschätzt).
- `MARGIN` bleibt (2048–4096 Token bei 32k) für die Tokenizer-/Code-Ratio-Differenz.
- **16k-Output-Profile** schlagen früher zu (Decke nur 16384) — der Guard muss profilabhängig rechnen.

### F2 — History-Kompaktierung (S5) — *paar-erhaltend, deterministisch*

Tool-Call und Tool-Result sind im OpenAI-Protokoll ein **Paar** — einzelne Result-Blöcke zu droppen
zerlegt die History und provoziert Halluzination. Erster Wurf:
- **Paar intakt lassen**, nur den **Result-Inhalt in-place** durch deterministischen Platzhalter
  ersetzen: `tool name · path/root · original size · "content omitted due to budget"` (optional
  Top-Level-Count, falls billig).
- **Größte alte `access_tree`/Search-Results zuerst** ersetzen, nicht blind FIFO.
- Aktuelle Task, letzte N Turns und letzte relevante Datei-Reads behalten.
- **Kein LLM-Summarize** (ein LLM den Schaden eines LLM-Kontextproblems reparieren zu lassen ist
  rekursiver Ärger inkl. „was, wenn der Summarize-Call selbst fehlschlägt").

### F3 — Pfad-/Tool-Regeln entschärfen — *drei getrennte Ebenen, BL-026-Grenze beachten*

| Ebene | Änderung | Ownership / Risiko |
|---|---|---|
| Prompt-/Policy-Regel | `access_tree first` → Discovery-**Heuristik**; „existiert nur im Tree" abschwächen (erfolgreicher Read *ist* Existenzbeweis) | MK-owned `worker_instructions.yaml` |
| Runtime-Injektion | `workspace_info` nicht mehr gegen die YAML stellen (Absolut/Relativ-Widerspruch auflösen) | S5/Worker-Bootstrap (`worker_loop.py`) |
| Tool-Boundary | Absolute-im-Root-Pfade deterministisch zu relativ **kanonisieren**, *bevor* S1 gerufen wird | Technischer Vertrag S5/S1 |

**Read-Tool-Wahl:** Bei eindeutigem Pfad nicht starr `access_read_preview` — Preview ist nur
Orientierung. Für „summarize" das **billigste *passende* Content-Tool**: Preview zum Orientieren,
**Range/Full-Read für die echte Zusammenfassung**, chunked bei großen Dateien. Sonst „grüne Lüge":
Smoke grün, Aufgabe halb.

**BL-026-Grenze (explizit):** AP-1 korrigiert **nur** den akuten Widerspruch und die harte Tree-
Pflicht. Die vollständige Konsolidierung der Worker-Kommunikation (YAML-Authorship vs. harte
`worker_loop.py`-Injektion) bleibt **BL-026**, wo sie bereits dokumentiert ist. Keine neue Prompt-
Architektur in diesem Fix-BL.

### F4 — UI-Diagnostics — *erst Betriebs-Probe (Gate), dann Code*
Reihenfolge: (1) M² hart neu starten, (2) Caddy/Browser hart reloaden, (3) Network-Payload von
`/execute` ansehen, (4) prüfen ob `result.diagnostics.total_tool_calls` / `.total_turns` da sind,
(5) **nur wenn Payload korrekt und UI falsch** → JS-Repoint, (6) wenn Payload falsch → P3-Annahme
zurückrollen.

---

## 4. AP-Fassung (jeder einzeln suite-grün)

| AP | Inhalt | Status |
|---|---|---|
| **AP-0** | Repro sichern: aktueller failing Smoke + JSON/Logs archivieren — **inkl. `tool_call_log`-Nachher-Fingerprint** (erster Call Tree/Read?) als Messinstrument für die §5-Hängematte | **Pflicht** |
| **AP-1** | Minimaler F3-Fix: Tree-first → Heuristik, Absolut/Relativ-Widerspruch entfernen, direkter Pfad-Read, Boundary-Kanonisierung | **Pflicht** |
| **AP-2** | F1: Pre-Call-Guard + adaptives `max_tokens` + Tool-Schema-Schätzung + Tests | **Pflicht** |
| **AP-3** | F2: deterministische, paar-erhaltende History-Kompaktierung | **Folge-AP** (nach BL-064-Schluss) |
| **AP-4** | P3 Betriebs-Probe (Gate), danach nur bei Bedarf UI-JS-Repoint | **Conditional** |
| **AP-5** | Regression: Smoke „read master.md and summarize" + Full-Suite + BL-026-Andockvermerk | **Pflicht** |

**Schließlogik gegen die BL-064-Bedingung:** AP-1 heilt das *Verhalten* (Flailing). AP-2 wandelt den
blinden vLLM-400 in eine **saubere `CONTEXT_LIMIT`-Terminierung** → „mindestens so gut wie vorher",
Failure-Mode geschlossen. **AP-1 + AP-2 = BL-064-Schließset.** AP-3 lässt lange Tasks *gelingen* statt
sauber zu sterben → *besser* als der alte Stand, daher legitim als Folge-AP/eigenes BL. **AP-1 genügt
NICHT allein** — der Worker bliebe sonst strukturell verwundbar.

### Akzeptanzkriterien AP-1 (nicht nur „Smoke grün")
- Erstes Tool ist **kein `access_tree`**, sondern direkter Datei-Read.
- Die angefragte Datei wird **tatsächlich gelesen** (Range/Full, nicht nur Preview bei „summarize").
- `tool_call_log` nennt die Datei; Summary basiert auf echtem Inhalt, nicht auf Directory-Discovery.
- Absolute-im-Root wird akzeptiert oder kanonisiert.
- Context bleibt unter Budget.

### Akzeptanzkriterien AP-2
- Nahe Context-Limit: `max_tokens` wird reduziert.
- Unter `MIN_OUTPUT`: sauberer `CONTEXT_LIMIT`, **kein** vLLM-Call.
- Tool-Schema-Overhead wird in `estimated_input` berücksichtigt.
- 16k-Output-Profil löst den Guard früher aus.
- Diagnostics enthalten: geschätzte Tokens, effektive `max_tokens`, Grund.

---

## 5. Regressions-Bestimmung (für die BL-064-Schließbedingung)

- **P3 ist klar BL-064-zuzuschreiben** (Telemetrie nach `diagnostics.*` verschoben).
- **P2 (Flailing) — git-verifiziert (2026-06-24):** Der Widerspruch wurde **März 2026** geboren
  (`7543df7` „add worker instructions + bootstrap delivery" WP 3.2.1 für die YAML-Regeln
  „access_tree first" + „existiert nur im Tree"; `b7e9d0e0` „dynamic workspace root via S1 health
  endpoint" WP 3.3bx1 für die `worker_loop.py`-Injektion „relative only / no absolute" — einen Tag
  auseinander, Text seither unverändert). **Auslöser-Fenster:** `worker_loop.py` war 6.–21. Juni
  stabil (`a368829`), dann landete der BL-075-Loop-Control-Umbau am 21./22. Juni (AP-2 Decode, AP-3
  Loop-Policy, AP-4 semantic loop control, **AP-5 `StagnationTracker`→`TurnDegenerationTracker`**) —
  deckt sich mit „lief bis vorgestern". Auslöser = BL-075-Code, **nicht** Modell/Runtime (Operator
  bestätigt unverändert). → **P2-Manifestation zählt als BL-075-Regression, nicht als latente
  Schwäche, und muss vor dem Merge geheilt sein.**
- **Verworfen:** „alter `StagnationTracker` fing den Flail ab". Der Identitäts-Wächter ist vorher wie
  nachher signatur-gekeyt; ein Flail über *verschiedene* Verzeichnisse entgeht beiden — die
  Erklärung trägt nicht.
- **Zwei Auslöser-Kandidaten, NICHT isoliert** (last-good-Stand nicht mehr rekonstruierbar):
  **(a)** Result-Framing-Änderung (lean results / gestrippter Governance-Wrapper / typisierter
  Decode) kippt die First-Call-Wahl von Direkt-Read zu Tree-first; **(b)** Loop-Policy-Zahlen aus der
  Governance-Config großzügiger als die alten hartkodierten Defaults. **Zwischenstand:** der
  Widerspruch überlebte März→21.6. *ohne* Flail → er ist allein nicht hinreichend → BL-075 kippte die
  *Wahl* → deutet auf **(a)**. AP-1 entschärft „access_tree first" genau auf dieser Achse.

### Verifikations-Hängematte (Fallback, falls der Fix nicht greift)
Die Vorher-Hälfte des Vergleichs ist verloren; AP-0 sichert die **Nachher-Hälfte** (aktuelles
`tool_call_log`-Fingerprint: erster Call = Tree oder Read?). Nach AP-1+AP-2:
- **Smoke grün** → Symptom weg; (a)/(b) werden *moot*, nicht beantwortet — kein Mechanismus-Graben nötig.
- **Flailt weiter mit Tree-first** → Kandidat **(a)**: Result-Projektion gegen einen Direkt-Read-Cue prüfen.
- **Terminiert sauber via `CONTEXT_LIMIT`, aber die Loop läuft lang** → Kandidat **(b)**:
  Loop-Policy-Zahlen gegen die alten Defaults prüfen.

---

## 6. Triangle-Resolution (Probes beantwortet)

| Probe | Beschluss |
|---|---|
| F2: drop-oldest vs. summarize | **Weder noch** — deterministische, **paar-erhaltende** Kompaktierung von Tool-Interaction-Units; größte Tree/Search-Results zuerst. Kein LLM-Summarize. |
| F3: Boundary-Normalisierung vs. Instruction | **Beides** — Instructions steuern Modelle (Empfehlung), Boundary-Kanonisierung schützt das System (Vertrag). Prompts sind keine Verträge. |
| F1: Tool-Schema zählen vs. MARGIN | **Beides** — Schema = systematischer Overhead (zählen); MARGIN = Tokenizer-/Code-Ratio-Reserve (2–4k). |
| Reihenfolge AP-1 zuerst? | **Ja, aber nur als Smoke-Unblock.** AP-2 bleibt mandatory; AP-3 ist zweite Welle. |

---

## Quellen (alle live gegen `feature/bl-064` geprüft)

- `MK/policies/worker_instructions.yaml` — `system_prompt` (2923 chars) + `codebase_overview`
  (1003 chars); „access_tree first", „pass absolute exactly", „existiert nur im Tree".
- `EC/workerbee/worker_loop.py` — `workspace_info`-Injektion („relative only / no absolute"),
  `estimate_tokens` (messages-only, 4 chars/token), `call_llm` (starr `profile.max_tokens`),
  keine History-Kürzung.
- `EC/workerbee/result_envelope.py` — `make_success_envelope` (Truncation auf `max_chars`).
- `EC/workerbee/http_adapter.py` — `_result_to_dict = dataclasses.asdict`; `LimitsModel`
  (`max_single_tool_result_chars=12000`).
- `M2/dtos/ui/execute.py` + `M2/service.py` — `ExecuteWorkerResultDTO.from_payload` /
  `diagnostics`-Block; `/execute`-Weiche (nur `error_category` → `ExecuteErrorDTO`).
- Smoke-Logs Run 22:43 (AP-3-Read-Session live grün) und 23:06 (8k-Overflow, Turn-Tabelle oben).
- Smoke-Protokoll TC1.9 (S1 akzeptiert absolute-im-Root-Pfade).
- BL-026 (dokumentierte Authorship-Fragmentierung Worker-Kommunikation) — Grenze für AP-1.