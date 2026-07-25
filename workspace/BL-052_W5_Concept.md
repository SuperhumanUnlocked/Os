# BL-052 W5 — Parameter + Profile Contract — Concept

**Version:** v1.0 APPROVED (operator, 2026-07-26; ChatGPT concept review incorporated [7 blockers + minors]; Gemini waived by operator; Contract Triangle fires in AP-3 per I7) · **Date:** 2026-07-26
**Frame:** Framework v1.1 (I1–I11, §3b). **Scope (operator): SPARK ONLY** — ProArt rows untouched, deferred to the ProArt chapter.
**Gate:** **G3-Spark** — the Profile Contract expresses every approved SPARK candidate without hidden manual settings. **G3-ProArt stays explicitly OPEN**; W5 closes as **DONE-SPARK**. W6 may start after G3-Spark with the platform-neutral contract; ProArt requires its own contract-fit proof before its campaign (framework amendment = AP-7 duty).

## 1. IST (verified 2026-07-25/26; full detail in the two IST reports)

| Fact | State |
|---|---|
| Shortlist ↔ empirics (Spark) | 3 EMPIRICS-BACKED (Nemotron-Super-120B, Qwen3-Next-80B, Gemma-4-31B) · 7 PRESENT-BLANK (incl. P0 core Qwen3.6-27B; Qwen3.6 rows only bucket-matched). |
| Qwen3-32B (operator ruling) | Legacy comparison vehicle; its S1 FC-PASS validates the machine, not candidacy. No shortlist amendment. Expected supersession by Qwen3.5/3.6 if W8 proves them; retirement = W9/W10. |
| Profiles | 16 YAML specs (16↔16 registry). 16/16 pin superseded tags (rc11×5, rc2×1 hard-pin [rc7 SM121 deadlock], 26.03.post1×10). 5 → absent models. 8+ present models incl. all 3 empirics-backed have NO profile. |
| Registry | fc_parser NULL ×16 (5 tools=true, 2 hermes declared) · quantization NULL on gpt-oss ×3 · mirrors stale pins · desired_state only ollama. |
| vllm_init | 5 NGC-assumption breaks (file:line in IST): 2/3/5 REACTIVE, 1+4 LATENT; Break-1 fixture-uncovered; ≥5 DHub fixtures needed (incl. NGC↔DHub pair, same model). |
| Runtimes | TRT rc22 (NGC newest) · vllm 26.06 · sglang 26.06 · evidence-bound rc21, cu130-nightly@3dbe092, gemma4-cu130. Harvest lead: NGC dev-tag `spark-single-gpu-dev`. |
| Housekeeping | Spark cleaned (~166 GB); presence catalogue banked; W9 substance untouched. |

## 2. Goal & Non-Goals

**W5 answers (Spark):** which startup configurations make the Spark shortlist run well (provenance-backed research) + what structure describes a profile (contract). **NOT:** ProArt rows · qualification runs (I9) · DB build (S2) · generator build (W6) · matrix measurement (W8) · any deletion (W9/W11).

## 3. Decisions (binding for this WP)

| # | Decision | Rationale |
|---|---|---|
| D1 | Gate = **G3-Spark**; W5 = DONE-SPARK; G3-ProArt open | Spark-only scope cannot close a global gate |
| D2 | **No W1/W2 archiving in W5.** Spark share marked `CONSUMED_BY_W5-SPARK`; archive only after ProArt consumption + proven takeover of non-regenerable content | W1 holds ProArt candidates; W2 = live reference; guidance not run-regenerable (I10) |
| D3 | Contract carries an **opaque typed descriptor-reference slot**; S2 creates+authorizes the concrete device descriptor; S2 **indexes/projects** records (never "stores original truth") | I10/I11 ownership |
| D4 | Contract = **full canonical Launch Descriptor**: image tag+digest · command/entrypoint · arguments · env names + resolved non-secret values · secret references · mounts · resource limits · parser/backend/mode · endpoint/readiness. Hashes are integrity/identity values, never a substitute for structured generator inputs | G3 "no hidden manual settings" covers the whole launch surface |
| D5 | Immutable **profile_spec** separated from mutable **profile_stage**/decision projection; `startup_profile_hash` field set decided explicitly in AP-3; run-bound device descriptor never silently part of profile identity. **(added 2026-07-25, Framework v1.2 / I2):** the field set MUST be computable by EC from a deployed profile — the pairwise EC↔E³ comparison is otherwise unexecutable. Operational state (`desired_state`, KV-UI values) is excluded; the shared canonical subset is start configuration only | spec/interpretation split (I10), I11, I2 pairwise comparison |
| D6 | **Harvest Record Schema v1 + validator BEFORE wave 1** (4d lesson: schema before immutable records). **(corrected 2026-07-25, before the first record exists — after AP-2b every change here is a schema version.)** Always required: `record_schema_version` · `record_id` (sha256 over the canonical record minus itself) · `applicability` {model, runtime (a runtime column or `ALL`), platform} · `source_class` · `source_locator` · `source_digest` · `retrieved_at` · `status` · `target` · `provenance_kind` · `evidence_tier` · `confidence` · `supersedes` (nullable). Required-iff: `excerpt` (FOUND) · `search_scope` (ABSENT_VERIFIED) · `reason` (NOT_APPLICABLE) · `derivation_rule`+`rule_version` (DERIVED_CONSTRAINT). `source_locator` is a **discriminated union** on `locator_type`: `hf_repo` (repo_id, revision; opt. path_in_repo) · `container_image` (image_digest; opt. path_in_image) · `url` (url; opt. fragment) — `retrieved_at` is top-level only, since `source_digest` pins the retrieved bytes. **`authority` removed** (operator ruling): `source_class` already implies the speaker for model_card/container_docs/vendor_playbook, and only known_issues stays ambiguous — AP-3 re-adds it iff wave 1 yields two same-`source_class` records needing different authority | heterogeneous immutable records would need post-AP-3 rebuild |
| D7 | **`provenance_kind`** classes: **GUIDANCE_FACT · DERIVED_CONSTRAINT · EMPIRICAL_OBSERVATION · OPERATOR_OVERRIDE · CONTRACT_DEFAULT**; every value binds to record refs/digests. **(renamed 2026-07-25 from `parameter_provenance`:** `subjects.py` already owns that name for a `{parameters, deliberately_unset}` block over the same domain — two modules disambiguate in code, a serialized record has no module. Not `value_provenance`: a NOT_APPLICABLE record carries no value. Values unchanged.**)** Source rank is a separate ordered field **`evidence_tier`** implementing I8's hierarchy verbatim, strongest first: **OFFICIAL_DOC · REPRODUCIBLE_ISSUE · INDEPENDENT_EVAL · COMMUNITY_REPORT · FORUM_LEAD** (ordinal, no numeric score). **`confidence`** is closed — **HIGH · MEDIUM · LOW** — and answers a different question: how strongly *this claim* applies to the bound candidate/runtime/platform, not how good the source is. The two vary independently (an official card stating TP=4 for a single-GPU platform is OFFICIAL_DOC+LOW; one reproducible observation can be decisive for one image at REPRODUCIBLE_ISSUE+HIGH). This **refines** I8 rather than diverging: I8 calls its hierarchy "confidence" and thereby merges the two questions; the schema keeps them apart | AP-6 makes W5 empirics (not "S1-empiric"); derived ≠ fact; multi-source support; I8 evidence discipline |
| D8 | AP-3 order: draft → validate vs wave-1 → **Triangle → operator** → formalize schema/tests → commit | I7: formalization after schema decision |
| D9 | **AP-6 precedes AP-5**: probes settle conflicts BEFORE the final all-candidate proof; any later probe would force full AP-5 re-run | G3 proof must be last |
| D10 | Qwen3.5/3.6 bucket resolution = **versioned mapping/decision record** (no silent W1 rewrite); it **BLOCKS AP-4/AP-5** (not AP-1..3) | I5, one-truth |

## 4. AP plan (revised order) — with what each AP actually does

| AP | What it actually does | Executor | Gate |
|---|---|---|---|
| AP-0 | **DONE (pre-branch, read-only + device ops):** both IST halves captured; Spark housekeeping executed (~166 GB). Documented here as executed state. | — | — |
| AP-1 | **Make the tool robust. DONE 2026-07-25** (scope corrected in place — the planned "Docker-Hub hardening / ≥5 DHub fixtures" rested on assumptions the raw-log inventory disproved). Actual: Break 4 = **NGC-assumption hardening, counter-class "non-NGC"** — the `quant_algo=` suffix is the NGC side, absent on non-NGC; regex now reads the format token and collects ALL detections (Route B, operator ruling), scalar `quantization` only on a single distinct detection. Break 1 = scope correction, entrypoint is descriptor-owned (→ AP-3), no parser fix exists. Break 5 = **no code change**: exactly one `NVIDIA Release` line exists across all four vLLM captures, column 1, undecorated — emitted by the entrypoint before any Python logger, so the assumed prefix is mechanically implausible; behaviour pinned by test. **One** new fixture (NGC Gemma arm from `019f84f4`), forming an image-attributable A/B pair with the existing non-NGC arm; ≥5 was not needed. Registry attribution is unprovable: no vLLM manifest carries an image tag (→ AP-3). | Windows-CC | full suite green |
| AP-2 | **Schema first, then facts (wave 1).** Build Harvest Record Schema v1 + validator (D6/D7); THEN harvest the four sources for Nemotron-Super, Qwen3-Next, Gemma-4-31B, Qwen3.6-27B — every claim as verbatim quote w/ source+date+digest, absences proven (search scope) or NOT_APPLICABLE. Records → `D:\Lab.evidence\harvest\bl-052-w5\<candidate>\` + hash manifest — **status `PENDING_INGEST` transport envelopes, immutable by content digest (Framework v1.2 §3b.2); every AP-3/AP-4 decision references the digest; S2 ingests transactionally**. Incl. `spark-single-gpu-dev` evaluation. Result: validated, homogeneous, agent-consumable Specification records. | Windows-CC (schema+validator) → Codex (doc mass) + Windows-CC (records) | validator green + operator spot-check |
| AP-3 | **Cast the mold.** Draft Profile Contract v1 (full Launch Descriptor per D4, provenance per D7, descriptor-reference slot per D3, spec/stage split + hash field set per D5, FC/parser first-class, `content_digest` not precluded, SubjectSnapshot/W6/I8 alignment, agent-consumable); validate against wave-1 examples; **Triangle review; operator approval;** then formalize schema/tests; commit. Result: the binding "this is what a profile looks like." **Carried-in requirements (collected 2026-07-25, binding):** (1) `quantization_detections` must reach the evidence-record payload — `manual_prp_lifecycle.py:329` reads only the scalar, so a mixed-precision subject now records `null` with no trace of why; (2) **no vLLM manifest carries an image tag** (inventory Q5; TRT manifests do) although snapshot contract §3.2 and D4 both require image tag+digest — AP-5 fails here otherwise, and it is why "Docker Hub" is unprovable; (3) entrypoint/command canonicalization + hash semantics (Break-1 residue); (4) hash field set EC-computable per D5. | Claude draft → Triangle+operator → Windows-CC formalization | **Contract Triangle + operator** |
| AP-4 | **Facts wave 2 + distill.** Harvest remaining Spark P1/P2; Qwen bucket → versioned mapping/decision record (operator ruling, D10); Parameter Research Report: per candidate the ceiling-first start config (UMA rule: vendor-harvested may seed >0.85, ≤0.95 backstop) with provenance. Result: the W8-L0 seed. | Codex + Claude | operator (incl. D10 ruling) |
| AP-6 | **Settle disputes empirically (optional, BEFORE the proof).** Probe/no-probe decision per harvest conflict; short probe launches in operator maintenance windows (S1 harness; I9 PRP exemption); update evidence + Parameter Report. Result: conflicts decided by evidence. | Spark-CC + operator | per-window |
| AP-5 | **Prove the mold fits (final).** Express ALL approved Spark candidates as complete paper profiles in contract form (no deployment); every gap = contract fix + re-check. Result: **G3-Spark** held. | Windows-CC | **G3-Spark** |
| AP-F | **Findings collector** (penultimate): sweep all AP findings/deviations; operator disposition per item (fix-now / defer-with-trigger / drop). | Claude + operator | operator |
| AP-7 | **Docs + merge.** Framework sync (G3-Spark/DONE-SPARK wording, W1/W2 lifecycle correction per D2, W5 row → DONE-SPARK) · master.md status · persist handoff (§9) · `--no-ff` merge + tag. NO W1/W2 archiving (D2). | Windows-CC (docs) + operator (git) | operator GO |

## 5. Affected files & tests

| Area | Paths |
|---|---|
| AP-1 code | `Gepetto/E3/llmac/parsers/vllm_init.py` · `tests/e3/fixtures/prp_init_logs/*` (new ≥5) · `tests/e3/test_parsers.py` |
| AP-2 schema | harvest schema + validator under `Gepetto/E3/llmac/` (exact module = AP-2 design; tests in `tests/e3/`) |
| AP-3 contract | contract doc (workspace) + formalized schema/tests (module placement = AP-3 design, post-Triangle) |
| Evidence | `D:\Lab.evidence\harvest\bl-052-w5\<candidate>\` (+ hash manifests) |
| Docs | `workspace/BL-052_W5_Concept.md` (this) · Framework v1.1 (AP-7 sync) · `workspace/master.md` |

**Branch (operator ruling 2026-07-26):** `feature/bl-052-campaign` — ONE branch for the rest of BL-052 (created at AP-1 start; minimal code per package, topic stays whole). Gate anchors = tags on branch commits at stage closures (e.g. `bl-052-w5-done-spark`); `--no-ff` merge + tag at BL-052 close. AP-0 ran read-only/device-side pre-branch — no source edits occurred.
**Test gate (every code AP):** full suite `uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests tests\e3 -v --basetemp=D:\Temp\pytest-gepetto` — **baseline nach AP-2a + Nachzug (gemessen 2026-07-25): 4631 passed + 21 skipped (std) · 4634 passed + 18 skipped (Admin Golden Path)**; identische Sammlung 4652, Differenz = 3 admin-abhängige Skips. Basetemp seit 2026-07-25 `D:\Temp\pytest-gepetto` (`D:\Temp` muss existieren). New tests strictly additive.
**Commit cut:** one commit per AP (AP-2 may split schema/validator vs. records-tooling); operator executes all git ops; `--no-verify`.

## 6. Coding-Invariants check (pre-declared)

Semantic ownership: harvest/contract = E³/LLMAC (amended I2) · no cross-domain shortcuts (registry read-only in W5; projections later via S2) · adapters at boundaries (validator = pure module + CLI entry) · deterministic contracts (canonicalization + digests per S1 rules) · replaceable implementations · architecture before convenience (D3/D5 ownership splits). Deviations → AP-F.

## 7. Deferred (reopen triggers)

- G3-ProArt + ProArt harvest/start-configs → ProArt chapter (trigger: Spark half closed, operator opens chapter).
- W1/W2 archiving → after ProArt consumption + proven content takeover (D2).
- fc_parser/quantization registry backfill → S2 projections (trigger: S2 concept; W5 only records truth in contract form).
- Dead profiles (5 → absent models) + 16/16 stale pins → regeneration W6, retirement W9/W11 (findings in Parameter Report).
- `spark-single-gpu-dev` adoption decision → W8 runtime-column planning (W5 only harvests its guidance).

## 8. Fences (apply to every WO in this WP)

ML v1.1 frozen · frozen identity vocabulary untouched · no qualification runs (I9) · no DB/generator build · no deletions · ProArt rows untouched · registry read-only · PRPs only in operator windows, never qualification evidence · harvest records immutable after validator PASS (supersede, never edit) · WOs ≤5 KiB, single-target, self-contained.

## 9. Handoff (maintained; one-truth: corrections fold in-place with dated markers)

- **Status (2026-07-26):** v1.0 APPROVED + persisted. Branch not yet created. Next: AP-1 WO (Windows-CC).
- **Open decisions:** D10 ruling (AP-4) · AP-3 in-contract decisions (hash field set, env/launch-command hashing) · AP-6 probe windows (operator scheduling).
