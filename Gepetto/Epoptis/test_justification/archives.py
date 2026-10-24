"""Gate runs and plans, read as plain JSON from the run archive the lane controller leaves.

The archive belongs to development tooling, not to the product, so this module
recognises its shape and nothing more: a record or plan it cannot read exactly
is counted as unrecognised and its facts become UNKNOWN with that reason. It
never imports the tooling and never infers a value the files do not state.

Recognised shapes:

* record `run-*.json`: `schema_version` 1, `operation_kind`, `timestamps.created`;
  an `integrate` record names `integrate.plan.path` and `integrate.payload_root`.
* plan: `requested_gate`, `batches[]` each with `provider`, `members[].member_id`
  (`<provider prefix>:<selector>`) and `deselected_selectors`.
* timing sidecar `*.timing.json` beside the plan: schema
  `gepetto-gate-timing-sidecar-v2` with `started_utc`, `wall_us`, `members[]`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

SIDECAR_SCHEMA = "gepetto-gate-timing-sidecar-v2"
# The one provider that runs the whole root world rather than its members.
WHOLE_ROOT_PROVIDER = "full_pytest"


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return None


def selector_covers(selector: str, module: str) -> bool:
    path = selector.partition("::")[0].rstrip("/")
    return module == path or module.startswith(path + "/")


@dataclass
class Plan:
    run_id: str
    created: str
    phase: str
    gate: str
    source_head: str | None
    selectors: list[str]
    deselected: list[str]
    whole_root: bool

    def selects(self, module: str, world: str) -> bool:
        if any(selector_covers(s, module) and "::" not in s for s in self.deselected):
            return False
        if self.whole_root and world == "root":
            return True
        return any(selector_covers(s, module) for s in self.selectors)


@dataclass
class Timing:
    run_id: str
    created: str
    source_head: str | None
    span_seconds: float
    batches: list[dict]
    module_seconds: dict[str, float]
    # An aborted run times fewer batches than it planned; its span is not a T3's.
    planned_batches: int = 0


@dataclass
class Archive:
    path: Path
    records: int = 0
    unrecognised: list[str] = field(default_factory=list)
    plans: list[Plan] = field(default_factory=list)
    unreadable_plans: list[str] = field(default_factory=list)
    timing: Timing | None = None
    timing_unknown: str | None = None
    unknown: str | None = None


def _plan(record: dict, raw) -> Plan | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("batches"), list) or not isinstance(raw.get("requested_gate"), str):
        return None
    selectors, deselected, whole = [], [], False
    for batch in raw["batches"]:
        if not isinstance(batch, dict) or not isinstance(batch.get("provider"), str) or not isinstance(batch.get("members"), list):
            return None
        whole = whole or batch["provider"] == WHOLE_ROOT_PROVIDER
        for member in batch["members"]:
            member_id = member.get("member_id") if isinstance(member, dict) else None
            if not isinstance(member_id, str) or ":" not in member_id:
                return None
            selectors.append(member_id.partition(":")[2])
        dropped = batch.get("deselected_selectors", [])
        if not isinstance(dropped, list) or not all(isinstance(s, str) for s in dropped):
            return None
        deselected.extend(dropped)
    return Plan(record["run_id"], record["timestamps"]["created"], record.get("phase", ""), raw["requested_gate"],
                record.get("state_hashes", {}).get("target_tip"), selectors, deselected, whole)


def _timing(record: dict, payload: Path, planned: int) -> tuple[Timing | None, str | None]:
    sidecars = sorted(payload.glob("*.timing.json")) if payload.is_dir() else []
    if not sidecars:
        return None, f"no timing sidecar under {payload}"
    batches, modules = [], {}
    starts, ends = [], []
    for path in sidecars:
        data = _load(path)
        if not isinstance(data, dict) or data.get("schema") != SIDECAR_SCHEMA:
            return None, f"{path.name}: not {SIDECAR_SCHEMA}"
        try:
            start = datetime.fromisoformat(data["started_utc"]).timestamp()
            wall = data["wall_us"] / 1e6
            for member in data.get("members", []):
                selector = member["member_id"].partition(":")[2]
                # Only a member that names a whole module file times that module;
                # a directory or a node inside a file cannot be split per module.
                if "::" not in selector and selector.endswith((".py", ".js", ".cjs", ".mjs")):
                    modules[selector] = modules.get(selector, 0.0) + member["seconds_us"] / 1e6
        except (KeyError, TypeError, ValueError) as error:
            return None, f"{path.name}: unreadable field {error}"
        starts.append(start)
        ends.append(start + wall)
        batches.append({"provider": data.get("provider"), "wall_seconds": round(wall, 3), "workers": data.get("workers")})
    return Timing(record["run_id"], record["timestamps"]["created"], record.get("state_hashes", {}).get("target_tip"),
                  round(max(ends) - min(starts), 3), batches,
                  {k: round(v, 3) for k, v in modules.items()}, planned), None


def read_archive(path: Path) -> Archive:
    archive = Archive(path)
    if not path.is_dir():
        archive.unknown = f"run archive absent: {path}"
        return archive
    integrations = []
    for entry in sorted(path.glob("run-*.json")):
        record = _load(entry)
        archive.records += 1
        try:
            if record["schema_version"] != 1 or not isinstance(record["operation_kind"], str):
                raise ValueError
            created = record["timestamps"]["created"]
            if not isinstance(created, str) or not isinstance(record["run_id"], str):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            archive.unrecognised.append(entry.name)
            continue
        if record["operation_kind"] == "integrate":
            integrations.append(record)
    integrations.sort(key=lambda r: r["timestamps"]["created"], reverse=True)
    for record in integrations:
        try:
            plan_path = Path(record["integrate"]["plan"]["path"])
            payload = Path(record["integrate"]["payload_root"])
        except (KeyError, TypeError):
            archive.unreadable_plans.append(f"{record['run_id']}: no plan reference")
            continue
        raw = _load(plan_path)
        plan = _plan(record, raw)
        if plan is None:
            archive.unreadable_plans.append(f"{record['run_id']}: plan absent or unrecognised at {plan_path}")
            continue
        archive.plans.append(plan)
        if archive.timing is None and archive.timing_unknown is None:
            archive.timing, archive.timing_unknown = _timing(record, payload, len(raw["batches"]))
    if archive.timing is None and archive.timing_unknown is None:
        archive.timing_unknown = "no integrate record with a readable plan"
    return archive
