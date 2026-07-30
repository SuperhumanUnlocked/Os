# BL-052 W6-B — Script Projection Slice — Concept

**Version:** v1.0 (APPROVED — operator 2026-07-29; Triangle round 3 waived by operator ruling: no substantial gain expected) · **Date:** 2026-07-29
**Branch:** `feature/bl-052-campaign` · **Baseline:** post `bl-052-w6a-done`
**Scope ruling (operator, D-B1):** vLLM script projection only; spec→W11; TRT deferred to W8 TRT Column Open prep; SGLang analog. W6 closes with W6-B as the **vLLM assessment projection capability**; **W6-B establishes the generated replacement path — W8 performs the first authorized replacement.**
**Review provenance:** r1 ChatGPT BLOCK/Gemini PASS · r2 ChatGPT BLOCK/Gemini PASS — all findings folded in across v0.2–v0.3. Operator rulings: D-B1, D-B4' (SCRIPT_READY), D-B7' (projection manifest), D-B10 (`set -eu`).

---

## 0. Premises

- **AI-for-AI, cold-start contract.** §2 = current verified baseline (BL-052-W6B-IST-1, 2026-07-29); contradictory live evidence reopens findings — surfaced, never absorbed.
- **Inherited (W6-A):** EC = stdlib-only instrument, never imports an organ; organs own their evidence forms; emission never feeds back; payload/envelope split; omit-absent hashing; no live start (I12); readiness S2-owned.
- **I13:** `project-launch` closes the **RenderedLaunchV1** capability (`DUE_W6B`) by consuming it. Its own output contract `LaunchScriptProjectionV1` is registered **consumer-pending `DUE_W8_OR_W11`** — producing a record never proves its consumption.
- **W8 acceptance gate:** the first authorized cell renders **and projects** through this exact path.

## 1. Context

W6-A delivered COMMAND_READY. The 16 hand-written Spark scripts remain the only executable launch truth. W6-B replaces the hand-written script for the assessment stage: the script becomes a projection of records, never an edited truth.

## 2. IST — current verified baseline (BL-052-W6B-IST-1, 2026-07-29)

| # | Fact | Anchor |
|---|---|---|
| B-1 | Uniform container grammar across 16 scripts (name, -d, --gpus all, --ipc host, --network host, 2 ulimits, hf-cache mount, -e HF_TOKEN); deltas: tiktoken -e/-v ×3, image pins, TRT heredoc form. No -p/--restart/--rm; mounts rw; images pinned by tag only | IST Q1 |
| B-2 | 11 container tokens without typed home (G5); `resource_limits` = untyped bucket, `{}` in the only real record | IST Q2 |
| B-3 | Secrets: `source ~/.config/gepetto/secrets.env` (device fact) + `-e HF_TOKEN="$HF_TOKEN"`; **secrets.env is export-format shell** (window-proven); `--env-file` incompatible; everything needed is a name | IST Q3 |
| B-4 | Run manifest production-consumed: `failure.py:101-129` reads `effective_params` on SCRIPT_FAILED; argv fallback documented inferior | IST Q4 |
| B-5 | Scripts perform zero readiness checks; real readiness = S2 `_health_phase`; 0/10 policy fields exercisable | IST Q5 |
| B-6 | Spec 1.1 = one reader (device-agent resolver); Registry authority → W11 | IST Q6 |
| B-7 | Role addition reacts in five validator sites; `renderer_input` grammar cannot carry script bytes | IST Q7 |
| B-8 | EC dock: STRATEGIES + RenderResult; PLAN_AXES forces classification; FORBIDDEN_FIELD_MARKERS bans digest/profile/snapshot/hash in plan field names | IST Q8/R6 |
| B-9 | Comparison honest only for the 10 vLLM scripts, subset-only, four legitimate deltas: `--revision` (generated-only) · profile-held dtype/quant · docker-run wrapper vs in-container argv · digest-pin vs tag-pin | IST Q9 |
| B-10 | Status without a start = completeness claim, never observation | IST Q10 |
| B-11 | IPv6 trigger unmet | IST Q11 |
| B-12 | Bundle 1:1 invariant → generated-script reachability = W8/W11 | IST Q12 |

## 3. Design

### 3.1 Topology

```
E³ (six-gated)                                     EC/launch (stdlib-only)
project-launch CLI
 → validate RenderedLaunchV1 (+profile,RL)         ┌──────────────────────────────────┐
 → projection adapter:                              │ docker_bash_projector.py         │
   artifact + RL container/secret facts             │ ScriptPlan → script text (Bash)  │
   + manifest payload (E³-built, opaque bytes) ──→  │ · Shell Projection Contract      │
   → ScriptPlan (neutral, non-persisted)            │ · policy prologue (versioned)    │
 ← script text                                      │ · opaque manifest write block    │
 → LaunchScriptProjectionV1 (SCRIPT_READY)          │   (base64 → decode → tmp+rename) │
 → ArtifactBinding LAUNCH_SCRIPT → manifest+file    └──────────────────────────────────┘
 → atomic .sh write (+ overwrite policy)
```

- **Manifest ownership (D-B9):** E³ builds the payload (schema, version, `effective_params`); EC receives **opaque bytes** and never learns a JSON key or schema version — **import-law test enforces opacity**. The `failure.py` `effective_params` pin is an E³ integration test.
- **Projector = `docker_bash_projector`** — the dialect is in the name.
- **Policy (EC-owned, versioned with projector id/version):** cleanup + name-race prologue · no-`--rm` retention · `set -eu` (D-B10; deliberate, tested deviation from the real scripts' `set -e`: `-u` fails a start on a missing secret variable instead of passing through empty) · echo epilogue. Policy is projector truth, not record truth.

### 3.2 Shell Projection Contract

- **Canonical script bytes (AP-1a-verified 2026-07-29):** dialect **Bash** · shebang exactly `#!/bin/bash` (uniform 18/18 real scripts) · UTF-8 without BOM · LF line endings (blob **and** working tree confirmed via `git ls-files --eol`; an earlier CRLF reading was a measurement-channel artifact of the executor's cygwin cat — structural tests compare LF bytes) · exactly one final newline · `set -eu`. Same ScriptPlan ⇒ identical bytes ⇒ identical content digest — platform-independent, test-pinned.
- Closed grammar per field; identifiers **validated**, not merely quoted; **one** EC-owned POSIX quoting function for every path/token; argv quoted token-wise, never string concatenation; refusal on newline/NUL/control chars; adversarial tests (spaces, quotes, `$()`, backticks, `;`, newlines) per field class.
- **Opaque manifest emission:** E³ serializes canonical UTF-8 JSON → EC encodes deterministic Base64 → script decodes via contracted `base64 -d` → writes to temp file → `mv` to `manifest_path` (**atomic**; an aborted start leaves no half-written JSON). **Roundtrip test proves byte-exactness** for adversarial payloads. Device prerequisite verified (operator 2026-07-29): `base64` present on spark-509a (`/usr/bin/base64`) — recorded as an AP-3 precondition.

### 3.3 G5 — typed container surface (closed v1 vocabularies; extension additive, unknown refused)

ResolvedLaunchV1, additive optional (D-16 mechanics: omit-absent, hash-stable):

| Field | v1 type/vocabulary | Invariant |
|---|---|---|
| `network_mode` | `{host, bridge}` | `publish_map` legal **iff** `bridge`; `host` ⇒ publish absent |
| `ipc_mode` | `{host}` | — |
| `gpu_request` | `{all}` (literal; evidence 16/16) | — |
| `ulimits` | mapping name→`{soft:int, hard:int}`; names `{memlock, stack}`; `-1` = unlimited | canonical key-sorted (hash-order test); projection emits `name=<soft>` iff soft==hard, else `name=<soft>:<hard>` (byte fidelity vs real scripts; AP-1a) |
| `publish_map` | list of `{host_port:int 1..65535, container_port:int 1..65535}` — `protocol` dropped from v1 (E3 ruling 2026-07-29: no real value attests one; re-added only on evidence) | see network_mode |
| `secrets_source_path` | absolute or `~`-prefixed POSIX path, shell-contract-clean | — |
| `mounts[].mode` | `{rw, ro}` — **declared deliberate tightening** of the existing free-token validator (E2 ruling 2026-07-29; retro-free: zero real RL records exist) | `source_path` required-for-projection |

`container_name` **(AP-1a verdict 2026-07-29: NOT_DERIVABLE — E1 ruling):** authored truth and a live cross-service join key (S0 stores it, S2 + device agent read `/tmp/gepetto_run_${CONTAINER_NAME}.json`); an E³ derivation rule would mint a second truth source for a live join key. **RL field authorized:** additive optional, grammar `[a-z][a-z0-9_]*` (satisfies docker naming + Shell Projection Contract without any quoting path). **Known destructive-by-design collision semantics:** no uniqueness authority exists; the prologue kills any live container of the same name — documented, not solved here; naming authority stays with the operator until the BL-106 ID conventions. Absent required-for-projection field ⇒ refusal, never default. `targets.py` untouched in W6-B.

### 3.4 G11 — secret binding projection

- **Name-only passthrough:** the projector emits `-e NAME` — no value expansion, nothing reaches the docker argv. Basis: `secrets.env` is export-format (B-3), so `source <path>` exports the variables.
- **Presence guard per binding:** one `: "${NAME:?missing secret binding NAME}"` line before `docker run` — a missing variable fails the start loudly; the expansion happens in the guard, never in the docker argument list.
- Contract tests: no secret value can appear in the docker argv (form-level assertion on emitted text) · export-format assumption pinned as a named precondition · structural guard: reference types, unique valid env names, no refs in ordinary values, validated source path, materialization vocabulary `{SHELL_SOURCE}` (unknown refused).
- Pattern scan (64-hex, `hf_`-prefix) = **labeled defense-in-depth test**, scoped to environment/argument values only. Real value materialization + leak checking = W8 ops.

### 3.5 `LaunchScriptProjectionV1` — one-way identity, honest status

```
LaunchScriptProjectionV1 (payload, digested):
  rendered_launch_digest · resolved_launch_hash · device_id
  projector_id · projector_version · shell_dialect = BASH
  script_content_digest · projection_status = "SCRIPT_READY"
  (NO artifact_binding_ref — identity flows one way)

ArtifactBindingV1 (LAUNCH_SCRIPT role):
  → references the digested manifest + the concrete file
```

- **Identity direction:** the manifest identifies upstream records + projector + script bytes; the **binding** references the manifest — no cycle, everything computable.
- **D-B4' (operator-ratified 2026-07-29):** the only legal v1 status is **`SCRIPT_READY`** — a pure completeness claim (G5 surface present · digest-pinned image · mount sources **declared** · secret mechanism named · device_id · script digest). `EXECUTABLE_VERIFIED` is **refused by name with a message naming W8/W11** (device projection + observation) — the COMMAND_READY precedent. The single-status field is the deliberate upgrade seam. Status ladder: `COMMAND_READY → SCRIPT_READY → EXECUTABLE_VERIFIED` — each step set only by the stage that can prove it.
- Consumer-pending `DUE_W8_OR_W11`. Re-projection under a new projector version ⇒ new manifest; RenderedLaunchV1 never changes.
- Payload/envelope + omit-absent rules apply. FORBIDDEN_FIELD_MARKERS naming discipline applies to ScriptPlan (`image_pin`, never `image_digest`).

### 3.6 `project-launch` — the I13 consumer (closes DUE_W6B)

CLI sibling of `generate-launch`: inputs artifact + profile + RL (+evidence); validates the **artifact** (productive consumption); projects; writes `<container_name>.sh` + `<container_name>.projection.json` *(filename convention, AP-4)* (**atomic** temp+rename; existing target refused unless `--force`) + `LaunchScriptProjectionV1`; prints script digest + projection status; positional args, stream rule, gate-style exit codes. SCENARIO pair extended with the new RL fields — labeled, never corpus. Manifest payload built E³-side.
**Structural test (not consumer):** generated script vs the 10 real vLLM scripts — declared subset-only; **eight named deltas + three decision allowances, asserted both directions** *(AP-3/AP-C/AP-4 2026-07-29)*: the four from B-9 · mount `:mode` suffix · digest-pinned image (known-unverified-until-W8) · absolute-only mount sources (contract is right, scripts are loose) · **D8 setup-statement order** (PM ruling 2026-07-29: accepted — order-independence proven and test-bounded; no cosmetic reorder toward legacy) · plus the DB6/DB9/DB10 decision differences (secret name-only, base64 manifest w/o created_at, `set -eu`) as explicit allowances; the catch-all test fails if allowance set and check set disagree. Comparison is over LF bytes.

## 4. Decisions

| # | Decision | Status |
|---|---|---|
| D-B1 | vLLM only; spec→W11; TRT→W8 TRT prep; SGLang analog; close wording = vLLM assessment projection capability; W8 performs first authorized replacement | CLOSED (operator 2026-07-29) |
| D-B2 | I13 consumer = `project-launch` (RenderedLaunchV1); LaunchScriptProjectionV1 consumer-pending DUE_W8_OR_W11 | CLOSED (r1 both PASS + r2 §1) |
| D-B3'' | G5 closed types per §3.3; container_name via AP-1a; refusal over defaults; targets.py untouched | CLOSED (r1/r2 folds) |
| D-B4' | Status = SCRIPT_READY completeness claim; EXECUTABLE_VERIFIED refused → W8/W11 | CLOSED (operator 2026-07-29) |
| D-B5 | Readiness S2-owned; echo hint only | CLOSED (r1 both PASS) |
| D-B6'' | Secret binding projection: name-only `-e NAME` + presence guard + export-format precondition; structural guard primary; DiD scan labeled + value-scoped | CLOSED (r2 §4 fold) |
| D-B7'' | LaunchScriptProjectionV1 projection manifest; one-way identity, no binding ref inside; RenderedLaunchV1 untouched | CLOSED (operator 2026-07-29 + r2 §1) |
| D-B8'' | `docker_bash_projector`; canonical Bash bytes; ScriptPlan = second EC capability interface | CLOSED (r2 §2 fold) |
| D-B9 | E³ payload / EC opaque bytes; base64 + atomic emission; opacity import-law test | CLOSED (r1 §1 + r2 §3) |
| D-B10 | `set -eu` projector policy v1 | CLOSED (operator 2026-07-29) |
| D-B11 | AP-1a outcomes (operator E1–E4, 2026-07-29): container_name RL field (NOT_DERIVABLE, join-key argument); mounts.mode tightening; publish protocol dropped; shebang `#!/bin/bash`; ulimit single-value rule; base64 + LF device facts verified | CLOSED (operator 2026-07-29) |
| D-B12 | AP-1b open items (2026-07-29): no soft≤hard ulimit invariant in v1 (docker-legal asymmetry, no attesting value); `resolved_artifact_bindings[].mode` tightened to `{rw, ro}` in AP-2 (fence-owned there); `resource_limits` retirement deferred — trigger: still unused at W8 Column Open evidence review → retire in the W11 contract sweep (touches profile_v1, outside W6-B's Untouched fence) | CLOSED (PM ruling, folded 2026-07-29) |

## 5. Affected files

**New:** `EC/launch/docker_bash_projector.py` + `EC/launch/script_plan.py` + EC tests (ScriptPlan contract, shell adversarial, manifest roundtrip, projector determinism, import-law incl. opacity) · `E3/llmac/render/projection_adapter.py` (+ manifest payload builder) · `contracts/launch_script_projection_v1.py` · `tests/e3/test_launch_projection.py` · `tests/e3/test_launch_script_projection_v1_contract.py`
**Extended:** `contracts/resolved_launch_v1.py` (G5 per §3.3, container_name pending AP-1a) · `contracts/artifact_binding_v1.py` (LAUNCH_SCRIPT, five sites) · `cli.py` (`project-launch`) · scenario pair · `gates.py` (atomic per AP) · `test_contract_ownership.py` (DUE_W6B closure + DUE_W8_OR_W11 entry)
**Untouched:** `profile_v1.py` · `targets.py` · `rendered_launch_v1.py` · device scripts/specs · registry · campaign cluster.

## 6. Work packages (gate mapping atomic per AP)

| AP | Content | Commit gate |
|---|---|---|
| AP-1a | **Read-only:** container_name derivability (canonical identity axes) · confirm §3.3 types against live record/mount shapes · shebang uniformity across the 16 scripts. **STOP → operator decision.** No production change. | report only |
| AP-1b | RL additive extension per operator-approved AP-1a outcome + hash-stability + ulimit-order tests + scenario update | six LLMAC gates |
| AP-2 | `LaunchScriptProjectionV1` + LAUNCH_SCRIPT role (five sites) + SCRIPT_READY completeness validator + fences | six LLMAC gates |
| AP-3 | EC projector + ScriptPlan + Shell Projection Contract + policy + opaque-manifest emission + adversarial/roundtrip tests; E³ adapter + payload builder + `effective_params` pin | **T1 = six gates + full EC estate + import law; T3 mandatory before commit** |
| AP-4 | `project-launch` + fence closure + atomic write/overwrite policy + subset structural test + E2E over SCENARIO | six gates + **T3 (first E2E over new CLI)** |
| AP-C | Findings closeout — conditional | per content |
| AP-D | Docs + **W6 close review** (closes W6 as the vLLM assessment projection capability) | six gates |

## 7. Testing

GATE_CONTRACT: RL extension, projection contract, role sites. GATE_RUNTIME: adapter, CLI, projection E2E. EC estate: ScriptPlan contract, shell adversarial per field class, canonical-bytes pin (dialect/shebang/encoding/newline), manifest roundtrip adversarial, projector determinism (identical bytes ⇔ identical digest), import-law incl. payload opacity, DiD scan value-scoped. Refusals: missing required-for-projection field, unknown vocab (ipc/network/materialization), non-vLLM family, control chars, secret-ref misplacement, no-secret-in-docker-argv form assertion, overwrite without --force, EXECUTABLE_VERIFIED. E³ integration: `effective_params` pin against `failure.py` consumption; one-way identity (manifest digestable without binding).

## 8. Deferred (owner + trigger)

- TRT render slice → **W8 TRT Column Open preparation** (after vLLM Visit B, before TRT Visit A); SGLang analog (convention test already forces declaration).
- Spec projection + typed `cli_flags` + Registry supplier → **W11**. Script reachability on device (bundle 1:1) → **W8/W11**.
- Value materialization + leak checking → **W8 ops**. `EXECUTABLE_VERIFIED` → W8/W11 observation. G10 → OWNER OPEN. IPv6 → trigger unmet. `resource_limits` (untyped legacy bucket beside the typed surface) → retire in **W11 contract sweep** iff still unused at W8 Column Open evidence review.
- Device DB as authoritative supplier of the device-bound RL fields + scout-agent coarse selection → **BL-106 + successor** (Andock on the BL-106 card, 2026-07-29; no pre-build in BL-052).

## 9. Handoff

**Closed:** D-B1..D-B12 as tabled. **W6-B CLOSED — and with it W6 (operator GO 2026-07-29; tag `bl-052-w6-done`).** Close evidence: six-gate 7,228+23 · EC/launch estate 502 · T3 10,800+24 (trailing, post-AP-4) · operator E2E smoke over the full three-command chain (generate → project → verify) incl. CLI determinism (identical script digest on re-projection), overwrite refusal, and tamper detection (manifest digest mismatch on manual edit). RenderedLaunchV1 capability CLOSED_BY_CONSUMER (`project-launch`); `launch_script_projection_v1` consumer-pending DUE_W8_OR_W11; W8 acceptance gates recorded (first authorized cell renders **and projects** through this path; `EXECUTABLE_VERIFIED`; image `tag@digest` acceptance). **Next:** operator sequencing — S2 (E³ persistence) vs the pulled-forward W11 generator slice. **Baseline at close:** six-gate 7,228+23 · EC 502 · 60 mapped files · T3 10,800+24.
