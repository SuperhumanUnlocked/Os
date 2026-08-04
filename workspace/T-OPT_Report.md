# T-OPT — Test-runtime measurement spike

> **HISTORICAL SNAPSHOT — 2026-07-30. Do not execute anything below.**
> Every E3 and gate-runner command in this report targets surfaces removed by the BL-052
> abort, and the JUnit-to-gate summarizer recommendation is retired with it. The
> measurements are preserved unchanged as the record of what was measured, not as a
> current procedure.
>
> **Still valid:** on that snapshot, `pytest-xdist -n auto` preserved passed/skipped
> counts exactly against the serial baselines and reduced wall-clock runtime. That
> finding is why `-n auto` is canonical today.
>
> **Current baseline and the canonical T3 command are owned by `workspace/master.md`**
> (§3 "Golden Path: Tests", §6 test baseline) — never by this document.

Snapshot: `781107a3` in isolated worktree `D:\Lab-topt`  
Date: 2026-07-30  
Result first: no count deviation occurred. Both serial baselines exactly matched the WO expectations, and both xdist runs preserved identical passed/skipped counts.

## Discovery and exact commands

`tests/e3/gates.py --check` reported `mapping ok: 70 files across 6 gates`. The gate runner is `tools/e3-gates.ps1`; it obtains every selected path from that mapping. `workspace/master.md` §3 defines the full-suite path list.

Every pytest run was preceded by:

```powershell
cd D:\Lab-topt
$env:PYTHONPATH = "D:\Lab-topt"
if (Test-Path D:\Temp\pytest-topt) {
    Remove-Item -Recurse -Force D:\Temp\pytest-topt -ErrorAction Stop
}
```

Wall time was measured around each command with `[System.Diagnostics.Stopwatch]`. Output was tee'd to `D:\Temp\topt-*.log`.

S1, six gates, serial:

```powershell
pwsh -NoProfile -ExecutionPolicy Bypass -File .\tools\e3-gates.ps1 -All -BaseTemp D:\Temp\pytest-topt
```

S2, full suite, serial:

```powershell
uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests tests\e3 -q --basetemp=D:\Temp\pytest-topt
```

Six gates, xdist (the path array is mechanically generated from the mapping):

```powershell
$paths = @(& uv run --locked python tests\e3\gates.py --all)
uv run --with pytest-xdist --locked python -m pytest @paths -q -n auto --basetemp=D:\Temp\pytest-topt
```

Full suite, xdist:

```powershell
uv run --with pytest-xdist --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests tests\e3 -q -n auto --basetemp=D:\Temp\pytest-topt
```

Full-suite timing profile:

```powershell
uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests tests\e3 -q --durations=25 --basetemp=D:\Temp\pytest-topt
```

## Measurements

Wall time includes uv and pytest startup. The parenthesized pytest time is pytest's own reported duration.

| Selection | Mode | Wall time | Pytest time | Passed | Skipped | Wall saving vs serial |
|---|---:|---:|---:|---:|---:|---:|
| Six gates | serial | 163.018 s | 156.74 s | 7,690 | 23 | — |
| Six gates | `-n auto` | 108.987 s | 101.72 s | 7,690 | 23 | 54.031 s / 33.1% |
| Full suite | serial | 275.051 s | 271.19 s | 11,259 | 27 | — |
| Full suite | `-n auto` | 131.419 s | 128.44 s | 11,259 | 27 | 143.632 s / 52.2% |

Serial gates + full cost 438.069 s. Parallel gates + full cost 240.406 s. A single parallel full run cost 131.419 s.

## Count differences and isolation violators

None. Passed/skipped counts were identical between serial and xdist for both selections. No differing test IDs or observed behaviors exist to list.

## Full-suite durations, top 25

The profile run finished with 11,259 passed + 27 skipped in 285.14 s (288.426 s wall).

| Rank | Duration | Phase | Test ID |
|---:|---:|---|---|
| 1 | 14.26 s | call | `tests/e3/test_llmac_run_ps1.py::TestIngestHappyPath::test_full_sequence_runs_and_exits_zero` |
| 2 | 13.16 s | call | `tests/e3/test_llmac_run_ps1.py::TestIngestHappyPath::test_evidence_files_are_scpd_into_the_transfer_dir` |
| 3 | 12.58 s | call | `tests/e3/test_llmac_run_ps1.py::TestLandingDir::test_env_override_still_wins` |
| 4 | 12.57 s | call | `tests/e3/test_llmac_run_ps1.py::TestDefaultRemote::test_scp_uses_the_canonical_host_and_dir_defaults` |
| 5 | 10.50 s | call | `tests/e3/test_llmac_run_ps1.py::TestHardStop::test_execute_failure_is_a_hard_stop` |
| 6 | 8.46 s | call | `tests/e3/test_project_launch_cli.py::TestTheFullChainOverTheRealCliSurfaces::test_the_emitted_script_is_valid_bash` |
| 7 | 8.36 s | call | `tests/e3/test_llmac_run_ps1.py::TestHardStop::test_attach_failure_stops_before_execute` |
| 8 | 5.42 s | call | `tests/e3/test_ledger_backup.py::TestSnapshotConsistency::test_the_snapshot_survives_a_contending_writer` |
| 9 | 4.75 s | call | `tests/e3/test_llmac_run_ps1.py::TestNew::test_new_prints_uuid_and_launch_instruction` |
| 10 | 3.95 s | call | `tests/e3/test_llmac_run_ps1.py::TestHardStop::test_scp_failure_stops_before_attach` |
| 11 | 2.43 s | call | `tests/e3/test_llmac_run_ps1.py::TestNew::test_new_without_snapshot_arg_is_a_usage_error` |
| 12 | 2.35 s | call | `tests/e3/test_llmac_run_ps1.py::TestNew::test_new_with_missing_snapshot_file_fails` |
| 13 | 2.21 s | call | `tests/e3/test_llmac_run_ps1.py::TestHardStop::test_ingest_missing_args_is_a_usage_error` |
| 14 | 2.01 s | call | `Gepetto/EC/router/tests/test_health.py::test_refresh_timeout_retries_and_fails` |
| 15 | 2.01 s | call | `Gepetto/EC/router/tests/test_health.py::test_gate_desired_running_required_down_errors` |
| 16 | 1.01 s | call | `Gepetto/persistence/tests/test_db_registry_guard.py::test_no_production_code_imports_the_cli` |
| 17 | 0.99 s | call | `tests/e3/test_llmac_run_ps1.py::TestArgValidation::test_unknown_command_is_rejected` |
| 18 | 0.97 s | call | `tests/e3/test_llmac_run_ps1.py::TestArgValidation::test_no_command_is_rejected` |
| 19 | 0.83 s | call | `Gepetto/EC/device_agents/tests/test_build.py::test_determinism_manifest_files` |
| 20 | 0.83 s | call | `Gepetto/persistence/tests/test_db_registry_guard.py::test_no_test_imports_registry_seam_from_cli` |
| 21 | 0.76 s | call | `Gepetto/EC/device_agents/tests/test_deployed_launch.py::test_deployed_launch_context` |
| 22 | 0.66 s | call | `tests/e3/test_fc_probe.py::TestRealLoopbackFcPair::test_real_endpoint_reproduces_the_b4f_fc_fail` |
| 23 | 0.64 s | call | `Gepetto/EC/device_agents/tests/test_build.py::test_build_and_verify` |
| 24 | 0.64 s | call | `tests/e3/test_fc_probe.py::TestRealLoopbackFcPair::test_real_endpoint_fc_pass` |
| 25 | 0.55 s | call | `tests/e3/test_client.py::TestLoopbackIntegration::test_real_http_readiness_and_probe` |

## Double-run verdict

**YES — for a completed full-suite run, six-gate status is mechanically derivable and the separate all-gates execution is redundant.**

A `--collect-only -q` set comparison found:

```text
full E3 node IDs = 7,713
six-gate node IDs = 7,713
only in full = 0
only in gates = 0
full collection = 11,286 tests
```

Derivation:

1. Run the canonical full suite once, preferably with built-in `--junitxml=<artifact>`.
2. For each E3 testcase result, recover its `tests/e3/test_*.py` module/file.
3. Validate `tests/e3/gates.py`, then map that filename through `MAPPING`.
4. A gate passes iff all mapped cases were collected and none failed or errored; preserve skips as skips. The conjunction of all six gate results is the old all-gates result.

If pytest aborts during collection, only the implicated mapped gate can be marked failed/error; other gates are not established by that aborted run. This does not require a duplicate run on normal completed full-suite gates, but the derivation tool must report that case as incomplete rather than inventing PASS.

## Recommendation

- Use `-n auto` for this snapshot: identical outcomes, 33.1% gate and 52.2% full-suite wall savings.
- When T3 is already required, run only the full suite and derive six-gate results from its structured report.
- Keep the standalone mapped runner for scoped T0/T1 work where the full suite is not otherwise required.
- Add a small fail-closed JUnit-to-gate summarizer before making derivation the formal gate.

## Clean-state proof

After all measurements and collection checks, in `D:\Lab-topt`:

```text
> git status --short --untracked-files=all
[no output]

> git status --branch --short
## HEAD (no branch)

> git diff --exit-code -- pyproject.toml uv.lock
[exit 0]
dependency_files_diff=clean
```

`pytest-xdist` was supplied ephemerally by uv. Neither `pyproject.toml` nor `uv.lock` changed; no tracked or untracked worktree files remained.
