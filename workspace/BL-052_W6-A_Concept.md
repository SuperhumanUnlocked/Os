# BL-052 W6-A — Render Semantics Slice — Concept

**Version:** v1.0 (APPROVED — operator 2026-07-29; Triangle round 4 waived by operator ruling: no further knowledge or quality gain expected) · **Date:** 2026-07-29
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
- **I13:** W6-A closes the **renderer capability** (consumer: `generate-launch`). `RenderedLaunchV1` artifact capability stays consumer-pending until the W6-B projector consumer.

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

**Gap disposition:** G1–G4, G7 closed by W6-A. **G6 = open evidence gate (§9)** — closed only by AP-1 evidence. G9 closed for the new artifact only. G5/G8/G11 → W6-B. G10 → OWNER OPEN.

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
- **G6 — open evidence gate (§9):** endpoint host **and port** are readiness data, not process-bind truth. `RenderPlan` carries explicit `bind_host` (default `0.0.0.0`) + `bind_port`; the E³ adapter derives them only from a **validated** origin per the AP-1 outcome (§9 A/B/C).
- **G7:** model argument via `subject_primitives.parse_artifact_identity` (fixes R5): `hf:repo@rev` → `repo` + `--revision rev`. Unsupported schemes refused explicitly. Host-path/cache materialization = W6-B.

### 3.5 Strategy contract + seed absorption

Pure `(RenderPlan) → RenderResult`. Refusal on any RENDER_ARGV/ENVIRONMENT parameter the strategy cannot render (no silent drops). Seed absorption conditional on verified neutrality: `launch_facts`/`_profile_axes` move only insofar as genuinely supplier-neutral; replay/attribution semantics stay in the replay adapter.

### 3.6 `RenderedLaunchV1` — E³-assembled; payload/envelope; secret bindings

**Assembly and digest live in E³** (`render/` beside the adapter, contract in `contracts/rendered_launch_v1.py`): EC's RenderResult + E³ identity refs → artifact.
**Canonical payload (digested, deterministic):** `schema_version` · `startup_profile_hash` + `profile_record_id` (recompute-verified, W5 rule per I-6) · `resolved_launch_hash` · `renderer_id` + `renderer_version` · `runtime_family` · `render_status = "COMMAND_READY"` (`EXECUTABLE` = W6-B, never claimed here) · one `argv` + `entrypoint_len` · `environment` (non-secret values) · **`secret_bindings`**: typed, unresolved — each `{ref, destination, name}` with `destination = ENVIRONMENT` only; **`ARGV` as a secret destination is forbidden in W6-A** (whether it ever becomes legal is a W6-B decision) · `rendered_digest = sha256(payload − digest field)`.
**Envelope:** `generated_at`, invocation info, notes are a **CLI output envelope**, not part of the contract record — the persisted/emitted record is the pure payload.
**Structural secret guard (unit-tested, raises):** no secret reference in ordinary argv/environment values · every reference appears only inside a typed binding · binding names unique and collision-free · renderer receives no resolved values, calls no resolver. Value-level checks = W6-B.
**I13:** contract registered consumer-pending (`test_contract_ownership.py` fence), due at the W6-B projector consumer. W6-A claims no artifact capability.

### 3.7 `generate-launch` — I13 consumer of the renderer capability

CLI beside `assess-replay`: real Profile + ResolvedLaunch pair from the W5 corpus → adapter → EC renderer → E³ assembly → canonical `RenderedLaunchV1` JSON (payload) + CLI envelope. Read-only, no live start. S2/G4 = downstream integration consumer; `assess-replay` untouched.
**AP-1 blocker gate — options NOT equivalent:** **A** repair path (new versioned record) → D-3 satisfied · **B** synthetic valid profile (labeled, CLI proof only) → proves the path technically, leaves real-corpus compatibility open; **an operator decision for B explicitly revises D-3 and the W6-A close claim** · **C** concept correction: if the corpus is structurally unrenderable, examine our inputs/contract assumptions first — operator-level, never a local executor call.

### 3.8 Correctness + drift (E³-owned classification)

1. **Input identity preservation:** hash refs recompute-verified (W5 rule).
2. **Deterministic rendering:** same inputs + same `renderer_id/version` ⇒ identical `rendered_digest`; property-tested.
3. **Semantic consistency:** payload argv/environment reproducible from profile + render metadata + strategy — RenderedLaunchV1 only; sealed RL-v1 untouched.

**Drift order:** 1. stored digest vs stored payload → `PAYLOAD_TAMPERED` · 2. input hash refs → `INPUT_CHANGED` · 3. `renderer_id/version` → `RENDERER_CHANGED` · 4. re-render identical inputs+version → `RENDERER_DRIFT` or `NONDETERMINISTIC_RENDER`.

### 3.9 Golden fixtures

Recipes stay in `tests/e3/prp_reproducers.py`; structural fidelity (rendered ⊇ recipe `launch_params` under §3.3/§3.4). Inventory completeness and render fidelity remain **separate tests** sharing the canonical disposition owner. No byte compare, no promotion.

## 4. Decisions

| # | Decision | Status |
|---|---|---|
| D-1' | W6-A own concept; W6-B own cycle | CLOSED (operator 2026-07-29) |
| D-2 | Profile+metadata+strategy authoritative | CLOSED (operator 2026-07-29) |
| D-3' | `generate-launch` closes renderer capability; artifact consumer-pending; option B revises this explicitly | CLOSED (operator 2026-07-29) |
| D-4 | Separate `RenderedLaunchV1` | CLOSED (Triangle r1) |
| D-5'' | Payload/envelope split; `PAYLOAD_TAMPERED`; drift order | CLOSED (r1/r2) |
| D-6 | Recipes = golden fixtures | CLOSED (operator 2026-07-29) |
| D-7' | Flag convention + runtime-scoped override; full boolean enum; env-boolean vLLM-scoped | CLOSED (I-4 evidence) |
| D-8' | Entrypoint axes separated; refusal on unknown | CLOSED (r2/r3 PASS) |
| D-9'' | Renderer home = `Gepetto/EC/launch/` | CLOSED (operator ruling; r3 PASS) |
| D-10''' | RenderPlan = non-persisted **public EC capability interface** (contract-tested; lockstep change rule; no E³ members) incl. bind_host/bind_port | CLOSED (r3 §4) |
| D-11 | Secret guard structural in W6-A; value-level = W6-B | CLOSED (r2 §2) |
| D-12' | G6 = open evidence gate with A/B/C outcomes (§9); C = operator-level concept amendment | CLOSED as gate definition (r3 §6) |
| D-13 | **Boundary split:** EC/launch emits `RenderResult`; E³ owns RenderedLaunchV1 assembly, digest, validation, drift | CLOSED (r3 §1) |
| D-14 | Script/spec projector = EC-owned instrument; W6-B = first E³ consumer + roles; W11 = Registry supplier + production binding | CLOSED (operator-ratified 2026-07-29) |
| D-15 | `secret_bindings` typed `{ref, destination=ENVIRONMENT, name}`; ARGV destination forbidden in W6-A | CLOSED (r3 §3) |

## 5. Affected files

**New:** `Gepetto/EC/launch/{plan.py, renderer.py, strategy_vllm.py}` + `Gepetto/EC/launch/tests/` (incl. RenderPlan contract tests + import-law whitelist test) · `Gepetto/E3/llmac/render/{e3_adapter.py, assembly.py}` · `contracts/rendered_launch_v1.py` · `tests/e3/test_rendered_launch_v1_contract.py` · `tests/e3/test_launch_render_vllm.py`
**Extended:** `contracts/targets.py` · `cli.py` (`generate-launch`) · `adapters/vllm_replay_binding.py` (delegates; replay semantics stay) · `tests/e3/gates.py` (atomic per AP) · `tests/e3/test_contract_ownership.py` (consumer-pending entry)
**Untouched:** `profile_v1.py`, `resolved_launch_v1.py` validators, campaign cluster, snapshots, registry data model.

## 6. Work packages (semantic cut; gate mapping atomic per AP)

| AP | Content | Commit gate |
|---|---|---|
| AP-1 | **Read-only** corpus renderability IST: blocker gate + A/B/C escalation + G6 bind-port evidence (§9). No production change. | report only |
| AP-2 | `targets.py` render-metadata extension (G1–G3) + guards + tests; maps its tests in `gates.py` same commit. **Precondition: G6 outcome ≠ C** (else concept amendment first). | six LLMAC gates |
| AP-3 | `RenderedLaunchV1` contract (payload, digest, three-proof validators, structural secret guard incl. `secret_bindings`, consumer-pending fence) + tests; maps its test file itself | six LLMAC gates |
| AP-4 | `EC/launch/` package (RenderPlan, renderer, vLLM strategy, RenderPlan contract tests, import-law whitelist test) + E³ adapter + assembly + conditional seed absorption + golden-fixture structural tests; maps `test_launch_render_vllm.py` itself. **Precondition: G6 outcome ≠ C.** | **T1 = six LLMAC gates + complete EC/launch estate + ownership/import-law tests; T3 global Golden Path mandatory before commit** (cross-domain infrastructure trigger; operator runs T3) |
| AP-5 | `generate-launch` CLI + real-corpus emission proof + drift check; maps only its own new test files | six LLMAC gates; **+ T3 if AP-4 did not already prove the E2E chain over the real CLI** |
| AP-C | Findings closeout — conditional, only if orphan finds exist | per content |
| AP-D | Docs (Framework consumer-ledger row + W11-resequencing + D-14 projector footprint, master.md §6, W5-Concept §12 pointer) + W6-A close review; W6-B concept trigger | six LLMAC gates |

## 7. Testing

E³ side: `GATE_CONTRACT` (targets, RenderedLaunchV1) + `GATE_RUNTIME` (adapter/assembly/CLI), mapped atomically per AP. EC side: `EC/launch/tests` under the existing `Gepetto\EC` T3 root — RenderPlan contract tests, strategy tests, import-law whitelist. Volume ~250–400 cases. Determinism: repeated-render digest equality. Refusals: unknown launch_mode, unrenderable parameter, unsupported artifact scheme, secret-ref outside a typed binding, ARGV secret destination, unknown boolean form. Inventory completeness and render fidelity = separate tests, shared disposition owner.

## 8. Deferred (owner + trigger)

- G5 container surface · G8 emitted-file roles · G11 value-level secret guard + materialization · EC projector's first consumer + `EXECUTABLE` → **W6-B** (trigger: W6-A close).
- G10 sampling regime → **OWNER OPEN** (real consumer IST decides; candidate S3 runner).
- Registry typed `cli_flags` + EC-internal Registry adapter + production lifecycle binding → **W11 generator slice** (days out).
- `runtime.support_status` vocabulary → **W8 Column Open**.

## 9. Handoff

**Closed:** D-1'–D-15 as tabled.
**Open evidence gate — G6 bind-port origin (AP-1):**
- **A.** Existing authoritative bind-port field found → use it.
- **B.** Endpoint-port equivalence proven for the current vLLM corpus → adapter derives with an explicit validated precondition.
- **C.** No authoritative origin/equivalence → **concept amendment required before AP-2/AP-4**; operator-level, never a local executor decision.
**Baseline:** `af559279`, clean, six-gate 6,323+23. **Next:** AP-1 Work Order (read-only, Windows-CC).
