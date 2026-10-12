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
"""
from __future__ import annotations

import hashlib
import importlib.metadata as importlib_metadata
import json
import platform
import sqlite3
import subprocess
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from .contracts import ContractError, canonical_json

SNAPSHOT_SCHEMA = "assessment-instrument-snapshot-v1"
_PACKAGE_ROOT = Path(__file__).resolve().parent
# provenance_snapshot.py -> assessment -> E3 -> Gepetto -> repository root.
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
    datasets = []
    for entry in catalog_portfolio_entries():
        spec = entry.task.inputs["catalog_spec"]
        datasets.append({
            "task_name": spec["task_name"],
            "task_version": spec["task_version"],
            "inspect_evals_version": spec["inspect_evals_version"],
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
