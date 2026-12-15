# MainHost Lifecycle — Fact Sheet

**Component:** `os_organism.EC.mainhost_lifecycle` (`os_organism/EC/mainhost_lifecycle/`)
**Purpose:** The one authority for START, STATUS, STOP and RESTART of the MainHost services of one installation (a release root or a dev lane): lifecycle decisions, the single mutation guard, the operation API and stop safety. It owns no service inventory, ownership judgement or START pipeline — those are the Bootstrap's (`EC/bootstrap/FACT_SHEET.md`).
**Fact Sheet Version:** v2.0.0
**Describes Code Version:** Lane 1 `9461ac3a28ccced294ac58e45dd85837f4111a73`
**Last Updated:** 2026-12-14
**Maintainer:** PM2 (BL-205 review stream)
**Status:** Production-Ready

---

## Interface

### Entries

Operator entries, argument grammar, `--release`, boot stops and exit codes per verb: `EC/bootstrap/FACT_SHEET.md` §2 (`os.cmd` → `python -P -m os_organism.EC.bootstrap` → `MainHostOperations(start_campaign=…).run(verb, scope)`). Library: `operations.run(verb, scope)` (verb `LifecycleVerb` or its string); `MainHostOperations` takes injected seams (observe, config, guard, start campaign, stop hooks). Rendering: `report.render_operation(result)`, pure. Decisions: `controller.py`; vocabulary: `models.py`; stop mechanism: `win_process.py`.

An empty scope is the full managed set (`controller.managed_facts`, inventory order of Bootstrap §1); an unknown identity fails closed (`controller.ScopeError`, exit class USAGE). Heavy, Ollama and the Device Agent are not managed; every result carries `heavy_unchanged` (`operations.HEAVY_UNCHANGED`).

### Operations

| Verb | Contract |
|---|---|
| STATUS | observes the full inventory (dependency evidence stays visible for a subset); reports only `READY \| STOPPED \| BLOCKED \| CONFLICT \| UNKNOWN`; takes no lock. No configuration → every service UNKNOWN, exit FAILED |
| START | runs the Bootstrap campaign under the guard; outcomes map to READY (also `ALREADY_RUNNING`), BLOCKED, CONFLICT or FAILED (`STARTUP_FAILURE`, `NOT_STARTED`). START does not tear down what a failed campaign started |
| STOP | reverse inventory order (`controller.stop_order`), per service below (`operations._stop_scope`) |
| RESTART | one held guard (`operations._restart`), in order: STOP of the scope; a **non-isolated** member not stopped → `STOP_FAILED`, no START; fresh observation — a non-isolated member not ABSENT → refused with its status as cause; exclusive-bind reuse proof for the non-isolated members only → `RESOURCE`, no START; then the START campaign over the whole scope under the held guard, with the campaign's own plan and admission rules for every member (Bootstrap §4, §9) |

**STOP per service** (`operations._stop_scope`):

| Case | What runs | STOPPED when |
|---|---|---|
| isolated member whose observation forbids mutation | nothing | never: `UNTOUCHED`, named |
| observation ABSENT and no declared stop command | nothing — short circuit, no stop mechanism and no reuse proof | at once: `ALREADY_ABSENT` |
| declared stop command (only `epoptis`) | `win_process.stop_with_command`: the lane command `stop <port> <machine file>` (pwsh 7, windowless, ≤ `STOP_COMMAND_TIMEOUT_SEC` 45 s), once even with no listener; a verified listener leaf still present 3 s later is forced by `terminate_if_same` only after the identity/ownership recheck and only while it still listens; then the reuse proof | exit 0 or 4 (`STOP_COMMAND_ORDERLY`), no listener and the port exclusive-bind reusable; a leaf forced after exit 5 is gone but not STOPPED |
| any other service | `win_process.stop_leaf`: CTRL_BREAK from a disposable console-isolated helper (never in-process), ≤ `GRACEFUL_TIMEOUT_SEC` 10 s; forced end only after re-proving the same incarnation, ≤ `FORCE_TIMEOUT_SEC` 3 s; reuse proof ≤ `RESOURCE_PROOF_TIMEOUT_SEC` 5 s (also when the leaf is already gone at discovery); the captured pane retired only while it is still itself and childless | leaf absent and the port reusable (`StopResult.ok`); an unretired pane is a warning, not a failure |

A non-isolated member not STOPPED fails STOP (`STOP_FAILED`, exit 1). An isolated member (`lifecycle.isolated`, only the Observer) never holds the others: untouched or not stopped, it is a named problem and the result is DEGRADED (`ISOLATED_NOT_STOPPED`, exit 3) — for STOP, and for RESTART when the campaign itself succeeded.

### Exit classes

`operations.ExitClass`: SUCCESS 0, FAILED 1, USAGE 2, DEGRADED 3 (`ExitClass.exit_code`).

### Refusals

| Cause | When |
|---|---|
| `BUSY` / `UNKNOWN_LOCK_OWNER` / `CREATE_FAILED` / `CLEAR_FAILED` (`guard.GuardReason`) | the guard did not grant the claim (*Guard*) |
| `REQUIRES_REOBSERVATION` | a reclaim without a fresh observation |
| `REFUSED` | an observation forbids mutation of a non-isolated member (INDETERMINATE, FOREIGN or unverified ALIVE) |
| `STOP_FAILED`, `RESOURCE`, a post-STOP status | RESTART does not start (Operations) |
| `USAGE` | an unknown verb or service identity reaching `operations.run` (the CLI refuses unknown verbs itself, exit 2) |
| `UNKNOWN` | configuration could not be loaded |

### Quick Example

```python
from os_organism.EC.mainhost_lifecycle.operations import run
from os_organism.EC.mainhost_lifecycle.report import render_operation

result = run("status")
print(render_operation(result))
print(result.exit_code)
```

---

## State

### Ownership rule

Membership (who owns a port) is judged by `EC/bootstrap/ports.judge_owner` for START, STATUS and STOP alike: Bootstrap §9 (*Port classes*, Ownership). This package adds two axes and the incarnation proof:

| Axis | Values | Rule |
|---|---|---|
| Presence | `ALIVE \| ABSENT \| INDETERMINATE` | an OS read that fails is `INDETERMINATE`, never `ABSENT`; port class `UNOBSERVED` → INDETERMINATE |
| Ownership | `EXPECTED \| FOREIGN \| UNVERIFIED` | independent of presence; `OWNER_UNKNOWN` → ALIVE + UNVERIFIED |

`controller.mutation_permitted`: INDETERMINATE refuses; ALIVE requires EXPECTED; ABSENT is permitted (convergent STOP and START). STATUS of an INDETERMINATE or UNVERIFIED service is `UNKNOWN` (exit 1). **Incarnation:** before ending a process STOP re-proves pid, create time, executable and parent on live facts (`win_process.judge_incarnation`, `StopHooks.image_of` / `receipt_of` filled from `probes.image_facts` / `probes.membership_receipt`); a pid alone identifies nothing.

### Guard

One lock file per installation, `<logs_dir>\bootstrap-campaign.lock` (`guard.LOCK_FILENAME`), JSON, created `O_CREAT|O_EXCL`; claimed by every mutating verb and by the START campaign (`EC/bootstrap/lock.py` re-exports the guard). STATUS takes no lock. The holder records pid, a process start marker, run id, verb and scope. No TTL. `LifecycleGuard.acquire`, at most two create attempts:

| # | Existing lock (decided in this order) | Result |
|---|---|---|
| 1 | cannot be created for another reason than existence (e.g. unwritable dir) | `CREATE_FAILED` naming the real OS error and path, not contention |
| 2 | vanished between create and read | create retried |
| 3 | unreadable, malformed JSON or unverifiable holder record | `UNKNOWN_LOCK_OWNER`, no reclaim |
| 4 | `classify_holder`: holder pid not live | STALE — decided **before** any marker is read |
| 5 | pid live, recorded marker empty, or current marker unmeasurable | UNKNOWN → `UNKNOWN_LOCK_OWNER`, no reclaim |
| 6 | pid live, marker differs (pid reuse) | STALE |
| 7 | pid live, same marker | LIVE → `BUSY`, no mutation |
| — | STALE | cleared once and retried (`RECLAIMED`); a clear that fails → `CLEAR_FAILED` |

After a reclaim no mutation happens until a fresh observation of the requested scope is supplied (`controller.decide_mutation`, cause `REQUIRES_REOBSERVATION`). A guard never removes a lock that is no longer its own.

| Liveness | Contract |
|---|---|
| `process_is_live(pid)` | `pid <= 0` → `False`; win32 `psutil.pid_exists(pid)` (an unrepresentable pid → `False`); POSIX `os.kill(pid, 0)` (`EPERM` → live, `ESRCH` → dead) |
| `process_start_marker(pid)` | `psutil.Process(pid).create_time()` on Windows; `""` when unmeasurable and off Windows |
| Dependency | `psutil>=6` (`pyproject.toml` `[project] dependencies`); `guard.py` imports no `ctypes` |

---

## Key Concepts

- **Installation:** one release root or one dev lane — its own guard, ownership anchor and Windows Terminal window.
- **Isolated member:** a service whose STOP never holds the others (`lifecycle.isolated`, only `epoptis`).

---

## Dependencies

**Requires:** `psutil`;
 Windows process and console APIs via `ctypes` (`win_process.py` only); `os_organism.EC.bootstrap` (`facts`, `observations`, `ports`, `planning`, `report`, `lock`; lazily `probes` for configuration and image/receipt facts, and the START campaign).
**Used By:** `EC/bootstrap/__main__.py` (operator CLI), `EC/bootstrap/campaign.py` (guard via `lock.py`).

---

## Gotchas

### Stop safety

- Only an EXPECTED, fully identified leaf is ever signalled or forced; Windows Terminal, `pwsh` and console-host processes never are (`win_process.mutation_allowed`).
- No process is ever ended by image name or by argv alone.
- **Installation separation:** the guard serializes lifecycle mutations of one installation only; production and a lane have separate locks and separate ownership anchors, so a lane's `os stop` never touches production processes (they are not its members).
- STOP is Windows-only (`win_process.py`).
- **Never `os.kill(pid, 0)` on Windows:** CPython maps signal 0 to `CTRL_C_EVENT` (`GenerateConsoleCtrlEvent`) and Ctrl+C's the whole console group; `EC/bootstrap/tests/test_lock.py` asserts `os.kill` is never reached on win32.

---

## Test/Smoke

```powershell
cd <LaneRoot>
.\.venv\Scripts\python.exe -m pytest os_organism/EC/mainhost_lifecycle -q
```

`test_win_process_windows.py` needs real Windows processes.
