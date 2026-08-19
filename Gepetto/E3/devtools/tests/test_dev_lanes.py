# ---
# Header_Standard: "V1.4"
# Title: "Integration Guard Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.DevTools.Tests.DevLanes"
# FilePath: "Gepetto/E3/devtools/tests/test_dev_lanes.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Status: "Active"
# Summary: >
#   State-machine and precondition matrix for tools/dev-lanes.ps1, driven against
#   throwaway git repositories built under tmp_path. The real repositories are
#   never touched; every git mutation happens inside a disposable clone. The whole
#   matrix runs once per installed PowerShell edition (5.1 and 7).
# DocID: "devtools-tests-dev-lanes-001"
# Visibility: "Visible"
# ---

"""Integration-guard matrix against disposable git repositories."""

import ctypes
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

from Gepetto.E3.quality import (
    EvidencePlan,
    IntegrationBundle,
    IntegrationPolicy,
    PrivilegeLevel,
    execute_integration_batch,
    representative_catalog,
)

_REPO_ROOT = Path(__file__).resolve().parents[4]
_TOOL = _REPO_ROOT / "tools" / "dev-lanes.ps1"
_HOOKS = ("prepare-commit-msg", "pre-push")

# PowerShell 7 is the canonical automation shell; Windows PowerShell 5.1 stays a
# tested compatibility platform (operator ruling 2026-08-06). Both get the whole
# matrix, so a guard that works by hand under one edition cannot be silently
# broken under the other.
_EDITIONS = ("powershell", "pwsh")   # exactly these two -- never a broader scan,
                                     # or a future preview install would quietly
                                     # become a mandatory platform.


class Shell(NamedTuple):
    name: str      # the command as invoked: "powershell" (5.1) or "pwsh" (7+)
    path: str      # resolved absolute path, what subprocess actually runs
    version: str   # $PSVersionTable.PSVersion, so a failure names the edition


def _shell_version(path: str) -> str:
    try:
        proc = subprocess.run(
            [path, "-NoProfile", "-NonInteractive", "-Command",
             "$PSVersionTable.PSVersion.ToString()"],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if proc.returncode != 0:
        return "unknown"
    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    return lines[-1] if lines else "unknown"


def _installed_shells():
    """Every installed edition, deduplicated by resolved path (one binary reached
    under two names is one platform, not two)."""
    shells, seen = [], set()
    for name in _EDITIONS:
        found = shutil.which(name)
        if found is None:
            continue
        path = str(Path(found).resolve())
        key = os.path.normcase(path)
        if key in seen:
            continue
        seen.add(key)
        shells.append(Shell(name, path, _shell_version(path)))
    return shells


_SHELLS = _installed_shells()
# A placeholder keeps collection well-formed when nothing is installed; the
# module-level skipif below is what actually skips those cases.
_SHELL_PARAMS = [pytest.param(s, id="%s-%s" % (s.name, s.version)) for s in _SHELLS] \
    or [pytest.param(None, id="no-powershell")]

pytestmark = [
    pytest.mark.skipif(not _SHELLS, reason="no PowerShell edition available"),
    pytest.mark.skipif(shutil.which("git") is None, reason="git not available"),
    pytest.mark.skipif(not _TOOL.is_file(), reason="tools/dev-lanes.ps1 missing"),
]

# D14's target-integrity gate requires origin/master to be an ancestor of the target
# before `prepare` merges, and fast-forwards master to origin/master immediately after.
# The merge base then *is* master, so a three-way merge with nothing on the master side
# cannot conflict: EXIT_CONFLICT and the restore-after-conflict paths are unreachable
# through the normal flow, and the drills below can no longer build their precondition.
# The code stays as defence in depth. Disposition -- keep, delete, or reorder the gate --
# is AP-5's call (PL ruling D20, option alpha, 2026-08-18), not this module's.
_D14_CONFLICT_UNREACHABLE = pytest.mark.xfail(
    reason=(
        "D14 target integrity makes prepare's merge-conflict path structurally "
        "unreachable; disposition owner AP-5 per PL ruling D20"
    ),
    strict=True,
)

# The guard shells out to `python -m Gepetto.E3.devtools.*`; a disposable repo
# therefore needs a real (tiny) copy of that package to be a genuine lane root.
_MIRRORED = (
    "Gepetto/__init__.py",
    "Gepetto/E3/__init__.py",
    "Gepetto/E3/devtools/__init__.py",
    "Gepetto/E3/devtools/dep_surface.py",
    "Gepetto/E3/devtools/provenance.py",
    "Gepetto/E3/devtools/env_guard.py",
    "Gepetto/E3/devtools/tests/test_provenance.py",
    "Gepetto/E3/quality/__init__.py",
    "Gepetto/E3/quality/identity.py",
    "Gepetto/E3/quality/contracts.py",
    "Gepetto/E3/quality/catalog.py",
    "Gepetto/E3/quality/catalog_devinfra.py",
    "Gepetto/E3/quality/catalog_scoped.py",
    "Gepetto/E3/quality/catalog_shared.py",
    "Gepetto/E3/quality/planner.py",
    "Gepetto/E3/quality/execution.py",
    "Gepetto/E3/quality/source.py",
    "Gepetto/E3/quality/integration.py",
)

EXIT_OK, EXIT_BLOCKED, EXIT_ILLEGAL, EXIT_CONFLICT = 0, 1, 2, 3


def _elevated():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


_ELEVATED = _elevated()


def _git(cwd, *args, check=True):
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True, text=True, check=check,
    )


def _posix_sh():
    found = shutil.which("sh")
    if found:
        return found
    git = shutil.which("git")
    if git:
        bundled = Path(git).resolve().parents[1] / "bin" / "sh.exe"
        if bundled.is_file():
            return str(bundled)
    return None


class Lanes:
    """A disposable origin + clone, plus a driver for the guard."""

    def __init__(self, tmp_path, shell):
        self.origin = tmp_path / "origin.git"
        self.repo = tmp_path / "work"
        self.branch = "feature/lane-a"
        self.shell = shell

    def build(self, *, bounded_candidate=False):
        _git(".", "init", "--bare", "-b", "master", str(self.origin))
        _git(".", "clone", str(self.origin), str(self.repo))
        _git(self.repo, "config", "user.email", "test@example.invalid")
        _git(self.repo, "config", "user.name", "Disposable Test")

        for rel in _MIRRORED:
            dst = self.repo / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(_REPO_ROOT / rel, dst)
        (self.repo / "pyproject.toml").write_text("[project]\nname='disposable'\n", encoding="utf-8")
        # The guard runs python inside this repo; without this the bytecode cache
        # would show up as an uncommitted change (as it correctly did once).
        (self.repo / ".gitignore").write_text(
            "__pycache__/\n*.pyc\n.venv/\n", encoding="utf-8"
        )
        hooks = self.repo / ".githooks"
        hooks.mkdir()
        shutil.copy2(
            _REPO_ROOT / ".githooks" / ".gitattributes",
            hooks / ".gitattributes",
        )
        for name in _HOOKS:
            target = hooks / name
            shutil.copy2(_REPO_ROOT / ".githooks" / name, target)
            target.chmod(0o755)
        for rel in (
            "Gepetto/config/tests", "Gepetto/EC", "Gepetto/M2",
            "Gepetto/persistence/tests", "Gepetto/MK", "Gepetto/tests",
            "Gepetto/Epoptis/dependency_reporting/tests",
        ):
            (self.repo / rel).mkdir(parents=True, exist_ok=True)
        (self.repo / "seed.txt").write_text("seed\n", encoding="utf-8")
        _git(self.repo, "add", "-A")
        for name in _HOOKS:
            _git(self.repo, "update-index", "--chmod=+x", f".githooks/{name}")
        self.commit("seed")
        _git(self.repo, "push", "-u", "origin", "master")

        _git(self.repo, "switch", "-c", self.branch)
        if bounded_candidate:
            provenance = self.repo / "Gepetto/E3/devtools/provenance.py"
            provenance.write_text(
                provenance.read_text(encoding="utf-8") + "\n# bounded candidate\n",
                encoding="utf-8",
            )
        else:
            self.write("feature.txt", "lane work\n")
        self.commit("lane commit")
        _git(self.repo, "push", "-u", "origin", self.branch)
        _git(self.repo, "config", "core.hooksPath", ".githooks")
        self.install_canonical_python()
        return self

    def fresh_autocrlf_checkout(self):
        checkout = self.repo.parent / "fresh-checkout"
        cloned = _git(
            ".", "-c", "core.autocrlf=true", "clone",
            str(self.origin), str(checkout), check=False,
        )
        assert cloned.returncode == EXIT_OK, cloned.stdout + cloned.stderr
        return checkout, cloned

    # --- repo helpers ---
    def write(self, rel, text):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def commit(self, message):
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-m", message)

    def commit_on_master(self, rel, text, message, push=True):
        """Add a commit directly on origin's master (simulates another lane)."""
        side = self.repo.parent / "side"
        if not side.exists():
            _git(".", "clone", str(self.origin), str(side))
            _git(side, "config", "user.email", "side@example.invalid")
            _git(side, "config", "user.name", "Side Lane")
        (side / rel).write_text(text, encoding="utf-8")
        _git(side, "add", "-A")
        _git(side, "commit", "-m", message)
        if push:
            _git(side, "push", "origin", "master")

    def sha(self, ref):
        return _git(self.repo, "rev-parse", ref).stdout.strip()

    def current_branch(self):
        return _git(self.repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()

    def canonical_candidate_fingerprint(self):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(self.repo)
        result = subprocess.run(
            [
                sys.executable, "-m", "Gepetto.E3.quality.integration",
                "fingerprint", "--repo-root", str(self.repo),
            ],
            capture_output=True, text=True, cwd=self.repo, env=env,
        )
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert result.stderr == ""
        return result.stdout.strip()

    def rename_branch(self, new_name):
        """Maintenance authorization lives in the branch name, so tests that
        exercise it have to move the lane onto a differently-named branch."""
        _git(self.repo, "branch", "-m", new_name)
        _git(self.repo, "push", "-u", "origin", new_name)
        self.branch = new_name

    # --- lock helpers ---
    @property
    def lock_path(self):
        common = _git(self.repo, "rev-parse", "--git-common-dir").stdout.strip()
        p = Path(common)
        if not p.is_absolute():
            p = self.repo / p
        return p / "gepetto-integration.lock"

    def lock(self):
        if not self.lock_path.is_file():
            return None
        return json.loads(self.lock_path.read_text(encoding="utf-8"))

    def phase(self):
        lock = self.lock()
        return "IDLE" if lock is None else lock["phase"]

    # --- driver ---
    def raw_run(self, command, *extra):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(self.repo)
        return subprocess.run(
            [self.shell.path, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_TOOL),
             command, "-RepoRoot", str(self.repo), *extra],
            capture_output=True, text=True, cwd=str(self.repo), env=env,
        )

    def run_git(self, *args, env=None, check=False):
        effective = dict(os.environ)
        effective.pop("GEPETTO_MASTER_GUARD", None)
        effective.pop("GEPETTO_MASTER_GUARD_REASON", None)
        effective["PYTHONPATH"] = str(self.repo)
        if env:
            effective.update(env)
        return subprocess.run(
            ["git", "-C", str(self.repo), *args], capture_output=True,
            text=True, check=check, env=effective,
        )

    @property
    def canonical_python(self):
        return self.repo / ".venv" / "Scripts" / "python.exe"

    def install_canonical_python(self):
        scripts = self.canonical_python.parent
        scripts.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sys.executable, self.canonical_python)
        source_cfg = Path(sys.prefix) / "pyvenv.cfg"
        if source_cfg.is_file():
            shutil.copy2(source_cfg, scripts.parent / "pyvenv.cfg")

    def poisoned_ambient_python(self):
        poison = self.repo.parent / "poison-python"
        poison.mkdir(exist_ok=True)
        marker = poison / "ambient-python-used.txt"
        command = poison / "python"
        command.write_text(
            "#!/bin/sh\n"
            f"printf poison > '{marker.as_posix()}'\n"
            "exit 91\n",
            encoding="utf-8",
        )
        command.chmod(0o755)
        return {
            "PATH": str(poison) + os.pathsep + os.environ.get("PATH", ""),
        }, marker

    def disable_canonical_python(self, state):
        self.canonical_python.unlink()
        if state == "unusable":
            self.canonical_python.write_text("not a Windows executable\n", encoding="utf-8")
            self.canonical_python.chmod(0o755)

    def write_lock(self, **overrides):
        data = {
            "schema_version": 1,
            "lane": str(self.repo),
            "branch": self.branch,
            "return_branch": self.branch,
            "tested_master_sha": self.sha("HEAD"),
            "phase": "VERIFIED",
            "timestamp_utc": "2026-08-09T00:00:00Z",
            "candidate": "0" * 64,
            "t3_plan_digest": None,
            "t3_catalog_digest": None,
            "t3_policy": "require_full_pytest",
        }
        data.update(overrides)
        self.lock_path.write_text(json.dumps(data), encoding="ascii")
        return data

    @property
    def audit_path(self):
        return self.lock_path.parent / "gepetto-master-guard.audit.log"

    def evidence_paths(self):
        return self.repo.parent / "t3-plan.json", self.repo.parent / "t3-bundle.json"

    def prepare_evidence(self):
        plan_path, _ = self.evidence_paths()
        result = self.raw_run(
            "prepare",
            "-Branch", self.branch,
            "-CanonicalPython", sys.executable,
            "-EvidencePlanPath", str(plan_path),
            "-ExecutionOwner", "PL/Operator",
        )
        return result, plan_path

    def run(self, command, *extra):
        if command == "prepare" and "-EvidencePlanPath" not in extra:
            return self.prepare_evidence()[0]
        if command == "verify" and "-EvidencePlanPath" not in extra:
            plan_path, _ = self.evidence_paths()
            bundle_path = self.write_passing_bundle(plan_path)
            extra = (
                "-CanonicalPython", sys.executable,
                "-EvidencePlanPath", str(plan_path),
                "-EvidenceBundlePath", str(bundle_path),
                "-ExecutionOwner", "PL/Operator",
            ) + extra
        return self.raw_run(command, *extra)

    def write_passing_bundle(self, plan_path, *, omit_provider=None):
        plan = EvidencePlan.from_dict(json.loads(plan_path.read_text(encoding="utf-8")))
        standard = next(
            batch.required_context for batch in plan.batches
            if batch.required_context.privilege is PrivilegeLevel.STANDARD
        )
        catalog = representative_catalog(standard)
        policy = IntegrationPolicy(self.lock()["t3_policy"])
        receipts = tuple(
            execute_integration_batch(
                plan=plan,
                catalog=catalog,
                candidate_fingerprint=self.lock()["candidate"],
                policy=policy,
                batch_id=batch.id,
                actual_context=batch.required_context,
                lane_root=self.repo,
                canonical_python=Path(sys.executable),
                powershell_path=Path(self.shell.path),
                candidate_probe=lambda: self.lock()["candidate"],
                runner=lambda argv, cwd: type(
                    "Result", (), {"returncode": 0, "stdout": "ok", "stderr": ""}
                )(),
            )
            for batch in plan.batches
            if batch.provider != omit_provider
        )
        bundle = IntegrationBundle.create(
            plan=plan, policy=policy, receipts=receipts
        )
        _, bundle_path = self.evidence_paths()
        bundle_path.write_text(
            json.dumps(bundle.to_dict(), sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        return bundle_path


@pytest.fixture(params=_SHELL_PARAMS)
def shell(request):
    return request.param


@pytest.fixture
def lanes(tmp_path, shell):
    return Lanes(tmp_path, shell).build()


@pytest.fixture
def production_lanes(tmp_path):
    return Lanes(tmp_path, _SHELLS[-1]).build(bounded_candidate=True)


class LinkedLanes(Lanes):
    """Integration worktree A plus target branch B checked out elsewhere."""

    def build(self):
        super().build()
        self.return_branch = "integration/return-a"
        self.target_worktree = self.repo.parent / "target-worktree"
        _git(self.repo, "switch", "-c", self.return_branch, "master")
        _git(self.repo, "push", "-u", "origin", self.return_branch)
        _git(
            self.repo, "worktree", "add", str(self.target_worktree), self.branch
        )
        return self

    def add_return_branch_blocker(self, name):
        blocker = self.repo.parent / name
        _git(self.repo, "worktree", "add", str(blocker), self.return_branch)
        return blocker

    def sync_return_to_origin_master(self):
        _git(self.repo, "fetch", "origin")
        _git(self.repo, "merge", "--ff-only", "origin/master")

    def sync_target_to_origin_master(self):
        """Bring the TARGET up to origin/master in its own worktree.

        The D14 target-integrity gate runs before return-branch freshness, so a
        test that advances master and still wants to reach the return-branch logic
        has to sync the target first -- otherwise the gate legitimately blocks and
        the behaviour under test is never reached.
        """
        _git(self.target_worktree, "fetch", "origin")
        _git(self.target_worktree, "merge", "--no-ff", "--no-edit", "origin/master")
        _git(self.target_worktree, "push", "origin", self.branch)

    def install_master_switch_blocker_hook(self):
        blocker = self.repo.parent / "conflict-return-blocker"
        hook = self.repo / ".githooks" / "post-checkout"
        exclude = self.repo / ".git" / "info" / "exclude"
        with exclude.open("a", encoding="utf-8") as stream:
            stream.write("\n.githooks/post-checkout\n")
        hook.write_text(
            "#!/bin/sh\n"
            f'branch=$(git -C "{self.repo.as_posix()}" symbolic-ref --short HEAD '
            "2>/dev/null)\n"
            'if [ "$branch" = "master" ] && '
            f'[ ! -d "{blocker.as_posix()}" ]; then\n'
            f'  git -C "{self.repo.as_posix()}" worktree add '
            f'"{blocker.as_posix()}" "{self.return_branch}" >/dev/null 2>&1 '
            "|| exit 1\n"
            "fi\n"
            "exit 0\n",
            encoding="utf-8",
        )
        hook.chmod(0o755)

    def failing_plan_python(self):
        blocker = self.repo.parent / "plan-return-blocker"
        shim = self.repo.parent / "python-plan-failure.cmd"
        quoted_python = subprocess.list2cmdline([sys.executable])
        quoted_repo = subprocess.list2cmdline([str(self.repo)])
        quoted_blocker = subprocess.list2cmdline([str(blocker)])
        quoted_branch = subprocess.list2cmdline([self.return_branch])
        shim.write_text(
            "@echo off\r\n"
            'if "%~1"=="-c" (\r\n'
            f"  git -C {quoted_repo} worktree add {quoted_blocker} "
            f"{quoted_branch} >nul 2>&1\r\n"
            "  exit /b 9\r\n"
            ")\r\n"
            f"{quoted_python} %*\r\n"
            "exit /b %errorlevel%\r\n",
            encoding="utf-8",
        )
        return shim


class AdversarialFingerprintLanes(Lanes):
    def build(self):
        super().build()
        self.write("Zebra/order.txt", "upper\n")
        self.write("alpha/order.txt", "lower\n")
        self.write("Beta.txt", "mixed\n")
        self.commit("mixed-case candidate paths")
        _git(self.repo, "push")
        return self

    def failing_fingerprint_python(self):
        shim = self.repo.parent / "python-fingerprint-failure.cmd"
        quoted_python = subprocess.list2cmdline([sys.executable])
        shim.write_text(
            "@echo off\r\n"
            'if "%~1"=="-m" if "%~2"=="Gepetto.E3.quality.integration" '
            "exit /b 9\r\n"
            f"{quoted_python} %*\r\n"
            "exit /b %errorlevel%\r\n",
            encoding="utf-8",
        )
        return shim


@pytest.fixture
def linked_lanes(tmp_path, shell):
    return LinkedLanes(tmp_path, shell).build()


@pytest.fixture
def fingerprint_lanes(tmp_path, shell):
    return AdversarialFingerprintLanes(tmp_path, shell).build()


class TestHookCheckoutContract:
    @pytest.mark.parametrize("hook_name", _HOOKS)
    def test_fresh_autocrlf_clone_keeps_posix_hook_bytes(self, lanes, hook_name):
        checkout, cloned = lanes.fresh_autocrlf_checkout()
        assert "LF will be replaced by CRLF" not in cloned.stderr
        hook = checkout / ".githooks" / hook_name
        payload = hook.read_bytes()
        assert b"\r\n" not in payload
        assert payload.splitlines(keepends=True)[0] == b"#!/bin/sh\n"

        shell = _posix_sh()
        assert shell is not None, "Git POSIX sh is required for hook smoke"
        syntax = subprocess.run(
            [shell, "-n", str(hook)], cwd=checkout,
            capture_output=True, text=True,
        )
        assert syntax.returncode == EXIT_OK, syntax.stdout + syntax.stderr


class TestHappyPath:
    def test_preflight_ok_on_a_clean_pushed_branch(self, lanes):
        r = lanes.run("preflight")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert "PREFLIGHT OK" in r.stdout

    def test_prepare_stages_a_candidate_and_locks(self, lanes):
        r = lanes.run("prepare")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        lock = lanes.lock()
        assert lock["phase"] == "INTEGRATING"
        assert lock["branch"] == lanes.branch
        assert lock["return_branch"] == lanes.branch
        assert lock["tested_master_sha"] == lanes.sha("master")
        assert len(lock["candidate"]) == 64
        assert lanes.current_branch() == "master"
        assert "ancestry A" in r.stdout

    def test_verify_promotes_to_verified(self, lanes):
        lanes.run("prepare")
        r = lanes.run("verify")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert lanes.phase() == "VERIFIED"

    def test_release_after_operator_commit_clears_the_lock(self, lanes):
        lanes.run("prepare")
        lanes.run("verify")
        _git(lanes.repo, "commit", "--no-edit")  # the operator's step, not the tool's
        r = lanes.run("release")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert lanes.phase() == "IDLE"
        assert not lanes.lock_path.exists()

    def test_status_reports_each_phase(self, lanes):
        assert "IDLE" in lanes.run("status").stdout
        lanes.run("prepare")
        assert "INTEGRATING" in lanes.run("status").stdout
        lanes.run("verify")
        assert "VERIFIED" in lanes.run("status").stdout


class TestPreconditions:
    def test_dirty_worktree_is_blocked(self, lanes):
        lanes.write("feature.txt", "uncommitted edit\n")
        r = lanes.run("preflight")
        assert r.returncode == EXIT_BLOCKED
        assert "uncommitted changes" in r.stdout

    def test_unpushed_commits_are_blocked(self, lanes):
        lanes.write("more.txt", "not pushed\n")
        lanes.commit("unpushed")
        r = lanes.run("preflight")
        assert r.returncode == EXIT_BLOCKED
        assert "unpushed commit" in r.stdout

    def test_prepare_refuses_when_preflight_blocks(self, lanes):
        lanes.write("feature.txt", "dirty\n")
        r = lanes.run("prepare")
        assert r.returncode == EXIT_BLOCKED
        assert lanes.phase() == "IDLE"
        assert lanes.current_branch() == lanes.branch

    def test_hooks_path_must_be_activated(self, lanes):
        _git(lanes.repo, "config", "--unset", "core.hooksPath")
        r = lanes.run("preflight")
        assert r.returncode == EXIT_BLOCKED
        assert "core.hooksPath must equal .githooks" in r.stdout

    def test_both_hooks_must_be_present_and_usable(self, lanes):
        (lanes.repo / ".githooks" / "pre-push").unlink()
        r = lanes.run("preflight")
        assert r.returncode == EXIT_BLOCKED
        assert "master guard missing: .githooks/pre-push" in r.stdout


class TestReturnBranchFreshness:
    def test_stale_return_fast_forwards_locally_then_requires_retry(
        self, linked_lanes
    ):
        remote_before = linked_lanes.sha(f"origin/{linked_lanes.return_branch}")
        linked_lanes.commit_on_master("new-master.txt", "new\n", "advance master")
        linked_lanes.sync_target_to_origin_master()

        first = linked_lanes.run("prepare")
        origin_master = linked_lanes.sha("origin/master")
        assert first.returncode == EXIT_BLOCKED, first.stdout + first.stderr
        assert "RETRY REQUIRED" in first.stdout
        assert "(not pushed)" in first.stdout
        assert f"{remote_before} -> {origin_master}" in first.stdout
        assert linked_lanes.current_branch() == linked_lanes.return_branch
        assert linked_lanes.sha("HEAD") == origin_master
        assert linked_lanes.sha(f"origin/{linked_lanes.return_branch}") == remote_before
        assert linked_lanes.lock() is None
        assert not linked_lanes.evidence_paths()[0].exists()

        retry = linked_lanes.run("prepare")
        assert retry.returncode == EXIT_OK, retry.stdout + retry.stderr
        assert linked_lanes.current_branch() == "master"
        assert linked_lanes.phase() == "INTEGRATING"

    def test_divergent_return_blocks_without_mutation(self, linked_lanes):
        linked_lanes.write("return-only.txt", "return\n")
        linked_lanes.commit("return branch work")
        _git(linked_lanes.repo, "push")
        before = linked_lanes.sha("HEAD")
        linked_lanes.commit_on_master("master-only.txt", "master\n", "advance master")
        linked_lanes.sync_target_to_origin_master()

        result = linked_lanes.run("prepare")
        assert result.returncode == EXIT_BLOCKED
        assert "SYNC REQUIRED" in result.stdout
        assert "Operator command:" in result.stdout
        assert linked_lanes.current_branch() == linked_lanes.return_branch
        assert linked_lanes.sha("HEAD") == before
        assert linked_lanes.lock() is None

    def test_undeclared_dependency_change_is_blocked(self, lanes):
        lanes.write("uv.lock", "version = 1\n")
        lanes.commit("touch the dependency contract")
        _git(lanes.repo, "push")
        r = lanes.run("preflight")
        assert r.returncode == EXIT_BLOCKED
        assert "UNDECLARED_DEPENDENCY_MAINTENANCE" in r.stdout

    def test_declared_dependency_maintenance_is_allowed(self, lanes):
        lanes.rename_branch("Lane1_Maintenance_BL120_Dependency_Refresh")
        lanes.write("uv.lock", "version = 1\n")
        lanes.commit("touch the dependency contract")
        _git(lanes.repo, "push")
        r = lanes.run("preflight")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert "branch is a Maintenance lane" in r.stdout

    def test_maintenance_word_in_bl_name_does_not_authorize(self, lanes):
        lanes.rename_branch("Lane1_Feature_BL121_Maintenance_Window_UI")
        lanes.write("uv.lock", "version = 1\n")
        lanes.commit("touch the dependency contract")
        _git(lanes.repo, "push")
        r = lanes.run("preflight")
        assert r.returncode == EXIT_BLOCKED
        assert "UNDECLARED_DEPENDENCY_MAINTENANCE" in r.stdout

    def test_verdict_follows_the_named_branch_not_the_worktree(self, lanes):
        # The dependency change lives on the branch under integration, while the
        # worktree holds a clean branch - the normal case when the primary
        # worktree integrates a foreign lane. Diffing the worktree HEAD would
        # report CLEAN and let the change through.
        target = "Lane1_Feature_BL122_Dep_Target"
        lanes.rename_branch(target)
        lanes.write("uv.lock", "version = 1\n")
        lanes.commit("touch the dependency contract")
        _git(lanes.repo, "push")

        _git(lanes.repo, "switch", "-c", "Lane1_Feature_BL123_Clean", "--no-track", "master")
        _git(lanes.repo, "push", "-u", "origin", "Lane1_Feature_BL123_Clean")

        r = lanes.run("preflight", "-Branch", target)
        assert r.returncode == EXIT_BLOCKED, r.stdout + r.stderr
        assert "UNDECLARED_DEPENDENCY_MAINTENANCE" in r.stdout


class TestLockContention:
    def test_second_prepare_is_blocked_and_first_lock_survives(self, lanes):
        assert lanes.run("prepare").returncode == EXIT_OK
        before = lanes.lock()
        r = lanes.run("prepare")
        assert r.returncode == EXIT_ILLEGAL
        assert lanes.lock() == before

    def test_preflight_reports_an_existing_lock(self, lanes):
        lanes.run("prepare")
        lanes.run("abort")
        lanes.lock_path.write_text(json.dumps({
            "schema_version": 1, "lane": "other", "branch": "feature/other",
            "tested_master_sha": "deadbeef", "phase": "INTEGRATING",
            "timestamp_utc": "2026-08-05T00:00:00Z", "candidate": None,
        }), encoding="utf-8")
        r = lanes.run("preflight")
        assert r.returncode == EXIT_BLOCKED
        assert "lock held by lane 'other'" in r.stdout


class TestVerifyGuards:
    def test_fingerprint_tamper_fails_verify(self, lanes):
        lanes.run("prepare")
        (lanes.repo / "smuggled.txt").write_text("snuck in\n", encoding="utf-8")
        _git(lanes.repo, "add", "smuggled.txt")
        r = lanes.run("verify")
        assert r.returncode == EXIT_BLOCKED
        assert "candidate fingerprint changed" in r.stdout
        assert lanes.phase() == "INTEGRATING"


class TestCanonicalCandidateFingerprint:
    def test_lock_matches_repeatable_python_cli_and_index_mutation_changes_it(
        self, fingerprint_lanes
    ):
        prepared, plan_path = fingerprint_lanes.prepare_evidence()
        assert prepared.returncode == EXIT_OK, prepared.stdout + prepared.stderr
        assert plan_path.is_file()
        locked = fingerprint_lanes.lock()["candidate"]
        assert len(locked) == 64
        assert all(character in "0123456789abcdef" for character in locked)
        assert fingerprint_lanes.canonical_candidate_fingerprint() == locked
        assert fingerprint_lanes.canonical_candidate_fingerprint() == locked

        fingerprint_lanes.write("aardvark/new-index-entry.txt", "mutation\n")
        _git(fingerprint_lanes.repo, "add", "aardvark/new-index-entry.txt")
        assert fingerprint_lanes.canonical_candidate_fingerprint() != locked

    def test_missing_canonical_python_blocks_without_identity(self, fingerprint_lanes):
        plan_path, _ = fingerprint_lanes.evidence_paths()
        missing = fingerprint_lanes.repo.parent / "missing-python.exe"
        result = fingerprint_lanes.raw_run(
            "prepare",
            "-Branch", fingerprint_lanes.branch,
            "-CanonicalPython", str(missing),
            "-EvidencePlanPath", str(plan_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert result.returncode == EXIT_BLOCKED
        assert "canonical python not found" in result.stdout
        assert fingerprint_lanes.lock() is None
        assert not plan_path.exists()
        assert fingerprint_lanes.current_branch() == fingerprint_lanes.branch

    def test_failing_fingerprint_cli_blocks_without_identity(self, fingerprint_lanes):
        plan_path, _ = fingerprint_lanes.evidence_paths()
        result = fingerprint_lanes.raw_run(
            "prepare",
            "-Branch", fingerprint_lanes.branch,
            "-CanonicalPython", str(
                fingerprint_lanes.failing_fingerprint_python()
            ),
            "-EvidencePlanPath", str(plan_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert result.returncode == EXIT_BLOCKED, result.stdout + result.stderr
        assert "canonical candidate fingerprint production failed" in result.stdout
        assert fingerprint_lanes.lock() is None
        assert not plan_path.exists()
        assert fingerprint_lanes.current_branch() == fingerprint_lanes.branch


class TestVerifyGuardsContinued:
    def test_unstaged_tracked_change_fails_verify(self, lanes):
        lanes.run("prepare")
        (lanes.repo / "seed.txt").write_text("edited after prepare\n", encoding="utf-8")
        r = lanes.run("verify")
        assert r.returncode == EXIT_BLOCKED
        assert "unstaged changes" in r.stdout

    def test_new_untracked_file_fails_verify(self, lanes):
        lanes.run("prepare")
        (lanes.repo / "stray.txt").write_text("stray\n", encoding="utf-8")
        r = lanes.run("verify")
        assert r.returncode == EXIT_BLOCKED
        assert "untracked" in r.stdout

    def test_origin_master_moving_fails_verify(self, lanes):
        lanes.run("prepare")
        lanes.commit_on_master("other-lane.txt", "raced\n", "another lane released first")
        r = lanes.run("verify")
        assert r.returncode == EXIT_BLOCKED
        assert "moved since prepare" in r.stdout
        assert lanes.phase() == "INTEGRATING"


class TestConflict:
    @_D14_CONFLICT_UNREACHABLE
    def test_conflict_auto_aborts_back_to_idle(self, linked_lanes):
        linked_lanes.commit_on_master(
            "feature.txt", "master's version\n", "conflicting master change"
        )
        linked_lanes.sync_return_to_origin_master()
        r = linked_lanes.run("prepare")
        assert r.returncode == EXIT_CONFLICT, r.stdout + r.stderr
        assert "merge conflict" in r.stdout
        assert linked_lanes.phase() == "IDLE"
        assert not linked_lanes.lock_path.exists()
        assert linked_lanes.current_branch() == linked_lanes.return_branch


class TestIllegalPhase:
    def test_verify_without_prepare(self, lanes):
        r = lanes.raw_run("verify")
        assert r.returncode == EXIT_ILLEGAL
        assert "illegal phase" in r.stdout

    def test_release_without_verify(self, lanes):
        lanes.run("prepare")
        r = lanes.run("release")
        assert r.returncode == EXIT_ILLEGAL
        assert lanes.phase() == "INTEGRATING"

    def test_abort_without_a_lock(self, lanes):
        r = lanes.run("abort")
        assert r.returncode == EXIT_ILLEGAL

    def test_release_without_the_operator_commit_is_blocked(self, lanes):
        lanes.run("prepare")
        lanes.run("verify")
        r = lanes.run("release")
        assert r.returncode == EXIT_BLOCKED
        assert "not a merge commit" in r.stdout
        assert lanes.phase() == "VERIFIED"


class TestAbort:
    def test_abort_from_integrating_restores_the_branch(self, lanes):
        lanes.run("prepare")
        r = lanes.run("abort")
        assert r.returncode == EXIT_OK
        assert lanes.phase() == "IDLE"
        assert lanes.current_branch() == lanes.branch

    def test_abort_from_verified_also_works(self, lanes):
        lanes.run("prepare")
        lanes.run("verify")
        assert lanes.run("abort").returncode == EXIT_OK
        assert lanes.phase() == "IDLE"


class TestLinkedWorktreeReturnBranch:
    def test_prepare_integrates_foreign_target_and_abort_restores_return_branch(
        self, linked_lanes
    ):
        prepared = linked_lanes.run("prepare")
        assert prepared.returncode == EXIT_OK, prepared.stdout + prepared.stderr
        lock = linked_lanes.lock()
        assert lock["branch"] == linked_lanes.branch
        assert lock["return_branch"] == linked_lanes.return_branch
        assert linked_lanes.current_branch() == "master"
        assert (
            _git(
                linked_lanes.target_worktree,
                "rev-parse", "--abbrev-ref", "HEAD",
            ).stdout.strip()
            == linked_lanes.branch
        )

        aborted = linked_lanes.run("abort")
        assert aborted.returncode == EXIT_OK, aborted.stdout + aborted.stderr
        assert linked_lanes.current_branch() == linked_lanes.return_branch
        assert linked_lanes.phase() == "IDLE"

    @_D14_CONFLICT_UNREACHABLE
    def test_conflict_restores_return_branch_not_foreign_target(self, linked_lanes):
        linked_lanes.commit_on_master(
            "feature.txt", "master's version\n", "conflicting master change"
        )
        linked_lanes.sync_return_to_origin_master()
        result = linked_lanes.run("prepare")
        assert result.returncode == EXIT_CONFLICT, result.stdout + result.stderr
        assert "restoring return branch" in result.stdout
        assert linked_lanes.current_branch() == linked_lanes.return_branch
        assert linked_lanes.phase() == "IDLE"

    def test_failed_explicit_abort_return_preserves_lock(self, linked_lanes):
        assert linked_lanes.run("prepare").returncode == EXIT_OK
        before = linked_lanes.lock()
        linked_lanes.add_return_branch_blocker("abort-return-blocker")

        aborted = linked_lanes.run("abort")
        assert aborted.returncode == EXIT_BLOCKED
        assert "could not restore return branch" in aborted.stdout
        assert "lock retained for recovery" in aborted.stdout
        assert "ABORTED -> IDLE" not in aborted.stdout
        assert linked_lanes.lock() == before
        assert linked_lanes.phase() == "INTEGRATING"
        assert linked_lanes.current_branch() == "master"

    def test_failed_t3_plan_recovery_preserves_created_lock(self, linked_lanes):
        plan_path, _ = linked_lanes.evidence_paths()
        result = linked_lanes.raw_run(
            "prepare",
            "-Branch", linked_lanes.branch,
            "-CanonicalPython", str(linked_lanes.failing_plan_python()),
            "-EvidencePlanPath", str(plan_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert result.returncode == EXIT_BLOCKED, result.stdout + result.stderr
        assert "candidate-bound T3 plan creation failed" in result.stdout
        assert "could not restore return branch" in result.stdout
        assert "lock retained for recovery" in result.stdout
        assert "ABORTED -> IDLE" not in result.stdout
        lock = linked_lanes.lock()
        assert lock is not None
        assert lock["phase"] == "INTEGRATING"
        assert lock["return_branch"] == linked_lanes.return_branch
        assert linked_lanes.current_branch() == "master"

    @_D14_CONFLICT_UNREACHABLE
    def test_conflict_failed_return_reports_incomplete_recovery(self, linked_lanes):
        linked_lanes.commit_on_master(
            "feature.txt", "master's version\n", "conflicting master change"
        )
        linked_lanes.sync_return_to_origin_master()
        linked_lanes.install_master_switch_blocker_hook()
        result = linked_lanes.run("prepare")
        assert result.returncode == EXIT_BLOCKED, result.stdout + result.stderr
        assert "could not restore return branch" in result.stdout
        assert "Recovery is incomplete" in result.stdout
        assert "ABORTED -> IDLE" not in result.stdout
        assert linked_lanes.lock() is None
        assert linked_lanes.current_branch() == "master"

    def test_release_prints_return_branch_not_foreign_target(self, linked_lanes):
        assert linked_lanes.run("prepare").returncode == EXIT_OK
        assert linked_lanes.run("verify").returncode == EXIT_OK
        _git(linked_lanes.repo, "commit", "--no-edit")
        released = linked_lanes.run("release")
        assert released.returncode == EXIT_OK, released.stdout + released.stderr
        expected = f"git -C {linked_lanes.repo} switch {linked_lanes.return_branch}"
        forbidden = f"git -C {linked_lanes.repo} switch {linked_lanes.branch}"
        assert expected in released.stdout
        assert forbidden not in released.stdout
        assert linked_lanes.current_branch() == "master"
        assert linked_lanes.phase() == "IDLE"

    def test_prepare_from_master_fails_closed(self, linked_lanes):
        _git(linked_lanes.repo, "switch", "master")
        result = linked_lanes.run("prepare")
        assert result.returncode == EXIT_BLOCKED
        assert "already checked out in the integration worktree" in result.stdout
        assert linked_lanes.current_branch() == "master"
        assert linked_lanes.phase() == "IDLE"


class TestCandidateBoundT3:
    def test_prepare_records_fresh_t3_plan_and_stage5_policy(self, lanes):
        result, plan_path = lanes.prepare_evidence()
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert "BATCH=" in result.stdout
        assert "integration 'assemble' command" in result.stdout
        lock = lanes.lock()
        plan = EvidencePlan.from_dict(json.loads(plan_path.read_text(encoding="utf-8")))
        assert lock["phase"] == "INTEGRATING"
        assert lock["t3_plan_digest"] == plan.plan_digest
        assert lock["t3_catalog_digest"] == plan.catalog_digest
        assert lock["t3_policy"] == "require_full_pytest"
        assert plan.requested_gate.value == "T3"
        assert plan.lifecycle.value == "integration"

    def test_prepare_without_evidence_contract_is_refused(self, lanes):
        result = lanes.raw_run("prepare")
        assert result.returncode == EXIT_ILLEGAL
        assert "requires -EvidencePlanPath and -ExecutionOwner" in result.stdout
        assert lanes.phase() == "IDLE"

    def test_policy_off_is_not_a_production_dev_lanes_option(self, lanes):
        plan_path, _ = lanes.evidence_paths()
        result = lanes.raw_run(
            "prepare",
            "-CanonicalPython", sys.executable,
            "-EvidencePlanPath", str(plan_path),
            "-ExecutionOwner", "PL/Operator",
            "-EvidencePolicy", "Off",
        )
        assert result.returncode != EXIT_OK
        assert lanes.phase() == "IDLE"

    def test_verify_without_bundle_cannot_reach_verified(self, lanes):
        result, _ = lanes.prepare_evidence()
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        verify = lanes.raw_run("verify")
        assert verify.returncode == EXIT_ILLEGAL
        assert "verify requires -EvidencePlanPath" in verify.stdout
        assert lanes.phase() == "INTEGRATING"


class TestCandidateValidationAndProductionWorkflow:
    def test_prepare_execute_assemble_verify_reaches_verified(self, production_lanes):
        prepared, plan_path = production_lanes.prepare_evidence()
        assert prepared.returncode == EXIT_OK, prepared.stdout + prepared.stderr
        plan = EvidencePlan.from_dict(
            json.loads(plan_path.read_text(encoding="utf-8"))
        )
        assert plan.requested_gate.value == "T3"
        assert production_lanes.lock()["t3_policy"] == "require_full_pytest"
        assert any(batch.provider == "full_pytest" for batch in plan.batches)

        env = dict(os.environ)
        env["PYTHONPATH"] = str(production_lanes.repo)
        entry = "Gepetto.E3.quality.integration"
        common = [
            "--repo-root", str(production_lanes.repo),
            "--candidate", production_lanes.lock()["candidate"],
            "--execution-owner", "PL/Operator",
            "--policy", "require_full_pytest",
        ]
        if _ELEVATED:
            batch = next(
                item for item in plan.batches
                if item.required_context.privilege is PrivilegeLevel.STANDARD
            )
            receipt = production_lanes.repo.parent / "refused-receipt.json"
            refused = subprocess.run(
                [
                    sys.executable, "-m", entry, "execute", *common,
                    "--plan", str(plan_path), "--batch", batch.id,
                    "--powershell", production_lanes.shell.path,
                    "--output", str(receipt),
                ],
                capture_output=True, text=True, cwd=production_lanes.repo,
                env=env, timeout=120,
            )
            assert refused.returncode == EXIT_ILLEGAL, refused.stdout + refused.stderr
            assert "actual execution context does not match T3 batch context" in refused.stderr
            assert "found in sys.modules" not in refused.stderr
            assert not receipt.exists()

            bundle_path = production_lanes.repo.parent / "t3-bundle.json"
            assembled = subprocess.run(
                [
                    sys.executable, "-m", entry, "assemble", *common,
                    "--plan", str(plan_path), "--output", str(bundle_path),
                ],
                capture_output=True, text=True, cwd=production_lanes.repo,
                env=env, timeout=120,
            )
            assert assembled.returncode == EXIT_ILLEGAL
            assert "found in sys.modules" not in assembled.stderr
            assert not bundle_path.exists()

            verified = production_lanes.raw_run(
                "verify",
                "-CanonicalPython", sys.executable,
                "-EvidencePlanPath", str(plan_path),
                "-EvidenceBundlePath", str(bundle_path),
                "-ExecutionOwner", "PL/Operator",
            )
            assert verified.returncode == EXIT_BLOCKED
            assert production_lanes.phase() == "INTEGRATING"
            return

        receipts = []
        for index, batch in enumerate(plan.batches):
            receipt = production_lanes.repo.parent / f"receipt-{index}.json"
            executed = subprocess.run(
                [
                    sys.executable, "-m", entry, "execute", *common,
                    "--plan", str(plan_path), "--batch", batch.id,
                    "--powershell", production_lanes.shell.path,
                    "--output", str(receipt),
                ],
                capture_output=True, text=True, cwd=production_lanes.repo,
                env=env, timeout=300,
            )
            assert executed.returncode == EXIT_OK, executed.stdout + executed.stderr
            assert "found in sys.modules" not in executed.stderr
            receipts.append(receipt)

        bundle_path = production_lanes.repo.parent / "t3-bundle.json"
        assemble = [
            sys.executable, "-m", entry, "assemble", *common,
            "--plan", str(plan_path),
        ]
        for receipt in receipts:
            assemble += ["--receipt", str(receipt)]
        assemble += ["--output", str(bundle_path)]
        assembled = subprocess.run(
            assemble, capture_output=True, text=True, cwd=production_lanes.repo,
            env=env, timeout=120,
        )
        assert assembled.returncode == EXIT_OK, assembled.stdout + assembled.stderr
        assert "found in sys.modules" not in assembled.stderr

        verified = production_lanes.raw_run(
            "verify",
            "-CanonicalPython", sys.executable,
            "-EvidencePlanPath", str(plan_path),
            "-EvidenceBundlePath", str(bundle_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert verified.returncode == EXIT_OK, verified.stdout + verified.stderr
        assert "candidate-bound T3 evidence bundle PASS" in verified.stdout
        assert production_lanes.phase() == "VERIFIED"

    def test_complete_candidate_bound_bundle_promotes_verified(self, lanes):
        result, plan_path = lanes.prepare_evidence()
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        bundle_path = lanes.write_passing_bundle(plan_path)
        verify = lanes.run(
            "verify",
            "-CanonicalPython", sys.executable,
            "-EvidencePlanPath", str(plan_path),
            "-EvidenceBundlePath", str(bundle_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert verify.returncode == EXIT_OK, verify.stdout + verify.stderr
        assert "candidate-bound T3 evidence bundle PASS" in verify.stdout
        assert lanes.phase() == "VERIFIED"

    def test_foreign_plan_cannot_substitute_for_locked_plan(self, lanes):
        result, plan_path = lanes.prepare_evidence()
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        bundle_path = lanes.write_passing_bundle(plan_path)
        raw = json.loads(plan_path.read_text(encoding="utf-8"))
        raw["plan_digest"] = "sha256:" + "0" * 64
        plan_path.write_text(json.dumps(raw), encoding="utf-8")
        verify = lanes.run(
            "verify",
            "-CanonicalPython", sys.executable,
            "-EvidencePlanPath", str(plan_path),
            "-EvidenceBundlePath", str(bundle_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert verify.returncode == EXIT_BLOCKED
        assert "does not match the plan recorded at prepare" in verify.stdout
        assert lanes.phase() == "INTEGRATING"

    def test_policy_on_cannot_verify_without_full_pytest_receipt(self, lanes):
        result, plan_path = lanes.prepare_evidence()
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        bundle_path = lanes.write_passing_bundle(
            plan_path, omit_provider="full_pytest"
        )
        verify = lanes.run(
            "verify",
            "-CanonicalPython", sys.executable,
            "-EvidencePlanPath", str(plan_path),
            "-EvidenceBundlePath", str(bundle_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert verify.returncode == EXIT_BLOCKED
        assert "bundle validation failed" in verify.stdout
        assert lanes.phase() == "INTEGRATING"

    def test_repository_mutation_still_blocks_before_evidence(self, lanes):
        result, plan_path = lanes.prepare_evidence()
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        bundle_path = lanes.write_passing_bundle(plan_path)
        (lanes.repo / "seed.txt").write_text("mutated\n", encoding="utf-8")
        verify = lanes.run(
            "verify",
            "-CanonicalPython", sys.executable,
            "-EvidencePlanPath", str(plan_path),
            "-EvidenceBundlePath", str(bundle_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert verify.returncode == EXIT_BLOCKED
        assert "unstaged changes to tracked files" in verify.stdout
        assert "validate candidate-bound T3 evidence bundle" not in verify.stdout
        assert lanes.phase() == "INTEGRATING"


class TestMasterCommitGuard:
    @pytest.mark.parametrize("extra", [(), ("--no-verify",)])
    def test_direct_master_message_commit_blocks(self, lanes, extra):
        _git(lanes.repo, "switch", "master")
        lanes.write("direct.txt", "blocked\n")
        _git(lanes.repo, "add", "direct.txt")
        result = lanes.run_git("commit", *extra, "-m", "direct master")
        assert result.returncode != EXIT_OK
        assert "BLOCK: direct master commit" in result.stderr
        assert lanes.sha("HEAD") == lanes.sha("origin/master")

    def test_verified_merge_no_edit_passes(self, lanes):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        committed = lanes.run_git("commit", "--no-edit")
        assert committed.returncode == EXIT_OK, committed.stdout + committed.stderr
        assert len(_git(lanes.repo, "rev-list", "--parents", "-n", "1", "HEAD").stdout.split()) == 3

    def test_verified_merge_ignores_poisoned_ambient_python(self, lanes):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        env, marker = lanes.poisoned_ambient_python()
        committed = lanes.run_git("commit", "--no-edit", env=env)
        assert committed.returncode == EXIT_OK, committed.stdout + committed.stderr
        assert not marker.exists(), "hook must not invoke ambient python"

    @pytest.mark.parametrize("canonical_state", ["missing", "unusable"])
    def test_canonical_interpreter_failure_blocks_merge_commit(
        self, lanes, canonical_state
    ):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        lanes.disable_canonical_python(canonical_state)
        result = lanes.run_git("commit", "--no-edit")
        assert result.returncode != EXIT_OK
        assert f"canonical repository interpreter {canonical_state}" in result.stderr

    @pytest.mark.parametrize("lock_state", ["missing", "corrupt", "schema"])
    def test_invalid_lock_blocks_prepared_merge_commit(self, lanes, lock_state):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        if lock_state == "missing":
            lanes.lock_path.unlink()
        elif lock_state == "corrupt":
            lanes.lock_path.write_text("{broken", encoding="ascii")
        else:
            lanes.write_lock(schema_version=2)
        result = lanes.run_git("commit", "--no-edit")
        assert result.returncode != EXIT_OK
        assert "BLOCK:" in result.stderr

    def test_non_master_commit_is_unaffected(self, lanes):
        lanes.disable_canonical_python("missing")
        env, marker = lanes.poisoned_ambient_python()
        env["GEPETTO_MASTER_GUARD"] = "break-glass"
        lanes.write("ordinary.txt", "ordinary\n")
        _git(lanes.repo, "add", "ordinary.txt")
        committed = lanes.run_git("commit", "-m", "ordinary lane commit", env=env)
        assert committed.returncode == EXIT_OK, committed.stdout + committed.stderr
        pushed = lanes.run_git("push", env=env)
        assert pushed.returncode == EXIT_OK, pushed.stdout + pushed.stderr
        assert not marker.exists(), "non-master hooks must not require Python"
        assert not lanes.audit_path.exists(), "non-master operations are not bypasses"

    def test_break_glass_requires_reason_and_writes_audit(self, lanes):
        _git(lanes.repo, "switch", "master")
        lanes.write("emergency.txt", "emergency\n")
        _git(lanes.repo, "add", "emergency.txt")
        refused = lanes.run_git(
            "commit", "-m", "emergency", env={"GEPETTO_MASTER_GUARD": "break-glass"}
        )
        assert refused.returncode != EXIT_OK
        assert "requires GEPETTO_MASTER_GUARD_REASON" in refused.stderr
        allowed = lanes.run_git(
            "commit", "-m", "emergency", env={
                "GEPETTO_MASTER_GUARD": "break-glass",
                "GEPETTO_MASTER_GUARD_REASON": "incident-126",
            },
        )
        assert allowed.returncode == EXIT_OK, allowed.stdout + allowed.stderr
        assert "BREAK-GLASS ACTIVE" in allowed.stderr
        audit = lanes.audit_path.read_text(encoding="utf-8")
        assert "hook=prepare-commit-msg" in audit
        assert "reason=incident-126" in audit


class TestMasterPushGuard:
    def test_valid_verified_merge_only_range_passes(self, lanes):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        assert lanes.run_git("commit", "--no-edit").returncode == EXIT_OK
        pushed = lanes.run_git("push", "origin", "master")
        assert pushed.returncode == EXIT_OK, pushed.stdout + pushed.stderr

    def test_verified_push_ignores_poisoned_ambient_python(self, lanes):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        assert lanes.run_git("commit", "--no-edit").returncode == EXIT_OK
        env, marker = lanes.poisoned_ambient_python()
        pushed = lanes.run_git("push", "origin", "master", env=env)
        assert pushed.returncode == EXIT_OK, pushed.stdout + pushed.stderr
        assert not marker.exists(), "hook must not invoke ambient python"

    @pytest.mark.parametrize("canonical_state", ["missing", "unusable"])
    def test_canonical_interpreter_failure_blocks_master_push(
        self, lanes, canonical_state
    ):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        assert lanes.run_git("commit", "--no-edit").returncode == EXIT_OK
        lanes.disable_canonical_python(canonical_state)
        pushed = lanes.run_git("push", "origin", "master")
        assert pushed.returncode != EXIT_OK
        assert f"canonical repository interpreter {canonical_state}" in pushed.stderr

    def test_first_parent_direct_commit_in_range_blocks(self, lanes):
        _git(lanes.repo, "switch", "master")
        lanes.write("direct.txt", "direct\n")
        _git(lanes.repo, "add", "direct.txt")
        bypass = {
            "GEPETTO_MASTER_GUARD": "break-glass",
            "GEPETTO_MASTER_GUARD_REASON": "construct disposable negative range",
        }
        assert lanes.run_git("commit", "-m", "direct", env=bypass).returncode == EXIT_OK
        tested = lanes.sha("HEAD")
        _git(lanes.repo, "merge", "--no-ff", "--no-commit", lanes.branch)
        lanes.write_lock(tested_master_sha=tested)
        assert lanes.run_git("commit", "--no-edit").returncode == EXIT_OK
        pushed = lanes.run_git("push", "origin", "master")
        assert pushed.returncode != EXIT_OK
        assert "first-parent non-merge commit" in pushed.stderr

    @pytest.mark.parametrize("lock_state", ["missing", "corrupt", "schema"])
    def test_invalid_lock_blocks_master_push(self, lanes, lock_state):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        assert lanes.run_git("commit", "--no-edit").returncode == EXIT_OK
        if lock_state == "missing":
            lanes.lock_path.unlink()
        elif lock_state == "corrupt":
            lanes.lock_path.write_text("{broken", encoding="ascii")
        else:
            lanes.write_lock(schema_version=99)
        pushed = lanes.run_git("push", "origin", "master")
        assert pushed.returncode != EXIT_OK
        assert "BLOCK:" in pushed.stderr

    def test_break_glass_push_requires_reason_and_audits(self, lanes):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        assert lanes.run_git("commit", "--no-edit").returncode == EXIT_OK
        lanes.lock_path.write_text("{broken", encoding="ascii")
        refused = lanes.run_git(
            "push", "origin", "master", env={"GEPETTO_MASTER_GUARD": "break-glass"}
        )
        assert refused.returncode != EXIT_OK
        assert "requires GEPETTO_MASTER_GUARD_REASON" in refused.stderr
        allowed = lanes.run_git(
            "push", "origin", "master", env={
                "GEPETTO_MASTER_GUARD": "break-glass",
                "GEPETTO_MASTER_GUARD_REASON": "recover verified release",
            },
        )
        assert allowed.returncode == EXIT_OK, allowed.stdout + allowed.stderr
        assert "BREAK-GLASS ACTIVE" in allowed.stderr
        audit = lanes.audit_path.read_text(encoding="utf-8")
        assert "hook=pre-push" in audit
        assert "reason=recover verified release" in audit

    def test_zero_remote_master_tuple_blocks_and_other_ref_passes(self, lanes):
        shell = _posix_sh()
        assert shell is not None, "Git POSIX sh is required for hook smoke"
        hook = lanes.repo / ".githooks" / "pre-push"
        local = lanes.sha("HEAD")
        zero = "0" * 40
        blocked = subprocess.run(
            [shell, str(hook)], cwd=lanes.repo, capture_output=True,
            input=f"refs/heads/master {local} refs/heads/master {zero}\n".encode(),
        )
        assert blocked.returncode != EXIT_OK
        assert b"creation/replacement" in blocked.stderr
        allowed = subprocess.run(
            [shell, str(hook)], cwd=lanes.repo, capture_output=True,
            input=f"refs/heads/topic {local} refs/heads/topic {zero}\n".encode(),
        )
        assert allowed.returncode == EXIT_OK, (allowed.stdout + allowed.stderr).decode()

class TestForbiddenVerbs:
    def test_tool_never_issues_a_mutating_verb(self):
        """The operator commits and pushes; the tool only prints those lines."""
        text = _TOOL.read_text(encoding="utf-8")
        code = "\n".join(
            line for line in text.split("\n")
            if not line.strip().startswith("#") and "Write-Host" not in line
        )
        for verb in ("'commit'", "'push'", "'reset'", "'clean'", "'stash'",
                     "'--force'", "'-D'", "'cherry-pick'", "'rebase'"):
            assert verb not in code, f"dev-lanes.ps1 must never issue git {verb}"
