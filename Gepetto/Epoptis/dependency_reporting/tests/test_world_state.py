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

import hashlib
import importlib.metadata
import json
import re
import sys
from pathlib import Path

import pytest

from Gepetto.Epoptis.dependency_reporting import worlds as w

from .fingerprint import REPO_ROOT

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
# what is installed, read off the disk without asking the network
#
# BL-138 AP-X-3-FIX (F138-11) moved this section here from
# `test_declarations.py`. It exercises `w.installed_distributions` and
# `w.site_packages`, which is this module's subject; it sat next to the
# upstream-declaration tests only because the AP that wrote it happened to be
# working in that file.
# --------------------------------------------------------------------------
def _dist_info(site_packages: Path, name: str, version: str, *, body: str = "") -> Path:
    """One `*.dist-info/METADATA` of the shape an installer writes."""
    directory = site_packages / f"{name}-{version}.dist-info"
    directory.mkdir(parents=True)
    header = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
    (directory / "METADATA").write_text(
        header + ("\n" + body if body else ""), encoding="utf-8"
    )
    return directory


class TestInstalledMetadataIsRead:
    """The parser, against metadata this test wrote.

    `installed_distributions` is deliberately a filesystem read and not a uv or
    pip subprocess -- the one thing this observation must never do is reconcile
    the environment while measuring it. That makes the header parse the whole
    contract, and until now it was reachable only through `@pytest.mark.live`
    tests that no gate runs.
    """

    def test_a_dist_info_yields_its_canonical_name_and_version(self, tmp_path):
        _dist_info(tmp_path, "Some_Package", "1.2.3")
        assert w.installed_distributions(tmp_path) == {"some-package": "1.2.3"}

    def test_only_the_header_block_is_read(self, tmp_path):
        """A Description body can contain anything, including something that
        looks exactly like the header -- a README quoting an older release is
        enough. Reading past the blank line would report that release as
        installed."""
        _dist_info(
            tmp_path,
            "honest",
            "2.0.0",
            body="Name: impostor\nVersion: 0.0.1\n\nA README that quotes a header.",
        )
        assert w.installed_distributions(tmp_path) == {"honest": "2.0.0"}

    def test_the_first_value_of_a_repeated_field_wins(self, tmp_path):
        directory = tmp_path / "dup-1.0.0.dist-info"
        directory.mkdir()
        (directory / "METADATA").write_text(
            "Name: dup\nVersion: 1.0.0\nVersion: 9.9.9\n", encoding="utf-8"
        )
        assert w.installed_distributions(tmp_path) == {"dup": "1.0.0"}

    def test_a_dist_info_without_metadata_is_skipped_rather_than_fatal(self, tmp_path):
        (tmp_path / "broken-1.0.0.dist-info").mkdir()
        _dist_info(tmp_path, "intact", "1.0.0")
        # The broken neighbour must not take the readable one down with it.
        assert w.installed_distributions(tmp_path) == {"intact": "1.0.0"}

    def test_metadata_missing_either_field_is_not_reported(self, tmp_path):
        directory = tmp_path / "nameless-1.0.0.dist-info"
        directory.mkdir()
        (directory / "METADATA").write_text("Version: 1.0.0\n", encoding="utf-8")
        assert w.installed_distributions(tmp_path) == {}

    def test_site_packages_is_found_in_either_layout(self, tmp_path):
        windows = tmp_path / "win-venv" / "Lib" / "site-packages"
        windows.mkdir(parents=True)
        assert w.site_packages(tmp_path / "win-venv") == windows

        posix = tmp_path / "posix-venv" / "lib" / "python3.14" / "site-packages"
        posix.mkdir(parents=True)
        assert w.site_packages(tmp_path / "posix-venv") == posix

        (tmp_path / "empty-venv").mkdir()
        assert w.site_packages(tmp_path / "empty-venv") is None


class TestInstalledMetadataLive:
    """The same parser, against the environment this suite is running in.

    The class above would pass unchanged against a `.venv` that had been
    deleted. This one is the non-vacuity half: it reads the executing
    interpreter's real `site-packages` and cross-checks it against
    `importlib.metadata`, which answers the same question through an entirely
    different code path. A hand parser that drifted would disagree with the
    stdlib one, and nothing else in this package would notice.

    The executing interpreter is the seam, not `<repo>/.venv`: a NonPrimary
    worktree has no local venv by contract, while `importlib.metadata` still
    answers for the interpreter that is running this test.
    """

    @staticmethod
    def _canonical_world() -> Path:
        found = w.site_packages(Path(sys.prefix))
        if found is None:
            pytest.skip("the executing interpreter has no site-packages on this host")
        return found

    def test_the_canonical_world_reports_what_is_installed(self):
        installed = w.installed_distributions(self._canonical_world())
        assert installed, "the canonical world read as empty"
        # Both are certainly present: psutil is a runtime dependency since
        # BL-138 AP-7a, pytest is what is executing this line.
        assert "psutil" in installed
        assert "pytest" in installed

    def test_every_reading_agrees_with_the_stdlib_metadata_reader(self):
        installed = w.installed_distributions(self._canonical_world())
        compared = 0
        mismatches = []
        for name, version in sorted(installed.items()):
            try:
                stdlib = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                continue
            compared += 1
            if stdlib != version:
                mismatches.append((name, version, stdlib))
        assert not mismatches, f"disagrees with importlib.metadata: {mismatches}"
        assert compared > 20, (
            f"only {compared} distributions were cross-checked; the comparison is thin"
        )


# --------------------------------------------------------------------------
# environment origin — the projection follows how the environment was made
#
# BL-168 AP-3. Every layout below is a scratch directory. A dev lane carries a
# `.git` entry; a materialized release carries manifest v1 `release.json` whose
# lock_digest names its uv.lock and is synced `--no-dev`. The SAME installed
# population is judged under both, so a verdict that does not move with the
# origin evidence would fail here rather than pass by accident.
# --------------------------------------------------------------------------

RUNTIME = {"fastapi": "0.1.0", "anyio": "4.0.0"}
DEV_ONLY = {"pytest": "9.0.0"}
_LOCK_TEXT = "version = 1\n# scratch lock\n"


def _lock_digest(text: str = _LOCK_TEXT) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _release_manifest(**over: object) -> dict:
    doc = {
        "schema_version": 1,
        "tag": "v9.9.9",
        "commit": "a" * 40,
        "source_digest": "sha256:" + "1" * 64,
        "tree_digest": "sha256:" + "2" * 64,
        "lock_digest": _lock_digest(),
        "python": "3.14.0",
        "uv_version": "0.12.2",
        "materializer_version": "b" * 40,
        "caddy": {"version": "2.11.4", "sha256": "c" * 64},
        "venv_digest": "sha256:" + "3" * 64,
        "rehearsal": False,
        "materialized_at": "2026-10-16T00:00:00Z",
    }
    doc.update(over)
    return doc


def _world(root: Path, *, git: str | None = None, release: dict | None = None,
           installed: dict[str, str] | None = None) -> Path:
    """A scratch world: lock, pin, venv with exactly ``installed`` dist-infos."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "uv.lock").write_bytes(_LOCK_TEXT.encode("utf-8"))
    (root / "pyproject.toml").write_text('[project]\nname = "proj"\nversion = "0.1.0"\n', encoding="utf-8")
    (root / ".python-version").write_text("3.14\n", encoding="utf-8")
    if git == "dir":
        (root / ".git").mkdir()
    elif git == "file":
        (root / ".git").write_text("gitdir: elsewhere/.git/worktrees/x\n", encoding="utf-8")
    if release is not None:
        (root / "release.json").write_text(json.dumps(release), encoding="utf-8")
    scripts = root / ".venv" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "python.exe").write_bytes(b"")
    site = root / ".venv" / "Lib" / "site-packages"
    site.mkdir(parents=True)
    for name, version in (installed if installed is not None else RUNTIME).items():
        _dist_info(site, name, version)
    return root


def _tree_payload(argv: list[str]) -> str:
    """uv tree's answer for the scratch lock: runtime always, `dev` unless --no-dev."""
    packages = dict(RUNTIME)
    roots = [{"id": "proj==0.1.0"}]
    if "--no-dev" not in argv:
        packages.update(DEV_ONLY)
        roots.append({"id": "proj:dev==0.1.0"})
    resolution = {
        f"{name}=={version}": {"name": name, "version": version, "source": {"registry": "https://pypi.org/simple"}}
        for name, version in packages.items()
    }
    resolution["proj==0.1.0"] = {"name": "proj", "version": "0.1.0", "source": {"virtual": "."}}
    return "uv chatter\n" + json.dumps({"schema": {"version": "preview"}, "roots": roots, "resolution": resolution})


@pytest.fixture
def fake_uv(monkeypatch):
    """Every uv argv the observer builds, answered offline and recorded."""
    calls: list[list[str]] = []

    def run(argv, timeout=w.UV_TIMEOUT_SEC):
        w.assert_noninterfering(argv)
        calls.append(list(argv))
        if argv[1] == "tree":
            return True, _tree_payload(argv), 0
        return True, "", 0

    monkeypatch.setattr(w, "run_uv", run)
    monkeypatch.setattr(w, "executed_interpreter_version", lambda _p: ("3.14.0", "ok"))
    return calls


class TestOriginClassification:
    """Which evidence selects which projection — and what evidence cannot."""

    def test_a_git_directory_is_a_dev_checkout_with_default_groups(self, tmp_path):
        world = _world(tmp_path / "lane", git="dir")
        origin = w.classify_origin(world, world)
        assert origin.kind == w.ORIGIN_DEV_CHECKOUT
        assert origin.projection_flags == ()

    def test_a_linked_worktree_git_file_is_a_dev_checkout_too(self, tmp_path):
        world = _world(tmp_path / "lane", git="file")
        assert w.classify_origin(world, world).kind == w.ORIGIN_DEV_CHECKOUT

    def test_a_manifest_v1_naming_this_lock_is_a_release_projected_without_dev(self, tmp_path):
        world = _world(tmp_path / "release", release=_release_manifest())
        origin = w.classify_origin(world, world)
        assert origin.kind == w.ORIGIN_RELEASE
        assert origin.projection_flags == ("--no-dev",)
        assert origin.evidence["lock_digest"] == origin.evidence["observed_lock_digest"]
        assert origin.evidence["tag"] == "v9.9.9"
        assert "--no-dev" in origin.reason

    def test_no_marker_at_all_is_unknown(self, tmp_path):
        world = _world(tmp_path / "bare")
        assert w._vcs_marker(world) is None, "precondition: the scratch root sits under no checkout"
        origin = w.classify_origin(world, world)
        assert origin.kind == w.ORIGIN_UNKNOWN
        assert "nothing evidences" in origin.reason

    @pytest.mark.parametrize(
        ("label", "layout", "reason"),
        [
            ("release and checkout at once", {"git": "dir", "release": _release_manifest()}, "contradictory"),
            ("lock_digest names another lock",
             {"release": _release_manifest(lock_digest="sha256:" + "f" * 64)}, "does not describe"),
            ("schema_version 2", {"release": _release_manifest(schema_version=2)}, "schema_version 2"),
            ("a key missing", {"release": {k: v for k, v in _release_manifest().items() if k != "tag"}},
             "missing keys ['tag']"),
            ("an unknown key", {"release": _release_manifest(sync_groups=["dev"])}, "unknown keys"),
            ("rehearsal not a bool", {"release": _release_manifest(rehearsal="no")}, "rehearsal"),
        ],
    )
    def test_contradictory_or_malformed_evidence_is_unknown(self, tmp_path, label, layout, reason):
        world = _world(tmp_path / "w", **layout)
        origin = w.classify_origin(world, world)
        assert origin.kind == w.ORIGIN_UNKNOWN, label
        assert reason in origin.reason, origin.reason

    def test_a_release_json_that_is_not_json_is_unknown(self, tmp_path):
        world = _world(tmp_path / "w")
        (world / "release.json").write_text("{not json", encoding="utf-8")
        origin = w.classify_origin(world, world)
        assert origin.kind == w.ORIGIN_UNKNOWN
        assert "unreadable as JSON" in origin.reason

    def test_a_release_evidences_only_its_root_world(self, tmp_path):
        """materialize syncs the root world; a nested world's venv has no contract."""
        root = _world(tmp_path / "release", release=_release_manifest())
        nested = _world(root / "Gepetto" / "EC" / "device_agents")
        origin = w.classify_origin(root, nested)
        assert origin.kind == w.ORIGIN_UNKNOWN
        assert "only the root world" in origin.reason

    def test_installed_packages_never_select_the_projection(self, tmp_path):
        """Two environments, one with the dev group installed, one without: same origin."""
        with_dev = _world(tmp_path / "a", release=_release_manifest(), installed={**RUNTIME, **DEV_ONLY})
        without = _world(tmp_path / "b", release=_release_manifest(), installed=RUNTIME)
        left, right = w.classify_origin(with_dev, with_dev), w.classify_origin(without, without)
        assert (left.kind, left.projection_flags, left.reason) == (right.kind, right.projection_flags, right.reason)
        assert left.kind == w.ORIGIN_RELEASE


# A release as the materializer leaves it, restated here: manifest v1 whose
# tree_digest is the sha256 of release.files.sha256 (sorted `<sha256>  <path>`
# lines), the Assessment world's markers listed there and present on disk.
_ASSESSMENT = "Gepetto/E3/assessment"
_ASSESSMENT_MARKERS = ("uv.lock", ".python-version", ".venv/pyvenv.cfg", ".venv/Scripts/python.exe")
_NESTED_REASONS = {
    "legacy": "Assessment venv is missing from this release",
    "unlisted": "not listed in release.files.sha256",
    "absent": "but missing on disk",
    "digest": "release inventory digest",
    "no-inventory": "missing or unreadable",
    "other-world": "only the root world",
}


def _release_with_assessment(base: Path, *, venv: bool = True, listed: bool = True, on_disk: bool = True,
                             tree_digest: str | None = None) -> Path:
    root = _world(base)
    markers = [f"{_ASSESSMENT}/{marker}" for marker in _ASSESSMENT_MARKERS if venv or not marker.startswith(".venv/")]
    if on_disk:
        for marker in markers:
            (root / marker).parent.mkdir(parents=True, exist_ok=True)
            (root / marker).write_bytes(b"marker\n")
    entries = {"uv.lock": _LOCK_TEXT.encode("utf-8")} | ({marker: b"marker\n" for marker in markers} if listed else {})
    inventory = "".join(f"{hashlib.sha256(data).hexdigest()}  {path}\n" for path, data in sorted(entries.items()))
    (root / "release.files.sha256").write_bytes(inventory.encode("utf-8"))
    digest = "sha256:" + hashlib.sha256(inventory.encode("utf-8")).hexdigest()
    (root / "release.json").write_text(json.dumps(_release_manifest(tree_digest=tree_digest or digest)),
                                       encoding="utf-8")
    return root


class TestNestedReleaseWorld:
    """The Assessment world under a release is release origin on its inventory alone."""

    def test_the_assessment_world_of_a_release_is_release_origin_without_dev(self, tmp_path):
        root = _release_with_assessment(tmp_path / "release")
        origin = w.classify_origin(root, root / _ASSESSMENT)
        assert origin.kind == w.ORIGIN_RELEASE
        assert origin.projection_flags == ("--no-dev",)
        assert origin.excluded_groups == ("dev",)
        assert "Assessment world" in origin.reason
        manifest = json.loads((root / "release.json").read_text(encoding="utf-8"))
        assert origin.evidence["tree_digest"] == origin.evidence["observed_tree_digest"] == manifest["tree_digest"]
        assert origin.evidence["inventory_entries"] == 1 + len(_ASSESSMENT_MARKERS)
        assert origin.evidence["assessment_markers"] == [f"{_ASSESSMENT}/{m}" for m in _ASSESSMENT_MARKERS]

    def test_the_root_world_of_the_same_release_is_unchanged(self, tmp_path):
        root = _release_with_assessment(tmp_path / "release")
        plain = _world(tmp_path / "plain", release=_release_manifest())
        nested, flat = w.classify_origin(root, root), w.classify_origin(plain, plain)
        assert (nested.kind, nested.projection_flags, nested.reason) == (flat.kind, flat.projection_flags, flat.reason)
        assert set(nested.evidence) == set(flat.evidence)

    @pytest.mark.parametrize(("case", "layout", "world"), [
        ("legacy", {"venv": False}, _ASSESSMENT),
        ("unlisted", {"listed": False}, _ASSESSMENT),
        ("absent", {"on_disk": False}, _ASSESSMENT),
        ("digest", {"tree_digest": "sha256:" + "9" * 64}, _ASSESSMENT),
        ("no-inventory", {}, _ASSESSMENT),
        ("other-world", {}, "Gepetto/EC/device_agents"),
    ])
    def test_every_unproven_nested_world_is_unknown_for_its_own_reason(self, tmp_path, case, layout, world):
        root = _release_with_assessment(tmp_path / "release", **layout)
        if case == "no-inventory":
            (root / "release.files.sha256").unlink()
        origin = w.classify_origin(root, root / world)
        assert origin.kind == w.ORIGIN_UNKNOWN
        assert origin.projection_flags == ()
        hits = [name for name, phrase in _NESTED_REASONS.items() if phrase in origin.reason]
        assert hits == [case], origin.reason


class TestObservationFollowsOrigin:
    """The full observer on scratch layouts, uv answered offline."""

    def test_a_dev_lane_missing_its_dev_group_violates(self, tmp_path, fake_uv):
        world = _world(tmp_path / "lane", git="dir", installed=RUNTIME)
        state = w.UvWorldObserver(origin_root=world).observe("fixture", world)
        env = state.environment
        assert env.verdict == w.VIOLATES
        assert env.evidence["missing"] == [{"name": "pytest", "expected": "9.0.0"}]
        assert state.projection_groups == ["dev"]
        assert "--no-dev" not in state.projection_command
        assert state.environment_origin["kind"] == w.ORIGIN_DEV_CHECKOUT

    def test_the_same_population_conforms_as_a_materialized_release(self, tmp_path, fake_uv):
        """Missing `dev` packages are the release contract, not drift."""
        world = _world(tmp_path / "release", release=_release_manifest(), installed=RUNTIME)
        state = w.UvWorldObserver(origin_root=world).observe("fixture", world)
        env = state.environment
        assert env.verdict == w.CONFORMS, env.detail
        assert env.evidence["missing"] == [] and env.evidence["extraneous"] == []
        assert "--no-dev" in state.projection_command
        assert state.projection_groups == []
        assert env.evidence["environment_origin"]["kind"] == w.ORIGIN_RELEASE
        assert "origin materialized-release" in env.detail

    def test_a_release_missing_a_runtime_package_violates(self, tmp_path, fake_uv):
        world = _world(tmp_path / "release", release=_release_manifest(), installed={"fastapi": "0.1.0"})
        env = w.UvWorldObserver(origin_root=world).observe("fixture", world).environment
        assert env.verdict == w.VIOLATES
        assert env.evidence["missing"] == [{"name": "anyio", "expected": "4.0.0"}]

    def test_a_release_carrying_dev_packages_reports_them_extraneous(self, tmp_path, fake_uv):
        world = _world(tmp_path / "release", release=_release_manifest(), installed={**RUNTIME, **DEV_ONLY})
        env = w.UvWorldObserver(origin_root=world).observe("fixture", world).environment
        assert env.verdict == w.VIOLATES
        assert env.evidence["extraneous"] == [{"name": "pytest", "installed": "9.0.0"}]

    def test_contradictory_evidence_leaves_only_the_environment_unknown(self, tmp_path, fake_uv):
        """No projection is taken; lock currency and interpreter still are."""
        world = _world(tmp_path / "w", git="dir", release=_release_manifest())
        state = w.UvWorldObserver(origin_root=world).observe("fixture", world)
        assert state.environment.verdict == w.UNKNOWN
        assert state.environment.observation_status == "source-unavailable"
        assert "contradictory" in state.environment.detail
        assert state.projection_command == [] and state.projection_groups == []
        assert [c[1] for c in fake_uv] == ["export"], "no projection may be taken without an evidenced origin"
        assert state.lock_currency.verdict == w.CONFORMS
        assert state.interpreter_conformity.verdict == w.CONFORMS

    def test_the_lock_and_interpreter_checks_do_not_depend_on_origin(self, tmp_path, fake_uv):
        lane = w.UvWorldObserver().observe("a", _world(tmp_path / "lane", git="dir"))
        release = w.UvWorldObserver().observe("b", _world(tmp_path / "rel", release=_release_manifest()))
        for left, right in ((lane.lock_currency, release.lock_currency),
                            (lane.interpreter_conformity, release.interpreter_conformity)):
            assert (left.verdict, left.observation_status) == (right.verdict, right.observation_status)
        exports = [c for c in fake_uv if c[1] == "export"]
        assert len(exports) == 2 and all("--no-dev" not in c for c in exports)

    def test_the_release_projection_argv_still_passes_the_guard(self, tmp_path):
        argv = w._base_argv("tree", tmp_path, None, "--frozen") + list(w.RELEASE_PROJECTION_FLAGS)
        w.assert_noninterfering(argv)


class TestReleaseSyncContractPin:
    """The release origin rests on what materialize.ps1 does; pin it to that.

    `classify_origin` maps manifest v1 to `--no-dev` because the materializer
    that writes v1 syncs `--no-dev`. Should the materializer change its sync or
    its manifest keys without a schema bump, the projection would silently ask
    the wrong question — so this reads the script and fails first.
    """

    MATERIALIZE = REPO_ROOT / "tools" / "release" / "materialize.ps1"

    def test_the_materializer_syncs_without_dev(self):
        text = self.MATERIALIZE.read_text(encoding="utf-8")
        assert "@('sync', '--frozen', '--no-dev'," in text
        assert re.search(r"^\s*schema_version\s*=\s*1\s*$", text, re.MULTILINE)

    def test_the_manifest_keys_epoptis_reads_are_the_ones_materialize_writes(self):
        text = self.MATERIALIZE.read_text(encoding="utf-8")
        block = text.split("$manifest = [ordered]@{", 1)[1]
        depth, end = 1, 0
        for end, char in enumerate(block):
            depth += {"{": 1, "}": -1}.get(char, 0)
            if depth == 0:
                break
        keys = set(re.findall(r"^\s{8}(\w+)\s*=", block[:end], re.MULTILINE))
        assert keys == w._RELEASE_KEYS
