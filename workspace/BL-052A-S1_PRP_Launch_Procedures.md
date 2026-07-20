# BL-052A-S1 — PRP Manual Launch Procedures v1.0 (PERSISTED)

**Status:** operator-approved through window execution 2026-07-20; supersedes chat drafts v0.1–v0.3. Governance record + cold-start reference. Rulings and IST corrections are folded in-place into `BL-052A-S1_GATE_Concept.md` (v1.1, one-truth rule — §2/§3/§4). Descriptors are `MANUAL_PRP`, `qualification_eligible=false`, S1-only. Hashed = normalized structured descriptor (`gate-manual-launch@v1`), never prose. Executed run descriptors + captures: on-device `~/gate-capture/ap2b/` (raw, never git); sanitized fixtures: `tests/e3/fixtures/prp_init_logs/`.

## 1. Common frame (final)
- Mount: `spark_hf_cache → /home/gepetto/trtllm/hf-cache` → `/root/.cache/huggingface` (= in-container `HF_HUB_CACHE`). ProArt: `proart_hf_cache → D:\LLM\huggingface\hub` (WSL form TBD at ProArt matrix).
- Offline: `HF_HUB_OFFLINE=1` all runtimes (verified honored). Model identity: repo + resolved snapshot commit (`resolution_source: refs/main` documentary) + local_snapshot_ref + artifact_manifest_hash. Image identity: tag + repo_digest (where available) + local image_id; TRT additionally container-release (26.04) ≠ TRT-LLM version (1.3.0rc21).
- Secrets: `environment_refs` names only; `secrets.env` is shell-format (`export …`) → SOURCED by wrapper + bare `-e NAME` forwarding; Docker `--env-file` incompatible (window-proven).
- Anatomy: `--gpus all --network host --ipc=host --ulimit memlock=-1 --ulimit stack=67108864 -d`, no `--rm`, root user (cache resolution), container name `gate-prp-<run_event_id>`.
- Endpoint: `127.0.0.1:8001`, serial only, registry instances confirmed OFF; preflight must check ALL socket states incl. TIME_WAIT (TRT binds without SO_REUSEADDR — window-proven ~60s collision).
- Readiness: vLLM `/health` (200/503), SGLang+TRT `/health_generate`; poll 2s first 60s then 10s; ready_time = first validated OK; time_to_ready excludes image pull; TRT engine build N/A on rc21.
- UMA: util/fraction ≤0.85 absolute.

## 2. Run frame (8 steps, mirrors §3.3)
Preflight (window flag, 0 containers, port free ALL states, image_id + snapshot verified, device state) → Prepare (run_event_id, descriptor written+hashed BEFORE launch) → Launch (exact array; stdout/stderr full capture via `docker logs -f | tee` — live + file; INT/TERM trap → graceful stop, finalize, `ABORTED_BY_OPERATOR`) → Readiness → Validity evidence (container_id, image_id, ACTIVE backend/parser verbatim or ABSENT-as-finding) → Probe (versioned, fixed sampling; validators check content OR reasoning + record carried_by + finish_reason) → Shutdown (stop, never remove, port freed ALL states) → Cleanup (evidence complete first; cache untouched). RESULT files mean "script completed", NOT "run succeeded" — run status = container exit + ready + probe (finding 15). Per-run manifests must not include shared mutable files (finding 16: device-state.json).

## 3. Descriptor duties (binding for every future descriptor)
parameter_provenance with four-source diff BEFORE authorization (runtime defaults verified / installed-profile serve-params / EC-DB reference non-binding / publisher card) · deliberately-unset parameters listed · KV: floor_declared + ceiling_tested + chosen (asymmetric; ≤0.85 rule applies to MANUAL_PRP snapshots only — W5_PROFILE validates against its own ceiling_tested) · effective-config diff post-readiness · runtime-hint harvest with classes **a = unused capability / silent default · b = compat-path notice · c = checkpoint gap · d = noise** plus `future_break` marker (deprecations and version-conflict warnings — recheck first on every runtime update) · probe_version in under_test. Full rationale: Concept v1.1 §3.2 "Descriptor duties" + §4 operator rulings.

## 4. Procedures — final state
- **P-1 (vLLM MoE-backend A/B):** subject Qwen3-Next-80B-A3B-Instruct-NVFP4 @ 8fb2682f; `--moe-backend marlin|flashinfer_b12x`; gate PASSED (negative-gate semantics), b12x = native-path default hypothesis for vLLM column; speed → campaign L0/L1 (probe-instrument limit, finding 8). Candidate-list log line is NOT a trustworthy availability record (finding 6: B12X absent from own list).
- **P-2 (TRT FC):** reframed FC-first-evidence; hf_checkpoint mode only. 80B/rc21 CLOSED device-capability (hybrid dual-window allocator, finding 20). 32B serves; FC FAIL scoped to qwen3_coder-on-non-coder; **next window opens with `--tool_parser qwen3` retest (finding 27)**. tool_parser not log-observable on rc21 (finding 24) → manifest observability gap.
- **P-3 (Gemma stock+8k):** NOT YET RUN — next-window queue after finding-27 retest. Minimal params, no parser flag; conditional gemma4-cu130 control on failure; 8192 post-template tokens, output 64, TTFT+peak.
- **P-4 (ProArt hybrid):** OPEN — [PICK-3] + ProArt runtime-column verification precede; own matrix.
- **P-5 (parser sanity, 6 subjects):** OPEN — per-subject descriptors P-5-{QWEN,NEMOTRON-SUPER,SCOUT,MISTRAL,PHI,GEMMA}; Phi discovery sequence (leading hypothesis: no compatible parser — only phi4_mini_json exists); Nemotron tool-parser choice made explicit; reasoning-routing check now mandatory everywhere (carried_by).
- **P-6 (startup):** first values banked — B1 521s (load 337.89) · B2 672s (+151 post-load) · B3 401s (load 241.55) · b4f 231s. Observed budgets, not benchmarks.

## 5. Execution model
Wrapper scripts (`~/gate-capture/ap2b/bin/`, hash-tracked) authored by Spark-CC, run by operator OR CC-executed for short closing iterations — per-window explicit choice, never implicit. Substitution-derivation for A/B arm scripts (anatomy cannot drift) = adopted pattern for AP-5.

## 6. Next-window queue (in order)
1. Finding-27: b4f retest `--tool_parser qwen3` (everything else held). 2. P-3. 3. P-5 subjects (serial). 4. Optional: fraction-ceiling probe for large-model budgets. Script-generation hardening first: RESULT semantics, per-run manifest fix, TIME_WAIT preflight, b4f param symmetry (finding 25), text_embedded_pseudo_call scope-to-content (finding 29).
