# dev-lanes.ps1 — operating and recovery reference

Cold-start reference for the operator and the PM: what the controller does, what it
refuses, and how to get out of a stuck run.

**This sheet states behaviour, never policy.** `D:\Gepetto_PM\master.md` is normative
for what *may* be done; this describes what the tool *does*. Where they disagree,
`master.md` wins and this sheet is the thing that is wrong. Runtime truth is git plus
the run control state; `status` is a projection of those, never their source.

---

## 1. Command surface

    .\tools\dev-lanes.ps1 <command> [<action>] [-RepoRoot <path>] [...]

`-RepoRoot` defaults to the current directory. `-Branch` defaults to the branch checked
out in `-RepoRoot`; a parked worktree defaults to the branch it returns to, and any other
detached HEAD has no default — except for `retire`, which never guesses what it deletes.

| Command | Purpose |
|---|---|
| `status` | Read-only projection of every worktree: observed git facts, derived verdicts, and the active run. Always safe unless `-Fetch`. |
| `selfcheck` | Read-only cross-check of the status derivation against an independent plain-Git oracle. Structured facts, never console scraping. Agreement is `PASS`; a disagreement is `BLOCKED` and names the differing fact. Never fetches, never mutates, never asserts assignment or Maintenance authority. |
| `preflight` | The integration preconditions on their own, without starting anything. |
| `assign` | Create a lane branch from `origin/master` and push it with upstream. |
| `sync prepare` | Fetch and merge `origin/master` into the lane branch, without committing. |
| `sync finalize` | Commit and push exactly the sync that `sync prepare` staged. |
| `retire` | Delete a landed lane branch: leased remote delete, then local `branch -d`. |
| `park` | Detach a registered worktree at freshly proven `origin/master`. Releases occupancy; does not delete the branch. |
| `recover lock` | Re-own a run whose owner is provably gone, and stop there. |
| `recover resume` | Re-own, prove the run's state-hash binding, then **print** its continuation. |
| `recover abort` | Re-own, then restore the recorded pre-run state. |
| `integrate start` | The whole T3 ladder: prepare, run every batch this shell may run, hand off the rest. |
| `integrate elevated` | Run the handed-off batches in the shell that holds the privilege. Needs only `-RunId`. |
| `integrate continue` | Fetch for the state-hash re-read, then resume orchestration: remaining standard batches, elevated handoff if still owed, or assemble and verify. |
| `prepare` | Create the merge candidate and its candidate-bound T3 plan, hand-driven. |
| `verify` | Validate the exact bundle against the exact candidate; promote to `VERIFIED`. |
| `abort` | Undo a run that has published nothing, and prove the undo. |
| `release` | Confirm the operator's merge commit is the tested candidate; leave `master` (re-park at the new master, or switch to the recorded return branch); close the run. |

`prepare` / `verify` / `abort` / `release` are the hand-driven T3 path of `master.md`
§6.4. `integrate start|continue|elevated` drives the same ladder end to end. A run
records which entry point opened it, and only offers the matching continuation.

---

## 2. Preview and `-Apply`

`assign`, `sync`, `retire`, `park` and `recover` default to a **preview**: they print the exact
command list and one verdict per precondition, and mutate nothing. `status`, `selfcheck` and
`preflight` take no `-Apply`.

**`-Apply` re-proves every precondition itself.** The preview's verdict is never carried
over — a preview is a statement about the repository a moment ago. For `retire`,
`-Apply` *is* the operator's confirmation of intent.

The integration commands (`prepare`, `verify`, `abort`, `release`, `integrate …`) take
no `-Apply` and never will: a merge preview is the merge, and the phase model is their
safety mechanism instead.

---

## 3. Result contract

**Every terminal path** of every command ends with four lines:

```text
RESULT=PASS|FAIL|BLOCKED|ERROR
EXIT_CODE=<n>
RUN_ID=<run:...>
RECEIPT_PATH=<path-or-empty>
```

| RESULT | EXIT_CODE | Meaning |
|---|---|---|
| `PASS` | **0** | The command did what it said. |
| `FAIL` | **1** | Reserved. This tool renders no verdict, so it never returns 1. |
| `BLOCKED` | **2** | A refusal — whichever guard produced it. |
| `ERROR` | **3** | The controller itself failed; the verdict is about the tool, not the repository. |

Console colour of the `RESULT=` line (operator glance only):

| RESULT | Colour |
|---|---|
| `PASS` | Green |
| `FAIL` | Red |
| `BLOCKED` | Red |
| `ERROR` | Yellow |

Colour is console state, never result bytes. Redirected or piped runs capture the same four lines they always did.

One code per verdict, the same mapping `tools\lane-exec.ps1` speaks. **A refusal is a
refusal whichever guard caught it** — a completed preview with a blocking verdict, a
failed precondition, a wrong phase, a malformed invocation and a merge conflict all read
`BLOCKED` / `2`.

**Read the block, not the shell.** `pwsh -Command "& script.ps1 …"` collapses any
non-zero exit to `1`. The four lines survive that; the exit code does not.

`RUN_ID` names the **run** once one exists — the same id across every command of that
run — and otherwise a fresh invocation id, so a refusal is always correlatable.

---

## 4. Phase model

One active run per repository, in the git common dir, acquired by exclusive create.

```text
IDLE ─┬─ INTEGRATING ── VERIFIED ── RELEASED
      ├─ ASSIGNING ──── ASSIGN_LOCAL_CREATED_PENDING_PUSH ──── ASSIGNED
      ├─ SYNC_PREPARING ─┬─ SYNC_PREPARED ─ SYNC_COMMITTED_PENDING_PUSH ─ SYNCED
      │                  └─ SYNC_CONFLICT
      ├─ RETIRING ────── RETIRE_REMOTE_DELETED_PENDING_LOCAL_DELETE ── RETIRED
      └─ PARKING ─────── PARK_DETACHED_PENDING_CLOSE ── PARKED

  INTEGRATING · VERIFIED · SYNC_PREPARING · SYNC_PREPARED · SYNC_CONFLICT · PARKING
       └── abort ──> ABORTED ──> IDLE
```

A command invoked in an illegal phase is refused and **leaves the control state
untouched**. Terminal runs are archived out of the active slot, so the next run can
acquire while the closed one stays readable.

### Pending states, and `SYNC_CONFLICT`

A pending state means a mutation has been performed that **may already have reached the
remote**. There is no pre-run state to return to, so there is no rollback — only a
verified continuation, or escalation.

| Phase | What happened | The only way out |
|---|---|---|
| `ASSIGN_LOCAL_CREATED_PENDING_PUSH` | Branch created locally, push unproven | `assign -NewBranch <name> -Apply` again |
| `SYNC_COMMITTED_PENDING_PUSH` | Sync committed, push unproven | `sync finalize -Apply` again |
| `RETIRE_REMOTE_DELETED_PENDING_LOCAL_DELETE` | Remote branch deleted, local `-d` outstanding | `retire -Branch <name> -Apply` again |
| `PARK_DETACHED_PENDING_CLOSE` | Worktree already detached at the recorded SHA, run not yet archived | `park -RepoRoot <target> -Apply` again |
| `SYNC_CONFLICT` | The merge left conflicts for a human | Resolve by hand, then `sync prepare -Apply` — or `abort` |

`abort` is refused from the pending states and says so. `SYNC_CONFLICT` is *not*
pending — nothing is published — so it can also be aborted.

### Transitions between lanes (BL-147 AP-5d)

Every terminal state of one command is a valid start state for the next supported one,
without hand-run git. The link is the **return position** of a worktree: the branch it is
on, or — after `park` — the SHA it is parked at plus the branch it returns to, recorded in
`gepetto-park-record.json` in *that* worktree's git dir (outside the worktree; written by
`park` and by a re-parking `release`, removed when `assign` or `sync prepare` leaves the
parked position). A detached HEAD without a record, or not at the recorded SHA, is never
adopted. What moved since the park — the return branch locally, or its upstream on the
remote — is reported as `RETURN_STALE` with its recovery command and never repaired.
`-Branch` defaults to the checked-out branch, else the parked return branch, never the
literal `HEAD`.

| | From (terminal state) | Command | Ends in | Drill |
|---|---|---|---|---|
| A | `park` — parked primary | `integrate start` / `prepare` | the run records `return_position=parked`; `abort` goes back to the parked SHA, `release` re-parks at the merge commit | `test_t3_orchestration_drills::test_a_parked_primary_integrates_releases_and_retires_without_hand_run_git`, `::test_abort_from_a_parked_run_returns_to_the_parked_position`, `test_park_drills::test_a_parked_primary_is_integration_eligible` |
| B | `park` | `assign` | new lane branch; park record consumed, the run records the parked-from branch | `test_assign_sync_drills::test_assign_from_a_parked_worktree_consumes_the_park_record` |
| C | `park`, or any detached HEAD | `sync prepare` | parked + record's branch: restored (`switch`) and synced; otherwise refused with one reason: `SYNC_REASON: DETACHED`, `DIRTY`, `BEHIND_UPSTREAM`, `NOT_CHECKED_OUT`, `RETURN_STALE`, … | `test_assign_sync_drills::test_a_parked_worktree_is_restored_and_synced_without_hand_run_git`, `::test_a_refused_sync_names_one_distinct_reason`, `::test_a_return_branch_that_moved_on_the_remote_is_reported_not_repaired` |
| D | `park`, then `origin/master` advances | `retire` | retired: containment **and** `branch -d` measure one basis, `origin/master` (`branch --set-upstream-to=origin/master` before `-d`); not contained → refused, never `-D` | `test_park_drills::test_park_then_master_advances_then_retire_needs_no_hand_run_git`, `test_retire_recover_drills::test_a_stale_head_no_longer_refuses_a_proven_retirement` |
| E | `release` | `integrate` / `retire` | `master` is never left checked out, so the next preflight is free and the integrated lane retires from the re-parked worktree | `test_t3_orchestration_drills::test_a_parked_primary_integrates_releases_and_retires_without_hand_run_git` |
| F | `release` onto a return branch that is not the target | — | back on that branch; `RETURN_SYNC: REQUIRED` and the `sync prepare` command when it lacks the new master — reported, not repaired | `test_t3_orchestration_drills::test_release_returns_to_a_foreign_return_branch_and_reports_it_stale` |
| G | `park` from a detached HEAD | `abort` (from `PARKING`) | closed where it stood; no branch reoccupied, no record written | `test_park_drills::test_park_from_detached_then_abort_closes_where_it_stood`, `::test_abort_from_parking_closes_without_moving_head` |

No phase was added: every row above ends in a phase of the diagram, and every pending
state keeps its only way out.

---

## 5. Freshness

Remote-relative verdicts (`SYNC_REQUIRED`, `RETIREMENT_ELIGIBLE`, `UPSTREAM_STATE`,
`CONTAINS_ORIGIN_MASTER`) are only as good as the last fetch.

- `FETCH_EVIDENCE` reports `FETCH_HEAD`'s stamp and age; `REMOTE_BASIS` is `PROVEN` or
  `UNPROVEN`.
- With no fetch evidence, every remote-relative verdict is printed
  **`(UNVERIFIED_FRESHNESS)`**. The verdict is still computed; it is simply not trusted.
- `status -Fetch` performs exactly one mutation, `fetch --prune <remote>`, and stamps it.
- **`-Fetch` is refused while a run is non-IDLE** and the refusal is the answer
  (`BLOCKED`/2): a fetch would move `origin/master` under proofs the run already
  recorded. The run-bound state is shown instead.
- `park -Apply` also fetches, so **any non-IDLE run blocks park** before that fetch.
  Policy refusals (unregistered worktree, dirty porcelain, merge/rebase/in-progress
  Git, non-IDLE) are `BLOCKED` and mutate nothing. Fetch/resolve/checkout operational
  failure is `ERROR`.

Freshness is never implied. A fetch that ran is evidence; elapsed time is not.

---

## 6. Recovery

`recover` re-owns a run and **routes**; it never performs the routed operation. The
continuation is printed and run separately, so it keeps its own full guard pass.

**When to reach for it:** the run's owning process is gone (crash, closed window,
reboot) and a command refuses because a run is already active.

| Entry point | What it proves before acting |
|---|---|
| `recover lock -Apply` | Owner triple (pid + host + process start time) proven gone **and** live git matches the recorded merge/index class. |
| `recover resume -Apply` | The above, plus the run's own state-hash binding still holds. Prints the continuation. |
| `recover abort -Apply` | The above, and the run has published nothing (§4). Then the `abort` contract. |

Elapsed time is **never** evidence. An owner that cannot be proven gone is a refusal,
not a default — and so is an owner that is still running.

Run `recover lock` with no `-Apply` first: it prints the owner verdict, the live git
residue, and which recoveries this phase actually has.

A pre-BL-129 flat lock file is never silently ignored or discarded; `recover lock`
migrates it by name.

---

## 7. `abort`

`abort` is not journal deletion. For integrate/sync it runs `git merge --abort` (tolerated
when no merge is open), switches to the **recorded** return branch, then **proves** the
tip equals the recorded pre-run SHA and the worktree is clean. Only then is the run
closed and archived. An integrate run opened from a parked worktree returns to the
**parked SHA**, detached, and proves that instead.

Park abort is the exception: it is valid only from `PARKING`, before the detach, and it
closes the run **without** switching back onto the vacated branch. After detach,
`PARK_DETACHED_PENDING_CLOSE` is pending — `abort` is refused; `park -Apply` on the same
`-RepoRoot` proves clean detached HEAD at the recorded SHA and closes.

Any failure of that proof leaves the control state in place and returns `BLOCKED` — the
state a recovery needs to still be able to read.

---

## 8. Documented boundaries

Real limits, so nobody discovers them at 2 a.m.

- **`park` detaches; it does not delete.** `-RepoRoot` must be a registered non-bare
  worktree. The target ref is fixed `origin/master`. There is no worktree/target-ref
  parameter and no `-ForceActive`. Re-parking a worktree already detached at the
  freshly fetched `origin/master` is idempotent `PASS` and keeps the recorded return
  branch. A parked primary is integration-eligible (§4, A); a detached HEAD the tool did
  not park is not, and `park -Apply` is the fix. `retire` stays occupancy-detection-only
  and never auto-parks.
- **A WO that changes T3 planning runs `-m process` in its inner loop** (BL-138 AP-10
  WO-D). The drills that exercise the orchestration this controller drives —
  `Gepetto/E3/tests/test_t3_orchestration_drills.py`, the `integrate start | elevated |
  continue` paths of §9 — are `process`-marked, and neither a module-scoped T0 loop nor
  a development Full-pytest batch (which runs `-m "not live and not process"`) reaches
  them. Left to the gate, a T3 planning defect surfaces during an integration run, which
  is the one place recovery costs a controller abort.
- **`retire` is grammar-only.** It refuses any branch that does not match
  `Lane<n>_<Type>_BL<number>_<Name>`. Branches created before that grammar existed are
  **explicit PL manual work** — the tool will not delete them, by design.
- **Development-gate elevated batches still carry seven values.** `tools\lane-exec.ps1`
  needs `-Gate -Lane -CanonicalPython -EvidencePlanPath -BatchId -AttestationOutput
  -ExecutionOwner`. The D9 handoff removes transported values from the **T3 integrate**
  path only, because it is bound to a run's control state and a development gate has no
  run.
- **The wrapper owns the basetemp, and the map is separated per gate, lane and
  privilege.** Verified against the live `tools\lane-exec.ps1`:

  | gate | basetemp |
  |---|---|
  | `T0` | `D:\Temp\pytest-scoped-lane-<Lane>` |
  | `T1` | `D:\Temp\pytest-exec-t1-lane-<Lane>` |
  | `T2` | `D:\Temp\pytest-exec-t2-lane-<Lane>` |
  | `NoTest` | none; `PYTEST_ADDOPTS` untouched |

  An **elevated** caller gets the same name with `-elevated` appended. T1 and T2 have
  had separate leaves since BL-138: the wrapper *deletes* the leaf before the run, and
  a shared name meant a T1 child could delete the tmp tree of a suite running under T2.
- **T0 now gets `-n auto` when the command targets a whole tree (D12, BL-138 AP-6).**
  Every one of the 35 archived gate receipts ran parallel; the 319–461 s "serial suite"
  figures came from **T0** commands, which no receipt records. T0 is caller-selected, so
  its policy is a heuristic over `-Command` and the wrapper **says which way it went** on
  a line of its own:

  | `-Command` targets | `-n auto`? |
  |---|---|
  | a directory (`… pytest Gepetto\M2 -q`) | **yes** |
  | more than one path | **yes** |
  | no path at all (`… pytest -q`) — pytest collects the whole rootdir | **yes** |
  | a single file | no |
  | a single node id (`file.py::TestX::test_y`) | no |
  | an explicit `-n` / `--numprocesses` / `-p no:xdist` | no — the caller has decided |
  | not a pytest command | no |

  **`-Command` is never rewritten.** The wrapper already owns `PYTEST_ADDOPTS` for T0
  (that is where the basetemp goes), so this adds one token to a variable the script
  already writes. A path is resolved against the lane root when it exists on disk and
  read lexically when it does not, so one command decides the same way in a full lane
  and in a disposable one. T1/T2 are untouched: they forbid `-Command` outright, so
  their xdist policy still has exactly one authority.
- **The gate total is printed above the result block, never inside it.**
  `[*] Gate total: <n> s` is the wrapper's own wall clock — it also covers provenance,
  shell resolution and basetemp removal, which no batch owns, so it is deliberately not
  any batch's time. It is uncoloured and wrapped in `try`, because the exit path it
  lives on is reachable from the very first argument refusal: a gate total that cannot
  be taken is simply not taken, and the four block lines are unaffected. For a
  plan-bound run it is also persisted against the `RUN_ID`; for T0/NoTest it is printed
  only.
- **`PYTEST_XDIST_AUTO_NUM_WORKERS` is not guarded by the wrapper.** The wrapper refuses
  an inherited `PYTEST_ADDOPTS`, but nothing refuses this variable, and it overrides
  `-n auto` outright. Provider children are protected only **incidentally**, by the
  `PYTEST_XDIST_` prefix sweep in `member_coverage.provider_environment`, whose stated
  purpose is a different one (never inheriting an outer worker id). A T0 `-Command`
  child is not protected at all. Clear it if a run's worker count ever looks wrong.
- **`release` leaves master itself.** A parked run, or one whose return branch is the
  integrated target, is re-parked detached at the merge commit; any other run returns
  to its recorded return branch. The switch precedes the close, so a refused switch
  leaves the run `VERIFIED` and `release` can simply run again.
- **Every external call is bounded** (`$DRIVER_TIMEOUTS`, `dev-lanes.core.ps1`): local
  git 120 s, network git (`fetch`, `push`, `ls-remote`, `pull`) 300 s, python children 600 s,
  one T3 batch 5400 s (its provider bound of 3600 s fires inside the child first).
  Expiry kills the whole process tree, never writes the control state, and names the
  phase the run is still in with `status` / `recover resume` as the way on.
- **`selfcheck` is a cross-check, not an authority.** It compares the production status
  derivation with an independent plain-Git derivation and stops at technical Git/controller
  facts. It does not fetch, does not mutate, and does not infer or assert PM assignment,
  BL ownership, Maintenance authorization, or operating-mode policy. A named disagreement
  is `BLOCKED` / 2, never `FAIL`.
- **The dependency guard follows each world's declared `maintenance_required`** (BL-147
  AP-X). `preflight`/`prepare` refuse `UNDECLARED_DEPENDENCY_MAINTENANCE` when a
  non-`Maintenance` branch touches a contract file of a world that requires it: root
  `pyproject.toml`, `uv.lock` and `.python-version`, and the same three under
  `Gepetto/EC/device_agents/`. The Assessment world (`Gepetto/E3/assessment/`) declares
  `maintenance_required=False` (`dep_surface.DEPENDENCY_WORLDS`, restated independently
  in the `selfcheck` oracle). Its contract files still show as touched (`~`) but never
  refuse, so an Assessment-only dependency change is an ordinary BL. What keeps a
  shared-package move MX is the lock-parity tripwire
  (`test_dep_surface.py::TestWorldLockParity`): a shared package moved in either lock
  alone is red until both worlds agree.
- **The controller never commits or pushes on the integration path.** The merge commit,
  the master push and `release` stay human — that is the accountability point.

---

## 9. Candidate-bound integration, end to end

The order matters: **after `integrate start` no file may change, of any kind.** The
candidate is a fingerprint of the staged tree, and every receipt is bound to it.

**1 — commit and push the last change**

```powershell
cd D:\Gepetto_Os
git add -A
git commit -m "<type>(<scope>): <subject>"
git push
```

**2 — confirm `status` projection: clean, level, idle**

```powershell
cd D:\Gepetto_Os
.\tools\dev-lanes.ps1 status -RepoRoot D:\Gepetto_Os
```

`WORKTREE_STATE: CLEAN`, `UPSTREAM_STATE: LEVEL`, `PHASE: IDLE`. `status` derives WORKTREE_STATE; there is no separate `git status --porcelain` Golden-Path step. `integrate start` independently re-proves a clean worktree in binding preflight.

Controller-owned Python children (provenance, dep_surface, T3) are launched through `Invoke-CanonicalPython`, which prepends the lane root on the child's PYTHONPATH and restores the parent environment afterwards. No manual `$env:PYTHONPATH` bootstrap.

**3 — start the run**

```powershell
cd D:\Gepetto_Os
.\tools\dev-lanes.ps1 integrate start `
    -Branch <lane branch> `
    -OutputRoot D:\Temp\gepetto-t3 `
    -ExecutionOwner "PL/Operator"
```

It prepares, then runs every batch this shell's measured privilege authorizes. If the
plan has no elevated batch it goes straight to `phase: VERIFIED` — skip to step 6.

**4 — the elevated handoff, if the run pauses**

It stops at `phase: INTEGRATING (paused …)` and prints one line starting
`ELEVATED_COMMAND=`. Open an **elevated** PowerShell and paste everything after the `=`,
verbatim. Its only value is the run id; the resolved arguments printed beneath it are
display-only.

```powershell
& 'D:\Gepetto_Os\tools\dev-lanes.ps1' integrate elevated -RepoRoot 'D:\Gepetto_Os' -RunId run:<id>
```

Read the verdict from `RESULT=` / `EXIT_CODE=`, not from the shell (§3).

**5 — finish, back in the standard shell**

```powershell
cd D:\Gepetto_Os
.\tools\dev-lanes.ps1 integrate continue -RepoRoot D:\Gepetto_Os
```

**6 — `phase: VERIFIED`, then the human tail**

```powershell
cd D:\Gepetto_Os
git commit --no-edit
git push origin master
git tag -a <tag> -m "<message>"
git push origin <tag>
.\tools\dev-lanes.ps1 release -RepoRoot D:\Gepetto_Os
```

Tag **before** `release`: until then `HEAD` is the merge commit. `release` moves `HEAD`
itself and prints `RETURN_POSITION:` — re-parked detached at the merge commit (a parked
run, or one whose return branch is the integrated target), otherwise on the recorded
return branch (`dev-lanes.integrate.ps1:552-563`, §8). There is no `git switch` step
after it; one would undo a re-park. `release` reads the branch from the run, not from
`-Branch`.

`release` refuses unless `HEAD` is a merge commit whose parents are the master this run
tested and the target tip it merged, and unless the tree still matches the verified
candidate fingerprint.

**Batch order and evidence files.** The controller runs every STANDARD batch first, one
after another; only then does it collect the elevated batches still without a receipt and
pause with `ELEVATED_COMMAND=` (`dev-lanes.integrate.ps1:891-933`). `integrate elevated`
runs those serially. Elevated and standard batches are **not** run in parallel, and the
driver does not support starting the elevated shell early. Each T3 batch writes its receipt,
`<receipt>.output.txt` and the `<receipt>.timing.json` sidecar
(`Gepetto/E3/quality/integration.py:793-800`); the run's total is accumulated into the
timing store (`integration.py:1159`, `close_run`). **T3 writes no closure report**: the
`<receipt>.closure.json` and the printed closure table come from `tools\lane-exec.ps1` at
the close of a development gate (`lane-exec.ps1:472-482` → `gate_timing --close
--sidecar`) only.

**If anything goes wrong before the merge commit:** `abort` (§7). After it: the run is
`RELEASED` or the pending-state rules apply (§4) — never roll a published mutation back
by hand.
