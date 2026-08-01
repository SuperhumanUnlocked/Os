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

**One truth for the admitted class list — static SQL, decided 2026-08-01.**

`MigrationRunner` reads static `NNN_*.sql` files; baseline SQL cannot import the Python `EventClassSpec` at runtime. Two options existed: a generator producing the seed as a checked-in artifact with CI proving regeneration yields no diff, or a deliberately independent SQL list with a conformance check demanding exact equality against the admitted specs.

**The static list is chosen.** A generator derives both sides from one source, and a check comparing two derivations of one source asserts nothing — AP-3b deleted seven assertions that had failed exactly that way. The check "code declares X, the database admits X" is only worth running while the two arrive independently.

No runtime synchronization in either direction.

### §5.3 The 15-class cutover is atomic

Removing the two producerless classes from code admission while fresh databases still admit 17 leaves the conformance suite red or artificially excepted — a work package that is not independently correct. Code admission, baseline seed and database admission change in **one** commit, and `RESERVED ∩ ADMITTED = ∅` activates at that cutover.

### §5.4 Admission table lifecycle

Settled before the baseline is written: it is **ledger metadata, not a projection** — its own table set, never `PROJECTION_TABLES` · migration-owned, immutable outside the append path · **fully listed in `classification_manifest.yaml`**, which classifies every persistent ledger column and would otherwise block export · part of backup and restore · preserved, not rebuilt, on projection rebuild · a class row that events have referenced is never physically removed; future deactivation uses an admission status or a new baseline, never an FK-breaking delete.

### §5.5 Error taxonomy — responsibility split

The generic writer knows neither command preconditions nor every projection's uniqueness rules, so it cannot prove a stale command. Therefore: **writer** performs explicit class and projection admission before insert; anything else it cannot classify becomes `LEDGER_INTEGRITY_ERROR`. **Campaign runner** checks command preconditions and idempotency anchors; `COMMAND_STALE` originates only there. **Projection conflicts** raise structured `ProjectorError`s at their bindings. SQLite exception text is never parsed as business taxonomy.

### §5.6 Permitted-difference list — frozen here, not discovered later

The acceptance rule for the collapse must not be written after the diff is seen. **AP-5a consumed items 3 and 4** (projection version set directly; `subjects` quoted-name artifact normalized) — they are no longer deltas, they are the baseline. AP-5b compares against the AP-5a baseline, and its permitted functional deltas are:

1. enumerating CHECK → admission foreign key
2. 17 → 15 admitted classes
3. baseline identity fields added (§5.1)

Plus exactly one permitted **textual** delta: the `-- F-2:` comments reproduced verbatim into the baseline by AP-5a carry the phrase "Never written by this AP", which no longer refers to anything there. AP-5a could not reword it — that would have been a textual difference it forbade.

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
| AP-5a | **Baseline reproduces today's schema.** One baseline file replaces 001–008 and builds the current schema exactly: 17 admitted classes, enumerating CHECK retained, `projection_schema_version` set directly to `'4'`. Acceptance: **zero functional difference** — only the surgery artifacts of §5.6 items 4 (normalized `subjects_rebuilt` naming) may differ, compared over `sqlite_schema` **and** the structured pragmas. Nothing intended changes here |
| AP-5b | **The intended changes, atomic.** Admission table + foreign key replacing the CHECK; baseline identity per §5.1 with `EXPECTED_SCHEMA_EPOCH` set and AP-4's absence test re-cut; 15-class cutover across code admission, baseline seed and database admission in one commit (§5.3); admission table classified in `classification_manifest.yaml` in the same commit (§5.4); `EventClassSpec` gains self-validation so a mistyped policy field is refused at declaration rather than caught downstream. Admission seed per §5.2 — **the static-SQL option is chosen** (operator ruling 2026-08-01): a generator would derive both sides from one source and make the conformance check vacuous, which is exactly what AP-3b just deleted seven assertions for. Acceptance: exactly the §5.6 deltas and no others, plus the §5.7 test set. **The committed baseline export must be regenerated** — it will differ by the epoch row |
| AP-5c | **Retire the pre-collapse data.** After AP-5b is green: delete the live ledger, its local backups, and `Lab.evidence/llmac-evidence/` entire — bundles, identity migrations, outbox, reclassifications. These are ledger-coupled in both directions; emptying one and keeping the other leaves dangling references that the tree-agrees-with-ledger invariants will refuse. **`Lab.evidence/harvest/` is NOT deleted** — it is manually authored research and the raw init logs of the pre-runs, not reproducible without model starts (fenced until W8), and the only basis for the parser fixtures W8 needs. Verify first that no test reads from `harvest/`. Last step of the slice, never before AP-5b: until then the old ledger is still a reference; after it, AP-4's gate proves it unusable |
| AP-5d | **Two AP-5c findings.** *(added 2026-08-01.)* (a) `data/snapshots/` holds four pre-collapse framework snapshots stamped v5/v5/v6/v7, 3.6 MB. AP-4's gate already refuses every one — they are exactly the unrestorable archive this slice removes. Prove the refusal, then delete. AP-5c correctly left them: the packet named the ledger and its sidecars, and snapshots are neither. (b) **`tests/e3/test_cli.py::TestDispatch::test_status_no_longer_routes_through_the_driver` writes into the real `D:\Lab.evidence`.** It calls `cli.main` directly instead of through the file's own `run()` helper, so `cli.resolve_root` is never patched and the status handler reaches `load_config()` → `store.ensure_layout(...)` on the machine's configured root (`cli.py:1141-1147`). One unpatched test, one file. The estate already guards against exactly this elsewhere (`test_llmac_run_ps1.py:178`). Fix the test — production resolution is not touched — and **the durable deliverable is a guard that fails the suite when the real evidence root is touched**, so the next leak cannot be silent |
| AP-6 | **Cleanup and doc sweep.** (a) Assertions the slice made vacuous: AP-5b's `EventClassSpec` self-validation now rejects at declaration the same perturbations four kept assertions used to catch — K1 (schemes non-empty and known), K2 (permitted blocks are real blocks), the operation-id partition covering `EVENT_CLASSES`, and the mode-is-known half of `test_every_admitted_class_carries_exactly_one_mode`. Coverage moved to `TestSpecSelfValidation`, it did not disappear. Re-run the perturbation method across the estate rather than trusting this list. Cross-field policy (family↔mode, required⊆permitted) is deliberately **not** in self-validation so the five assertions catching it stay meaningful — do not remove those. (b) Two test names left wider than what they assert after AP-3b: `test_the_matrix_covers_every_class` no longer checks coverage, `test_every_class_has_a_permitted_block_entry` no longer checks entries. (c) Stale prose — re-derive the set against the current tree rather than working from an older list; `FACT_SHEET.md` claiming migrations 001…005 and "10 tables / 87 columns" against a measured 21 tables is one of them. `master.md` baselines are recaptured at slice close, not here |

## §7 Named consequences

**The equivalence check will show a diff, by design** (§3.3). A zero diff would mean the surgery was reproduced.

**This window closes at the first campaign start.** Every package except AP-5 could be built later at the same cost. AP-5 could not.

**Three Triangle rounds produced seven blockers each.** Round 1 hit the architecture, round 2 the ordering, round 3 the contracts. §5 exists because a stage concept that names its open contracts is finishable; one that leaves them to the executor is not.

## §8 Handoff

Fresh Leg-0 probe before the first work order. Work orders self-contained, ≤5 KiB, target instance on line 1 — the PM chat holds the concepts, and an executor reading them too pays the same context twice against a shared budget. Report channel `workspace/Info_Transfer.md`. Commits operator-only, single line, `--no-verify`, ≤72 chars.
