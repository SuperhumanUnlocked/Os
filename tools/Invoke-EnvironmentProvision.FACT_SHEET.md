# Invoke-EnvironmentProvision.ps1 — lane world provisioner

## Purpose and boundary

Provisions and verifies the three locked uv worlds of one lane root. Each world has its own
`pyproject.toml`, `uv.lock`, `.python-version` and `.venv`; none is a workspace member and
`os_organism` is installed in none (callers put the lane root on `PYTHONPATH`).

| World | Directory |
|---|---|
| `Root` | `<RepoRoot>` |
| `Device` | `<RepoRoot>\os_organism\EC\device_agents` |
| `Assessment` | `<RepoRoot>\os_organism\E3\assessment` |

Every lane, a linked worktree included, owns its three worlds. The lane is named by
`-RepoRoot`, never by the script's own location, so one checkout of the tool serves every lane.
The tool is the only host-side sync path: `os_organism/setup.ps1` steps 9–11 call it once per world.
It never starts or stops a service, never kills a process and never touches a release
(`tools/release/**` materializes release worlds itself).

## Entry point

```powershell
pwsh -NoProfile -File tools\Invoke-EnvironmentProvision.ps1 -RepoRoot <abs lane root> `
    -Action Provision|Verify [-Worlds Root,Device,Assessment] [-SyncLog <abs file>]
```

| Parameter | Contract |
|---|---|
| `-RepoRoot` | Required. Absolute; must contain `pyproject.toml`. Canonicalized (`\\?\` prefix dropped). |
| `-Action` | Required. `Provision` or `Verify`. |
| `-Worlds` | Default all three. Array or one comma-separated string (`pwsh -File` binds a list as one string). Always run in the order Root, Device, Assessment; any other name refuses the invocation. |
| `-SyncLog` | Optional. Only with `-Action Provision` and exactly one world; absolute path in an existing directory. Receives the combined uv output of that world's sync, written whether uv passes or fails; not written when the world is refused before the sync. `setup.ps1` passes `os_organism\var\log\uv_sync*.log`. |

## Verify (writes nothing into `-RepoRoot`)

Per world, in order; the first failure blocks the world:

1. Layout: every directory from below `-RepoRoot` down to the world's `.venv` is inside
   `-RepoRoot` and no reparse point (junction, symbolic link); the world directory and its three
   contract files exist; `.venv\Scripts\python.exe` exists.
2. Interpreter: the world's own interpreter runs isolated (`-I -B`, neutral temporary cwd) and
   reports its executed version, `sys.prefix` and any importable `os_organism`. Refused: version ≠
   `.python-version`; `sys.prefix` ≠ the world's `.venv`; an `os_organism` location outside `-RepoRoot`.
   The executed version is the evidence, never `pyvenv.cfg`.
3. Observer: the **Root** world's interpreter runs the `$OBSERVER_PY` block (`-I -B`, repo root
   first on `sys.path`, neutral cwd, observer cache in a temporary directory). It makes one
   `UvWorldObserver(origin_root=<RepoRoot>).observe(world, dir)` call inside
   `probes.child_envelope`. Refused: Epoptis imported from outside `-RepoRoot`; any check (lock
   currency, environment, interpreter conformity) whose verdict is not `conforms`; non-empty
   `environment.evidence["projection_duplicates"]`, even under a `conforms` verdict. The
   observer marks duplicates only in that evidence key, so this refusal exists only here.
   Device and Assessment Verify therefore need a present Root interpreter.

The temporary directory must lie outside `-RepoRoot` and is removed afterwards.

## Provision

Per world: the layout checks of Verify step 1 (without the interpreter), the process guard, the
sync, then the full Verify.

- **Process guard.** Reads `Win32_Process` once. Refused: an unreadable or empty table; a
  process outside this process's own ancestry whose `ExecutablePath` or `CommandLine` lies in
  the world's `.venv` (directory boundary: `.venv2` is not `.venv`); a process that may run from
  it (`python*.exe`, or an image name present in `.venv\Scripts`) whose path or command line is
  still unreadable after three re-asks 300 ms apart. An exited process is dropped.
- **Sync.** `uv sync --locked --managed-python` in the world directory, `uv` resolved from
  `PATH`. `VIRTUAL_ENV`, `UV_PROJECT_ENVIRONMENT`, `UV_PROJECT`, `PYTHONPATH` and `PYTHONHOME`
  (the set `tools/release/materialize.ps1` scrubs) are removed for the child and restored
  afterwards, also when uv fails. A non-zero uv exit blocks the world; its reason carries uv's
  output.

A failed or interrupted sync is never a pass. The next Verify judges whatever the sync left.

## Output and exit codes

One line per selected world, then two summary lines:

```
WORLD=<world> RESULT=<PASS|BLOCKED> ROOT=<root> PYTHON=<interpreter> PIN=<pin> LOCK=sha256:<hex> INSTALLED=<verdict> REASON=<text>
RESULT=<PASS|BLOCKED>
EXIT_CODE=<n>
```

`PIN`, `LOCK` and `INSTALLED` are `-` when unknown; `REASON` is `<Action> passed` or the refusal,
on one line. An invocation refused before any world (bad `-RepoRoot`, `-Worlds` or `-SyncLog`,
`uv` missing for Provision) prints `REFUSED: <reason>` instead of world lines.

| Exit | Meaning |
|---|---|
| 0 | Every selected world passed. |
| 2 | A world is BLOCKED, or the invocation was refused. |
| 1 | PowerShell itself: parameters did not bind. |

`setup.ps1` reads the `WORLD=<world>` line: `RESULT`, `REASON`, and `PIN` as the reported
Python version (Verify passed, so executed version = pin).

## Dependencies

- `tools/release/release-common.ps1` (dot-sourced): `Stop-Refused`, `Invoke-Native`,
  `Set-ProcessEnvironment`, `Resolve-Tool`, `Get-Sha256Hex`, `Test-ProcessGone`, `$EXIT_OK`,
  `$EXIT_REFUSED`.
- Epoptis `os_organism/Epoptis/dependency_reporting` (`worlds.UvWorldObserver`, `probes`), run by
  the lane's Root interpreter. The exact consumed surface is listed under **Used By** in
  `os_organism/Epoptis/dependency_reporting/FACT_SHEET.md`; the observer runs uv offline, frozen or
  locked.
- `uv` on `PATH` (Provision only). PowerShell 7.4+.

## Limits

- The process guard protects a maintenance window. It is a point-in-time read, no lock: a
  process started after it, or a handle held by a process that names no `.venv` path, still
  makes uv fail on a locked file. That failure blocks the world.
- No retry, no rollback, no repair of a half-synced `.venv`; rerun one world with
  `-Worlds <world>`.
- Windows only (`Win32_Process`, `Scripts\python.exe`).

## Verification

- `os_organism/Epoptis/dependency_reporting/tests/test_environment_provision_coupling.py` cuts the
  `$OBSERVER_PY` block from this script and runs it against the real observer, so a rename in
  the consumed Epoptis surface fails a test instead of silently dropping the duplicates refusal.
- No other automated test covers the script. Behavioural evidence is manual: Provision and
  Verify on a scratch lane fixture, and a read-only Verify of a real lane's three worlds.
