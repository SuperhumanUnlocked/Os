"""Local, deterministic provenance snapshot bound to every recorded run.

The snapshot holds the facts this process can read on this host, without the
network:
- the assessment world's declared and locked dependencies and installed engine
  versions;
- the repository revision;
- the frozen method, inventory and task identities;
- the dataset pins those tasks carry;
- the assessment host itself.

The same host state gives the same payload, so the snapshot carries no
timestamps and no paths, and its identity is a content address.

The served Subject's runtime, container, driver, kernel and checkpoint sampling
defaults live on the device or at the checkpoint's pinned revision, not here. They enter only as facts a caller observed and names a source for
(Method-v2: `subject_probe`, at run start).
Anything not supplied is recorded as explicitly UNKNOWN. It is never inferred,
neither from the Subject's declaration nor from this host, which is a different
machine.

A run also binds the conditions it was started under (`RUN_CONDITIONS`, BL-158
F158-13): the runner mode and the caller-owned readiness and calibration
evidence. They have no store column, and the snapshot is the run-start record
that `qualification_identity` already binds. A snapshot taken without them
(any non-run caller, and every run before BL-158) has no `run_conditions` key.
A CALIBRATION block run (BL-158 AP-2, WO-2-A) adds `stages_selected` and
`stages_skipped` (`method_v2_selection.SELECTION_CONDITIONS`); a run of every
stage states neither, so its snapshot is what it was before. Since BL-158 WO-2-C
a run also states `cost_probe: {warm_up}` (`COST_PROBE_CONDITIONS`, F158-42):
its Cost Probe followed one discarded warm-up request. A CALIBRATION item selection
(BL-158 WO-4-B) adds `tasks_selected` and `tasks_skipped` beside its stage pair
(`TASK_CONDITIONS`), and calibration overrides add `overrides`, the checked allowlist
values verbatim (`OVERRIDE_CONDITIONS`).

A run also binds the QUALIFICATION oracle's interpreter (`oracle_runtime`,
BL-158 WO-1-D2, F158-08): what one local probe at run start found -- the
interpreter, its Python and its Inspect version -- in the Subject facts'
shapes. Snapshots without a run (and runs before WO-1-D2) have no
`oracle_runtime` key.

The repository revision of a materialized release is its `release.json`
commit, never git: a release root has no worktree, so its
`worktree` fact is UNKNOWN rather than an inferred "clean".

**Productive source origin.** `require_release_source` is the
check every productive Assessment entry passes before its first write: the
executing code is the active release, every loaded package module lies inside
it, and the environment conforms to the release's own assessment lock. Its
release, marker and lock readings are deliberately local -- this package may
not import the persistence layer for them -- and the persistence `state_root`
stays the only authority on what a release or a productive state root IS;
`tests/test_assessment_db.py` pins both readings to it.
"""
from __future__ import annotations

import hashlib
import importlib.metadata as importlib_metadata
import json
import os
import platform
import re
import sqlite3
import subprocess
import sys
import sysconfig
import tomllib
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Iterable, Mapping

from .contracts import ContractError, canonical_json

SNAPSHOT_SCHEMA = "assessment-instrument-snapshot-v1"
_PACKAGE_ROOT = Path(__file__).resolve().parent
# provenance_snapshot.py -> assessment -> E3 -> os_organism -> repository root.
_REPOSITORY_ROOT = _PACKAGE_ROOT.parents[2]
_ENGINE_PACKAGES = ("inspect-ai", "inspect-evals")
#: The Subject-side facts a run can bind. Closed: an unnamed fact is refused
#: rather than stored, so the snapshot shape only changes through this list.
SUBJECT_FACTS = ("checkpoint_sampling_defaults", "container_image_id", "driver_version", "kernel",
                 "runtime_version")
#: The run-start conditions a run binds. Closed and all required when given.
RUN_CONDITIONS = ("calibration_completed", "calibration_evidence", "frozen_confirmation",
                  "readiness_evidence", "runner_mode")
#: How the run measured its Cost Probe (BL-158 WO-2-C, F158-42): `{"warm_up": bool}`.
#: Optional, so every run before it reads as it was; never plan identity.
COST_PROBE_CONDITIONS = ("cost_probe",)
_GIT_TIMEOUT_SECONDS = 10


def observed(value: Any, *, source: str) -> dict[str, Any]:
    if not isinstance(source, str) or not source.strip():
        raise ContractError("an observed fact must name its source")
    json.loads(canonical_json(value))
    return {"status": "OBSERVED", "value": value, "source": source}


def unknown(reason: str) -> dict[str, Any]:
    return {"status": "UNKNOWN", "reason": reason}


@dataclass(frozen=True, slots=True)
class InstrumentSnapshot:
    """A provenance payload and its content identity, stored once per identity."""

    payload: Mapping[str, Any]
    snapshot_id: str

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "InstrumentSnapshot":
        if not isinstance(payload, Mapping) or payload.get("schema") != SNAPSHOT_SCHEMA:
            raise ContractError(f"snapshot payload must declare schema {SNAPSHOT_SCHEMA}")
        data = canonical_json(payload)
        digest = hashlib.sha256(SNAPSHOT_SCHEMA.encode("ascii") + b"\0" + data).hexdigest()
        return cls(MappingProxyType(json.loads(data)), f"sha256:{digest}")

    def payload_json(self) -> str:
        return canonical_json(self.payload).decode("utf-8")


def _file_digest(path: Path) -> dict[str, Any]:
    """sha256 of the file with line endings normalized, so a CRLF checkout of
    the same committed bytes is the same fact."""
    try:
        data = path.read_bytes()
    except OSError as error:
        return unknown(f"unreadable: {type(error).__name__}")
    digest = hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()
    return observed(f"sha256:{digest}", source=f"file:{path.name}")


def _package_version(name: str) -> dict[str, Any]:
    try:
        return observed(importlib_metadata.version(name), source="importlib.metadata")
    except importlib_metadata.PackageNotFoundError:
        return unknown("not installed in this world")


def _git(repository_root: Path, *args: str) -> str | None:
    # `--no-optional-locks`: `status` must not refresh (write) the index.
    try:
        completed = subprocess.run(
            ("git", "--no-optional-locks", "-C", str(repository_root), *args),
            capture_output=True, text=True, timeout=_GIT_TIMEOUT_SECONDS, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout if completed.returncode == 0 else None


def _repository(repository_root: Path) -> dict[str, Any]:
    if _manifest_present(repository_root):
        # OD8: a release names its commit in its manifest; git is never asked
        # (it would walk up to whatever repository encloses the release).
        manifest, problem = _release_manifest(repository_root)
        if problem is None and _inside_vcs_tree(repository_root):
            problem = "a release manifest inside a VCS tree is ambiguous"
        if problem is not None:
            return {"revision": unknown(f"release manifest: {problem}"),
                    "worktree": unknown(f"release manifest: {problem}")}
        return {"revision": observed(manifest["commit"], source="release.json commit"),
                "worktree": unknown("materialized release: no worktree")}
    head = _git(repository_root, "rev-parse", "--verify", "HEAD")
    if head is None:
        return {"revision": unknown("no git revision readable"),
                "worktree": unknown("no git revision readable")}
    changes = _git(repository_root, "status", "--porcelain", "--untracked-files=no")
    return {
        "revision": observed(head.strip(), source="git rev-parse HEAD"),
        "worktree": (
            unknown("git status unreadable") if changes is None
            else observed("dirty" if changes.strip() else "clean", source="git status --untracked-files=no")
        ),
    }


def _method_facts() -> dict[str, Any]:
    from .inventory import catalog_portfolio_entries, v2_task_inventory
    from .method_v2 import plan_identity

    inventory = v2_task_inventory()
    # The installed catalog, observed (BL-180 D3): no spec carries a package version.
    installed = importlib_metadata.version("inspect-evals")
    datasets = []
    for entry in catalog_portfolio_entries():
        spec = entry.task.inputs["catalog_spec"]
        datasets.append({
            "task_name": spec["task_name"],
            "task_version": spec["task_version"],
            "inspect_evals_version": installed,
            "upstream_dataset_revision": spec["upstream_dataset_revision"],
            "materialized_dataset_digest": spec["materialized_dataset_digest"],
        })
    return {
        "method_plan_identity": plan_identity(),
        "inventory": {"version": inventory.version, "identity": inventory.inventory_identity},
        "task_identities": sorted(entry.task.task_identity for entry in inventory.entries),
        "datasets": sorted(datasets, key=lambda item: item["task_name"]),
    }


def _subject_facts(supplied: Mapping[str, Any] | None) -> dict[str, Any]:
    """Each supplied fact is one of three shapes:

    - `{value, source}`: observed;
    - `{value, source, declared}`: observed, with the Subject's own declaration
      recorded beside it. `equal_to_declared` is exact equality only, no
      interpretation;
    - `{reason}`: explicitly UNKNOWN, with why.

    An omitted fact is UNKNOWN as "not observed for this run".
    """
    supplied = {} if supplied is None else dict(supplied)
    unnamed = sorted(set(supplied) - set(SUBJECT_FACTS))
    if unnamed:
        raise ContractError(f"unknown Subject facts {unnamed}; the closed set is {list(SUBJECT_FACTS)}")
    facts = {}
    for name in SUBJECT_FACTS:
        fact = supplied.get(name)
        keys = set(fact) if isinstance(fact, Mapping) else None
        if fact is None:
            facts[name] = unknown("not observed for this run")
        elif keys == {"reason"} and isinstance(fact["reason"], str) and fact["reason"].strip():
            facts[name] = unknown(fact["reason"])
        elif keys in ({"value", "source"}, {"value", "source", "declared"}):
            facts[name] = observed(fact["value"], source=fact["source"])
            if "declared" in fact:
                json.loads(canonical_json(fact["declared"]))
                facts[name] |= {"declared": fact["declared"],
                                "equal_to_declared": fact["value"] == fact["declared"]}
        else:
            raise ContractError(
                f"Subject fact {name} must be {{value, source[, declared]}} or {{reason}}")
    return facts


def _references(value: Any, *, field: str, required: bool) -> list[str]:
    if not isinstance(value, (list, tuple)) or any(not isinstance(ref, str) or not ref.strip() for ref in value):
        raise ContractError(f"run condition {field} must be a list of non-empty references")
    if required and not value:
        raise ContractError(f"run condition {field} must not be empty")
    return list(value)


def run_conditions(supplied: Mapping[str, Any]) -> dict[str, Any]:
    """The closed, checked `run_conditions` section of a run's snapshot."""
    from .method_v2 import RunnerMode
    from .method_v2_selection import (
        OVERRIDE_CONDITIONS,
        SELECTION_CONDITIONS,
        TASK_CONDITIONS,
        check_overrides,
        check_selection,
        check_task_selection,
    )

    optional = set(supplied) - set(RUN_CONDITIONS) if isinstance(supplied, Mapping) else set()
    if not isinstance(supplied, Mapping) or not set(RUN_CONDITIONS) <= set(supplied) or optional - {
            *SELECTION_CONDITIONS, *TASK_CONDITIONS, *OVERRIDE_CONDITIONS, *COST_PROBE_CONDITIONS} or any(
            optional & set(pair) not in (set(), set(pair)) for pair in (SELECTION_CONDITIONS, TASK_CONDITIONS)):
        raise ContractError(f"run conditions must be exactly {list(RUN_CONDITIONS)}, optionally with "
                            f"{list(SELECTION_CONDITIONS)}, {list(TASK_CONDITIONS)}, {list(OVERRIDE_CONDITIONS)} "
                            f"and {list(COST_PROBE_CONDITIONS)}")
    if supplied["runner_mode"] not in {mode.value for mode in RunnerMode}:
        raise ContractError(f"unknown runner mode {supplied['runner_mode']!r}")
    for flag in ("frozen_confirmation", "calibration_completed"):
        if type(supplied[flag]) is not bool:
            raise ContractError(f"run condition {flag} must be a boolean")
    return {
        "calibration_completed": supplied["calibration_completed"],
        "calibration_evidence": _references(supplied["calibration_evidence"], field="calibration_evidence",
                                            required=False),
        "frozen_confirmation": supplied["frozen_confirmation"],
        "readiness_evidence": _references(supplied["readiness_evidence"], field="readiness_evidence",
                                          required=True),
        "runner_mode": str(supplied["runner_mode"]),
    } | (check_selection(supplied, runner_mode=supplied["runner_mode"])
         if "stages_selected" in supplied else {}) | (
        # BL-158 WO-4-B (DP28): the item selection and the calibration overrides, CALIBRATION only.
        check_task_selection(supplied, runner_mode=supplied["runner_mode"])
        if "tasks_selected" in supplied else {}) | (
        {"overrides": check_overrides(supplied["overrides"], runner_mode=supplied["runner_mode"])}
        if "overrides" in supplied else {}) | (
        {"cost_probe": _cost_probe(supplied["cost_probe"])} if "cost_probe" in supplied else {})



#: BL-158 WO-4-B (DP28): the marker of a run with calibration overrides. Such a run is never
#: qualification, role or handoff truth; ledger and handoff show or refuse it.
CALIBRATION_OVERRIDE = "CALIBRATION_OVERRIDE"


def run_markers(conditions: Mapping[str, Any] | None) -> list[str]:
    """The run's typed markers, derived from its run conditions: `CALIBRATION_OVERRIDE` or none."""
    return [CALIBRATION_OVERRIDE] if isinstance(conditions, Mapping) and conditions.get("overrides") else []


def _cost_probe(value: Any) -> dict[str, bool]:
    if not isinstance(value, Mapping) or set(value) != {"warm_up"} or type(value["warm_up"]) is not bool:
        raise ContractError("run condition cost_probe must be exactly {warm_up: bool}")
    return {"warm_up": value["warm_up"]}


def oracle_runtime_fact(supplied: Mapping[str, Any]) -> dict[str, Any]:
    """The `oracle_runtime` fact: `{value, source, declared}` observed, or `{reason}` UNKNOWN.

    `value` is `{interpreter, python_version, inspect_ai_version}`;
    `equal_to_declared` compares the probed interpreter with the configured path.
    Either shape may carry `sandbox_image_digest` (BL-158 WO-1-F3a-1): the
    sandbox image the oracle's daemon holds, `{value: {image_id, repo_digests},
    source, declared}` or `{reason}`; `equal_to_declared` is whether the pinned
    image is among its repo digests.
    """
    keys = set(supplied) if isinstance(supplied, Mapping) else None
    image = None
    if keys is not None and "sandbox_image_digest" in keys:
        image = _sandbox_image_fact(supplied["sandbox_image_digest"])
        keys = keys - {"sandbox_image_digest"}
    extra = {} if image is None else {"sandbox_image_digest": image}
    if keys == {"reason"} and isinstance(supplied["reason"], str) and supplied["reason"].strip():
        return unknown(supplied["reason"]) | extra
    value = supplied.get("value") if keys == {"value", "source", "declared"} else None
    if not isinstance(value, Mapping) or set(value) != {"interpreter", "python_version", "inspect_ai_version"}:
        raise ContractError("oracle_runtime must be {value: {interpreter, python_version, inspect_ai_version}, "
                            "source, declared} or {reason}")
    fact = observed(dict(value), source=supplied["source"])
    return fact | {"declared": supplied["declared"],
                   "equal_to_declared": value["interpreter"] == supplied["declared"]} | extra


def _sandbox_image_fact(supplied: Any) -> dict[str, Any]:
    keys = set(supplied) if isinstance(supplied, Mapping) else None
    if keys == {"reason"} and isinstance(supplied["reason"], str) and supplied["reason"].strip():
        return unknown(supplied["reason"])
    value = supplied.get("value") if keys == {"value", "source", "declared"} else None
    if (not isinstance(value, Mapping) or set(value) != {"image_id", "repo_digests"}
            or not isinstance(value["repo_digests"], list) or not isinstance(supplied["declared"], str)):
        raise ContractError("oracle_runtime.sandbox_image_digest must be {value: {image_id, repo_digests}, "
                            "source, declared} or {reason}")
    fact = observed({"image_id": value["image_id"], "repo_digests": list(value["repo_digests"])},
                    source=supplied["source"])
    return fact | {"declared": supplied["declared"],
                   "equal_to_declared": supplied["declared"] in value["repo_digests"]}


def capture_instrument_snapshot(
    *,
    observed_subject_facts: Mapping[str, Any] | None = None,
    repository_root: Path = _REPOSITORY_ROOT,
    conditions: Mapping[str, Any] | None = None,
    oracle_runtime: Mapping[str, Any] | None = None,
) -> InstrumentSnapshot:
    """Read the local provenance facts. No network, no timestamps, no writes.

    `observed_subject_facts` maps names from `SUBJECT_FACTS` to the shapes of
    `_subject_facts`, as the caller observed them for the run (see
    `subject_probe.probe_subject_facts`). Observing them is the caller's network
    step; this function reads none. `conditions` are the run's `RUN_CONDITIONS`;
    without them the payload has no `run_conditions` section.
    """
    payload = {
        "schema": SNAPSHOT_SCHEMA,
        "assessment_world": {
            "pyproject": _file_digest(_PACKAGE_ROOT / "pyproject.toml"),
            "uv_lock": _file_digest(_PACKAGE_ROOT / "uv.lock"),
            "packages": {name: _package_version(name) for name in _ENGINE_PACKAGES},
        },
        "repository": _repository(Path(repository_root)),
        "method": _method_facts(),
        "assessment_host": {
            "python": observed(platform.python_version(), source="platform"),
            "sqlite": observed(sqlite3.sqlite_version, source="sqlite3"),
            "system": observed(platform.system(), source="platform"),
            "kernel": observed(platform.release(), source="platform"),
            "machine": observed(platform.machine(), source="platform"),
        },
        "subject": _subject_facts(observed_subject_facts),
    }
    if conditions is not None:
        payload["run_conditions"] = run_conditions(conditions)
    if oracle_runtime is not None:
        payload["oracle_runtime"] = oracle_runtime_fact(oracle_runtime)
    return InstrumentSnapshot.from_payload(payload)


# ==========================================================================
# Productive source origin
# ==========================================================================

#: The release manifest beside a release's code, read locally with the rules of
#: `persistence.release_manifest` (BL-205: v1 with layout `Gepetto`, v2 with a
#: `package` from the layout table, the v2 package confirmed by the release's
#: file listing). A local copy, not an import: this package may not import the
#: persistence layer, and the cross-domain import baseline is pinned. The copy
#: accepts exactly what `state_root.release_identity` accepts (pinned in
#: `tests/test_assessment_db.py`); change both together.
RELEASE_MANIFEST_NAME = "release.json"
_RELEASE_LISTING_NAME = "release.files.sha256"
_RELEASE_LAYOUTS = MappingProxyType({"Gepetto": "GEPETTO_", "os_organism": "OS_ORGANISM_"})
_RELEASE_V1_KEYS = frozenset({
    "schema_version", "tag", "commit", "source_digest", "tree_digest", "lock_digest", "python",
    "uv_version", "materializer_version", "caddy", "venv_digest", "rehearsal", "materialized_at",
})
_RELEASE_SCHEMA_KEYS = MappingProxyType({1: _RELEASE_V1_KEYS, 2: _RELEASE_V1_KEYS | {"package"}})
_RELEASE_TEXT_KEYS = ("tag", "commit", "python", "uv_version", "materializer_version")
_RELEASE_DIGEST_KEYS = ("source_digest", "tree_digest", "lock_digest", "venv_digest")
_SHA256 = re.compile(r"sha256:[0-9a-f]{64}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
#: A ProdRoot runs the release its `current` junction names (D1).
_CURRENT_LINK_NAME = "current"
#: The operator's classification of a productive state root; presence alone
#: counts, so an unreadable or malformed marker still marks (fail closed).
PRODUCTIVE_MARKER_NAME = "gepetto-productive-state-root.json"
#: The assessment world inside a release root: its lock binds, its pin names the Python.
_RELEASE_WORLD = Path("os_organism", "E3", "assessment")
#: The top-level package whose modules must all come from the release.
_PACKAGE = __name__.split(".")[0]
#: Exit status of a bound child whose package would not run from its release.
UNBOUND_CHILD_EXIT = 97


class SourceRefusal(StrEnum):
    """Why a productive entry refused before its first write (typed, on stderr)."""

    NOT_A_RELEASE = "NOT_A_RELEASE"
    INVALID_RELEASE = "INVALID_RELEASE"
    INACTIVE_RELEASE = "INACTIVE_RELEASE"
    TARGET_IN_RELEASE = "TARGET_IN_RELEASE"
    UNSAFE_INTERPRETER = "UNSAFE_INTERPRETER"
    FOREIGN_MODULE = "FOREIGN_MODULE"
    LOCK_UNREADABLE = "LOCK_UNREADABLE"
    LOCK_MISMATCH = "LOCK_MISMATCH"
    INSTALLED_DRIFT = "INSTALLED_DRIFT"
    UNBOUND_CHILD = "UNBOUND_CHILD"


class SourceOriginError(RuntimeError):
    """A productive entry cannot prove it runs the target release. Nothing was written."""

    def __init__(self, kind: SourceRefusal, detail: str) -> None:
        self.kind = kind
        self.detail = detail
        super().__init__(f"{kind.value}: {detail}")


@dataclass(frozen=True, slots=True)
class ReleaseSource:
    """The proven release a productive entry runs: its resolved root and identity."""

    root: Path
    tag: str
    commit: str


def _manifest_present(root: Path) -> bool:
    try:
        os.lstat(Path(root) / RELEASE_MANIFEST_NAME)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True  # something is there that cannot be inspected: not a checkout
    return True


def _manifest_problem(data: Any) -> str | None:
    """The first way `data` is not an accepted manifest (the rules of
    `persistence.release_manifest.manifest_problem`), or `None`."""
    if not isinstance(data, dict):
        return "not a JSON object"
    if "schema_version" not in data:
        return "missing keys ['schema_version']"
    version = data["schema_version"]
    if type(version) is not int or version not in _RELEASE_SCHEMA_KEYS:
        return f"schema_version {version!r}, expected one of {sorted(_RELEASE_SCHEMA_KEYS)}"
    expected = _RELEASE_SCHEMA_KEYS[version]
    missing, extra = sorted(expected - data.keys()), sorted(data.keys() - expected)
    if missing or extra:
        parts = ([f"missing keys {missing}"] if missing else []) + ([f"unknown keys {extra}"] if extra else [])
        return f"schema_version {version}: " + "; ".join(parts)
    for key in _RELEASE_TEXT_KEYS:
        if not isinstance(data[key], str) or not data[key].strip():
            return f"{key} must be a non-empty string, got {data[key]!r}"
    if not _COMMIT.fullmatch(data["commit"]):
        return f"commit must be 40 lowercase hex (the full commit sha), got {data['commit']!r}"
    for key in _RELEASE_DIGEST_KEYS:
        if not isinstance(data[key], str) or not _SHA256.fullmatch(data[key]):
            return f"{key} must match sha256:<64 lowercase hex>, got {data[key]!r}"
    if type(data["rehearsal"]) is not bool:
        return f"rehearsal must be a boolean, got {data['rehearsal']!r}"
    caddy = data["caddy"]
    if not isinstance(caddy, dict) or set(caddy) != {"version", "sha256"}:
        return f"caddy must be an object with exactly ['sha256', 'version'], got {caddy!r}"
    if not isinstance(caddy["version"], str) or not caddy["version"].strip():
        return f"caddy.version must be a non-empty string, got {caddy['version']!r}"
    if not isinstance(caddy["sha256"], str) or not _HEX64.fullmatch(caddy["sha256"]):
        return f"caddy.sha256 must be 64 lowercase hex, got {caddy['sha256']!r}"
    stamp = data["materialized_at"]
    if not isinstance(stamp, str) or not stamp.strip():
        return f"materialized_at must be an ISO-8601 string, got {stamp!r}"
    try:
        datetime.fromisoformat(stamp)
    except ValueError:
        return f"materialized_at {stamp!r} is not ISO-8601"
    if version >= 2 and (not isinstance(data["package"], str) or data["package"] not in _RELEASE_LAYOUTS):
        return f"package {data['package']!r} is not a known layout, expected one of {sorted(_RELEASE_LAYOUTS)}"
    return None


def _layout_listing_problem(root: Path, package: str) -> str | None:
    """`None` when `root`'s file listing lists `<package>/__init__.py`
    (`persistence.release_manifest.layout_listing_problem`)."""
    entry = f"{package}/__init__.py"
    try:
        lines = (Path(root) / _RELEASE_LISTING_NAME).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        return f"package {package!r}: {_RELEASE_LISTING_NAME} unreadable ({type(error).__name__})"
    if entry not in {line.split("  ", 1)[1] for line in lines if "  " in line}:
        return f"package {package!r}: {entry} is not listed in {_RELEASE_LISTING_NAME}"
    return None


def _release_manifest(root: Path) -> tuple[dict[str, Any] | None, str | None]:
    """`(manifest, None)` for an accepted manifest beside `root`, else `(None, problem)`.

    A v2 manifest must also be confirmed by the release's own file listing."""
    try:
        data = json.loads((Path(root) / RELEASE_MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return None, f"unreadable ({type(error).__name__})"
    problem = _manifest_problem(data)
    if problem is None and data["schema_version"] != 1:
        problem = _layout_listing_problem(root, data["package"])
    return (None, problem) if problem is not None else (data, None)


def _inside_vcs_tree(root: Path) -> bool:
    return any((directory / ".git").exists() for directory in (root, *root.parents))


def _is_active_release(root: Path) -> bool:
    """`<root>/../../current` resolves to `root` (already resolved); fail closed."""
    try:
        current = (root.parent.parent / _CURRENT_LINK_NAME).resolve(strict=True)
    except (OSError, RuntimeError):
        return False
    return current == root


def _within(path: str | Path, root: Path) -> bool:
    try:
        return Path(os.path.abspath(path)).resolve().is_relative_to(root)
    except (OSError, RuntimeError):
        return False


def under_productive_marker(path: str | Path) -> bool:
    """Is `path` (a store file or a directory; it need not exist) on a marked productive state root?

    The walk covers `path` itself and its ancestors, on the canonical,
    junction-resolved spelling and on the absolute one. A path that cannot be
    resolved, or a marker entry that cannot be inspected, counts as marked.
    """
    given = Path(os.path.abspath(path))
    try:
        canonical = given.resolve()
    except (OSError, RuntimeError):
        return True
    for spelling in (canonical, given):
        for directory in (spelling, *spelling.parents):
            try:
                os.lstat(directory / PRODUCTIVE_MARKER_NAME)
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError:
                pass  # an entry that cannot be inspected marks too
            return True
    return False


def _module_locations(module: Any) -> list[str]:
    origin = getattr(module, "__file__", None)
    return ([origin] if origin else []) + [str(entry) for entry in (getattr(module, "__path__", None) or ())]


def foreign_modules(root: str | Path, modules: Mapping[str, Any] | None = None) -> list[str]:
    """`name: location` of every loaded package module (and package path entry) outside `root`.

    A package's path entries count too: every later import of a submodule
    resolves through them, so they decide where code loaded after the check
    comes from. A module with no location at all is foreign (fail closed).
    """
    root = Path(root).resolve()
    foreign = []
    for name, module in sorted((sys.modules if modules is None else modules).items()):
        if module is None or (name != _PACKAGE and not name.startswith(_PACKAGE + ".")):
            continue
        locations = _module_locations(module)
        outside = [location for location in locations if not _within(location, root)]
        if not locations or outside:
            foreign.append(f"{name}: {outside[0] if outside else 'no file location'}")
    return foreign


def _normalized_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


#: The one marker form this lock uses: `<variable> ==|!= '<literal>'` terms
#: joined by `and` / `or`. Any other form is refused, never guessed.
_MARKER_TERM = re.compile(r"\s*([a-z_]+)\s*(==|!=)\s*'([^']*)'\s*")


def marker_environment() -> dict[str, str]:
    """The string-valued PEP 508 marker variables of this interpreter."""
    return {
        "implementation_name": sys.implementation.name,
        "os_name": os.name,
        "platform_machine": platform.machine(),
        "platform_python_implementation": platform.python_implementation(),
        "platform_system": platform.system(),
        "sys_platform": sys.platform,
    }


def _marker_holds(marker: str, environment: Mapping[str, str]) -> bool:
    def term(text: str) -> bool:
        match = _MARKER_TERM.fullmatch(text)
        if match is None or match.group(1) not in environment:
            raise SourceOriginError(SourceRefusal.LOCK_UNREADABLE, f"unsupported lock marker {marker!r}")
        name, operator, value = match.groups()
        return (environment[name] == value) == (operator == "==")

    # Every term is evaluated (lists, not generators): an unsupported term must refuse
    # even where a short circuit would never reach it.
    return any([all([term(part) for part in clause.split(" and ")]) for clause in marker.split(" or ")])


def lock_projection(lock_text: str, *, groups: Iterable[str] = ("dev",),
                    environment: Mapping[str, str] | None = None) -> dict[str, str]:
    """What `uv sync --locked` installs from this lock on this interpreter: `{name: version}`.

    Walks the locked resolution from the virtual project root through its
    dependencies, the named dependency groups and the requested extras,
    applying each edge's marker. Refuses (LOCK_UNREADABLE) anything it cannot
    read exactly: no TOML, no single root, an edge naming several locked
    packages, a marker outside `_MARKER_TERM`, two versions of one package.
    """
    environment = marker_environment() if environment is None else environment
    try:
        lock = tomllib.loads(lock_text)
        entries = lock["package"]
        packages: dict[str, list[Mapping[str, Any]]] = {}
        for entry in entries:
            packages.setdefault(entry["name"], []).append(entry)
        roots = [entry for entry in entries if entry.get("source") == {"virtual": "."}]
        if len(roots) != 1:
            raise ValueError(f"{len(roots)} virtual project roots")
        pending: list[tuple[Mapping[str, Any], tuple[str, ...]]] = []

        def follow(dependencies) -> None:
            for dependency in dependencies or ():
                if "marker" in dependency and not _marker_holds(dependency["marker"], environment):
                    continue
                candidates = [entry for entry in packages.get(dependency["name"], ())
                              if all(entry.get(key) == dependency[key] for key in ("version", "source")
                                     if key in dependency)]
                if len(candidates) != 1:
                    raise ValueError(f"{dependency['name']!r} names {len(candidates)} locked packages")
                pending.append((candidates[0], tuple(dependency.get("extra", ()))))

        follow(roots[0].get("dependencies"))
        locked_groups = roots[0].get("dev-dependencies", {})
        for group in groups:
            if group not in locked_groups:
                raise ValueError(f"dependency group {group!r} is not locked")
            follow(locked_groups[group])
        expected: dict[str, str] = {}
        seen: set[tuple[str, str, tuple[str, ...]]] = set()
        while pending:
            entry, extras = pending.pop()
            key = (entry["name"], entry["version"], extras)
            if key in seen:
                continue
            seen.add(key)
            name = _normalized_name(entry["name"])
            if expected.get(name, entry["version"]) != entry["version"]:
                raise ValueError(f"{name} locked at {expected[name]} and {entry['version']}")
            expected[name] = entry["version"]
            follow(entry.get("dependencies"))
            for extra in extras:
                follow(entry.get("optional-dependencies", {}).get(extra))
    except SourceOriginError:
        raise
    except (tomllib.TOMLDecodeError, KeyError, TypeError, AttributeError, ValueError) as error:
        raise SourceOriginError(SourceRefusal.LOCK_UNREADABLE, f"lock not readable exactly: {error}") from error
    return expected


def installed_distributions(prefix: str | Path) -> dict[str, str]:
    """`{name: version}` of the distributions installed in the environment at `prefix`.

    Read from the environment's own `*.dist-info` metadata: no installer, no
    sync, nothing that could reconcile the environment while measuring it. A
    name installed twice is recorded as both versions, so it can never match.
    """
    paths = sysconfig.get_paths(vars={"base": str(prefix), "platbase": str(prefix)})
    found: dict[str, str] = {}
    for distribution in importlib_metadata.distributions(path=sorted({paths["purelib"], paths["platlib"]})):
        name = distribution.metadata["Name"]
        if not name:
            continue
        key = _normalized_name(name)
        found[key] = distribution.version if key not in found else f"{found[key]} and {distribution.version}"
    return found


def _default_groups(pyproject: Path) -> tuple[str, ...]:
    """The dependency groups `uv sync` installs by default: `tool.uv.default-groups`, else `dev`."""
    try:
        document = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise SourceOriginError(SourceRefusal.LOCK_UNREADABLE, f"{pyproject} unreadable: {error}") from error
    declared = tuple(document.get("dependency-groups", {}))
    default = document.get("tool", {}).get("uv", {}).get("default-groups", ["dev"])
    return declared if default == "all" else tuple(group for group in default if group in declared)


def _lock_bytes(path: Path, *, kind: SourceRefusal) -> bytes:
    try:
        return path.read_bytes().replace(b"\r\n", b"\n")
    except OSError as error:
        raise SourceOriginError(kind, f"{path} unreadable ({type(error).__name__})") from error


def require_release_source(
    targets: Iterable[str | Path | None],
    *,
    code_root: str | Path = _REPOSITORY_ROOT,
    modules: Mapping[str, Any] | None = None,
    prefix: str | Path | None = None,
) -> ReleaseSource | None:
    """Prove a productive entry runs the target release, before its first write.

    `targets` are every path the entry may open or write. None of them on a
    productive state root (`under_productive_marker`) -> `None`: a development
    run, unchanged. Otherwise, in this order, each failure a `SourceOriginError`:

    1. `code_root` (default: the code running this) carries a valid,
       non-rehearsal manifest (v1, or v2 confirmed by its file listing), has no
       `.git` at or above it, and is the
       active release (`<root>/../../current` resolves to it);
    2. no target lies inside that release;
    3. the interpreter writes no bytecode (`PYTHONDONTWRITEBYTECODE=1`), runs
       the release's own assessment venv (`<root>/os_organism/E3/assessment/.venv`,
       compared resolved) and that is a virtual environment;
    4. every loaded package module lies inside the release (`foreign_modules`);
    5. the release's assessment `uv.lock` is readable;
    6. the Python matches the release's `.python-version`;
    7. the installed distributions equal the lock's runtime projection for
       this interpreter (`lock_projection` with no dependency group: the
       release venv is synced `--no-dev`), vs `installed_distributions`.

    `code_root`, `modules` and `prefix` are test seams; production passes
    nothing. Reads only; never syncs or installs.
    """
    targets = [Path(target) for target in targets if target is not None]
    if not any(under_productive_marker(target) for target in targets):
        return None
    root = Path(code_root).resolve()
    if not _manifest_present(root):
        raise SourceOriginError(SourceRefusal.NOT_A_RELEASE,
                                f"{root} carries no {RELEASE_MANIFEST_NAME}: only the active release writes a "
                                "productive state root")
    manifest, problem = _release_manifest(root)
    if problem is None and manifest["rehearsal"]:
        problem = "a rehearsal release"
    if problem is None and _inside_vcs_tree(root):
        problem = "a .git entry at or above the release root"
    if problem is not None:
        raise SourceOriginError(SourceRefusal.INVALID_RELEASE, f"{root}: {problem}")
    if not _is_active_release(root):
        raise SourceOriginError(SourceRefusal.INACTIVE_RELEASE,
                                f"{root} is not the release {root.parent.parent / _CURRENT_LINK_NAME} names")
    inside = [str(target) for target in targets if _within(target, root)]
    if inside:
        raise SourceOriginError(SourceRefusal.TARGET_IN_RELEASE, f"never written inside the release: {inside}")
    environment = Path(sys.prefix if prefix is None else prefix)
    if not sys.dont_write_bytecode:
        raise SourceOriginError(SourceRefusal.UNSAFE_INTERPRETER,
                                "bytecode writes are on: set PYTHONDONTWRITEBYTECODE=1")
    # By location, not by content: a venv elsewhere with the same lock and the
    # same installed set is still not the release's, and nothing pins it.
    world = root / _RELEASE_WORLD
    own_venv, running_venv = (world / ".venv").resolve(), environment.resolve()
    if running_venv != own_venv:
        raise SourceOriginError(SourceRefusal.UNSAFE_INTERPRETER,
                                f"the interpreter runs {running_venv}, not the release's own venv {own_venv}")
    if not (environment / "pyvenv.cfg").is_file():
        raise SourceOriginError(SourceRefusal.UNSAFE_INTERPRETER, f"{environment} is not a virtual environment")
    foreign = foreign_modules(root, modules)
    if foreign:
        raise SourceOriginError(SourceRefusal.FOREIGN_MODULE,
                                f"{len(foreign)} loaded module(s) outside {root}: {foreign[:5]}")
    binding = _lock_bytes(world / "uv.lock", kind=SourceRefusal.LOCK_UNREADABLE)
    try:
        pin = (world / ".python-version").read_text(encoding="utf-8").strip()
    except OSError as error:
        raise SourceOriginError(SourceRefusal.LOCK_UNREADABLE,
                                f"{world / '.python-version'} unreadable ({type(error).__name__})") from error
    running = platform.python_version()
    if not pin or running.split(".")[:len(pin.split("."))] != pin.split("."):
        raise SourceOriginError(SourceRefusal.UNSAFE_INTERPRETER,
                                f"Python {running} does not match the release pin {pin!r}")
    expected = lock_projection(binding.decode("utf-8"), groups=())
    installed = installed_distributions(environment)
    drift = [f"{name}: locked {expected.get(name, '-')}, installed {installed.get(name, '-')}"
             for name in sorted(set(expected) | set(installed)) if expected.get(name) != installed.get(name)]
    if drift:
        raise SourceOriginError(SourceRefusal.INSTALLED_DRIFT,
                                f"{len(drift)} distribution(s) differ from the release lock: {drift[:5]}")
    return ReleaseSource(root=root, tag=manifest["tag"], commit=manifest["commit"])


#: The bound child. `-I` ignores every PYTHON* variable, the user
#: site and the working directory, so the import path is the release root
#: (argv[1]) followed by the interpreter's own environment; `-B` writes no
#: bytecode; `-X utf8` replaces the ignored PYTHONIOENCODING. The child
#: refuses before the target module runs if the package would come from
#: anywhere else; everything it imports later resolves through that package.
_BOUND_CHILD = "\n".join((
    "import importlib, pathlib, runpy, sys",
    "root = pathlib.Path(sys.argv.pop(1)).resolve()",
    "module = sys.argv.pop(1)",
    "sys.path.insert(0, str(root))",
    "try:",
    "    package = importlib.import_module(module.split('.')[0])",
    "    origins = [pathlib.Path(package.__file__), *map(pathlib.Path, package.__path__)]",
    "    bound = all(origin.resolve().is_relative_to(root) for origin in origins)",
    "    seen = origins",
    "except Exception as error:",
    "    bound, seen = False, error",
    "if not bound:",
    "    sys.stderr.write(f'UNBOUND_CHILD: {module} would not run from {root} ({seen})\\n')",
    f"    raise SystemExit({UNBOUND_CHILD_EXIT})",
    "runpy.run_module(module, run_name='__main__', alter_sys=True)",
))


def bound_child_argv(python: str, root: str | Path, module: str, *arguments: str) -> list[str]:
    """`python -m module arguments...`, bound to the release at `root` (run it from a neutral cwd)."""
    return [python, "-I", "-B", "-X", "utf8", "-c", _BOUND_CHILD, str(root), module, *arguments]


def unbound_child(returncode: int, stderr: str | None) -> SourceOriginError | None:
    """The typed refusal a bound child reported, or None."""
    if returncode == UNBOUND_CHILD_EXIT and (stderr or "").startswith("UNBOUND_CHILD:"):
        return SourceOriginError(SourceRefusal.UNBOUND_CHILD, stderr.strip())
    return None
