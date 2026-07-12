# Automated LLM & Runtime Lifecycle Backbone — Strategic Framework + Backlog Alignment

**Version:** v0.4 (Triangle-reviewed: ChatGPT + Gemini)
**Status:** APPROVED — pending per-BL IST pass.
**Scope:** Strategic framework, backlog alignment, modular implementation sequence.
**Non-Scope:** Implementation concept, code AP plan.
**System:** Gepetto OS

---

## 0. Document Rules

- This is a **frame**: a map of capabilities **not yet built**. It is not a changelog of what exists.
- **Shrink rule:** when a phase's BL is implemented and merged, it is **removed** from this document and replaced by a single "Done" reference to the resulting functionality (Fact Sheet / Golden Path / module path).
- **Done is per-phase, not per-pipeline.** A capability phase is done when **its own acceptance boundary** is implemented, documented and referenced — not when the launcher finally shows something. (Most phases finish long before anything is launcher-visible.) The full end-to-end lifecycle slice reaches done at `launcher_visible`.
- Tables > prose. English.

---

## 1. Executive Summary

Gepetto OS needs a controlled lifecycle for discovering, staging, assessing, approving and deploying LLM models and runtime images.

This must **not** be built as one large end-to-end automation feature — that would couple HF discovery, downloads, profile generation, device launch, staging, assessment, scoring, approval, registry mutation, deployment and UI into a chain where every step depends on every other already working.

Instead it is built as a **Capability Backbone**:

> Build useful standalone capabilities first. Connect them into an end-to-end process only after each capability has a stable contract, owner and observable behavior.

---

## 2. Strategic Boundary

### 2.1 In Scope

```text
Candidate -> Downloaded -> RuntimePlan -> StagingInstance -> AssessmentRun
-> RankedResult -> PromotionDecision -> ApprovedProfile -> DeployedProfile -> RuntimeLauncherVisible
```

Model intake · runtime planning (vLLM first, TensorRT, later SGLang) · profile generation · staging · assessment · runtime regression · promotion · deployment · UI integration (last).

### 2.2 Out of Scope

Genuinely adjacent items that could otherwise creep in:

| Topic | Reason |
|-------|--------|
| Full Epoptis rebuild | This frame only defines the required observation hooks |
| Full E³ design | This frame only defines the scoring/ranking boundary |
| Fully autonomous approval | Current MK phase keeps operator approval |
| Multi-operator workflow | Separate security/governance problem |

*(Open operator decision — see handoff: both reviewers asked to additionally name "Asymmetric Agentic Orchestration" here as a guardrail, since it was wrongly pulled in twice. Left out per prior operator instruction; one word adds it.)*

---

## 3. Design Principle

> Every capability must be useful before the complete lifecycle exists.

| Capability | Immediate Value | Later Lifecycle Role |
|-----------|-----------------|---------------------|
| RuntimePlan Contract | Shared typed schema for every later component | Foundation of generation/staging/deploy |
| Profile Generator Core | Safe runtime plans from existing Registry rows | Basis for staging and deployment |
| Registry Reconstructability | Production profile state recoverable | Safety prerequisite for automatic promotion |
| Local Model Intake | Analyze local model dirs without HF automation | Reused after HF downloads |
| Staging Runtime Lifecycle | Start/clean up isolated test containers | Required before assessment |
| Minimal Assessment Harness | Compare real runtime behavior | Basis for ranking |
| Script/Spec Preview Emitter | Show deterministic artifacts before approval | Governance sees what it approves |
| Promotion Gate | Operator approves assessed candidates + artifacts | Governance transition |
| Production Emit/Install | Generate/install production artifacts | Final automation |
| HF Discovery & Download | Find/stage external candidates | Entry point for automated intake |
| Runtime Regression Harness | Test new runtime images safely | Runtime CI/CD gate |
| UI Integration | Trigger/inspect lifecycle actions | Last-mile operator experience |

---

## 4. Lifecycle State Model

Explicit states instead of overloaded flags like `ACTIVE`.

| State | Meaning | Proposed Owner |
|-------|---------|----------------|
| `candidate` | Discovered or locally registered possible input | EC/S0 |
| `downloaded` | Artifacts in a staging cache | EC/S0 |
| `intake_checked` | Local metadata analyzed, compat risks recorded | EC/S0 |
| `runtime_plan` | Typed launch plan for a specific runtime/device | EC/S0 Profile Generator |
| `staging_instance` | Temporary runtime on a staging port | S2 + device-local Agent |
| `assessment_run` | Raw test execution data | Epoptis |
| `ranked_result` | Operative ranking derived from assessment data | E³ (see §5 bridging rule) |
| `promotion_decision` | Operator/MK approved or rejected | MK |
| `approved_profile` | Production runtime profile in Registry | EC/S0 |
| `deployed_profile` | Device-local script/spec on target device | EC Agent / Spark repo |
| `launcher_visible` | RuntimeLauncher can display/start the profile | S2/UI DTO |

**Approved ≠ deployed ≠ running ≠ selected.** These are distinct states; do not collapse them into one `ACTIVE`. The two states downstream of this lifecycle — `running_instance` (a container is up) and `active_runtime` (the currently selected/bound runtime per client) — are **runtime-binding states owned by BL-036**, where `runtime_instances.runtime_status` becomes the canonical source of truth and RuntimeManager memory becomes a read-through cache. This lifecycle ends at `launcher_visible` and hands off there.

---

## 5. Semantic Ownership

The lifecycle preserves Target Architecture boundaries.

| Concern | Owner | Forbidden Shortcut |
|---------|-------|-------------------|
| Raw runtime/assessment events | Epoptis | Assessment script deciding production status |
| Operative score/ranking | E³ | Registry computing quality scores implicitly |
| Approval/rejection | MK | UI button mutating production state without a decision record |
| Policy enforcement | M² | S2 or Agent deciding trust/permission |
| Runtime/profile operational state | EC/S0 | MK or M² owning runtime profile data |
| Device-local process execution | EC Agent | UI or M² calling Docker/WSL directly |
| Runtime orchestration | S2 | A utility script becoming a hidden orchestrator |
| UI presentation | S3/UI | UI keeping its own model/profile truth |

**Two rules that pin the soft spots:**

- **Ranking until E³ exists.** E³ is a Target-Architecture domain with no implementation and no BL yet (full E³ is out of scope here). So the harness emits **raw metrics only** (Epoptis-owned), and the MVP ranking is a **thin, operator-readable scoring derivation** over those metrics — documented, inspectable, explicitly provisional, living at the Promotion Gate. It is the seed that later graduates into E³. No component computes a hidden quality score.
- **Actor authentication on the command path (BL-062).** From Staging onward, S2 instructs a device-local Agent to start/stop containers and install artifacts. When S2 tells the Spark Agent "start container X", that is effectively **remote code execution**, authenticated today only by an unsigned `X-Client-Id` header (BL-062 S-10/S-11). Authenticating the actor is not the same as enforcing policy on it. Until BL-062 (or a minimal signed-actor subset) exists, lifecycle staging/deployment is restricted to **manually initiated, trusted-operator mode against one explicitly configured MVP device** — no unattended execution, no multi-device deployment, no auto-discovery, no remote exposure beyond the configured MVP path. Because the MVP target (Spark) is a separate host reached over the LAN, this is a **named, temporary trusted-LAN exception — not localhost-trust**. BL-062 is a precondition for any unattended or multi-device deployment.

---

## 6. Target Lifecycle Flow

```text
1. Discover candidate            8. Derive ranking (provisional, §5)
2. Download / register local     9. Operator/MK approves promotion (+ artifact preview)
3. Run local intake             10. Create approved Registry profile
4. Generate RuntimePlan         11. Generate + install deployment artifacts
5. Launch staging instance      12. Deploy to target device
6. Run assessment               13. RuntimeLauncher displays profile
7. Store raw metrics
```

This is the final pipeline. Implementation must not follow it as a single WP — see §9.

### 6.5 MVP Target-Device Decision

"Defer multi-device (BL-036)" only holds cleanly if the MVP target device **already has a capable Agent**, because Phase 5 (Staging) needs that device's Agent to launch arbitrary runtimes on staging ports.

| MVP target | Consequence |
|-----------|-------------|
| **Spark** (recommended) | An Agent already runs (`Spark Agent v0.5.0`). BL-036 stays deferred. Open IST item: can it start *staging* instances on dedicated ports alongside production and clean them up idempotently? (Likely a small extension.) |
| **ProArt** | Different hardware class (RTX 5090 / 24 GB vs Spark 128 GB UMA) and **no deployed worker Agent yet**. A Windows/WSL2 Agent (Docker-socket handling) does not exist — choosing ProArt would chain the entire lifecycle backlog to an OS-level Agent-development problem and pull BL-036 forward into Phase 5. |

**Recommendation: Spark as the MVP target.** Assessing models *for ProArt's hardware class* becomes a deliberate later milestone (it needs ProArt's Agent first), not an accidental MVP dependency. *(Decision not yet locked — lock before IST.)*

---

## 7. Modular Implementation Strategy

Phase numbers below match the execution sequence in §9.

### Phase 1 — RuntimePlan Contract · *anchor BL-050 → BL-050b*
The typed, runtime-neutral contract shared by intake, generator, staging, assessment and deployment. **Built first — it is the foundation every later component fills.** Groups: Identity · Target (device, runtime, image) · Memory (size, usable memory, kv-cache budget, context limit) · Runtime args (**parser**, **chat_template**, guided decoding, quant flags) · Mounts · Ports (staging/production) · Constraints · Provenance (generated_by, rule_version, input_hash) · Risk (warnings, blocked_reasons). Deterministic serialization, idempotent regeneration, no free-text parsing.

**Parser belongs to the profile, not the model — and parser + chat_template are an inextricable pair.** A tool-call parser (`hermes`, `llama4_pythonic`, …) must match the model family's chat template, never assigned per-model by reputation. It also breaks instantly if the model is started without the exact matching Jinja chat template that teaches the model how to format tool calls. **The RuntimePlan must bind `parser` and `chat_template` together; assigning a parser without explicitly enforcing the matching chat template in the runtime args is a critical error.** This is the `fc_parser` field (today 22/22 NULL, split across `Spark/profiles/*_start.sh` and `execution_profiles.yaml`, with the Spark Agent not reading the YAML — overlaps BL-050/BL-069). Provenance via `rule_version`; a mismatched/unknown parser is a `risk` warning, never a silent default. The same model under two parsers is two RuntimePlans.

### Phase 2 — Profile Generator Core / Preview · *anchor BL-050 → BL-050a*
Smallest useful generator. **Input: an existing `runtime_instances` row only.** Output: typed `RuntimePlan` preview + human-readable/command preview. **No local model intake, no candidate analysis, no download, no production mutation, no container start.** (Keeping the input to Registry rows keeps BL-050a aligned with today's BL-050 scope — DB → Script + Spec — and prevents it from re-implementing Local Model Intake, which is Phase 4.)

### Phase 3 — Registry Reconstructability · *anchor BL-054*
Production Registry profile state recoverable from Git-tracked artifacts (preferred: JSON + Pydantic seed, readable diffs). Roundtrip-validated. **Precondition for any automatic promotion.**

### Phase 4 — Local Model Intake & Candidate Report · *new BL*
From a local model path → typed `CandidateReport` (architecture, size estimate, format/quant hints, risk flags [trust_remote_code, missing tokenizer, unknown architecture, gated-source unknown], runtime_fit_hint, generator_compatibility). Works without HF API; no runtime start; no Registry mutation. Reused by manual downloads and later HF discovery.

### Phase 5 — Staging Runtime Lifecycle Contract · *new BL*
Start/inspect/stop/clean temporary instances on dedicated staging ports. Boundary `S2 -> device-local Agent -> runtime`. Operations: `stage_start(RuntimePlan)`, `stage_status`, `stage_stop`, `stage_cleanup`, `stage_logs`. Idempotent stop/cleanup, bounded logs, staging ports separate from production, no production mutation. Runs against the decided MVP target (§6.5) in trusted-operator mode per the BL-062 rule (§5).

### Phase 6 — Minimal Assessment Harness · *anchor BL-052 → BL-052a*
Small reproducible harness before any 50-prompt catalog.

| Group | Tests |
|-------|-------|
| Launch | health, simple completion |
| Parser | one tool call, one structured output |
| Worker-fit | one file/code reasoning task |
| Performance | TTFT, tokens/s, timeout |

Output: `AssessmentRun`. Raw events/metrics → Epoptis; ranking → E³ (provisional, §5); promotion → MK. HTTP-only, runs against the staging port, structured result JSON, no Registry mutation, no approval.

**Tool-Use is the dominant axis, measured through the real Gepetto path.** For Gepetto the whole Worker architecture depends on FC-fidelity, so the harness output must let the ranking weight Parser/Worker-fit above raw Launch/Performance. A generic tool-call score says nothing about behavior through the **actual** path (real runtime + real `parser`/`chat_template` + `worker_loop` + governed system prompt) — exactly the variables that break tool-calling — so the harness exercises the model **as it will run in Gepetto** (real staging RuntimePlan, real parser, worker-shaped tool schemas), not an abstract chat endpoint. The Phase-5 staging instance enables this for free. **External leaderboard scores are candidate-input only, never entered into the ranking** — the Center exists to measure, not to trust leaderboard prose.

### Phase 7 — Script/Spec Preview Emitter · *anchor BL-050 → BL-050c*
**Before promotion**, the Generator deterministically emits a *preview* of the artifacts a RuntimePlan would produce: shell script, Agent spec YAML, runtime args, parser, chat_template, mounts, ports, image tag, constraints, warnings. No write, no install. This exists so MK approves concrete artifacts, not an abstract plan — governance must not approve blind.

### Phase 8 — Promotion Gate & Ranking Contract · *new BL*
`AssessmentRun -> RankedResult -> MK PromotionDecision -> Registry approved profile`. Decision record: candidate_id, assessment_run_ids, ranked_result_id, operator_decision, rationale, target_device, **runtime_plan_hash**, **artifact_preview_hashes**, timestamp. MK owns approval; assessment cannot approve; Registry mutation only after approval; UI button is intent only. `ranked_result_id` references the provisional pre-E³ derivation (§5). The hashes pin the exact plan **and** the exact artifacts approved — "approved" means "approved *under this RuntimePlan and these artifacts*".

### Phase 9 — Production Emit/Install + S2-visible profile · *anchor BL-050 → BL-050d, BL-036*
**After promotion**, write the approved Registry profile, emit + install the production script + Agent spec YAML on the target device, and let S2 detect availability so the profile is **S2-visible**. Artifacts derived from Registry; device paths configured not hardcoded; S2 remains orchestrator; manual fallback exists. **First end-to-end forward path completes here** (on-disk model → assessed → approved → installed artifacts → S2-visible profile). Final RuntimeLauncher *UI* visibility waits for BL-073 (Phase 14) — the forward path is not artificially gated on the UI store.

### Phase 10 — Hugging Face Discovery & Download Staging · *new BL*
Device/runtime-constrained HF search → candidate list → operator selects → staging-cache download → Local Intake. **HF metadata is advisory, not authoritative** — final compatibility is decided by Local Intake + Staging + Assessment. Explicit gated/unavailable/risky handling; records rejection reasons; no approved profile; no deploy.

Device-profile-aware filtering needs a **runtime-capability model** (does vLLM 0.15.1 / TRT rc7 support this architecture + quantization?), not a VRAM/size heuristic. And **do not trust HF quantization tags blindly**: a tag may say `FP4`/`NVFP4` but HF often omits the underlying quantization *engine* (NVIDIA ModelOpt, TRT-LLM-focused, vs LLM-Compressor, vLLM-focused) — the wrong engine causes boot crashes. The true tensor layout and runtime-fit can only be verified during Local Intake and Staging Launch. Per master.md Research Policy, the HF Hub API filtering surface + metadata reliability + gated/license handling is a **research-brief item** (Perplexity/Gemini), not Claude web research.

### Phase 11 — Runtime Regression Manager · *anchor BL-039 expansion or new BL*
New image → choose approved baseline → staging RuntimePlan → launch → Minimal Harness → compare vs baseline → mark `allowed / blocked / needs_review`. No `:latest` in production. **Off the critical forward path** — a sideways CI/CD guard against image drift (the Phi-4 / FP4↔NVFP4 / container-drift class).

### Phase 12 — BL-062 Identity Gate
The minimal signed-actor subset (or full BL-062 identity contract) lands here, **before anything below leaves the single configured MVP device**. Co-design with BL-036.

### Phase 13 — Multi-device Deployment Integration · *anchor BL-036*
Per-worker deployment after the single-target lifecycle works: per-client/per-device artifacts, multiple device-local Agents, ProArt Agent build.

### Phase 14 — UI Integration · *anchor BL-073*
RuntimeLauncher visibility for new approved profiles consumes a **shared RuntimeProfile store** at the serviceHub (not panel-local state — today's ChatView↔RuntimeLaunchPanel cross-panel coupling). UI last.

---

## 8. BacklogMaster Amendment Pack

| BL | Amendment |
|----|-----------|
| **BL-050** | Slice (execution order): **BL-050b RuntimePlan Contract → BL-050a Generator Core / Registry-row Preview → BL-050c Script/Spec Preview Emitter → BL-050d Production Emit/Install → BL-050e Roundtrip Verification.** Contract precedes the generator that fills it. Watchpoint: no hardcoded paths/tags/parser/model-IDs — from config/DB/lab-rule tables; parser bound to chat_template. |
| **BL-054** | Any automated creation/promotion of `runtime_instances` requires BL-054 first. Concept question: keep production rows clean, introduce candidate/staging/assessment records separately (default recommendation). |
| **BL-052** | Assessment starts as minimal harness before 50-prompt catalog. Split: BL-052a Minimal Harness · BL-052b Result Schema · BL-052c Catalog Expansion · BL-052d Regression Mode. Raw metrics → Epoptis; ranking → E³; promotion → MK; no production mutation. |
| **BL-039** | Evolve into "Runtime Image Discovery & Regression Manager": stage new pinned images vs approved profiles, run Minimal Harness, mark allowed/blocked/needs_review. No `:latest`. Depends on Staging + Minimal Harness. |
| **BL-036** | Full per-worker automated deployment depends on BL-036. Earlier slices operate on one explicit target device. Owns the post-`launcher_visible` runtime-binding states (`running_instance`, `active_runtime`) and DB-first status. |
| **BL-062** | Lifecycle dependency: Staging (S2→Agent) and Deployment are privileged RCE-class command paths. Until BL-062's identity contract (or a minimal signed-actor subset) exists, lifecycle staging/deployment is manually initiated, trusted-operator, single configured MVP device only — a named temporary trusted-LAN exception, not localhost-trust. Precondition for unattended/multi-device. Co-design with BL-036. |
| **BL-073** | RuntimeLauncher visibility for new approved profiles consumes a shared RuntimeProfile store, not panel-local state. UI integration waits for BL-073 (or equivalent). |

**New BLs proposed:**

| Title | Module | Comp | Type | Scope | Size | Maturity |
|-------|--------|------|------|-------|------|----------|
| Local Model Intake & Candidate Report | EC | S0 | NEW | CROSS | M | IDEA |
| Staging Runtime Lifecycle Contract | EC | S2+Agent | **FEAT** | CROSS | M | IDEA |
| Hugging Face Discovery & Download Staging | EC | S2/S0 | FEAT | CROSS | M/L | IDEA |
| Promotion Gate & Ranking Contract | CROSS | MK+E3+EPOPTIS+EC | NEW | ARCH | M/L | IDEA |

*(Staging Runtime Lifecycle changed NEW→FEAT: it is a cross-service contract between S2 and Agent, not a new module. "NEW" would signal a new building block and quietly undercut the "no new hidden orchestrator" rule.)*

---

## 9. Recommended Sequence

**The operative active sequence lives only in `master.md` and is authoritative there.** Lifecycle work begins after that active line closes. As of writing, master.md's active line is `BL-076 → BL-064 → BL-026` — verify against master.md at IST time rather than trusting this document, which must not re-embed an operative sequence that goes stale on the next close.

After the active line closes:

| # | Work | Anchor |
|---|------|--------|
| 1 | RuntimePlan Contract (parser+chat_template bound) | BL-050b |
| 2 | Profile Generator Core — Registry-row Preview only | BL-050a |
| 3 | Registry Reconstructability | BL-054 |
| 4 | Local Model Intake & Candidate Report | new |
| 5 | Staging Runtime Lifecycle Contract (Spark, trusted-operator) | new |
| 6 | Minimal Assessment Harness (tool-use-weighted, real path) | BL-052a |
| 7 | Script/Spec Preview Emitter | BL-050c |
| 8 | Promotion Gate & Ranking Contract (RuntimePlan + artifact preview hashes) | new |
| 9 | Production Emit/Install + S2-visible profile | BL-050d |
| — | **🔒 first end-to-end forward path complete (on-disk model → S2-visible)** | milestone |
| 10 | HF Discovery & Download Staging | new |
| 11 | Runtime Regression Manager | BL-039 |
| — | **🔒 BL-062 identity contract — gate before anything below leaves the MVP device** | |
| 12 | BL-062 signed-actor subset / full identity | BL-062 |
| 13 | Multi-device deployment integration | BL-036 |
| 14 | UI store + final RuntimeLauncher UI | BL-073 |

---

## 10. Open IST Questions (for later per-BL Concept passes)

| Area | Question |
|------|----------|
| MVP target device | Locked to Spark? If ProArt, BL-036 Agent-build (Windows/WSL2 Docker-socket) pulls into Phase 5. |
| Spark Agent staging | Can `v0.5.0` start staging instances on dedicated ports alongside production and clean up idempotently — or is that a new capability? |
| **Runtime generation rules / lab rules** | Where do they live — DB table, versioned YAML, Python strategy constants, or hybrid (code strategy + data rules)? Parser, max_context, gpu_memory_utilization, mount paths, template choices and runtime quirks must not become Python `if "qwen" in name:` chains (Coding-Invariant: replaceable implementations, no hardcoded runtime/model/path). Decide early. |
| **Failure & rollback semantics** | What are the failure states for `stage_start/stop/cleanup` and `production_install/start`? Specifically: artifact write fails → does promotion roll back, or stay approved-but-not-deployed? Runtime fails to start → approved-but-not-running? (Reinforces approved ≠ deployed ≠ running, §4.) Candidate for its own Failure State Model at concept time. |
| Registry schema | Candidate/RuntimePlan/Assessment refs added cleanly, or separate tables? |
| Profile Generator stubs | What exists from BL-050 / `spec_generator.py`? |
| Assessment Center | What exists in `Gepetto/Epoptis/assessment/`, what is stale? |
| Runtime profiles | Which current profiles serve as roundtrip baseline? |
| Parser provenance | `fc_parser` NULL + split across `*_start.sh`/`execution_profiles.yaml` — which is the source of truth the RuntimePlan reads? (BL-050/BL-069) |
| Provisional ranking home | Where does the pre-E³ scoring derivation live so it stays inspectable? |
| Agent command authn | Minimal signed-actor subset of BL-062 needed before Phase 9/12 vs full contract? |
| Path model | Where does WSL/Linux/Windows path translation live? |
| Correlation | RESOLVED by BL-063 close (2026-07-12): canonical UUIDv4 per execution; lifecycle operations mint their OWN correlation ids (not children of prompt correlation); body-less hops inherit the header transport rule (`X-Correlation-Id`, BL-063 concept §3.3 last row). |
| **BL-054 watchpoint** | Lifecycle automation increases dependence on `registry.db`. BL-054 now covers reconstructability **and** backup/recovery as one merged item. BL-054 stays a watchpoint before high-frequency automatic mutation — make visible, do not pull forward. |

---

## 11. Concept Justification Gate

| Question | Answer |
|----------|--------|
| Simplify architecture? | Yes — capability slices instead of one monolithic lifecycle WP. |
| Eliminate or relocate complexity? | Exposes lifecycle states and owners instead of hiding complexity behind a UI button. |
| Unblock downstream WPs? | Yes: BL-050, BL-052, BL-054, BL-039, BL-036, future discovery/promotion. |
| Fix a demonstrated problem? | Yes: profile/runtime state partly manual, generation not automated, assessment reactivation deferred. |
| Resolve Target Architecture mismatch? | Prevents assessment/UI/runtime services from owning decisions belonging to Epoptis/E³/MK/EC-S0. |

**Verdict:** APPROVED for strategic framework (ChatGPT + Gemini Triangle). Not implementation-ready until per-BL IST pass. First IST cut: **BL-050b RuntimePlan Contract → BL-050a Generator Core** (code-review Registry, Spark Agent v0.5.0, `spec_generator.py`); before any automatic promotion: **BL-054**.