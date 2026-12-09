"""Regression evidence for the AP-4 smoke failure.

The smoke ran `Gepetto\\bin\\gepetto.cmd start` from `C:\\Windows\\System32`,
non-elevated, and reported `FAILED(cause=CONFLICT)` — "campaign lock exists but
could not be read or cleared" — while no lock file existed before or after.

The proven chain, and the link each class below pins:

1. the wrapper exported `GEPETTO_ROOT=<repo>` (`D:\\Gepetto_Os`), but the config
   loader's contract for that variable is the **BundleRoot**, the directory
   holding `config/runtime.json` (`<repo>/Gepetto`)  -> `TestWrapperExportsBundleRoot`
2. so `load_config()` raised, config was `None`, and `bundle_root` was ``       -> covered by 1 and 3
3. so the logs directory fell back to a **relative** `./var/log`               -> `TestLogsDirIsNeverRelative`
4. so the lock path became `C:\\Windows\\System32\\var\\log\\...`, whose parent
   could not be created without elevation                                     -> `TestUncreatableLockIsHonest`
5. and that `PermissionError` was classified as "the lock exists"              -> `TestUncreatableLockIsHonest`
6. and the report never showed which path had failed                           -> `TestLockFailureNamesThePath`

Nothing here starts a campaign, observes a port or spawns a pane.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from Gepetto.EC.bootstrap import __main__ as cli
from Gepetto.EC.bootstrap.campaign import Runtime
from Gepetto.EC.bootstrap.lock import CampaignLock
from Gepetto.EC.bootstrap.planning import CampaignCause, CampaignVerdict
from Gepetto.EC.bootstrap.report import CampaignReport, render

REPO_ROOT = Path(__file__).resolve().parents[4]
BUNDLE_ROOT = REPO_ROOT / "Gepetto"
MARKER = Path("config") / "runtime.json"
OPERATOR_WRAPPER = BUNDLE_ROOT / "bin" / "gepetto.cmd"
MCP_WRAPPER = BUNDLE_ROOT / "bin" / "gepetto-mcp.cmd"

# BL-205: the start logic lives in the release-level entries; the Gepetto/bin
# wrappers only pass through to them, so the root export is pinned there.
OPERATOR_ENTRY = REPO_ROOT / "bin" / "os.cmd"
MCP_ENTRY = REPO_ROOT / "bin" / "os-mcp.cmd"

WRAPPERS = [
    pytest.param(OPERATOR_ENTRY, id="os"),
    pytest.param(MCP_ENTRY, id="os-mcp"),
]
ALL_LAUNCHERS = [
    *WRAPPERS,
    pytest.param(OPERATOR_WRAPPER, id="operator"),
    pytest.param(MCP_WRAPPER, id="mcp"),
]


# --------------------------------------------------------------------------- #
# link 1 -- the root cause
# --------------------------------------------------------------------------- #

class TestWrapperExportsBundleRoot:
    @pytest.mark.tier_b
    def test_the_two_roots_really_are_different_directories(self):
        """The premise the defect rested on. If this ever collapses, so does
        the distinction the wrappers now encode."""
        assert BUNDLE_ROOT != REPO_ROOT
        assert (BUNDLE_ROOT / MARKER).is_file()
        assert not (REPO_ROOT / MARKER).is_file()

    @pytest.mark.parametrize("wrapper", WRAPPERS)
    def test_wrapper_exports_gepetto_root_as_the_bundle_root(self, wrapper: Path):
        text = wrapper.read_text(encoding="utf-8")
        assert 'set "GEPETTO_ROOT=%GEPETTO_REPO%\\Gepetto"' in text
        # The repo root goes to PYTHONPATH, because imports are `Gepetto.*`.
        assert 'set "PYTHONPATH=%GEPETTO_REPO%"' in text

    @pytest.mark.parametrize("wrapper", WRAPPERS)
    def test_wrapper_never_exports_the_repo_root_as_gepetto_root(self, wrapper: Path):
        """The exact line that broke the smoke, pinned so it cannot return."""
        text = wrapper.read_text(encoding="utf-8")
        assert 'set "GEPETTO_ROOT=%GEPETTO_REPO%"' not in text
        assert 'set "GEPETTO_ROOT=%%~fI"' not in text

    @pytest.mark.parametrize("wrapper", WRAPPERS)
    def test_the_exported_root_satisfies_the_loader_contract(self, wrapper: Path):
        """Not just 'a different string' -- the value the loader demands.

        `Gepetto/config/FACT_SHEET.md`: GEPETTO_ROOT "must point at a dir
        containing `config/runtime.json`". Resolved here the way the entry
        resolves it: its own location, one level up, plus `Gepetto`.
        """
        exported = wrapper.parent.parent / "Gepetto"
        assert (exported / MARKER).is_file()

    @pytest.mark.tier_b
    @pytest.mark.parametrize("wrapper", WRAPPERS)
    def test_the_internal_repo_variable_does_not_leak_to_the_child(self, wrapper: Path):
        text = wrapper.read_text(encoding="utf-8")
        assert 'set "GEPETTO_REPO="' in text

    @pytest.mark.tier_b
    @pytest.mark.parametrize("wrapper", ALL_LAUNCHERS)
    def test_wrapper_is_pure_crlf(self, wrapper: Path):
        """A batch file with mixed endings is a latent parsing hazard.

        `.gitattributes` now pins `*.cmd` to CRLF the way it already pinned
        `*.ps1`; this asserts the working tree agrees.
        """
        raw = wrapper.read_bytes()
        assert raw.count(b"\n") == raw.count(b"\r\n"), "wrapper contains bare LF line endings"


# --------------------------------------------------------------------------- #
# link 3 -- the relative logs directory
# --------------------------------------------------------------------------- #

class TestLogsDirIsNeverRelative:
    @pytest.mark.tier_b
    def test_config_supplied_path_is_absolute(self):
        from Gepetto.EC.bootstrap.tests.support import make_config

        result = cli._logs_dir(make_config(), "")
        assert result.is_absolute()

    @pytest.mark.tier_b
    def test_the_failed_config_fallback_is_absolute(self, tmp_path, monkeypatch):
        """The exact smoke state: config `None`, bundle_root ``.

        This returned `var\\log` -- relative -- which is what put the lock under
        the caller's CWD. Since BL-162 GM-3 it is `%LOCALAPPDATA%\\Gepetto\\log`:
        absolute, writable, and never inside the checkout.
        """
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        result = cli._logs_dir(None, "")
        assert result.is_absolute(), f"{result} is relative; the lock would follow the CWD"
        assert result == tmp_path.resolve() / "Gepetto" / "log"
        assert BUNDLE_ROOT not in result.parents

    @pytest.mark.tier_b
    def test_the_fallback_does_not_move_with_the_cwd(self, tmp_path, monkeypatch):
        """Measured from two different working directories, including the one
        the operator was actually in."""
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
        monkeypatch.chdir(tmp_path)
        from_tmp = cli._logs_dir(None, "")
        monkeypatch.chdir(Path(os.environ.get("SystemRoot", "C:\\Windows")) / "System32")
        from_system32 = cli._logs_dir(None, "")
        assert from_tmp == from_system32 == cli.crash_log_dir()

    @pytest.mark.tier_b
    def test_a_relative_bundle_root_is_still_resolved(self):
        assert cli._logs_dir(None, "Gepetto").is_absolute()

    def test_a_relative_bundle_root_never_puts_the_fallback_in_the_checkout(self):
        assert BUNDLE_ROOT not in cli._logs_dir(None, "Gepetto").parents

    @pytest.mark.tier_b
    def test_without_localappdata_the_temp_dir_stands_in(self, monkeypatch):
        import tempfile

        monkeypatch.delenv("LOCALAPPDATA", raising=False)
        assert cli.crash_log_dir() == (
            Path(tempfile.gettempdir()) / "Gepetto" / "log").resolve()

    @pytest.mark.tier_b
    def test_a_config_failure_names_the_fallback_path(self, tmp_path, monkeypatch):
        """GM-3: the operator reads where the record went (it is not var/log).
        The stop itself is unchanged -- preflight still fails on the error."""
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        monkeypatch.setattr(cli.probes, "load_config_safely", lambda: (None, "boom"))

        class _Stop(Exception):
            pass

        def _stop(*_a, **_k):
            raise _Stop

        monkeypatch.setattr(cli.probes, "observe_environment", _stop)
        heard: list[str] = []
        with pytest.raises(_Stop):
            cli.run_campaign(cli.Progress(announce=heard.append))
        assert any(str(cli.crash_log_dir()) in line for line in heard), heard


# --------------------------------------------------------------------------- #
# links 4 + 5 -- the lock told the operator something false
# --------------------------------------------------------------------------- #

class TestUncreatableLockIsHonest:
    @pytest.mark.tier_b
    def test_a_lock_whose_directory_cannot_be_created_says_so(self, tmp_path):
        """The real condition, made deterministic.

        A *file* sits where the lock's parent directory would have to be, so
        `mkdir` cannot create it -- the same class of failure as the smoke's
        unwritable `System32\\var\\log`, without depending on the privilege the
        test happens to run with.
        """
        blocker = tmp_path / "log"
        blocker.write_text("not a directory")
        lock = CampaignLock(blocker / "sub" / "bootstrap-campaign.lock")

        outcome = lock.acquire("run:regression")

        assert outcome.acquired is False
        assert "could not be created" in outcome.detail
        assert "exists but could not be read or cleared" not in outcome.detail
        assert str(lock.path) in outcome.detail
        assert not lock.path.exists()

    @pytest.mark.tier_b
    @pytest.mark.skipif(os.name != "nt", reason="the smoke condition is a Windows ACL")
    def test_the_operators_actual_path_is_reported_honestly(self, monkeypatch):
        """The literal smoke condition: a lock under `System32\\var\\log`.

        Skipped when the suite runs elevated, because then the directory really
        is creatable and there is no failure to observe. The operator smoke runs
        non-elevated, which is the case this protects.
        """
        system32 = Path(os.environ.get("SystemRoot", "C:\\Windows")) / "System32"
        probe = system32 / "var"
        if probe.exists():
            pytest.skip(f"{probe} already exists; refusing to touch it")

        lock = CampaignLock(probe / "log" / "bootstrap-campaign.lock")
        outcome = lock.acquire("run:regression")

        # `os.access` reports W_OK for System32 even when writing is denied, so
        # the acquire itself is the writability probe. If it succeeded we are
        # elevated: undo it and skip, because the smoke condition cannot arise.
        if outcome.acquired:
            lock.release()
            shutil.rmtree(probe, ignore_errors=True)
            pytest.skip("System32 is writable here (elevated); the smoke condition cannot occur")

        assert "could not be created" in outcome.detail
        assert "exists but could not be read or cleared" not in outcome.detail
        assert str(lock.path) in outcome.detail
        assert not probe.exists(), "the probe must not have created anything"

    def test_a_genuinely_existing_lock_still_reports_contention(self, tmp_path):
        """The honest branch must survive the repair.

        A live foreign holder is still reported as contention, not as an
        uncreatable path -- otherwise the fix would have traded one false
        message for another.
        """
        path = tmp_path / "bootstrap-campaign.lock"
        first = CampaignLock(
            path,
            pid=4321,
            is_live=lambda pid: True,
            start_marker="held",
            read_marker=lambda pid: "held",
        )
        assert first.acquire("run:first").acquired is True

        second = CampaignLock(
            path,
            pid=8765,
            is_live=lambda pid: True,
            read_marker=lambda pid: "held",
        )
        outcome = second.acquire("run:second")

        assert outcome.acquired is False
        assert "live" in outcome.detail
        assert "could not be created" not in outcome.detail

    @pytest.mark.tier_b
    def test_a_stale_lock_is_still_cleared_and_claimed(self, tmp_path):
        path = tmp_path / "bootstrap-campaign.lock"
        stale = CampaignLock(path, pid=4321, is_live=lambda pid: True)
        assert stale.acquire("run:stale").acquired is True

        fresh = CampaignLock(path, pid=8765, is_live=lambda pid: False)
        outcome = fresh.acquire("run:fresh")

        assert outcome.acquired is True
        assert outcome.cleared_stale is not None


# --------------------------------------------------------------------------- #
# link 6 -- C4: the report must name the lock file
# --------------------------------------------------------------------------- #

@pytest.mark.tier_b
class TestLockFailureNamesThePath:
    def lock_report(self, detail: str, path: str) -> CampaignReport:
        return CampaignReport(
            verdict=CampaignVerdict.FAILED,
            cause=CampaignCause.CONFLICT,
            detail=detail,
            lock_detail=detail,
            lock_path=path,
        )

    def test_the_lock_path_reaches_the_report(self, tmp_path):
        """The PM finding from the smoke: the operator could not act on the report
        without reading source. End to end through the seam apply() uses: the
        path the campaign would really have claimed is the path an operator is
        told, in the rendered and the machine-readable form; no path, no line."""
        runtime = Runtime(
            logs_dir=tmp_path,
            spawner=None,
            evidence_probe=lambda fact, ctx: (True, ""),
            persistence=lambda: (0, ()),
            profile_reconcile=lambda: (0, ()),
        )
        outcome = runtime.lock.acquire("run:probe")
        assert outcome.path == str(runtime.lock.path)
        claimed = self.lock_report(outcome.detail, outcome.path)
        text = render(claimed)
        assert "lock file:" in text and str(runtime.lock.path) in text
        assert claimed.to_dict()["lock_path"] == outcome.path
        assert "lock file:" not in render(self.lock_report("campaign lock is held", ""))
