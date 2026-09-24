# ---
# Header_Standard: "V1.4"
# Title: "Dependency Surface Scan Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.DevTools.Tests.DepSurface"
# FilePath: "Gepetto/E3/devtools/tests/test_dep_surface.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Status: "Active"
# Summary: >
#   Verdict coverage for the dependency-contract scan against a fake git runner,
#   including the per-world Maintenance attribute (BL-147 AP-X), and the root /
#   Assessment lock-parity tripwire. No real git process, no repository mutation.
# DocID: "devtools-tests-dep-surface-001"
# Visibility: "Visible"
# ---

"""Dependency-surface verdicts against a fake git runner, and the lock-parity
tripwire between the root and Assessment dependency worlds (BL-147 AP-1b)."""

import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from Gepetto.E3.devtools.dep_surface import (
    ASSESSMENT_WORLD,
    CLEAN,
    DEPENDENCY_CONTRACT_FILES,
    DEPENDENCY_WORLDS,
    MAINTENANCE_CONTRACT_FILES,
    UNDECLARED,
    GitError,
    changed_files,
    classify,
    default_ref_range,
    exempt_contract_files,
    scan,
)

_MERGE_BASE = "abc1234"


def fake_git(changed, merge_base=_MERGE_BASE, fail_on=()):
    """Git runner returning canned output; records every invocation."""
    calls = []

    def _run(args):
        calls.append(list(args))
        if args[0] in fail_on:
            raise GitError(f"git {args[0]} failed (fake)")
        if args[0] == "merge-base":
            return merge_base + "\n"
        if args[0] == "diff":
            return "\n".join(changed) + ("\n" if changed else "")
        raise AssertionError(f"unexpected git call: {args}")

    _run.calls = calls
    return _run


class TestClassify:
    def test_no_changes_is_clean(self):
        assert classify([]) == (CLEAN, ())

    def test_ordinary_code_change_is_clean(self):
        verdict, hits = classify(["Gepetto/M2/service.py", "Gepetto/EC/router/config/router.yaml"])
        assert (verdict, hits) == (CLEAN, ())

    @pytest.mark.parametrize("path", sorted(MAINTENANCE_CONTRACT_FILES))
    def test_every_guarded_contract_file_trips_the_verdict(self, path):
        """All six files of the guarded worlds are verdicts on their own."""
        verdict, hits = classify(["Gepetto/M2/service.py", path])
        assert verdict == UNDECLARED
        assert hits == (path,)

    def test_pyproject_alone_trips_without_uv_lock(self):
        """Indirect regeneration rule: 'touches uv.lock' is NOT the criterion."""
        assert classify(["pyproject.toml"])[0] == UNDECLARED

    def test_python_version_alone_trips_without_uv_lock(self):
        assert classify([".python-version"])[0] == UNDECLARED

    def test_device_agent_world_counts_too(self):
        assert classify(["Gepetto/EC/device_agents/uv.lock"])[0] == UNDECLARED

    def test_assessment_world_is_tracked_but_not_a_verdict(self):
        """BL-147 AP-X WO-X-B (PL R1): the Assessment world is exempt from the
        Maintenance requirement; its files are still reported as touched."""
        for path in ASSESSMENT_WORLD:
            assert path in DEPENDENCY_CONTRACT_FILES
            assert classify([path]) == (CLEAN, ())
            assert exempt_contract_files(["Gepetto/M2/service.py", path]) == (path,)

    def test_an_exempt_file_does_not_hide_a_guarded_one(self):
        paths = ["Gepetto/E3/assessment/uv.lock", "uv.lock"]
        assert classify(paths) == (UNDECLARED, ("uv.lock",))
        assert exempt_contract_files(paths) == ("Gepetto/E3/assessment/uv.lock",)

    def test_the_exemption_is_a_declared_world_attribute(self):
        """PL R2: not a path special case. The worlds partition the tracked set,
        and the guarded set is exactly the worlds that declare the requirement."""
        files = [path for world in DEPENDENCY_WORLDS for path in world.files]
        assert len(files) == len(set(files))
        assert set(files) == DEPENDENCY_CONTRACT_FILES
        required = {world.name: world.maintenance_required for world in DEPENDENCY_WORLDS}
        assert required == {"root": True, "device_agents": True, "assessment": False}
        assert MAINTENANCE_CONTRACT_FILES == frozenset(
            path for world in DEPENDENCY_WORLDS if world.maintenance_required
            for path in world.files
        )

    def test_similarly_named_files_do_not_trip(self):
        assert classify([
            "Gepetto/E3/devtools/pyproject.toml.template",
            "docs/uv.lock.md",
            "Spike/pyproject.toml",
        ])[0] == CLEAN

    def test_multiple_hits_preserve_input_order(self):
        paths = ["uv.lock", "Gepetto/M2/service.py", "pyproject.toml"]
        assert classify(paths)[1] == ("uv.lock", "pyproject.toml")


class TestScan:
    def test_clean_branch(self):
        result = scan(fake_git(["Gepetto/M2/service.py"]))
        assert result.verdict == CLEAN
        assert result.is_clean
        assert result.files == ()

    def test_undeclared_branch(self):
        result = scan(fake_git(["uv.lock", "Gepetto/M2/service.py"]))
        assert result.verdict == UNDECLARED
        assert not result.is_clean
        assert result.files == ("uv.lock",)

    def test_default_range_is_merge_base_to_head(self):
        runner = fake_git([])
        assert default_ref_range(runner) == f"{_MERGE_BASE}..HEAD"
        assert runner.calls[0] == ["merge-base", "master", "HEAD"]

    def test_scan_uses_default_range_when_none_given(self):
        runner = fake_git([])
        assert scan(runner).ref_range == f"{_MERGE_BASE}..HEAD"

    def test_explicit_range_skips_merge_base(self):
        runner = fake_git([])
        result = scan(runner, ref_range="v1..v2")
        assert result.ref_range == "v1..v2"
        assert not any(c[0] == "merge-base" for c in runner.calls)

    def test_custom_base_ref_is_forwarded(self):
        runner = fake_git([])
        scan(runner, base_ref="origin/master")
        assert runner.calls[0] == ["merge-base", "origin/master", "HEAD"]

    def test_git_failure_propagates(self):
        with pytest.raises(GitError):
            scan(fake_git([], fail_on=("merge-base",)))

    def test_scan_issues_only_read_only_git_commands(self):
        runner = fake_git(["uv.lock"])
        scan(runner)
        assert {c[0] for c in runner.calls} <= {"merge-base", "diff"}


class TestChangedFiles:
    def test_blank_lines_are_dropped(self):
        assert changed_files(fake_git(["a.py", "", "  ", "b.py"]), "r") == ("a.py", "b.py")

    def test_empty_diff(self):
        assert changed_files(fake_git([]), "r") == ()


class TestRender:
    def test_clean_render_states_nothing_touched(self):
        assert "no dependency-contract file touched" in scan(fake_git([])).render()

    def test_exempt_files_are_named_under_a_clean_verdict(self):
        result = scan(fake_git(["Gepetto/E3/assessment/uv.lock"]))
        assert result.verdict == CLEAN and result.is_clean
        out = result.render()
        assert "no Maintenance-requiring dependency-contract file touched" in out
        assert "~ Gepetto/E3/assessment/uv.lock" in out

    def test_undeclared_render_lists_files(self):
        out = scan(fake_git(["uv.lock", "pyproject.toml"])).render()
        assert UNDECLARED in out
        assert "- uv.lock" in out
        assert "- pyproject.toml" in out


# --- BL-147 AP-1b, PL R3: lock parity between the root and Assessment worlds ---
#
# The Assessment world declares the root runtime dependencies itself (Gepetto is
# on PYTHONPATH, never installed), so the EC/M2/MK code it imports runs on the
# Assessment world's copies of those packages. That is only the same code under
# the same libraries while the two locks agree. A root lock move of a shared
# package therefore turns this red until the Assessment lock follows it.

REPO_ROOT = Path(__file__).resolve().parents[4]
ROOT_PROJECT = REPO_ROOT / "pyproject.toml"
ROOT_LOCK = REPO_ROOT / "uv.lock"
ASSESSMENT_PROJECT = REPO_ROOT / "Gepetto" / "E3" / "assessment" / "pyproject.toml"
ASSESSMENT_LOCK = REPO_ROOT / "Gepetto" / "E3" / "assessment" / "uv.lock"


def locked_versions(lock: dict) -> dict[str, str]:
    """name -> version for every registry/git package; the project itself excluded."""
    return {
        canonicalize_name(package["name"]): package["version"]
        for package in lock["package"]
        if not {"virtual", "editable"} & set(package.get("source", {}))
    }


def parity_divergence(root_lock: dict, world_lock: dict) -> dict[str, tuple[str, str]]:
    root, world = locked_versions(root_lock), locked_versions(world_lock)
    return {
        name: (root[name], world[name])
        for name in sorted(set(root) & set(world))
        if root[name] != world[name]
    }


def declared(project: dict) -> dict[str, tuple[frozenset[str], str, str | None]]:
    return {
        canonicalize_name(req.name): (
            frozenset(req.extras), str(req.specifier), str(req.marker) if req.marker else None,
        )
        for req in (Requirement(text) for text in project["project"]["dependencies"])
    }


def _load(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


class TestWorldLockParity:
    def test_shared_packages_resolve_to_one_version(self):
        divergent = parity_divergence(_load(ROOT_LOCK), _load(ASSESSMENT_LOCK))
        assert divergent == {}, (
            "root and Assessment locks resolve shared packages differently "
            "(root, assessment); re-lock the Assessment world against the root one: "
            f"{divergent}"
        )

    def test_the_parity_is_not_vacuous(self):
        shared = set(locked_versions(_load(ROOT_LOCK))) & set(
            locked_versions(_load(ASSESSMENT_LOCK))
        )
        # Measured 83 at BL-147 AP-1b; this guards the proof, not the count.
        assert len(shared) >= 40
        assert {"fastapi", "pydantic", "uvicorn", "pyyaml"} <= shared

    def test_root_runtime_dependencies_are_declared_verbatim_in_the_assessment_world(self):
        root, world = declared(_load(ROOT_PROJECT)), declared(_load(ASSESSMENT_PROJECT))
        mismatched = {
            name: (spec, world.get(name)) for name, spec in root.items()
            if world.get(name) != spec
        }
        assert mismatched == {}, (
            "every root runtime dependency must appear in the Assessment world with "
            f"identical extras, specifier and marker: {mismatched}"
        )

    def test_a_divergent_version_is_caught(self):
        """The red half: one moved version is a named divergence."""
        root, world = _load(ROOT_LOCK), _load(ASSESSMENT_LOCK)
        target = next(
            p for p in world["package"] if canonicalize_name(p["name"]) == "pydantic"
        )
        target["version"] = "0.0.0"
        assert "pydantic" in parity_divergence(root, world)

    def test_the_mx_edge_survives_the_guard_exemption(self, tmp_path):
        """BL-147 AP-X WO-X-B (MUST d). An Assessment-lock edit that moves a package
        the root also depends on no longer needs the Maintenance token, and this
        tripwire is what still turns it red. Moved in the lock's TEXT, on a copy,
        exactly as a re-lock would write it - not in the parsed dict."""
        import re

        root_deps = set(declared(_load(ROOT_PROJECT)))
        shared = sorted(root_deps & set(locked_versions(_load(ASSESSMENT_LOCK))))
        assert shared, "no root runtime dependency is locked in the Assessment world"
        name = shared[0]
        text = ASSESSMENT_LOCK.read_text(encoding="utf-8")
        pattern = re.compile(
            r'(\[\[package\]\]\nname = "' + re.escape(name) + r'"\nversion = ")([^"]+)(")',
            re.IGNORECASE,
        )
        moved, count = pattern.subn(r"\g<1>0.0.0.post999\g<3>", text)
        assert count == 1, f"{name} not found once in the Assessment lock"
        copy = tmp_path / "uv.lock"
        copy.write_text(moved, encoding="utf-8")

        assert classify(["Gepetto/E3/assessment/uv.lock"]) == (CLEAN, ())
        assert parity_divergence(_load(ROOT_LOCK), _load(copy)) == {
            name: (locked_versions(_load(ROOT_LOCK))[name], "0.0.0.post999")
        }

    def test_the_root_world_no_longer_declares_assessment_packages(self):
        project = _load(ROOT_PROJECT)
        assert "assessment" not in project.get("dependency-groups", {})
        assert project["tool"]["uv"]["default-groups"] == ["dev"]
        assert "sources" not in project["tool"]["uv"]
        names = set(locked_versions(_load(ROOT_LOCK)))
        assert not {"inspect-ai", "inspect-evals", "openai"} & names
