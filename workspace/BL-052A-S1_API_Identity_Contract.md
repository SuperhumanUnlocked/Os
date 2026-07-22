# BL-052A-S1 — API Identity Contract (served_model_name)

**Status:** v2 — Triangle-converged (Claude + ChatGPT + Gemini), ready for WOs. **Date:** 2026-07-22. **Work package:** AP-12 (new; inserted between the vendor-validation window and AP-11 close-out — no new BL, no `-v2` stage; the next AP in the BL-052A-S1 chain).
**Origin:** live finding on p5-nemotron-vendor — every gate probe sends `"model":"subject"` (driver.py L28/54/79/91); server registers under the model repo name → HTTP 404 → the run recorded fc=FAIL although FC was never exercised.
**Grounded in IST (subjects.py):** `startup_profile_hash` = `sha256_id(validate_launch_descriptor(...))` over `LAUNCH_DESCRIPTOR_FIELDS` (incl. `environment_names`). `snapshot_subject_id` = `sha256_id` over **seven fixed axes only** (model_revision, artifact_quant, runtime_image_digest, execution_mode, parser+backend, startup_profile_hash, device_id) — "the rest of the snapshot is context." A new field outside both sets moves neither hash.

---

## 1. Problem
The driver hard-codes `"model":"subject"`. That generic alias (a) resolves only if the launch also sets `--served-model-name subject` (NGC bases did; the vendor-wrapper derivation dropped it → 404) and (b) removes an identity check — any endpoint answering to `subject` accepts any subject's probe. The API address must *confirm* the manifest identity, not work independently of it.

## 2. Ruling (decided, not reopened)
**A, no `subject` alias.** `served_model_name` = a unique, subject-specific, deterministically **derived** API projection of the already-fixed subject identity. Identity first, projection second, runtime verification third.

## 3. Five separated identities
| Value | Meaning | Hashed over | Changes when |
|---|---|---|---|
| `startup_profile_hash` | behaviour-relevant start config | `LAUNCH_DESCRIPTOR_FIELDS` | a behaviour-affecting launch param changes |
| `subject_id` | full subject identity | 7 fixed axes (incl. startup_profile_hash) | any identity axis changes |
| `served_model_name` | deterministic API projection | **NOT hashed** — derived + re-verified | its source (descriptor + subject_id) changes |
| `launch_command_hash` | integrity of the rendered start | *(parked — §7)* | — |
| `run_event_id` | the execution event | n/a (UUID7) | every run |

**Exclusion — scoped, not universal:** `served_model_name` does not change the **inference identity of a single-base-model S1 subject**: weights, artifact, quantization, runtime backend, parser, memory params, generated-token semantics all unchanged. It *does* change the API addressing contract (accepted names, response `model`, metric label) and — with LoRA adapters / multi-model / proxy remap — could gain a routing role. So it is versioned and validated separately, and excluded from `subject_id` **only under the S1 API-identity mode below**. Not a universal rule for future runtime/deployment forms.

**S1 API-identity mode (validity precondition):** exactly one base model · no LoRA/adapters · no proxy-side model-name remapping · model-name validation enabled and proven by negative control (§6.A.4) · no repo-collision pair in the catalog (see below).

**Known latent identity defect — repo-unqualified `model_revision` (scheduled AP-13, verified 2026-07-22):** `snapshot_subject_id`'s seven axes take `model_revision` as the bare commit hash; `model_repo`/`artifact_identity` sit in the descriptor but do NOT enter the hash. Two different repos sharing a revision string and identical on all other axes would collapse to one `subject_id`. **Probe result: theoretical, not actual** — all 16 committed subjects have pairwise-distinct full `subject_id`s, zero repo-only pairs; a standing test (`tests/e3/`) now fails loudly if such a pair ever appears. **Fix = qualify the revision axis (moves every `subject_id`) → AP-13, isolated, immediately after AP-12 and BEFORE the W8 campaign** (community quants with overlapping revisions are where it would first bite). Not deferred to open backlog.

## 4. Derivation rule — `gate-served-model-name@v1`
```
served_model_name = "gate-" + slug + "-" + subject_id[0:12]
slug = normalize( repo_basename + "-" + artifact_quant + "-" + runtime_family )
```
Order (breaks circularity — subject_id must exist first):
1. canonical launch descriptor (WITHOUT served_model_name) → 2. `startup_profile_hash` → 3. `subject_id` (7 axes) → 4. `served_model_name = derive(descriptor, subject_id)` **after** subject_id exists → 5. render launch command.

- **Source fields (fixed snapshot fields, no heuristic repo-parsing):** `model_repo` basename + `quantization_build` + `runtime_family`. `runtime_family` included for operator legibility in `/v1/models`, logs, metrics — same model on two runtimes must be distinguishable at a glance (uniqueness still comes from the hash suffix).
- **normalize:** lowercase; `[^a-z0-9]+` → single `-`; strip leading/trailing `-`; collapse repeats; slug hard-capped at 48 chars BEFORE appending `-<subject_id[0:12]>`.
- **Full-name contract (GATE-internal, conservative — not a claimed universal vLLM limit):** `^gate-[a-z0-9][a-z0-9-]*-[a-f0-9]{12}$`, overall ≤ 80 chars.
- **Prefix width = 12 hex (48 bit).** Git-short-hash legibility; sufficient for a lab catalog. **Not** dynamically widened per subject (would give one rule two output shapes). The generator **deterministically rejects a 12-char prefix collision within the existing subject catalog**; a real collision → define `gate-served-model-name@v2` with a wider prefix.
- **Determinism gate:** `derive` is pure; a unit test pins byte-stable output for a fixed (descriptor, subject_id) and idempotent normalization.

## 5. Snapshot schema (bump to v2)
```yaml
api_identity:
  rule: gate-served-model-name@v1
  served_model_name: gate-nvidia-nemotron-3-super-120b-a12b-nvfp4-vllm-<sid12>
```
- **Bump `snapshot_schema_version` → 2.** The required-field set, validator, driver behaviour, wrapper, and run-validity semantics all change — that is a schema change even though the field is not hashed. A v1 parser must not silently accept a v2 doc.
- `api_identity` is NOT added to `LAUNCH_DESCRIPTOR_FIELDS` (would move startup_profile_hash) nor to the 7 subject_id axes.
- **Derived-field validator** (stronger than hashing — value reproduced from source, not just fingerprinted):
  `materialized served_model_name == derive(rule_version, subject_descriptor, subject_id)` → else snapshot INVALID.
- `rule` version propagates to snapshot + run manifest + run_spec + test fixtures. A rule change requires: new `api_identity.rule` + new schema_version + new suite/campaign version — never mixing two addressing contracts under one `campaign_id`.

## 6. Validity — split into two gates (Measurement-Logic separation)
**A. Pre-run Identity Validity** — "was the intended experiment correctly addressed?"
1. `materialized == recomputed derived name`
2. `request.model == snapshot.served_model_name`
3. `/v1/models` **membership**: expected name present AND a request with exactly that name resolves. **Not** `len==1` (fragile — runtimes may inject base-path/system aliases; LoRA lists adapters). Unexpected IDs are **recorded, not auto-invalidating**.
4. **Negative identity control** (before the functional probe): a request with `"model":"gate-nonexistent-identity-control"` MUST be rejected (404 / model does not exist). If accepted → the guard is disabled (e.g. `VLLM_SKIP_MODEL_NAME_VALIDATION`). This tests the real API property across versions/runtimes, not a config assumption.
- Mismatch on 1–4 → `run_validity = INVALID`, `invalid_reason = PROFILE_MISMATCH`, functional probe **not evaluated**. For the disabled-guard case: `invalid_reason = PROFILE_MISMATCH` + `identity_control_detail = MODEL_NAME_VALIDATION_DISABLED` (a **detail field**, not a new enum — introducing a new `invalid_reason` requires an explicit, documented Measurement-Logic amendment, not a silent add here).

**B. Response API Contract** — "correct subject, but does the runtime honour the OpenAI response contract?"
5. successful functional `response.model == snapshot.served_model_name`.
- Mismatch → `run_validity = VALID`, `assessment_outcome = FAIL`, `failure_class = API_PROTOCOL`; functional payload retained and assessed separately. (Response `model` is a runtime-quality measurement, NOT an experiment-validity gate.)

**Manifest observability (always recorded):** `advertised_model_ids`, `expected_model_id_present`, `unexpected_model_ids`, `negative_identity_control = PASS|FAIL`. Keeps extra aliases/adapters visible rather than ignored; an unexpected alias that also accepts requests, with the intended subject still uniquely addressed, is `VALID + FAIL / API_PROTOCOL`, not INVALID.

## 7. Parked (not S1)
`launch_command_hash` (full rendered command incl. served_model_name, container name, ports, mounts, attempt) — optional start-integrity proof. Identity strictness stands without it. W5/descriptor-contract candidate; recorded so it is not silently dropped.

## 8. Migration (order is the safety mechanism)
1. Add `api_identity` to schema; bump `snapshot_schema_version` → 2.
2. Implement `derive_served_model_name` (`@v1`) + slug spec + determinism/collision tests.
3. **Reproduction gate (BLOCKING precondition):** load existing H1 + P-3 + PRP-1 snapshots; confirm `subject_id` reproduces **byte-identical** with only `api_identity` added. Any subject_id move → STOP (derivation not truly identity-first; something leaked into a hash).
4. Materialize `served_model_name` into all existing snapshots (schema-migrated).
5. Regenerate wrappers with the unique name (Spark-CC substitution-derivation; served-name is harness anatomy).
6. Driver reads validated `snapshot.api_identity.served_model_name` (removes literal `"subject"`).
7. Validity gate enforces §6.A + §6.B; negative control wired into the probe sequence.
8. Re-run H1 + P-3 (+ the two vendor subjects); H1 fc=PASS MUST stay PASS (a change means the rename altered behaviour, which it must not).

**Supersede, never overwrite (evidence integrity) — MECHANISM PENDING, see AP-14 (2026-07-22):** the original p5-nemotron-vendor run (raw evidence, `fc=FAIL`) is preserved unchanged. A **reclassification record** is added alongside. **IMPLEMENTATION GAP found live:** the evidence store (`evidence.py`) has NO reclassify/annotate path — `_guard_mutable()` raises `EvidenceImmutableError` on any write under `completed/`/`aborted/`. So the "never overwrite" half is enforced but the "supersede" half is unbuilt; a hand-edit would be unhashed material in an immutable bundle. Adding the sibling reclassification record (addressed by run_event_id, hashed like any artifact) is **AP-14**, scheduled before the W8 campaign. Until AP-14, run 019f8a17 stays as recorded (VALID/fc=FAIL) with this gap documented; the clean run 019f8b04 is the operative result. The reclassification shape intended:
```
original:      fc = FAIL
superseding:   run_validity = INVALID · invalid_reason = PROFILE_MISMATCH · fc = NOT_EVALUATED
reason:        request rejected (model-name mismatch) before FC execution
```
Current summary + W2 matrix switch to the superseding interpretation; historical evidence is not retroactively altered.

**Changes:** snapshot_schema_version, snapshot file hashes, wrappers/launch command, driver, validity gate. **Must NOT change:** `startup_profile_hash`, `subject_id` — for any subject where only the API name was added.

## 9. Triangle disposition
All four open questions answered and converged; fundament (identity-first, projection outside both identity hashes, no `subject` alias) not reopened. Corrections folded: response.model out of the invalidity gate (§6.B); rule-versioning (§5); negative control (§6.A.4); scoped exclusion (§3); `/v1/models` membership not `len==1` (§6.A.3); supersede not overwrite (§8); no shadow enum (§6). Slug source `repo+quant+runtime_family`, prefix 12 with catalog collision-check.
