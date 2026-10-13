"""
R-3 (BL-162 AP-2): an invalid release manifest stops the boot, exit 1.

The bootstrap reaches persistence only across a process boundary, so the
check is `Gepetto.persistence release-identity` in a subprocess, run by
`main()` before START or RESTART takes the lifecycle lock. These tests drive
the probe's parsing with a fake `subprocess.run`, the stop with an injected
`release_check`, and the productive default with a patched probe -- no test
spawns a lifecycle or treats this checkout as a release root.
"""
from __future__ import annotations

import io
import subprocess

import pytest

from Gepetto.EC.bootstrap import __main__ as cli
from Gepetto.EC.bootstrap import probes
from Gepetto.persistence import cli as persistence_cli


def _completed(returncode: int, stdout: str = "", stderr: str = ""):
    return subprocess.CompletedProcess(["x"], returncode, stdout=stdout, stderr=stderr)


class TestTheProbe:
    def test_the_marker_is_spelled_as_persistence_prints_it(self):
        assert probes.RELEASE_INVALID_MARKER == persistence_cli.RELEASE_INVALID_MARKER

    def test_the_probe_runs_the_persistence_subcommand(self, monkeypatch):
        seen = []

        def fake_run(argv, **_):
            seen.append(argv)
            return _completed(0, "release | DEV | no release.json\n")

        monkeypatch.setattr(probes.subprocess, "run", fake_run)
        assert probes.check_release_identity("py") is None
        assert seen == [["py", "-m", "Gepetto.persistence", "release-identity"]]

    def test_an_invalid_manifest_is_the_stop_text(self, monkeypatch):
        err = f"{probes.RELEASE_INVALID_MARKER} release manifest X: not valid JSON\n  (R-3)\n"
        monkeypatch.setattr(probes.subprocess, "run", lambda argv, **_: _completed(1, "", err))
        stop = probes.check_release_identity("py")
        assert stop is not None and stop.startswith(probes.RELEASE_INVALID_MARKER)

    @pytest.mark.parametrize("completed", [
        _completed(0, "release | v1 | commit=c | root=r\n"),
        _completed(1, "", "Traceback (most recent call last):\n  boom\n"),
        _completed(2, "", "usage: error\n"),
    ])
    def test_anything_but_the_marker_boots_on(self, monkeypatch, completed):
        """R-3 declares exactly one stop; a crashed check is not that stop."""
        monkeypatch.setattr(probes.subprocess, "run", lambda argv, **_: completed)
        assert probes.check_release_identity("py") is None

    def test_a_check_that_cannot_run_boots_on(self, monkeypatch):
        def fail(argv, **_):
            raise OSError("no interpreter")

        monkeypatch.setattr(probes.subprocess, "run", fail)
        assert probes.check_release_identity("py") is None


class _Lifecycle:
    def __init__(self):
        self.calls = []

    def __call__(self, name, requested=(), progress=None):
        self.calls.append(name)
        raise AssertionError("the lifecycle must not run after an R-3 stop")


class TestTheStop:
    @pytest.mark.parametrize("verb", ["start", "restart"])
    def test_an_invalid_manifest_stops_the_boot_with_exit_one(self, verb):
        lifecycle = _Lifecycle()
        err = io.StringIO()
        code = cli.main(
            [verb], stdout=io.StringIO(), stderr=err, lifecycle=lifecycle,
            release_check=lambda: "release | INVALID | bad manifest",
        )
        assert code == cli.EXIT_FAILED == 1
        assert lifecycle.calls == []
        text = err.getvalue()
        assert "boot stopped" in text and "R-3" in text
        assert "release | INVALID | bad manifest" in text

    @pytest.mark.parametrize("verb", ["status", "stop"])
    def test_non_boot_verbs_are_not_gated(self, verb):
        asked = []
        cli.main(
            [verb], stdout=io.StringIO(), stderr=io.StringIO(),
            lifecycle=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("ran")),
            release_check=lambda: asked.append(verb) or "stop",
        )
        assert asked == []

    def test_the_productive_composition_wires_the_probe(self, monkeypatch):
        """No seam injected: `probes.check_release_identity` is consulted and
        its stop prevents the operation from running at all."""
        monkeypatch.setattr(
            probes, "check_release_identity", lambda: "release | INVALID | x"
        )

        def no_operations(*_a, **_k):
            raise AssertionError("MainHostOperations must not run")

        monkeypatch.setattr(cli.MainHostOperations, "run", no_operations)
        err = io.StringIO()
        assert cli.main(["start"], stdout=io.StringIO(), stderr=err) == 1
        assert "release | INVALID | x" in err.getvalue()
