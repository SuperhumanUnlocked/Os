# BL-052A-S1 — E³ GATE Core & PRP Harness — Concept

**Version:** v1.1 · **Date:** 2026-07-20 · **Status:** APPROVED v1.0 (operator 2026-07-19; Triangle: ChatGPT round-1 MAJOR-REVISION 13 points + round-2 APPROVE-after-4-corrections — all applied; Gemini 3 risks + 2 implementation rules — all applied) · **v1.1 = AP-2b/2c IST corrections + operator rulings 2026-07-20 folded IN-PLACE** (operator ruling: one truth in the concept; corrections during implementation overrule; approval-time state = git history, commit tagged by the v1.0 doc-persist). Program frame: `BL-052A_Integration_Requirements.md` (persisted alongside).

## Premises
- **AI-for-AI; delegation:** Windows-CC implements via self-contained WOs ≤5 KiB (embed IST rows, design instruction, fences, acceptance, git block; labeled Windows-CC/Spark-CC); Spark-CC = on-device read-only probes only; chat = PM/reviewer, trivial edits (≤30 LOC) direct. Multi-commit APs: separately numbered git blocks, strict order (Mirko executes all git).
- **Operating constraints:** S1 introduces no required production-code downtime. **PRP execution may temporarily reserve/interrupt inference capacity on the target device (up to UMA-freeze risk) → operator-controlled maintenance windows only, no productive inference workload.** Full suite green per AP (baseline 3067 passed + 4 skipped standard-env, 3070+1 under admin — corr. 2026-07-20; basetemp `C:\Temp\pytest-gepetto` cleaned before runs; non-admin ACL WinError-5 behavior documented in master.md).
- **Dependency direction (binding):** `S1 → PRP results → W5 Profile Contract → W6 minimal generator → S2`. S1 snapshots are an explicit exception: `snapshot_origin=MANUAL_PRP`, `qualification_eligible=false`, `profile_hash_authority=MANUAL_PRP`. From S2 on, only W5-conformant (preferably W6-generated) profiles — no second manual profile world.
- **ML v1.1 frozen:** `MEASUREMENT_LOGIC.md` (assessment-contract@v1) is consumed, never edited — **AP-1 performed a pure unchanged `git mv`, no content commit** (title already ownership-neutral; a GATE scope note would re-introduce ownership into the deliberately neutral doc).
- **Scope renegotiable:** deferred items §8 with triggers.

**Glossary:** GATE = LLM Assessment Center (first E³ resident). PRP = pre-contract runtime probes (run_kind=PRP, qualification_layer=null). ML = Gepetto Assessment Measurement Logic v1.1 (rules A–J: identities, validity axes, layers, scoring, manifest). D1 = EC/Discovery (S2 stage). `startup_profile_hash`, `profile_hash_authority` = §3.2. Run states §3.3; evidence states §3.5. Reviewers = ChatGPT + Gemini.

---

## 1. Context
BL-052 W0–W4 delivered: frozen pre-assessment baseline, model/runtime/methodology research, frozen measurement contract (ML v1.1), operator rulings (Assessment Center = wholly E³; Discovery = EC/D1; process flow settled — see Integration Requirements). The legacy Assessment Center (`Gepetto/Epoptis/assessment/`, 677-LOC runner, 14 tests, hardcoded config world, 2/16 coverage) cannot execute the contract. **S1 builds the minimal GATE core and proves it by executing the six PRP probes.** S1 outputs feed W5; S2/S3 get own concepts (§8).
**In scope:** E³/GATE scaffold + ML doc move · device contract capture (AP-2b/2c) · subject/ID/manifest/canonicalization contracts · evidence store (external root, atomic transitions) · ports/adapters/parsers · client/driver/CLI (5 commands) · PRP execution · findings · docs/merge.

## 2. IST — verified ground truth (live-verified 2026-07-19; corrected in-place 2026-07-20 from the AP-2b window — this section always states CURRENT truth; historical states live in git)
Full detail: `workspace/BL-052_Baseline_IST_Before_Assessment.md` + W0A/W1/W2/W3 companions (persisted). Load-bearing:
- **2.1 Legacy Center** — `Gepetto/Epoptis/assessment/`: runner 677 LOC; 14 assessments (INFRA×4, CHAT×2, FC×3, PERF×3, RES×2); hardcodes `config.py:32` Spark-IP, `:98` client-id, ports 8001/8002/11434, access-URL, `fc_parser="hermes"`, stale version comment L64; own DEVICES map, no Registry read; 166 result JSONL + 12 summaries (April–July). **Radioactive: read-only for all of S1 (AP-1 doc move done).**
- **2.2 Registry** — `EC/registry/data/registry.db` `runtime_instances`: 55 cols, 16 rows (10 vLLM @26.03.post1, 6 TRT @rc11/rc2), all device=spark, all OFF, `cli_flags={}`/`quirks={}`/`fc_parser=NULL`. KV-cap columns per row: `*_ui_min` (global 0.1 constant — carries no info) ≤ `*_ui_value` ≤ `*_ui_max` (tested ceiling) ≤ `*_max_technical` (corr. 2026-07-20; units = memory fraction; TRT ceilings 0.15–0.25 ambiguous: capped-low vs testing-stopped-early — matrix settles; extraction: `workspace/transfer/ap2b-analysis/ec-kv-reference.md`, non-binding reference). GATE reads only; W5 fills.
- **2.3 Launch channel** — agent v1.0.2 active on Spark (BL-029 staged layout `/opt/gepetto/...`); SoT `Gepetto/EC/device_agents/targets/dgx_spark/`: 16 model-start + 2 stop scripts + 16 specs, repo↔device sha256 byte-identical. Serve-param harvest of all 16 profiles: `ap2b-analysis/profile-serve-params.md` (TRT profiles set `free_gpu_memory_fraction` 0.15–0.25 vs rc21 default 0.9). ProArt: no agent, no profiles (manual docker-run device). **The exact agent/S2 API surface is NOT S1 ground truth** (S1 never calls it — ManualPrpLifecyclePort; capture = S2-concept pre-IST). AP-2b device facts captured; AP-2c integrated them in-place here (corr. 2026-07-20; the earlier append-only addendum rule is retired).
- **2.4 Devices/pins/caches** — Spark GB10/SM121/aarch64, 121Gi UMA, driver 580.159.03, CUDA 13.0; ProArt RTX 5090 24463 MiB, WSL2, driver 610.62. Container pins: vLLM 26.06, SGLang 26.06, TRT rc21 (gpt-oss-120B→26.05); TRT image identity is DUAL: container release 26.04 ≠ TRT-LLM 1.3.0rc21 — both recorded (corr. 2026-07-20). **rc21 ships NO `trtllm-build`; `trtllm-serve` serves HF checkpoints directly (pytorch backend); no engine consumer exists — TRT subject identity = checkpoint+revision+backend.** Caches (corr. 2026-07-20): 36 model repos (was 33), primary cache 1.2T, single canonical mount `/home/gepetto/trtllm/hf-cache → /root/.cache/huggingface` (= HF_HUB_CACHE), all 36 single-snapshot via refs/main (zero revision drift), `HF_HUB_OFFLINE=1` honored by all three runtimes and mandatory; `~/.cache/huggingface` mixed-ownership; `/mnt/models/hub` unmounted by every container → not contract-relevant. Four FP4/NVFP4 twin pairs byte-identical (~130G; A/B between twins = no-op; dedup = operator-exempt special case). `secrets.env` is shell-format (`export …`) → source + `-e NAME`, Docker `--env-file` incompatible.
- **2.5 PRPs — status after window 1 (2026-07-20).** Semantics corr.: **PRP-1 = NEGATIVE gate + per-model default-setter** (blocks or sets starting hypothesis; never clears other models — every campaign run proves its own combination). Mechanism `--moe-backend marlin|flashinfer_b12x` (env var deprecated; b12x MoE-only, vLLM-only — SGLang lacks it; SGLang quant value `modelopt_fp4`). **EXECUTED: gate PASSED** on Qwen3-Next-80B-A3B-Instruct-NVFP4 @8fb2682f (both kernels ACTIVE-confirmed verbatim, 391 3/3 both arms carried_by=reasoning, no NaN, no silent fallback; marlin = compat path with FP4 warning, b12x = native path). Speed A/B INCONCLUSIVE by instrument (2-token probe cannot see the MoE GEMM) → answered in campaign L0/L1; hypothesis "b12x faster" pre-registered. · **PRP-2 reframed** (rc11 already had FC flags, unused by every installed profile): FC first-evidence + rc21 parser-coverage delta. 80B/rc21 CLOSED as device-capability finding (hybrid dual-window allocator: mamba sentinel 2048 blocks, attention window 0 — invariant across uncapped/32k/fraction-0.85). 32B-FP4 serves (231 s); FC FAIL scoped to `--tool_parser qwen3_coder` on non-coder subject (tool intent fully formed in reasoning, vanishes at parser layer); **`--tool_parser qwen3` retest = first item next window (finding 27)**. rc21 does not log tool-parser activation (finding 24) → `trtllm_init` treats parser-registration as legitimately absent; observability gap recorded in manifest. · **PRP-3** queued next window (minimal params, no parser flag; conditional gemma4-cu130 control on failure). · **PRP-4** open (ProArt runtime-column verification precedes). · **PRP-5** = six per-subject procedures; reasoning-routing check (content OR reasoning + carried_by) mandatory everywhere. · **PRP-6** first values banked: 521 s / 672 s / 401 s / 231 s (observed budgets, not benchmarks). Readiness endpoints: vLLM `/health`, SGLang+TRT `/health_generate`; preflight must check ALL socket states incl. TIME_WAIT (TRT binds without SO_REUSEADDR). Procedures + full window results: `workspace/BL-052A-S1_PRP_Launch_Procedures.md` (v1.0) + `ap2b-analysis/findings.md` (30 findings + corrections).
- **2.6 Contract doc** — `Gepetto/E3/gate/MEASUREMENT_LOGIC.md` v1.1 (moved AP-1, pure git mv), title neutral.
- **2.7 D-prefix** — collision grep done at AP-1: clean (2 uv.lock hex false positives only).

## 3. Design
**Backbone:** GATE = library + CLI (`uv run -m Gepetto.E3.gate ...`), no daemon/port/M²-surface; sequential single-subject driver; PRPs as first consumer; outbound calls only; everything produced = files under the external evidence root; everything consumed = snapshots + Registry reads.

**3.1 Identities & canonical hashing (closed here, not delegated to AP-3).**
IDs: `subject_id = sha256(canonical_subject_descriptor)` · `campaign_id = sha256(canonical_campaign_descriptor)` · `run_spec_id = sha256(canonical_run_spec)` · `run_event_id = UUIDv7`. **Canonicalization (binding):** UTF-8 · JSON object keys lexicographically sorted · no insignificant whitespace (Python anchor: `json.dumps(obj, sort_keys=True, separators=(',',':'), ensure_ascii=False).encode('utf-8')`) · booleans/null in JSON form · numbers normalized (integers without fraction; floats via `repr` of `float()` round-trip — `0.80`→`0.8`; `1.0` ≠ `1`) · arrays keep semantic order · unordered sets + environment keys sorted before serialization · `null` ≠ omitted field (schema decides per field, never silently equated) · volatile local paths only where they ARE technical identity (model artifact path: yes; temp dirs: no) · **secrets never in descriptors or manifests** · SHA-256 over the resulting bytes. Expanded descriptors live in the manifest; IDs validated before any path use (traversal + collision tests mandatory).

**3.2 Subject snapshot contract + S1 profile hash.**
Versioned schema, minimum fields: `snapshot_schema_version · snapshot_origin (MANUAL_PRP in S1) · subject descriptor (model repo+revision, artifact identity + local artifact reference from AP-2b resolution, quantization/build, runtime image tag+digest — TRT: dual identity per 2.4, execution mode, expected_backend, expected_parser) · device_id (never IP) · profile_reference · startup_profile_hash · profile_hash_authority · launch_reference (documented procedure ID — never an executable shell string) · endpoint_reference · readiness_budget · context_cap · sampling_regime_defaults · evidence_provenance · qualification_eligible (false in S1)`. Snapshots describe, never execute.
**S1 profile hash:** `startup_profile_hash = sha256(canonical_manual_launch_descriptor)`; descriptor fields: runtime image tag+digest · full launch parameters · environment (sorted, names only) · mounts · model path+revision · parser · backend · context cap · endpoint · device_id. `profile_hash_authority ∈ {MANUAL_PRP, W5_PROFILE}`; S1 always MANUAL_PRP. **W5 remains sole owner of the canonical deployable profile format and its production profile hash.**
**Descriptor duties (added 2026-07-20, binding):** `parameter_provenance` per descriptor with four-source diff BEFORE authorization — runtime defaults (verified, never assumed), installed-profile serve-params (both anatomy levels: docker + serve), EC-DB reference (historical, non-binding), publisher card (offline from snapshot README) — including deliberately-unset parameters (`context_cap` explicit, never model-default by omission). KV semantics asymmetric: `floor_declared` + `ceiling_tested` + `chosen`; the ≤0.85 UMA rule binds while **`profile_hash_authority=MANUAL_PRP`** (AP-3 ruling, re-keyed same day: the cap is about who vouches for the number — a manual blanket where no per-combination ceiling was tested; EC live data proves the device carries more: ui_max 0.9 / max_technical 0.95 exist). Under `W5_PROFILE` authority the tested `ceiling_tested` governs; ordering floor ≤ chosen ≤ ceiling and the evidence_run_ref requirement bind under every authority. Post-readiness: effective-config diff (requested vs effective, e.g. checkpoint-carried `fp8_e4m3` KV) + runtime-hint harvest (classes a–d + future-break marker) into the manifest.

**3.3 Manual lifecycle as state machine (executable contract).**
Target path (S2+): `GATE → RuntimeLifecyclePort → EC/S2 lifecycle API → agent` (S2 API must offer non-blocking start/job semantics — S2-concept requirement). **Direct GATE→Agent: REJECTED.** S1 uses `ManualPrpLifecyclePort` — PRP-only, temporary, ends with S1, inadmissible for L0–L5, no shell execution from snapshot data.
Run states: `PLANNED → AWAITING_MANUAL_LAUNCH → AWAITING_EVIDENCE → READY → RUNNING → COMPLETED | ABORTED` (+ INVALID via validity gate at any evidence/execution step). Flow: (1) `gate prepare-prp` — validate snapshot · create run_spec_id + run_event_id · **write initial manifest BEFORE the manual start** · print launch instruction. (2) Operator starts runtime (maintenance window). (3) `gate attach-evidence` — ingest init log + device state · copy raw files into bundle (§3.4) · hash sources · verify container/runtime identity vs. snapshot → READY or INVALID. (4) `gate execute-prp` — readiness poll (2 s for first 60 s, then 10 s — corr. 2026-07-20 for measurement precision, deadline unchanged; per-subject budget as loop deadline, Nemotron-class ≥25 min; **never a long blocking HTTP request**) · validity gate · probe · finalize manifest. `gate abort` cancels any pre-RUNNING state; `gate status` lists runs+states. No single interactive blocking command — resumability is the point; pre-launch spec_id+manifest make the manual step correlatable. Run success is NEVER inferred from script/CLI completion alone — status = container/process exit + readiness + probe evidence (window finding 15); per-run hash manifests must not include shared mutable files (finding 16).

**3.4 Runtime evidence — full retention + fail-fast.**
`ManualRuntimeEvidenceProvider` copies COMPLETE capture files into the bundle: `working/<subject>/<campaign>/<event>/raw/runtime-init.log`, `raw/device-state.json`; hash over the STORED raw file; extracted lines with line references; source + capture command documented; `evidence_acquisition=MANUAL_VERIFIED`. Raw logs never enter git. Repo parser fixtures = small sanitized excerpts (init lines only; no tokens/private paths/personal data) each documenting hash+provenance of its full external capture. **Parsers fail-fast:** backend/parser not positively extractable ⇒ NO guessed fallback ⇒ run INVALID (`TELEMETRY_INCOMPLETE`); positively extracted mismatch ⇒ `BACKEND_SUBSTITUTION`. Exception (corr. 2026-07-20, finding 24; **scoped to run_kind=PRP** — AP-3 ruling): rc21 does not log tool-parser activation — for PRP runs `trtllm_init` treats parser-registration as LEGITIMATELY ABSENT and records the observability gap in the manifest instead of invalidating; the backend/quant sections remain fail-fast. **For QUALIFICATION runs ML C5/C2 apply unconditionally** — a TRT qualification run is INVALID (TELEMETRY_INCOMPLETE) until the contract question is settled: how does assessment-contract treat a physically non-observable parser activation? That is a versioned ML amendment decision (v1.2 candidate), operator + Triangle, trigger: before the first TRT qualification run (§8). Probe validators check content OR reasoning and record `carried_by` + `finish_reason` (qwen3 parser routes plain answers to reasoning with content=null). S2 replaces this provider with ONE read-only agent extension (init evidence + device state + inventory).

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
| Parsers fail-fast → INVALID, never guessed fallback (rc21 tool-parser exception per §3.4) | ML C-rules integrity |

**Operator rulings 2026-07-20 (overruling during implementation — same closure status):**
| Ruling | Content |
|---|---|
| Campaign = Runtime×Model MATRIX | every campaign LLM on every runtime column (toolcalling/reasoning/latency/coding); TWO matrices, one per platform (BV-3); L0 cheap fill → L1 deep on survivors; "can't load" = matrix result; W2 §3 primaries demoted to starting hypotheses; different quant artifact = different subject; repeatable dataset (TRT ~3×/mo, vLLM/SGLang ~1×/mo → strengthens W6) |
| PRP-1 negative-gate semantics | see 2.5 |
| Descriptor duties (§3.2) | parameter_provenance four-source diff · asymmetric KV floor/ceiling · effective-config diff · hint harvest |
| One truth in the concept | corrections fold in-place with dated markers; append-only addendum pattern retired; approval-time state = git history |
| Execution model per window | wrapper scripts operator-run OR CC-executed — explicit per-window choice, never implicit |

## 5. Affected Files
| File | Change | ~Lines |
|---|---|---|
| `Gepetto/E3/gate/**` (per §3.8, new) | new module | ~1100 |
| `Gepetto/E3/gate/MEASUREMENT_LOGIC.md` | pure git mv (done) | 0 |
| config layer (`GEPETTO_GATE_EVIDENCE_ROOT` + data-root fallback) | new key via existing loader conventions (empty=unset) | ~15 |
| `tests/e3/**` | canonicalization (numbers, null-vs-omitted, traversal, collisions) · validity axes · manifest H2+run_kind · evidence atomicity/CORRUPT · state-machine matrix · fail-fast parser fixtures incl. negatives (fixtures landed AP-2c: `tests/e3/fixtures/prp_init_logs/`) | ~750 |
| `workspace/master.md` §4/§6 | E³ row + close-out (AP-11) | ~10 |

## 6. Work Packages
DoD: no dead code (same commit), AI-optimized comments, full suite green per AP.
| AP | Title | Content | Status/Commit |
|----|-------|---------|---------|
| **AP-0** | Branch | `feature/bl-052a-s1` | ✅ |
| **AP-1** | Scaffold + ML move | E3/gate dirs (§3.8) + D-collision grep; pure `git mv` | ✅ `feat(e3): scaffold gate module` · `docs(e3): relocate measurement logic` |
| **AP-2b** | Device capture (Spark-CC) | capture + verification + window 1 execution (wrapper scripts, operator-run + CC-closing) | ✅ evidence on device + `ap2b-analysis/` |
| **AP-2c** | Fixture curation (Windows-CC) | verify · sanitized fixtures + provenance · EC-KV reference · in-place concept corrections | ✅ `test(e3): add sanitized PRP init-log fixtures` · `docs(e3): persist prp procedures v1.0 and concept addendum a` (addendum since folded in-place, this v1.1) |
| **AP-3** | Identity + subject + validity + manifest | `identity.py` (§3.1 + tests) · `subjects.py` (§3.2 incl. launch-descriptor hash + provenance duties) · `validity.py` (two axes) · `manifest.py` (H2, run_kind, states) | `feat(e3): identities, subject contract, validity, manifest` |
| **AP-4** | Evidence store | external-root resolution · atomic transitions · CORRUPT scan · outbox dir | `feat(e3): evidence store, atomic finalization, external root` |
| **AP-5** | Ports/adapters/parsers | three subdirs · state machine (§3.3) · ManualRuntimeEvidenceProvider (§3.4 incl. rc21 exception) · FileAuditOutbox · fail-fast parsers vs. frozen fixtures | `feat(e3): ports, manual adapters, init-log parsers` |
| **AP-6** | Client + driver + CLI | streaming client with timings · driver wiring · CLI 5 commands · poll cadence 2s/10s | `feat(e3): client, driver, five-command cli` |
| **AP-7** | PRP snapshots + plans | 6 subjects (MANUAL_PRP, §3.2 hashes) from v1.0 procedures + window-1 evidence · remaining probe plans | `docs(e3): prp subjects and probe plans` |
| **AP-8** | PRP window 1 | **✅ EXECUTED 2026-07-20 (pre-AP-3, via wrapper harness):** PRP-1 PASSED · PRP-2 partial (FC parser retest open) · PRP-6 first values | evidence banked |
| **AP-9** | PRP window 2 | finding-27 retest → PRP-3 → PRP-5 subjects → PRP-4 (ProArt, after column verification); script-hardening first (procedures v1.0 §6) | — evidence |
| **AP-10** | Findings collector | triage 30+ findings; small fixes here (incl. stale interpreter-path doc sweep); diseases → backlog | `chore(e3): bl-052a-s1 findings cleanup` |
| **AP-11** | Docs + merge | master.md · BacklogMaster · status update in both persisted program docs · `--no-ff` merge, tag `bl-052a-s1` | `docs: bl-052a-s1 complete` |

## 7. Testing
Full suite per AP (3067+4 standard-env; stale basetemp deleted). New tests per §5. Manual: remaining PRPs in operator maintenance windows per procedures v1.0; UMA watch during large loads.

## 7b. Invariants & TA check
Semantic ownership PASS · No cross-domain shortcuts PASS · Adapters at boundaries **PARTIAL → PASS at AP-5** (physical split lands there) · Deterministic contracts **PASS in design** (state machine + canonicalization closed here; verified by AP-3/AP-5 tests) · Replaceable implementations PASS · Architecture before convenience PASS. TA: E³→Agent direct NO (manual exception ends with S1) · D1 taxonomy entry at S2 (master.md §4 row then) · Epoptis relation = audit outbox → future adapter · TA docs updated: none (operator ruling; conformance verified).

## 8. Deferred (trigger)
S2 concept (PRP results + W5 frozen + W6 minimal generator; pre-IST = agent/S2 API contract capture) · **ML v1.2 telemetry ruling for non-observable runtimes (operator + Triangle; trigger: before the first TRT qualification run — until then TRT qualification = INVALID per unconditional C5/C2)** · S3 concept (S2 admission done; incl. qualification sealing, judge pinning+budget, DE sizing, L1 gate-rule matrix, coverage map → legacy retirement) · UI-BL · MK automation · SQLite index · EpoptisAuditAdapter/event API · D1 daemon form · evidence purge rules · **[PARK 2026-07-20]:** Spark→Windows evidence backchannel (agent-mediated, S2/agent scope) · registry KV-cap columns lack SQL CHECK (RegistryTooling-only enforcement) · FP4 twin dedup (operator-exempt special case).

## 9. Handoff (cold-start)
- **Status:** AP-0…AP-3 COMMITTED (AP-3: 852 LOC impl / 157 tests, suite 3224+4; PRP-domain scoping fix pending as follow-up commit) + window 1 executed. **Next: scoping fix → AP-4 (evidence store).**
- **One-truth rule:** §2 and all sections always state CURRENT verified IST; corrections during implementation overrule and are folded in-place with dated markers; approval-time and interim states live in git history — never as parallel text in this document.
- **Do not reopen:** §4 (all three ruling blocks).
- **Next steps:** AP-3 WO (Windows-CC) → AP-4 → AP-5 (parsers vs. frozen fixtures — careful AP) → AP-6/7 → window 2 (AP-9 queue per procedures v1.0 §6).
- **Baseline:** 3067+4 standard-env (3070+1 admin); branch `feature/bl-052a-s1`.
- **References:** `workspace/master.md` · this concept · `BL-052A_Integration_Requirements.md` · `workspace/BL-052A-S1_PRP_Launch_Procedures.md` (v1.0) · ML v1.1 (`Gepetto/E3/gate/MEASUREMENT_LOGIC.md`) · `workspace/transfer/ap2b-analysis/` (findings, harvests) · Baseline + W0A/W1/W2/W3 companions · BacklogMaster BL-052/BL-085/BL-106.

### Breakout sessions
Parent + `x` suffix, own concept, parent branch, closed on integration.

## 10. Work Orders
Self-contained ≤5 KiB, labeled Windows-CC/Spark-CC, kind marked (read-only IST vs implementation). Fences: `Gepetto/E3/**`, config-loader key, `tests/e3/**` only; legacy Epoptis tree forbidden; agent/S2 code forbidden in ALL of S1; no ML content edits; no raw logs into git; no OS-path defaults. Multi-commit APs: separately numbered git blocks. Executor IST-first.
