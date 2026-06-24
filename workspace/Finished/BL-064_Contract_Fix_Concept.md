# BL-064 Contract-Fix — Worker-Tool-Schema ↔ HTTP-DTO

> **Closure-Note (AP-last, 2026-06-24).** Als Design-Record archiviert; Body unten ist der
> As-Designed-Stand. Geschlossen via `--no-ff`-Merge von `feature/bl-064` (trägt auch BL-075
> Read-Session-AP-3). **Baselines (Full-Suite):** 2051 → AP-1 2053 → AP-2 2060 → AP-3 **2093**.
>
> **As-Built-Deltas (vom IST erzwungen):**
> - **AP-2 422-Präzedenz:** ein expliziter Body-`failure_class` gewinnt **auch** auf 422
>   (`edit_invalid` → `path_validation_error`); nur ein *nackter* 422 (FastAPI-`detail`, kein
>   typisiertes Body-Signal) → `invalid_tool_args`. Der bestehende `edit_invalid`-Test fing die
>   zunächst zu breite status-only-Verzweigung — Suite-Gate als Sicherheitsnetz, wie vorgesehen.
> - **AP-3 Contract = Teilmengen-, nicht Gleichheits-Prüfung:** beworbene Params ⊆ DTO-Felder +
>   required-DTO-Felder beworben+required. Reine Gleichheit wäre falsch-positiv, da `tree`/`search`
>   dem Modell optionale DTO-Felder (Defaults) bewusst vorenthalten. read_range war der einzige Drift.
>
> **Live-Smoke (AP-last):** „read master.md and summarize" grün — kein 422, Datei real gelesen,
> Task abgeschlossen. Der `terminal_denial_loop` ist geheilt.
>
> **Seed für BL-026** (IST diese Session gesammelt, damit nächster Chat + Triangle nicht neu graben):
> 1. **Pfad-Guidance widersprüchlich & Schema-Beschreibungen faktisch falsch** — gleiche Krankheit
>    wie der start_line/start-Fix, eine Schicht höher (Prosa). `worker_instructions.yaml` L52
>    („absolute Pfade faithfully durchreichen") vs. **alle 7** Tool-`path`-Beschreibungen
>    („Relative path to the file") vs. `tool_decode` invalid_path-Remediation L120 („relative path").
>    Smoke beweist: Endpoint **akzeptiert absolut** (Modell nutzte absolut, Erfolg) → die Beschreibungen
>    sind faktisch falsch. Auflösung = *eine* Pfad-Policy entscheiden + einmal über Instructions +
>    7 Beschreibungen + Remediation propagieren. (Die Contract-Harness fängt Struktur, nicht Prosa.)
> 2. **Read-Affordance / Satisficing** — Modell las 80/410 Zeilen und fasste aus dem Kopf zusammen.
>    Offen: erreicht ein Trunkierungs-/Gesamtzeilen-Signal das Modell überhaupt? (HTTP-Erfolgs-Body =
>    status+data+diagnostics; zu prüfen, ob `total_lines`/`truncated` in der Modell-Sicht ankommt.)
>    Read-Tool-Beschreibungen schärfen: „Dokument zusammenfassen" → Voll-/Range-Read, preview = „ein Blick".
> 3. **422-Recovery verdrahtet, aber emergent-unbewiesen** — Verdrahtung bestätigt: `_envelope_to_result`
>    trägt `remediation` ins serialisierte Tool-Ergebnis (bleibt im LLM-Kontext, anders als die
>    gestrippte Operator-Diagnostik). Der Smoke löste **nie** einen 422 aus → ob ein realer Modell-Call
>    sich mit der Remediation korrigiert, ist unbewiesen. Billig-deterministisch: Loop-Integrationstest
>    (Stub-S1 422 → Remediation im zurückgereichten Ergebnis + kein Abbruch). Live-422-Smoke = Folge-Item.
>
> **DiD-Folge-Items** (nicht BL-026, eigene Trigger) bleiben wie in §6: S5 adaptives Output-Budget +
> Pre-Call-Context-Guard (Evidenzbasis: v0.2 §0–2) und History-Kompaktierung. `feature/bl-064`-Passagier
> BL-075 Read-Session-AP-3 ist gesondert.

**Status:** Abgeschlossen (AP-last, 2026-06-24, `--no-ff` gemerged). Triangle-ratifiziert (ChatGPT
„Freigeben mit Schärfungen" + Gemini „ready for execution"), Schärfungen gefaltet. **Ersetzt** die
AP-Spine von `BL-064_Worker_Context_Fix_Concept.md` (v0.2); jenes bleibt als Evidenz-/Folge-Härtungs-Quelle
stehen (siehe §6).
**Evidenz:** Live-Smoke 2/2 (HEAD `f24bcf5`) + Live-IST (Claude) + Codex — konvergent. Repro:
`workspace/BL-064_AP0_Repro_smoke_f24bcf5.md` bzw. Chat-Artefakt.

## 1. Bug (reproduziert, nicht der v0.2-Overflow)
Smoke „read `d:\Lab\workspace\master.md` and summarize": Modell liest **direkt** (Preview → read_range),
kein `access_tree`, kein Overflow (~2985 Tokens). `access_read_range` schlägt mit **HTTP 422** fehl,
wird zu `failure_class=unknown` fehlklassifiziert, trifft den fail-closed `unknown`-Sentinel (n:1) →
`terminal_denial_loop` nach dem ersten Fehler. 2/2 identisch.

## 2. Zwei verifizierte Befunde (Loci)
**Befund 1 — Contract-Mismatch (Code-Bug).** `EC/workerbee/tool_schema.py` bewirbt `access_read_range`
mit `path/start_line/end_line`; Endpoint `/access_read_range` (`http_endpoints_fileops.py` →
`ReadRangeRequest`) validiert gegen `path/start/end`. MCP-Adapter, `file_ops.read_range`, alle Tests
nutzen `start/end`. **Der Worker-Schema ist der einzige Ausreißer.** Der live beobachtete 422 (Body mit
`start_line/end_line`) belegt: Worker reicht LLM-Args unremapped weiter, injiziert nur `client_id` —
Validation scheitert *vor* Governance/Autoapproval.

**Befund 2 — Decode-Coverage-Lücke (nicht: zu strenge Policy).** `tool_decode.decode_tool_failure`
liest nur `body.failure_class`/`body.reason`. FastAPI-422 trägt `detail` → Fallback `unknown`. Die
`unknown`-Policy (`MK/policies/worker_policy.yaml`: n:1, fail-closed) ist **gewollt** (Sentinel). Der
Bug: ein korrigierbarer Fehler wird mangels typisiertem Signal in den Sentinel geleitet. Korrigierbare
Klasse existiert bereits (`invalid_json`: retry immediate, max 3). Der `status_code`-Parameter im Decode
ist da, aber ungenutzt („accepted for future discrimination") — genau dieser vertagte Fall beißt.

## 3. Fixes
**A — Schema-Vertrag (`tool_schema.py`).** `access_read_range`-Parameter `start_line/end_line` →
`start/end` (Properties + `required`). Verworfen: Endpoint-Aliase — würden den Ausreißer in den
kanonischen Vertrag einbetonieren. Im selben AP: übrige Worker-Read-Tools gegen ihre DTOs prüfen,
etwaige Geschwister-Drifts mitfixen (AP-scope follows the disease).

**B — Decode-Diskriminierung (`tool_decode.py` + `worker_policy.yaml`).** `status_code == 422` →
neue Failure-Klasse **`invalid_tool_args`** (nicht `invalid_json` recyceln — Label-Stretch zerstört
Audit-Targeting). Vollständig durchziehen: Enum/Outcome-Mapping, Policy-Eintrag (`retry: immediate`,
`max_attempts: 2–3`, `budget: same_call_signature`), Remediation, Decode-Tests, Loop-Budget-Test.
`unknown` bleibt strikt fail-closed. **Remediation = kompakte, sanitisierte Projektion aus dem
422-`detail`** (nur `loc`+`msg`), nicht der Roh-Blob, nicht nur ein generischer Satz — z.B.
„arguments failed validation: missing required field 'start'; unknown field 'start_line'; use
'start'/'end'". Maschinen-Signal für den Worker, kein UI-Text. 422 ist **nicht blind retryable**:
hartes Budget, `same_call_signature` greift → identische Falsch-Args werden begrenzt.

**C — Contract-Test (Gate, `tool_schema` ↔ Request-DTOs).** Explizit, ohne Routen-Introspektion:
beide Seiten sind schon strukturiert (`tool_schema`-Dict mit `properties`/`required`/`http_endpoint`/
`governance_fields`; Pydantic `model_fields`). Einzige nicht-mechanische Verbindung = test-lokale
Registry `{http_endpoint: RequestModel}`, ~1 Zeile/Tool. Pro Tool: beworbene Params
(`set(properties) − governance_fields`) == Model-Params (`set(model_fields)`); Required-Mengen gleich;
leichte Typ-Kompatibilität (int↔integer, str↔string) über winziges Mapping. Fail-closed: jedes Tool in
`CANONICAL_TOOLS` muss einen Registry-Eintrag haben (neues Tool unregistriert → rot); jeder
Registry-Endpoint muss im Schema existieren. **Alle** Worker-Tools (Read + Write), nicht nur read_range.

## 4. AP-Spine
- **AP-0** — Repro gesichert. ✅
- **AP-1 (A)** — Schema-Vertrag + Geschwister-Sweep. **Pflicht.**
- **AP-2 (B)** — `invalid_tool_args` Ende-zu-Ende (Decode + Policy + Remediation + Tests). **Pflicht.**
- **AP-3 (C)** — Contract-Test, alle Tools. **Pflicht.**
- **AP-last** — Regression-Gate: Live-Smoke liest+summarisiert real (nicht nur grün), Full-Suite grün,
  BL-026-Andock (UI zeigt Tool-HTTP-Status/Fehlertext). `--no-ff`-Merge.

**Schließset = A + B + C.** A entfernt den Trigger, B stellt Vor-BL-075-Parität her (korrigierbarer
Fehler nicht sofort terminal), C verhindert Rückfall.

## 5. Akzeptanzkriterien
**AP-1:** Smoke zeigt keinen 422 bei read_range; Datei wird real gelesen (Range/Full) und
zusammengefasst; `tool_call_log` zeigt erfolgreichen read_range mit `start/end`; kein Endpoint-Alias.
**AP-2:** 422-mit-`detail` → `invalid_tool_args` (nicht `unknown`); Remediation nennt fehlende/falsche
Felder; echter unbekannter Fehler bleibt `unknown` + terminal; wiederholte identische Falsch-Args
begrenzt (kein endloser Retry).
**AP-3:** Test rot, wenn ein Worker-Schema-Param von seinem DTO abweicht (Name oder Required); jedes
`CANONICAL_TOOLS`-Tool registriert.

## 6. Abgegrenzt — bewusst NICHT in diesem Fix
Der Fix ist Parität; folgende v0.2-Themen sind beyond-parity-Härtungen mit **latentem** Consumer (σ-Pivot:
keine Infrastruktur ohne aktiven Consumer im selben Commit) und werden als verbindliche eigene
Backlog-Items mit Trigger geführt — nicht als Phase 2 dieses Fixes:
- **Token-Guard / adaptives Output-Budget** (v0.2 F1): DiD-Folgeitem „S5 adaptive output budget +
  pre-call context guard". Trigger: real beobachteter Overflow (23:06-Run). v0.2 §0–§2 (Token-Mathematik)
  ist dessen Evidenzbasis.
- **History-Kompaktierung** (v0.2 F2): eigenes Item, Trigger = Task läuft real in langen Kontext.
- **Pfad-Regel-Konsolidierung** (v0.2 F3): an **BL-026** (Worker-Comms-Authorship, AP5a). Der
  reproduzierte Run liest direkt — der Pfad-Widerspruch triggert nicht, der Fix fasst keine Pfad-Regel an.

## 7. Regressions-Notiz (Close-Doku, nicht blockierend)
Befund 2-Auslöser git-belegt BL-075 (typisierter Decode + governte Budgets, 21./22. Juni; deckt sich mit
„lief bis vorgestern"). Close-Story: nicht „BL-075 hat alles kaputt gemacht", sondern „BL-075 hat einen
alten Vertragsbruch korrekt brutal sichtbar gemacht". Ob Befund 1 (Schema-Param-Namen) latent-alt oder
neu ist, klärt `git blame` auf `tool_schema.py` — offen, für die wahrheitsgemäße Ursache/Auslöser-Trennung,
kein Blocker. **Overflow ist nicht „gelöst", nur nicht mehr der Täter** — bleibt als separates DiD-Risiko
dokumentiert (§6).
