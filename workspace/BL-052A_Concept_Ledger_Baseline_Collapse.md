# BL-052A — Ledger Baseline Collapse and Class Admission

**Version:** v1.0 FINAL — operator-approved 2026-07-31 after 2 IST probes and 3 Triangle rounds (ChatGPT · Gemini · DeepSeek) · **Branch:** `feature/bl-052-campaign`
**Status:** APPROVED. Corrections during implementation fold in place with dated markers.
**Blocks:** S3-A AP-13. Does not block S3-A AP-1 through AP-12.
**Scope:** LLMAC ledger only. The governance and registry databases have their own migrations and real content; they are untouched.

**Operator rulings 2026-07-31:** the ledger's 318 events are development runs with no operational consequence — it may restart empty · improvement identified now is not deferred; the pre-operational window is the cheapest moment · nothing in Gepetto is forbidden, everything is revisable with good reason.

---

## §1 What this is

The breakout opened as "referential class registry versus enumerating CHECK". That question does not stand on its own.

The registry was wanted to retire the `PRAGMA writable_schema` procedure. **It cannot:** migrations 006, 007 and 008 run on every fresh build, so the procedure stays in the reconstruction path regardless of what a migration 009 does. And the forecast that would have justified it on volume does not hold — S3-A shows **one** likely new event class; W10 decisions are MK-owned and W11 writes registry state, both outside this ledger.

**What retires the procedure is removing the migrations that contain it.** With the ledger restarting empty that is available, and it turns class admission into a line in a baseline rather than an option.

## §2 Why the migration history has no owner today

Migration history exists to lift an existing, populated database from version N to N+1 without losing data. There is one such database, it is on the operator's machine, and it is being emptied. There is no second installation, no user with legacy state, no deployment. Tests build a fresh database by replaying all eight migrations on every run — paying the cost of the history without having its benefit.

**Nothing is lost.** The eight files stay in git history, which is where design history belongs under the one-truth rule. What stays in the build path is the *mechanism* — the ordered up-migration runner and schema-version tracking — not this particular history. (There are no down-migrations anywhere in the framework; see §3.1.)

**Fence of record:** collapsing a migration history is legitimate only before operational data exists. After the first campaign start it destroys evidence. This is a one-time act, not a practice.

## §3 IST — measured, two read-only probes

### §3.1 The collapse is cheap

- **Migration count is not hard-coded.** `db_registry._expected_version` derives it from `discover_migrations()` and is the single source for every framework version expectation. It returns 1 under a single baseline **with no code edit**. The number 8 is materialized only in the live DB, in gitignored artifacts, in three test lines, and in stale docs.
- **Exactly 3 tests break**, all in `test_ledger_backup.py`. The 66 call sites across 19 files that merely *use* a migrated database are untouched.
- **No down-migrations exist anywhere in the framework**, so a single baseline cannot lose that capability.
- **The classification manifest lists no migration files** (20 tables / 218 columns).
- **The only non-schema content across all eight migrations** is one `ledger_meta` key stepped `'1'→'4'`.

### §3.2 The version the collapse must not drop

`ledger_meta.projection_schema_version` must still end at `'4'` to match `projector.py:55`. It is set to `'1'` by 001 and stepped by 006/007/008, and is **not** derived from the migration count. The baseline sets it directly. This is the classic silent failure of an exercise like this.

### §3.3 The equivalence check exists, and text comparison alone is not enough

`adopt._compute_expected_schema` + `_dump_domain_schema` + `_normalize_sql` + `_render_diff`, with precedent in `BL-046_Slice0_AP8_Evidence.md:92`.

Two limits, both binding on §6:

1. **The expected diff is not empty.** `sqlite_schema` today holds the `writable_schema`-substituted `events` statement and a renamed `subjects_rebuilt` statement — the current schema text is an *artifact of the surgery*. A clean baseline writes the statement SQLite itself would have written.
2. **Normalized text equality does not prove schema equality.** Different texts can produce identical schemas; similar texts can differ in constraints, indexes or foreign-key actions. Structured pragma comparison is required alongside.

### §3.4 A defect found on the way — restore has no gate

- **Ledger restore reads no version stamp at all.** A pre-collapse `.db` stamped 8 is accepted and copied over the live file, carrying the stale stamp in silently, to surface much later as `SCHEMA_VERSION_MISMATCH` far from its cause.
- **Framework snapshot restore has a hard gate** (`recovery.py:245-249`). Its four candidates (v5/v5/v6/v7) are already invalid against expected 8 today, so the collapse changes the number in the message, not the outcome.

Broken independently of everything else here: one restore path validates, the other does not.

### §3.5 Class admission

- **Site model:** event admission 2 sites (`EVENT_CLASSES` tuple, schema CHECK) · projection dispatch 1 site, **per class** · projection shape 3 sites, per new table. `migrations/004:32` is a filter on which existing events read as catalog entries — a hardcoded class-name coupling, not a maintenance site.
- **The silent failure:** omit the dispatch entry and the event falls through to the reserved-block path (`projector.py:668`), `PERMITTED_BLOCKS[cls] == ()` yields zero blocks, `project_event` returns `{}`, and the event commits with no projection row and no error. Sealed, counted, chain-valid, invisible.
- **No agreement tests exist** between `events.py` and either the schema CHECK or the dispatch specs.
- **Consolidation has no candidates.** No two classes are identical across payload contract, projection table, authority schemes, operation-id rule, permitted blocks and producer. Closest pair — `INTERPRETATION_ADDED` / `RECLASSIFICATION_AUTHORIZED` — agrees in four of seven columns but differs in producer and carries disjoint overlay vocabularies. **The 17-class vocabulary is precise, not inflated.** Recorded so the hypothesis is not reopened without new evidence.
- **Two classes have no producer:** `EXTRACTION_CORRECTED`, `RETENTION_RECORDED`. Both have documented future intent — retention belongs to the parked F-1 path, extraction-correction to the parser corrections W8 will produce. Planned, not dead; but neither has a producer or consumer today.
- **`COMMAND_STALE` masks integrity errors** — unknown class, foreign key, NOT NULL, projection drift all surface as a stale command state.

## §4 Decision

**Collapse migrations 001–008 into a single baseline**, and write into it everything the pre-operational window makes free:

| In the baseline | Instead of |
|---|---|
| class admission table + foreign key | enumerating CHECK, `writable_schema` |
| 15 admitted classes | 17, including two with no producer |
| `projection_schema_version` set to `'4'` directly | stepped across four migrations |
| a baseline identity (§5) | a bare version number that changes meaning |
| the schema statement SQLite writes | a hand-substituted statement |

`writable_schema` then leaves the codebase entirely — not just future migrations, but the reconstruction path.

**Rejected, recorded so they are not reopened:** migration 009 alongside the retained history (leaves the procedure in the build path) · editing the historical migrations in place (weakest lifecycle discipline) · one generic record class with the type in the payload (no consolidation candidates exist, and it moves unknown-type rejection out of the database into application code) · a hand-cleaned dump of today's schema declared as the target (an error made while cleaning becomes the acceptance criterion, and the test then confirms it).

## §5 Contracts that must be closed before implementation

These are the round-3 blockers. Each is a decision, not a task, and each must be settled in the work order that carries it.

### §5.1 Baseline identity — version 1 is ambiguous after the collapse

After the collapse, version `1` denotes a completely different schema than version `1` did before it. A restore gate checking only `current == expected` would accept an incompatible historical ledger. That the known snapshots carry 5–7 today does not remove the collision; it postpones it.

The baseline therefore carries a **distinct lineage identity** — a schema epoch (e.g. `llmac-ledger-baseline-2026-08`) or a digest-bound schema fingerprint — **in addition to** the numeric version. Restore validates identity **and** migration version **and** `projection_schema_version`; a file with older projection logic must never be copied over a newer schema.

**Ordering consequence:** the restore gate lands **before or atomically with** the collapse. No commit may exist in which the baseline is live and restore still knows only the old semantics.

### §5.2 One truth for the admitted class list — pick one, honestly

`MigrationRunner` reads static `NNN_*.sql` files; baseline SQL cannot import the Python `EventClassSpec` at runtime. Ordering the registry before the baseline therefore does **not** by itself prevent a second hand-written class list. Two honest options, one to be chosen:

- **Code registry is the source:** a generator deterministically produces the admission seed as a checked-in artifact, and CI proves regeneration yields no diff.
- **SQL is an independent database contract:** the seed list stays deliberately static, and a conformance check reads the migrated table and demands exact equality with the admitted specs.

No runtime synchronization, and no claim that the SQL list is "derived from one declaration" while no generator exists.

### §5.3 The 15-class cutover is atomic

Removing the two producerless classes from code admission while fresh databases still admit 17 leaves the conformance suite red or artificially excepted — a work package that is not independently correct. Code admission, baseline seed and database admission change in **one** commit, and `RESERVED ∩ ADMITTED = ∅` activates at that cutover.

### §5.4 Admission table lifecycle

Settled before the baseline is written: it is **ledger metadata, not a projection** — its own table set, never `PROJECTION_TABLES` · migration-owned, immutable outside the append path · **fully listed in `classification_manifest.yaml`**, which classifies every persistent ledger column and would otherwise block export · part of backup and restore · preserved, not rebuilt, on projection rebuild · a class row that events have referenced is never physically removed; future deactivation uses an admission status or a new baseline, never an FK-breaking delete.

### §5.5 Error taxonomy — responsibility split

The generic writer knows neither command preconditions nor every projection's uniqueness rules, so it cannot prove a stale command. Therefore: **writer** performs explicit class and projection admission before insert; anything else it cannot classify becomes `LEDGER_INTEGRITY_ERROR`. **Campaign runner** checks command preconditions and idempotency anchors; `COMMAND_STALE` originates only there. **Projection conflicts** raise structured `ProjectorError`s at their bindings. SQLite exception text is never parsed as business taxonomy.

### §5.6 Permitted-difference list — frozen here, not discovered later

The acceptance rule for the collapse must not be written after the diff is seen. Permitted functional deltas, and nothing else:

1. enumerating CHECK → admission foreign key
2. 17 → 15 admitted classes
3. `projection_schema_version` set directly to `'4'`
4. surgery-artifact table names normalized (`subjects_rebuilt`)
5. baseline identity fields added (§5.1)

Everything else — tables, views, indexes, columns, nullability, defaults, primary keys, uniques, foreign keys — is expected **unchanged**. Comparison runs over `sqlite_schema` **and** structured pragmas: `table_info`, `index_list`/`index_xinfo`, `foreign_key_list`, view inventory, projection/effective-view parity.

### §5.7 Test semantics preserved, not re-cut

The two under-migration tests must keep their meaning; the failure case remains constructible via a synthetic two-step migration directory in the test, a deliberately stale schema version, or a stored pre-collapse fixture carrying an old identity. Required coverage after the collapse: current baseline accepted · older epoch or fingerprint refused · incomplete or ahead-of-baseline lineage refused · **restore changes the live file by zero bytes on every refusal**. Lowering negative coverage during a lineage cutover is the wrong moment for it.

### §5.8 Command termination ownership — settled 2026-08-01 in AP-2c

**Termination is a ledger fact, not a caller's responsibility.** Whether a command is closed is answered by reading `campaign_commands_terminated`; the saga and the runner both defer to that row rather than to each other. This applies migration 007's own stated discipline — "Open commands are derived, never stored: accepted ANTI-JOIN terminated. A status column would be a second truth that could disagree with the events" — to the caller layer, where the runner had been assuming a second truth of its own.

Rejected: a flag by which a self-terminating raise site announces it already closed the command. It works, but it puts correctness on every present and future raise site remembering to set it — the same "remember site N" failure mode this slice removed in AP-1 (a forgotten dispatch entry), AP-2 (a mislabelled code) and AP-2b (a stale comment). AP-2c also established that the saga has **more than one** self-terminating exit; the orphan path at `window.py:467` terminates and returns rather than raising, so the runner never sees it. Any signal-based scheme would have had to cover them all.

## §6 Work packages

One slice, separate packages. The safety net precedes the restructuring; the lineage gate precedes the lineage change.

| AP | Content |
|---|---|
| AP-1 | **Runtime fail-closed + conformance.** `project_event` refuses any admitted class that produces neither a declared projection nor a declared projectionless mode. Projection modes are named and closed — block projection, sealed record, command, direct event view, event-only — because a binary "row or nothing" is wrong: the catalog view reads directly off the event spine and has no projection row. Conformance suite derived from the class contract, not mechanical equality (`_CAMPAIGN_SPEC` must equal `CAMPAIGN_RECORD_CLASSES`, not `EVENT_CLASSES`) |
| AP-2 | **Error taxonomy per §5.5**, split across writer, campaign runner and projector bindings. *(added 2026-08-01, AP-1 finding: `ProjectionModeError` subclasses `ProjectorError`, so `campaign/runner.py:539` catches it and terminates the command as REFUSED / RECORD_REFUSED. A missing dispatch entry is a code defect surfacing as a business refusal — the event correctly does not commit, but the signal invites a retry that cannot succeed. Same pattern as `COMMAND_STALE`; AP-2 must discriminate code defects from record refusals.)* |
| AP-2b | **Window saga error handling.** *(added 2026-08-01, AP-2 finding.)* `campaign/window.py:518` catches `writer.WriterError` broadly on a comment that assumes a lost uniqueness race — the assumption AP-2 disproved. All three writer codes now arrive there and are recorded as quarantine + `REFUSAL_PRECONDITION_UNMET`. **Unlike the runner case the behaviour is defensible** — quarantine is a sound response to an integrity error — **but the ledger label is not.** Separate the three codes, keep quarantine where correct, and let the recorded reason follow the actual cause. Same disease as AP-2, one layer up |
| AP-2c | **Window double-termination.** *(added 2026-08-01, AP-2b finding, reproduced on a real ledger.)* On the proven-race path the command is terminated twice: `window.py` appends `CAMPAIGN_COMMAND_TERMINATED` and raises `WindowError(PRECONDITION_UNMET)`; that code sits in `OPEN_WINDOW`'s `spec.refusals`, so `runner.py:502-506` calls `_terminate_refused`, whose append collides with `idx_campaign_commands_terminated_id` and escapes as a raw `WriterError`. The ledger stays correct — the second append rolls back whole — but the caller gets an exception instead of the refusal outcome. **Untested, not unreachable:** every test calls `open_window` directly while production runs through the runner, and the trigger is a genuine race for the same window. AP-2b narrowed the exposure and left this path deliberately untouched. Fix establishes exactly one owner for command termination |
| AP-3 | **`EventClassSpec` registry (code).** One typed declaration per class: name, family, operation-id policy, authority schemes, permitted and required blocks, projection mode, target table or explicit event-only, producer status. `EVENT_CLASSES`, `CAMPAIGN_CLASSES`, the authority and block matrices and the dispatch all derive from it. Behaviour reproduced unchanged. Reserved-class structure prepared but **not** activated (§5.3) |
| AP-4 | **Restore gate per §5.1** — identity, migration version and projection schema version; zero-byte guarantee on refusal. Lands before AP-5 |
| AP-5 | **Baseline collapse + 15-class cutover, atomic.** 001–008 replaced by one baseline carrying the §4 table and the §5.1 identity; admission seed per the §5.2 choice; admission table classified in the same commit (§5.4); code admission drops to 15 here and nowhere earlier. Acceptance: §5.6 exactly, plus `projection_schema_version = '4'` asserted explicitly, plus the §5.7 test set. *(added 2026-08-01, AP-1 findings: (a) `RETENTION_RECORDED` is `BLOCK_PROJECTION` with no `REQUIRED_BLOCKS` entry, so an append carrying neither permitted block still projects nothing — a residual hole in AP-1's fail-closed guarantee that this AP closes by moving the class to reserved. Verify it is closed, do not assume. (b) The `EVENT_ONLY` mode has zero members. It is the named exception the guarantee needs to be expressible, but if it is still empty at this AP it is vocabulary without a consumer — remove it.)* |
| AP-6 | **Doc sweep.** Five stale prose claims, including `FACT_SHEET.md` still saying migrations 001…005 and "10 tables / 87 columns" against the measured 20 / 218. Prose only — the classification manifest is productive backup configuration and is handled in AP-5. *(added 2026-08-01: `master.md` §6 records 77 mapped E3 files and 11,525 + 27; the tree carried 78 before AP-1 and 79 after, so the documented baseline is one measurement behind. Recapture at slice close rather than per-AP.)* |

## §7 Named consequences

**The equivalence check will show a diff, by design** (§3.3). A zero diff would mean the surgery was reproduced.

**This window closes at the first campaign start.** Every package except AP-5 could be built later at the same cost. AP-5 could not.

**Three Triangle rounds produced seven blockers each.** Round 1 hit the architecture, round 2 the ordering, round 3 the contracts. §5 exists because a stage concept that names its open contracts is finishable; one that leaves them to the executor is not.

## §8 Handoff

Fresh Leg-0 probe before the first work order. Work orders self-contained, ≤5 KiB, target instance on line 1 — the PM chat holds the concepts, and an executor reading them too pays the same context twice against a shared budget. Report channel `workspace/Info_Transfer.md`. Commits operator-only, single line, `--no-verify`, ≤72 chars.
