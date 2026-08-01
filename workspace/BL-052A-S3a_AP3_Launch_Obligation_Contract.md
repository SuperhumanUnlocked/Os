# BL-052A-S3-A AP-3 — Launch Obligation Contract

**Version:** v1.0 FINAL — Triangle closed after 3 rounds (ChatGPT), operator sign-off 2026-08-01
**Status:** AGREED. Corrections during implementation fold in place with dated markers.
**Branch:** `feature/bl-052-campaign` · **Frame:** `BL-052A-S3a_Concept_Qualification_Runner.md` §3.5 · I13 · I10 · σ-Pivot
**IST source:** three read-only probes, Windows-CC, 2026-08-01.

---

## §1 The defect

**A required parameter can be absent and everything passes.** Of 33 registered targets
(`targets.py:254`), nineteen are `RUNTIME_PARAMETER` and live as keys in the free
parameters map; each can be absent while every check passes. Worked case
`vllm.gpu_memory_utilization`: `validate_memory_controls:915-917` does `parameters.get(key)`
and continues when the result is not a mapping, so the only rule reasoning about it skips
it by construction. `_validate_parameters({}, "vllm")` returns `{}` — a profile may set
zero runtime parameters and seal.

**A deliberate default is expressible; its declaration is not required.** The parameter is
present with `mode: RUNTIME_DEFAULT` and no value (`profile_v1.py:141`, `:470`). At render
time that declaration and an absent parameter produce the same silence
(`render/e3_adapter.py:85`), and nothing requires the parameter to appear at all. A launch
that forgot a parameter is therefore indistinguishable, in the emitted launch, from one
that deliberately took the runtime's value — and the record need never say which.

**The served-name failure is not an instance of this.** `served_model_name` sits in
`FORBIDDEN_TECHNICAL_CONFIG_FIELDS` (`profile_v1.py:113-133`) because EC cannot derive it
deterministically; it never travels through `technical_config`. Recorded here because that
example motivated §3.5 for weeks and does not survive contact with the code.

## §2 Requirement lives in the catalog; resolution lives in the profile

The obligation profile is **shared, authorized knowledge**. It must not record how one
concrete cell resolved anything, or the reusable profile becomes cell-specific config.

| Record | Holds |
|---|---|
| catalog entry | obligation, target key, requirement kind, per-obligation provenance |
| `profile_input.technical_config` | the concrete resolution — value, or `mode: RUNTIME_DEFAULT` |
| `profile_input.decision_map` | why the resolution is what it is |

No obligation-resolution record is built. `DECLARED_RUNTIME_DEFAULT_REQUIRED` is satisfied
when the target key is present in the parameter map, its mode is exactly `RUNTIME_DEFAULT`,
and the decision map covers the path. **A genuinely absent parameter never counts as a
deliberate default.**

## §3 Three directions, one of which exists

| Direction | Proves | Status |
|---|---|---|
| `decision → config path` | every decision names a real config leaf and carries admissible evidence | **exists** — `validate_decision_map:769` |
| `config value → decision` | every set value has a decision | **missing** — `validate_decision_coverage` |
| `obligation → resolution` | every obligation of the bound profile is satisfied | **missing** — `validate_obligation_coverage` |

`validate_decision_map` iterates `for path in sorted(block)` over the decision map; its
docstring reads "Every key names a real config leaf". A set parameter with no decision
passes today. **Both new passes act only at the qualification gate; Profile v1 records
stay historically valid.**

## §4 Applicability — new composite contract, existing selectors untouched

`applicability.py` carries subject `EXACT` / `FAMILY` / `ALL`, runtime family, version,
image digest and platform — and **no** execution mode, parser class or backend class. Its
field sets are closed by `_reject_unknown` at three levels, and applicability sits in
`_ENVELOPE`, entering every Evidence Record's `record_id` with a chain through the
completion digest to the cell digest. Extending a selector would re-key digest-bound
historical records.

`LaunchObligationApplicabilityV1` reuses the subject, runtime and platform selectors
unchanged and adds execution mode, parser class and backend class beside them.

**`subject_id` is unusable as a key.** It composes `startup_profile_hash` — a hash over the
launch descriptor the profile exists to check — plus `device_id` (`subjects.py:355-369`).
Keying on it would require the finished configuration to select the profile that says what
the configuration must contain, and would duplicate knowledge per machine.

## §5 Requirement kinds

Closure is derived, never stored (I10, concept §3.11). `FOUND / ABSENT_VERIFIED /
NOT_APPLICABLE` stays exclusively with the source-search axis at `evidence_v2.py:65-69`;
a second status vocabulary over the same obligation is the hazard `vocabulary.py:42-44`
documents and forbids.

| Kind | Satisfied when |
|---|---|
| `EXPLICIT_VALUE_REQUIRED` | key present, mode `EXPLICIT`, value set, decision covers the path |
| `DECLARED_RUNTIME_DEFAULT_REQUIRED` | key present, mode exactly `RUNTIME_DEFAULT`, decision covers the path |
| `VALUE_OR_DEFAULT_REQUIRED` | either of the above |
| `PROHIBITED` | key absent from the parameter map |

`DECLARED_RUNTIME_DEFAULT_REQUIRED` requires **no value**. Demanding one would assert that
the runtime's actual default is known and stable, which is not provable per parameter and
would collapse the kind into `EXPLICIT_VALUE_REQUIRED`. Where the *effective* default
matters for qualification it is observed in runtime evidence / effective config, never
asserted in the declaration. The profile may additionally require evidence that relying on
the default is admissible.

Inapplicability is handled by applicability, so an inapplicable obligation is never raised
rather than raised and excused. Conditionality goes to applicability or a separate closed
activation predicate — never a fifth kind. **For V1, config-value-dependent conditionality
is forbidden outright.**

## §6 Target grammar — from the registry

All 33 targets partition by `profile_destination`:

| Destination | Count | V1 |
|---|---:|---|
| `RUNTIME_PARAMETER` | 19 | **admitted** |
| `FIRST_CLASS_FIELD` | 3 | **admitted** — `context_cap` across vLLM / TRT-LLM / SGLang |
| `EVIDENCE_ONLY` | 11 | **refused** — observation, support, defect, model or parser behaviour |

An obligation names a **registered `target_key`** and nothing else; resolution runs through
`TargetDefinition.profile_destination`. No free `technical_config` paths, no positional
addressing of lists. `mounts`, `artifact_bindings` and `generated_artifact_inputs` fall
outside V1 automatically — they are lists the grammar cannot enter, and two carry a natural
key (`artifact_role`) that is unreachable today. Giving them stable addressing is separate
work with its own justification.

## §7 The binding site

`catalog_binding_ref` is triply barred in the cell record (`FORBIDDEN_CELL_FIELDS:106`, the
exact-field set, the `future_` prefix guard). `ProfileV1` carries no obligation binding. A
binding passed only as a function argument would not enter the digest: `record_content` is
the record dict minus its own digest. Without a bound ref, a sealed `CELL_READY` record
cannot prove *which* knowledge state its completeness was established against.

- Catalog body: the complete obligation profile.
- Cell: exactly one `launch_obligation_profile_ref` — entry id, entry version, frozen digest.
- The ref enters `record_digest`; it does **not** enter `cell_id` (separable by
  construction, unless added to `CELL_IDENTITY_FIELDS`), so a new knowledge state yields a
  new reading of the same cell rather than a new cell.
- No second materialised copy of the enumeration in the cell — two truths able to diverge
  from the bound digest.

Raising `CELL_SCHEMA_VERSION` touches nine sites; the load-bearing one at `:96` is an
identity input, so a bump re-keys every cell. **Zero sealed cells exist — free today, not
after the first seal.**

*(The live ledger is not empty: one `CAMPAIGN_COLUMN_SEALED` event, one `campaign_columns`
row. Nothing here changes, but a `COLUMN_SCHEMA_VERSION` bump would not be free.)*

## §8 No new `rule_version`

Completeness is proven against a named, versioned knowledge base — delivered by what
exists: contract `schema_version` for form, catalog `entry_version` for knowledge state,
frozen digest for exact content. A fourth general version could drift from `entry_version`.
Only an independently versioned coverage **algorithm** would justify a named
`coverage_rule_version`.

## §9 Provenance is per obligation

Catalog authorization is not domain provenance: an authorized entry could otherwise declare
arbitrary obligations and drive the gate. Each obligation carries its **own** sorted
`evidence_record_ids` and `derivation_record_ids`. The validator requires that the
evidence's target key matches the obligation's target, that the evidence's applicability
covers the profile's applicability, that derivation inputs are closed, and refuses
authorization on contradictory requirement claims.

Four-source-axis completeness may bind additionally at profile level; it does not replace
per-obligation attribution.

## §10 Selection and staging

The cell binds exactly **one complete** profile by exact frozen digest. Applicability
selects nothing from the catalog; it proves the bound profile covers the cell. No implicit
search, no priority, no merge — overlay semantics needs its own contract.

Profile v1 records stay readable and valid under their original contract; their validity
must not depend on knowledge discovered later, exactly as concept §3.2 states for prior
evidence. The gate — cell seal / launch admission — additionally requires an applicable
profile and complete coverage, fail-closed, no soft transition. Old profiles are not
invalid; they are **not qualification-admissible**. Moving the binding inside the profile
record and its digest would be Profile v2, not a silent tightening of v1.

## §11 Package cut

I13 admits the consumer in the same AP **or the immediately following one**, so no operator
exception is needed.

| AP | Target |
|---|---|
| **AP-3a** | Obligation Profile contract: entry kind, composite applicability, target-key grammar, requirement kinds, per-obligation provenance, digest and pure validators, catalog body form |
| **AP-3b** | Qualification admission consumer: digest-bound cell ref, catalog resolution, applicability match, `validate_decision_coverage`, `validate_obligation_coverage`, fail-closed `CELL_READY`, historical v1 profiles still readable |

`validate_obligation_coverage` is a pure function in the contract module; the gate owns the
catalog/ledger I/O, resolves the ref, re-validates the body, checks applicability, then
calls it. `launch_mechanism_inventory` is **not** the consumer — a column-wide token list
cannot carry a versioned binding, and obligations vary within a runtime column; reading it
once would legitimise a wrong semantic binding rather than satisfy I13.

The 5 KiB self-containment test applies to each order separately; if an order will not fit,
its AP splits on that trigger and no other.

## §12 Open at agreement — and how each closes

Triangle was closed after round 3 by operator ruling. Four items remain, and they do not
close the same way.

| Item | Closes by |
|---|---|
| New schema-version module versus an explicitly declared pre-use rewrite of `campaign_cell_v1` | **Operator ruling, before AP-3b.** A silent `CELL_SCHEMA_VERSION` bump inside a module still named `_v1` is incoherent, and choosing between the two is an architecture decision an executor must not make |
| How many of the 19 `RUNTIME_PARAMETER` targets the first authored profile actually raises | **AP-3a's Leg-0 probe.** It depends on what the harvest knowledge base supplies and it sizes the order |
| Whether `validate_decision_coverage` is independent of obligations and therefore its own package — it fixes a hole that exists with or without a profile | Implementation finding, AP-3b cut time |
| Whether composite applicability needs its own entry kind or lives inside the obligation profile body | Implementation finding, AP-3a |
