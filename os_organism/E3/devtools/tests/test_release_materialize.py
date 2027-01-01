"""`tools/release/materialize.ps1` -- a git tag becomes a self-verifying release root.

BL-162 AP-3 WO-3-B1/B2. Every case drives the real script under PowerShell 7
against a scratch repository built in `tmp_path` (a copy of the script, a fixture
`caddy.lock`, a root uv project -- dependency-free, except that the shared
`released` fixture pins one wheel so both worlds carry cache-sourced files --
an Assessment project pinning one wheel, a lightweight tag) and a scratch
ProdRoot beside it. The script has no default root (BL-203): a missing, blank or
relative `-ProdRoot` is refused before anything is read or created, and a
rehearsal is refused at an isolated production-like root
(`rehearsal_target_root`) that is listed and hashed before and after
(`tree_state`); the guard's place ahead of any filesystem access is a
source-order pin.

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
import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pytest

from os_organism.E3.devtools.tests.release_fixtures import (  # noqa: F401 - autouse fixtures
    ASSESSMENT,
    CADDY_VERSION,
    EXE_SHA,
    EXIT_FAILED,
    EXIT_OK,
    EXIT_REFUSED,
    FIXTURE_EXE,
    FIXTURE_ZIP,
    HOST_PIN,
    OBSERVER_FILES,
    OBSERVER_LANE_COMMAND,
    PRODUCTION_TARGET_CASES,
    PWSH,
    REHEARSAL_TARGET_CASES,
    REPO_ROOT,
    SKIP_UNLESS_TOOLING,
    TAG,
    TOOLS,
    build_repo,
    child_env,
    expected_assessment_venv_paths,
    expected_tree_listing,
    expected_venv_listing,
    host_pin,
    isolated_instance_roots,
    materialize,
    mirror_zip,
    observer_stand_in,
    operator_sid,
    production_target_root,
    rehearsal_target_root,
    tree_state,
    unseal,
    unseal_scratch_releases,
    venv_home,
)
from os_organism.E3.devtools.tests.release_fixtures import NO_WINDOW as _NO_WINDOW
from os_organism.E3.devtools.tests.release_fixtures import UV as _UV
from os_organism.E3.devtools.tests.release_fixtures import commit as _commit
from os_organism.E3.devtools.tests.release_fixtures import digest_text as _digest_text
from os_organism.E3.devtools.tests.release_fixtures import git as _git
from os_organism.E3.devtools.tests.release_fixtures import sha as _sha
from os_organism.E3.devtools.tests.release_fixtures import write as _write
from os_organism.persistence import state_root as sr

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
    # Both worlds install a cached wheel (pyyaml, like the Assessment world), and
    # the caller asks uv to hardlink: the copy-mode proof then has cache-sourced
    # files to inspect in each venv (`TestDigestsRecompute`).
    repo = build_repo(base, dependencies=("pyyaml",), extra={HOST_PIN: host_pin(base)})
    prod, temp = base / "prod", base / "temp"
    result = materialize(repo, temp, "-Tag", TAG, "-ProdRoot", str(prod), UV_LINK_MODE="hardlink")
    assert result.returncode == EXIT_OK, result.stdout + result.stderr
    yield Materialized(repo, prod, temp, prod / "releases" / TAG, result)
    unseal(prod / "releases" / TAG)


# --------------------------------------------------------------------------- #
# Happy path
# --------------------------------------------------------------------------- #


@pytest.mark.os_organism_proof("dev.release_tooling.non_vacuity")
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
            layout=ident.layout,
        )
        # The fixture tag carries the os_organism package: a v2 manifest of that layout.
        assert (ident.layout.package, ident.layout.env_prefix) == ("os_organism", "OS_ORGANISM_")

    def test_the_manifest_is_exactly_v2_with_provenance(self, released):
        """The fixture tag carries the os_organism package, so the manifest is v2:
        the v1 keys plus that ``package`` (BL-205)."""
        doc = released.manifest
        assert set(doc) == MANIFEST_KEYS | {"package"}
        assert doc["schema_version"] == 2 and doc["package"] == "os_organism" and doc["rehearsal"] is False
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
        assert (release / "os_organism" / "core.py").read_bytes() == b"VALUE = 1\n"
        assert (release / "os_organism" / "bin" / "run.cmd").read_bytes() == b"@echo off\r\nexit /b 0\r\n"
        assert (release / "docs" / "with space.txt").is_file()
        assert list((release / "os_organism" / "__pycache__").glob("core.*.pyc")), "step 5 did not run"
        assert (release / ".venv" / "Scripts" / "python.exe").is_file()
        assert not (release / ".git").exists()

    # -- step 9: the forwarder (WO-3-C2) -----------------------------------------

    @pytest.mark.tier_b
    def test_the_forwarder_is_installed_beside_releases(self, released):
        """The install set is os.cmd alone (BL-205 WO-R-1): the retired
        gepetto.cmd is never installed, not even into an empty ProdRoot."""
        assert (released.prod / "os.cmd").read_bytes() == (TOOLS / "os.cmd").read_bytes()
        assert f"[9] forwarder installed: {released.prod / 'os.cmd'}" in released.result.stdout
        assert not (released.prod / "gepetto.cmd").exists()

    @pytest.mark.tier_b
    def test_an_existing_forwarder_is_kept_unless_forced(self, tmp_path):
        """An existing os.cmd is kept; -ForceForwarder replaces it. A legacy
        gepetto.cmd a ProdRoot still holds is left exactly as found either
        way (BL-205 WO-R-1): neither installed, replaced nor removed."""
        repo = build_repo(tmp_path)
        prod = tmp_path / "prod"
        forwarder, legacy = prod / "os.cmd", prod / "gepetto.cmd"
        own, legacy_bytes = b"@echo off\r\nrem the operator's own\r\n", b"@echo off\r\nrem the retired forwarder\r\n"
        _write(forwarder, own)
        _write(legacy, legacy_bytes)
        kept = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(prod),
                           "-Rehearsal", "-ReleaseId", "r-keep", "-NoSeal")
        assert kept.returncode == EXIT_OK, kept.stdout + kept.stderr
        assert forwarder.read_bytes() == own
        assert f"[9] forwarder kept: {forwarder}" in kept.stdout and "-ForceForwarder replaces it" in kept.stdout
        forced = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(prod),
                             "-Rehearsal", "-ReleaseId", "r-force", "-NoSeal", "-ForceForwarder")
        assert forced.returncode == EXIT_OK, forced.stdout + forced.stderr
        assert forwarder.read_bytes() == (TOOLS / "os.cmd").read_bytes()
        assert f"[9] forwarder replaced: {forwarder}" in forced.stdout
        for result in (kept, forced):
            assert "gepetto.cmd" not in result.stdout
        assert legacy.read_bytes() == legacy_bytes
        assert not list(prod.glob("*.cmd.*.tmp"))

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
        caddy = released.release / "os_organism" / "EC" / "caddy" / "runtime" / "caddy.exe"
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
        assert (prod / "releases" / "r-cache" / "os_organism" / "EC" / "caddy" / "runtime" / "caddy.exe").read_bytes() == FIXTURE_EXE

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

    # -- step 6a: hosts of the language adapters ---------------------------------

    def test_a_pinned_host_is_cached_before_the_observer_build_reads_it(self, released):
        out, cache = released.result.stdout, released.prod / "tools" / "cache"
        assert (cache / mirror_zip(released.repo.parent).name).read_bytes() == FIXTURE_ZIP
        assert out.index("[6a] fixture-host 1.0.0 (downloaded file:///") < out.index("[6b] ")
        assert f"hosts from '{cache}'" in out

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
        assert "[5b] assessment environment: os_organism\\E3\\assessment\\.venv" in released.result.stdout
        assert (f"reports Python {version} (uv-managed, matches os_organism\\E3\\assessment\\.python-version)"
                in released.result.stdout)

    # -- step 6c: Epoptis Observer (BL-192 AP-9) ---------------------------------

    def test_the_observer_is_placed_after_6b_and_listed_by_step_7(self, released):
        """Binary and receipt are ordinary tree files: written before the
        inventory, so both are listed lines of `tree_digest`, and the receipt
        names the tag commit and the placed binary. The [6c] line names the
        rustc and cargo the receipt records as having built it."""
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
        shown, shown_receipt = (path.replace("/", "\\") for path in OBSERVER_FILES)
        toolchain = receipt["toolchain"]
        assert (f"[6c] observer {shown} sha256 {listed[exe]} ({receipt['version']}); "
                f"built by {toolchain['rustc']} | {toolchain['cargo']}; receipt {shown_receipt}") in out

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
            (release / "os_organism" / "core.py").write_bytes(b"VALUE = 2\n")
        with pytest.raises(PermissionError), (release / "release.json").open("ab"):
            pass
        with pytest.raises(PermissionError):
            (release / "os_organism" / "new.py").write_bytes(b"")
        with pytest.raises(PermissionError):
            (release / "docs" / "with space.txt").unlink()
        with pytest.raises(PermissionError):
            (release / "os_organism" / "newdir").mkdir()
        assert (release / "os_organism" / "core.py").read_bytes() == b"VALUE = 1\n"
        ran = subprocess.run(
            [str(release / ".venv" / "Scripts" / "python.exe"), "-c", "import os_organism.core as c; print(c.VALUE)"],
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
        target = prod / "releases" / TAG / "os_organism" / "core.py"
        with pytest.raises(PermissionError):
            target.write_bytes(b"VALUE = 2\n")
        assert unseal(prod / "releases" / TAG).returncode == 0
        target.write_bytes(b"VALUE = 2\n")
        assert target.read_bytes() == b"VALUE = 2\n"


# --------------------------------------------------------------------------- #
# Digests recompute
# --------------------------------------------------------------------------- #


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.integrity")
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

    @pytest.mark.parametrize("venv", [".venv", f"{ASSESSMENT}/.venv"], ids=["root", "assessment"])
    def test_no_venv_file_shares_its_file_object(self, released, venv):
        """F203-18: a venv file hardlinked to uv's cache is one file object with
        the cache entry, so a cache prune or rewrite changes or deletes a sealed
        release's file (F203-17). The fixture asks for hardlinks through
        UV_LINK_MODE; materialize's `--link-mode copy` must win. Across volumes uv
        cannot link at all, so the proof could not fail there: it skips, visibly."""
        cache = Path(subprocess.run([_UV, "cache", "dir"], capture_output=True, text=True, check=True,
                                    env=child_env(released.temp), creationflags=_NO_WINDOW).stdout.strip())
        assert cache.is_dir(), f"uv names a cache directory that does not exist: {cache}"
        if cache.stat().st_dev != released.release.stat().st_dev:
            pytest.skip(f"uv cache {cache} and release {released.release} are not on one volume: "
                        "uv cannot hardlink across volumes, so this proof cannot fail here")
        root = released.release / venv
        files = [p for p in root.rglob("*") if p.is_file() and not p.is_symlink()]
        assert [p for p in files if p.match("*/site-packages/yaml/__init__.py")], f"no cached wheel in {root}"
        linked = sorted(str(p.relative_to(root)) for p in files if p.stat().st_nlink > 1)
        assert linked == [], f"{len(linked)} files of {venv} share their file object: {linked[:5]}"

    def test_a_changed_file_no_longer_matches_its_listing(self, released, tmp_path):
        """The recompute is load-bearing: one byte moves the tree listing."""
        copy = tmp_path / "copy"
        shutil.copytree(released.release, copy, ignore=shutil.ignore_patterns(".venv"))
        (copy / "os_organism" / "core.py").write_bytes(b"VALUE = 2\n")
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
# The calls of one function's body, in source order (nested functions excluded).
_FUNCTION_CALLS = """
$ast = [System.Management.Automation.Language.Parser]::ParseFile($args[0], [ref]$null, [ref]$null)
$name = $args[1]
$fn = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
    $n.Name -eq $name }, $true)
$calls = $fn.Body.FindAll({ param($n)
    $n -is [System.Management.Automation.Language.CommandAst] -or
    $n -is [System.Management.Automation.Language.InvokeMemberExpressionAst] }, $true)
foreach ($n in ($calls | Sort-Object { $_.Extent.StartOffset })) {
    if ($n -is [System.Management.Automation.Language.CommandAst]) { $n.GetCommandName() }
    elseif ($n.Static) { $n.Expression.Extent.Text + '::' + $n.Member.Extent.Text }
    else { '.' + $n.Member.Extent.Text }
}
"""
# Calls that can run before the rehearsal guard: none touches the filesystem
# (`.` is the dot-source of release-common.ps1, pinned to run nothing itself;
# `Assert-ProdRootArgument` is string and path arithmetic, its body pinned to
# these calls too).
_PURE_CALLS = frozenset({
    "Set-StrictMode", ".", "Join-Path", "Stop-Refused", "[System.IO.Path]::GetFullPath",
    ".TrimEnd", "[System.Text.UTF8Encoding]::new", "Assert-ProdRootArgument",
    "[string]::IsNullOrWhiteSpace", "[System.IO.Path]::IsPathFullyQualified",
})
_GUARD = "Assert-RehearsalTargetAllowed"


def _pwsh_lines(program: str, *args: str) -> list[str]:
    quoted = " ".join(f"'{arg}'" for arg in args)
    return subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-Command", f"& {{ {program} }} {quoted}"],
        capture_output=True, text=True, check=True, creationflags=_NO_WINDOW,
    ).stdout.splitlines()


def _order_violations(script: Path, guard: str | None = _GUARD) -> list[str]:
    """The calls ahead of `guard` (all of them when `guard` is None) that are not
    known pure; a missing guard is itself a violation."""
    out = _pwsh_lines(_EXECUTION_ORDER, str(script))
    if guard is not None:
        if guard not in out:
            return [f"{guard} missing"]
        out = out[:out.index(guard)]
    return [call for call in out if call not in _PURE_CALLS]


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.refusal")
class TestRefusals:
    def test_an_existing_release_is_refused_and_left_untouched(self, released):
        before = (released.release / "release.json").read_bytes()
        result = materialize(released.repo, released.temp, "-Tag", TAG, "-ProdRoot", str(released.prod))
        assert result.returncode == EXIT_REFUSED
        assert "release already exists" in result.stderr
        assert (released.release / "release.json").read_bytes() == before

    @pytest.mark.parametrize("given", [None, "", "   ", "no-such-rel\\prod"],
                             ids=["missing", "empty", "blank", "relative"])
    @pytest.mark.parametrize("rehearsal", [False, True], ids=["release", "rehearsal"])
    def test_no_absolute_prod_root_is_refused_with_one_line(self, released, tmp_path, given, rehearsal):
        """There is no default root: without an absolute `-ProdRoot` the script
        refuses with one line, no prompt (-NonInteractive), and creates nothing --
        neither under the scratch tree nor at the relative path's spelling."""
        args = ["-Tag", TAG, *(["-Rehearsal", "-ReleaseId", "r9"] if rehearsal else [])]
        if given is not None:
            args += ["-ProdRoot", given]
        temp = tmp_path / "temp"
        temp.mkdir()
        before = tree_state(tmp_path)
        result = materialize(released.repo, temp, *args)
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert result.stderr.strip().splitlines() == [
            "materialize: refused: -ProdRoot is required and must be an absolute path: the release tools have "
            f"no default root (given: '{given or ''}'); nothing was changed"]
        assert "next:" not in result.stdout
        assert tree_state(tmp_path) == before
        assert not Path("no-such-rel").exists()

    @pytest.mark.parametrize("case", [case for case, letter in REHEARSAL_TARGET_CASES.items() if letter])
    def test_a_rehearsal_is_refused_at_a_root_showing_production_authority(self, released, tmp_path, case):
        """WO MUST 2 at materialize, before anything is created: an isolated
        production-like root showing any of cases a-f refuses `-Rehearsal`
        with one line, and the root, its state root and every alias beside it
        are unchanged, listing and bytes."""
        root = rehearsal_target_root(tmp_path / "case", case)
        before = tree_state(tmp_path / "case")
        result = materialize(released.repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(root),
                             "-Rehearsal", "-ReleaseId", "r9")
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        lines = result.stderr.strip().splitlines()
        assert len(lines) == 1, result.stderr
        assert lines[0].startswith("materialize: refused: a rehearsal release is never materialized or activated "
                                   "at a root that shows production authority: "), lines[0]
        assert lines[0].endswith("; nothing was changed")
        assert tree_state(tmp_path / "case") == before
        assert not (root / "releases" / "r9").exists()

    @pytest.mark.parametrize("case", [case for case, letter in PRODUCTION_TARGET_CASES.items() if letter])
    def test_a_production_release_is_refused_at_a_rehearsal_or_unclassifiable_root(self, released, tmp_path, case):
        """WO-3-E MUST 1/4 at materialize, before anything is created: without
        -Rehearsal, an isolated root showing a, b or c refuses with one line,
        and the root, its state root and everything beside it are unchanged,
        listing and bytes."""
        root = production_target_root(tmp_path / "case", case)
        before = tree_state(tmp_path / "case")
        result = materialize(released.repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(root))
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        lines = result.stderr.strip().splitlines()
        assert len(lines) == 1, result.stderr
        assert lines[0].startswith("materialize: refused: a production release is never materialized or activated "
                                   "at a root that holds rehearsal releases or cannot be classified: "), lines[0]
        assert lines[0].endswith("; nothing was changed")
        assert tree_state(tmp_path / "case") == before

    @pytest.mark.parametrize("case", ["allowed-production-beside-damaged", "allowed-marker-beside-damaged"])
    def test_a_damaged_release_beside_production_evidence_allows_a_new_release(self, released, tmp_path, case):
        """WO-3-E MUST 0/1: a damaged release does not block a new production
        release where the root shows production evidence -- a manifest saying
        rehearsal: false, or a valid productive marker on the bound state
        root. The materialization completes."""
        root = production_target_root(tmp_path / "case", case)
        result = materialize(released.repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(root))
        try:
            assert result.returncode == EXIT_OK, result.stdout + result.stderr
            assert json.loads((root / "releases" / TAG / "release.json").read_text(encoding="utf-8"))["rehearsal"] is False
        finally:
            unseal(root / "releases" / TAG)

    def test_the_rehearsal_guard_runs_before_any_filesystem_access(self, tmp_path):
        """Source-order pin: in execution order (function bodies excluded), every
        command and method call ahead of the rehearsal guard is a pure one --
        `Assert-ProdRootArgument` included, its own body pinned to pure calls --
        and the dot-sourced `release-common.ps1` runs none at load. Proven
        non-vacuous on a copy with the guard moved behind the step-1 mutation."""
        assert _order_violations(TOOLS / "materialize.ps1") == []
        assert _order_violations(COMMON, guard=None) == []
        body = _pwsh_lines(_FUNCTION_CALLS, str(COMMON), "Assert-ProdRootArgument")
        assert body and [call for call in body if call not in _PURE_CALLS] == []

        text = (TOOLS / "materialize.ps1").read_bytes().decode("utf-8")  # CRLF kept
        guard = "    if ($Rehearsal) { Assert-RehearsalTargetAllowed $prodFull }\r\n"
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

    @pytest.mark.parametrize("case", ["none", "several"])
    def test_a_tag_without_exactly_one_layout_package_is_refused_before_anything_is_created(self, tmp_path, case):
        """BL-205: every path follows the tag's one layout-table package."""
        repo = build_repo(tmp_path)
        if case == "none":
            (repo / "os_organism" / "__init__.py").unlink()
        else:
            _write(repo / "Gepetto" / "__init__.py", "")
        _commit(repo, f"layout {case}", tag="v-layout")
        result = materialize(repo, tmp_path / "temp", "-Tag", "v-layout", "-ProdRoot", str(tmp_path / "prod"))
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        found = "none" if case == "none" else "Gepetto, os_organism"
        assert (f"tag 'v-layout' must carry exactly one layout package of Gepetto, os_organism "
                f"(<package>/__init__.py); found: {found}") in result.stderr
        assert "[1]" not in result.stdout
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


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.recovery")
class TestAbortCleansUp:
    @pytest.mark.parametrize("step,path,content", [
        ("4 (uv sync)", "uv.lock", "this is [[[ not a lock\n"),
        ("5 (compileall)", "os_organism/broken.py", "def broken(:\n"),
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

    @pytest.mark.parametrize("fields,detail", [
        ({"zip_sha256": "0" * 64}, "zip_sha256 mismatch for file:///"),
        ({"url": "file:///C:/nowhere/host.zip"}, "does not exist"),
    ], ids=["another-zip", "no-zip"])
    def test_a_host_that_cannot_be_supplied_aborts_before_the_observer_build(self, tmp_path, fields, detail):
        repo = build_repo(tmp_path, extra={HOST_PIN: host_pin(tmp_path, **fields)})
        prod = tmp_path / "prod"
        result = materialize(repo, tmp_path / "temp", "-Tag", TAG, "-ProdRoot", str(prod))
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert "FAILED at step 6a (adapter hosts): " in result.stderr and detail in result.stderr
        assert not (prod / "releases" / TAG).exists()
        assert [path.name for path in (prod / "tools" / "cache").iterdir()] == [f"caddy-{CADDY_VERSION}.zip"]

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
        pytest.param(None, "the archive carries no os_organism\\Epoptis\\dependency_reporting\\Invoke-Observer.ps1",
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
        assert "pins Python '3.14' in os_organism\\E3\\assessment\\.python-version" in result.stderr
        assert "removed the partial release" in result.stderr
        assert not (prod / "releases" / TAG).exists()
