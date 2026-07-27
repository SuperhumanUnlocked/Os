# BL-052 W5 AP-4 — Campaign Cell Preparation Contract

**Version:** v0.1 · **Date:** 2026-07-27 · **Status:** Architecture approved by operator; pending independent Triangle edge review before code formalization
**Parent:** `workspace/BL-052_W5_Concept.md` v1.3
**Consumes:** Framework v1.3 I1–I12; AP-3 Profile/Evidence Contract; four SEALED v1→v2 bridge packages
**Produces:** Harvest Procedure v1 + Runtime Column Preparation + Candidate Admission + Campaign Cell Preparation contracts for W6/S2/S3/W8

## 1. Purpose and boundary

AP-4 defines the deterministic pre-window process that lets a later Update Agent discover candidates, bind versioned launch knowledge, form falsifiable startup hypotheses, and prepare assessment cells without hidden manual settings or start-only runs.

AP-4 does not start a model, authorize a qualification visit, build the W6 generator, build the S2 ledger, freeze the S3 catalog, or instantiate every future candidate profile. Concrete harvest and profile preparation remain just in time before the relevant runtime column/cell maintenance window.

The contract chain is:

```text
Harvest Procedure
→ Runtime Column Preparation
→ Candidate Admission Decision
→ Campaign Cell Preparation
→ Profile Record
→ W6 Generated Artifacts
→ Catalog/Evaluator Binding
→ Resolved Launch Descriptor
→ Run Preparation / PreparedRun
→ Authorized Visit
```

`CELL_READY` ends AP-4 preparation semantics. It is not launch authorization and must not be confused with the existing LLMAC `PreparedRun` / `AWAITING_MANUAL_LAUNCH` lifecycle.

## 2. Core separation

Two preparation levels are mandatory:

```text
RuntimeColumnPreparation
└── CampaignCellPreparation × N
```

Runtime-wide facts are harvested and frozen once per column pass. Model/artifact-specific facts are harvested per admitted cell. No cell duplicates runtime-wide claims merely to become complete; it references exact column evidence through Coverage References or later ledger references.

Evidence scope and campaign candidacy remain separate truths. A subject may be complete evidence scope while being `EVIDENCE_ONLY`, `DEFERRED`, or `EXCLUDED` for W8.

## 3. Harvest Procedure v1

### 3.1 Existing authoritative evidence axes

Harvest Procedure v1 does not replace AP-3 evidence semantics. Every resulting claim remains classified by:

- `source_class`: `model_card`, `vendor_playbook`, `container_docs`, `known_issues`;
- `authority`;
- `evidence_tier`;
- `confidence`;
- exact subject/runtime/platform applicability;
- immutable source locator and source capture;
- typed claim and explicit relations.

Search priority never chooses effective truth. Authority, evidence tier, applicability confidence, conflict relations, and supersession remain independent.

### 3.2 Knowledge domain

Every acquisition step declares one domain:

```text
RUNTIME
MODEL_ARTIFACT
RUNTIME_MODEL_INTERACTION
```

- `RUNTIME`: runtime-wide flags, parser registries, launch grammar, image behavior, generic defects.
- `MODEL_ARTIFACT`: exact model/quant/fine-tune identity, artifact configuration, model-card recommendations, lineage.
- `RUNTIME_MODEL_INTERACTION`: support, incompatibility, required overrides, runtime-specific launch recipes, observed interaction defects.

### 3.3 Acquisition surface

Every acquisition step declares one surface:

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

The surface records where the agent searched. It does not replace `source_class`, `authority`, locator, or evidence tier.

### 3.4 Ordered search stages

Search is exactness-first:

| Stage | Scope | Typical sources |
|---|---|---|
| 0 | Exact delivered bytes | image-embedded docs, generated `--help`, exact config/tokenizer files, pinned artifact bytes |
| 1 | Official version-bound guidance | pinned repositories/cards, playbooks, deployment guides, release notes |
| 2 | Official maintenance facts | issues, PRs, maintainer statements, fixed-in-version evidence |
| 3 | Reproducible external evidence | same-hardware/community reports, independent evaluations, concrete launch recipes |
| 4 | Discovery leads | forums, Discord, Reddit, YouTube, social posts |

Stage 4 cannot alone authorize a profile, reject a cell, or select a parameter. It must be traced to stronger evidence or remain a lead.

### 3.5 Acquisition-step record

The process telemetry record is separate from Evidence Records:

```text
harvest_step_schema_version
harvest_step_id
sequence
knowledge_domain
acquisition_surface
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

It is process telemetry, not claim evidence. A `HIT` is not proof until a valid Evidence Record is authored. Historical Path Logs remain readable; new JIT harvest uses this normalized procedure.

### 3.6 Completion criteria

A harvest scope is complete only when:

1. all four source classes are covered by effective Source Assertions or Coverage References, or structured version-bound absence/non-applicability evidence exists;
2. exact artifact identity, runtime version, image digest, platform class, and profile variant are bound;
3. the required issue/PR sweep is recorded;
4. every profile-relevant hit has a typed machine-readable claim;
5. conflicts, corroborations, fixes, and supersessions remain visible;
6. base/family knowledge is not transferred without an explicit versioned derivation rule;
7. unresolved profile-relevant questions either produce one falsifiable H1 or block the cell;
8. all raw captures and transport records validate and their digests reproduce.

A search may stop early only on a terminal blocker that already determines the preparation verdict, while preserving the executed steps and the reason later stages were skipped.

### 3.7 Escalation rules

- Exact-version conflict with no authorized resolution rule → `BLOCKED_CONFLICT`.
- Missing exact subject revision or image digest → `BLOCKED_EVIDENCE`.
- Runtime/model support only inferred from architecture listing → coverage-only unless a neutral typed claim exists.
- Community guidance may seed H1 when applicability is HIGH and no stronger exact evidence contradicts it; it never silently overrides conflict.
- Official guidance for materially different hardware may be `OFFICIAL_DOC + LOW` and must not outrank exact reproducible platform evidence automatically.
- Any required live check is deferred into an authorized Visit or its hypothesis-bound retry; W5 performs no live resolution.

## 4. Runtime Column Preparation

### 4.1 Identity

```text
column_id = hash(
  platform_class,
  runtime_family,
  baseline_runtime_version,
  baseline_image_tag,
  baseline_image_digest,
  ordered_declared_image_deviations,
  column_schema_version
)
```

A runtime version or image-set change produces a new column identity. Column documents are append-only specifications; corrections supersede rather than mutate a used column.

### 4.2 Required content

```text
column_schema_version
column_id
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

Each image deviation contains exact version/tag/digest plus:

```text
classification: VENDOR_REQUIRED | OUT_OF_VENDOR_SPEC
subject_selectors
rationale
evidence_record_ids
```

### 4.3 Image freeze

- Baseline and known deviations are named before the first live start in the column.
- A newly required image discovered before any column start supersedes the unused Column Preparation.
- A newly required image discovered after the first cell start opens a new column pass; the active column is never re-versioned in place.
- Every image remains a separate exact Runtime Target.

### 4.4 Column completion

A column may be `COLUMN_READY` only when runtime-wide Stage 0–2 harvest is complete, image identities are exact, storage/headroom and descriptor slots are present, candidate decisions exist for the intended population, and no column-wide blocker remains.

## 5. Candidate Admission Decision

### 5.1 States

```text
ADMITTED
EVIDENCE_ONLY
DEFERRED
EXCLUDED
```

Only `ADMITTED` creates an executable Campaign Cell. Evidence manifests never imply admission.

### 5.2 Required content

```text
candidate_decision_schema_version
candidate_decision_id
artifact_identity
platform_class
column_id
profile_variant
operational_role_hypotheses
evidence_record_ids
decision: ADMITTED | EVIDENCE_ONLY | DEFERRED | EXCLUDED
rationale
authority_ref
supersedes
```

Role hypotheses must be operationally concrete. Generic labels such as “coding assistant” are insufficient.

`EXCLUDED` remains constrained by Framework I5. Before own tests, exclusion requires hardware non-fit or reproducible external incompatibility plus absence of a viable concrete role hypothesis. Quality dominance from public benchmarks alone cannot exclude.

## 6. Campaign Cell Preparation

### 6.1 Identity

```text
cell_id = hash(
  column_id,
  exact_artifact_identity,
  exact_runtime_target,
  profile_variant,
  cell_schema_version
)
```

The cell identity persists across H1/H2/H3. A different artifact, runtime version, image digest, or profile variant creates a different cell.

### 6.2 Required content

```text
cell_schema_version
cell_id
column_id
candidate_decision_id
artifact_identity
runtime_target
profile_variant
effective_evidence_view_ref
harvest_completion_ref
conflict_refs
known_confounders
hypothesis_refs
active_hypothesis_ref
profile_input
future_profile_record_ref
future_catalog_binding_ref
device_descriptor_ref
storage_observation_ref
maintenance_window_handoff
verdict
blockers
```

`future_*` fields are typed nullable slots. AP-4 establishes the shape; W6/S2/S3 later populate them through successor records rather than editing an already-used preparation.

### 6.3 Hypothesis contract

```text
hypothesis_schema_version
hypothesis_id
cell_id
ordinal: 1 | 2 | 3
observed_problem
failure_class
falsifiable_hypothesis
load_bearing_change
expected_counter_observation
startup_profile_hash
evidence_record_ids
state: PROPOSED | AUTHORIZED | ATTEMPTED | FALSIFIED | SUPPORTED | BLOCKED_INFRASTRUCTURE
```

H1 is ordinal 1. H2/H3 require a recorded observation from an earlier attempted hypothesis.

A hypothesis consumes budget only when an authorized live start causally tests its technical configuration. Drafting or authorizing it does not consume budget. Repeated container starts with the same technical profile remain the same hypothesis. Harness, wrapper, capture, attach, descriptor, identity, `MANIFEST_MISMATCH`, and `PROFILE_MISMATCH` defects set `BLOCKED_INFRASTRUCTURE` and consume no hypothesis.

Remaining budget is derived from attempted distinct ordinals. It is never stored as mutable truth.

### 6.4 Profile input

Profile input must be expressible as an AP-3 Profile Record without hidden values. It contains exact technical choices, per-field evidence/derivation/default rationale, explicit deliberately-unset fields, parser/backend expectations, memory controls, risk controls, and the full set of W6 generator inputs. It is not yet the authorized Profile Record.

## 7. Verdicts and refusal semantics

### 7.1 Preparation verdicts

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
```

`CELL_READY` means only that the cell supplies complete inputs for W6/S2/S3. It does not authorize a runtime start.

### 7.2 CELL_READY conditions

All must hold:

- referenced evidence manifests are SEALED and valid;
- Candidate Admission is `ADMITTED`;
- Harvest Completion criteria hold;
- exact Column/Image binding exists;
- one valid H1 exists;
- profile input is complete and AP-3-expressible;
- device-descriptor and storage-observation slots are bound;
- no unresolved blocking conflict exists.

Catalog, Profile Record, generated artifacts, resolved descriptor, observed device match, and Visit authorization may still be absent at AP-4 time. Their slots must exist and later pre-launch refusal must enforce them.

### 7.3 Pre-launch requirements owned downstream

Before `PreparedRun` / runtime-start request, downstream machinery must verify:

- finalized Profile Record and `startup_profile_hash`;
- W6 generated artifacts and their digests;
- resolved Launch Descriptor;
- current Device Observation and descriptor match;
- authorized catalog/task/evaluator/result-schema bindings;
- Visit A/B authorization;
- I12-compliant visit/retry state;
- operator/governance start authorization.

Missing or divergent binding refuses before device use.

## 8. Maintenance-window handoff

The handoff contains references only to frozen or authorized objects:

```text
column_id
cell_id
candidate_decision_id
active_hypothesis_id
profile_record_id
startup_profile_hash
resolved_launch_ref
evidence_manifest_digests
catalog_binding_ref
device_descriptor_ref
visit
expected_observations
known_blockers
attempted_hypothesis_ordinals
```

No research, source search, parameter invention, or image selection occurs during device time. A missing mandatory reference blocks the window.

## 9. Determinism and immutability

- All IDs derive from canonical structured content and explicit schema/rule versions.
- Ordered lists are semantically ordered only where the contract says so; otherwise validators require canonical sorting.
- Used Column, Candidate, Cell, and Hypothesis specifications are append-only; corrections use `supersedes` or authorized successor events.
- Evidence conflicts remain visible; file order, retrieval time, tier, or confidence never silently select effective truth.
- Files remain pre-S2 transport. S2 later ingests them transactionally and derives effective state in the E³ ledger.

## 10. AP-4 formalization scope

Claude Code formalization may add pure contract modules, validators, canonical ID functions, fixtures, and focused tests under `Gepetto/E3/llmac/contracts/` and `tests/e3/`. It must not implement:

- W6 runtime rendering/generation;
- S2 database/event ledger;
- S3 catalog authorization;
- W8 operational campaign records;
- live harvest, network crawling, image pulls, or model starts;
- model-family adapters.

Representative fixtures must cover at least:

1. runtime column with baseline plus vendor-required deviation;
2. evidence-only Base subject and admitted derivative;
3. valid H1 with derived 2 remaining attempts;
4. infrastructure block that consumes no attempt;
5. conflict-blocked cell;
6. `CELL_READY` cell lacking downstream launch authorization;
7. Stage-4 lead that cannot authorize a profile.

## 11. Binding decisions

| ID | Decision |
|---|---|
| D1 | Runtime Column Preparation and Campaign Cell Preparation are separate contracts |
| D2 | Evidence Runtime Targets never imply candidate admission |
| D3 | Candidate states are ADMITTED / EVIDENCE_ONLY / DEFERRED / EXCLUDED |
| D4 | `CELL_READY` is the AP-4 success verdict and is not `PreparedRun` or launch authorization |
| D5 | H1 is hypothesis 1 of maximum 3; budget is consumed only by causal authorized attempts |
| D6 | Remaining hypothesis budget is derived, never mutable stored truth |
| D7 | Runtime baseline and declared image deviations freeze before first column start |
| D8 | A post-start new image opens a new column pass |
| D9 | Harvest Procedure adds domain, surface, ordered search, completion, and escalation without replacing AP-3 evidence axes |
| D10 | Search priority never selects truth; Stage-4 leads are non-authorizing |
| D11 | JIT preparation finishes before device time; no research or invention occurs in the maintenance window |
| D12 | AP-4 formalizes contracts only; W6/S2/S3/W8 retain their owners |

## 12. Review focus

Independent reviewer should attack:

1. whether Candidate Admission is sufficiently separate from evidence scope and later governance;
2. whether H1 accounting permits hidden fourth configurations or incorrectly charges infrastructure retries;
3. whether Column Image Freeze handles newly discovered vendor-required images without mutating history;
4. whether Harvest Completion is both agent-executable and strict enough to prevent shallow four-checkbox harvesting;
5. whether `CELL_READY` cleanly stops before existing `PreparedRun` semantics;
6. whether nullable downstream slots preserve append-only truth rather than inviting mutation.

## 13. Handoff

- **Status:** operator-approved architecture persisted 2026-07-27; independent Triangle edge review pending before CC formalization.
- **Branch:** `feature/bl-052-campaign`.
- **Baseline:** latest T2 E3 `3481 passed + 17 skipped`; latest T3 `6118 passed + 21 skipped`.
- **Frozen inputs:** AP-3 contract and four SEALED v2 manifests; no evidence migration is part of AP-4.
- **Next after review:** one or more ≤5 KiB CC Windows WOs for schema/validator formalization; split if one implementation target cannot fit.
- **Fences:** no live starts, network harvest, DB, generator, catalog, model-family adapter, ProArt work, or git operations by CC.
