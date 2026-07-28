# BL-052 W5 AP-4 — Campaign Cell Preparation Contract

**Version:** v1.0 · **Date:** 2026-07-27 · **Status:** AP-4 formalization complete; AP-4a through AP-4d committed and pushed; Window Handoff commit `b90ba298`
**Parent:** `workspace/BL-052_W5_Concept.md` v1.9
**Consumes:** Framework v1.4 I1–I13; AP-3 Profile/Evidence Contract; four SEALED v1→v2 bridge packages
**Consumer status:** Contract remains valid and preserved; production consumption is due in S2/S3 under Framework v1.4 §3b.6. It does not contribute an already-discharged G3 capability claim.
**Produces:** Harvest Procedure v1 + Runtime Column Preparation + Candidate Admission + Campaign Cell Preparation contracts for W6/S2/S3/W8

## 1. Purpose and boundary

AP-4 defines the deterministic pre-window process that lets a later Update Agent discover candidates, bind versioned launch knowledge, form falsifiable startup hypotheses, and prepare assessment cells without hidden manual settings or start-only runs.

AP-4 does not start a model, authorize a qualification visit, build the W6 generator, build the S2 ledger, freeze the S3 catalog, or instantiate every future candidate profile. Concrete harvest and profile preparation remain just in time before the relevant runtime column/cell maintenance window.

```text
Harvest Procedure
→ Runtime Column Preparation
→ Candidate Admission Decision
→ Campaign Cell Preparation
→ Profile Record
→ W6 Generated Artifacts
→ Catalog/Evaluator Binding
→ Resolved Launch Descriptor
→ S2 Window Handoff
→ Run Preparation / PreparedRun
→ Authorized Visit
```

`CELL_READY` ends AP-4 preparation semantics. It is not launch authorization and is upstream of the existing `PreparedRun` / `AWAITING_MANUAL_LAUNCH` lifecycle.

## 2. Record identity, integrity, and append-only use

Business identity and record reading are separate:

- `column_id`, `candidate_decision_id`, `cell_id`, and `hypothesis_id` identify the business object or exact technical hypothesis.
- Every AP-4 specification/decision record also carries `record_digest = sha256(canonical record excluding record_digest)`.
- Cross-record dependencies bind both the business ID where applicable and the exact dependency `record_digest`; reading references stay outside business-ID formulas and inside the referring record digest.
- Every such record carries nullable `supersedes` unless the record type is explicitly immutable-by-identity and replaced by a new identity.
- A used record is never updated. Corrections append a successor record; S2 later derives the effective view.
- Mutable lifecycle state is not stored inside Column, Candidate, Cell, or Hypothesis specifications. Authorization, attempt, block, support, falsification, and handoff are separate append-only records/events.

Files remain pre-S2 transport envelopes. Their digest makes in-place mutation detectable before ledger ingest.

## 3. Core separation

```text
RuntimeColumnPreparation
└── CampaignCellPreparation × N
```

Runtime-wide facts are harvested and frozen once per column pass. Model/artifact-specific facts are harvested per admitted cell. Evidence scope and campaign candidacy are separate truths: a subject may be complete evidence scope while `EVIDENCE_ONLY`, `DEFERRED`, or `EXCLUDED` for W8.

## 4. Harvest Procedure v1

### 4.1 Existing authoritative evidence axes

Harvest Procedure v1 does not replace AP-3 semantics. Every claim retains:

- `source_class`: `model_card`, `vendor_playbook`, `container_docs`, `known_issues`;
- `authority`, `evidence_tier`, `confidence`;
- exact subject/runtime/platform applicability;
- immutable locator/capture, typed claim, and relations.

Search priority never chooses effective truth.

### 4.2 Knowledge domain

```text
RUNTIME
MODEL_ARTIFACT
RUNTIME_MODEL_INTERACTION
```

### 4.3 Acquisition surface

```text
IMAGE_EMBEDDED_DOC
GENERATED_RUNTIME_HELP
OFFICIAL_SOURCE_REPOSITORY
OFFICIAL_ARTIFACT_CARD
OFFICIAL_WEB_DOCUMENTATION
OFFICIAL_RELEASE_NOTE
OFFICIAL_ISSUE_OR_PR
COMMUNITY_ARTIFACT_CARD
COMMUNITY_ISSUE_OR_REPORT
INDEPENDENT_EVALUATION
FORUM_OR_SOCIAL_LEAD
LOCAL_OBSERVATION
```

Surface records where the agent searched; it never replaces source class, authority, locator, or tier.

### 4.4 Ordered search stages

| Stage | Scope |
|---|---|
| 0 | exact delivered bytes, generated help, exact artifact config |
| 1 | official version-bound repositories, cards, playbooks, releases |
| 2 | official issues, PRs, maintainer facts, fixed-in-version evidence |
| 3 | reproducible community and independent evidence |
| 4 | discovery leads |

Stage 4 cannot alone authorize a profile, admit/exclude a candidate, or select a parameter.

### 4.5 Acquisition-step telemetry

```text
harvest_step_schema_version
harvest_step_id
sequence
knowledge_domain
acquisition_surface
search_stage: 0 | 1 | 2 | 3 | 4
source_class
targets_sought
selector
queries_or_argv
outcome: HIT | MISS | PARTIAL | BLOCKED
resulting_record_ids
blocker
started_at
completed_at
```

A `HIT` is process telemetry, not evidence, until a valid Evidence Record exists. `harvest_step_id` identifies the stable search and excludes sequence/outcome/results/timestamps; reruns append a successor reading with the same business ID and invariant search inputs. Supplied readings for one business ID form one linear lineage, and only its terminal reading may be referenced. Referenced execution order uses unique positive sequences and must be nondecreasing by search stage.

### 4.6 Mandatory issue/PR sweep

Minimum authoritative runtime tracker set:

```text
vllm   → github:vllm-project/vllm
trtllm → github:NVIDIA/TensorRT-LLM
sglang → github:sgl-project/sglang
```

Add the artifact-upstream tracker when the exact artifact repository/card declares one.

Every admitted-cell sweep records structured `search_scope` and covers open and closed issues/PRs as of `searched_at`, with at least title/body fields and these query classes:

1. exact artifact repo ID and repo basename;
2. declared model family and architecture class;
3. exact quantization/build tokens;
4. platform/silicon tokens relevant to the bound device class;
5. bound runtime version/image token where searchable.

For `dgx_spark`, the silicon class includes canonical variants for DGX Spark, GB10, SM121, `sm_121`, and `sm_121a`.

The machine-checkable Issue Sweep record binds the exact Candidate reading, Runtime Target, platform/profile axes, canonical runtime tracker, optional artifact trackers, `OPEN_AND_CLOSED` scope, title/body fields, five closed query classes, exact Step-reading refs, and `searched_at`. A `COMPLETE` sweep requires Candidate plus validated Stage-2 `OFFICIAL_ISSUE_OR_PR` / `known_issues` Steps. Its top-level Step refs equal the union of class refs; every declared term occurs literally and case-sensitively in at least one captured query of that class; `searched_at` is not earlier than any backing Step completion. The runtime-version/image class alone may be `NOT_SEARCHABLE` with a reason. A `BLOCKED` sweep preserves only `BLOCKED_ENVIRONMENT` or `BLOCKED_EVIDENCE`.

For an `ADMITTED` cell, exact-subject `known_issues` and `RUNTIME_MODEL_INTERACTION` completion requires either:

- exact-subject Source Assertions; or
- exact-subject structured absence.

Coverage References alone cannot satisfy this exact-subject duty. They remain valid for architecture-level harvest-location coverage and carry no transferred claim.

### 4.7 Completion criteria

A harvest scope is complete only when:

1. all four source classes are covered or have structured exact/version-bound absence/non-applicability;
2. artifact identity, runtime version, image digest, platform class, and profile variant are exact;
3. the mandatory issue/PR sweep above is recorded;
4. every profile-relevant hit has a typed claim;
5. conflicts, corroborations, fixes, and supersessions remain visible;
6. no base/family claim transfers without an explicit versioned derivation rule;
7. unresolved profile questions form one falsifiable H1 or block the cell;
8. raw captures and transport digests reproduce.

Early stop is permitted only for a terminal blocker that already fixes the verdict; executed stages and skipped-stage reasons remain recorded.

### 4.8 Escalation

- unresolved exact-version conflict → `BLOCKED_CONFLICT`;
- missing exact revision/image digest → `BLOCKED_EVIDENCE`;
- architecture listing alone → coverage-only unless a neutral typed claim exists;
- community evidence may seed H1 when exact applicability is high and no unresolved stronger conflict exists;
- live resolution is deferred to an authorized Visit or retry.

### 4.9 Harvest Completion record

A `COMPLETE` reading binds five dependency classes: the exact Candidate reading, Harvest Step readings, Evidence Records, SEALED manifests, and the exact Issue Sweep reading. `candidate_decision_ref`, `harvest_step_refs`, and `issue_sweep_ref` contain dependency `record_digest` values; `evidence_manifest_refs` contain manifest digests. `COMPLETE` cannot be sealed or validated without all five classes. Summary statuses are checked against actual Evidence v2 kind/status/source class; every referenced Evidence ID must be supplied and carried by a named SEALED manifest; all source, interaction, and conflict records must reach the bound Runtime Target and platform; admitted-cell known-issue and interaction duties require real `EXACT` artifact applicability; interaction results must be emitted by referenced `RUNTIME_MODEL_INTERACTION` Steps; Stage-4-only completion is refused. The referenced sweep must be `COMPLETE`. A `BLOCKED` reading may omit absent dependency classes, but every carried Step/Evidence/manifest/sweep claim is validated; a blocked sweep fixes the matching Completion blocker.

## 5. Runtime Column Preparation

### 5.1 Identity

```text
column_id = hash(
  platform_class,
  runtime_family,
  baseline_runtime_version,
  baseline_image_digest,
  canonical_image_deviations,
  pass_kind,
  pass_scope,
  column_schema_version
)
```

Image tags remain metadata and are excluded from identity. Each canonical deviation identity includes `runtime_version`, image digest, classification, and canonical subject selectors. Stored deviations sort by image digest, classification, canonical subject selectors, then runtime version as deterministic tie-breaker before hashing.

### 5.2 Required content

```text
column_schema_version
column_id
record_digest
supersedes
pass_kind: BASE | SUPPLEMENTAL
parent_column_id
pass_scope.subject_selectors
platform_class
runtime_family
baseline_runtime_version
baseline_image_tag
baseline_image_digest
image_deviations[]
runtime_evidence_manifest_refs
device_descriptor_ref
storage_headroom_observation_ref
parser_inventory
launch_mechanism_inventory
runtime_issue_sweep_ref
candidate_decision_refs
opened_at
authority_ref
column_verdict
blockers
```

Each deviation contains exact version/tag/digest plus:

```text
classification: VENDOR_REQUIRED | OUT_OF_VENDOR_SPEC
subject_selectors
rationale
evidence_record_ids
```

### 5.3 Image freeze and supplemental passes

- Baseline and known deviations freeze before the first live start.
- A newly required image found before any start supersedes the unused Column Preparation.
- A newly required image found after a start creates a `SUPPLEMENTAL` pass scoped only to its `subject_selectors` and referencing `parent_column_id`.
- Completed cells on unchanged exact Runtime Targets remain valid under their original `column_id`; they are neither inherited into nor rerun by the supplemental pass.
- The supplemental pass creates only the new exact Runtime Target cells in its declared scope.
- No column record is re-versioned in place.

### 5.4 Column completion

Column verdicts are `COLUMN_READY` plus the column-owned blockers `BLOCKED_CANDIDACY`, `BLOCKED_CONFLICT`, `BLOCKED_DESCRIPTOR`, `BLOCKED_DEVICE`, `BLOCKED_ENVIRONMENT`, `BLOCKED_EVIDENCE`, and `BLOCKED_STORAGE`. Cell-owned `BLOCKED_CATALOG` and `BLOCKED_PROFILE` are invalid in a Column record.

`COLUMN_READY` requires complete runtime-wide Stage 0–2 harvest, exact image identities, bound device-descriptor, runtime-issue-sweep and storage-headroom references, candidate decisions for the pass scope, runtime evidence, and no column-wide blocker.

## 6. Candidate Admission Decision

### 6.1 States

```text
ADMITTED
EVIDENCE_ONLY
DEFERRED
EXCLUDED
```

Only `ADMITTED` creates an executable Campaign Cell.

### 6.2 Required content

```text
candidate_decision_schema_version
candidate_decision_id
record_digest
supersedes
artifact_identity
platform_class
column_id
profile_variant
operational_role_hypotheses
evidence_record_ids
decision
rationale
authority_ref
```

`candidate_decision_id` hashes artifact identity, platform, column, profile variant, and schema version; the digest identifies the exact reading.

`ADMITTED` and `EXCLUDED` require operator authority, later an MK authorization reference. Automation may emit only non-executable `EVIDENCE_ONLY` or `DEFERRED` proposals pending authorization.

`EXCLUDED` remains constrained by Framework I5. Public benchmark dominance alone cannot exclude.

## 7. Campaign Cell Preparation

### 7.1 Identity

```text
cell_id = hash(
  column_id,
  exact_artifact_identity,
  exact_runtime_target,
  profile_variant,
  cell_schema_version
)
```

The cell identity persists across H1/H2/H3.

### 7.2 Required content

```text
cell_schema_version
cell_id
record_digest
supersedes
column_id
column_ref
candidate_decision_id
candidate_decision_ref
artifact_identity
runtime_target
profile_variant
effective_evidence_view_ref
harvest_completion_ref: exact Harvest Completion record digest
conflict_refs
known_confounders
hypothesis_refs
profile_input
retry_option_set
device_descriptor_ref
storage_observation_ref
verdict
blockers
```

No `future_*`, active-hypothesis, catalog, Profile Record, or handoff slot exists in the base cell specification. Downstream records join by `cell_id` in the Effective View.

`profile_input` carries exactly the six AP-3 components `profile_scope`, `technical_config`, `decision_map`, `risk_controls`, `validation_expectations`, and `readiness_policy`; Profile Record identity/state and hashes are derived ephemerally and never serialized into the Cell. The input is certified by constructing an ephemeral AP-3 Profile Record and invoking the AP-3 validator.

`known_confounders` carry only a description plus Evidence Record IDs. `retry_option_set` contains only one-path, evidence-/contract-bound load-bearing changes that may be selected after a causal failure. Every direct Evidence binding and every transitive input of a named Derived Assertion must be supplied, carried by a SEALED manifest, and applicable to the exact Runtime Target and platform. Retry changes must address an existing AP-3 Technical Configuration path, produce a valid changed configuration, preserve artifact/quantization/runtime-family/image identity axes, and be supported through the Target Definition registry. Retry options are not H2/H3 and consume no budget.

Campaign Cell content has one semantic owner: `campaign_cell_content_v1`; the Cell envelope owns identity, dependency binding and verdict flow only.

## 8. Hypothesis, authorization, and attempt semantics

### 8.1 Hypothesis Specification

```text
hypothesis_schema_version
hypothesis_id
record_digest
supersedes
cell_id
ordinal: 1 | 2 | 3
observed_problem_ref
failure_class
falsifiable_hypothesis
load_bearing_change
expected_counter_observation
startup_profile_hash
evidence_record_ids
```

```text
hypothesis_id = hash(
  cell_id,
  ordinal,
  startup_profile_hash,
  hypothesis_schema_version
)
```

Hypothesis Specifications contain no mutable state. Authorization and attempts are separate append-only records/events.

H1 uses ordinal 1. H2/H3 require an earlier causal Attempt Event and use one load-bearing change selected from the pre-harvested `retry_option_set` or another already-authorized exact evidence/contract bound.

### 8.2 Authorization and attempts

A live run requires a separate Hypothesis Authorization reference. Each terminal run emits one Attempt Event disposition:

```text
CAUSAL_ATTEMPT
BLOCKED_INFRASTRUCTURE
BLOCKED_ENVIRONMENT
```

`BLOCKED_INFRASTRUCTURE` includes harness, wrapper, capture, attach, descriptor, identity, `MANIFEST_MISMATCH`, and `PROFILE_MISMATCH` defects.

`BLOCKED_ENVIRONMENT` includes preflight/port collision, transient storage/headroom race, conflicting process/device state, or equivalent environment failure that prevents a causal test.

Both block dispositions terminate that run event but do not alter the Hypothesis Specification, consume budget, or require a new hypothesis. After correction, S2 prepares a new run event against the same unchanged authorized hypothesis.

### 8.3 Budget rule

Budget consumed per cell is:

```text
count(distinct startup_profile_hash
      referenced by CAUSAL_ATTEMPT events)
```

Maximum is 3.

Additional rules:

- drafting or authorizing a hypothesis consumes nothing;
- repeated non-causal starts with the same hypothesis consume nothing;
- after a causal attempt for ordinal N, a different hypothesis using ordinal N is refused;
- before a causal attempt, replacement of an unused ordinal requires an explicit successor record;
- H2 requires one prior distinct causal hash; H3 requires two;
- a fourth distinct causal `startup_profile_hash` is refused regardless of ordinal labels.

Remaining budget is always derived and never stored.

### 8.4 In-window retry seam

After a causal failure, analysis may occur during the maintenance window. H2/H3 may be authored and operator-authorized through the normal append-only Profile/Hypothesis path during that window only when:

- no new source search occurs;
- the load-bearing change comes from `retry_option_set` or already-harvested exact evidence/contract bounds;
- the new AP-3 Profile Record and `startup_profile_hash` validate before the retry;
- the retry receives its own Hypothesis Authorization and run event.

If a defensible retry requires new research, a new image, or an unharvested parameter value, the cell leaves the window and returns to preparation. No improvised start occurs.

## 9. Verdicts and downstream transition

### 9.1 Preparation verdicts

```text
CELL_READY
BLOCKED_EVIDENCE
BLOCKED_CANDIDACY
BLOCKED_PROFILE
BLOCKED_DEVICE
BLOCKED_STORAGE
BLOCKED_CATALOG
BLOCKED_DESCRIPTOR
BLOCKED_CONFLICT
BLOCKED_ENVIRONMENT
```

`CELL_READY` means only that complete inputs exist for W6/S2/S3.

### 9.2 CELL_READY conditions

- referenced evidence manifests are SEALED and valid, and every Completion Evidence ID is supplied, valid, and carried by a named manifest;
- effective Candidate Admission is `ADMITTED` with operator/MK authority, and both its business ID and exact record digest match;
- Harvest Completion is re-certified from its exact Step/Candidate/Evidence/Manifest dependencies, including exact-subject issue sweep;
- exact Column reading and Runtime Target binding exist: baseline matches runtime version plus image digest; a deviation additionally matches its frozen subject selector; supplemental passes admit only in-scope deviation cells and never the baseline;
- one valid H1 Specification exists;
- the six-component Profile Input is AP-3-expressible through an ephemeral Profile Record; every Profile Input, confounder and retry Evidence binding—including transitive Derived Assertion inputs—is supplied, SEALED-manifested, applicable to the exact Runtime Target/platform, and the platform is bound by the supplied Column or Candidate;
- device descriptor and storage observation are bound;
- no blocking conflict exists.

Downstream artifacts may still be absent; the base Cell record does not contain placeholders for them.

### 9.3 Owner of transition to PreparedRun

S2 orchestration consumes the effective `CELL_READY` view. Before calling the existing run-preparation lifecycle and producing `PreparedRun` / `AWAITING_MANUAL_LAUNCH`, S2 must verify:

- finalized AP-3 Profile Record and matching `startup_profile_hash`;
- W6 generated artifacts and digests;
- resolved Launch Descriptor;
- current Device Observation and descriptor match;
- authorized catalog/task/evaluator/result-schema bindings;
- Visit A/B authorization;
- valid Hypothesis Authorization;
- I12-compliant attempt history and remaining derived budget;
- operator/governance start authorization.

Any missing or divergent binding refuses before device use.

## 10. Maintenance-window handoff

The handoff is a separate append-only `WindowHandoffRecord`, assembled and validated by S2 at window open. AP-4 owns its schema; the Cell Specification does not duplicate it.

```text
handoff_schema_version
handoff_id
record_digest
supersedes
column_id
cell_id
candidate_decision_id
active_hypothesis_id
hypothesis_authorization_ref
profile_record_id
startup_profile_hash
resolved_launch_ref
evidence_manifest_digests
catalog_binding_ref
device_descriptor_ref
visit
expected_observations
known_blockers
causal_attempt_hashes
```

Formalized semantics:

- `handoff_id = hash(cell_id, visit, handoff_schema_version)`; `visit ∈ {VISIT_A, VISIT_B}`. Visit A and B are separate identities and lineages.
- `record_digest` covers every field except itself. `supersedes` names the exact predecessor digest in the same `handoff_id` lineage.
- Individual validation re-certifies the exact Cell, Column, Candidate, Hypothesis, Authorization, Profile, Resolved Launch, device descriptor, SEALED manifests, and attempt history.
- Exact active reading requires `Authorization.hypothesis_ref == validate_next_hypothesis(...).eligible_hypothesis_ref`; the stable Hypothesis ID alone is insufficient.
- `causal_attempt_hashes` equals the ordered history derivation exactly; it is never re-sorted.
- `expected_observations` and `known_blockers` are sorted unique opaque owner references, never copied owner content. Non-empty blockers remain structurally valid; S2 owns the later open/refuse decision.
- `catalog_binding_ref` receives structural reference validation only until the Catalog owner exists; S2/S3 later certify its semantic target.
- Collection validation resolves one exact 16-class dependency bundle per Handoff `record_digest`, re-certifies every reading, requires one Cell, and proves one root plus one linear chain per `handoff_id`: no missing predecessor, duplicate reading/bundle, fork, competing head, cycle, or cross-lineage edge.

A missing or divergent mandatory binding blocks window opening.

## 11. Determinism and immutability

- Canonical JSON and explicit schema/rule versions govern every ID/digest.
- Semantically unordered lists are sorted; deviation sorting is defined in §5.1.
- Record digests commit to all record content except the digest field.
- Used specifications never mutate; corrections use successors.
- Attempt/lifecycle state is event truth, never a mutable specification field.
- Tags, timestamps, retrieval order, tier, and confidence do not silently choose identity or effective truth.

## 12. Formalization scope

CC may add pure contract modules, canonicalization, validators, fixtures, and focused tests under `Gepetto/E3/llmac/contracts/` and `tests/e3/`.

Do not implement W6 generation, S2 persistence/orchestration, S3 catalog authorization, W8 operational runs, network harvest, image pulls, live starts, or model-family adapters.

Required fixture classes:

1. canonical column identity ignores tag and deviation input order;
2. supplemental pass scopes only new-image subjects;
3. evidence-only Base versus operator-admitted derivative;
4. agent cannot author `ADMITTED`/`EXCLUDED`;
5. exact-subject issue sweep rejects shallow coverage-only completion;
6. H1 causal attempt leaves 2; infrastructure/environment block leaves 3;
7. duplicate attempted ordinal and fourth distinct causal hash refuse;
8. Cell records contain no future/handoff slots;
9. `CELL_READY` remains upstream of PreparedRun;
10. Stage-4 lead cannot authorize a profile.

## 13. Binding decisions

| ID | Decision |
|---|---|
| D1 | Runtime Column and Campaign Cell are separate contracts |
| D2 | Evidence Runtime Targets never imply admission |
| D3 | `ADMITTED`/`EXCLUDED` require operator, later MK, authority |
| D4 | `CELL_READY` is not `PreparedRun` or launch authorization |
| D5 | Business IDs and content digests are separate; every AP-4 record is tamper-evident |
| D6 | Specifications carry no mutable lifecycle state or downstream nullable slots |
| D7 | Budget counts distinct causally attempted startup-profile hashes, maximum 3 |
| D8 | Infrastructure and environment blocks terminate runs, not hypotheses, and consume no budget |
| D9 | Late images create subject-scoped supplemental passes; unchanged cells never rerun automatically |
| D10 | Runtime tags are metadata; digests and canonical deviation sets define identity |
| D11 | Admitted cells require an exact-subject issue/interaction sweep; Coverage References alone are insufficient |
| D12 | In-window H2/H3 may use only already-harvested options; new research returns the cell to preparation |
| D13 | S2 consumes `CELL_READY`, validates downstream bindings, assembles the handoff, and invokes PreparedRun |
| D14 | Search priority never selects truth; Stage-4 leads remain non-authorizing |

## 14. Handoff

- **Status:** AP-4 complete and committed through AP-4d (`b90ba298`). Window Handoff v1 binds one Cell visit to its exact eligible Hypothesis reading, Authorization, Profile, Resolved Launch, manifests, device descriptor, catalog reference shape, observations/blockers, and ordered causal history; collection validation certifies real H1→H2/H3 successor readings through per-record dependency bundles and linear append-only lineages. Focused AP-4 = 1124 passed; AP-3 regression = 2009 passed; T2 E3 = 4605 passed + 17 skipped. W5 is PAUSED-FOR-ARCHITECTURE-REVISION; next = R2 Gate Partitioning. AP-4 production-consumer obligations remain open until S2/S3.
- **Branch:** `feature/bl-052-campaign`.
- **Baseline:** latest T2 E3 `4605 passed + 17 skipped`; latest T3 `6118 passed + 21 skipped`.
- **Frozen inputs:** AP-3 contract and four SEALED v2 manifests; no evidence migration is part of AP-4.
- **Implementation cut:** split formalization into small single-target WOs if required by the 5-KiB limit.
- **Fences:** no live starts, network harvest, DB, generator, catalog, model-family adapter, ProArt work, or git operations by CC.
