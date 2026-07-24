"""Drives tools/llmac-run.ps1 through pwsh with shimmed CLI + scp (no real network).

The script wraps ONLY the official CLI; these tests verify arg handling and the
hard-stop-on-any-failing-step contract without invoking the real LLMAC.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "tools" / "llmac-run.ps1"
PWSH = shutil.which("pwsh")

# SKIP-CONDITION: whole module skips when pwsh is not on PATH (the script needs it).
pytestmark = pytest.mark.skipif(PWSH is None, reason="pwsh not available")

UUID = "019f8888-aaaa-7bbb-8ccc-ddddeeeeffff"

CLI_SHIM = r"""
$sub = $args[0]
if ($env:LLMAC_FAIL_STEP -eq $sub) { Write-Output "boom in $sub"; exit 7 }
switch ($sub) {
  'prepare-prp' {
    Write-Output 'run_event_id   %UUID%'
    Write-Output '  launch procedure : H1'
    Write-Output '  endpoint         : endpoint:127.0.0.1:8001'
    Write-Output '  readiness budget : 120s'
    Write-Output 'RESULT AWAITING_MANUAL_LAUNCH %UUID%'
    exit 0
  }
  'attach-evidence' { Write-Output ('RESULT READY ' + $args[1]); exit 0 }
  'execute-prp'     { Write-Output ('RESULT COMPLETED ' + $args[1]); exit 0 }
  'status'          { Write-Output 'RUN_EVENT_ID  STATE  SUBJECT  VERDICT'; Write-Output 'RESULT LISTED -'; exit 0 }
  default           { Write-Output "unknown $sub"; exit 2 }
}
""".replace("%UUID%", UUID)

SCP_SHIM = r"""
param($Src, $Dest)
Add-Content -Path (Join-Path $Dest 'scp-calls.txt') -Value $Src
if ($env:LLMAC_FAIL_STEP -eq 'scp') { [Console]::Error.WriteLine('scp: connection refused'); exit 1 }
$pattern = ($Src -split ':', 2)[1]
$name = (Split-Path $pattern -Leaf) -replace '\*', 'trtllm'
New-Item -ItemType File -Path (Join-Path $Dest $name) -Force | Out-Null
exit 0
"""


def _shims(tmp_path):
    (tmp_path / "cli.ps1").write_text(CLI_SHIM, encoding="utf-8")
    (tmp_path / "scp.ps1").write_text(SCP_SHIM, encoding="utf-8")
    cli_cmd = tmp_path / "cli.cmd"
    cli_cmd.write_text('@pwsh -NoProfile -File "%~dp0cli.ps1" %*\r\n', encoding="utf-8")
    scp_cmd = tmp_path / "scp.cmd"
    scp_cmd.write_text('@pwsh -NoProfile -File "%~dp0scp.ps1" %*\r\n', encoding="utf-8")
    return cli_cmd, scp_cmd


def run(argv, tmp_path, fail_step="", use_default_remote=False):
    cli_cmd, scp_cmd = _shims(tmp_path)
    transfer = tmp_path / "transfer"
    transfer.mkdir(exist_ok=True)
    env = {
        **os.environ,
        "LLMAC_CLI": str(cli_cmd),
        "LLMAC_SCP": str(scp_cmd),
        "LLMAC_TRANSFER_DIR": str(transfer),
        "LLMAC_FAIL_STEP": fail_step,
    }
    if not use_default_remote:
        env["LLMAC_REMOTE_HOST"] = "fake-host"
        env["LLMAC_REMOTE_DIR"] = "~/gate-capture/w2"
    else:
        # Exercise the script's built-in defaults.
        env.pop("LLMAC_REMOTE_HOST", None)
        env.pop("LLMAC_REMOTE_DIR", None)
    proc = subprocess.run(
        [PWSH, "-NoProfile", "-File", str(SCRIPT), *argv],
        capture_output=True, text=True, env=env, cwd=str(tmp_path),
    )
    return proc, transfer


class TestNew:
    def snapshot(self, tmp_path):
        path = tmp_path / "snap.json"
        path.write_text("{}", encoding="utf-8")
        return str(path)

    def test_new_prints_uuid_and_launch_instruction(self, tmp_path):
        proc, _ = run(["new", self.snapshot(tmp_path)], tmp_path)
        assert proc.returncode == 0, proc.stderr
        assert UUID in proc.stdout
        assert "RUN READY TO LAUNCH" in proc.stdout
        assert "launch procedure : H1" in proc.stdout

    def test_new_without_snapshot_arg_is_a_usage_error(self, tmp_path):
        proc, _ = run(["new"], tmp_path)
        assert proc.returncode != 0
        assert "usage" in (proc.stdout + proc.stderr).lower()

    def test_new_with_missing_snapshot_file_fails(self, tmp_path):
        proc, _ = run(["new", str(tmp_path / "absent.json")], tmp_path)
        assert proc.returncode != 0
        assert "not found" in (proc.stdout + proc.stderr).lower()


class TestIngestHappyPath:
    def test_full_sequence_runs_and_exits_zero(self, tmp_path):
        proc, transfer = run(["ingest", UUID, "20260720T153332-h1"], tmp_path)
        assert proc.returncode == 0, proc.stderr
        out = proc.stdout
        assert "[1/4]" in out and "[2/4]" in out and "[3/4]" in out and "[4/4]" in out
        assert f"RESULT READY {UUID}" in out
        assert f"RESULT COMPLETED {UUID}" in out

    def test_evidence_files_are_scpd_into_the_transfer_dir(self, tmp_path):
        proc, transfer = run(["ingest", UUID, "20260720T153332-h1"], tmp_path)
        assert (transfer / "runtime-init-trtllm-20260720T153332-h1.log").is_file()
        assert (transfer / "device-state-20260720T153332-h1.json").is_file()


class TestDefaultRemote:
    def test_scp_uses_the_canonical_host_and_dir_defaults(self, tmp_path):
        proc, transfer = run(
            ["ingest", UUID, "20260720T153332-h1"], tmp_path, use_default_remote=True
        )
        assert proc.returncode == 0, proc.stderr
        calls = (transfer / "scp-calls.txt").read_text(encoding="utf-8")
        assert "gepetto@spark-509a:gate-capture/ap2b/runtime-init-" in calls
        assert "gepetto@spark-509a:gate-capture/ap2b/device-state-" in calls


class TestHardStop:
    def test_scp_failure_stops_before_attach(self, tmp_path):
        proc, _ = run(["ingest", UUID, "20260720T153332-h1"], tmp_path, fail_step="scp")
        assert proc.returncode != 0
        combined = proc.stdout + proc.stderr
        assert "STEP FAILED [scp" in combined
        assert "connection refused" in combined
        # Must not have proceeded to attach/execute.
        assert "RESULT COMPLETED" not in combined

    def test_attach_failure_stops_before_execute(self, tmp_path):
        proc, _ = run(["ingest", UUID, "20260720T153332-h1"], tmp_path, fail_step="attach-evidence")
        assert proc.returncode != 0
        combined = proc.stdout + proc.stderr
        assert "STEP FAILED [attach-evidence]" in combined
        assert "RESULT COMPLETED" not in combined

    def test_execute_failure_is_a_hard_stop(self, tmp_path):
        proc, _ = run(["ingest", UUID, "20260720T153332-h1"], tmp_path, fail_step="execute-prp")
        assert proc.returncode != 0
        assert "STEP FAILED [execute-prp]" in (proc.stdout + proc.stderr)

    def test_ingest_missing_args_is_a_usage_error(self, tmp_path):
        proc, _ = run(["ingest", UUID], tmp_path)
        assert proc.returncode != 0
        assert "usage" in (proc.stdout + proc.stderr).lower()


class TestArgValidation:
    def test_unknown_command_is_rejected(self, tmp_path):
        proc, _ = run(["frobnicate"], tmp_path)
        assert proc.returncode != 0

    def test_no_command_is_rejected(self, tmp_path):
        proc, _ = run([], tmp_path)
        assert proc.returncode != 0


class TestLandingDir:
    # Hermetic: the default is a hardcoded out-of-tree path; asserting it via source keeps
    # the suite from ever writing into the real D:\Lab.evidence.
    def test_default_landing_dir_is_out_of_tree_with_no_working_tree_fallback(self):
        source = SCRIPT.read_text(encoding="utf-8")
        assert r"D:\Lab.evidence\incoming\llmac" in source
        assert "workspace\\transfer" not in source

    def test_env_override_still_wins(self, tmp_path):
        proc, transfer = run(["ingest", UUID, "20260720T153332-h1"], tmp_path)
        assert proc.returncode == 0, proc.stderr
        assert (transfer / "runtime-init-trtllm-20260720T153332-h1.log").is_file()
        assert (transfer / "device-state-20260720T153332-h1.json").is_file()
