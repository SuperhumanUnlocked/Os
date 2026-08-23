# ---
# Header_Standard: "V1.4"
# Title: "uv World State Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Tests"
# FilePath: "Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "The non-interference guard on every uv argv, the four-way population comparison, projection parsing, and a full observation run against a throwaway world whose pin, environment and lock all diverge — proving the canonical environment is byte-identical afterwards."
# DocID: "9a41cd6e7b03428fa5d19e0c8b47f236"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""World-state observation.

The drift fixture at the bottom is the test this AP exists for. The existing
live smoke proves the reporter does not damage a *conforming* machine, which is
the easy case: nothing there is trying to reconcile anything. The interesting
case is a world that is visibly wrong — a pin that does not match the running
interpreter, an environment missing most of its packages and carrying one nobody
asked for — because that is precisely the state a package manager will try to
fix if it is given the chance. This test puts the reporter in front of exactly
that and then proves the canonical environment did not move.

The fixture is built in a throwaway directory and observed via ``--repo-root``.
The canonical ``.venv`` is never mutated to create a test condition; doing that
would be reproducing the 2026-08-16 incident on purpose and calling it coverage.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from Gepetto.Epoptis.dependency_reporting import worlds as w
from Gepetto.Epoptis.dependency_reporting.render import render_markdown
from Gepetto.Epoptis.dependency_reporting.report import generate_report

from .fingerprint import REPO_ROOT, drift, fingerprint

# --------------------------------------------------------------------------
# the non-interference guard
# --------------------------------------------------------------------------

_GOOD = ["uv", "tree", "--frozen", "--offline", "--no-python-downloads", "--project", "."]


def test_the_allowed_shape_passes():
    w.assert_noninterfering(_GOOD)
    w.assert_noninterfering(["uv", "export", "--locked", "--offline", "--no-python-downloads"])


@pytest.mark.parametrize("verb", ["sync", "lock", "add", "remove", "run", "pip", "venv", "python", "build"])
def test_every_reconciling_verb_is_refused(verb):
    """The allowlist, from the other side. `uv lock --check` is in here too.

    It reads like a harmless question, and this work order forbids `uv lock`
    without an exception clause — so the guard has none either.
    """
    argv = ["uv", verb, "--frozen", "--offline", "--no-python-downloads"]
    with pytest.raises(w.NonInterferenceError, match="allowlist"):
        w.assert_noninterfering(argv)


def test_uv_lock_check_specifically_is_refused():
    with pytest.raises(w.NonInterferenceError):
        w.assert_noninterfering(["uv", "lock", "--check", "--offline", "--no-python-downloads", "--frozen"])


@pytest.mark.parametrize("flag", ["-U", "--upgrade", "--refresh", "--outdated", "-o", "--output-file"])
def test_flags_that_could_change_the_observed_state_are_refused(flag):
    with pytest.raises(w.NonInterferenceError, match="can change what it observes"):
        w.assert_noninterfering([*_GOOD, flag])


def test_a_call_with_neither_frozen_nor_locked_is_refused():
    with pytest.raises(w.NonInterferenceError, match="exactly one"):
        w.assert_noninterfering(["uv", "tree", "--offline", "--no-python-downloads"])


def test_a_call_carrying_both_lock_modes_is_refused():
    with pytest.raises(w.NonInterferenceError, match="exactly one"):
        w.assert_noninterfering([*_GOOD, "--locked"])


@pytest.mark.parametrize("missing", ["--offline", "--no-python-downloads"])
def test_the_required_flags_are_required(missing):
    argv = [a for a in _GOOD if a != missing]
    with pytest.raises(w.NonInterferenceError, match="non-interference flags"):
        w.assert_noninterfering(argv)


def test_a_non_uv_argv_is_refused():
    with pytest.raises(w.NonInterferenceError, match="not a uv command"):
        w.assert_noninterfering(["pip", "install", "--frozen", "--offline", "--no-python-downloads"])


def test_run_uv_cannot_bypass_the_guard():
    """The guard is inside the spawn path, not merely next to it."""
    with pytest.raises(w.NonInterferenceError):
        w.run_uv(["uv", "sync"])


def test_every_argv_this_module_builds_passes_its_own_guard(tmp_path):
    for verb, mode in (("export", "--locked"), ("tree", "--frozen")):
        w.assert_noninterfering(w._base_argv(verb, tmp_path, None, mode))


# --------------------------------------------------------------------------
# version comparison
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("left", "right", "equal"),
    [
        ("1.0", "1.0.0", True),
        ("2.10.2", "2.10.2", True),
        ("0.4.6", "0.4.6.post0", False),
        ("1.0.0", "1.0.1", False),
        ("nightly", "nightly", True),
        ("nightly", "other", False),
    ],
)
def test_versions_are_compared_by_pep_440_not_by_text(left, right, equal):
    assert w.versions_equal(left, right) is equal


def test_a_missing_side_is_never_equal():
    assert w.versions_equal(None, "1.0.0") is False
    assert w.versions_equal("1.0.0", None) is False


@pytest.mark.parametrize(
    ("pin", "actual", "expected"),
    [
        ("3.14.7", "3.14.7", True),
        ("3.14", "3.14.7", True),
        ("3.14.6", "3.14.7", False),
        ("3.13", "3.14.7", False),
    ],
)
def test_a_less_specific_pin_is_satisfied_by_any_matching_micro(pin, actual, expected):
    assert w.pin_satisfied(pin, actual) is expected


def test_an_unreadable_version_gives_cannot_tell_not_no():
    """`None` and `False` are different answers and must stay different."""
    assert w.pin_satisfied("not-a-version", "3.14.7") is None
    assert w.pin_satisfied("3.14.7", "") is None


# --------------------------------------------------------------------------
# the four-way population comparison
# --------------------------------------------------------------------------


def test_the_four_sets_partition_the_union():
    expected = {"a": "1.0.0", "b": "2.0.0", "c": "3.0.0"}
    installed = {"a": "1.0.0", "b": "2.1.0", "d": "4.0.0"}
    result = w.compare_populations(expected, installed)

    assert [p["name"] for p in result.match] == ["a"]
    assert [p["name"] for p in result.mismatch] == ["b"]
    assert result.mismatch[0] == {"name": "b", "expected": "2.0.0", "installed": "2.1.0"}
    assert [p["name"] for p in result.missing] == ["c"]
    assert [p["name"] for p in result.extraneous] == ["d"]
    assert result.diverges


def test_extraneous_is_reported_not_swallowed():
    """A package nothing asked for is the residue of a half-done sync."""
    result = w.compare_populations({}, {"ghost": "9.9.9"})
    assert result.extraneous == [{"name": "ghost", "installed": "9.9.9"}]
    assert result.diverges


def test_an_exact_environment_does_not_diverge():
    result = w.compare_populations({"a": "1.0"}, {"a": "1.0.0"})
    assert not result.diverges
    assert result.match == [{"name": "a", "version": "1.0.0"}]


# --------------------------------------------------------------------------
# projection parsing
# --------------------------------------------------------------------------


def test_installed_distributions_reads_name_and_version_only(tmp_path):
    dist = tmp_path / "Pydantic_Settings-2.14.2.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: pydantic-settings\nVersion: 2.14.2\n\n"
        "Name: not-a-real-field\nVersion: 0.0.0\n",
        encoding="utf-8",
    )
    assert w.installed_distributions(tmp_path) == {"pydantic-settings": "2.14.2"}


DOC = '{"resolution": {}, "roots": []}'


@pytest.mark.parametrize(
    "text",
    [
        f"Using CPython 3.14.7 interpreter at: x\n{DOC}",
        f"{DOC}\nUsing CPython 3.14.7 interpreter at: x\n",
        f"note {{ brace }} in prose\n{DOC}\ntrailing\n",
    ],
)
def test_the_document_is_found_whichever_side_the_chatter_lands_on(text):
    """Merged stdout/stderr puts uv's chatter before OR after the document.

    The trailing case is not hypothetical: it is what the device-agent world
    actually emitted, and slicing from the first brace turned a healthy
    observation into `parse-failed`.
    """
    assert w.extract_tree_json(text) == {"resolution": {}, "roots": []}


def test_output_with_no_document_is_an_error_not_a_guess():
    with pytest.raises(ValueError, match="resolution"):
        w.extract_tree_json('uv failed: {"error": "nope"}')


def test_a_conforming_environment_names_the_groups_it_was_projected_against(tmp_path):
    projection = w.Projection(
        packages={"fastapi": "0.1.0"},
        groups=["assessment", "dev"],
        schema="preview",
        command=["uv", "tree"],
    )
    site = tmp_path / ".venv" / "Lib" / "site-packages" / "fastapi-0.1.0.dist-info"
    site.mkdir(parents=True)
    (site / "METADATA").write_text("Name: fastapi\nVersion: 0.1.0\n\n", encoding="utf-8")

    check = w.check_environment(tmp_path, tmp_path / ".venv", projection)
    assert check.verdict == w.CONFORMS
    assert "assessment, dev" in check.detail
    assert check.evidence["projection_groups"] == ["assessment", "dev"]


def test_a_projection_that_could_not_be_taken_is_unknown_not_conforming(tmp_path):
    """A missing expected set must never read as an empty expected set."""
    projection = w.Projection({}, [], None, ["uv", "tree"], error="uv exploded", failure_kind="parse-failed")
    check = w.check_environment(tmp_path, tmp_path / ".venv", projection)
    assert check.verdict == w.UNKNOWN
    assert check.observation_status == "parse-failed"


# --------------------------------------------------------------------------
# interpreter conformity — the tautology that was removed
# --------------------------------------------------------------------------


def test_the_world_row_no_longer_reads_its_own_declaration_source():
    """The AP-4c manifest change, asserted on the shipped manifest.

    The old ``version_check`` was a ``file_read`` of ``.python-version`` — the
    same file ``declared_constraints`` cites — so the comparison could not fail.
    A row whose reading comes from its own declaration is not an observation.
    """
    from Gepetto.Epoptis.dependency_reporting.manifest import load_manifest

    manifest = load_manifest(Path(__file__).resolve().parent.parent / "dependency_manifest.yaml")
    worlds = [r for r in manifest.rows if r["class"] == w.UV_WORLD_CLASS]
    assert worlds

    for row in worlds:
        cited = {str(c["source"]) for c in row["declared_constraints"]}
        check = row["version_check"]
        assert check["strategy"] == "cli_regex", row["id"]
        reads = check["bin"]
        for source in cited:
            assert not reads.endswith(source), f"{row['id']} still reads its own declaration source {source}"
        assert ".venv" in reads, row["id"]


def test_pyvenv_contradiction_is_reported_rather_than_resolved(tmp_path, monkeypatch):
    """Two witnesses disagree; neither is quietly preferred over the other."""
    (tmp_path / ".python-version").write_text("3.14.7\n", encoding="utf-8")
    venv = tmp_path / ".venv"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text("home = x\nversion_info = 3.14.6\n", encoding="utf-8")
    monkeypatch.setattr(w, "executed_interpreter_version", lambda _p: ("3.14.7", "ok"))

    check = w.check_interpreter_conformity(tmp_path, venv, venv / "python.exe")
    assert check.verdict == w.CONFORMS
    assert check.evidence["corroboration"] == w.CORROBORATION_CONTRADICTED
    assert "3.14.6" in check.evidence["contradiction"]
    assert "3.14.7" in check.evidence["contradiction"]
    assert "Corroboration contradicted" in check.detail


def test_a_pin_the_environment_does_not_satisfy_violates(tmp_path, monkeypatch):
    (tmp_path / ".python-version").write_text("3.11.9\n", encoding="utf-8")
    venv = tmp_path / ".venv"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text("version = 3.14.7\n", encoding="utf-8")
    monkeypatch.setattr(w, "executed_interpreter_version", lambda _p: ("3.14.7", "ok"))

    check = w.check_interpreter_conformity(tmp_path, venv, venv / "python.exe")
    assert check.verdict == w.VIOLATES
    assert check.evidence["corroboration"] == w.CORROBORATION_AGREES


def test_the_null_observer_declines_loudly(tmp_path):
    state = w.NullWorldObserver().observe("fixture", tmp_path)
    assert [c.verdict for c in state.checks] == [w.UNKNOWN] * 3
    assert all(c.observation_status != "ok" for c in state.checks)


# --------------------------------------------------------------------------
# the drift fixture — a full observation run against a world that is wrong
# --------------------------------------------------------------------------

DRIFT_PIN = "3.11.9"
GHOST = ("ghost", "9.9.9")


def _build_drift_world(root: Path) -> Path:
    """A throwaway world whose pin, environment and lock all disagree.

    Built entirely inside ``root``. Nothing here reads or writes the canonical
    environment except to copy two files out of it and to borrow the running
    interpreter to create a fresh empty venv.
    """
    root.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REPO_ROOT / "pyproject.toml", root / "pyproject.toml")
    shutil.copyfile(REPO_ROOT / "uv.lock", root / "uv.lock")

    # Divergence 1 — the pin names an interpreter this world does not run.
    (root / ".python-version").write_text(f"{DRIFT_PIN}\n", encoding="utf-8")

    # Divergence 2 — an environment that exists and is nearly empty, so almost
    # the whole projection comes out missing. `--without-pip` keeps it fast and
    # keeps the population under this test's control.
    subprocess.run(  # noqa: S603 - argv list, no shell, interpreter is sys.executable
        [sys.executable, "-m", "venv", "--without-pip", str(root / ".venv")],
        check=True,
        capture_output=True,
        timeout=300,
    )

    # Divergence 3 — a package nothing asked for.
    name, version = GHOST
    dist = root / ".venv" / "Lib" / "site-packages" / f"{name}-{version}.dist-info"
    if not dist.parent.is_dir():  # POSIX layout
        dist = next((root / ".venv" / "lib").glob("python*/site-packages")) / f"{name}-{version}.dist-info"
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n\nplaced by the drift fixture\n",
        encoding="utf-8",
    )
    return root


def _drift_manifest(good_doc: dict) -> dict:
    row = good_doc["dependencies"][0]
    row.update(
        {
            "id": "fixture-world",
            "class": "uv-world",
            "world_id": "fixture",
            "acquisition_kind": "uv",
            "install_location": "%GEPETTO_OS_ROOT%",
            "declared_constraints": [
                {"source": ".python-version", "anchor": {"whole_file": True}, "field": "interpreter pin"}
            ],
            "version_check": {
                "strategy": "cli_regex",
                "bin": "%GEPETTO_OS_ROOT%/.venv/Scripts/python.exe",
                "args": ["--version"],
                "regex": r"^Python (\d+\.\d+\.\d+)",
            },
            "latest_source": None,
            "version_scheme": "none",
        }
    )
    good_doc["dependencies"] = [row]
    return good_doc


@pytest.mark.live
def test_observing_a_drifting_world_changes_nothing_on_the_canonical_one(
    good_doc, manifest_factory, tmp_path
):
    """MUST 11. The whole reporter, pointed at a world that is visibly wrong.

    Everything a package manager would want to fix is present at once: a pin the
    interpreter does not satisfy, an environment missing 100+ locked packages,
    and one package that is installed and unaccounted for. If any part of this
    package reconciles rather than observes, this is the run where it happens.
    """
    world = _build_drift_world(tmp_path / "drift-world")
    before = fingerprint()

    report = generate_report(
        manifest_path=manifest_factory(_drift_manifest(good_doc)),
        repo_root=world,
        cache_dir=tmp_path / "cache",
    )

    after = fingerprint()
    moved = drift(before, after)
    assert not moved, f"observing a drifting world mutated the canonical machine: {moved}"
    assert len(before) == 14, f"the fingerprint must watch 14 fields, not {len(before)}"

    # ... and the observed world is not repaired either.
    assert (world / ".python-version").read_text(encoding="utf-8").strip() == DRIFT_PIN
    assert (world / "uv.lock").read_bytes() == (REPO_ROOT / "uv.lock").read_bytes()

    state = report["observations"][0]["world_state"]

    # Check 3 — the pin and the running interpreter disagree, and the row says so.
    interpreter = state["interpreter_conformity"]
    assert interpreter["verdict"] == "violates"
    assert interpreter["evidence"]["declared_pin"] == DRIFT_PIN
    assert interpreter["evidence"]["environment_interpreter"] != DRIFT_PIN

    # Check 2 — the environment is measured against uv's own projection.
    environment = state["environment"]
    assert environment["verdict"] == "violates"
    assert environment["observation_status"] == "ok"
    assert environment["evidence"]["expected_count"] > 100
    assert len(environment["evidence"]["missing"]) > 100
    assert {"name": GHOST[0], "installed": GHOST[1]} in environment["evidence"]["extraneous"]
    assert state["projection_groups"], "the projection must name the groups it ran against"

    # Check 1 — this fixture's lock genuinely is current for its pyproject.
    assert state["lock_currency"]["verdict"] == "conforms"

    # The row's own reading is the environment's interpreter, never the pin file.
    assert report["observations"][0]["installed_version"] != DRIFT_PIN
    assert report["observations"][0]["comparison_declared"] == "violates"


@pytest.mark.live
def test_a_diverging_world_expands_to_packages_in_the_markdown(good_doc, manifest_factory, tmp_path):
    """MUST 9's other half: lossy while conforming, specific while diverging."""
    world = _build_drift_world(tmp_path / "drift-world")
    report = generate_report(
        manifest_path=manifest_factory(_drift_manifest(good_doc)),
        repo_root=world,
        cache_dir=tmp_path / "cache",
    )
    md = render_markdown(report)

    assert "lossy view" in md
    assert "`latest.json`" in md
    assert "### `fixture-world` — what diverges" in md
    assert f"`{GHOST[0]}` `{GHOST[1]}` — installed, not in the projection" in md
    assert "not installed" in md

    # JSON stays complete whatever the markdown chose to show: every package on
    # every side of the comparison survives a round trip, not just a count.
    complete = json.loads(json.dumps(report))["observations"][0]["world_state"]["environment"]["evidence"]
    assert complete["site_packages"]
    assert len(complete["missing"]) == complete["expected_count"] - len(complete["match"]) - len(
        complete["mismatch"]
    )
    assert all(set(entry) == {"name", "expected"} for entry in complete["missing"])
    assert all(set(entry) == {"name", "installed"} for entry in complete["extraneous"])


@pytest.mark.live
def test_a_stale_lock_is_reported_as_not_current(tmp_path):
    """Check 1's failing side, on a world whose pyproject moved past its lock."""
    world = tmp_path / "stale-world"
    world.mkdir()
    shutil.copyfile(REPO_ROOT / "uv.lock", world / "uv.lock")
    shutil.copyfile(REPO_ROOT / ".python-version", world / ".python-version")
    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    # Inject a dependency the copied lock cannot satisfy. Anchored on the
    # dependencies-table opening, not on any one specifier string: anchoring on a
    # specifier made this fixture silently degrade into a no-op the moment BL-132
    # AP-3 rewrote that declaration, and a no-op here reports "conforms".
    staged = text.replace(
        "dependencies = [" + chr(10),
        'dependencies = [' + chr(10) + '    "rich>=13,<14",' + chr(10),
        1,
    )
    assert staged != text, "stale-lock fixture failed to inject its extra dependency"
    (world / "pyproject.toml").write_text(staged, encoding="utf-8")

    before = fingerprint()
    check = w.check_lock_currency(world, Path(sys.executable))
    after = fingerprint()

    assert not drift(before, after), "a currency check must not repair the lock it fails"
    assert check.verdict == w.VIOLATES
    assert check.observation_status == "ok"
    assert check.evidence["exit_code"] != 0
    # The lock the check just failed is byte-identical to the one it was handed.
    assert (world / "uv.lock").read_bytes() == (REPO_ROOT / "uv.lock").read_bytes()
