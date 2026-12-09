"""
R-3 (BL-162 AP-2): a release root never starts on an unproven identity.

The bootstrap reaches persistence only across a process boundary, so the
check is a filesystem look for `release.json` and, when one exists,
`os_organism.persistence release-identity` in a subprocess -- run by `main()`
before START or RESTART takes the lifecycle lock. Three outcomes (F162-24):
no manifest boots on as dev; a manifest boots on only with the definitive OK
answer; a manifest with anything else stops, exit 1. These tests drive the
probe with a scratch root and a fake `subprocess.run`, the stop with an
injected `release_check`, and the productive default with a patched probe --
no test spawns a lifecycle or treats this checkout as a release root.
"""
from __future__ import annotations

import io
import subprocess
from pathlib import Path

import pytest

from os_organism.EC.bootstrap import __main__ as cli
from os_organism.EC.bootstrap import probes
from os_organism.persistence import cli as persistence_cli


def _completed(returncode: int, stdout: str = "", stderr: str = ""):
    return subprocess.CompletedProcess(["x"], returncode, stdout=stdout, stderr=stderr)


def _release_root(tmp_path):
    """A scratch root carrying a manifest; its content is the probe's business."""
    (tmp_path / probes.RELEASE_MANIFEST_NAME).write_text("{}", encoding="utf-8")
    return tmp_path


def _never_run(argv, **_):
    raise AssertionError("no probe process may run without a manifest")


_OK = f"{probes.RELEASE_OK_MARKER} tag=v1 | commit=c | rehearsal=False | root=r\n"


@pytest.mark.tier_b
class TestTheProtocol:
    def test_the_markers_are_spelled_as_persistence_prints_them(self):
        assert probes.RELEASE_OK_MARKER == persistence_cli.RELEASE_OK_MARKER
        assert probes.RELEASE_INVALID_MARKER == persistence_cli.RELEASE_INVALID_MARKER

    def test_persistence_reads_the_manifest_name_the_probe_looks_for(self, tmp_path):
        _release_root(tmp_path)
        with pytest.raises(persistence_cli.ReleaseManifestError):
            persistence_cli.release_identity(root=tmp_path)

    def test_the_default_root_is_the_root_persistence_reads(self):
        """Both anchor on their own code: `<root>/os_organism/...`."""
        assert probes._code_root() == Path(persistence_cli.__file__).resolve().parents[2]


class TestOutcomeOneNoManifest:
    def test_no_manifest_boots_on_without_a_process(self, tmp_path, monkeypatch):
        monkeypatch.setattr(probes.subprocess, "run", _never_run)
        assert probes.check_release_identity("py", root=tmp_path) is None


class TestOutcomeTwoProvenIdentity:
    def test_exit_zero_with_the_ok_line_boots_on(self, tmp_path, monkeypatch):
        seen = []

        def fake_run(argv, **_):
            seen.append(argv)
            return _completed(0, _OK)

        monkeypatch.setattr(probes.subprocess, "run", fake_run)
        assert probes.check_release_identity("py", root=_release_root(tmp_path)) is None
        assert seen == [["py", "-m", "os_organism.persistence", "release-identity"]]


def _hang(argv, **kw):
    raise subprocess.TimeoutExpired(argv, kw["timeout"])


def _cannot_start(argv, **_):
    raise FileNotFoundError("no interpreter")


class TestOutcomeThreeRefuse:
    def test_an_invalid_manifest_is_the_readable_reason(self, tmp_path, monkeypatch):
        err = (
            f"{probes.RELEASE_INVALID_MARKER} release manifest X: not valid JSON\n"
            "  this release root cannot be booted (R-3)\n"
        )
        monkeypatch.setattr(probes.subprocess, "run", lambda argv, **_: _completed(1, "", err))
        stop = probes.check_release_identity("py", root=_release_root(tmp_path))
        assert stop is not None and stop.startswith(probes.RELEASE_INVALID_MARKER)
        assert "not valid JSON" in stop

    @pytest.mark.parametrize(("probe", "expected"), [
        # The simulated crash: the interpreter died before answering.
        pytest.param(lambda argv, **_: _completed(1, "", "Traceback (most recent call last):\n  ImportError: boom\n"),
                     "release identity probe failed: exit ", id="crash"),
        pytest.param(lambda argv, **_: _completed(0, ""), "release identity probe failed: exit ", id="silent-ok"),
        pytest.param(lambda argv, **_: _completed(0, "release | DEV | no release.json beside the executing code\n"),
                     "release identity probe failed: exit ", id="dev-answer-on-a-release"),
        pytest.param(lambda argv, **_: _completed(3, _OK), "release identity probe failed: exit ", id="ok-line-bad-exit"),
        pytest.param(_hang, "release identity probe failed: no answer within 5 s", id="timeout"),
        pytest.param(_cannot_start, "release identity probe failed: FileNotFoundError", id="probe-cannot-run"),
    ])
    def test_anything_without_a_definitive_answer_refuses(self, tmp_path, monkeypatch, probe, expected):
        monkeypatch.setattr(probes.subprocess, "run", probe)
        stop = probes.check_release_identity("py", timeout=5, root=_release_root(tmp_path))
        assert stop is not None
        assert stop.startswith(expected) if expected.endswith(" ") else expected in stop


class _Lifecycle:
    def __init__(self):
        self.calls = []

    def __call__(self, name, requested=(), progress=None):
        self.calls.append(name)
        raise AssertionError("the lifecycle must not run after an R-3 stop")


class TestTheStop:
    @pytest.mark.parametrize("verb", ["start", "restart"])
    @pytest.mark.parametrize("reason", [
        "release | INVALID | bad manifest",
        "release identity probe failed: exit 1 without a definitive answer (boom)",
    ])
    def test_an_unproven_identity_stops_the_boot_with_exit_one(self, verb, reason):
        lifecycle = _Lifecycle()
        err = io.StringIO()
        code = cli.main(
            [verb], stdout=io.StringIO(), stderr=err, lifecycle=lifecycle,
            release_check=lambda: reason,
        )
        assert code == cli.EXIT_FAILED == 1
        assert lifecycle.calls == []
        text = err.getvalue()
        assert "boot stopped" in text and "R-3" in text
        assert reason in text

    def test_a_check_that_raises_stops_the_boot(self):
        def broken():
            raise RuntimeError("probe bug")

        lifecycle = _Lifecycle()
        err = io.StringIO()
        code = cli.main(
            ["start"], stdout=io.StringIO(), stderr=err, lifecycle=lifecycle,
            release_check=broken,
        )
        assert code == 1 and lifecycle.calls == []
        assert "release identity probe failed: RuntimeError: probe bug" in err.getvalue()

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


# ==========================================================================
# BL-203 F203-08: the state-root stop beside R-3
# ==========================================================================

_ROOT_OK = f"{probes.STATE_ROOT_OK_MARKER}\n"
_ROOT_REFUSED = (
    f"{probes.STATE_ROOT_REFUSED_MARKER} the configured state root D:/S does not exist\n"
)


class TestTheStateRootProbe:
    def test_no_manifest_boots_on_without_a_process(self, tmp_path, monkeypatch):
        monkeypatch.setattr(probes.subprocess, "run", _never_run)
        assert probes.check_productive_root("py", root=tmp_path) is None

    def test_exit_zero_with_the_ok_line_boots_on(self, tmp_path, monkeypatch):
        seen = []

        def fake_run(argv, **_):
            seen.append(argv)
            return _completed(0, _ROOT_OK)

        monkeypatch.setattr(probes.subprocess, "run", fake_run)
        assert probes.check_productive_root("py", root=_release_root(tmp_path)) is None
        assert seen == [["py", "-c", probes._STATE_ROOT_PROBE]]

    def test_the_refused_line_is_the_reason(self, tmp_path, monkeypatch):
        monkeypatch.setattr(probes.subprocess, "run", lambda argv, **_: _completed(1, _ROOT_REFUSED))
        stop = probes.check_productive_root("py", root=_release_root(tmp_path))
        assert stop == _ROOT_REFUSED.strip()

    @pytest.mark.parametrize("probe", [
        pytest.param(lambda argv, **_: _completed(1, "", "Traceback (most recent call last):\n  ImportError: boom\n"), id="crash"),
        pytest.param(lambda argv, **_: _completed(0, ""), id="silent-ok"),
        pytest.param(lambda argv, **_: _completed(0, _ROOT_REFUSED), id="refused-line-exit-zero"),
        pytest.param(lambda argv, **_: _completed(3, _ROOT_OK), id="ok-line-bad-exit"),
        pytest.param(_hang, id="timeout"),
        pytest.param(_cannot_start, id="probe-cannot-run"),
    ])
    def test_anything_without_a_definitive_answer_refuses(self, tmp_path, monkeypatch, probe):
        monkeypatch.setattr(probes.subprocess, "run", probe)
        stop = probes.check_productive_root("py", timeout=5, root=_release_root(tmp_path))
        assert stop is not None and stop.startswith("state root probe failed: ")

    @pytest.mark.tier_b
    def test_the_real_child_answers_for_this_checkout(self, tmp_path):
        """The probe script itself runs: this checkout is no release, so the
        child's `productive_root_problem()` answers the OK line."""
        assert probes.check_productive_root(root=_release_root(tmp_path)) is None


class TestTheStateRootStop:
    @pytest.mark.parametrize("verb", ["start", "restart"])
    def test_a_refused_state_root_stops_the_boot_with_exit_one(self, verb):
        lifecycle = _Lifecycle()
        err = io.StringIO()
        code = cli.main(
            [verb], stdout=io.StringIO(), stderr=err, lifecycle=lifecycle,
            release_check=lambda: None, root_check=lambda: _ROOT_REFUSED.strip(),
        )
        assert code == cli.EXIT_FAILED == 1
        assert lifecycle.calls == []
        text = err.getvalue()
        assert "boot stopped" in text and "nothing was locked, stopped or spawned" in text
        assert _ROOT_REFUSED.strip() in text

    def test_a_check_that_raises_stops_the_boot(self):
        def broken():
            raise RuntimeError("probe bug")

        lifecycle = _Lifecycle()
        err = io.StringIO()
        code = cli.main(
            ["start"], stdout=io.StringIO(), stderr=err, lifecycle=lifecycle,
            release_check=lambda: None, root_check=broken,
        )
        assert code == 1 and lifecycle.calls == []
        assert "state root probe failed: RuntimeError: probe bug" in err.getvalue()

    @pytest.mark.parametrize("verb", ["status", "stop"])
    def test_non_boot_verbs_are_not_gated(self, verb):
        asked = []
        cli.main(
            [verb], stdout=io.StringIO(), stderr=io.StringIO(),
            lifecycle=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("ran")),
            root_check=lambda: asked.append(verb) or "stop",
        )
        assert asked == []

    def test_the_productive_composition_stops_before_anything_is_written(
        self, tmp_path, monkeypatch
    ):
        """No seam injected: after a passing R-3 check `probes.check_productive_root`
        is consulted, and its stop comes before the lifecycle operation that
        takes the lock and writes the campaign capture and logs -- nothing
        appears under the absent state root."""
        absent = tmp_path / "prod-state"
        monkeypatch.setattr(probes, "check_release_identity", lambda: None)
        monkeypatch.setattr(
            probes, "check_productive_root",
            lambda: f"{probes.STATE_ROOT_REFUSED_MARKER} the configured state root {absent} does not exist",
        )

        def no_operations(*_a, **_k):
            raise AssertionError("MainHostOperations must not run")

        monkeypatch.setattr(cli.MainHostOperations, "run", no_operations)
        err = io.StringIO()
        assert cli.main(["start"], stdout=io.StringIO(), stderr=err) == 1
        assert str(absent) in err.getvalue()
        assert not absent.exists()
