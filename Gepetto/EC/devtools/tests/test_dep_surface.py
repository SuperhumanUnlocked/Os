# ---
# Header_Standard: "V1.4"
# Title: "Dependency Surface Scan Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DevTools.Tests.DepSurface"
# FilePath: "Gepetto/EC/devtools/tests/test_dep_surface.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Status: "Active"
# Summary: >
#   Verdict coverage for the dependency-contract scan against a fake git runner.
#   No real git process, no repository mutation.
# DocID: "devtools-tests-dep-surface-001"
# Visibility: "Visible"
# ---

"""Dependency-surface verdicts against a fake git runner."""

import pytest

from Gepetto.EC.devtools.dep_surface import (
    CLEAN,
    DEPENDENCY_CONTRACT_FILES,
    UNDECLARED,
    GitError,
    changed_files,
    classify,
    default_ref_range,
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

    @pytest.mark.parametrize("path", sorted(DEPENDENCY_CONTRACT_FILES))
    def test_every_contract_file_trips_the_verdict(self, path):
        """All six files are verdicts on their own — both worlds, all three kinds."""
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

    def test_similarly_named_files_do_not_trip(self):
        assert classify([
            "Gepetto/EC/devtools/pyproject.toml.template",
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

    def test_undeclared_render_lists_files(self):
        out = scan(fake_git(["uv.lock", "pyproject.toml"])).render()
        assert UNDECLARED in out
        assert "- uv.lock" in out
        assert "- pyproject.toml" in out
