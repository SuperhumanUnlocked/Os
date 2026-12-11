# MainHost Lifecycle — Fact Sheet

**Component:** os_organism.EC.mainhost_lifecycle
**Path:** `os_organism/EC/mainhost_lifecycle/`

## Purpose

The one authority for START, STATUS, STOP and RESTART of the MainHost services of
one installation (a release root or a dev lane). It holds the typed observation
and state vocabulary (`models.py`), the pure decisions (`controller.py`), the
single mutation guard (`guard.py`), the operation API (`operations.py`), the
operator rendering (`report.py`) and the Windows stop mechanism (`win_process.py`).
It owns no inventory of its own and no START pipeline: the inventory is
`EC/bootstrap/facts.py` `SERVICE_FACTS`, and START runs the Bootstrap campaign.

**Managed scope** is exactly the `SERVICE_FACTS` identities, in inventory order:
`access`, `router`, `workerbee`, `m2`, `caddy`, `epoptis` (`controller.managed_facts`).
Heavy, Ollama and the Device Agent are not managed; every result carries
`heavy_unchanged` ("HelperHost Heavy lifecycle is unchanged").

## Entries

| Entry | Path |
|---|---|
| Operator | `bin\os.cmd start\|status\|stop\|restart [<service> …]` → `python -m os_organism.EC.bootstrap` (`EC/bootstrap/__main__.py`) → `MainHostOperations(start_campaign=…).run(verb, scope)` |
| Library | `operations.run(verb, scope)`; `MainHostOperations` takes injected seams (observe, config, guard, start campaign, stop hooks) for tests |
| Rendering | `report.render_operation(result)`: pure, starts and stops nothing |

An empty scope is the full managed set; an unknown identity fails closed
(`ScopeError`, exit class USAGE). Before `start` and `restart` the Bootstrap entry
checks the release identity and the productive state root; a failed check stops
with exit 1 before anything is locked, stopped or spawned.

## Ownership rule (as implemented)

A port holder is this installation's service only when `ports.judge_owner`
(used by start, status and stop alike; `win_process.judge_incarnation`) proves it:

- the declared owner signature (either package spelling) is carried by the port
  holder or by its direct parent (the venv launcher), the parent counting only
  while the relation is proven (parent pid, and it started no later);
- that process's real executable is a known image of this installation: under
  `<ProdRoot>\releases\<tag>\` for a release, or under the lane root;
- for a lane's Observer, whose binary lives outside the lane, membership is the
  build receipt beside the observed binary;
- no installation, no signature or missing evidence → `UNKNOWN`; a signature
  carried by neither → `FOREIGN`. Never argv0, never a path that merely lies
  below the anchor.

Presence (`ALIVE | ABSENT | INDETERMINATE`) and ownership
(`EXPECTED | FOREIGN | UNVERIFIED`) are separate axes. `mutation_permitted`:
INDETERMINATE refuses, ALIVE requires EXPECTED, ABSENT is permitted (convergent
STOP and START). An OS read that fails is `INDETERMINATE`, never `ABSENT`.

## Guard

One lock file per installation, `<logs_dir>\bootstrap-campaign.lock`
(`guard.LOCK_FILENAME`), claimed by every mutating verb and by the START campaign.
STATUS takes no lock. The holder records pid, a process start marker, run id,
verb and scope. Staleness has no TTL:

| Holder | Verdict | Result |
|---|---|---|
| pid absent | STALE | reclaim (`RECLAIMED`) |
| live pid, start marker differs | STALE (pid reuse) | reclaim |
| live pid, same marker | LIVE | `BUSY`, no mutation |
| unreadable holder or identity not provable | UNKNOWN | `UNKNOWN_LOCK_OWNER`, no reclaim |

After a reclaim no mutation happens until a fresh observation of the requested
scope is supplied (`decide_mutation`, cause `REQUIRES_REOBSERVATION`).

## Operations

- **STATUS** observes the full inventory (so dependency evidence is visible for a
  subset) and reports only `READY | STOPPED | BLOCKED | CONFLICT | UNKNOWN`; no
  configuration → every service UNKNOWN, exit FAILED.
- **START** runs the Bootstrap campaign under the guard; campaign outcomes map to
  READY (also `ALREADY_RUNNING`), BLOCKED, CONFLICT or FAILED (`STARTUP_FAILURE`,
  `NOT_STARTED`).
- **STOP** works in reverse inventory order. A service with a declared stop
  command (the Observer: its lane command `stop <port> <machine file>`, at most
  45 s) is stopped through it; the others through `win_process.stop_leaf`:
  CTRL_BREAK from a disposable console-isolated helper (never in-process), up to
  10 s; then a forced end only after re-proving the same incarnation
  (pid + create time + executable), up to 3 s; then an exclusive-bind proof that
  the port is reusable, up to 5 s; then the captured pane retired only while it is
  still itself and childless. An absent service is `ALREADY_ABSENT`.
- **RESTART** is STOP then START; START is refused after an unresolved STOP
  (`STOP_FAILED`) or when the port is not proven reusable (`RESOURCE`).
- **Isolated members** (`lifecycle.isolated`; today the Observer): one whose
  observation forbids mutation is left `UNTOUCHED` without refusing the others;
  the result is then DEGRADED (`ISOLATED_NOT_STOPPED`).

Exit classes (`operations.ExitClass`): SUCCESS 0, FAILED 1, USAGE 2, DEGRADED 3.

## Refusals

| Cause | When |
|---|---|
| `BUSY` / `UNKNOWN_LOCK_OWNER` / `CREATE_FAILED` / `CLEAR_FAILED` | the guard did not grant the claim |
| `REQUIRES_REOBSERVATION` | a reclaim without a fresh observation |
| `REFUSED` | an observation forbids mutation (INDETERMINATE, FOREIGN or unverified ALIVE) |
| `STOP_FAILED`, `RESOURCE` | a stop did not prove absence and reuse; RESTART does not start |
| `USAGE` | an unknown verb or service identity |
| `UNKNOWN` | configuration could not be loaded |

Only an EXPECTED, fully identified leaf is ever signalled or forced; Windows
Terminal, `pwsh` and console-host processes never are (`mutation_allowed`).

## Limits

- Windows only for STOP: the leaf control uses Windows process and console APIs
  (`win_process.py`); the tests that need a real Windows process are
  `tests/test_win_process_windows.py`.
- No process is ever ended by image name or by argv alone.
- The guard serializes lifecycle mutations of one installation only; two
  installations (production and a lane) have separate locks and separate
  ownership anchors.

## Tests

`tests/` (`test_controller.py`, `test_guard.py`, `test_inventory.py`,
`test_models.py`, `test_operations.py`, `test_win_process.py`,
`test_win_process_windows.py`):

```powershell
.\.venv\Scripts\python.exe -m pytest os_organism/EC/mainhost_lifecycle -q
```
