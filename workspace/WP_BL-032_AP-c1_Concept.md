# WP BL-032 AP-c1 Konzept — S5 + M² auf `profile_alias`

**Version:** v1.0.0 (Triangle R1 + R2 integriert, APPROVED)
**Datum:** 2026-04-19
**Parent WP:** `workspace/WP_BL-032.md` v1.2.1 §3 AP-c1
**Status:** APPROVED — ready to persist als `workspace/WP_BL-032_AP-c1_Concept.md`
**Branch:** `feature/bl-032-source-of-truth` (AP-b5 committed, clean)

---

## 0. Changelog

### v0.2.0 → v1.0.0 (Triangle R2 Integration — Final Polish)

ChatGPT + Gemini beide PASS. ChatGPT letzte zwei inhaltliche Schärfungen integriert, danach approval-ready.

| # | Änderung | Quelle |
|---|---|---|
| R2-1 | `context_limit` → `selected_context_limit` (sprachliche Präzision: Whitelist vs. aktiv gewählter Wert) | ChatGPT R2 Pt. 1 |
| R2-2 | `max_tokens` semantisch von `selected_context_limit` entkoppelt — keine "capped at"-Formulierung, zwei separate Dimensionen (Input-Window vs. Generation-Cap) | ChatGPT R2 Pt. 2 |
| R2-3 | `worker_ready` explizit als *derived state*, nicht Stammdatum; kein Rückschreiben in DB (§3.8 Hinweis) | ChatGPT R2 Hinweis |

### v0.1.0 → v0.2.0 (Triangle R1 Integration)

ChatGPT + Gemini beide PASS. Alle 7 offenen Fragen entschieden (§4). Ein echter Design-Fehler (Kontextlogik-Inkonsistenz zwischen §3.4 `min()` und §3.5 `∈ allowed`) von ChatGPT identifiziert und behoben durch Enum-Modell (§3.7).

| # | Änderung | Quelle |
|---|---|---|
| 1 | Q1 Temperature → Option A (worker_policy default) RESOLVED | beide |
| 2 | Q2 S5-Cache → Startup-Cache ohne /admin/reload RESOLVED | beide |
| 3 | Q3 Chat-vs-Error → Graceful Degradation außer fehlende Runtime RESOLVED | beide |
| 4 | Q4 Hard Break → kein model_id-Fallback RESOLVED | beide |
| 5 | Q5 Splitting → c1a/c1b/c1c RESOLVED | beide |
| 6 | Q6 Ollama → `worker_capable=false` explizit in `worker_ready` RESOLVED | beide |
| 7 | Q7 Tests → pragmatisch migrieren, neu nur wo Semantik neu RESOLVED | Synthese |
| 8 | **Kontextlogik Enum-Modell (neu §3.7)** — behebt widersprüchliche §3.4/§3.5 | ChatGPT Fund |
| 9 | `execution_profiles.py` in c1b ersatzlos aus Imports entfernt + DEPRECATED-Marker (physische Löschung erst AP-c4) | ChatGPT A |
| 10 | `worker_governance.yaml` DEPRECATED-Header in c1a ergänzen | ChatGPT B |
| 11 | Risiko #7 (`get_running_heavy_instance`-Signatur) als Pre-Check Step 0 vor c1a hochgezogen | Gemini |

---

## 1. Kontext

AP-c1 ist der **erste Consumer-Migrations-AP** nach der Big-Bang-Schema-Migration in AP-a2. Seit AP-a2 sind `worker_governance.yaml`-Joins auf `model_id` und `InstanceWithModel`-Signaturen im Code **strukturell kaputt** — die DB liefert diese Typen und Join-Keys nicht mehr. M² und S5 können aktuell nicht starten.

Der AP hat gemäß WP §3 AP-c1 einen **dreifachen DoD**:
1. **Worker-Pfad:** Client `spark_llm` → M² → S5 → vLLM, Green-Path und Deny-Path (worker_authorized=false)
2. **Chat-Pfad:** Client → M² → S2 → Endpoint, Ollama und Heavy
3. **Audit-Felder:** `profile_alias` + `model_handle` als Kontext in 5 Spot-Checked Audit-Zeilen

Scope-Grenze: Router (AP-c3), UI (AP-c2), Löschen von `worker_governance.yaml` (AP-c5), Löschen von `execution_profiles.yaml` (AP-c4) sind **explizit nicht Teil von AP-c1**. AP-c1 macht den **inhaltlichen Switch**; AP-c4/c5 räumen die toten Dateien ab.

---

## 2. IST-Analyse (Breakage-Inventar)

### 2.1 M² — bricht aktuell in 4 Bereichen

| Stelle | Aktueller Code | v2-Status |
|---|---|---|
| `service.py` lifespan | `store.list_models()` + D-9 `known_models = {m.model_id …}` | `list_models` existiert nicht mehr in v2 |
| `service.py` lifespan | Lädt `worker_governance.yaml`, validiert gegen models | worker_governance wird in AP-c5 gelöscht; in AP-c1 **nicht mehr lesen** |
| `service.py` `_resolve_llm_endpoint` | `store.get_running_heavy_instance("spark")` | Methode + Device-Name beide obsolet |
| `service.py` `/execute` | `store.get_instances_by_model_id(req.model_id)` | Methode existiert nicht mehr |
| `service.py` `/api/profiles` `_build_profiles_from_registry` | `store.list_instances_with_models()`, `inst.runtime_profile_id`, `InstanceWithModel` | Alle drei existieren nicht mehr |
| `flow/execution_router.py` `decide_route(s0_instance: InstanceWithModel\|None, worker_governance: dict, …)` | Join auf `worker_governance[s0_instance.model_id]` | Typ + Keying beide tot |
| `policy/governance_bundle.py` `assemble_governance_bundle(s0_instance: InstanceWithModel, gov_entry, …)` | Merged `gov_entry.max_tokens/context_limit/temperature` | Quelle tot; Daten wandern in Profile + worker_policy |

### 2.2 S5 — bricht in 2 Bereichen

| Stelle | Aktueller Code | v2-Status |
|---|---|---|
| `http_adapter.py` lifespan | `load_execution_profiles()` aus YAML | YAML wird obsolet; Quelle ist jetzt S0 |
| `http_adapter.py` `RunRequest` | `model_id: str` als Lookup-Key | Identity-Key wird `profile_alias`; `model_handle` bleibt für OpenAI-API |
| `preflight.py` `check_execution_profile(model_id, profiles)` | Key ist `model_id` | Key wird `profile_alias` |
| `preflight.py` `check_context_budget(…)` | Extrahiert `--max-model-len` aus `vllm_flags` in `ExecutionProfile` | Jetzt: Enum-Check `requested ∈ context_allowed` + Cross-Check `max(allowed) ≤ runtime_max_model_len` |
| `execution_profiles.py` / `execution_profiles.yaml` | YAML-Loader | In AP-c1b **ersatzlos aus Imports entfernen**; Datei + YAML-Löschung in AP-c4 |

### 2.3 Tests — wie viel ist rot?

Import-Grep: `InstanceWithModel` wird **aktiv verwendet** in `M2/flow/execution_router.py`, `M2/policy/governance_bundle.py`, `M2/tests/test_ap10_m2_routing.py`, `M2/tests/test_execution_router.py`, `M2/tests/test_governance_bundle.py`, `EC/workerbee/tests/integration/test_e2e.py`.

Plus vermutlich: `test_profiles_api.py`, `test_profiles_registry.py`, `test_worker_audit.py`, `test_worker_discovery.py`, `test_dynamic_endpoint.py`, `test_execution_profiles.py`, `test_preflight.py`, `test_http_adapter.py`, `test_run_request_endpoint.py`, `test_worker_loop.py`, `test_tool_schema.py`.

Nicht betroffen: `M2/identity/tests/*`, `M2/boundary/tests/*`, `M2/flow/tests/test_confirmation_hub.py`, `M2/policy/tests/test_policy_engine.py`, `M2/policy/tests/test_granular_actions.py`, `EC/workerbee/tests/test_stagnation.py`, `test_result_envelope.py`.

**Tatsächliche Rot-Zone:** ~15–20 Test-Dateien. Migrations-Philosophie siehe §4 Q7 RESOLVED.

### 2.4 Was v2-bereit ist und bleibt

- `clients_policy.py` (AP-a3): `is_worker_authorized(clients, client_id)` fail-closed korrekt. Nur in Routing-Logik einbauen.
- `worker_policy.py` / `worker_policy.yaml`: keyed auf `client_id`, orthogonal zu model-Identity. Bleibt — wird in c1a um `defaults.temperature` ergänzt (§4 Q1).
- Alle S1 (File-Service) Pfade: unberührt.

---

## 3. Ziel-Architektur nach AP-c1

### 3.1 Neue Routing-Wahrheit: dreifaches AND

```
            Worker-Eligibility (neu)
            ─────────────────────────
                  profile.worker_capable == True        (authored technical)
              AND client.worker_authorized == True      (MK gate)
              AND profile.capabilities.tools == True    (S0 capability fact)
              AND s5_online == True                     (runtime check)
              ────────────────────────────────────────
              → S5 Worker mit Bundle

Fallback bei jedem AND-False (außer fehlende Runtime) → S2 Chat (nicht Error)
Fallback bei fehlender Running-Instance → 404 Error
```

`worker_governance.yaml` als Entity entfällt. "Paused"-Status der alten Welt wird in v2 abgebildet durch `admin update-profile <alias> --worker_capable=false`.

### 3.2 ExecuteRequest-Payload (M² Eingangs-API)

```python
class ExecuteRequest(BaseModel):
    message: str
    profile_alias: str                # NEU, Pflicht (hard break)
    correlation_id: str = ""
    max_tokens: int | None = None
    context_requested: int | None = None   # NEU: Optional; ∈ profile.context_allowed, default=max(allowed)
    messages: list[dict] | None = None

    # DEPRECATED, intentionally removed in AP-c1:
    # model_id: str — use profile_alias instead
```

**Entscheidung (Q4 RESOLVED):** Kein legacy `model_id`-Fallback. Fehlende `profile_alias` → HTTP 422. Begründung: Big-Bang-Philosophie §2.4, UI-Migration in AP-c2 folgt unmittelbar.

### 3.3 S5 /run-Payload (intern, M² → S5)

```python
class RunRequest(BaseModel):
    task: str
    profile_alias: str                # NEU: primärer Lookup-Key
    model_handle: str                 # NEU: HF-Handle für OpenAI /v1 'model' field
    correlation_id: str
    governance_bundle: GovernanceBundleModel   # enthält selected_context_limit + context_allowed
    bootstrap: BootstrapModel
    llm_endpoint: str | None = None   # unchanged from AP-5

    # DEPRECATED: model_id entfällt (war Doppel-Rolle aus Lookup+Identity)
```

S5 nutzt `profile_alias` für: (a) Execution-Profile-Lookup in seinem Registry-Cache, (b) Preflight-Meldungen, (c) Audit-Attribution.
S5 nutzt `model_handle` für: OpenAI-kompatibler `"model": "..."` Body-Feld gegen vLLM.

### 3.4 GovernanceBundle-ProfileInfo — neue Form

```python
@dataclass(frozen=True)
class ProfileInfo:
    profile_alias: str              # NEU, Primärkey
    display_name: str
    runtime: str
    model_handle: str               # Umbenannt von model_id
    model_alias: str                # NEU (für UI/Audit-Gruppierung)
    device_id: str                  # NEU (für Audit/Debug)
    capabilities: list[str]         # Semantic: ["chat", "worker"] | ["chat"]
    selected_context_limit: int     # Aktiv gewählter Wert aus context_allowed (M² validiert)
    context_allowed: list[int]      # Whitelist aus Profile (Defense-in-Depth in S5-Preflight)
    max_tokens: int                 # Generation-Cap (getrennte Dimension von context, siehe §3.7)
    temperature: float              # worker_policy default (§4 Q1)
```

**Namensgebung (ChatGPT R2 Pt. 1):** `selected_context_limit` statt `context_limit`. Drückt aus, dass dies der **aktiv gewählte Wert aus der Whitelist** ist, nicht eine unspezifische Grenze. Verhindert Verwechslungen zwischen Whitelist (`context_allowed`), Maximum (`max(context_allowed)`), aktivem Wert (`selected_context_limit`) und Request-Override (`context_requested`).

**Semantische Trennung (ChatGPT R2 Pt. 2):** `max_tokens` und `selected_context_limit` sind **zwei unabhängige Dimensionen**:
- `selected_context_limit` = wie viel Input-Kontext das Modell sehen darf (Input-Window)
- `max_tokens` = wie viel Output das Modell maximal erzeugen darf (Generation-Cap)

Keine `capped at`-Kopplung zwischen beiden. Validierungsregeln sind **getrennt**:
- `selected_context_limit ∈ context_allowed` (§3.7)
- `max_tokens` unterliegt nur worker_policy/profile.max_tokens_default, kein automatisches Clamp gegen context_limit

Dass beide **operativ** zusammenhängen (ein Modell mit 32k Kontext hat oft auch höhere Token-Budgets), ist eine Laufzeit-Beobachtung, keine Design-Invariante.

Umbenennung bricht den aktuellen S5-Loop (`model_id` → `model_handle`). Update-Punkte werden in Implementation-Schritt c1b.1 dokumentiert.

### 3.5 S5 Execution-Profile-Quelle — Startup-Cache (Q2 RESOLVED)

```python
# neu (in AP-c1b, direkt in http_adapter.py lifespan)
with RegistryStore() as store:
    all_profiles = store.list_profiles()
    app.state.profiles_by_alias = {p.profile_alias: p for p in all_profiles}
```

**Entschieden:** Startup-Cache. Kein `/admin/reload` MVP. `admin update-profile` erfordert S5-Restart — dokumentierte Ops-Bedingung, akzeptabel weil Profile-Änderungen selten. Spart SQLite-Reads pro /run-Call.

### 3.6 Temperature-Home (Q1 RESOLVED)

Temperature wohnt in `worker_policy.yaml`:

```yaml
worker_policy:
  defaults:
    temperature: 0            # NEU in AP-c1a — war vorher in worker_governance
  safety_limits:
    ...
  tool_permissions:
    ...
```

Zugriff via `evaluate_defaults(worker_policy) -> WorkerDefaults` (analog zu `evaluate_limits`). M² packt `temperature` in `ProfileInfo.temperature` beim Bundle-Assembly. UI kann per-Request overriden (zukünftig — MVP: nur Default).

Keine Temperature-Spalte in `profiles`-Tabelle. Begründung: Temperature ist Policy-Default, keine technische Profile-Eigenschaft.

### 3.7 Kontextlogik — Enum-Modell (behebt §3.4-vs-§3.5-Widerspruch aus v0.1.0)

**Problem (v0.1.0 Inkonsistenz, von ChatGPT gefunden):**
> §3.4 alt: `context_limit = min(requested, max(context_allowed_json))`
> §3.5 alt: `Budget-Verify = angefragt ∈ allowed`
> Bei `allowed=[2048,8192,32768]` und `request=10000` liefert `min()`=10000, aber 10000∉allowed → widersprüchlich.

**Lösung:** Enum-Modell. BL-025 sagt: `context_allowed_json` ist eine diskrete Liste von Stufen, die der Operator bewusst wählt (entsprechen vLLM-Container-Allokationen beim Start). Zwischenwerte sind semantisch **ungültig**.

**M² Validierung in `/execute`:**

```python
profile = store.get_profile_by_alias(req.profile_alias)
allowed: list[int] = json.loads(profile.context_allowed_json)

if req.context_requested is None:
    selected_context_limit = max(allowed)           # Default: größter verfügbarer
elif req.context_requested in allowed:
    selected_context_limit = req.context_requested  # Gültige Wahl
else:
    return HTTP 400 {
        "error": "context_not_allowed",
        "requested": req.context_requested,
        "allowed": allowed,
    }

# max_tokens separat behandeln — keine Kopplung an selected_context_limit
max_tokens = req.max_tokens if req.max_tokens is not None else profile.max_tokens_default
```

**S5 Preflight — zwei Invarianten (Defense-in-Depth):**

1. **Enum-Check** (redundant zu M², schützt gegen fehlerhafte Bundle-Konstruktion):
   `bundle.profile.selected_context_limit ∈ bundle.profile.context_allowed`
2. **Cross-Check** gegen Runtime:
   `max(bundle.profile.context_allowed) ≤ parsed_max_model_len(profile.cli_flags_json)`
   Schützt gegen Profil-Script-Drift: wenn Operator `context_allowed=[...,65536]` setzt, aber der Start-Script-`--max-model-len 32768` nie angepasst hat, fängt es hier.

**Rollenverteilung (ChatGPT R2 bestätigt):**
- M² = Flow + Policy: **wählt** den konkreten Wert
- S5 = Execution + Preflight: **verifiziert** nur noch, dass der Wert erlaubt ist
- Kein Doppelhirn, keine zweite Auswahl-Logik in S5

### 3.8 /api/profiles — unifizierte Sicht mit Device-Filter

Signatur: `GET /api/profiles?device_id=<id>` (optional).

```jsonc
[
  {
    "profile_alias": "local2.vllm.qwen332b",
    "device_id": "local2",
    "display_name": "Qwen3 32B (NVFP4, Spark)",
    "runtime": "vllm",
    "model_handle": "nvidia/Qwen3-32B-NVFP4",
    "model_alias": "qwen332b",
    "runtime_status": "idle",
    "context_allowed": [2048, 8192, 32768],
    "capabilities": ["chat", "worker"],
    "worker_capable": true,
    "worker_ready": true
  }
]
```

**`worker_ready`-Berechnung (Q6 RESOLVED, Defense-in-Depth):**

```python
worker_ready = (
    profile.worker_capable is True
    and "worker" in semantic_capabilities     # == profile.capabilities.tools True
    and s5_online
)
```

Explizit `worker_capable` prüfen, nicht nur via `capabilities`. Schützt gegen DB-Inkonsistenzen (manuell gesetzte Flags).

**`worker_ready` ist derived state, nicht Stammdatum (ChatGPT R2 Hinweis):** Das Feld wird **on-the-fly** bei jedem `/api/profiles`-Call aus DB-Daten + S5-Health berechnet. Wird **niemals** in die DB zurückgeschrieben, niemals gecacht über Request-Grenzen hinweg, niemals als Entscheidungsgrundlage für interne Zustandsübergänge verwendet. Primär UI-Hint. Wenn zukünftige UI-Badges oder Backend-Logiken den Wert "benutzen" wollen, sollen sie die zugrundeliegenden Felder (`worker_capable`, `capabilities`, S5-Health) direkt prüfen.

**Entfernt gegenüber heute:** `governance_status`, `max_seq_len` (→ `context_allowed`), `max_tokens` (wandert aus Response oder kommt aus profile.max_tokens_default).

Ollama-Profile erscheinen mit `worker_capable=false, capabilities=["chat"], worker_ready=false`.

**Ollama-Sync:** `store.sync_ollama_instances(model_ids)` (in AP-a2 umgebaut) wird unverändert aus `/api/profiles`-Handler aufgerufen.

### 3.9 Audit-Logger-Schema

```python
def log_worker_event(
    event_type: str,
    correlation_id: str,
    profile_alias: str,        # NEU primär
    model_handle: str,         # NEU zusätzlich (Kontext, nicht primär)
    result: str,
    # … alles andere unverändert
)
```

Feld `model_id` entfällt. `profile_alias` = primärer Identifier; `model_handle` = Kontext-Feld für Analytik.

### 3.10 RegistryStore-API — benötigte Methoden

| Zweck | Methode | Existiert? |
|---|---|---|
| Worker-Pfad: Profil-Lookup per Alias | `get_profile_by_alias(profile_alias)` | ✅ |
| Chat-Pfad Heavy: Running-Instance auf Device | `get_running_heavy_instance(device_id)` | 🟡 **Pre-Check Step 0 (siehe §7.c1a.0)** |
| /api/profiles: alle Profile eines Devices | `list_profiles_by_device(device_id)` | ✅ |
| S5-Cache + /api/profiles ohne Filter | `list_profiles()` | ✅ |
| Ollama-Sync | `sync_ollama_instances(model_ids)` | ✅ |
| Instance + Profile Join | `get_instance_with_profile(alias)` + `list_instances_with_profiles_for_device(device_id)` | ✅ |

### 3.11 Exklusiv-Slot-Semantik (Quer-Check)

Store v2 enforct "max 1 running Heavy per device via JOIN on profiles.device_id". M²'s `_resolve_llm_endpoint` fragt nur das aktuelle Running-Heavy ab — Alleinstellung ist DB-seitig garantiert. Kein zusätzlicher Code in M² nötig.

---

## 4. Triangle Review Decisions (R1 RESOLVED)

Alle 7 Fragen beidseitig PASS.

| # | Frage | Entscheidung | Konsens |
|---|---|---|---|
| Q1 | Temperature-Home | **Option A** — `worker_policy.yaml` als Default | beide |
| Q2 | S5-Cache-Strategie | **Startup-Cache**, kein `/admin/reload` MVP | beide |
| Q3 | Chat-vs-Error | **Graceful Degradation** außer bei fehlender Running-Instance (→ Error) | beide |
| Q4 | ExecuteRequest-Hard-Break | **Kein `model_id`-Fallback** | beide |
| Q5 | AP-Splitting | **c1a / c1b / c1c** | beide |
| Q6 | Ollama in `/api/profiles` | **`worker_capable=false` explizit in `worker_ready`** | beide |
| Q7 | Tests-Migrationsstrategie | **Pragmatisch migrieren; neu nur wo Semantik neu** | Synthese |

### Q7 Synthese (Tests-Migration)

ChatGPT: pragmatisch migrieren (Fixtures umstellen, Assertions anpassen, nur semantisch Neues komplett neu). Gemini: komplett neu. **Entscheidung**: ChatGPTs Linie als Default.

Regel:
- **Neu geschrieben** (Boilerplate verworfen): Tests für neues Verhalten — Dreifach-AND, `worker_authorized=false`-Deny-Path, ExecuteRequest-Hard-Break, context_not_allowed-400-Response, ProfileInfo-Schema.
- **Migriert** (Fixture+Assertion-Update): Tests für stabiles Verhalten — z.B. "decide_route leitet Ollama zu S2 Chat", "context_limit wird korrekt an S5 weitergereicht", "correlation_id propagiert", Timeout-Handling, S5-Health-Check-Logik.
- **Entfernt**: Tests für Verhalten, das jetzt anders heißt oder nicht mehr existiert (`test_execution_profiles.py` komplett, falls der Loader in c1b aus Imports verschwindet).

Bauchgefühl-Verteilung nach IST: ~40% neu, ~60% migriert, <5% entfernt.

---

## 5. Risiken & Fallbacks

| # | Risiko | Wahrsch. | Impact | Fallback |
|---|---|---|---|---|
| 1 | S5-Cache stale nach `admin update-profile` | M | Niedrig | S5-Restart dokumentiert; `/admin/reload` bewusst out-of-scope |
| 2 | `worker_policy.yaml temperature`-Struktur kollidiert mit bestehendem Schema | N | Niedrig | `defaults`-Subsection ist additiv; Tests für Loader erweitern |
| 3 | ProfileInfo-Umbenennung bricht viele S5-Tests silent | M | Mittel | Dataclass-Umbenennung → Linter fängt alle Fehlstellen (Pyright/Mypy falls aktiv) |
| 4 | Dreifach-AND Edge-Case: Ollama mit tools=false + worker_capable=true (theoretisch setzbar) | N | Niedrig | §3.8 Defense-in-Depth-Berechnung von `worker_ready` |
| 5 | /api/profiles-Schema-Change bricht UI bevor AP-c2 durch | H | Niedrig | UI ist im Branch sowieso rot bis AP-c2 (§2.4 Branch-Disziplin) |
| 6 | AP-c1 trotz Split zu groß für einen Chat (Token-Budget) | M | Mittel | c1a/c1b/c1c jeweils ein Chat; Notfall: weitere Aufteilung c1bi/c1bii möglich |
| 7 | **`get_running_heavy_instance("local2")` Signatur oder Device-Keying nicht v2-kompatibel** | M | **Hoch** | **Pre-Check Step 0 vor c1a-Start** (§7.c1a.0). Falls nötig: Store-Helper in c1a ergänzen (analog AP-b3 Precedent) |
| 8 | Kontextlogik-Enum-Modell in Preflight verwirrt bestehende Test-Fixtures | M | Niedrig | `check_context_budget` komplett neu schreiben (ist semantisch neu, Q7-Kategorie "neu") |

---

## 6. Betroffene Dateien (Implementation-Checkliste)

### 6.1 M² (Block c1a)

| Datei | Art der Änderung | Schätzung LOC |
|---|---|---|
| `M2/service.py` | ExecuteRequest-Rewrite (+ context_requested), `_resolve_llm_endpoint`-Device-Fix, `/api/profiles`-Rewrite, Lifespan-D-9-Entfernung, worker_governance-Load entfernen | ~160 changed |
| `M2/flow/execution_router.py` | `decide_route`-Signatur: nimmt Profile+Instance, Dreifach-AND; Bundle-Call anpassen | ~80 changed |
| `M2/policy/governance_bundle.py` | `assemble_governance_bundle`-Rewrite: S0 Profile+Instance + context_validated + worker_policy.defaults | ~70 changed |
| `M2/policy/worker_policy.py` | Neue `evaluate_defaults(worker_policy) -> WorkerDefaults` inkl. `temperature` | ~20 new |
| `MK/policies/worker_policy.yaml` | `defaults.temperature: 0` ergänzen | ~5 new |
| **`MK/policies/worker_governance.yaml`** | **DEPRECATED-Header-Kommentar** (Löschung in AP-c5) | ~3 new |
| `M2/audit_logger.py` | `log_worker_event`-Signatur: `profile_alias` primär, `model_handle` zusätzlich | ~30 changed |
| `M2/tests/test_execution_router.py` | Fixtures auf `InstanceWithProfile`, Dreifach-AND-Fälle | ~150 changed |
| `M2/tests/test_governance_bundle.py` | Fixtures, assemble-Tests | ~100 changed |
| `M2/tests/test_ap10_m2_routing.py` | Routing-Fixtures + Assertions | ~100 changed |
| `M2/tests/test_profiles_api.py` | /api/profiles-Schema-Test | ~80 changed |
| `M2/tests/test_profiles_registry.py` | Store-Integration | ~50 changed |
| `M2/tests/test_worker_audit.py` | Audit-Felder | ~40 changed |
| `M2/tests/test_dynamic_endpoint.py` | `_resolve_llm_endpoint`-Test | ~30 changed |

**M² Zwischensumme:** ~920 LOC, c1a-Scope.

### 6.2 S5 (Block c1b)

| Datei | Art der Änderung | Schätzung LOC |
|---|---|---|
| `EC/workerbee/result_envelope.py` | `ProfileInfo`-Rewrite (Felder neu + context_allowed) | ~30 changed |
| `EC/workerbee/http_adapter.py` | RunRequest um `profile_alias`+`model_handle`, Registry-Cache in Lifespan, `load_execution_profiles()`-Import entfernen | ~80 changed |
| `EC/workerbee/preflight.py` | `check_execution_profile(alias, profiles_by_alias)`, `check_context_budget` **komplett neu** (Enum-Check + Cross-Check) | ~100 changed |
| `EC/workerbee/worker_loop.py` | `model_id` → `model_handle` für vLLM-Calls; Traces | ~40 changed |
| `EC/workerbee/execution_profiles.py` | **DEPRECATED-Header + ersatzlos aus Imports entfernen** (Body bleibt bis AP-c4-Löschung) | ~5 changed |
| `EC/workerbee/profiles/execution_profiles.yaml` | Unverändert (Löschung in AP-c4) | — |
| `EC/workerbee/tests/test_execution_profiles.py` | **Entfernt oder in c1b auf Registry-Cache umgeschrieben** — Entscheidung bei Implementation | TBD |
| `EC/workerbee/tests/test_preflight.py` | Enum-Check + Cross-Check neu; alte Tests migriert | ~120 changed |
| `EC/workerbee/tests/test_http_adapter.py` | RunRequest-Schema, Profile-Cache | ~60 changed |
| `EC/workerbee/tests/test_run_request_endpoint.py` | End-to-End Payload-Schema | ~40 changed |
| `EC/workerbee/tests/test_worker_loop.py` | model_handle-Assertion | ~40 changed |

**S5 Zwischensumme:** ~515 LOC, c1b-Scope.

### 6.3 Integration (Block c1c)

| Datei | Art |
|---|---|
| `EC/workerbee/tests/integration/test_e2e.py` | Fixtures (InstanceWithProfile), Full-Path-Smoke |
| Smoke-Test-Skript (ephemer, nicht committed) | Worker-Pfad, Chat-Pfad Heavy, Chat-Pfad Ollama, 5 Audit-Zeilen |

### 6.4 Außerhalb Scope

- `EC/router/*` — AP-c3
- `EC/ui/*` — AP-c2
- Physische Löschung `MK/policies/worker_governance.yaml` — AP-c5
- Physische Löschung `EC/workerbee/execution_profiles.py` + `.yaml` — AP-c4

---

## 7. Implementation Order

### Block c1a — M²-Migration

**Step 0 (PRE-CHECK vor Code)** — Gemini-Empfehlung: store.py-Signatur-Verify für `get_running_heavy_instance(device_id)`:
- Prüfen: Methode existiert mit aktuellem Namen
- Prüfen: Parameter ist `device_id: str` (nicht `device: str` mit altem "spark"-Wert)
- Prüfen: JOIN auf `profiles.device_id` (nicht mehr `runtime_instances.device`)
- Falls Signatur abweicht: Store-Helper in c1a-Step-1 ergänzen (WP-präzedent AP-b3)
- **Kein Code-Change in c1a bevor dieser Check durch**

Dann:
1. `governance_bundle.py`-Rewrite auf Profile+Instance (+ context + defaults)
2. `worker_policy.py` + yaml-Erweiterung für defaults.temperature
3. `execution_router.py`-Rewrite (Dreifach-AND, Bundle-Call)
4. `service.py`-Rewrite (ExecuteRequest inkl. context_requested, `_resolve_llm_endpoint`, `/execute`, `/api/profiles`, Lifespan)
5. `audit_logger.py`-Signatur-Rewrite
6. `worker_governance.yaml` DEPRECATED-Header
7. M²-Tests anpassen (7 Dateien, Q7-Strategie)
8. **Commit:** `feat(m2): migrate to profile_alias-based routing (BL-032 AP-c1a)`

### Block c1b — S5-Migration

1. `result_envelope.py`-Rewrite (`ProfileInfo` neu inkl. context_allowed)
2. `http_adapter.py`-Rewrite (RunRequest, Registry-Cache, Lifespan ohne YAML-Loader)
3. `preflight.py`-Rewrite (Enum-Check + Cross-Check neu)
4. `worker_loop.py`-Rewrite (model_handle für vLLM)
5. `execution_profiles.py` DEPRECATED-Header + Import-Ausbau
6. S5-Tests anpassen (Q7-Strategie)
7. **Commit:** `feat(workerbee): migrate to profile_alias-based execution (BL-032 AP-c1b)`

### Block c1c — Integration + DoD

1. `test_e2e.py`-Rewrite (Integration-Smoke)
2. Smoke-Test live: Worker-Pfad Green + Deny-Path
3. Smoke-Test live: Chat-Heavy
4. Smoke-Test live: Chat-Ollama
5. Audit-Log-Spot-Check (5 Zeilen mit profile_alias + model_handle)
6. **Commit:** `feat(m2,workerbee): verify AP-c1 triple DoD (BL-032 AP-c1c)`

---

## 8. Testing Checklist

- [ ] `M2/tests/` alle grün
- [ ] `EC/workerbee/tests/` alle grün
- [ ] Registry-Tests weiter 273 grün (keine Regression)
- [ ] Smoke **Worker Green:** `spark_llm` → /execute → S5 → erfolgreich ausgeführt
- [ ] Smoke **Worker Deny:** `claude_desktop` (worker_authorized=false) → /execute mit Worker-Profil → route zu S2 Chat
- [ ] Smoke **Chat Heavy:** Anfrage mit tools-fähigem Profil aber `worker_capable=false` → S2 Heavy
- [ ] Smoke **Chat Ollama:** Anfrage auf Ollama-Profil → S2 Ollama
- [ ] **Context-Not-Allowed:** request mit `context_requested=10000` wenn `allowed=[2048,8192,32768]` → HTTP 400
- [ ] Audit-Spot-Check: 5 Entries mit `profile_alias` + `model_handle`

---

## 9. Handoff-Info

- **Vorgänger-Commit:** `29b369b` (AP-b5 spec_generator)
- **Erwartete Commits nach c1:** 3 (c1a, c1b, c1c)
- **Test-Baseline vor c1:** ~1109+ passed (Main), 273 (Registry)
- **Test-Baseline nach c1:** ~1130+ passed (Main), 273 (Registry)
- **Nächster AP nach c1:** c2 (UI) oder c3 (Router). Beide parallel zu c1 möglich; c4/c5 Cleanup erst nach c1.

---

## 10. Änderungen gegenüber WP §3 AP-c1 (normativ)

Dieses Konzept **erweitert** die WP-Beschreibung:

| # | WP §3 AP-c1 | Dieses Konzept | Begründung |
|---|---|---|---|
| 1 | "M² … `_check_worker_eligibility(profile_alias, client_id)` neu" | Dreifach-AND inkl. `capabilities.tools` | Defense-in-Depth gegen DB-Inkonsistenzen |
| 2 | "Audit loggt profile_alias, HF-Handle als Kontext" | Signatur-Umbau `log_worker_event(profile_alias, model_handle, …)` | Typ-System fängt Fehlstellen |
| 3 | (nicht erwähnt) | ExecuteRequest: kein `model_id`-Fallback | §2.4 Big-Bang |
| 4 | (nicht erwähnt) | AP-Splitting c1a/c1b/c1c | AP-Granularität + Token-Budget |
| 5 | (nicht erwähnt) | Temperature in `worker_policy.yaml` | WP-Lücke; Q1 RESOLVED |
| 6 | "S5 In-Memory-Cache" | Startup-Cache, kein `/admin/reload` | Q2 RESOLVED |
| 7 | "Validiert gegen profile.context_allowed" | **Enum-Check + Cross-Check (Defense-in-Depth)** + M²-Level-Validierung | §3.7, behebt inkonsistente `min()`-Logik des v0.1.0-Entwurfs |
| 8 | (nicht erwähnt) | `ExecuteRequest.context_requested` als Request-Parameter | §3.7 BL-025-Enum braucht Request-Parameter für Auswahl |
| 9 | (nicht erwähnt) | `worker_policy.yaml` um `defaults`-Sektion erweitert | Temperature-Home Q1 |

---

## 11. Prozess zum Go

1. ✅ Triangle R1: ChatGPT + Gemini beide PASS, 7 Fragen entschieden, Kontextlogik-Fix identifiziert
2. ✅ Triangle R2: ChatGPT + Gemini beide PASS. Enum-Modell bestätigt. ChatGPT zwei finale Schärfungen (`selected_context_limit`-Rename, `max_tokens`-Semantik-Trennung, `worker_ready`-derived-state) in v1.0.0 integriert. Gemini ohne weitere Einwände.
3. **Persist** v1.0.0 als `workspace/WP_BL-032_AP-c1_Concept.md` (Claude liefert Commit-Command, Mirko committed)
4. Implementation in neuen Chat(s) gemäß c1a/c1b/c1c
5. Pro Block: Pre-Check (nur c1a Step 0) → Code → Tests → Commit

**END OF CONCEPT v1.0.0 — APPROVED**
