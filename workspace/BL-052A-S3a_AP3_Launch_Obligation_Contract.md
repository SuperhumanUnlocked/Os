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

## §5a Every value is provisional until a run on our hardware says otherwise

Nothing in the source corpus rests on a run on our device for the parameter it names. Documentary findings — model cards, vendor playbooks, container docs, issue reports — are **preliminary indications of a starting condition**, not settled truth. A run later confirms one, overturns it, or hardens it into a working default. The Matrix says the same thing in one line: *playbook/card = guidance, device init-log = truth.*

The corpus can already express the distinction without a new field: `claim.kind` says **what** is asserted, `observation_kind` says **how well it is known**, and `generated_output` locates the run. The evidential grade of an obligation is therefore **derived** from the records it cites, per I10 — nothing about it is stored.

Two transitions have no operator today, and this is a finding, not a build order: **promotion** — `CORROBORATES` confirms and changes nothing, `SUPERSEDES` hardens by deleting its antecedent, so "this paper claim now rests on a run" cannot be said without losing the paper trail — and **withdrawal**, which has no shape at all: no retraction kind, no supersede-to-nothing, and `ABSENT_VERIFIED` cannot name a run log as its search boundary. The W2 fold-in of 2026-07-31 withdrew a documentary conclusion after the raw logs were re-read; in records that would not have been representable. Both become real the first time a run contradicts a paper claim — and only then will their required shape be known.

**On ceilings specifically.** The 0.85 memory-fraction figure is a vendor guideline with a safety margin, not a measured limit; 0.9 has run on Spark without trouble. It is a **ceiling the operator can lower** when memory runs short — and later the system itself — and it is to be tested upward rather than treated as a boundary. Recording it as a starting value is right; treating a documentary ceiling as a proven one is exactly the promotion this section forbids.

**Consequence for the first profile.** It will be small and it will be documentary — but **how** small is a property of the source consulted, not of the knowledge state, and that distinction cost two counts before it was seen.

A first inventory graded the two W2 summary documents and found four obligation-grade statements among 22 registered targets. A second inventory graded `workspace/transfer/toplist-doc-scan.md` — the verbatim archive the Matrix itself cites — and found two. **The two sets are disjoint.** None of the summaries' four occurs in the archive at all; neither of the archive's two occurs in the summaries. And the archive's obligations run the other way: one is a *lower* bound ("maintain a context length of at least 128K tokens"), where every statement in the summaries is a cap.

The cause is not contradiction but coverage. The scan holds two of the four source classes — model card and container docs. No vendor playbook, no known issues; the summaries' obligations all come from the missing two. **Neither number is the project's inventory. Both measure a half.** Any figure quoted here must name the source it was taken against, or it repeats the error §1 exists to prevent.

Two consequences follow. **The transcription source is the archive, not the summaries** — condensation kept the numbers and discarded the modality: both Spark environment blocks were shortened, each time dropping a registered target while naming unregistered neighbours, six registered targets affected; `--max-num-seqs 16`, the only value above 4 in the corpus, vanished, which is what makes the cap reading look uncontradicted. And **the grading scale must carry the record contract's own modalities** — `RECOMMENDATION` and `DEFAULT`. "We recommend" is the archive's dominant wording, and a scale without a slot for it forces every recommendation up into a requirement or down into a bare value.

An explicit `=0` is not a prohibition on syntax alone. Its wrapper reads "we recommend setting the following environment variables", and `targets.py:74-76` keeps "unset" and "explicitly false" as different claims. Reading it as a prohibition would manufacture an obligation out of a recommendation.

**Storage of the source documents — measured 2026-08-02, and mostly already settled.** A relocation ran on 2026-07-24 (`bl-052a-s1/RELOCATION_MANIFEST.json`, semantics MOVE): 28 files assessed, 27 moved into the evidence tree and their sources removed after hash verification. `workspace/transfer/` is the residue of that move, holding exactly its one deliberate exclusion — `toplist-doc-scan.md`, retained because it is git-tracked and carries 26 in-repo provenance citations from frozen snapshots, with final disposition deferred to BL-052 close.

The scan is an **independent source, not a condensation**: dated four days before the device capture, overlapping in only 3 of 12 images, and holding the model cards and parser registries the capture lacks. `VLLM_NVFP4_GEMM_BACKEND=marlin` — the value at issue in the Nemotron env block — occurs in none of the 3,364 files under the evidence tree. It is therefore the sole record of part of the corpus.

Two things block moving it, and neither is merely the age of the ruling. The 26 citations embed the **full path inside prose** — `"not requested; NVFP4 requires bf16 compute (workspace/transfer/toplist-doc-scan.md §B8)"` — in snapshots that are frozen and digest-bound, so they can be neither repaired nor left dangling. And two of those snapshots, `p3c-gemma-vendor.json` and `p5-nemotron-vendor.json`, are **live identity fixtures**: `test_contract_ownership.py:335` asserts that today's `startup_profile_hash` still reproduces their stored value, and `test_api_identity.py` and `test_artifact_identity_axis.py` carry their digests as expected results. They are test inputs, not test residue; deleting them removes the only independent reference for the identity computation.

The deadline is therefore **BL-052 close**, not BL-119: that is when W8's freshly generated records supersede the snapshots' provenance role. Records themselves are already move-proof — they bind by `hf_repo`, `container_image` and `url`, 169 identity-based references against 50 literal paths, and **zero evidence records cite a filesystem path at all**.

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

## §12 Rulings and open items

### §12.1 Cell contract — OPERATOR RULING 2026-08-01, binding

> `CampaignCellV1` receives an explicit **pre-use contract completion**. `CELL_SCHEMA_VERSION`
> remains **1** and no V2 module is created — conditional on a fresh negative proof that no
> sealed CampaignCellV1 instance exists. The obligation-profile binding enters the record
> digest but not the cell identity. Any productive legacy instance invalidates this ruling
> and requires escalation for a V2 compatibility design.

Rationale: versions protect existing data contracts; they do not document every gap found
before first use. A `campaign_cell_v2.py` would assert a compatibility boundary with
nothing behind it, and a bump to 2 inside a module named `_v1` would be incoherent.

**The ruling rests on "no sealed record", not on "unused".** The form has been exercised —
S2b's acceptance REFUSED a well-formed cell carrying zero domain events. A refused cell
leaves nothing behind, so the finding holds; but the claim must be stated at the strength
it actually has.

**Consequences, all binding:**

- `launch_obligation_profile_ref` is a **mandatory** field of the cell record. Not nullable.
- No dual parser, no `schema_version in (1, 2)`, no legacy branch, no transition mode.
  Claiming the contract was never sealed and then supporting the old shape would undercut
  the claim itself.
- The prior test-internal record shape becomes hard-invalid; tests and builders are updated
  in the same AP.
- `CELL_READY` refuses a ref that is missing, divergent, unauthorized or not applicable.

### §12.2 The negative proof — AP-3b Leg-0, before any edit

CC proves this against the live state; it must never be carried over from this document.
Repo- and ledger-wide, plus the evidence tree:

- no campaign-cell events
- no campaign-cell projection rows
- no productive cell JSON artefacts
- no authorized catalog or plan bindings against the old shape
- **`D:\Lab.evidence\harvest\` included** — 165 MB across 3,364 files, outside both repo
  and ledger, and therefore outside every check the other four bullets perform
- test data and builders only

**One productive hit and this ruling falls automatically to a V2 module plus compatibility
path. CC escalates and stops; it does not proceed on judgement.**

### §12.3 Blast radius — counted, not estimated

A mandatory non-nullable field hard-invalidates every existing fixture and builder that
constructs a campaign cell. `campaign_cell_v1.py` is 636 lines with cross-checks; the
number of dependent test sites is unknown. **AP-3b's Leg-0 counts them before the order is
cut** — the count decides whether AP-3b fits one self-contained order. Blast radius is
undercounted by default; this is not an exception.

### §12.4 First profile scope — AP-3a Leg-0

How many of the 22 registered targets the first authored profile raises depends on what harvest evidence actually closes — **and on which sources were consulted**, per §5a: a count against the W2 summaries and a count against the verbatim archive returned four and two, disjoint, because each holds different source classes. No figure enters a profile without naming its source.

Per parameter, the probe establishes: applicable to the first concrete target or not · a defensible requirement statement present or not, graded with the record contract's own modalities including `RECOMMENDATION` and `DEFAULT` · evidence and derivation closure complete or not · contradictions present or not · scope — runtime-wide, per image, per model, or per quantisation.

**The first profile carries only evidenced obligations and declares its coverage boundary**, and that boundary now includes the source classes it did *not* consult. An unevidenced parameter is never quietly classified as optional, and never filled with `VALUE_OR_DEFAULT_REQUIRED` to make the table look complete — that is precisely the self-deception §1 exists to prevent: it would look like coverage and be none.

### §12.5 `validate_decision_coverage` — possibly not part of AP-3 at all

The `config value → decision` hole exists with or without an obligation profile: a set
parameter with no decision passes today. If nothing else covers that direction, the fix
depends on nothing in this contract and could run as its own small package **before**
AP-3a, leaving AP-3b narrower.

AP-3a's Leg-0 carries the question: does anything anywhere enforce that a set
`technical_config` value has a decision? If the answer is no, the package is pulled forward
by operator decision. If the answer is yes, a premise of §3 has fallen and this contract is
corrected before implementation rather than after.

### §12.6 Deferred to implementation, with owners

| Item | Closes at |
|---|---|
| Whether composite applicability needs its own entry kind or lives in the obligation profile body | AP-3a, against the drafted record |
| Final AP-3a / AP-3b order cut against the 5 KiB test | Each order's own cut time |

