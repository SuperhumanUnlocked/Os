# BL-052A-S1 — Findings Ledger

One row per finding of the stage with its disposition. Sources: PRP Launch Procedures
v1.0 §6, Gate Concept §8, `workspace/transfer/ap2b-analysis/findings.md` (findings 1–33 +
24-NARROWED), and code-level items fixed during AP-1..AP-10. **Backlog docking is PM-side —
this ledger records dispositions; it does not create BL cards.**

Dispositions: **FIXED-HERE** (resolved in this stage's code/docs) · **NEXT-WINDOW** (device-side
or run-prep, next maintenance window) · **BACKLOG-CANDIDATE** (cross-cutting, PM triage) ·
**PARKED** (deferred to a later stage/owner) · **PROCESS-LESSON** (for master.md at AP-11).

## FIXED-HERE

| Ref | Finding | Where fixed |
|---|---|---|
| A1 | Completed manifest carried empty `confirmed_backend_parser` / `evidence_refs` / `device_state_at_start` / `effective_config_diff` / `timestamps` — extraction informed validity but was never written back. | `manual_prp_lifecycle.attach_evidence` + `execute` write each field at its §3.3 stage. |
| A2 | Attach could partially transition then fail (stranded run 019f8124 in AWAITING_EVIDENCE, retry rejected). | Attach validates everything (files, device-state, parse, identity) BEFORE any transition; failure leaves AWAITING_MANUAL_LAUNCH, retryable. |
| A3 | Operator had to hand-read the manifest for the FC verdict, twice. | `execute-prp` + `status` print `fc_verdict` + per-probe summary before the RESULT line. |
| A4 | Loopback host constant defined twice (subjects.py + client.py). | Single source in `ports/runtime_evidence.py`; both import it. |
| A5 | `gate-run.ps1` defaults `spark-509a` / `~/gate-capture/w2` failed live. | Defaults now `gepetto@spark-509a` / `gate-capture/ap2b`; env-overridable. |
| A6 | 11 skips undocumented. | Comment header per conditionally-skipped e3 test + skip table in the AP-10 report. |
| — | Device-state contract: a malformed operator capture silently produced a blank verdict. | `LocalDeviceState.capture` validates shape; raises `DeviceStateError`. |
| — | Silent ingest: a parse failure fell through to an empty INVALID record. | `ManualRuntimeEvidence.ingest` raises typed `IngestError(stage, failure_class, missing_fields)`. |
| — | CLI attach parsed every log with the vLLM parser (wrong-family → empty record). | `_attach` reads `runtime_family` from the manifest; runtime key derived for the exemption. |
| — | `PyTorch` vs `pytorch` read as BACKEND_SUBSTITUTION. | Case-insensitive backend/parser comparison in `validity.py`. |
| — | `gate-run.ps1` PowerShell footguns (single-element array unwrap, `,@()` double-wrap). | `@(Get-CliInvocation)` + explicit prefix slicing. |
| 3-CORRECTED | Context cap is mandatory but not the B4 cause; uncapped `max_seq_len` a real gap. | `context_cap` REQUIRED in the snapshot contract (AP-3); `deliberately_unset` records the 262k lesson. |
| 6 / 33 | vLLM MoE candidate-list is not a trustworthy availability record (B12X absent from its own list). | `vllm_init` sets `candidate_list_trustworthy=false`. |
| 7 | Marlin FP4 compat warning (hint class b). | `vllm_init.fp4_compat_warning`. |
| 15 | RESULT files mean "script completed", not "run succeeded". | CLI exit-code semantics: recorded INVALID still exits 0; STATE is the truth. |
| 16 | Per-run manifest must not include shared mutable files (device-state.json). | Device state stored per-bundle under `raw/`, hashed into `evidence_refs`. |
| 20 | 80B/rc21 CLOSED as device-capability. | Snapshot describes the config; the verdict lives in `PROBE_PLANS.md`, never the snapshot. |
| 22 | PROBE reasoning-routing blind spot (content-only). | `carried_by` (content/reasoning/both/neither) captured per probe. |
| 24 / 24-NARROWED / 31 | rc21 has zero tool-parser observability; parser facts are echo-only everywhere. | `LEGITIMATELY_ABSENT` first-class DTO value; PRP exemption vs qualification TELEMETRY_INCOMPLETE. |
| 29 | `text_embedded_pseudo_call` over-broad (fired on the name in reasoning). | FC pseudo-call check scoped to `content`, matches call-shape not bare name. |
| 32 | A/B fixture asymmetry (per-fixture section lists). | Re-cut from one shared 15-section spec; regression pins A/B symmetry. |

## NEXT-WINDOW

| Ref | Item |
|---|---|
| §6.1 | Finding-27 hypothesis ladder: H1 (`--tool_parser qwen3`) authored; H2/H3 pending in-container flag-name verify. |
| §6.0 | Script-generation hardening: `run-p3.sh` wrapper, TIME_WAIT preflight, b4f param symmetry (finding 25). |
| — | H1 preflight decoupling (readiness waits vs test timeouts, per procedures §1). |
| P-6 | P-6 startup timings recoverable from init-log timestamps (B1 521s / B2 672s / B3 401s / b4f 231s banked as observed budgets). |
| §6.2 | P-3 Gemma run — snapshot un-authored (repo ambiguous, see INDEX.md gap). |
| §6.4 | Optional fraction-ceiling probe → the only path to populate `ceiling_tested`. |
| 30 | Read rc21's default `free_gpu_memory_fraction` (0.9) before choosing any value. |

## BACKLOG-CANDIDATE

| Ref | Item |
|---|---|
| AP-4 | Config-loader empty-string semantics: the opt-in `ENV_EMPTY_AS_UNSET` covers only `GEPETTO_GATE_EVIDENCE_ROOT`; the other 8 keys still apply an empty string. |
| AP-3 | Registry KV-cap has no SQL CHECK — the `ui_min ≤ ui_value ≤ ui_max ≤ max_technical` invariant is Python-only, bypassed by direct `RegistryStore` writes. |

## PARKED

| Ref | Item |
|---|---|
| 17–19 | `[PARK]`-tagged findings from the W1 sweep (deferred, not stage-blocking). |
| Concept §8 | Evidence backchannel → S2 (assessment evidence store integration). |
| cache §6 | FP4/NVFP4 twin dedup — ~130G redundant cache copies; an A/B across the twin names is a no-op. |

## PROCESS-LESSON (for master.md at AP-11)

| Ref | Lesson |
|---|---|
| A5 | **Config-defaults real-smoke duty:** defaults behind tested logic (`gate-run.ps1` host/dir) still failed live — a real smoke against the actual target is owed before a default ships. |
| RUNBOOK | **Runbook dry-run duty:** interpreter guidance rotted across ~13 fact sheets/runbooks; a doc that names a command must be dry-run-checked when the invocation convention changes. |
| 32 | **A/B fixture shared-spec rule:** one shared section spec per fixture set, never per fixture — per-fixture curation invented a difference (linear-kernel record) that did not exist. |
