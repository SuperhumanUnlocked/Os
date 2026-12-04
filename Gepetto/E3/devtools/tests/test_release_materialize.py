"""`tools/release/materialize.ps1` -- a git tag becomes a self-verifying release root.

BL-162 AP-3 WO-3-B1/B2. Every case drives the real script under PowerShell 7
against a scratch repository built in `tmp_path` (a copy of the script, a fixture
`caddy.lock`, a dependency-free root uv project, an Assessment project pinning
one wheel, a lightweight tag) and a scratch
ProdRoot beside it. No case runs the script with the operator's `D:\\Gepetto_Prod`
as its target: the default-ProdRoot refusal is proven on the shared guard at unit
level, and its place ahead of any filesystem access by a source-order pin.

Nothing here touches the network either: the fixture lock's `url` is a
`file:///` URI to a ZIP built below, so the script's one download is a local
copy, and a case that must prove "no download happened" points the URL at a
file that does not exist. Sealed releases are unsealed after every case with
the documented `icacls ... /remove:d` command, so pytest can clean its tree.

The oracle is independent of the script: the tree and venv listings are rebuilt
in Python (`release_fixtures.py`) from the rules of concept v1.4 section 3.2
step 7 and compared byte for byte, and the manifest is judged by the WO-2-C
reader itself.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pytest

from Gepetto.E3.devtools.tests.release_fixtures import (  # noqa: F401 - autouse fixture
    ASSESSMENT,
    CADDY_VERSION,
    EXE_SHA,
    EXIT_FAILED,
    EXIT_OK,
    EXIT_REFUSED,
    FIXTURE_EXE,
    FIXTURE_ZIP,
    OBSERVER_FILES,
    OBSERVER_LANE_COMMAND,
    PWSH,
    REPO_ROOT,
    SKIP_UNLESS_TOOLING,
    TAG,
    TOOLS,
    build_repo,
    expected_assessment_venv_paths,
    expected_tree_listing,
    expected_venv_listing,
    materialize,
    observer_stand_in,
    operator_sid,
    unseal,
    unseal_scratch_releases,
    venv_home,
)
from Gepetto.E3.devtools.tests.release_fixtures import NO_WINDOW as _NO_WINDOW
from Gepetto.E3.devtools.tests.release_fixtures import UV as _UV
from Gepetto.E3.devtools.tests.release_fixtures import commit as _commit
from Gepetto.E3.devtools.tests.release_fixtures import digest_text as _digest_text
from Gepetto.E3.devtools.tests.release_fixtures import git as _git
from Gepetto.E3.devtools.tests.release_fixtures import sha as _sha
from Gepetto.E3.devtools.tests.release_fixtures import write as _write
from Gepetto.persistence import state_root as sr

MANIFEST_KEYS = {
    "schema_version", "tag", "commit", "source_digest", "tree_digest", "lock_digest",
    "python", "uv_version", "materializer_version", "caddy", "venv_digest",
    "rehearsal", "materialized_at",
}

pytestmark = SKIP_UNLESS_TOOLING

MATERIALIZE = TOOLS / "materialize.ps1"
COMMON = TOOLS / "release-common.ps1"


@dataclass(frozen=True)
class Materialized:
    repo: Path
    prod: Path
    temp: Path
    release: Path
    result: subprocess.CompletedProcess

    @property
    def manifest(self) -> dict:
        return json.loads((self.release / "release.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def released(tmp_path_factory) -> Materialized:
    base = tmp_path_factory.mktemp("materialize")
    repo = build_repo(base)
    prod, temp = base / "prod", base / "temp"
    result = materialize(repo, temp, "-Tag", TAG, "-ProdRoot", str(prod))
    assert result.returncode == EXIT_OK, result.stdout + result.stderr
    yield Materialized(repo, prod, temp, prod / "releases" / TAG, result)
    unseal(prod / "releases" / TAG)


# --------------------------------------------------------------------------- #
# Happy path
# --------------------------------------------------------------------------- #


@pytest.mark.gepetto_proof("dev.release_tooling.non_vacuity")
class TestHappyPath:
    """The non-vacuity hinge: a materializer that refused everything would pass
    every other class in this module."""

    def test_the_wo_2_c_reader_accepts_the_release(self, released):
        ident = sr.release_identity(root=released.release)
        assert ident == sr.ReleaseIdentity(
            root=released.release.resolve(),
            tag=TAG,
            commit=_git(released.repo, "rev-parse", f"{TAG}^{{commit}}"),
            source_digest=released.manifest["source_digest"],
            tree_digest=released.manifest["tree_digest"],
            lock_digest=released.manifest["lock_digest"],
            rehearsal=False,
        )

    def test_the_manifest_is_exactly_v1_with_provenance(self, released):
        doc = released.manifest
        assert set(doc) == MANIFEST_KEYS
        assert doc["schema_version"] == 1 and doc["rehearsal"] is False
        assert re.fullmatch(r"[0-9a-f]{40}", doc["commit"])
        assert doc["materializer_version"] == _git(released.repo, "rev-parse", "HEAD:tools/release")
        assert doc["caddy"] == {"version": CADDY_VERSION, "sha256": EXE_SHA}
        assert doc["lock_digest"] == "sha256:" + _sha(released.repo / "uv.lock")
        assert doc["python"] == (REPO_ROOT / ".python-version").read_text(encoding="utf-8").strip()
        uv_line = subprocess.run([_UV, "--version"], capture_output=True, text=True, check=True).stdout
        assert uv_line.startswith(f"uv {doc['uv_version']} ")
        assert datetime.fromisoformat(doc["materialized_at"]).tzinfo is not None

    def test_source_digest_is_the_tag_archive(self, released, tmp_path):
        tar = tmp_path / "independent.tar"
        _git(released.repo, "-c", "core.eol=lf", "archive", "--format=tar", "-o", str(tar), f"refs/tags/{TAG}")
        assert released.manifest["source_digest"] == "sha256:" + _sha(tar)

    def test_the_tree_is_the_tag_with_attributes_applied_and_compiled(self, released):
        release = released.release
        assert (release / "Gepetto" / "core.py").read_bytes() == b"VALUE = 1\n"
        assert (release / "Gepetto" / "bin" / "run.cmd").read_bytes() == b"@echo off\r\nexit /b 0\r\n"
        assert (release / "docs" / "with space.txt").is_file()
        assert list((release / "Gepetto" / "__pycache__").glob("core.*.pyc")), "step 5 did not run"
        assert (release / ".venv" / "Scripts" / "python.exe").is_file()
        assert not (release / ".git").exists()

    # -- step 9: the forwarder (WO-3-C2) -----------------------------------------

    @pytest.mark.tier_b
    def test_the_forwarder_is_installed_beside_releases(self, released):
        assert (released.prod / "gepetto.cmd").read_bytes() == (TOOLS / "gepetto.cmd").read_bytes()
        assert f"[9] forwarder installed: {released.prod / 'gepetto.cmd'}" in released.result.stdout

    @pytest.mark.tier_b
    def test_an_existing_forwarder_is_kept_unless_forced(self, tmp_path):
        repo = build_repo(tmp_path)
        prod = tmp_path / "prod"
        forwarder = prod / "gepetto.cmd"
        _write(forwarder, b"@echo off\r\nrem the operator's own\r\n")
        kept = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(prod),
                           "-Rehearsal", "-ReleaseId", "r-keep", "-NoSeal")
        assert kept.returncode == EXIT_OK, kept.stdout + kept.stderr
        assert forwarder.read_bytes() == b"@echo off\r\nrem the operator's own\r\n"
        assert "[9] forwarder kept:" in kept.stdout and "-ForceForwarder replaces it" in kept.stdout
        forced = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(prod),
                             "-Rehearsal", "-ReleaseId", "r-force", "-NoSeal", "-ForceForwarder")
        assert forced.returncode == EXIT_OK, forced.stdout + forced.stderr
        assert forwarder.read_bytes() == (TOOLS / "gepetto.cmd").read_bytes()
        assert "[9] forwarder replaced:" in forced.stdout
        assert not list(prod.glob("gepetto.cmd.*.tmp"))

    @pytest.mark.tier_b
    def test_the_activate_command_is_printed(self, released):
        assert "next: pwsh -NoProfile -File tools\\release\\activate.ps1 -ReleaseId v1.0.0" in released.result.stdout

    @pytest.mark.tier_b
    def test_the_temporary_archive_is_gone(self, released):
        assert not list(released.temp.glob("gepetto-materialize-*"))

    def test_a_rehearsal_names_its_directory_and_is_never_production(self, tmp_path):
        repo = build_repo(tmp_path)
        prod = tmp_path / "prod"
        result = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(prod),
                             "-Rehearsal", "-ReleaseId", "r1")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert not (prod / "releases" / TAG).exists()
        ident = sr.release_identity(root=prod / "releases" / "r1")
        assert ident.rehearsal is True and ident.tag == TAG

    # -- step 6: Caddy ---------------------------------------------------------

    def test_caddy_is_the_locked_binary_downloaded_once_and_cached(self, released):
        caddy = released.release / "Gepetto" / "EC" / "caddy" / "runtime" / "caddy.exe"
        assert caddy.read_bytes() == FIXTURE_EXE
        assert (released.prod / "tools" / "cache" / f"caddy-{CADDY_VERSION}.zip").read_bytes() == FIXTURE_ZIP
        assert f"[6] Caddy {CADDY_VERSION} (downloaded file:///" in released.result.stdout
        assert not list((released.prod / "tools" / "cache").glob("*.download"))

    @pytest.mark.tier_b
    def test_a_cache_hit_skips_the_download(self, tmp_path):
        """The URL names a file that does not exist: any download would fail."""
        repo = build_repo(tmp_path, lock={"url": (tmp_path / "nowhere" / "caddy.zip").as_uri()})
        prod = tmp_path / "prod"
        _write(prod / "tools" / "cache" / f"caddy-{CADDY_VERSION}.zip", FIXTURE_ZIP)
        result = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(prod),
                             "-Rehearsal", "-ReleaseId", "r-cache", "-NoSeal")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert f"[6] Caddy {CADDY_VERSION} (cache hit)" in result.stdout
        assert (prod / "releases" / "r-cache" / "Gepetto" / "EC" / "caddy" / "runtime" / "caddy.exe").read_bytes() == FIXTURE_EXE

    def test_a_corrupt_cache_is_discarded_and_replaced_by_one_download(self, tmp_path):
        repo = build_repo(tmp_path)
        prod = tmp_path / "prod"
        cached = prod / "tools" / "cache" / f"caddy-{CADDY_VERSION}.zip"
        _write(cached, b"not the archive")
        result = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(prod),
                             "-Rehearsal", "-ReleaseId", "r-corrupt", "-NoSeal")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert "[6] discarding the cached" in result.stdout
        assert "(downloaded file:///" in result.stdout
        assert cached.read_bytes() == FIXTURE_ZIP

    # -- step 6b: interpreter --------------------------------------------------

    def test_the_managed_interpreter_is_proven(self, released):
        version = released.manifest["python"]
        assert f"reports Python {version} (uv-managed, matches .python-version)" in released.result.stdout

    # -- step 5b: Assessment environment -----------------------------------------

    def test_the_assessment_venv_runs_its_lock_on_the_managed_base(self, released):
        venv = released.release / ASSESSMENT / ".venv"
        ran = subprocess.run(
            [str(venv / "Scripts" / "python.exe"), "-I", "-c", "import yaml, sys; print(sys.prefix)"],
            capture_output=True, text=True, creationflags=_NO_WINDOW,
        )
        assert ran.returncode == 0 and Path(ran.stdout.strip()) == venv, ran.stderr
        managed = Path(subprocess.run([_UV, "python", "dir"], capture_output=True, text=True,
                                      check=True).stdout.strip())
        homes = [venv_home(path) for path in (venv, released.release / ".venv")]
        assert homes[0] == homes[1] and homes[0].is_relative_to(managed)
        version = released.manifest["python"]
        assert "[5b] assessment environment: Gepetto\\E3\\assessment\\.venv" in released.result.stdout
        assert (f"reports Python {version} (uv-managed, matches Gepetto\\E3\\assessment\\.python-version)"
                in released.result.stdout)

    # -- step 6c: Epoptis Observer (BL-192 AP-9) ---------------------------------

    def test_the_observer_is_placed_after_6b_and_listed_by_step_7(self, released):
        """Binary and receipt are ordinary tree files: written before the
        inventory, so both are listed lines of `tree_digest`, and the receipt
        names the tag commit and the placed binary."""
        out = released.result.stdout
        assert out.index("[6b] assessment interpreter") < out.index("[6c] observer") < out.index("[7] ")
        listing = (released.release / "release.files.sha256").read_text(encoding="utf-8")
        listed = dict(reversed(line.split("  ", 1)) for line in listing.splitlines())
        exe, receipt_file = OBSERVER_FILES
        assert set(OBSERVER_FILES) <= set(listed)
        assert listed[exe] == _sha(released.release / exe)
        assert listed[receipt_file] == _sha(released.release / receipt_file)
        receipt = json.loads((released.release / receipt_file).read_text(encoding="utf-8"))
        assert receipt["commit"] == released.manifest["commit"]
        assert receipt["binary_sha256"] == listed[exe] and receipt["dirty"] is False
        shown = exe.replace("/", "\\")
        assert f"[6c] observer {shown} sha256 {listed[exe]}" in out

    def test_the_assessment_venv_is_listed_tree_content(self, released):
        listing = (released.release / "release.files.sha256").read_text(encoding="utf-8")
        listed = {line.split("  ", 1)[1] for line in listing.splitlines()}
        nested = expected_assessment_venv_paths(released.release)
        assert f"{ASSESSMENT}/.venv/pyvenv.cfg" in nested
        assert [p for p in nested if "/site-packages/yaml/" in p], "the locked wheel is not installed"
        assert set(nested) <= listed
        assert released.manifest["tree_digest"] == "sha256:" + _sha(released.release / "release.files.sha256")

    # -- step 8: seal ------------------------------------------------------------

    def test_the_sealed_release_refuses_writes_and_still_runs(self, released):
        release = released.release
        with pytest.raises(PermissionError):
            (release / "Gepetto" / "core.py").write_bytes(b"VALUE = 2\n")
        with pytest.raises(PermissionError), (release / "release.json").open("ab"):
            pass
        with pytest.raises(PermissionError):
            (release / "Gepetto" / "new.py").write_bytes(b"")
        with pytest.raises(PermissionError):
            (release / "docs" / "with space.txt").unlink()
        with pytest.raises(PermissionError):
            (release / "Gepetto" / "newdir").mkdir()
        assert (release / "Gepetto" / "core.py").read_bytes() == b"VALUE = 1\n"
        ran = subprocess.run(
            [str(release / ".venv" / "Scripts" / "python.exe"), "-c", "import Gepetto.core as c; print(c.VALUE)"],
            cwd=release, capture_output=True, text=True, creationflags=_NO_WINDOW,
        )
        assert ran.returncode == 0 and ran.stdout.strip() == "1", ran.stderr
        assert f"; unseal: icacls \"{release}\" /remove:d *{operator_sid()} /t" in released.result.stdout

    @pytest.mark.tier_b
    def test_the_documented_unseal_restores_writes(self, tmp_path):
        repo = build_repo(tmp_path)
        prod = tmp_path / "prod"
        result = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(prod))
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        target = prod / "releases" / TAG / "Gepetto" / "core.py"
        with pytest.raises(PermissionError):
            target.write_bytes(b"VALUE = 2\n")
        assert unseal(prod / "releases" / TAG).returncode == 0
        target.write_bytes(b"VALUE = 2\n")
        assert target.read_bytes() == b"VALUE = 2\n"


# --------------------------------------------------------------------------- #
# Digests recompute
# --------------------------------------------------------------------------- #


@pytest.mark.gepetto_proof("dev.release_tooling.oracle.integrity")
class TestDigestsRecompute:
    def test_the_file_list_is_canonical_and_is_the_tree(self, released):
        written = (released.release / "release.files.sha256").read_bytes()
        assert written == expected_tree_listing(released.release).encode("utf-8")
        assert b"\r" not in written and written.endswith(b"\n")
        paths = [line.split("  ", 1)[1] for line in written.decode("utf-8").splitlines()]
        assert paths == sorted(paths)
        assert "docs/with space.txt" in paths
        assert not [p for p in paths if p.startswith(".venv/") or "__pycache__" in p]
        assert "release.json" not in paths

    def test_tree_digest_recomputes(self, released):
        assert released.manifest["tree_digest"] == "sha256:" + _sha(released.release / "release.files.sha256")

    def test_venv_digest_recomputes(self, released):
        assert released.manifest["venv_digest"] == _digest_text(expected_venv_listing(released.release))

    def test_a_changed_file_no_longer_matches_its_listing(self, released, tmp_path):
        """The recompute is load-bearing: one byte moves the tree listing."""
        copy = tmp_path / "copy"
        shutil.copytree(released.release, copy, ignore=shutil.ignore_patterns(".venv"))
        (copy / "Gepetto" / "core.py").write_bytes(b"VALUE = 2\n")
        assert expected_tree_listing(copy).encode("utf-8") != (copy / "release.files.sha256").read_bytes()


# --------------------------------------------------------------------------- #
# Refusals before anything is created
# --------------------------------------------------------------------------- #

# Every command and method call of a script in source order, function bodies
# excluded -- what runs, top to bottom, before a guard can refuse. Parsed by
# PowerShell's own AST; nothing in the script is executed.
_EXECUTION_ORDER = """
$ast = [System.Management.Automation.Language.Parser]::ParseFile($args[0], [ref]$null, [ref]$null)
$calls = $ast.FindAll({ param($n)
    $n -is [System.Management.Automation.Language.CommandAst] -or
    $n -is [System.Management.Automation.Language.InvokeMemberExpressionAst] }, $true)
foreach ($n in ($calls | Sort-Object { $_.Extent.StartOffset })) {
    $p = $n.Parent
    while ($p -and $p -isnot [System.Management.Automation.Language.FunctionDefinitionAst]) { $p = $p.Parent }
    if ($p) { continue }
    if ($n -is [System.Management.Automation.Language.CommandAst]) {
        if ($n.InvocationOperator -eq 'Dot') { '.' } else { $n.GetCommandName() }
    } elseif ($n.Static) { $n.Expression.Extent.Text + '::' + $n.Member.Extent.Text }
    else { '.' + $n.Member.Extent.Text }
}
"""
# Calls that can run before the default-root guard: none touches the filesystem
# (`.` is the dot-source of release-common.ps1, pinned to run nothing itself).
_PURE_CALLS = frozenset({
    "Set-StrictMode", ".", "Join-Path", "Stop-Refused", "[System.IO.Path]::GetFullPath",
    ".TrimEnd", "[string]::Equals", "[System.Text.UTF8Encoding]::new",
})


def _order_violations(script: Path, guard: str | None = "Assert-NotRehearsalOnDefault") -> list[str]:
    """The calls ahead of `guard` (all of them when `guard` is None) that are not
    known pure; a missing guard is itself a violation."""
    out = subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-Command",
         f"& {{ {_EXECUTION_ORDER} }} '{script}'"],
        capture_output=True, text=True, check=True, creationflags=_NO_WINDOW,
    ).stdout.splitlines()
    if guard is not None:
        if guard not in out:
            return [f"{guard} missing"]
        out = out[:out.index(guard)]
    return [call for call in out if call not in _PURE_CALLS]


@pytest.mark.gepetto_proof("dev.release_tooling.oracle.refusal")
class TestRefusals:
    def test_an_existing_release_is_refused_and_left_untouched(self, released):
        before = (released.release / "release.json").read_bytes()
        result = materialize(released.repo, released.temp, "-Tag", TAG, "-ProdRoot", str(released.prod))
        assert result.returncode == EXIT_REFUSED
        assert "release already exists" in result.stderr
        assert (released.release / "release.json").read_bytes() == before

    @pytest.mark.parametrize("spelling", [None])
    def test_a_rehearsal_on_the_default_prod_root_is_refused(self, spelling):
        """The refusal at unit level: no tool run, never the real root as a target.

        A child PowerShell dot-sources `release-common.ps1` and asks the shared
        guard exactly what `materialize.ps1` asks it -- `GetFullPath` (a string
        operation) then `TrimEnd('\\')` -- for each spelling; "no -ProdRoot" is
        the script's own parameter default, read from its AST, not executed.
        That the guard runs before anything touches the filesystem is
        `test_the_default_root_guard_runs_before_any_filesystem_access`.
        """
        script = (
            f". '{COMMON}'; "
            f"$ast = [System.Management.Automation.Language.Parser]::ParseFile('{MATERIALIZE}', [ref]$null, [ref]$null); "
            "$default = ($ast.ParamBlock.Parameters | Where-Object { $_.Name.VariablePath.UserPath -eq 'ProdRoot' })"
            ".DefaultValue.SafeGetValue(); "
            f"$given = {'$default' if spelling is None else chr(39) + spelling + chr(39)}; "
            "$full = [System.IO.Path]::GetFullPath($given).TrimEnd('\\'); "
            "foreach ($rehearsal in @($true, $false)) { "
            "try { Assert-NotRehearsalOnDefault $rehearsal $full; 'allowed' } "
            "catch { if (Test-Refused $_) { 'refused: ' + $_.Exception.Message } else { throw } } }"
        )
        out = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, check=True, creationflags=_NO_WINDOW).stdout
        assert out.strip().splitlines() == [
            "refused: a rehearsal release is never materialized or activated on the default ProdRoot (D:\\Gepetto_Prod)",
            "allowed",  # a real release on the default root is what it is for
        ]

    def test_the_default_root_guard_runs_before_any_filesystem_access(self, tmp_path):
        """Source-order pin: in execution order (function bodies excluded), every
        command and method call ahead of `Assert-NotRehearsalOnDefault` is a pure
        one, and the dot-sourced `release-common.ps1` runs none at load. Proven
        non-vacuous on a copy with the guard moved behind the step-1 mutation."""
        assert _order_violations(TOOLS / "materialize.ps1") == []
        assert _order_violations(COMMON, guard=None) == []

        text = (TOOLS / "materialize.ps1").read_bytes().decode("utf-8")  # CRLF kept
        guard = "    Assert-NotRehearsalOnDefault ([bool]$Rehearsal) $prodFull\r\n"
        anchor = "    $created = $true\r\n"
        assert text.count(guard) == 1 and text.count(anchor) == 1
        moved = tmp_path / "materialize.ps1"
        moved.write_bytes(text.replace(guard, "").replace(anchor, anchor + guard).encode("utf-8"))
        assert "New-Item" in _order_violations(moved)

    def test_a_release_id_without_rehearsal_is_refused(self, released, tmp_path):
        result = materialize(released.repo, released.temp, "-Tag", TAG,
                             "-ProdRoot", str(tmp_path / "prod"), "-ReleaseId", "r1")
        assert result.returncode == EXIT_REFUSED
        assert "-ReleaseId names a rehearsal release" in result.stderr
        assert not (tmp_path / "prod").exists()

    def test_an_unknown_tag_is_refused(self, released, tmp_path):
        result = materialize(released.repo, released.temp, "-Tag", "v9.9.9", "-ProdRoot", str(tmp_path / "prod"))
        assert result.returncode == EXIT_REFUSED
        assert "no tag 'v9.9.9'" in result.stderr
        assert not (tmp_path / "prod").exists()

    def test_a_missing_caddy_lock_is_refused(self, tmp_path):
        repo = build_repo(tmp_path, caddy_lock=False)
        result = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(tmp_path / "prod"))
        assert result.returncode == EXIT_REFUSED
        assert "caddy.lock missing" in result.stderr
        assert not (tmp_path / "prod").exists()

    def test_a_tag_without_the_assessment_lock_is_refused_before_any_sync(self, tmp_path):
        repo = build_repo(tmp_path)
        (repo / ASSESSMENT / "uv.lock").unlink()
        _commit(repo, "no assessment lock", tag="v-nolock")
        result = materialize(repo, tmp_path / "temp", "-Tag", "v-nolock", "-ProdRoot", str(tmp_path / "prod"))
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert f"tag 'v-nolock' carries no {ASSESSMENT}/uv.lock" in result.stderr
        assert "[4]" not in result.stdout
        assert not (tmp_path / "prod").exists()

    def test_an_uncommitted_materializer_is_refused(self, tmp_path):
        repo = build_repo(tmp_path)
        _write(repo / "tools" / "release" / "stray.txt", "not committed\n")
        result = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(tmp_path / "prod"))
        assert result.returncode == EXIT_REFUSED
        assert "tools/release has uncommitted changes" in result.stderr
        assert not (tmp_path / "prod").exists()

    def test_no_seal_outside_a_rehearsal_is_refused(self, released, tmp_path):
        result = materialize(released.repo, released.temp, "-Tag", TAG,
                             "-ProdRoot", str(tmp_path / "prod"), "-NoSeal")
        assert result.returncode == EXIT_REFUSED
        assert "-NoSeal is for tests only and needs -Rehearsal" in result.stderr
        assert not (tmp_path / "prod").exists()

    def test_a_caddy_lock_without_both_hashes_is_refused(self, tmp_path):
        """The B1 shape {version,url,sha256} names no archive digest."""
        repo = build_repo(tmp_path, caddy_lock=False)
        _write(repo / "tools" / "release" / "caddy.lock",
               json.dumps({"version": CADDY_VERSION, "url": "https://example.invalid/c.zip", "sha256": EXE_SHA}))
        _commit(repo, "old lock shape")
        result = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(tmp_path / "prod"))
        assert result.returncode == EXIT_REFUSED
        assert "caddy.lock must hold exactly {exe_sha256,url,version,zip_sha256}" in result.stderr
        assert not (tmp_path / "prod").exists()


# --------------------------------------------------------------------------- #
# A failed step removes the partial release
# --------------------------------------------------------------------------- #


@pytest.mark.gepetto_proof("dev.release_tooling.oracle.recovery")
class TestAbortCleansUp:
    @pytest.mark.parametrize("step,path,content", [
        ("4 (uv sync)", "uv.lock", "this is [[[ not a lock\n"),
        ("5 (compileall)", "Gepetto/broken.py", "def broken(:\n"),
        ("5b (assessment uv sync)", f"{ASSESSMENT}/uv.lock", "this is [[[ not a lock\n"),
    ])
    def test_a_failed_step_is_named_and_the_partial_release_removed(self, tmp_path, step, path, content):
        repo = build_repo(tmp_path)
        _write(repo / path, content)
        _commit(repo, f"break step {step}", tag="v-broken")
        prod, temp = tmp_path / "prod", tmp_path / "temp"
        result = materialize(repo, temp, "-Tag", "v-broken", "-ProdRoot", str(prod))
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert f"FAILED at step {step}" in result.stderr
        assert "removed the partial release" in result.stderr
        assert (prod / "releases").is_dir()
        assert not (prod / "releases" / "v-broken").exists()
        assert not list(temp.glob("gepetto-materialize-*"))

    @pytest.mark.parametrize("corrupt_cache", [False], ids=["no-cache"])
    def test_a_zip_hash_mismatch_aborts_and_caches_nothing(self, tmp_path, corrupt_cache):
        """With a corrupt cache the script discards it and downloads exactly once
        more; that download mismatching too is the end, not a retry loop."""
        repo = build_repo(tmp_path, lock={"zip_sha256": "0" * 64})
        prod = tmp_path / "prod"
        cached = prod / "tools" / "cache" / f"caddy-{CADDY_VERSION}.zip"
        if corrupt_cache:
            _write(cached, b"not the archive")
        result = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(prod))
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert "FAILED at step 6 (caddy): zip_sha256 mismatch" in result.stderr
        assert result.stdout.count("[6] discarding the cached") == (1 if corrupt_cache else 0)
        assert "removed the partial release" in result.stderr
        assert not (prod / "releases" / TAG).exists()
        assert not cached.exists()
        assert not list(cached.parent.glob("*.download"))

    def test_an_exe_hash_mismatch_aborts(self, tmp_path):
        repo = build_repo(tmp_path, lock={"exe_sha256": "0" * 64})
        prod = tmp_path / "prod"
        result = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(prod))
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert "FAILED at step 6 (caddy): exe_sha256 mismatch" in result.stderr
        assert not (prod / "releases" / TAG).exists()
        # The archive itself verified, so it stays cached for the next attempt.
        assert (prod / "tools" / "cache" / f"caddy-{CADDY_VERSION}.zip").read_bytes() == FIXTURE_ZIP

    def test_an_interpreter_that_is_not_the_pin_aborts(self, tmp_path):
        """`3.14` lets uv pick any 3.14.x; a release names one exact interpreter."""
        repo = build_repo(tmp_path, python_pin=b"3.14\n")
        prod = tmp_path / "prod"
        result = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(prod))
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert "FAILED at step 6b (interpreter check)" in result.stderr
        assert "pins Python '3.14'" in result.stderr
        assert not (prod / "releases" / TAG).exists()

    @pytest.mark.parametrize("stand_in,detail", [
        pytest.param(observer_stand_in(fail="[FAIL] cargo build exited 101"),
                     "the observer release build failed (exit 1): [FAIL] cargo build exited 101", id="build-fails"),
        pytest.param(observer_stand_in(commit="0" * 40),
                     f"the observer receipt names commit {'0' * 40}, expected ", id="receipt-names-another-commit"),
        pytest.param(None, "the archive carries no Gepetto\\Epoptis\\dependency_reporting\\Invoke-Observer.ps1",
                     id="no-lane-command"),
    ])
    def test_an_observer_step_that_fails_is_6c_and_removes_the_release(self, tmp_path, stand_in, detail):
        """Step 6c ends like every other step: named, the partial release gone."""
        repo = build_repo(tmp_path)
        command = repo / OBSERVER_LANE_COMMAND
        if stand_in is None:
            command.unlink()
        else:
            _write(command, stand_in)
        _commit(repo, "break step 6c", tag="v-broken")
        prod, temp = tmp_path / "prod", tmp_path / "temp"
        result = materialize(repo, temp, "-Tag", "v-broken", "-ProdRoot", str(prod))
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert f"FAILED at step 6c (observer): {detail}" in result.stderr
        assert "removed the partial release" in result.stderr
        assert not (prod / "releases" / "v-broken").exists()
        assert "[7] " not in result.stdout

    def test_an_assessment_interpreter_that_is_not_its_pin_aborts(self, tmp_path):
        """The nested world is held to the root's one interpreter, not only to its own pin."""
        repo = build_repo(tmp_path, assessment_pin=b"3.14\n")
        prod = tmp_path / "prod"
        result = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(prod))
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert "FAILED at step 6b (interpreter check)" in result.stderr
        assert "pins Python '3.14' in Gepetto\\E3\\assessment\\.python-version" in result.stderr
        assert "removed the partial release" in result.stderr
        assert not (prod / "releases" / TAG).exists()


# --------------------------------------------------------------------------- #
# Access denial primitives (release-common.ps1): temporary trees only
# --------------------------------------------------------------------------- #

ACTIVATE = TOOLS / "activate.ps1"

# The common file dot-sourced, one block run, its value as one JSON line;
# a refusal exits 2, any other failure 1 (the release tools' convention).
_ACCESS_HARNESS = """\
$ErrorActionPreference = 'Stop'
. '{common}'
{seam}
try {{
    $value = & {{ {body} }}
    [Console]::Out.WriteLine((ConvertTo-Json -InputObject $value -Depth 8 -Compress))
    exit 0
}} catch {{
    if (Test-Refused $_) {{ [Console]::Error.WriteLine("refused: $($_.Exception.Message)"); exit 2 }}
    [Console]::Error.WriteLine("failed: $($_.Exception.Message)")
    exit 1
}}
"""

# Deny-Access ended after its second Deny: an interruption between items.
_INTERRUPTED_DENY = ("$add = ${function:Add-AccessDeny}; $global:denies = 0; "
                     "function Add-AccessDeny([string]$Path, [string]$Kind) { "
                     "$global:denies++; if ($global:denies -gt 2) { throw 'injected failure' }; & $add $Path $Kind }")

# Own rules of the fixture tree: own.txt grants Users read, prot is protected.
_OWN_RULES = """\
$f = [System.IO.FileInfo]::new('{own}')
$a = [System.IO.FileSystemAclExtensions]::GetAccessControl($f)
$a.AddAccessRule([System.Security.AccessControl.FileSystemAccessRule]::new(
    [System.Security.Principal.SecurityIdentifier]'S-1-5-32-545', 'Read', 'Allow'))
[System.IO.FileSystemAclExtensions]::SetAccessControl($f, $a)
$d = [System.IO.DirectoryInfo]::new('{prot}')
$b = [System.IO.FileSystemAclExtensions]::GetAccessControl($d)
$b.SetAccessRuleProtection($true, $true)
[System.IO.FileSystemAclExtensions]::SetAccessControl($d, $b)
"""


def _access(body: str, *, seam: str = "", common: Path = COMMON) -> subprocess.CompletedProcess:
    script = _ACCESS_HARNESS.format(common=common, seam=seam, body=body)
    return subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                          text=True, timeout=300, creationflags=_NO_WINDOW)


def _value(result: subprocess.CompletedProcess):
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def _ps(text: str) -> str:
    return text.replace("'", "''")


@dataclass(frozen=True)
class AccessTree:
    root: Path
    backup: Path

    def save(self) -> dict:
        return _value(_access(f"Save-AccessState @('{_ps(str(self.root))}') '{_ps(str(self.backup))}'"))

    def deny(self, seam: str = "") -> subprocess.CompletedProcess:
        return _access(f"Deny-Access '{_ps(str(self.backup))}'", seam=seam)

    def test(self, *critical: Path) -> dict:
        paths = ", ".join(f"'{_ps(str(p))}'" for p in critical) or ""
        return _value(_access(f"Test-AccessDenied '{_ps(str(self.backup))}' @({paths})"))

    def restore(self) -> subprocess.CompletedProcess:
        return _access(f"Restore-Access '{_ps(str(self.backup))}'")


def _restore_or_unseal(root: Path, backup: Path) -> None:
    """The finalizer: restore from the backup, else remove this account's
    Deny ACEs (the documented unseal), then the tree must be removable."""
    if backup.exists() and _access(f"Restore-Access '{_ps(str(backup))}'").returncode == 0:
        pass
    else:
        subprocess.run(["icacls", str(root), "/remove:d", f"*{operator_sid()}", "/t", "/c", "/q"],
                       capture_output=True, creationflags=_NO_WINDOW)
    shutil.rmtree(root)


@pytest.fixture
def access_tree(tmp_path):
    """root/a/b/c/deep.txt, own.txt (an own rule), prot/inner/p.txt (protected
    inheritance), target/t.txt and the junction link -> target, inside the
    root as `current` is in a ProdRoot. The backup lies beside the root."""
    root = tmp_path / "tree"
    for path, text in (("a/b/c/deep.txt", "deep"), ("own.txt", "own"), ("prot/inner/p.txt", "p"),
                       ("target/t.txt", "t")):
        _write(root / path, text)
    subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "link"), str(root / "target")], check=True,
                   capture_output=True, creationflags=_NO_WINDOW)
    _value(_access(_OWN_RULES.format(own=_ps(str(root / "own.txt")), prot=_ps(str(root / "prot"))) + "$true"))
    tree = AccessTree(root, tmp_path / "access-backup.json")
    yield tree
    _restore_or_unseal(root, tree.backup)


def _python_denials(root: Path) -> dict[str, str]:
    """What each operation raises from Python on the denied tree."""
    attempts = {
        "open own.txt": lambda: (root / "own.txt").read_bytes(),
        "open deep.txt": lambda: (root / "a" / "b" / "c" / "deep.txt").read_bytes(),
        "listdir root": lambda: os.listdir(root),
        "listdir link": lambda: os.listdir(root / "link"),
        "create": lambda: (root / "new.txt").open("x").close(),
    }
    seen = {}
    for name, attempt in attempts.items():
        try:
            attempt()
            seen[name] = "open"
        except OSError as error:
            seen[name] = type(error).__name__
    return seen


class TestAccessDenial:
    """Save-AccessState / Deny-Access / Test-AccessDenied / Restore-Access:
    a tree made inaccessible to this non-elevated account and restored
    exactly by it."""

    def test_save_records_root_own_rules_protection_and_junctions_and_reads_back(self, access_tree, tmp_path):
        saved = access_tree.save()
        assert (saved["Walked"], saved["Recorded"]) == (12, 4)
        doc = json.loads(access_tree.backup.read_text(encoding="utf-8"))
        assert (doc["kind"], doc["schema_version"], doc["sid"]) == ("gepetto.access-state", 1, operator_sid())
        [root] = doc["roots"]
        assert Path(root["root"]) == access_tree.root and root["foreign_owned"] == []
        items = {item["path"]: item for item in root["items"]}
        assert {p: (i["kind"], i["protected"]) for p, i in items.items()} == {
            ".": ("directory", False), "link": ("reparse", False), "own.txt": ("file", False), "prot": ("directory", True)}
        assert "(A;;FR;;;BU)" in items["own.txt"]["sddl"] and items["prot"]["sddl"].count("D:P") == 1
        assert {i["owner"] for i in items.values()} == {operator_sid()}

        root_str = _ps(str(access_tree.root))
        elsewhere = _ps(str(tmp_path / "other.json"))
        tool = tmp_path / "tool"
        _write(tool / "tools" / "release" / "release-common.ps1", COMMON.read_bytes())
        locked = access_tree.root / "a" / "b"
        refusals = [
            (f"Save-AccessState @('{root_str}') '{root_str}\\inside.json'", COMMON, "lies inside the root"),
            (f"Save-AccessState @('{_ps(tmp_path.anchor)}') '{elsewhere}'", COMMON, "is a drive root"),
            (f"Save-AccessState @('{_ps(str(tmp_path / 'missing'))}') '{elsewhere}'", COMMON, "does not exist"),
            (f"Save-AccessState @('{_ps(str(tool))}') '{elsewhere}'", tool / "tools" / "release" / "release-common.ps1",
             "contains the running tool tree"),
            (f"Save-AccessState @('{root_str}') '{_ps(str(access_tree.backup))}'", COMMON, "already exists"),
        ]
        for body, common, named in refusals:
            result = _access(body, common=common)
            assert result.returncode == EXIT_REFUSED and named in result.stderr, (named, result.stderr)
        deny_list = (f"$d = [System.IO.DirectoryInfo]::new('{_ps(str(locked))}'); "
                     "$a = [System.IO.FileSystemAclExtensions]::GetAccessControl($d); "
                     "$a.AddAccessRule([System.Security.AccessControl.FileSystemAccessRule]::new("
                     "[System.Security.Principal.WindowsIdentity]::GetCurrent().User, 'ListDirectory', 'Deny')); "
                     "[System.IO.FileSystemAclExtensions]::SetAccessControl($d, $a); $true")
        _value(_access(deny_list))
        try:
            unreadable = _access(f"Save-AccessState @('{root_str}') '{elsewhere}'")
        finally:
            subprocess.run(["icacls", str(locked), "/remove:d", f"*{operator_sid()}", "/c", "/q"],
                           capture_output=True, creationflags=_NO_WINDOW)
        assert unreadable.returncode == EXIT_REFUSED, unreadable.stdout + unreadable.stderr
        assert "cannot be recorded completely" in unreadable.stderr
        assert not (tmp_path / "other.json").exists(), "an incomplete walk is never saved"

    def test_a_denied_tree_refuses_every_operation_from_powershell_and_python(self, access_tree):
        access_tree.save()
        denied = access_tree.deny()
        assert denied.returncode == 0, denied.stdout + denied.stderr
        root = access_tree.root
        seen = access_tree.test(root / "a" / "b" / "c" / "deep.txt", root / "a" / "b", root / "prot" / "inner" / "p.txt",
                                root / "link" / "t.txt")
        assert seen["State"] == "DENIED", seen["Findings"]
        assert {f["Operation"] for f in seen["Findings"]} == {"list", "create", "read", "write", "execute"}
        assert _python_denials(root) == dict.fromkeys(
            ("open own.txt", "open deep.txt", "listdir root", "listdir link", "create"), "PermissionError")
        assert not (root / "a" / "b" / "c" / "deep.txt").exists() and not (root / "own.txt").exists()

    def test_a_directory_is_written_into_only_when_its_listing_is_denied_and_a_probe_never_stays(self, access_tree):
        """Test-AccessDenied on an undenied tree creates nothing: a directory
        whose listing is open is not written into. A directory whose listing
        alone is denied takes the create attempt; the probe counts as open and
        is removed. A probe that cannot be removed fails (exit 1) naming the
        file. Failure mechanism: the check, run on an undenied handed-over
        root, wrote into it, or left a probe there whose removal failed
        silently."""
        root, target = access_tree.root, access_tree.root / "a"
        access_tree.save()
        stamps = {d: d.stat().st_mtime_ns for d in (root, target, root / "prot")}
        seen = access_tree.test(target)
        assert seen["State"] == "OPEN" and "create" not in {f["Operation"] for f in seen["Findings"]}, seen["Findings"]
        assert {d: d.stat().st_mtime_ns for d in stamps} == stamps, "nothing is created in an open directory"

        deny = ("$d = [System.IO.DirectoryInfo]::new('{path}'); $x = [System.IO.FileSystemAclExtensions]::GetAccessControl($d); "
                "$me = [System.Security.Principal.WindowsIdentity]::GetCurrent().User; {rules}"
                "[System.IO.FileSystemAclExtensions]::SetAccessControl($d, $x); $true")
        no_list = "$x.AddAccessRule([System.Security.AccessControl.FileSystemAccessRule]::new($me, 'ListDirectory', 'Deny')); "
        no_delete = ("$x.AddAccessRule([System.Security.AccessControl.FileSystemAccessRule]::new($me, "
                     "'Delete, DeleteSubdirectoriesAndFiles', 'ObjectInherit', 'None', 'Deny')); ")
        unseal = ["icacls", str(target), "/remove:d", f"*{operator_sid()}", "/t", "/c", "/q"]
        probes = lambda: sorted(p.name for p in target.iterdir() if p.name.startswith(".access-probe-"))  # noqa: E731
        as_directory = (f"Test-AccessDenied '{_ps(str(access_tree.backup))}' @() "
                        f"@(@{{ kind = 'directory'; path = '{_ps(str(target))}' }})")

        _value(_access(deny.format(path=_ps(str(target)), rules=no_list)))
        try:
            seen = _value(_access(as_directory))
        finally:
            subprocess.run(unseal, capture_output=True, creationflags=_NO_WINDOW)
        outcomes = {f["Operation"]: f["Outcome"] for f in seen["Findings"] if f["Path"] == str(target)}
        assert outcomes == {"list": "denied", "create": "open"}, seen["Findings"]
        assert probes() == [], "the probe that came into being is removed"

        _value(_access(deny.format(path=_ps(str(target)), rules=no_list + no_delete)))
        try:
            stuck = _access(as_directory)
        finally:
            subprocess.run(unseal, capture_output=True, creationflags=_NO_WINDOW)
        [left] = probes()
        assert stuck.returncode == EXIT_FAILED, stuck.stdout + stuck.stderr
        assert f"the access probe {target / left} was created and cannot be removed" in stuck.stderr
        (target / left).unlink()

    def test_restore_from_denied_is_exact_readable_and_repeatable(self, access_tree):
        access_tree.save()
        assert access_tree.deny().returncode == 0
        first = access_tree.restore()
        assert first.returncode == 0, first.stdout + first.stderr
        assert json.loads(first.stdout)["State"] == "PASS"
        assert (access_tree.root / "a" / "b" / "c" / "deep.txt").read_text(encoding="utf-8") == "deep"
        assert (access_tree.root / "link" / "t.txt").read_text(encoding="utf-8") == "t"
        again = access_tree.restore()
        assert again.returncode == 0 and json.loads(again.stdout)["State"] == "PASS", again.stderr
        assert access_tree.test()["State"] == "OPEN"

    def test_an_interrupted_deny_is_partial_and_restores(self, access_tree):
        access_tree.save()
        interrupted = access_tree.deny(_INTERRUPTED_DENY)
        assert interrupted.returncode == EXIT_FAILED and "injected failure" in interrupted.stderr, interrupted.stderr
        seen = access_tree.test(access_tree.root / "prot" / "inner" / "p.txt")
        assert seen["State"] == "PARTIAL", seen["Findings"]
        # Not yet denied: the protected folder (no inherited Deny reaches it)
        # and own.txt, whose explicit Users:Read precedes the inherited Deny.
        assert {f["Path"] for f in seen["Findings"] if f["Outcome"] != "denied"} == {
            str(access_tree.root / "prot"), str(access_tree.root / "prot" / "inner" / "p.txt"),
            str(access_tree.root / "own.txt")}
        restored = access_tree.restore()
        assert restored.returncode == 0, restored.stdout + restored.stderr
        assert access_tree.test()["State"] == "OPEN"

    def test_deny_without_a_valid_backup_or_for_other_roots_refuses(self, access_tree, tmp_path):
        missing = _access(f"Deny-Access '{_ps(str(access_tree.backup))}'")
        assert missing.returncode == EXIT_REFUSED and "is not valid" in missing.stderr, missing.stderr
        access_tree.save()
        other = tmp_path / "other-tree"
        _write(other / "x" / "y.txt", "y")
        doc = json.loads(access_tree.backup.read_text(encoding="utf-8"))
        doc["roots"][0]["root"] = str(other)
        foreign = tmp_path / "foreign-backup.json"
        foreign.write_text(json.dumps(doc), encoding="utf-8")
        refused = _access(f"Deny-Access '{_ps(str(foreign))}'")
        assert refused.returncode == EXIT_REFUSED, refused.stdout + refused.stderr
        assert "the present access state does not match the backup" in refused.stderr
        broken = tmp_path / "broken.json"
        broken.write_text("{", encoding="utf-8")
        assert _access(f"Deny-Access '{_ps(str(broken))}'").returncode == EXIT_REFUSED
        assert (other / "x" / "y.txt").read_text(encoding="utf-8") == "y"
        assert access_tree.test()["State"] == "OPEN", "nothing was denied"

    def test_a_denied_prod_root_stops_activate_resume_at_its_lock_write(self, tmp_path):
        """A ProdRoot with a frozen current generation, denied: activate
        -Resume of this checkout fails writing release.lock (exit 1); after
        the restore the freeze record and the pointers are byte-unchanged."""
        prod = tmp_path / "prod"
        _write(prod / "releases" / "r1" / "release.json", "{}")
        _write(prod / "instance" / "runtime.local.json", json.dumps({"paths": {"data_dir": str(tmp_path / "state")}}))
        freeze = prod / "release-ops" / "generation-frozen" / "r1.json"
        _write(freeze, json.dumps({"kind": "gepetto.generation-freeze", "schema_version": 1, "generation": "r1",
                                   "operation": {"kind": "cutover", "id": "x"}, "frozen_at": "2026-12-03T00:00:00.000Z",
                                   "complete": True, "files": []}))
        subprocess.run(["cmd", "/c", "mklink", "/J", str(prod / "current"), str(prod / "releases" / "r1")], check=True,
                       capture_output=True, creationflags=_NO_WINDOW)
        before = (freeze.read_bytes(), os.readlink(prod / "current"))
        tree = AccessTree(prod, tmp_path / "prod-access.json")
        try:
            tree.save()
            assert tree.deny().returncode == 0
            assert tree.test(prod / "current", freeze)["State"] == "DENIED"
            result = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-File", str(ACTIVATE), "-Resume",
                                     "-ProdRoot", str(prod)], capture_output=True, text=True, timeout=300,
                                    creationflags=_NO_WINDOW)
            assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
            assert "activate: FAILED: " in result.stderr and "release.lock" in result.stderr, result.stderr
            assert tree.restore().returncode == 0
            assert (freeze.read_bytes(), os.readlink(prod / "current")) == before
            assert not (prod / "release.lock").exists() and not (prod / "activation.json").exists()
        finally:
            _restore_or_unseal(prod, tree.backup)
