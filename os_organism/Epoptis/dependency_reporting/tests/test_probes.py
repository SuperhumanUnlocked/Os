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
import stat
import subprocess
import sys

import pytest

from os_organism.Epoptis.dependency_reporting import probes

WINDOWS_ONLY = pytest.mark.skipif(
    os.name != "nt", reason="PATHEXT and the .cmd shim class are Windows"
)

@pytest.mark.os_organism_proof("epoptis.real_observation_contract.oracle.argv_path_resolution")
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

@pytest.mark.os_organism_proof("epoptis.real_observation_contract.non_vacuity.argv_path_resolution")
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
    def test_resolution_does_not_invent_a_binary(self, tmp_path, monkeypatch):
        """Non-vacuity for the resolution above: an empty PATH resolves nothing,
        so the success next door is the shim being found and not a fallback."""
        monkeypatch.setenv("PATH", str(tmp_path))
        spawned, text, _code = probes.run_argv(["os-organism-probe-shim"])
        assert spawned is False
        assert "os-organism-probe-shim" in text


class TestChildEnvelope:
    """BL-168 WO-3-C (D-2): observed-environment children run in a fixed envelope."""

    REMOVED = ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "VIRTUAL_ENV", "UV_PROJECT", "UV_PROJECT_ENVIRONMENT")

    def test_a_real_child_sees_the_envelope_and_a_host_child_does_not(self, tmp_path, monkeypatch):
        monkeypatch.setenv("UV_PROJECT", "")
        monkeypatch.setenv("PYTHONPATH", str(tmp_path / "lane-checkout"))
        script = (
            "import json, os, sys; print(json.dumps({'cwd': os.getcwd(), 'path0': sys.path[0], "
            "'b': sys.dont_write_bytecode, 'env': {k: v for k, v in os.environ.items() "
            "if k.startswith(('UV_', 'PYTHON', 'VIRTUAL'))}}))"
        )
        envelope = probes.ChildEnvelope.under(tmp_path / "cache")
        ran, text, rc = probes.run_argv([sys.executable, "-c", script], envelope=envelope)
        assert ran and rc == 0, text
        seen = __import__("json").loads(text.strip().splitlines()[-1])
        assert os.path.samefile(seen["cwd"], envelope.cwd)
        assert seen["b"] is True
        assert "UV_PROJECT" not in seen["env"] and "PYTHONPATH" not in seen["env"]
        assert seen["env"]["UV_CACHE_DIR"] == str(envelope.uv_cache)
        assert list(envelope.cwd.iterdir()) == [], "the child left the neutral cwd empty"

        # Non-vacuity. A host-side child inherits the checkout path; and the
        # emptied UV_PROJECT, which os.environ still maps, reaches any child
        # handed a copied environment block — the shape that broke uv in WO-3-B.
        ran, text, _rc = probes.run_argv([sys.executable, "-c", script])
        host = __import__("json").loads(text.strip().splitlines()[-1])
        assert "PYTHONPATH" in host["env"] and not os.path.samefile(host["cwd"], envelope.cwd)
        assert os.environ.get("UV_PROJECT") == ""
        naive = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                               env=dict(os.environ), timeout=60, check=True)
        assert __import__("json").loads(naive.stdout)["env"].get("UV_PROJECT") == ""


class TestProgramFilesX86Root:
    """`%PROGRAMFILES_X86%` comes only from the host's own variable.

    A 64-bit Windows sets ``ProgramFiles(x86)``; a host that does not must leave
    the token unexpanded, exactly like an unnamed tools root, so a 32-bit
    install reads as "not resolvable here" instead of as an invented path. The
    existing tokens must come out the same either way.
    """

    def test_token_follows_the_variable_and_is_absent_without_it(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path / "x86"))
        with_var = probes.default_roots(tmp_path)
        assert with_var[probes.PROGRAMFILES_X86_TOKEN] == str(tmp_path / "x86")
        assert probes.resolve_tokens(
            "%PROGRAMFILES_X86%/vendor/tool.exe", with_var
        ) == f"{tmp_path / 'x86'}/vendor/tool.exe"

        monkeypatch.delenv("ProgramFiles(x86)")
        without = probes.default_roots(tmp_path)
        assert probes.PROGRAMFILES_X86_TOKEN not in without
        assert probes.resolve_tokens(
            "%PROGRAMFILES_X86%/vendor/tool.exe", without
        ) == "%PROGRAMFILES_X86%/vendor/tool.exe"
        assert {k: v for k, v in with_var.items() if k != probes.PROGRAMFILES_X86_TOKEN} == without


@WINDOWS_ONLY
class TestTrustedPwsh:
    """F207-09. Failure mechanism: the first PATH entry named `pwsh` was started
    whatever it was -- by the version probe and, with a script to run, by Rust
    Verify. The trusted places are stand-ins; no case starts a shell."""

    ROW = {"version_check": {"strategy": "cli_regex", "bin": "pwsh", "args": ["--version"],
                             "regex": r"^PowerShell (\d+\.\d+\.\d+)"}}

    @staticmethod
    def _exe(directory, content=b"MZ"):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "pwsh.exe").write_bytes(content)
        return directory / "pwsh.exe"

    @pytest.fixture
    def places(self, tmp_path, monkeypatch):
        msi = self._exe(tmp_path / "Program Files" / "PowerShell" / "7")
        store = self._exe(tmp_path / "payload")
        monkeypatch.setattr(probes, "_program_files", lambda: tmp_path / "Program Files")
        monkeypatch.setattr(probes, "_store_pwsh", lambda: (store,))
        started: list[list[str]] = []

        def recorder(argv, timeout=probes.PROBE_TIMEOUT_SEC, envelope=None):  # noqa: ARG001
            started.append(list(argv))
            return True, "PowerShell 7.4.6\n", 0

        monkeypatch.setattr(probes, "run_argv", recorder)
        return tmp_path, msi, store, started

    @pytest.mark.parametrize("case", ["msi", "alias"])
    def test_the_probe_starts_the_verified_executable(self, places, monkeypatch, case):
        """The alias itself is never what runs: the verified payload is."""
        base, msi, store, started = places
        expected = msi
        first = msi.parent
        if case == "alias":
            expected, first = store, self._exe(base / "alias").parent
            monkeypatch.setattr(probes, "_app_exec_target", lambda path: str(store))  # noqa: ARG005
        monkeypatch.setenv("PATH", str(first))
        result = probes.probe(self.ROW, {})
        assert (result.ok, result.value, result.executable) == (True, "7.4.6", str(expected))
        assert started == [[str(expected), "--version"]]

    @pytest.mark.parametrize("case", ["windowsapps-lookalike", "alias-of-another-package", "before-a-trusted-one"])
    def test_an_untrusted_first_entry_is_named_and_never_started(self, places, monkeypatch, case):
        base, msi, _store, started = places
        first = self._exe(base / "Microsoft" / "WindowsApps" / probes.PWSH_PACKAGE_FAMILY)
        search = [str(first.parent)]
        if case == "alias-of-another-package":
            other = self._exe(base / "preview")
            monkeypatch.setattr(probes, "_app_exec_target", lambda path: str(other))  # noqa: ARG005
        if case == "before-a-trusted-one":
            search.append(str(msi.parent))
        monkeypatch.setenv("PATH", os.pathsep.join(search))
        result = probes.probe(self.ROW, {})
        assert started == []
        assert (result.ok, result.failure_kind) == (False, probes.PROBE_SOURCE_UNAVAILABLE)
        assert result.error.startswith("untrusted executable: ") and str(first).lower() in result.error.lower()

    def test_this_host_s_alias_leads_to_the_registered_store_package(self):
        """Non-vacuity of the two Windows readers the cases above replace: a
        changed structure or call would turn every real shell untrusted."""
        candidates = probes.path_candidates("pwsh")
        if not candidates or os.lstat(candidates[0]).st_reparse_tag != stat.IO_REPARSE_TAG_APPEXECLINK:
            pytest.skip("no execution alias answers 'pwsh' first on this host")
        decision = probes.trusted_pwsh()
        assert decision.origin == probes.PWSH_ORIGIN_STORE, decision.reason
        assert decision.path in [str(exe) for exe in probes._store_pwsh()]
