# E³ Assessment — qualification store, purge, GC and ledger

Cold-start reference for the operator or executor working with model
qualification. It states what the code **does**; where it disagrees with the
governing PM documents, those win and this sheet is the thing that is wrong.

Every claim cites `file:line` on this branch, or the test that proves it.

---

## 1. Active truth is the store, and only the store

`Gepetto/E3/assessment/baseline/qualification_store_v1.jsonl` is the sole truth
about which model is qualified at which tier
(`qualification_store.py:21-27`).

**Active truth is the LAST record per `subject_identity`, authoritative by FILE
ORDER** (`qualification_store.py:active_records`). Timestamps are never
authority. `recorded_at` is validated so it cannot be nonsense and it is
displayed in the ledger, but a wrong clock, a machine in another timezone, or
two records written inside the same second must not be able to reorder the
store. Proven by `test_qualification_store.py::test_file_order_beats_timestamps`,
which writes two records with deliberately reversed timestamps and asserts the
later *line* wins.

Alongside file order every subject carries a **monotone `record_revision`**,
enforced on write: `1, 2, 3 …` with no gap and no step back
(`qualification_store.py:_validate_revisions`). A gap means a record was lost; a
step back means one was replayed or hand-edited. Both raise.

**No historical line is ever edited.** A tier change — `STACK → LEGACY`, say —
is a new record with the next revision, so the store keeps the reason the
previous tier was granted next to the reason it was withdrawn.

### Logically append-only, physically atomic

Every write reads and validates the whole store, appends the new record, renders
the **complete** new file into a sibling temp file, flushes, `fsync`s, and
atomically replaces (`qualification_store.py:_write_records`). There is no
in-place append anywhere in the module. An interrupted `open(..., "a")` leaves
half a JSON line behind, and half a line is exactly the state the reader has to
refuse — so the store would be unopenable after a power cut instead of merely
missing its newest record.

The full render is chosen deliberately for a store of order **10¹–10² records**.
It does not scale: at 10⁴ records it rewrites megabytes per append and should be
replaced by a segmented store, not tuned.

**Reading is all-or-nothing.** Every line is parsed and validated; a line the
reader cannot read makes it raise. It never skips a line and never stops early.
A store that silently swallows its newest record is worse than one that refuses
to open: the first is a wrong answer nobody notices, the second is a loud
failure somebody fixes. A file that does not end in a newline is refused as a
truncated last record.

---

## 2. The purge invariant

`purge_status = "purged"` is a claim that a run's working data is gone. It is
admitted only when (`qualification_store.py:_validate_purge`):

- the record carries an **`AdoptionRuling`** *and* the **experience report
  reference** (`experience_report` on the store envelope); **or**
- the run reached a **terminal abort or retirement** (`run_state` is `aborted`
  or `retired`) — there the run produced no adoption to write up, and holding
  its scratch forever protects nothing.

Never while `run_state` is `in_progress`.

Allowed `purge_status` values are `retained`, `purged`, `not_applicable`; run
states are `in_progress`, `completed`, `aborted`, `retired`,
`operator_entered`, of which everything but `in_progress` is terminal.

---

## 3. The GC rule

`collect_run_scratch(run_ids, *, scratch_root, path)` deletes the working data
under `<scratch_root>/<run_id>`. It takes **run ids, never a free path**, and
resolves every path itself, because a caller-supplied path is a caller-supplied
deletion. Everything is validated for **every** run id before **any** file is
removed, so a refusal on the third id cannot leave the first two half collected.

REFUSE means **raise**, never warn and continue. It refuses:

- a run id the store has never seen, or whose latest record is not terminal
- a run whose **subject's active record has not met the purge precondition** —
  an adoption ruling plus the experience report reference, or a terminal
  abort/retirement. **Terminal alone is not enough**: a finished but unjudged
  run still holds the evidence its judgement will rest on, and leaning on
  "terminal implies ruled" breaks the day a sixth terminal state is added. The
  gate is the same predicate that lets `purge_status` move
  (`_purge_precondition_met`), shared by both callers so the two cannot drift.
- a record that names **no** scratch directory, or one whose recorded name is
  not 8–64 lowercase hex characters derived from its run id
- a `scratch_root` that is not an existing absolute directory
- a run directory that is not a **direct child** of the canonical scratch root
- **any** symlink, junction or reparse point anywhere in the tree
- any target that does not canonically resolve to a **strict descendant** of the
  canonical run directory

### The scratch directory name

The directory under `evidence/scratch/` is named by the **hex part of the run
id, without the `run:` prefix**. The record carries **both** facts explicitly —
`run_id` (`run:<hex>`, what the wrapper minted and what a caller names a run by)
and `scratch_dir_name` (`<hex>`, the directory). `records.py` validates them
against each other in **both** directions: the name must be 8–64 lowercase hex
characters, **and** must be exactly what removing a leading `run:` from the run
id produces. A run id that yields a well-formed name may not omit the field; a
run id that yields none (an operator-entered legacy profile has no run) carries
`null`, and the GC refuses such a record as having nothing to delete.

**The GC resolves paths exclusively through `scratch_dir_name`, never through
`run_id`.** On Windows `run:abc` does not name a directory at all — it names an
alternate data stream on a file called `run` — so a run id with a `:` can never
produce a path.

`scratch_root` itself and `<scratch_root>/<run_id>` itself are never deletable;
the run directory survives as an empty marker. Both the scratch root and every
target are canonicalized (`realpath`, symlinks resolved) before the fence is
applied, and each target is re-checked immediately before its `unlink`, not only
during planning.

**Sequencing.** Recording `purge_status = "purged"` and collecting the scratch
are two separate acts, but they are gated on the **same** predicate, so neither
can run before the subject has actually been judged. Append the purged record
first and then collect, so the store never claims data it still has nor holds
data it says is gone.

---

## 4. Rendering the ledger

`baseline/MODEL_LEDGER.md` is a **rendered view, not truth**. It is git-ignored,
overwritten whole on every render, and never merged or hand-edited: an edit
there is lost without a trace at the next render.

```
python -m Gepetto.E3.assessment.qualification_store ledger
```

One row per subject — tier, the five V1 dimensions, tok/s, TTCR, cap rate, date
and the ruling's one-line text. Rows are ordered by tier and then by subject
identity, never by a clock, so the same store renders the same bytes on every
machine. A dimension measured in more than one output mode shows the **worst**
of its verdicts. A metric the record does not carry never renders as a zero, and
what it renders instead says why it is absent: `—` on a **LEGACY** row, where
nobody ever measured the profile and the absence is the point, and `MISSING` on
**every other tier**, where it is a hole. The generator never raises: one record
it cannot read renders as a single `UNRENDERABLE` row rather than refusing the
whole table — a view's job is to show the hole, not to hide behind it.

### The three statements a cell can make

| cell | meaning |
|---|---|
| `pass` / `fail` | a **Gepetto verdict** |
| `upstream` | at least one output mode of that dimension was measured by a **standardized task's own scorer and judged by nobody here**; any Gepetto verdict in the same dimension passed |
| `unrec` | nothing was measured at all (LEGACY only) |
| `n/a` | the record holds no cell for that dimension |
| `MISSING` (metric columns) | a non-legacy record carries no value for that metric |

`upstream` outranks `pass` deliberately. It is **not a verdict**, so a dimension
whose one mode passed and whose other was only observed must not print `pass` —
that would claim a judgement over the half nobody judged. It is a different word
from both `pass`/`fail` and from `MISSING` because it is a different kind of
statement: not a verdict, and not an absent number.

`OBSERVED_UPSTREAM` is a **recorded** verdict, so the "a recorded outcome
requires metrics" invariant applies to it unchanged and the upstream numbers
survive under their own `upstream` key. The LEGACY fence is untouched and keys
on `UNRECORDED` alone; separately, a non-LEGACY record whose cells are
**exclusively** `observed_upstream` is refused — that is a report of somebody
else's measurements, not a qualification, and at least one cell must carry a
Gepetto `pass` or `fail`.

Entering one of today's production profiles as a reference point:

```
python -m Gepetto.E3.assessment.qualification_store legacy <descriptor.json>
```

Every dimension and every readiness criterion goes in as `UNRECORDED`, which
only `LEGACY` admits.

---

## 5. Test depth

affects mappings: none proven; effective/sampling parameter change => REGRESSION

`derive_test_depth` (`records.py`) carries the normative table exhaustively over
`AssessmentSubject._FIELDS`. `PROBE` exists as semantics and has no case today:
there is no affects register, `affects` defaults empty, and an undeclared
launch- or sampling-parameter key is `REGRESSION` — the answer that cannot be
wrong. Narrowing one to a `PROBE` is a claim somebody has to make on the record.

---

## 6. What this package never does

It never writes to the registry, and it knows nothing about SSH or Docker
(`qualification_store.py:21-27`). `baseline_store.py` remains V1-only and is not
touched by qualification.
