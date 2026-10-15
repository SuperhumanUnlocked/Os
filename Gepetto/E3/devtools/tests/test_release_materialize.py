"""`tools/release/materialize.ps1` -- a git tag becomes a self-verifying release root.

BL-162 AP-3 WO-3-B1/B2. Every case drives the real script under PowerShell 7
against a scratch repository built in `tmp_path` (a copy of the script, a fixture
`caddy.lock`, a dependency-free uv project, a lightweight tag) and a scratch
ProdRoot beside it. Nothing here writes the operator's `D:\\Gepetto_Prod`; the
default-ProdRoot refusal lists it (`default_root_state`) and asserts it is exactly
as before -- still absent on a test host, unchanged on a production host.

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

from Gepetto.E3.devtools.tests.release_fixtures import (  # noqa: F401 - autouse fixture
    CADDY_VERSION,
    EXE_SHA,
    EXIT_FAILED,
    EXIT_OK,
    EXIT_REFUSED,
    FIXTURE_EXE,
    FIXTURE_ZIP,
    REPO_ROOT,
    SKIP_UNLESS_TOOLING,
    TAG,
    TOOLS,
    build_repo,
    default_root_state,
    expected_tree_listing,
    expected_venv_listing,
    materialize,
    operator_sid,
    unseal,
    unseal_scratch_releases,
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

    def test_the_forwarder_is_installed_beside_releases(self, released):
        assert (released.prod / "gepetto.cmd").read_bytes() == (TOOLS / "gepetto.cmd").read_bytes()
        assert f"[9] forwarder installed: {released.prod / 'gepetto.cmd'}" in released.result.stdout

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

    def test_the_activate_command_is_printed(self, released):
        assert "next: pwsh -NoProfile -File tools\\release\\activate.ps1 -ReleaseId v1.0.0" in released.result.stdout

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


class TestRefusals:
    def test_an_existing_release_is_refused_and_left_untouched(self, released):
        before = (released.release / "release.json").read_bytes()
        result = materialize(released.repo, released.temp, "-Tag", TAG, "-ProdRoot", str(released.prod))
        assert result.returncode == EXIT_REFUSED
        assert "release already exists" in result.stderr
        assert (released.release / "release.json").read_bytes() == before

    @pytest.mark.parametrize("spelling", [None, "D:\\Gepetto_Prod", "d:\\gepetto_prod\\"])
    def test_a_rehearsal_on_the_default_prod_root_is_refused(self, released, spelling):
        # Run against the real default spellings on purpose, and safe on a
        # host that HAS a production root: the refusal (materialize.ps1:318-322)
        # is a string comparison after GetFullPath, ahead of any filesystem
        # access -- only the safe-name regex (:316) precedes it. The tag does
        # not exist either, so a regressed refusal still creates nothing: tag
        # resolution also refuses before step 1. The oracle holds with and
        # without `D:\Gepetto_Prod`: absent stays absent, present is unchanged.
        before = default_root_state()
        args = ["-Tag", "v-not-a-tag", "-Rehearsal", "-ReleaseId", "r1"]
        if spelling is not None:
            args += ["-ProdRoot", spelling]
        result = materialize(released.repo, released.temp, *args)
        assert result.returncode == EXIT_REFUSED
        assert "a rehearsal needs a non-default -ProdRoot" in result.stderr
        assert default_root_state() == before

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


class TestAbortCleansUp:
    @pytest.mark.parametrize("step,path,content", [
        ("4 (uv sync)", "uv.lock", "this is [[[ not a lock\n"),
        ("5 (compileall)", "Gepetto/broken.py", "def broken(:\n"),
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

    @pytest.mark.parametrize("corrupt_cache", [False, True], ids=["no-cache", "corrupt-cache"])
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
