# BL-052A-S1 — E³ GATE Core & PRP Harness — Concept

**Version:** v1.0 · **Date:** 2026-07-19 · **Status:** APPROVED (operator 2026-07-19; Triangle: ChatGPT round-1 MAJOR-REVISION 13 points + round-2 APPROVE-after-4-corrections — all applied; Gemini 3 risks + 2 implementation rules — all applied). Program frame: `BL-052A_Integration_Requirements.md` (persisted alongside).

## Premises
- **AI-for-AI; delegation:** Windows-CC implements via self-contained WOs ≤5 KiB (embed IST rows, design instruction, fences, acceptance, git block; labeled Windows-CC/Spark-CC); Spark-CC = on-device read-only probes only; chat = PM/reviewer, trivial edits (≤30 LOC) direct. Multi-commit APs: separately numbered git blocks, strict order (Mirko executes all git).
- **Operating constraints:** S1 introduces no required production-code downtime. **PRP execution may temporarily reserve/interrupt inference capacity on the target device (up to UMA-freeze risk) → operator-controlled maintenance windows only, no productive inference workload.** Full suite green per AP (baseline 3066+1; basetemp `C:\Temp\pytest-gepetto` cleaned before runs).
- **Dependency direction (binding):** `S1 → PRP results → W5 Profile Contract → W6 minimal generator → S2`. S1 snapshots are an explicit exception: `snapshot_origin=MANUAL_PRP`, `qualification_eligible=false`, `profile_hash_authority=MANUAL_PRP`. From S2 on, only W5-conformant (preferably W6-generated) profiles — no second manual profile world.
- **ML v1.1 frozen:** `MEASUREMENT_LOGIC.md` (assessment-contract@v1) is consumed, never edited — **AP-1 performs a pure unchanged `git mv`, no content commit** (title already ownership-neutral; a GATE scope note would re-introduce ownership into the deliberately neutral doc).
- **Scope renegotiable:** deferred items §8 with triggers.

**Glossary:** GATE = LLM Assessment Center (first E³ resident). PRP = pre-contract runtime probes (run_kind=PRP, qualification_layer=null). ML = Gepetto Assessment Measurement Logic v1.1 (rules A–J: identities, validity axes, layers, scoring, manifest). D1 = EC/Discovery (S2 stage). `startup_profile_hash`, `profile_hash_authority` = §3.2. Run states §3.3; evidence states §3.5. Reviewers = ChatGPT + Gemini.

---

## 1. Context
BL-052 W0–W4 delivered: frozen pre-assessment baseline, model/runtime/methodology research, frozen measurement contract (ML v1.1), operator rulings (Assessment Center = wholly E³; Discovery = EC/D1; process flow settled — see Integration Requirements). The legacy Assessment Center (`Gepetto/Epoptis/assessment/`, 677-LOC runner, 14 tests, hardcoded config world, 2/16 coverage) cannot execute the contract. **S1 builds the minimal GATE core and proves it by executing the six PRP probes.** S1 outputs feed W5; S2/S3 get own concepts (§8).
**In scope:** E³/GATE scaffold + ML doc move · device contract capture (AP-2b/2c) · subject/ID/manifest/canonicalization contracts · evidence store (external root, atomic transitions) · ports/adapters/parsers · client/driver/CLI (5 commands) · PRP execution · findings · docs/merge.

## 2. IST — frozen ground truth (live-verified 2026-07-19; do not re-scan)
Full detail: `workspace/BL-052_Baseline_IST_Before_Assessment.md` + W0A/W1/W2/W3 companions (persisted). Load-bearing:
- **2.1 Legacy Center** — `Gepetto/Epoptis/assessment/`: runner 677 LOC; 14 assessments (INFRA×4, CHAT×2, FC×3, PERF×3, RES×2); hardcodes `config.py:32` Spark-IP, `:98` client-id, ports 8001/8002/11434, access-URL, `fc_parser="hermes"`, stale version comment L64; own DEVICES map, no Registry read; 166 result JSONL + 12 summaries (April–July). **Radioactive: read-only for all of S1 except the AP-1 doc move.**
- **2.2 Registry** — `EC/registry/data/registry.db` `runtime_instances`: 55 cols, 16 rows (10 vLLM @26.03.post1, 6 TRT @rc11/rc2), all device=spark, all OFF, `cli_flags={}`/`quirks={}`/`fc_parser=NULL`. GATE reads only; W5 fills.
- **2.3 Launch channel** — agent v1.0.2 active on Spark (BL-029 staged layout `/opt/gepetto/...`); SoT `Gepetto/EC/device_agents/targets/dgx_spark/`: 16 model-start + 2 stop scripts + 16 specs, repo↔device sha256 byte-identical. ProArt: no agent, no profiles (manual docker-run device). **The exact agent/S2 API surface is NOT S1 ground truth** (S1 never calls it — ManualPrpLifecyclePort; capture = S2-concept pre-IST). S1 device facts needed (runtime endpoint behavior, readiness endpoints, cache/revision resolution, real init logs, documented launch procedures) → **AP-2b**, integrated by **AP-2c as dated §2 addendum** (addenda append, never rewrite).
- **2.4 Devices/pins** — Spark GB10/SM121/aarch64, 121Gi UMA, driver 580.159.03, CUDA 13.0; ProArt RTX 5090 24463 MiB, WSL2, driver 610.62. Container pins: vLLM 26.06, SGLang 26.06, TRT rc21 (gpt-oss-120B→26.05). Details Baseline §2.
- **2.5 PRPs** — PRP-1 backend A/B marlin vs flashinfer_b12x (**NVFP4 campaign gate**; correctness/NaN + tok/s + RSS) · PRP-2 TRT rc21 native FC (`tool_calls` populated?) · PRP-3 Gemma-4 stock container + 8k prefill · PRP-4 hybrid-Mamba on ProArt/WSL2 · PRP-5 per-model parser sanity (ACTIVE parser/backend logged) · PRP-6 startup times (timeout budgets). Open prerequisite (→AP-2b): effective cache-path/revision resolution (3 caches on Spark, 2 root-owned).
- **2.6 Contract doc** — `Gepetto/Epoptis/assessment/MEASUREMENT_LOGIC.md` v1.1, title neutral. Move: pure `git mv` → `Gepetto/E3/gate/MEASUREMENT_LOGIC.md`.
- **2.7 D-prefix** — collision grep at AP-1 (master.md §4 + `Gepetto/EC/`).

## 3. Design
**Backbone:** GATE = library + CLI (`uv run -m Gepetto.E3.gate ...`), no daemon/port/M²-surface; sequential single-subject driver; PRPs as first consumer; outbound calls only; everything produced = files under the external evidence root; everything consumed = snapshots + Registry reads.

**3.1 Identities & canonical hashing (closed here, not delegated to AP-3).**
IDs: `subject_id = sha256(canonical_subject_descriptor)` · `campaign_id = sha256(canonical_campaign_descriptor)` · `run_spec_id = sha256(canonical_run_spec)` · `run_event_id = UUIDv7`. **Canonicalization (binding):** UTF-8 · JSON object keys lexicographically sorted · no insignificant whitespace (Python anchor: `json.dumps(obj, sort_keys=True, separators=(',',':'), ensure_ascii=False).encode('utf-8')`) · booleans/null in JSON form · numbers normalized (integers without fraction; floats via `repr` of `float()` round-trip — `0.80`→`0.8`; `1.0` ≠ `1`) · arrays keep semantic order · unordered sets + environment keys sorted before serialization · `null` ≠ omitted field (schema decides per field, never silently equated) · volatile local paths only where they ARE technical identity (model artifact path: yes; temp dirs: no) · **secrets never in descriptors or manifests** · SHA-256 over the resulting bytes. Expanded descriptors live in the manifest; IDs validated before any path use (traversal + collision tests mandatory).

**3.2 Subject snapshot contract + S1 profile hash.**
Versioned schema, minimum fields: `snapshot_schema_version · snapshot_origin (MANUAL_PRP in S1) · subject descriptor (model repo+revision, artifact identity + local artifact reference from AP-2b resolution, quantization/build, runtime image tag+digest, execution mode, expected_backend, expected_parser) · device_id (never IP) · profile_reference · startup_profile_hash · profile_hash_authority · launch_reference (documented procedure ID — never an executable shell string) · endpoint_reference · readiness_budget · context_cap · sampling_regime_defaults · evidence_provenance · qualification_eligible (false in S1)`. Snapshots describe, never execute.
**S1 profile hash:** even a manual PRP start has a concrete configuration — `startup_profile_hash = sha256(canonical_manual_launch_descriptor)`; descriptor fields: runtime image tag+digest · full launch parameters · environment (sorted) · mounts · model path+revision · parser · backend · context cap · endpoint · device_id. `profile_hash_authority ∈ {MANUAL_PRP, W5_PROFILE}`; S1 always MANUAL_PRP. **W5 remains sole owner of the canonical deployable profile format and its production profile hash.**

**3.3 Manual lifecycle as state machine (executable contract).**
Target path (S2+): `GATE → RuntimeLifecyclePort → EC/S2 lifecycle API → agent` (S2 API must offer non-blocking start/job semantics — S2-concept requirement). **Direct GATE→Agent: REJECTED.** S1 uses `ManualPrpLifecyclePort` — PRP-only, temporary, ends with S1, inadmissible for L0–L5, no shell execution from snapshot data.
Run states: `PLANNED → AWAITING_MANUAL_LAUNCH → AWAITING_EVIDENCE → READY → RUNNING → COMPLETED | ABORTED` (+ INVALID via validity gate at any evidence/execution step). Flow: (1) `gate prepare-prp` — validate snapshot · create run_spec_id + run_event_id · **write initial manifest BEFORE the manual start** · print launch instruction. (2) Operator starts runtime (maintenance window). (3) `gate attach-evidence` — ingest init log + device state · copy raw files into bundle (§3.4) · hash sources · verify container/runtime identity vs. snapshot → READY or INVALID. (4) `gate execute-prp` — readiness poll (30 s loop; per-subject budget as loop deadline, Nemotron-class ≥25 min; **never a long blocking HTTP request**) · validity gate · probe · finalize manifest. `gate abort` cancels any pre-RUNNING state; `gate status` lists runs+states. No single interactive blocking command — resumability is the point; pre-launch spec_id+manifest make the manual step correlatable.

**3.4 Runtime evidence — full retention + fail-fast.**
`ManualRuntimeEvidenceProvider` copies COMPLETE capture files into the bundle: `working/<subject>/<campaign>/<event>/raw/runtime-init.log`, `raw/device-state.json`; hash over the STORED raw file; extracted lines with line references; source + capture command documented; `evidence_acquisition=MANUAL_VERIFIED`. Raw logs never enter git. Repo parser fixtures = small sanitized excerpts (init lines only; no tokens/private paths/personal data) each documenting hash+provenance of its full external capture. **Parsers fail-fast:** backend/parser not positively extractable ⇒ NO guessed fallback ⇒ run INVALID (`TELEMETRY_INCOMPLETE`); positively extracted mismatch ⇒ `BACKEND_SUBSTITUTION`. S2 replaces this provider with ONE read-only agent extension (init evidence + device state + inventory).

**3.5 Evidence store — external root + atomic transitions.**
Root: existing Gepetto data-root convention if defined, else `GEPETTO_GATE_EVIDENCE_ROOT` **mandatory** (config layer, empty=unset rule); **no OS-specific default path in code** — missing config = clear startup error. Layout: `working/ · completed/ · aborted/ · indexes/ · outbox/`. Repo carries only summaries, evidence reference records, hash indexes, operator-approved cleaned reports. **Atomic finalization:** temp event dir → manifest exists pre-trial → raw artifacts written+closed → hash index LAST → manifest atomically updated → dir atomically moved to `completed/` → completed bundles never modified by GATE. Crash mid-finalization ⇒ `CORRUPT` on next scan (states: WORKING/COMPLETED/ABORTED/CORRUPT). Retention: PRP bundles kept ≥ until W5 absorbed their results AND S2 closed. Qualification sealing (SEALED) deferred to S3 — design recorded in Integration Requirements §4.

**3.6 Audit events.** E³-owned `AuditEventPort`; S1 impl `FileAuditOutbox → <EVIDENCE_ROOT>/outbox/audit-events.jsonl` (assessment_started, runtime_start_requested, run_completed, run_invalid, assessment_completed; no scores). Future `EpoptisAuditAdapter` consumes. No Epoptis inbox, no cross-domain write.

**3.7 PRP semantics.** Manifests carry `run_kind ∈ {PRP, QUALIFICATION}` + `qualification_layer ∈ {null, L0..L5}`; PRPs: PRP/null. Frozen L0–L5 taxonomy untouched. Full manifests + validity gate apply (I8).

**3.8 Module layout (ports/adapters/parsers physically separated):**
```
Gepetto/E3/gate/
  MEASUREMENT_LOGIC.md          (moved unchanged)
  cli.py  subjects.py  identity.py  validity.py  manifest.py  driver.py  client.py  evidence.py
  ports/       lifecycle.py  runtime_evidence.py  audit.py  device_state.py   (Protocols, DTOs, error contracts ONLY)
  adapters/    manual_prp_lifecycle.py  manual_runtime_evidence.py  file_audit_outbox.py  local_device_state.py
  parsers/     vllm_init.py  sglang_init.py  trtllm_init.py                    (pure fixture-tested extraction)
```

## 4. Decisions (all closed; do not reopen absent new info)
**Round-1 closures (v0.2):** scope = S1-only, S2/S3 own concepts under the persisted program frame · ManualPrpLifecyclePort in S1, target path via S2 from S2, GATE→Agent rejected · manual runtime evidence (Variante B) with full provenance + MANUAL_VERIFIED · evidence root outside repo · AuditEventPort/outbox instead of Epoptis inbox · W5/W6 before S2 with MANUAL_PRP quarantine · run_kind instead of layer=PRP · hash IDs + canonicalization + no unchecked paths · snapshot contract fields fixed · pure git mv to `E3/gate/` · contract capture before adapter code, Spark parts parallel · σ-cuts (no daemon, files-not-DB, PRPs in real harness).
**Round-2 delta:**
| Decision | Rationale |
|---|---|
| `startup_profile_hash` non-null via canonical manual launch descriptor; `profile_hash_authority` | subject_id contract-conformant in S1; W5 keeps production-hash ownership |
| AP-1 = pure `git mv`, zero ML content edits | frozen means frozen; scope note would re-add ownership |
| Manual lifecycle = 6-state machine + 5 CLI commands; spec_id+manifest pre-launch | executable, resumable, correlatable |
| Persist Int.Req. + concept AT approval; AP-2a removed (→ S2 pre-IST) | cold-start integrity; no S1 consumer for agent/S2 API |
| Full raw capture retained; sanitized fixtures in repo with provenance | hash re-verifiability |
| ports/adapters/parsers physical split | replaceability made real |
| Canonicalization algorithm fixed in concept (numbers, null≠omitted, dumps params) | deterministic contract not delegated |
| Atomic finalization + CORRUPT + retention floor | crash semantics defined |
| No OS default path (data-root convention else mandatory ENV) | platform neutrality |
| AP-2b read-only NO commit; AP-2c curates + commits | one writer per branch; sanitization gate |
| Parsers fail-fast → INVALID, never guessed fallback | ML C-rules integrity |

## 5. Affected Files
| File | Change | ~Lines |
|---|---|---|
| `Gepetto/E3/gate/**` (per §3.8, new) | new module | ~1100 |
| `Gepetto/E3/gate/MEASUREMENT_LOGIC.md` | pure git mv | 0 |
| config layer (`GEPETTO_GATE_EVIDENCE_ROOT` + data-root fallback) | new key via existing loader conventions (empty=unset) | ~15 |
| `tests/e3/**` (new) | canonicalization (numbers, null-vs-omitted, traversal, collisions) · validity axes · manifest H2+run_kind · evidence atomicity/CORRUPT · state-machine matrix · fail-fast parser fixtures incl. negatives | ~750 |
| `workspace/master.md` §4/§6 | E³ row + close-out (AP-11) | ~10 |

## 6. Work Packages
DoD: no dead code (same commit), AI-optimized comments, full suite green per AP.
| AP | Title | Content | Commit |
|----|-------|---------|--------|
| **AP-0** | Branch | `feature/bl-052a-s1` | — |
| **AP-1** | Scaffold + ML move | E3/gate dirs (§3.8) + D-collision grep (2.7); then pure `git mv` — **two numbered git blocks** | `feat(e3): scaffold gate module` · `docs(e3): relocate measurement logic` |
| **AP-2b** | Device capture (**Spark-CC**, read-only, parallel from AP-0, **no git operations**) | cache/revision resolution per runtime · real init logs (vLLM/SGLang/TRT, one NVFP4 model) · documented launch procedures · readiness endpoint behavior → files+report to chat | — |
| **AP-2c** | Fixture curation (**Windows-CC**) | verify 2b · sanitized parser fixtures (+provenance hashes) · commit launch docs + snapshot inputs · dated §2 addendum | `docs(e3): device capture addendum + sanitized fixtures` |
| **AP-3** | Identity + subject + validity + manifest | `identity.py` (§3.1 + tests) · `subjects.py` (§3.2 incl. launch-descriptor hash) · `validity.py` (two axes) · `manifest.py` (H2, run_kind, states) | `feat(e3): identities, subject contract, validity, manifest` |
| **AP-4** | Evidence store | external-root resolution · atomic transitions · CORRUPT scan · outbox dir | `feat(e3): evidence store, atomic finalization, external root` |
| **AP-5** | Ports/adapters/parsers | three subdirs · state machine (§3.3) · ManualRuntimeEvidenceProvider (§3.4) · FileAuditOutbox · fail-fast parsers vs. frozen fixtures | `feat(e3): ports, manual adapters, init-log parsers` |
| **AP-6** | Client + driver + CLI | streaming client with timings · driver wiring states→validity→manifest→evidence→audit · CLI `prepare-prp/attach-evidence/execute-prp/abort/status` | `feat(e3): client, driver, five-command cli` |
| **AP-7** | PRP snapshots + plans | 6 subjects (MANUAL_PRP, §3.2 hashes) + probe plans + maintenance-window notes | `docs(e3): prp subjects and probe plans` |
| **AP-8** | PRP round 1 (Spark, maintenance window) | PRP-1 (NVFP4 campaign gate), PRP-5, PRP-6 | — evidence |
| **AP-9** | PRP round 2 | PRP-2, PRP-3 (Spark) · PRP-4 (ProArt) | — evidence |
| **AP-10** | Findings collector | triage; small fixes here; diseases → backlog | `chore(e3): bl-052a-s1 findings cleanup` |
| **AP-11** | Docs + merge | master.md · BacklogMaster · status update in both persisted program docs · `--no-ff` merge, tag `bl-052a-s1` | `docs: bl-052a-s1 complete` |

## 7. Testing
Full suite per AP (3066+1; stale basetemp deleted). New tests per §5. Manual: PRPs from control host in operator maintenance windows; Spark launches per documented procedures; UMA watch during PRP-1/PRP-6.

## 7b. Invariants & TA check
Semantic ownership PASS · No cross-domain shortcuts PASS · Adapters at boundaries **PARTIAL → PASS at AP-5** (physical split lands there) · Deterministic contracts **PASS in design** (state machine + canonicalization closed here; verified by AP-3/AP-5 tests) · Replaceable implementations PASS · Architecture before convenience PASS. TA: E³→Agent direct NO (manual exception ends with S1) · D1 taxonomy entry at S2 (master.md §4 row then) · Epoptis relation = audit outbox → future adapter · TA docs updated: none (operator ruling; conformance verified).

## 8. Deferred (trigger)
S2 concept (PRP results + W5 frozen + W6 minimal generator; pre-IST = agent/S2 API contract capture) · S3 concept (S2 admission done; incl. qualification sealing, judge pinning+budget, DE sizing, L1 gate-rule matrix, coverage map → legacy retirement) · UI-BL · MK automation · SQLite index · EpoptisAuditAdapter/event API · D1 daemon form · evidence purge rules.

## 9. Handoff (cold-start)
- **Status:** APPROVED + persisted (with `BL-052A_Integration_Requirements.md`). Next: AP-0.
- **Blockers:** concept blockers none. **Execution dependency: AP-3 requires completed AP-2b capture AND committed AP-2c sanitized fixtures.**
- **Do not reopen:** §4 (both rounds — they WERE the Triangle).
- **Frozen:** §2 (AP-2c appends dated addenda, never rewrites).
- **Next:** AP-0 → AP-2b (Spark-CC WO, parallel) + AP-1 (Windows-CC WO). Careful APs: AP-2c (sanitization gate), AP-5 (parsers only vs. frozen fixtures).
- **Sequencing:** AP order per §6; AP-2b parallel from AP-0; full suite per AP; Mirko commits/merges/smokes.
- **Baseline:** 3066+1 (after BL-079); branch `feature/bl-052a-s1`.
- **References:** `workspace/master.md` (roles, rules, §4 stack) · this concept · `BL-052A_Integration_Requirements.md` · ML v1.1 (`Gepetto/Epoptis/assessment/MEASUREMENT_LOGIC.md`, post-AP-1 `Gepetto/E3/gate/`) · Baseline + W0A/W1/W2/W3 companions · BacklogMaster BL-052/BL-085/BL-106.

### Breakout sessions
Parent + `x` suffix, own concept, parent branch, closed on integration.

## 10. Work Orders
Self-contained ≤5 KiB, labeled Windows-CC/Spark-CC, kind marked (read-only IST vs implementation). Fences: `Gepetto/E3/**`, config-loader key, `tests/e3/**` only; legacy Epoptis tree forbidden (except AP-1 move); agent/S2 code forbidden in ALL of S1; no ML content edits; no raw logs into git; no OS-path defaults. Multi-commit APs: separately numbered git blocks. AP-2b WO: read-only, explicitly no git operations. Executor IST-first.

## Addendum A — AP-2b/2c IST Corrections & Rulings (dated 2026-07-20; §2 stays frozen, this appends)

**Operator Ruling (campaign level):** Runtime×Model MATRIX — every campaign LLM on every runtime column (toolcalling/reasoning/latency/coding); two matrices, one per platform (BV-3); L0 cheap fill / L1 deep on survivors; "can't load/build" = matrix result; W2 §3 primaries demoted to starting hypotheses; different quant artifact = different subject. Repeatable dataset (runtime cadence: TRT ~3×/mo, vLLM/SGLang ~1×/mo) → strengthens W6.

**§2 device-fact corrections (AP-2b/T1):** 36 model repos (not 33), primary cache 1.2T, `~/.cache/huggingface` mixed-ownership (not root), all 36 single-snapshot (zero revision drift). Four FP4/NVFP4 twin pairs byte-identical (~130G; A/B between twins = no-op). `/mnt/models/hub` unmounted by every container → not contract-relevant.

**§2 runtime corrections:** rc21 ships NO `trtllm-build`; `trtllm-serve` serves HF checkpoints directly (pytorch backend), no engine consumer exists → §3 P-2 build/serve descriptor split SUPERSEDED; TRT subject identity = checkpoint+revision+backend. rc11 already had FC flags (unused by all installed profiles) → PRP-2 reframed: FC first-evidence + rc21 parser-coverage delta. `flashinfer_b12x` is MoE-only, vLLM-only (SGLang lacks it), flag `--moe-backend` (env var deprecated). SGLang quant value `modelopt_fp4`. Readiness: vLLM `/health`, SGLang/TRT `/health_generate`. TRT image identity: container release 26.04 ≠ TRT-LLM 1.3.0rc21 — both recorded.

**PRP-1 semantics (concept-wording delta):** NEGATIVE gate + per-model default-setter; never clears other models. Window verdict: gate PASSED (both kernels ACTIVE-confirmed, no NaN, no silent fallback; marlin=compat path with FP4 warning, b12x=native path). Speed A/B INCONCLUSIVE by instrument (2-token probe can't see MoE GEMM) → answered in campaign L0/L1; hypothesis "b12x faster" stays pre-registered.

**Window results (11 cells):** vLLM marlin ✅ / b12x ✅ (Qwen3-Next-80B; 391 3/3, carried_by=reasoning both arms) · SGLang ✅ first contact (fastest start 401s) · TRT/80B CLOSED as device-capability finding (hybrid dual-window allocator grants mamba 2048 blocks, attention 0 — invariant across uncapped/32k/fraction-0.85) · TRT/32B serves (231s); FC FAIL scoped to `--tool_parser qwen3_coder` on non-coder subject — intent fully formed in reasoning, vanishes at parser layer; qwen3-parser retest = FIRST ITEM NEXT WINDOW (finding 27). rc21 tool-parser activation not log-observable (finding 24) → trtllm_init treats parser-registration as legitimately absent; observability gap goes into manifest.

**Contract duties adopted for §3 implementation:** (1) parameter_provenance per descriptor — four-source diff BEFORE authorization: runtime defaults (verified, not assumed — the 0.85 lesson: rc21 default was 0.9), installed profiles serve-params (both anatomy levels), EC-DB reference (historical, non-binding; floor=global 0.1 constant carries no info; TRT ceilings ambiguous capped-low vs stopped-early — matrix settles), publisher card (three conflicting sampling recs for one checkpoint; generation_config silently adopted). KV semantics asymmetric: floor declared, ceiling tested, chosen between, ≤0.85 UMA rule absolute. (2) effective-config capture: requested vs effective diff per run (checkpoint-carried fp8_e4m3 KV, uncapped max_seq_len=262144 killed nothing but must be explicit). (3) runtime-hint harvest classes a–d + future-break marker. (4) reasoning-routing: PROBE validators check content OR reasoning + record carried_by (qwen3 parser routes plain answers to reasoning, content=null).

**Baseline correction:** AP-1 WO carried stale 3066+1; master.md documents 3070+1 admin / **3067+4 standard-env** — measured exactly; no drift. `C:\Temp\pytest-gepetto` ACL behavior = documented non-admin WinError 5 (repaired).

**Poll-cadence delta (AP-6):** readiness poll 2s/60s then 10s replaces §3.3 "30s loop" (measurement precision; deadline unchanged).

**Evidence:** fixtures `tests/e3/fixtures/prp_init_logs/` (6, hash-chained via PROVENANCE.md; trtllm-served parser-registration section legitimately EMPTY = the finding) · analysis set `workspace/transfer/ap2b-analysis/` (findings.md 30 findings + corrections; profile-serve-params.md 16 profiles; ec-kv-reference.md; effective-config-diff.md; publisher-guidance) · raw captures remain on-device `~/gate-capture/ap2b/` (never in git) · 10 exited gate-prp-* containers retained on device.

**[PARK]:** Spark→Windows evidence backchannel (agent-mediated, S2/agent scope) · registry kv-cap columns lack SQL CHECK (RegistryTooling-only enforcement) · orphan-roster-style FP4 twin dedup remains operator-exempt special case.
