"""The transport under every probe, asked of the real machine.

`run_argv` is where all three probe strategies meet the OS. It has been running
for real in this suite all along -- `host_observation_cache` takes the first
call per worker and replays the rest -- but nothing asserted the transport
itself. That is the dangerous shape, not an untested one: if PATH resolution
broke, every probe would return `spawned=False`, every row would read `unknown`,
the report would render, and the offline tests that only check how an
observation is *processed* would very likely still pass.

Offline by construction. Every subject here is this interpreter or a `.cmd`
written into `tmp_path`; nothing reaches the network, no manager is invoked, and
no state outside `tmp_path` is touched.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from Gepetto.Epoptis.dependency_reporting import probes

WINDOWS_ONLY = pytest.mark.skipif(
    os.name != "nt", reason="PATHEXT and the .cmd shim class are Windows"
)

MARKER = "gepetto-probe-transport-marker"


class TestArgvTransportIsReal:
    """The four answers `run_argv` promises, taken from a real process.

    `spawned` is the distinction the callers read: a non-zero exit is a
    *result* -- `uv export --locked` exits non-zero precisely to say "this lock
    is not current" -- while a process that never started is a typed source
    failure. Collapsing the two is how a broken transport comes to look like a
    world with nothing installed.
    """

    def test_a_real_binary_runs_and_its_output_comes_back(self):
        spawned, text, code = probes.run_argv([sys.executable, "-V"])
        assert spawned is True
        assert code == 0
        assert "Python" in text

    def test_a_binary_that_is_not_there_is_a_typed_failure_not_a_crash(self):
        spawned, text, code = probes.run_argv(["gepetto-no-such-binary-xyz"])
        assert spawned is False
        assert code == -1
        assert "gepetto-no-such-binary-xyz" in text, (
            "the failure must name the binary; an operator cannot act on 'not found'"
        )

    def test_a_non_zero_exit_is_a_result_and_not_a_failure(self):
        spawned, _text, code = probes.run_argv(
            [sys.executable, "-c", "import sys; sys.exit(3)"]
        )
        assert spawned is True, "an exit code is an answer, not a failure to ask"
        assert code == 3

    def test_both_streams_come_back_merged(self):
        """Version output lands on either stream depending on the tool, which is
        why `worlds.extract_tree_json` has to find its document inside prose."""
        spawned, text, _code = probes.run_argv(
            [
                sys.executable,
                "-c",
                "import sys; print('OUT-HALF'); print('ERR-HALF', file=sys.stderr)",
            ]
        )
        assert spawned is True
        assert "OUT-HALF" in text
        assert "ERR-HALF" in text

    def test_a_hanging_probe_is_bounded_and_says_so(self):
        spawned, text, code = probes.run_argv(
            [sys.executable, "-c", "import time; time.sleep(30)"], timeout=1
        )
        assert spawned is False
        assert code == -1
        assert "timed out" in text


class TestArgvResolutionLive:
    """PATH resolution, against the real one -- the npm case that caught this.

    A manager frequently ships as a `.cmd` shim. `CreateProcess` searches PATH
    but only ever appends `.exe`, so a bare name whose only entry is a `.cmd` is
    simply not found. `shutil.which` applies PATHEXT the way a shell would,
    without a shell, and that call is the only reason those probes work.

    Both halves are asserted in one test on purpose: the failure of the raw
    spawn is what makes the success of `run_argv` mean anything.
    """

    @WINDOWS_ONLY
    def test_a_pathext_shim_is_resolved_before_the_spawn(self, tmp_path, monkeypatch):
        shim = tmp_path / "gepetto-probe-shim.cmd"
        shim.write_text(f"@echo off\r\necho {MARKER}\r\n", encoding="utf-8")
        monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")

        # The defect, reproduced: no extension, no `.exe`, no process.
        with pytest.raises(FileNotFoundError):
            subprocess.run(
                ["gepetto-probe-shim"], capture_output=True, check=False, shell=False
            )

        spawned, text, code = probes.run_argv(["gepetto-probe-shim"])
        assert spawned is True, "PATHEXT resolution is gone; every .cmd manager is blind"
        assert code == 0
        assert MARKER in text

    @WINDOWS_ONLY
    def test_resolution_does_not_invent_a_binary(self, tmp_path, monkeypatch):
        """Non-vacuity for the resolution above: an empty PATH resolves nothing,
        so the success next door is the shim being found and not a fallback."""
        monkeypatch.setenv("PATH", str(tmp_path))
        spawned, text, _code = probes.run_argv(["gepetto-probe-shim"])
        assert spawned is False
        assert "gepetto-probe-shim" in text


class TestMachineLocalRoots:
    """BL-168 AP-3: the tools and instance roots come from the caller or not at all."""

    def test_unset_roots_leave_their_tokens_visibly_unexpanded(self, tmp_path, monkeypatch):
        monkeypatch.setenv("GEPETTO_TOOLS_ROOT", str(tmp_path / "env-tools"))
        roots = probes.default_roots(tmp_path)
        assert probes.TOOLS_ROOT_TOKEN not in roots
        assert probes.INSTANCE_ROOT_TOKEN not in roots
        path = "%GEPETTO_TOOLS_ROOT%/OpenAITunnelclient/tunnel-client.exe"
        assert probes.resolve_tokens(path, roots) == path, "no environment fallback may supply the tools root"

    def test_given_roots_resolve_their_tokens(self, tmp_path):
        roots = probes.default_roots(tmp_path / "repo", tools_root=tmp_path / "tools",
                                     instance_root=tmp_path / "instance")
        assert probes.resolve_tokens("%GEPETTO_TOOLS_ROOT%/OpenAITunnelclient", roots) == (
            f"{tmp_path / 'tools'}/OpenAITunnelclient"
        )
        assert probes.resolve_tokens("%GEPETTO_INSTANCE_ROOT%/runtime.local.json", roots) == (
            f"{tmp_path / 'instance'}/runtime.local.json"
        )
        assert roots["%GEPETTO_OS_ROOT%"] == str(tmp_path / "repo"), "the repo root is never rebound"

    def test_an_unset_tools_root_probe_is_a_typed_absence_not_a_crash(self, tmp_path):
        row = {"version_check": {"strategy": "cli_regex",
                                 "bin": "%GEPETTO_TOOLS_ROOT%/OpenAITunnelclient/tunnel-client.exe",
                                 "args": ["--version"], "regex": r"^(\d+\.\d+\.\d+)"}}
        result = probes.probe(row, probes.default_roots(tmp_path))
        assert result.ok is False
        assert result.failure_kind == probes.PROBE_SOURCE_UNAVAILABLE
        assert "%GEPETTO_TOOLS_ROOT%" in (result.error or "")
