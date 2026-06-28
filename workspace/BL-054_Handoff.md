# BL-054 — Handoff (Database Resilience & Reconstructability)

**Branch:** `feature/bl-054` · **Updated:** 2026-06-28 · **Purpose:** drop-in entry point for a new
chat. Copy this whole file into the new session. It carries the working rules + the remaining-work
map; the **state SSOT is the concept §0** (`workspace/BL-054_Database_Resilience_and_Reconst.md`),
which this points back to rather than duplicating.

---

## Bootstrap (working rules — read first)

- **Repo:** Gepetto OS at `D:\Lab` (Python + SQLite). Active branch `feature/bl-054`.
- **File ops:** ALL reads/writes in `D:\Lab` go through **gepetto-access** (`access_read*`,
  `access_edit` with snake_case `old_text`/`new_text`, batch 3–5 edits/call, `access_write` for new
  files). `fs-local` only as fallback. Never use container `create_file` for repo files.
- **Git:** **git-local is read-only**; **Mirko executes every commit/push**. Claude supplies a
  ready-to-run `git add` + `git commit --no-verify -m "type(scope): description"` (single line) and
  does not ask "shall I commit?".
- **Tests:** Claude **cannot run tests**; Mirko runs and reports. The **commit gate = full suite
  green**, command verbatim:
  `.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests -v --basetemp=C:\Temp\pytest-gepetto`
  (module runs need `$env:PYTHONPATH = "D:\Lab"`).
- **Mirko does not read code** → describe at behavior level, no diffs/code dumps in chat.
- **Language:** German prose in chat; English in code, commits, docs.
- **Triangle:** for ARCH/CROSS decisions Claude writes a complete standalone chat response (IST,
  options, consequences, stance, probe); Mirko relays it verbatim to ChatGPT/Gemini. They can read
  code, Mirko cannot.
- **AP rhythm:** mini-IST (read-only) → hard stop (findings + stance + open decisions) → Triangle
  where ARCH/CROSS → edits → full suite → commit. σ-Pivot: no infrastructure without an active
  consumer in the same commit.
- **Proactive pushback wanted** when a premise is wrong, even after a stated decision.
- **SSOT docs:** `workspace/BacklogMaster.md` (BL-0xx items), `workspace/master.md` (strategic
  sequence), `workspace/BL-054_Database_Resilience_and_Reconst.md` (this BL's concept; **§0 = current
  state**).

---

## BL-054 status (one line + pointer)

**Green & committed:** L0 identity, L1 seed + structural export gate, snapshot primitive, L2
detection (`classify`), L3 repair (`recover` CLI, Option A exact-version restore), resilience policy,
the A1 policy-disposition fix. **For the authoritative current state read concept §0** — do not
restate it elsewhere. BL-054 closes **complete**, not partially merged: the full chain below must be
green and the *automatic* bar (B2) satisfied before the single `--no-ff` merge.

**Split out to BL-079** (depends BL-062): the owner-semantic **detectors** — `cross_db_fk`,
`required-singletons`, `data_drift`, `owner-invariants`. They validate against the client topology /
identity contract BL-062 defines; not BL-054 work. (Was A4 + B1 in the earlier agenda.)

---

## Part A — planned work packages (in order)

- **A1 — AP-1e export gate §6: DONE.** The structural validate-before-overwrite gate
  (`integrity_check`, internal `foreign_key_check`, schema-version, min-row + `--force`) was already
  built in `seed_validation.py`. The required-singletons part is owner-semantic → BL-079. Nothing
  left here.
- **A2 — DONE (write-surface guard).** AST raw-call drift-sensor + structural seed-refresh contract
  (`test_registry_write_surface_guard.py`): per-method origins — facade-backed CRUD/status via
  `RegistryTooling`/`RuntimeLifecycleStore`, self-validating ui_values/bounds direct from their owner
  (S2 profiles API / Assessment Center). The guard found the single direct writer (profiles
  ui_values), sanctioned-by-design (doubly validated), not a bypass.
  **Unblocks B3:** the durable-curated write set is now defined (`RAW_WRITE_METHODS` classification in
  `store.py`: ui_values/bounds curated, status transient). Rationale + import-inversion mechanism note:
  concept §0.
- **A3 — manual `snapshot --db <n>` producer.** A CLI command that writes a verified
  **current-version** snapshot on demand. Fills the steady-state snapshot-restore arm that the
  pre-migration hook structurally cannot (temporal paradox), so `recover`'s snapshot precedence has
  something to restore from in steady state. Mechanics decided (Open-Topic floor). DoD: writes a
  verified current-version snapshot; `recover` restores from it; retention respected; tests.
- **A5 — AP-7 close / merge.** Golden-path docs, consolidated live-smoke, reconcile concept §1–§13
  prose with §0, fold the frozen snapshot-trigger principle (below) into the concept, single
  `--no-ff` merge. Depends on everything else including the replanned Part B.

*(A4 cross_db_fk detector → moved to BL-079.)*

---

## Part B — open points (replan into APs before close)

Each needs its open question settled + classified + Triangle where ARCH/CROSS, then becomes a
concrete AP inside BL-054.

- **B2 (keystone) — the *automatic* trigger.** `recover` is CLI-only by design today; the closing
  bar ("*automatically* detects and repairs") needs detect→repair to run without manual action. No
  service-boot path exists yet. **Settle:** does BL-054 build a minimal service-boot / startup hook
  (or worker-loop hook / scheduled job) that runs `recover_database` automatically? Per the bar, it
  should. **Consumer = the already-built `classify → recover` machine (L2/L3, live & committed)** — B2
  has a real, same-BL consumer; do **not** scope or justify it around BL-079. *(Forward-looking only:
  BL-079's cross-DB scan sits behind BL-062 (IDEA) and does not exist; if it is ever built, this same
  auto-trigger hook would be its natural caller — but that is not a B2 dependency.)* **Triangle.**
- **B3 — automatic snapshot producer (periodic / curation-triggered).** A3 is the manual floor;
  "automatically creates a backup" wants the producer to run on its own. **Settle:** curation-event
  hook (gated on A2's write-surface closure) vs. periodic (host module owns the schedule — **never** a
  persistence-owned scheduler) vs. both. The trigger must key on **durable-curated writes only**
  (`client create`, `policy update`, `profile edit`) — never transient writes, or the snapshot dir
  becomes a landfill.
- **B4 — restore-then-migrate (repair-quality refinement).** Currently deferred (Option A =
  exact-version). **Settle:** relax so a `snapshot_version < expected` candidate is restored then
  migrated forward, or keep exact-version-only. Needs two safeguards before it is safe: snapshot-age
  transparency, and a precedence rule vs. the committed seed (a weeks-old migrated snapshot vs. a
  recent seed — which wins?).

### FROZEN architecture principle (constraint on B3 — do not relitigate)

Snapshot **generation** and structural **detection** are separate axes and must **never** be coupled.
An automatic snapshot is permissible only off an *intended* event whose validity is known in advance
(a deliberate curation write). **Unexpected** structural drift is always **fail-closed** (AP-5's
`schema_drift`), **never** a snapshot — snapshotting an unexpected change persists corruption/tampering
permanently ("poisoning the well"). Already-settled and not reopened: manual CLI = floor (A3);
unexpected-drift-triggered snapshot = rejected non-goal; governance snapshot-restore = yes under the
universal safety clause, governance seed = no in v1; AP-6 uses exact-version (restore-then-migrate =
B4).

### Pre-close decision checklist (final Triangle round, AP-7-adjacent)

1. Curation-event snapshot hook: yes / no / later — and its A2 precondition status.
2. Periodic snapshots: yes / no / later — and which host module carries the schedule.
3. Restore-then-migrate (B4): enable / not — with age + precedence-vs-seed safeguards if enabled.
4. B2 automatic trigger: which mechanism, built where.

---

## Process

1. Execute **Part A** in order (A2 → A3 → A5-prep), each with the AP rhythm.
2. **Replan Part B** (B2 keystone first — it likely resolves BL-079's scan consumer too); classify,
   Triangle the ARCH/CROSS items, emit concrete APs into BL-054.
3. Execute the replanned B-APs.
4. **AP-7 close:** golden path, consolidated live-smoke, concept §1–§13 reconcile + fold in the frozen
   principle, single `--no-ff` merge — only when the whole chain is green and B2 satisfied.

**Next concrete step:** A2 scope-fence decision (mini-IST on the registry write surface), **or** open
the B2 architecture round if you'd rather settle the keystone first.
