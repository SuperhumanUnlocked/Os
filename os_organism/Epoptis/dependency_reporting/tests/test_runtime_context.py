"""What the runtime-context block has to keep being true.

The tests are grouped by the claim they defend rather than by module, because
each claim is the reason a piece of this design exists:

* a capability is observed only where the repository proves it is used, and the
  probe is not merely ignored but never run;
* the floor is read from the repository — from the one canonical definition where
  a capability names one, otherwise from the consuming code that enforces it;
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

import os
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from os_organism.Epoptis.dependency_reporting import capabilities as caps
from os_organism.Epoptis.dependency_reporting import runtimes as rt
from os_organism.Epoptis.dependency_reporting.adapters import (
    STATUS_OK,
    STATUS_SOURCE_UNAVAILABLE,
)

pytestmark = pytest.mark.os_organism_proof("persistence.managed_database_lifecycle.wiring")

# The shipped entry, used where the registry's own content is what is under test.
SQLITE_REGISTERED = caps.REGISTRY[0]

# The same capability with its canonical floor source removed — the shape every
# scan fixture below needs. Those tests build a synthetic repository in tmp_path
# and prove the CONSUMING-CODE mechanism, which is still how a capability with no
# single canonical definition gets its floor. Deriving this by `replace` rather
# than hand-building one keeps them testing the real entry's probe and import
# patterns; only the floor SOURCE differs.
SQLITE = replace(SQLITE_REGISTERED, floor_source=None)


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
# a named canonical definition is the floor, and it fails loudly
# --------------------------------------------------------------------------


CANONICAL = caps.CanonicalFloor(path="lib/_db.py", symbol="SQLITE_MIN_VERSION")
SQLITE_CANONICAL = replace(SQLITE, floor_source=CANONICAL)

# --------------------------------------------------------------------------
# conformity is a verdict, not advice
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "observed,floor,expected",
    [
        ("3.35.0", "3.35.0", "conforms"),
        ("3.34.9", "3.35.0", "violates"),
        pytest.param(None, "3.35.0", "unknown", marks=pytest.mark.tier_b),
        pytest.param("not-a-version", "3.35.0", "unknown", marks=pytest.mark.tier_b),
    ],
)
def test_conformity_verdicts(observed, floor, expected):
    assert caps.conformity(observed, floor)[0] == expected


# --------------------------------------------------------------------------
# governed runtimes and their provenance
# --------------------------------------------------------------------------


def _world_row(root: Path, world_id: str = "w", rel: str = "") -> dict:
    location = "%OS_ORGANISM_OS_ROOT%" + (f"/{rel}" if rel else "")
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


# --------------------------------------------------------------------------
# host inventory is checked, not labelled
# --------------------------------------------------------------------------


# The live counterparts of these tests -- the ones that generate a real report
# against this host -- live in `../live_tests/test_live_smoke.py`, which is
# wholly live and is named nowhere in the evidence catalog. Splitting them out is
# not tidiness: a module that mixes the two can only be a catalog member at node
# granularity, and BL-138 AP-X-3-FIX (F138-11) removed the last such module by
# moving every `live` node in this package into that sibling directory. This
# directory is now offline end to end, which is what lets the Family claim it
# whole -- and nothing it holds can be silently dropped by `-m "not live"`.


# --------------------------------------------------------------------------
# S14 -- where the host row's probe binary actually is
# --------------------------------------------------------------------------

WINDOWS_ONLY = pytest.mark.skipif(
    os.name != "nt", reason="PATHEXT resolution of an extension-less name is Windows"
)


def _inventory(bin_declaration, *, governed=(), version="3.14.7"):
    """One host-inventory row, restated the way `observe_host_inventory` does."""
    rows = ({"id": "python", "version_check": {"bin": bin_declaration}},)
    observations = [{"id": "python", "installed_version": version}]
    governed_rows = [{"interpreter_path": str(p)} for p in governed]
    out = rt.observe_host_inventory(rows, observations, governed_rows, {})
    return out[0] if out else None


@pytest.mark.os_organism_proof("epoptis.real_observation_contract.oracle.declared_interpreter")
class TestHostInventoryResolvesItsProbeBinary:
    """The block says where the row's interpreter came from, and how it knows.

    Its whole value is the honesty of one sentence: whether the version in the
    host row is a fact about this machine or a fact about whichever interpreter
    led PATH in the launching environment. That distinction is computed here,
    from a real `shutil.which`, and nothing asserted it.
    """

    def test_a_binary_that_cannot_be_located_claims_nothing(self, tmp_path):
        row = _inventory(str(tmp_path / "no-such-interpreter.exe"))
        assert row["resolved_probe_binary"] is None
        assert row["is_governed_runtime"] is False
        assert row["conflicting_sources"] == []

@pytest.mark.os_organism_proof("epoptis.real_observation_contract.non_vacuity.declared_interpreter")
class TestHostInventoryLive:
    """Resolution against the real filesystem and the real PATH.

    The class above would pass against a `shutil.which` that answered from a
    dictionary. These two cannot: one resolves a path the operating system has
    to agree exists, the other finds a file through PATHEXT that `CreateProcess`
    alone would not.
    """

    def test_a_governed_interpreter_is_recognised_through_the_real_filesystem(
        self, tmp_path
    ):
        governed = _inventory(sys.executable, governed=[sys.executable])
        assert governed["is_governed_runtime"] is True
        assert governed["conflicting_sources"], (
            "a host row pointing at a governed interpreter must say so"
        )
        assert "governed environment interpreter" in governed["conflicting_sources"][0]

        # Same row, a governed set it is not in: the check has to be able to say
        # no, or saying yes above proves nothing.
        elsewhere = _inventory(sys.executable, governed=[tmp_path / "other" / "python.exe"])
        assert elsewhere["is_governed_runtime"] is False
        assert elsewhere["conflicting_sources"] == []


# --- rule tables ------------------------------------------------------------


def _rule_a_literal_tuple_floor_is_read_directly(tmp_path):
    _write(tmp_path, "a/s.py", "import sqlite3\nassert sqlite3.sqlite_version_info >= (3, 24)\n")
    evidence = caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"]
    assert evidence.declared_floor == "3.24.0"


def _rule_a_moved_constant_fails_loudly_and_never_reports_no_floor(tmp_path):
    """MUST-2, and the whole reason the fourth status exists.

    The previous mechanism answered a moved constant with "this repository
    declares no floor" — wrong in the direction that reads as reassuring, and it
    survived a release. A named source that cannot be resolved must accuse the
    extractor, not exonerate the repository.
    """
    _write(tmp_path, "lib/_db.py", "import sqlite3\n\nRENAMED_FLOOR = (3, 35, 0)\n")
    evidence = caps.scan_evidence(tmp_path, (SQLITE_CANONICAL,))["sqlite"]
    assert evidence.floor_status == caps.FLOOR_SOURCE_UNREADABLE
    assert evidence.floor_status != caps.FLOOR_ABSENT
    assert evidence.declared_floor is None
    assert "SQLITE_MIN_VERSION" in evidence.floor_provenance["detail"]


def _rule_a_consumer_floor_cannot_override_the_canonical_one(tmp_path):
    """One definition means one answer.

    A call site declaring something stricter does not raise the floor here: the
    repository decided where the floor lives, so a second number in a consumer is
    a defect to notice elsewhere, not an input to average in.
    """
    _write(tmp_path, "lib/_db.py", "import sqlite3\n\nSQLITE_MIN_VERSION = (3, 35, 0)\n")
    _write(tmp_path, "b/s.py", "import sqlite3\nassert sqlite3.sqlite_version_info >= (3, 45, 0)\n")
    evidence = caps.scan_evidence(tmp_path, (SQLITE_CANONICAL,))["sqlite"]
    assert evidence.declared_floor == "3.35.0"


def _rule_the_strictest_floor_binds(tmp_path):
    """Two consumers, two floors: the system is bound by the higher one."""
    _write(tmp_path, "a/s.py", "import sqlite3\nassert sqlite3.sqlite_version_info >= (3, 24, 0)\n")
    _write(tmp_path, "b/s.py", "import sqlite3\nassert sqlite3.sqlite_version_info >= (3, 35, 0)\n")
    assert caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"].declared_floor == "3.35.0"


def _rule_version_dependent_usage_without_a_readable_floor_is_not_reported_as_no_floor(tmp_path):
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


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_a_literal_tuple_floor_is_read_directly,
    _rule_a_moved_constant_fails_loudly_and_never_reports_no_floor,
    _rule_a_consumer_floor_cannot_override_the_canonical_one,
    _rule_the_strictest_floor_binds,
    _rule_version_dependent_usage_without_a_readable_floor_is_not_reported_as_no_floor,
], ids=[
    'a_literal_tuple_floor_is_read_directly',
    'a_moved_constant_fails_loudly_and_never_reports_no_floor',
    'a_consumer_floor_cannot_override_the_canonical_one',
    'the_strictest_floor_binds',
    'version_dependent_usage_without_a_readable_floor_is_not_reported_as_no_floor',
])
def test_floor_rules(rule, run_rule):
    run_rule(rule)


# --- the observed layout decides where the Reporter and the floor live ------


def _layout_files(root: Path, *packages: str) -> None:
    """Per package: the floor's definition, a consumer and the Reporter's own copy."""
    for package in packages:
        _write(root, f"{package}/persistence/_db.py", "import sqlite3\n\nSQLITE_MIN_VERSION = (3, 35, 0)\n")
        _write(root, f"{package}/M2/store.py", "import sqlite3\n")
        _write(root, f"{package}/Epoptis/dependency_reporting/probe.py", "import sqlite3\n")


def test_a_v1_tree_has_its_reporter_excluded_and_its_floor_read_below_its_package(tmp_path):
    """The registered entry on a v1 tree (layout ``Gepetto``): nothing is read below this code's package."""
    _layout_files(tmp_path, "Gepetto")
    evidence = caps.scan_evidence(tmp_path, (SQLITE_REGISTERED,), "Gepetto")["sqlite"]
    assert evidence.consumer_files == ["Gepetto/M2/store.py", "Gepetto/persistence/_db.py"]
    assert evidence.floor_status == caps.FLOOR_DECLARED
    assert evidence.declared_floor == "3.35.0"
    assert evidence.floor_provenance["path"] == "Gepetto/persistence/_db.py"


def test_an_unvalidated_tree_guesses_no_package_for_the_reporter_or_the_floor(tmp_path):
    """No layout validates: both Reporter copies are excluded by their place, and
    the floor stays unresolved although this code's package name would hold one."""
    _layout_files(tmp_path, "Gepetto", "os_organism")
    evidence = caps.scan_evidence(tmp_path, (SQLITE_REGISTERED,), None)["sqlite"]
    assert evidence.consumer_files == [
        "Gepetto/M2/store.py", "Gepetto/persistence/_db.py", "os_organism/M2/store.py", "os_organism/persistence/_db.py",
    ]
    assert evidence.floor_status == caps.FLOOR_SOURCE_UNREADABLE
    assert evidence.declared_floor is None
    assert "no validated layout" in evidence.floor_provenance["detail"]


def _rule_an_import_edge_admits_the_capability_and_is_quoted(tmp_path):
    _write(tmp_path, "app/store.py", "import os\nimport sqlite3\n\n\ndef go():\n    return sqlite3\n")
    evidence = caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"]

    assert evidence.status == caps.EVIDENCE_POSITIVE
    assert evidence.consumer_files == ["app/store.py"]
    site = evidence.consumer_sites[0]
    assert site.line == 2
    assert site.snippet == "import sqlite3"


def _rule_a_file_that_only_mentions_the_name_is_not_a_consumer(tmp_path):
    """`_search_terms` counts mentions; this scan counts import edges."""
    _write(tmp_path, "docs/notes.py", "# we should think about sqlite3 one day\nNAME = 'sqlite3'\n")
    assert caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"].status == caps.EVIDENCE_NONE


def _rule_no_consumer_means_no_probe_at_all(tmp_path):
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


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_an_import_edge_admits_the_capability_and_is_quoted,
    _rule_a_file_that_only_mentions_the_name_is_not_a_consumer,
    _rule_no_consumer_means_no_probe_at_all,
], ids=[
    'an_import_edge_admits_the_capability_and_is_quoted',
    'a_file_that_only_mentions_the_name_is_not_a_consumer',
    'no_consumer_means_no_probe_at_all',
])
def test_consumer_rules(rule, run_rule):
    run_rule(rule)


def test_excluded_directories_and_the_reporter_are_not_consumers(tmp_path):
    """The evidence count in ``latest.json`` covers the system, not caches, vendored trees or this tool."""
    _write(tmp_path, "app/store.py", "import sqlite3\n")
    _write(tmp_path, ".venv/Lib/site-packages/vendored.py", "import sqlite3\n")
    _write(tmp_path, "node_modules/pkg/build.py", "import sqlite3\n")
    _write(tmp_path, "os_organism/var/scratch.py", "import sqlite3\n")
    _write(tmp_path, "os_organism/Epoptis/dependency_reporting/probe.py", "import sqlite3\n")

    evidence = caps.scan_evidence(tmp_path, (SQLITE,))["sqlite"]

    assert evidence.consumer_files == ["app/store.py"]
    assert evidence.to_dict()["consumer_count"] == 1


def _rule_a_world_without_an_interpreter_is_unknown_with_a_reason_not_borrowed(tmp_path):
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


def _rule_an_unreadable_interpreter_answer_is_typed_not_guessed(monkeypatch):
    monkeypatch.setattr(caps, "run_argv", lambda argv, timeout=0, envelope=None: (True, "not json at all", 0))
    reading = caps.read_capability("py", SQLITE)
    assert reading.version is None
    assert reading.observation_status == "parse-failed"
    assert "no capability line" in reading.error


def _rule_an_unspawnable_interpreter_is_source_unavailable(monkeypatch):
    monkeypatch.setattr(caps, "run_argv", lambda argv, timeout=0, envelope=None: (False, "binary not found: py", -1))
    reading = caps.read_capability("py", SQLITE)
    assert reading.observation_status == STATUS_SOURCE_UNAVAILABLE
    assert reading.version is None


def _rule_the_runtime_version_comes_from_the_interpreter_not_from_the_pin(tmp_path):
    """A pin is a declaration. Reading it back as the observation is the AP-4c defect."""
    _world_tree(tmp_path)
    roots = {"%OS_ORGANISM_OS_ROOT%": str(tmp_path)}
    observed = rt.observe_governed_runtimes(
        (_world_row(tmp_path),),
        roots,
        tmp_path,
        lambda p: ({"version": "3.13.2", "implementation": "cpython"}, STATUS_OK, None),
    )
    assert observed[0]["interpreter_version"] == "3.13.2"
    pin = [p for p in observed[0]["declared_provenance"] if p["key"] == "file-contents"][0]
    assert pin["value"] == "3.14.7"


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_a_world_without_an_interpreter_is_unknown_with_a_reason_not_borrowed,
    _rule_an_unreadable_interpreter_answer_is_typed_not_guessed,
    _rule_an_unspawnable_interpreter_is_source_unavailable,
    _rule_the_runtime_version_comes_from_the_interpreter_not_from_the_pin,
], ids=[
    'a_world_without_an_interpreter_is_unknown_with_a_reason_not_borrowed',
    'an_unreadable_interpreter_answer_is_typed_not_guessed',
    'an_unspawnable_interpreter_is_source_unavailable',
    'the_runtime_version_comes_from_the_interpreter_not_from_the_pin',
])
def test_runtime_observation_rules(rule, run_rule):
    run_rule(rule)


def _rule_a_host_row_is_categorised_and_carries_no_second_probe(tmp_path):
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


def _rule_a_host_row_that_is_actually_a_governed_interpreter_is_contradicted(tmp_path):
    """The label is not trusted: it is verified against the governed set."""
    interpreter = _write(tmp_path, "world/.venv/Scripts/python.exe", "")
    rows = ({"id": "python", "version_check": {"bin": str(interpreter)}},)
    observations = [{"id": "python", "installed_version": "3.14.7"}]
    governed = [{"world_id": "root", "interpreter_path": str(interpreter)}]

    entries = rt.observe_host_inventory(rows, observations, governed, {}, ("python",))
    assert entries[0]["is_governed_runtime"] is True
    assert "not host truth on this run" in entries[0]["conflicting_sources"][0]


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_a_host_row_is_categorised_and_carries_no_second_probe,
    _rule_a_host_row_that_is_actually_a_governed_interpreter_is_contradicted,
], ids=[
    'a_host_row_is_categorised_and_carries_no_second_probe',
    'a_host_row_that_is_actually_a_governed_interpreter_is_contradicted',
])
def test_host_row_rules(rule, run_rule):
    run_rule(rule)
