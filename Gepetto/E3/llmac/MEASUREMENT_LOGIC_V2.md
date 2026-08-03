# Gepetto Assessment Measurement Logic — Amendment (assessment-contract v2)

**Contract identity:** `assessment-contract@v2`
**Base contract:** `assessment-contract@v1`
**Base document:** `Gepetto/E3/llmac/MEASUREMENT_LOGIC.md`
**Nature:** Normative delta of the Assessment Center. It replaces exactly two rules of the base contract and restates nothing else — the base document is the text of every rule this amendment does not name. Measurement logic only: no implementation, placement or ownership decisions.
**Rule IDs stable for reference/audit.**

---

## V — Amendment Scope

| ID | Rule |
|---|---|
| V1 | This contract's identity is `assessment-contract@v2`. Its base is `assessment-contract@v1`, whose text is the base document named above. |
| V2 | Every rule of the base contract holds unchanged under v2 except the rules named in V3. This amendment does not reproduce them: a rule copied here would become a second source of the same truth and would drift on the first edit. |
| V3 | Replaced rule IDs: `C5`, `H2`. No other rule is replaced, added, retired or reinterpreted. |
| V4 | `assessment-contract@v1` remains frozen and immutable. This amendment edits no line of the base document. Evidence recorded under v1 keeps v1's semantics and is never retro-read under v2. |
| V5 | Every run, manifest and qualification bundle produced under this contract binds explicitly to `assessment-contract@v2` through its `assessment_contract_version`. Base rule J2 continues to hold: v1 and v2 results are never mixed in any aggregation, rate, comparison or qualification bundle. |
| V6 | This amendment creates no database, no store, no research pipeline, no event class, no projection, no catalog content, no task, no evaluator, no result schema and no invalid reason. It is a semantic correction over artefacts that already exist. |
| V7 | The amendment is frozen as `assessment-contract@v2` by the operator commit that lands it. |

---

## C5 — Active Backend and Parser Confirmation (replaces `assessment-contract@v1` C5)

### C5.1 Backend — strictness unchanged

| ID | Rule |
|---|---|
| C5-B1 | The active backend must be confirmed from runtime-originated selection evidence: a record the runtime emits about the selection it made. API metadata alone does not confirm it, and neither does a requested-argument echo — the runtime repeating the request back is not a statement about what it selected. |
| C5-B2 | The backend axis admits no derived path. Where required backend selection evidence is absent, the run carries the applicable base-contract invalid reason; no operational argument upgrades it. |

### C5.2 Parser — exactly two admissible evidence paths

| ID | Rule |
|---|---|
| C5-P1 | The parser axis is confirmed by exactly one of two paths: `registration_confirmed` or `operational_binding_confirmed`. There is no third path and no partial credit; nothing else satisfies C5 on this axis. |
| C5-P2 | `registration_confirmed` — runtime-originated evidence identifies the selected parser implementation. This is direct confirmation and requires nothing beyond itself. |
| C5-P3 | `operational_binding_confirmed` — derived qualification evidence. It holds only when every prerequisite in C5-P4 holds. A missing prerequisite refuses the path outright; it never weakens it into a lesser claim. It is derived by the qualification evidence bundle (H2.3) and by nothing else; no run manifest asserts it. |

#### C5-P4 — prerequisites of `operational_binding_confirmed`

| ID | Token | Requirement |
|---|---|---|
| C5-P4.1 | `IMAGE_DIGEST_EXACT` | The exact runtime image digest is bound to the run. A tag, a floating reference or a truncated digest is not this. |
| C5-P4.2 | `STARTUP_PROFILE_HASH` | The startup-profile hash of the profile this run actually started from is bound to the run. |
| C5-P4.3 | `RENDERED_LAUNCH_BINDING` | The rendered launch artifact the runtime was started from is bound to the run. |
| C5-P4.4 | `REQUESTED_PARSER_ID` | The parser ID requested at launch is bound to the run and is the ID this path claims. |
| C5-P4.5 | `PLUGIN_ARTIFACT_DIGEST_AND_LOAD_PATH` | Where the parser is plugin-based: the plugin artifact digest and its load/mount path are bound to the run. Not applicable to a built-in parser; unproven on a plugin path is a refusal. |
| C5-P4.6 | `READINESS_REACHED` | The runtime reached readiness successfully in this run's own startup. |
| C5-P4.7 | `L1_PARSER_DEPENDENT_SET_COMPLETE` | The complete authorized L1 parser-dependent set — its positive and its negative cases both — ran, and every case passed. An incomplete set, an unauthorized substitute set, or one failing case refuses the path. |
| C5-P4.8 | `NO_KNOWN_MISMATCH` | No known `manifest`, `profile`, `artifact`, `plugin`, `capture` or `identity` mismatch stands against the run. A known mismatch refuses the path whatever the results say. |

#### C5-P5 — claim boundary

| ID | Rule |
|---|---|
| C5-P5 | `operational_binding_confirmed` proves that the named parser configuration was operationally in force. It is not a direct observation of the runtime's internal parser class, and it is never reported, aggregated or cited as one. |

### C5.3 Validity and outcome remain separate

| ID | Rule |
|---|---|
| C5-V1 | A run's assessment outcome never determines its run validity. The validity gate decides first and alone; PASS and FAIL are read only afterwards. |
| C5-V2 | An L1 PASS cannot make an INVALID run VALID. |
| C5-V3 | An L1 FAIL cannot make a VALID run INVALID. |
| C5-V4 | `operational_binding_confirmed` is derived only after the complete authorized L1 parser-dependent set has run. It is never asserted from a single run, and deriving it rewrites no constituent run's validity or outcome. |
| C5-V5 | A constituent run's validity is decided from its own exact effective binding, its own readiness and the absence of a known mismatch — never from the parser evidence path the set will or will not reach. |

### C5.4 Invalid reasons — unchanged set, named mapping

| ID | Rule |
|---|---|
| C5-R1 | The base contract's `invalid_reason` set is unchanged. This amendment adds no reason, retires none and renames none. |
| C5-R2 | A missing or wrong parser, or missing or wrong plugin preparation, maps to whichever of `PROFILE_MISMATCH`, `MANIFEST_MISMATCH` or `HARNESS_DEFECT` applies to the cause. It is never attributed to the candidate. |
| C5-R3 | A required evidence path the capture cannot establish maps to `TELEMETRY_INCOMPLETE`. |
| C5-R4 | Runtime unsupported is attributable only after exact preparation is proven present and proven to yield neither native support nor an applicable plugin path. Only then is the run `VALID` with a `failure_class` of `RUNTIME_START` or `PARSER` by observed phase. Without that proof the cause stays unresolved and the run is invalid per C5-R2 or C5-R3. |

---

## H2 — Result Model and Manifest Semantics (replaces `assessment-contract@v1` H2)

Two records, not one. A constituent run manifest is emitted once and is immutable, so it can
only ever hold what that single run observed. `operational_binding_confirmed` is derived from a
completed set, which no single run knows about — so it belongs to the qualification evidence
bundle and never to a manifest that was already written.

### H2.1 Field ownership

| ID | Rule |
|---|---|
| H2-1 | The base contract's H2 minimum field set holds unchanged except its single confirmed-active-backend-and-parser field, which this section replaces. No base field is removed or reordered. This contract does add fields; they are declared in H2-2 and split by owner, never left implicit. |
| H2-2 | Three field groups, three owners. A `V2_QUALIFICATION_BUNDLE` field never appears in a run manifest, and a `V2_RUN_MANIFEST` field never carries a bundle-level derivation. |

#### H2-2 — the three field groups

| ID | Group | Owner | Content |
|---|---|---|---|
| H2-2.1 | `BASE_UNCHANGED` | constituent run manifest | Every base H2 minimum field except the replaced confirmed-active-backend-and-parser field. Unchanged in meaning, type and position. |
| H2-2.2 | `V2_RUN_MANIFEST` | constituent run manifest | The fields H2.2 declares: contract version, effective parser binding with its supporting refs, readiness, the run's own validity and outcome, the run-level parser evidence path, and the replacement backend confirmation. |
| H2-2.3 | `V2_QUALIFICATION_BUNDLE` | qualification evidence bundle | The derived fields H2.3 declares, `operational_binding_confirmed` among them. No run manifest carries one. |

### H2.2 The constituent run manifest

| ID | Rule |
|---|---|
| H2-3 | Every constituent run manifest carries `assessment_contract_version` = `assessment-contract@v2`. |
| H2-4 | Every constituent run manifest records its exact effective parser binding and its supporting refs: image digest, startup-profile hash, rendered launch ref, requested parser ID, and the plugin artifact digest with its load/mount path where the parser is plugin-based. |
| H2-5 | Every constituent run manifest records its own readiness evidence, its own run validity and its own assessment outcome. |
| H2-6 | A constituent run manifest names exactly one parser evidence path, from exactly two admissible values: `registration_confirmed` where runtime-originated registration evidence is directly available, otherwise `none_reached`. The value is named, never inferred by a reader. |
| H2-7 | A constituent run manifest never carries `operational_binding_confirmed`. That path is a property of a completed set, not of a run, and no run manifest may assert it under any condition. |
| H2-8 | A run manifest is immutable. Once emitted it is never rewritten, and no later derivation edits, supersedes or reinterprets it. |
| H2-9 | Backend confirmation in the run manifest is unchanged: the confirmed active backend, from runtime-originated selection evidence per C5-B1. |
| H2-10 | `none_reached` alone never makes a constituent run INVALID. Validity is decided by C5-V5 — the run's own effective binding, its own readiness and the absence of a known mismatch — and the run's own outcome stands immutable beside it. |
| H2-11 | A run whose path is `none_reached` cannot support a parser-dependent qualification or candidate attribution until the qualification evidence bundle reaches an admissible parser path. The run's own record is complete; the attribution built on it is not. |

### H2.3 The qualification evidence bundle

| ID | Rule |
|---|---|
| H2-12 | The qualification evidence bundle is the sole owner of `operational_binding_confirmed`. Only the bundle derives that path, and only after the complete authorized L1 parser-dependent set has completed. |
| H2-13 | The bundle derives the path only when it proves every obligation below. One unproven obligation refuses the derivation. |
| H2-14 | Failure to derive the path leaves the qualification evidence incomplete. It rewrites no constituent run, changes no run's validity or outcome, and is never recorded as a run-level fact. |
| H2-15 | The lifecycle runs in one direction: run manifest emitted → complete authorized L1 parser-dependent set completed → bundle derives the path. No step reaches backwards into a record an earlier step already wrote. |

#### H2-13 — what the bundle must prove

| ID | Token | Obligation |
|---|---|---|
| H2-13.1 | `CONSTITUENT_RUN_EVENT_IDS` | References the immutable constituent `run_event_id`s. It references them; it never rewrites them. |
| H2-13.2 | `SHARED_IDENTITY_BINDING` | Binds the identities the referenced runs share: image digest, startup-profile hash, rendered launch, requested parser ID, and plugin artifact digest with load/mount path where the parser is plugin-based. |
| H2-13.3 | `READINESS_PROVEN` | Proves that every referenced run reached readiness. |
| H2-13.4 | `NO_KNOWN_MISMATCH_PROVEN` | Proves that no known `manifest`, `profile`, `artifact`, `plugin`, `capture` or `identity` mismatch stands against the referenced runs. |
| H2-13.5 | `AUTHORIZED_SET_COMPLETE` | Proves the complete authorized L1 parser-dependent set ran — its positive and its negative cases both, with no unauthorized substitute. |
| H2-13.6 | `REQUIRED_RESULT_CONDITION` | Proves the set's required result condition: every case of that set passed. |
| H2-13.7 | `PATH_NAMED` | Names the resulting parser evidence path explicitly. An unnamed path is not a derived path. |
