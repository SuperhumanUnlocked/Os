# BL-052 W6-A — Render Semantics Slice — Concept

**Version:** v1.1 (APPROVED; amended 2026-07-29 on AP-1 evidence — D-16 RL bind fields, D-17 no pre-W8 authoring, D-18 strategy classification; v1.0 approved 2026-07-29, Triangle round 4 waived by operator ruling) · **Date:** 2026-07-29
**Branch:** `feature/bl-052-campaign` · **Baseline:** `af559279` (post `bl-052-w5-done-spark`)
**Scope ruling (operator, 2026-07-29):** W6-A only; W6-B = own concept/Triangle cycle after W6-A close. W6 closes after B.
**Review provenance:** r1 ChatGPT BLOCK/Gemini PASS-WITH-REFINEMENTS · r2 ChatGPT BLOCK/Gemini PASS · r3 ChatGPT BLOCK/Gemini PASS — all findings folded in across v0.2–v0.4; final open items resolved in this version.

---

## 0. Premises

- **AI-for-AI, cold-start contract.** §2 = current verified baseline; no redundant re-scan without a trigger; contradictory live evidence or implementation conflict reopens a finding — surfaced, never absorbed.
- **W6-A = render semantics only.** No DB/ledger (S2), no campaign machinery, no live start (I12), no script/spec emission, no container surface, no secret materialization (W6-B or later).
- **Ownership ruling (operator, 2026-07-29):** Profile + Target render metadata + runtime strategy = authoritative rendering input; rendered argv/env = derived projections that must match. Sealed v1 untouched.
- **Renderer owner ruling (operator, 2026-07-29):** the neutral rendering instrument lives in **EC** (`Gepetto/EC/launch/`). Organs consume EC instruments; **EC never imports an organ**. First E³→EC import = deliberate, recorded (I-10).
- **Projector ownership (operator-ratified 2026-07-29):** the future neutral script/spec **projector is EC-owned** (same instrument pattern). **W6-B** delivers its first E³/assessment consumer + E³ artifact roles. **W11** delivers only the Registry→RenderPlan supplier + production lifecycle/Registry binding. "Production script/spec" belongs to neither slice exclusively — the projector is EC's, its consumers are the slices'.
- **W11 resequencing (operator-confirmed 2026-07-29):** W11 generator/Registry-supplier side pulled forward to the days after W6-A; W11 finalization stays evidence-bound after W8/W10.
- **I13 (AMENDED 2026-07-29, v1.1):** W6-A closes the **renderer capability** through the production CLI (`generate-launch`: production validators, real EC renderer, real artifact, productive refusal handling) over **validated contract inputs**. W6-A claims no compatibility with an executed corpus record; that proof is a named **W8 acceptance gate** (the first authorized cell renders through the W6 path). `RenderedLaunchV1` artifact capability stays consumer-pending until the W6-B projector consumer.

## 1. Context

W5 delivered ProfileV1, ResolvedLaunchV1, Target Definitions, `assess-replay`. IST (2026-07-29): every launch input has one contract home, but rendering rules are absent (G1–G7), argv is never cross-checked (G9), hash preservation proves provenance, not emission correctness. No Python in the repo emits a launch command.

## 2. IST — current verified baseline (W6-IST-1 + round-1/2/3 verifications)

| # | Fact | Anchor |
|---|---|---|
| I-1 | Reusable seed candidates: `launch_facts` + `_profile_axes`; rest replay-specific; vLLM-only guard | `adapters/vllm_replay_binding.py:106-141,164-178,39` |
| I-2 | 7 production modules + 1 adapter consume Profile/RL via public surfaces only | IST F3 |
| I-3 | Render metadata stubs + biconditional guards; all 40 Nemotron inputs have one home | `targets.py:68-71,101-169` |
| I-4 | Every RENDER_ARGV target is runtime-namespaced | `targets.py:193-213` |
| I-5 | Hash rules + recompute verification + `FORBIDDEN_TECHNICAL_CONFIG_FIELDS` fence | `profile_v1.py:692-703,113-133`; `resolved_launch_v1.py:462-464` |
| I-6 | Two `startup_profile_hash` rules under one name; W6-A references the W5 rule | IST R1 |
| I-7 | Historical recipes only in `tests/e3/prp_reproducers.py`; catalog fixtures disclaim fidelity | IST F6/R3 |
| I-8 | Campaign coupling one-way, fenced consumer-pending | IST F7 |
| I-9 | Any change under `Gepetto/E3/llmac/` → all six gates | `gates.py:218-219` |
| I-10 | E³ and EC fully decoupled today — zero imports either direction; the adapter import here is the first | round-2 verification |
| I-11 | **Zero real ProfileV1/ResolvedLaunchV1 records exist anywhere** (repo + evidence root, 3,382 files); the W5 corpus holds evidence records, not launch records; §3.7's former "real W5-corpus pair" premise had no referent | AP-1 report 2026-07-29 |

**Gap disposition:** G1–G4, G7 closed by W6-A. **G6 CLOSED by D-16 (AP-1 outcome C → RL bind fields; 2026-07-29).** G9 closed for the new artifact only. G5/G8/G11 → W6-B. G10 → OWNER OPEN.

## 3. Design

### 3.1 Three-stage model

```
INTENT            RESOLUTION              EMISSION
ProfileV1   →     ResolvedLaunchV1   →    RenderedLaunchV1 (new, E³-assembled)
sealed, hashed    sealed, hashed          payload-digested, regenerable
```

Emission never feeds back (I-5).

### 3.2 Ownership topology — corrected boundary (round-3 §1)

```
Gepetto/EC/launch/                        ← neutral instrument (EC Capability substrate)
  plan.py        RenderPlan (EC-public capability interface; incl. bind_host/bind_port)
  renderer.py    dispatch + strategy execution → RenderResult
  strategy_vllm.py
  tests/         (T3-collected via existing Gepetto\EC root)

  RenderResult = argv + entrypoint_len + environment (non-secret)
               + unresolved secret_bindings + renderer_id/version + refusals
  EC/launch knows NO E³ record, hash, id, or contract — ever.

Gepetto/E3/llmac/render/  (six-gated)     ← E³ organ adapter + artifact owner
  e3_adapter.py  (ProfileV1, ResolvedLaunchV1, targets) → RenderPlan
  assembly:      RenderResult + E³ identity refs → RenderedLaunchV1
                 payload digest · three-proof validation · drift classification

[W11, days out]  EC-internal Registry adapter → RenderPlan (second supplier)
[W6-B]           EC-owned script/spec projector; W6-B = its first E³ consumer
```

**Import law (ownership-test-enforced):** `EC/launch` imports are checked against an explicit **allowed-dependency whitelist** (stdlib + declared EC-capability layer) — any future organ import fails the test. The E³ adapter imports `EC/launch` (first E³→EC import, I-10). Target-render metadata travels inside the RenderPlan as data.

**RenderPlan status (round-3 §4):** not persisted, not externally versioned — but a **public EC capability interface**: required fields, optionality, and refusal invariants are contract-tested in `EC/launch/tests`; a change must update all supplier and strategy tests in the same commit; no E³-specific record, hash, or identifier is ever a member.

### 3.3 Render metadata extension (closes G1–G3) — fields on `TargetDefinition`

| Gap | Rule |
|---|---|
| G1 | Strategy-owned flag convention per runtime family (vLLM: `--` + underscores→dashes; TRT: `--` + underscores kept) + per-target `flag_token_override: str\|None`. Runtime-safe by construction (I-4). |
| G2 | `boolean_render` enum: `OMIT_IF_FALSE` (default) · `WITH_VALUE` · `PAIRED_FLAGS` (both tokens declared). Unset (absent → nothing rendered) ≠ explicit false (rendered per enum). ENVIRONMENT booleans as `"1"/"0"` = **vLLM-strategy rule only**. |
| G3 | Canonical JSON string via `identity.py:91-104` as the single argv value. |

New fields ship with import-time guards (pattern `targets.py:145-169`).

### 3.4 Entrypoint, host/port, model argument (G4/G6/G7)

- **G4:** entrypoint grammar ← `runtime_family` + serving mode (vLLM → `["vllm","serve",<model>]`; `auto_deploy` refused by the vLLM strategy). Image provenance = ResolvedLaunch fact, never an entrypoint axis. `launch_mode` stays a ProfileV1 field; strategy maps known values, refuses unknown.
- **G6 — CLOSED via D-16 (AMENDED 2026-07-29, v1.1; AP-1 outcome C):** endpoint host **and** port are readiness/reachability data, never process-bind truth (proven: bind 0.0.0.0 vs endpoint 127.0.0.1; ProArt `-p 8001:8000`; port-less endpoints are contract-legal). `ResolvedLaunchV1` gains **optional `bind_host` + `bind_port`** — the authoritative origin: pair invariant (both present or both absent) · validated when present · **no default and no endpoint derivation** in the E³ adapter · renderer/adapter **refuses** rendering when absent · records without them stay valid but not renderable. `RenderPlan` carries both fields, filled only from the RL record.
- **G7:** model argument via `subject_primitives.parse_artifact_identity` (fixes R5): `hf:repo@rev` → `repo` + `--revision rev`. Unsupported schemes refused explicitly. Host-path/cache materialization = W6-B.

### 3.5 Strategy contract + seed absorption

Pure `(RenderPlan) → RenderResult`. Refusal on any RENDER_ARGV/ENVIRONMENT parameter the strategy cannot render (no silent drops). Seed absorption conditional on verified neutrality: `launch_facts`/`_profile_axes` move only insofar as genuinely supplier-neutral; replay/attribution semantics stay in the replay adapter.
**Rendering classification (D-18, AMENDED 2026-07-29; GA-3):** parser axes, first-class fields, and `served_model_name` lie outside the target-parameter disposition; the strategy owns an explicit classification table with a completeness test: every axis delivered across the adapter boundary is classified **exactly once** as `RENDERED` · `PROVENANCE_ONLY` · `READINESS_ONLY` · `NOT_APPLICABLE`; no unknown axis is silently ignored; parser and first-class values are never re-derived from raw records in parallel. Owned by AP-4.

### 3.6 `RenderedLaunchV1` — E³-assembled; payload/envelope; secret bindings

**Assembly and digest live in E³** (`render/` beside the adapter, contract in `contracts/rendered_launch_v1.py`): EC's RenderResult + E³ identity refs → artifact.
**Canonical payload (digested, deterministic):** `rendered_launch_schema_version` *(AP-3 2026-07-29: sibling naming convention, replaces bare `schema_version`)* · `startup_profile_hash` + `profile_record_id` (recompute-verified, W5 rule per I-6) · `resolved_launch_hash` · `renderer_id` + `renderer_version` · `runtime_family` · `render_status = "COMMAND_READY"` (`EXECUTABLE` = W6-B, never claimed here) · one `argv` + `entrypoint_len` · `environment` (non-secret values) · **`secret_bindings`**: typed, unresolved — each `{ref, destination, name}` with `destination = ENVIRONMENT` only; **`ARGV` as a secret destination is forbidden in W6-A** (whether it ever becomes legal is a W6-B decision) · `rendered_digest = sha256(payload − digest field)`.
**Envelope:** `generated_at`, invocation info, notes are a **CLI output envelope**, not part of the contract record — the persisted/emitted record is the pure payload.
**Structural secret guard (unit-tested, raises):** no secret reference in ordinary argv/environment values · every reference appears only inside a typed binding · binding names unique and collision-free · renderer receives no resolved values, calls no resolver. Value-level checks = W6-B.
**Hash-stability rule (D-16 condition, contract-tested in AP-3):** canonical serialization of ResolvedLaunchV1 and RenderedLaunchV1 **omits absent optional fields** (never hashes injected `null`s) — any record written before a future additive field extension keeps its hash byte-identically across the extension; records written with the new fields hash them. Fixed now, while zero records exist, so no future W8-ledger record is ever hash-invalidated by schema growth.
**I13:** contract registered consumer-pending (`test_contract_ownership.py` fence), due at the W6-B projector consumer. W6-A claims no artifact capability.

### 3.7 `generate-launch` — I13 consumer of the renderer capability

CLI beside `assess-replay`: **validated ProfileV1 + ResolvedLaunchV1 contract inputs** → adapter → EC renderer → E³ assembly → canonical `RenderedLaunchV1` JSON (payload) + CLI envelope. Read-only, no live start. S2/G4 = downstream integration consumer; `assess-replay` untouched.
**AMENDED 2026-07-29 (v1.1, AP-1 evidence — replaces the former "real W5-corpus pair" premise, which had no referent (I-11), and the A/B/C blocker route):** the CLI's consumer proof runs over a **SCENARIO-labeled integration input** — contract-valid, built from **real S1 values** (real image digests, parser ids, parameter values from snapshots/scripts/bundles), explicitly labeled `SCENARIO`, never sealed, never entered into any corpus or ledger. W6-A claims no executed-record compatibility; the honest chain is `authored truth → rendered projection → live execution → observed evidence`, beginning at W8: **W8 acceptance gate — the first authorized cell's record pair renders through this exact path** (D-17). Pre-W8 record authoring (the former AP-1b idea) is rejected: it would import W8 Column-Open authoring into W6 without harvest discipline or the S2 ledger.
*(AP-5 2026-07-29, as built: positional args per cli convention; `--evidence-corpus` on both commands — the scenario's 0.90 KV fraction requires a qualifying SOURCE_ASSERTION, carried as an explicitly authored, never-harvested scenario record; `verify-launch` is a gate and exits non-zero on any drift — a documented deviation from the cli "exit 0 = command ran" result doctrine.)*

### 3.8 Correctness + drift (E³-owned classification)

1. **Input identity preservation:** hash refs recompute-verified (W5 rule).
2. **Deterministic rendering:** same inputs + same `renderer_id/version` ⇒ identical `rendered_digest`; property-tested.
3. **Semantic consistency:** payload argv/environment reproducible from profile + render metadata + strategy — RenderedLaunchV1 only; sealed RL-v1 untouched.

**Drift order:** 1. stored digest vs stored payload → `PAYLOAD_TAMPERED` · 2. input hash refs → `INPUT_CHANGED` · 3. `renderer_id/version` → `RENDERER_CHANGED` · 4. re-render identical inputs+version → `RENDERER_DRIFT` or `NONDETERMINISTIC_RENDER` *(AP-3 2026-07-29: rerender twice; self-disagreement = NONDETERMINISTIC_RENDER and outranks DRIFT — a renderer disagreeing with itself has not drifted towards anything)*.

### 3.9 Golden fixtures

Recipes stay in `tests/e3/prp_reproducers.py`; structural fidelity (rendered ⊇ recipe `launch_params` under §3.3/§3.4). Inventory completeness and render fidelity remain **separate tests** sharing the canonical disposition owner. No byte compare, no promotion.

## 4. Decisions

| # | Decision | Status |
|---|---|---|
| D-1' | W6-A own concept; W6-B own cycle | CLOSED (operator 2026-07-29) |
| D-2 | Profile+metadata+strategy authoritative | CLOSED (operator 2026-07-29) |
| D-3'' | `generate-launch` closes the renderer capability **through the production CLI over validated contract inputs**; no executed-corpus compatibility claim (→ W8 gate); artifact consumer-pending | CLOSED (operator 2026-07-29; precised v1.1) |
| D-4 | Separate `RenderedLaunchV1` | CLOSED (Triangle r1) |
| D-5'' | Payload/envelope split; `PAYLOAD_TAMPERED`; drift order | CLOSED (r1/r2) |
| D-6 | Recipes = golden fixtures | CLOSED (operator 2026-07-29) |
| D-7' | Flag convention + runtime-scoped override; full boolean enum; env-boolean vLLM-scoped | CLOSED (I-4 evidence) |
| D-8' | Entrypoint axes separated; refusal on unknown | CLOSED (r2/r3 PASS) |
| D-9'' | Renderer home = `Gepetto/EC/launch/` | CLOSED (operator ruling; r3 PASS) |
| D-10''' | RenderPlan = non-persisted **public EC capability interface** (contract-tested; lockstep change rule; no E³ members) incl. bind_host/bind_port | CLOSED (r3 §4) |
| D-11 | Secret guard structural in W6-A; value-level = W6-B | CLOSED (r2 §2) |
| D-12'' | G6 gate executed: AP-1 returned outcome C → resolved by D-16 | CLOSED (2026-07-29) |
| D-13 | **Boundary split:** EC/launch emits `RenderResult`; E³ owns RenderedLaunchV1 assembly, digest, validation, drift | CLOSED (r3 §1) |
| D-14 | Script/spec projector = EC-owned instrument; W6-B = first E³ consumer + roles; W11 = Registry supplier + production binding | CLOSED (operator-ratified 2026-07-29) |
| D-15 | `secret_bindings` typed `{ref, destination=ENVIRONMENT, name}`; ARGV destination forbidden in W6-A | CLOSED (r3 §3) |
| D-16 | RL gains optional `bind_host`+`bind_port` (pair invariant; no default/derivation; refusal when absent; omit-absent hash canonicalization) | CLOSED (operator 2026-07-29; ChatGPT+Gemini APPROVE) |
| D-17 | No pre-W8 record authoring (AP-1b rejected); SCENARIO input for the CLI proof; first real pair = W8 Column Open, rendering through the W6 path = W8 acceptance gate | CLOSED (operator 2026-07-29; ChatGPT variant) |
| D-18 | Strategy-owned rendering classification (4 classes, completeness test) for parser axes / first-class / served_model_name | CLOSED (2026-07-29; owned by AP-4) |

## 5. Affected files

**New:** `Gepetto/EC/launch/{plan.py, renderer.py, strategy_vllm.py}` + `Gepetto/EC/launch/tests/` (incl. RenderPlan contract tests + import-law whitelist test) · `Gepetto/E3/llmac/render/{e3_adapter.py, assembly.py}` · `contracts/rendered_launch_v1.py` · `tests/e3/test_rendered_launch_v1_contract.py` · `tests/e3/test_launch_render_vllm.py`
**Extended:** `contracts/targets.py` · **`contracts/resolved_launch_v1.py` (additive, D-16: bind_host/bind_port + omit-absent canonicalization)** · `cli.py` (`generate-launch`) · `adapters/vllm_replay_binding.py` (delegates; replay semantics stay) · `tests/e3/gates.py` (atomic per AP) · `tests/e3/test_contract_ownership.py` (consumer-pending entry)
**Untouched:** `profile_v1.py`, campaign cluster, snapshots, registry data model.

## 6. Work packages (semantic cut; gate mapping atomic per AP)

| AP | Content | Commit gate |
|---|---|---|
| AP-1 | **Read-only** corpus renderability IST: blocker gate + A/B/C escalation + G6 bind-port evidence (§9). No production change. | report only |
| AP-2 | `targets.py` render-metadata extension (G1–G3) + guards + tests; maps its tests in `gates.py` same commit. (G6 precondition satisfied via D-16, 2026-07-29.) | six LLMAC gates |
| AP-3 | **RL additive extension (D-16: bind fields, pair invariant, omit-absent hash canonicalization + stability test)** · `RenderedLaunchV1` contract (payload, digest, three-proof validators, structural secret guard incl. `secret_bindings`, consumer-pending fence) + tests; maps its test file itself | six LLMAC gates |
| AP-4 | `EC/launch/` package (RenderPlan, renderer, vLLM strategy, RenderPlan contract tests, import-law whitelist test) + E³ adapter + assembly + conditional seed absorption + **D-18 rendering-classification table + completeness test** + golden-fixture structural tests; maps `test_launch_render_vllm.py` itself. | **T1 = six LLMAC gates + complete EC/launch estate + ownership/import-law tests; T3 global Golden Path mandatory before commit** (cross-domain infrastructure trigger; operator runs T3) |
| AP-5 | `generate-launch` CLI + SCENARIO-input emission proof (§3.7) + drift check; maps only its own new test files | six LLMAC gates; **+ T3 if AP-4 did not already prove the E2E chain over the real CLI** |
| AP-C | Findings closeout — conditional, only if orphan finds exist | per content |
| AP-D | Docs (Framework consumer-ledger row + W11-resequencing + D-14 projector footprint, master.md §6, W5-Concept §12 pointer) + W6-A close review; W6-B concept trigger | six LLMAC gates |

## 7. Testing

E³ side: `GATE_CONTRACT` (targets, RenderedLaunchV1) + `GATE_RUNTIME` (adapter/assembly/CLI), mapped atomically per AP. EC side: `EC/launch/tests` under the existing `Gepetto\EC` T3 root — RenderPlan contract tests, strategy tests, import-law whitelist. Volume ~250–400 cases. Determinism: repeated-render digest equality. Refusals: unknown launch_mode, unrenderable parameter, unsupported artifact scheme, secret-ref outside a typed binding, ARGV secret destination, unknown boolean form. Inventory completeness and render fidelity = separate tests, shared disposition owner.

## 8. Deferred (owner + trigger)

- G5 container surface · G8 emitted-file roles · G11 value-level secret guard + materialization · EC projector's first consumer + `EXECUTABLE` · **bare-IPv6 bind_host** (AP-3: module host grammar refuses `::`-style hosts; revisit iff IPv6 ever binds) → **W6-B** (trigger: W6-A close).
- G10 sampling regime → **OWNER OPEN** (real consumer IST decides; candidate S3 runner).
- Registry typed `cli_flags` + EC-internal Registry adapter + production lifecycle binding → **W11 generator slice** (days out).
- `runtime.support_status` vocabulary → **W8 Column Open**.

## 9. Handoff

**Closed:** D-1'–D-18 as tabled. AP-1 executed 2026-07-29 (zero real pairs → I-11; G6 outcome C) — resolved by this v1.1 amendment (D-16/D-17/D-18); no open gates remain.
**W6-A CLOSED (operator GO 2026-07-29; tag `bl-052-w6a-done`).** Close evidence: six-gate 6,776+23 · EC/launch estate 235 · T3 10,081+24 · operator E2E smoke passed incl. determinism (identical digest across runs) and tamper check (PAYLOAD_TAMPERED on manual edit). Renderer capability CLOSED; RenderedLaunchV1 consumer-pending (fence) → W6-B projector; W8 acceptance gate recorded.
**Baseline:** `af559279`, clean, six-gate 6,323+23. **Next:** W6-B concept cycle (own concept + Triangle: EC projector + first artifact consumer, G5 container surface, G11 secret materialization, G8 artifact roles, EXECUTABLE status, IPv6 bind question).
