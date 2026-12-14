# MainHost Lifecycle — Fact Sheet

**Component:** `os_organism.EC.mainhost_lifecycle` (`os_organism/EC/mainhost_lifecycle/`)

## Purpose

The one authority for START, STATUS, STOP and RESTART of the MainHost services of one installation
(a release root or a dev lane): typed observation/state vocabulary (`models.py`), pure decisions
(`controller.py`), the single mutation guard (`guard.py`), the operation API (`operations.py`),
operator rendering (`report.py`) and the Windows stop mechanism (`win_process.py`). It owns no
inventory and no START pipeline: the inventory is `EC/bootstrap/facts.py` `SERVICE_FACTS`, and START
runs the Bootstrap campaign (`EC/bootstrap/FACT_SHEET.md`).

**Managed scope** = the `SERVICE_FACTS` identities in inventory order: `access`, `router`, `workerbee`,
`m2`, `caddy`, `epoptis` (`controller.managed_facts`). Heavy, Ollama and the Device Agent are not
managed; every result carries `heavy_unchanged` ("HelperHost Heavy lifecycle is unchanged").

## Entries

| Entry | Path |
|---|---|
| Operator, production | `<ProdRoot>\os.cmd start\|status\|stop\|restart [--service <id>] [--release]` → forwarder → `<ProdRoot>\current\bin\os.cmd` |
| Operator, dev lane | `<LaneRoot>\bin\os.cmd` with the same arguments |
| Both | → `python -P -m os_organism.EC.bootstrap` (`EC/bootstrap/__main__.py`) → `MainHostOperations(start_campaign=…).run(verb, scope)` |
| Library | `operations.run(verb, scope)`; `MainHostOperations` takes injected seams (observe, config, guard, start campaign, stop hooks) for tests |
| Rendering | `report.render_operation(result)`: pure |

Argument grammar, `--release` and exit codes: `EC/bootstrap/FACT_SHEET.md` §2. An empty scope is the
full managed set; an unknown identity fails closed (`ScopeError`, exit class USAGE). Before `start` and
`restart` the Bootstrap entry checks the release identity and the productive state root; a failed check
exits 1 before anything is locked, stopped or spawned.

## Ownership rule

A port holder is this installation's service only when `ports.judge_owner` proves it (start, status
and stop alike; STOP via `win_process.judge_incarnation`):

- the declared owner signature (either package spelling) is on the port holder or its direct parent
  (the venv launcher), the parent counting only while the relation is proven (parent pid, started no
  later);
- that process's real executable is a known image of this installation: in a materialized release under
  `<ProdRoot>\releases\<tag>\`, or under the lane root;
- a lane's Observer, whose binary lives outside the lane, is a member only through the build receipt
  beside the observed binary;
- no installation, unreadable executable, unproven parent or missing evidence → `UNKNOWN`; a signature
  carried by a non-member image → `FOREIGN`. Never argv0, never a path merely below the anchor.

Detail: `EC/bootstrap/FACT_SHEET.md` §9 (Port classes, Ownership).

Presence (`ALIVE | ABSENT | INDETERMINATE`) and ownership (`EXPECTED | FOREIGN | UNVERIFIED`) are
separate axes. `mutation_permitted`: INDETERMINATE refuses, ALIVE requires EXPECTED, ABSENT is permitted
(convergent STOP and START). An OS read that fails is `INDETERMINATE`, never `ABSENT`.

## Guard

One lock file per installation, `<logs_dir>\bootstrap-campaign.lock` (`guard.LOCK_FILENAME`), claimed by
every mutating verb and by the START campaign. STATUS takes no lock. The holder records pid, a process
start marker, run id, verb and scope. Staleness has no TTL:

| Holder | Verdict | Result |
|---|---|---|
| pid absent | STALE | reclaim (`RECLAIMED`) |
| live pid, start marker differs | STALE (pid reuse) | reclaim |
| live pid, same marker | LIVE | `BUSY`, no mutation |
| unreadable holder or identity not provable | UNKNOWN | `UNKNOWN_LOCK_OWNER`, no reclaim |

After a reclaim no mutation happens until a fresh observation of the requested scope is supplied
(`decide_mutation`, cause `REQUIRES_REOBSERVATION`). Liveness and the never-`os.kill(pid, 0)` rule:
`EC/bootstrap/FACT_SHEET.md` §4 (The campaign lock).

## Operations

- **STATUS** observes the full inventory (dependency evidence stays visible for a subset) and reports
  only `READY | STOPPED | BLOCKED | CONFLICT | UNKNOWN`; no configuration → every service UNKNOWN,
  exit FAILED.
- **START** runs the Bootstrap campaign under the guard; outcomes map to READY (also
  `ALREADY_RUNNING`), BLOCKED, CONFLICT or FAILED (`STARTUP_FAILURE`, `NOT_STARTED`). START does not
  tear down what a failed campaign started.
- **STOP** works in reverse inventory order. A service with a declared stop command (the Observer: lane
  command `stop <port> <machine file>`, at most 45 s, `STOP_COMMAND_TIMEOUT_SEC`) is stopped through
  it; the others through `win_process.stop_leaf`: CTRL_BREAK from a disposable console-isolated helper
  (never in-process), up to 10 s (`GRACEFUL_TIMEOUT_SEC`); then a forced end only after re-proving the
  same incarnation (pid + create time + executable), up to 3 s (`FORCE_TIMEOUT_SEC`); then an
  exclusive-bind proof that the port is reusable, up to 5 s (`RESOURCE_PROOF_TIMEOUT_SEC`); then the
  captured pane retired only while it is still itself and childless. An absent service is
  `ALREADY_ABSENT`.
- **RESTART** = STOP then START; START is refused after an unresolved STOP (`STOP_FAILED`) or when the
  port is not proven reusable (`RESOURCE`).
- **Isolated members** (`lifecycle.isolated`; only the Observer): one whose observation forbids mutation
  is left `UNTOUCHED` without refusing the others; the result is then DEGRADED (`ISOLATED_NOT_STOPPED`).

Exit classes (`operations.ExitClass`): SUCCESS 0, FAILED 1, USAGE 2, DEGRADED 3.

## Refusals

| Cause | When |
|---|---|
| `BUSY` / `UNKNOWN_LOCK_OWNER` / `CREATE_FAILED` / `CLEAR_FAILED` | the guard did not grant the claim |
| `REQUIRES_REOBSERVATION` | a reclaim without a fresh observation |
| `REFUSED` | an observation forbids mutation (INDETERMINATE, FOREIGN or unverified ALIVE) |
| `STOP_FAILED`, `RESOURCE` | a stop did not prove absence and reuse; RESTART does not start |
| `USAGE` | an unknown verb or service identity reaching `operations.run` (the CLI refuses unknown verbs itself, exit 2) |
| `UNKNOWN` | configuration could not be loaded |

## Stop safety

- Only an EXPECTED, fully identified leaf is ever signalled or forced; Windows Terminal, `pwsh` and
  console-host processes never are (`win_process.mutation_allowed`).
- No process is ever ended by image name or by argv alone.
- The guard serializes lifecycle mutations of one installation only; production and a lane have
  separate locks and separate ownership anchors, so a lane's `os stop` never touches production
  processes (they are not its members).
- STOP is Windows-only (Windows process and console APIs in `win_process.py`).

## Tests

`tests/` (`test_controller.py`, `test_guard.py`, `test_inventory.py`, `test_models.py`,
`test_operations.py`, `test_win_process.py`, and `test_win_process_windows.py`, which needs real
Windows processes):

```powershell
cd <LaneRoot>
.\.venv\Scripts\python.exe -m pytest os_organism/EC/mainhost_lifecycle -q
```
