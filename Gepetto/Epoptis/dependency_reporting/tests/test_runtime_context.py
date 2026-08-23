# ---
# Header_Standard: "V1.4"
# Title: "Runtime Context and Embedded Capability Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Tests"
# FilePath: "Gepetto/Epoptis/dependency_reporting/tests/test_runtime_context.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Proves the BL-133 AP-1 additions: the evidence gate refuses to probe without a consumer, floors come from consuming code, capability versions are read per governed runtime, provenance is key-addressed, host rows are checked rather than labelled, and latest.json grew only additively."
# DocID: "0699eb2ad3f8291cc2b7c8a33f512ea3"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""What the runtime-context block has to keep being true.

The tests are grouped by the claim they defend rather than by module, because
each claim is the reason a piece of this design exists:

* a capability is observed only where the repository proves it is used, and the
  probe is not merely ignored but never run;
* the floor is whatever the consuming code enforces, taken from that code;
* a capability version comes from the governed interpreter that was asked, one
  reading per world, with no fallback to the reporter's own runtime;
* provenance is addressed by key, and no version literal originates in this
  package;
* the host row is *checked* against the governed set, so a wrong label surfaces
  as a contradiction instead of standing;
* nothing that existed in ``latest.json`` before AP-1 changed shape.

No test here spawns a real interpreter unless it is proving that a real
interpreter answers; the rest inject a reader.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from Gepetto.Epoptis.dependency_reporting import capabilities as caps
from Gepetto.Epoptis.dependency_reporting import runtimes as rt
from Gepetto.Epoptis.dependency_reporting.adapters import (
    STATUS_OK,
    STATUS_SOURCE_UNAVAILABLE,
)

SQLITE = caps.REGISTRY[0]


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _reading(version: str | None = "3.53.1", status: str = STATUS_OK) -> caps.CapabilityReading:
    return caps.CapabilityReading(
        version=version,
        version_info=[int(p) for p in version.split(".")] if version else None,
        module_origin=r"C:\rt\Lib\sqlite3\__init__.py",
        bundled_with_runtime=True,
        observation_status=status,
        error=None if status == STATUS_OK else "stubbed failure",
    )


# --------------------------------------------------------------------------
# the registry cannot carry code
# --------------------------------------------------------------------------


def test_a_registry_entry_that_is_not_an_identifier_is_refused():
    """The safety argument of the whole module, asserted rather than assumed."""
    with pytest.raises(caps.RegistryError, match="not a dotted identifier"):
        caps.EmbeddedCapability(
            capability_id="evil",
            title="t",
            provider_kind=caps.PROVIDER_PYTHON_RUNTIME,
            module="os'); __import__('shutil').rmtree('/'); ('",
            version_attr="v",
            version_info_attr="vi",
            version_scheme="semver",
            import_patterns=(),
        )


def test_the_probe_source_never_pastes_the_module_into_an_import_statement():
    source = caps.probe_source(SQLITE)
    assert "import sqlite3" not in source
    assert "importlib.import_module('sqlite3')" in source
    assert caps.SENTINEL in source


# --------------------------------------------------------------------------
# the evidence gate
# --------------------------------------------------------------------------


def test_no_consumer_means_no_probe_at_all(tmp_path):
    """Absence is not observed quietly — the runtimes are never asked."""
    _write(tmp_path, "app/main.py", "def hello():\n    return 1\n")

    asked: list[str] = []

    def reader(interpreter, capability):  # pragma: no cover - must not run
        asked.append(interpreter)
        return _reading()

    evidence = caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"]
    entry = caps.observe_capability(SQLITE, evidence, [{"world_id": "w", "interpreter_path": "py"}], reader)

    assert evidence.status == caps.EVIDENCE_NONE
    assert asked == []
    assert entry["probe_performed"] is False
    assert entry["runtime_observations"] == []
    assert "proves it is used" in entry["probe_skipped_reason"]


def test_absence_is_reported_as_not_seen_never_as_unused(tmp_path):
    """P3. The scan states its own limit inside the record it produces."""
    _write(tmp_path, "app/main.py", "x = 1\n")
    evidence = caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"].to_dict()
    assert evidence["status"] == "none-found"
    assert "not a claim that nothing uses it" in evidence["search_limit"]
    assert "unused" not in json.dumps(evidence)


def test_an_import_edge_admits_the_capability_and_is_quoted(tmp_path):
    _write(tmp_path, "app/store.py", "import os\nimport sqlite3\n\n\ndef go():\n    return sqlite3\n")
    evidence = caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"]

    assert evidence.status == caps.EVIDENCE_POSITIVE
    assert evidence.consumer_files == ["app/store.py"]
    site = evidence.consumer_sites[0]
    assert site.line == 2
    assert site.snippet == "import sqlite3"


def test_a_file_that_only_mentions_the_name_is_not_a_consumer(tmp_path):
    """`_search_terms` counts mentions; this scan counts import edges."""
    _write(tmp_path, "docs/notes.py", "# we should think about sqlite3 one day\nNAME = 'sqlite3'\n")
    assert caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"].status == caps.EVIDENCE_NONE


def test_the_reporter_is_not_its_own_consumer(tmp_path):
    """This package names sqlite3 in the registry; that is not an edge."""
    _write(tmp_path, "Gepetto/Epoptis/dependency_reporting/x.py", "import sqlite3\n")
    assert caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"].consumer_files == []


# --------------------------------------------------------------------------
# the floor comes from the consuming code
# --------------------------------------------------------------------------


def test_a_named_constant_floor_is_resolved_to_its_tuple(tmp_path):
    """The form M2 actually writes."""
    _write(
        tmp_path,
        "m2/store.py",
        "import sqlite3\n\n_MIN_SQLITE = (3, 35, 0)\n\n\n"
        "def check():\n    if sqlite3.sqlite_version_info < _MIN_SQLITE:\n        raise RuntimeError('no')\n",
    )
    evidence = caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"]
    assert evidence.declared_floor == "3.35.0"
    assert evidence.floor_status == caps.FLOOR_DECLARED
    site = evidence.contract_sites[0]
    assert site["constant"] == "_MIN_SQLITE"
    assert site["constant_source"] == "m2/store.py:3"


def test_a_literal_tuple_floor_is_read_directly(tmp_path):
    _write(tmp_path, "a/s.py", "import sqlite3\nassert sqlite3.sqlite_version_info >= (3, 24)\n")
    evidence = caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"]
    assert evidence.declared_floor == "3.24.0"


def test_the_strictest_floor_binds(tmp_path):
    """Two consumers, two floors: the system is bound by the higher one."""
    _write(tmp_path, "a/s.py", "import sqlite3\nassert sqlite3.sqlite_version_info >= (3, 24, 0)\n")
    _write(tmp_path, "b/s.py", "import sqlite3\nassert sqlite3.sqlite_version_info >= (3, 35, 0)\n")
    assert caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"].declared_floor == "3.35.0"


def test_version_dependent_usage_without_a_readable_floor_is_not_reported_as_no_floor(tmp_path):
    """The distinction the third floor status exists to keep."""
    _write(
        tmp_path,
        "a/s.py",
        "import sqlite3\nfrom .elsewhere import FLOOR\n\n"
        "def check():\n    return sqlite3.sqlite_version_info < FLOOR\n",
    )
    evidence = caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"]
    assert evidence.declared_floor is None
    assert evidence.floor_status == caps.FLOOR_UNPARSED


def test_no_floor_anywhere_is_its_own_status(tmp_path):
    _write(tmp_path, "a/s.py", "import sqlite3\n")
    evidence = caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"]
    assert evidence.floor_status == caps.FLOOR_ABSENT
    verdict, detail = caps.conformity("3.53.1", evidence.declared_floor)
    assert verdict == "unknown"
    assert "nothing to conform to" in detail


# --------------------------------------------------------------------------
# conformity is a verdict, not advice
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "observed,floor,expected",
    [
        ("3.53.1", "3.35.0", "conforms"),
        ("3.35.0", "3.35.0", "conforms"),
        ("3.34.9", "3.35.0", "violates"),
        (None, "3.35.0", "unknown"),
        ("3.53.1", None, "unknown"),
        ("not-a-version", "3.35.0", "unknown"),
    ],
)
def test_conformity_verdicts(observed, floor, expected):
    assert caps.conformity(observed, floor)[0] == expected


def test_no_capability_output_recommends_anything(tmp_path):
    _write(tmp_path, "a/s.py", "import sqlite3\nassert sqlite3.sqlite_version_info >= (3, 35, 0)\n")
    evidence = caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"]
    entry = caps.observe_capability(
        SQLITE, evidence, [{"world_id": "w", "interpreter_path": "py"}], lambda i, c: _reading()
    )
    blob = json.dumps(entry)
    for term in ("update_required", "recommended_version", "should_upgrade"):
        assert term not in blob


# --------------------------------------------------------------------------
# one reading per governed runtime, and never a substituted one
# --------------------------------------------------------------------------


def test_every_governed_runtime_is_asked_separately(tmp_path):
    _write(tmp_path, "a/s.py", "import sqlite3\nassert sqlite3.sqlite_version_info >= (3, 35, 0)\n")
    evidence = caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"]

    answers = {"pyA": "3.53.1", "pyB": "3.20.0"}
    asked: list[str] = []

    def reader(interpreter, capability):
        asked.append(interpreter)
        return _reading(answers[interpreter])

    entry = caps.observe_capability(
        SQLITE,
        evidence,
        [
            {"world_id": "root", "interpreter_path": "pyA"},
            {"world_id": "device-agents", "interpreter_path": "pyB"},
        ],
        reader,
    )

    assert asked == ["pyA", "pyB"]
    by_world = {r["world_id"]: r for r in entry["runtime_observations"]}
    assert by_world["root"]["version"] == "3.53.1"
    assert by_world["root"]["contract_conformity"] == "conforms"
    assert by_world["device-agents"]["version"] == "3.20.0"
    assert by_world["device-agents"]["contract_conformity"] == "violates"


def test_a_world_without_an_interpreter_is_unknown_with_a_reason_not_borrowed(tmp_path):
    """The substitution this AP removes: no world inherits another's numbers."""
    _write(tmp_path, "a/s.py", "import sqlite3\nassert sqlite3.sqlite_version_info >= (3, 35, 0)\n")
    evidence = caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"]

    entry = caps.observe_capability(
        SQLITE,
        evidence,
        [
            {"world_id": "root", "interpreter_path": "pyA"},
            {"world_id": "broken", "interpreter_path": None, "observation_error": "no .venv"},
        ],
        lambda i, c: _reading(),
    )
    broken = [r for r in entry["runtime_observations"] if r["world_id"] == "broken"][0]
    assert broken["version"] is None
    assert broken["contract_conformity"] == "unknown"
    assert broken["observation_status"] == STATUS_SOURCE_UNAVAILABLE
    assert broken["error"]


def test_an_unreadable_interpreter_answer_is_typed_not_guessed(monkeypatch):
    monkeypatch.setattr(caps, "run_argv", lambda argv, timeout=0: (True, "not json at all", 0))
    reading = caps.read_capability("py", SQLITE)
    assert reading.version is None
    assert reading.observation_status == "parse-failed"
    assert "no capability line" in reading.error


def test_an_unspawnable_interpreter_is_source_unavailable(monkeypatch):
    monkeypatch.setattr(caps, "run_argv", lambda argv, timeout=0: (False, "binary not found: py", -1))
    reading = caps.read_capability("py", SQLITE)
    assert reading.observation_status == STATUS_SOURCE_UNAVAILABLE
    assert reading.version is None


# --------------------------------------------------------------------------
# governed runtimes and their provenance
# --------------------------------------------------------------------------


def _world_row(root: Path, world_id: str = "w", rel: str = "") -> dict:
    location = "%GEPETTO_OS_ROOT%" + (f"/{rel}" if rel else "")
    return {
        "id": f"uv-world-{world_id}",
        "class": "uv-world",
        "world_id": world_id,
        "install_location": location,
        "version_check": {"strategy": "cli_regex", "bin": "python", "args": [], "regex": r"(\d+)"},
    }


def _world_tree(root: Path, rel: str = "") -> Path:
    world = root / rel if rel else root
    _write(world, ".python-version", "3.14.7\n")
    _write(
        world,
        "pyproject.toml",
        '[project]\nname = "w"\nrequires-python = ">=3.14,<3.15"\n\n[tool.uv]\nrequired-version = ">=0.12.2"\n',
    )
    _write(world, ".venv/pyvenv.cfg", "home = C:\\rt\nversion = 3.14.7\n")
    _write(world, ".venv/Scripts/python.exe", "")
    return world


def test_provenance_is_addressed_by_key_and_never_by_line(tmp_path):
    _world_tree(tmp_path)
    roots = {"%GEPETTO_OS_ROOT%": str(tmp_path)}
    observed = rt.observe_governed_runtimes(
        (_world_row(tmp_path),), roots, tmp_path, lambda p: ({"version": "3.14.7"}, STATUS_OK, None)
    )
    provenance = observed[0]["declared_provenance"]
    keys = {(p["source"], p["key"]): p["value"] for p in provenance}

    assert keys[(".python-version", "file-contents")] == "3.14.7"
    assert keys[("pyproject.toml", "project.requires-python")] == ">=3.14,<3.15"
    assert keys[("pyproject.toml", "tool.uv.required-version")] == ">=0.12.2"
    assert keys[(".venv/pyvenv.cfg", "version")] == "3.14.7"
    # A line-number anchor is exactly what D3 is repairing elsewhere; none is
    # created here. `file-contents` and TOML key paths survive an edit above them.
    for entry in provenance:
        assert ":" not in entry["source"].rsplit("/", 1)[-1]
        assert not entry["key"].split(".")[-1].isdigit()


def test_an_unreadable_declaration_is_present_and_unresolved_not_absent(tmp_path):
    """Omitting it would read as "this world declares nothing"."""
    world = _world_tree(tmp_path)
    (world / ".python-version").unlink()
    roots = {"%GEPETTO_OS_ROOT%": str(tmp_path)}
    observed = rt.observe_governed_runtimes(
        (_world_row(tmp_path),), roots, tmp_path, lambda p: ({"version": "3.14.7"}, STATUS_OK, None)
    )
    pin = [p for p in observed[0]["declared_provenance"] if p["key"] == "file-contents"][0]
    assert pin["resolved"] is False
    assert pin["value"] is None
    assert pin["note"]


def test_a_world_with_no_environment_still_appears_with_its_reason(tmp_path):
    _write(tmp_path, ".python-version", "3.14.7\n")
    _write(tmp_path, "pyproject.toml", '[project]\nname = "w"\n')
    roots = {"%GEPETTO_OS_ROOT%": str(tmp_path)}
    observed = rt.observe_governed_runtimes((_world_row(tmp_path),), roots, tmp_path, lambda p: (None, "x", "y"))
    assert observed[0]["interpreter_path"] is None
    assert observed[0]["observation_status"] == STATUS_SOURCE_UNAVAILABLE
    assert "cannot be asked" in observed[0]["observation_error"]


def test_the_runtime_version_comes_from_the_interpreter_not_from_the_pin(tmp_path):
    """A pin is a declaration. Reading it back as the observation is the AP-4c defect."""
    _world_tree(tmp_path)
    roots = {"%GEPETTO_OS_ROOT%": str(tmp_path)}
    observed = rt.observe_governed_runtimes(
        (_world_row(tmp_path),),
        roots,
        tmp_path,
        lambda p: ({"version": "3.13.2", "implementation": "cpython"}, STATUS_OK, None),
    )
    assert observed[0]["interpreter_version"] == "3.13.2"
    pin = [p for p in observed[0]["declared_provenance"] if p["key"] == "file-contents"][0]
    assert pin["value"] == "3.14.7"


def test_every_provenance_value_is_read_from_the_file_not_supplied_by_this_package(tmp_path):
    """Provenance may never be a value this reporter invented.

    Asserted behaviourally rather than by grepping the module for version-shaped
    strings: a world declaring values nothing would ever guess must come back
    reporting exactly those, which is the property that matters and the one a
    source grep only approximates.
    """
    world = _world_tree(tmp_path)
    _write(world, ".python-version", "9.9.9-fixture\n")
    _write(
        world,
        "pyproject.toml",
        '[project]\nname = "w"\nrequires-python = ">=9.9,<9.10"\n\n[tool.uv]\nrequired-version = ">=99.0.1"\n',
    )
    roots = {"%GEPETTO_OS_ROOT%": str(tmp_path)}
    observed = rt.observe_governed_runtimes(
        (_world_row(tmp_path),), roots, tmp_path, lambda p: ({"version": "9.9.9"}, STATUS_OK, None)
    )
    values = {p["key"]: p["value"] for p in observed[0]["declared_provenance"]}
    assert values["file-contents"] == "9.9.9-fixture"
    assert values["project.requires-python"] == ">=9.9,<9.10"
    assert values["tool.uv.required-version"] == ">=99.0.1"


# --------------------------------------------------------------------------
# host inventory is checked, not labelled
# --------------------------------------------------------------------------


def test_a_host_row_is_categorised_and_carries_no_second_probe(tmp_path):
    rows = ({"id": "python", "version_check": {"bin": "definitely-not-a-real-binary-xyz"}},)
    observations = [{"id": "python", "installed_version": "3.14.7"}]
    entries = rt.observe_host_inventory(rows, observations, [], {}, ("python",))

    assert entries[0]["category"] == rt.HOST_INVENTORY_CATEGORY
    assert entries[0]["installed_version"] == "3.14.7"
    assert entries[0]["installed_version_source"] == "observations[id=python].installed_version"
    assert entries[0]["is_governed_runtime"] is False
    assert entries[0]["conflicting_sources"] == []
    # A bare binary is a PATH lookup, and the entry says so: the row's version is
    # then a fact about a PATH, not about the host, and a reader must be able to
    # see that without knowing how the reporter was launched.
    assert entries[0]["probe_binary_resolution"].startswith("PATH lookup")


def test_an_absolute_probe_binary_is_not_reported_as_a_path_lookup(tmp_path):
    binary = _write(tmp_path, "tools/python.exe", "")
    rows = ({"id": "python", "version_check": {"bin": str(binary)}},)
    observations = [{"id": "python", "installed_version": "3.14.7"}]
    entries = rt.observe_host_inventory(rows, observations, [], {}, ("python",))
    assert entries[0]["probe_binary_resolution"] == "absolute path from the declaration"


def test_a_host_row_that_is_actually_a_governed_interpreter_is_contradicted(tmp_path):
    """The label is not trusted: it is verified against the governed set."""
    interpreter = _write(tmp_path, "world/.venv/Scripts/python.exe", "")
    rows = ({"id": "python", "version_check": {"bin": str(interpreter)}},)
    observations = [{"id": "python", "installed_version": "3.14.7"}]
    governed = [{"world_id": "root", "interpreter_path": str(interpreter)}]

    entries = rt.observe_host_inventory(rows, observations, governed, {}, ("python",))
    assert entries[0]["is_governed_runtime"] is True
    assert "not host truth on this run" in entries[0]["conflicting_sources"][0]


# --------------------------------------------------------------------------
# the live report: additive, and true on this host
# --------------------------------------------------------------------------


@pytest.mark.live
def test_live_report_carries_the_runtime_context_block(tmp_path):
    from Gepetto.Epoptis.dependency_reporting.report import generate_report

    from .fingerprint import REPO_ROOT

    report = generate_report(repo_root=REPO_ROOT, cache_dir=tmp_path / "cache")
    context = report["runtime_context"]

    worlds = {r["world_id"] for r in context["governed_runtimes"]}
    assert worlds == {"root", "device-agents"}
    for runtime in context["governed_runtimes"]:
        assert runtime["observation_status"] == STATUS_OK
        assert runtime["interpreter_version"]
        assert runtime["is_virtual_environment"] is True

    sqlite = [c for c in context["embedded_capabilities"] if c["capability_id"] == "sqlite"][0]
    assert sqlite["management_class"] == "runtime-bundled"
    assert sqlite["evidence"]["status"] == "positive"
    assert sqlite["evidence"]["declared_floor"] == "3.35.0"
    assert {r["world_id"] for r in sqlite["runtime_observations"]} == worlds
    for reading in sqlite["runtime_observations"]:
        assert reading["observation_status"] == STATUS_OK
        assert reading["version"]
        assert reading["bundled_with_runtime"] is True
        assert reading["contract_conformity"] == "conforms"

    # The host row is categorised and CHECKED, and the check is asserted rather
    # than its outcome. That outcome is launcher-dependent by construction: the
    # manifest declares a bare `python`, so the row observes whichever interpreter
    # led PATH — the host one under the canonical launcher, the root world's under
    # a wrapper that puts .venv\\Scripts first. What must hold either way is that
    # the verdict matches the evidence and never stands unexplained.
    host = context["host_inventory"][0]
    assert host["row_id"] == "python"
    assert host["category"] == "host-bootstrap-inventory"
    assert host["probe_binary_resolution"].startswith("PATH lookup")
    located = Path(host["resolved_probe_binary"]).resolve() if host["resolved_probe_binary"] else None
    expected = located in {Path(p).resolve() for p in host["governed_interpreter_paths"]}
    assert host["is_governed_runtime"] is expected
    assert bool(host["conflicting_sources"]) is expected


@pytest.mark.live
def test_the_pre_existing_report_shape_is_unchanged(tmp_path):
    """Additive means additive: every key an earlier consumer read is still there."""
    from Gepetto.Epoptis.dependency_reporting.manifest import load_manifest
    from Gepetto.Epoptis.dependency_reporting.report import MODULE_DIR, generate_report

    from .fingerprint import REPO_ROOT

    report = generate_report(repo_root=REPO_ROOT, cache_dir=tmp_path / "cache")

    assert set(report) == {"run", "observations", "coverage", "runtime_context"}
    assert {
        "bl", "ap", "generated_at", "manifest_path", "repo_root_token", "host", "python", "status",
        "row_count", "observation_status_counts", "manager_failed_rows", "world_checks",
        "direct_declaration_counts",
    } <= set(report["run"])
    assert set(report["coverage"]) == {
        "covered_surfaces", "explicitly_deferred", "unresolved_discoveries", "discovery_errors",
        "conflicting_sources",
    }

    manifest = load_manifest(MODULE_DIR / "dependency_manifest.yaml")
    assert [o["id"] for o in report["observations"]] == [r["id"] for r in manifest.rows]
    assert report["run"]["row_count"] == len(manifest.rows)


@pytest.mark.live
def test_the_governed_runtimes_are_asked_not_the_host(tmp_path):
    """The reason the split exists, proven on this host.

    Both interpreters report the same Python version here. If they also bundled
    the same SQLite this test would prove nothing, so it asserts the mechanism —
    the reading's origin is the governed interpreter's own standard library, not
    the host's — rather than asserting a difference that may not hold forever.
    """
    from Gepetto.Epoptis.dependency_reporting.report import generate_report

    from .fingerprint import REPO_ROOT

    report = generate_report(repo_root=REPO_ROOT, cache_dir=tmp_path / "cache")
    context = report["runtime_context"]
    prefixes = {
        r["world_id"]: Path(r["base_prefix"]) for r in context["governed_runtimes"] if r["base_prefix"]
    }
    sqlite = [c for c in context["embedded_capabilities"] if c["capability_id"] == "sqlite"][0]

    for reading in sqlite["runtime_observations"]:
        origin = Path(reading["module_origin"])
        assert prefixes[reading["world_id"]] in origin.parents
