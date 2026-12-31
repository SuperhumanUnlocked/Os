"""Private EC child for the Assessment CLI. Intake and post-commit hooks stay in EC."""

import json
from contextlib import nullcontext
from pathlib import Path

from os_organism.EC.device_agents.app.core.profile_inventory import (
    _canonical,
    _directory,
    _regular,
    _sha,
)
from os_organism.EC.device_agents.deploy import _handoff as device
from os_organism.EC.device_agents.deploy import _trial, single_flight
from os_organism.EC.device_agents.deploy._handoff import require
from os_organism.EC.profiles import reconcile

from .cli import DEFAULT_DB_REGISTRY, _instance_to_dict, _write_tooling
from .intake import IDENTITY_COLUMNS, container_name_refusals, plan_intake, plan_update
from .launch_schema import INTAKE_WRITABLE_COLUMNS, profile_revision
from .store import RegistryStore, is_state_root_registry


def candidate(store, job):
    request = job["request"]
    profile = request["runtime_profile_id"]
    existing = store.get_instance(profile)
    stamp = job["stamp"]
    if existing is None:
        plan = plan_intake(request, created_via="assessment", now=stamp)
        patch = {}
        action = "CREATE"
    else:
        require(existing.client_id == request["client_id"])
        plan = plan_update(existing, request, now=stamp)
        require(plan.ok)
        patch = {k: getattr(plan.candidate, k) for k in INTAKE_WRITABLE_COLUMNS - set(IDENTITY_COLUMNS)
                 if getattr(plan.candidate, k) != getattr(existing, k)}
        if "cli_flags" in patch and existing.cli_flags and patch["cli_flags"]:
            if json.loads(existing.cli_flags) == json.loads(patch["cli_flags"]):
                del patch["cli_flags"]
        action = "UPDATE" if patch else "UNCHANGED"
    row = plan.candidate
    require(plan.ok and job["action"] == action and profile_revision(row) == job["revision"]
            and not container_name_refusals(row, store.list_instances()))
    rows = [r for r in reconcile._client_rows(store, row.client_id) if r.runtime_profile_id != profile]
    require(not any(r.model_display_name == row.model_display_name and r.runtime == row.runtime for r in rows))
    rows.append(existing if action == "UNCHANGED" else row)
    rows.sort(key=lambda r: r.runtime_profile_id)
    return rows, row, patch, existing


def run(store, governance, job, auth):
    apply = job["confirm"] is not None
    rows, row, patch, existing = candidate(store, job)
    tooling = _write_tooling(store, governance_db=governance)
    tooling._validate_client_fk(row.client_id)
    plan = device.prepare(auth, rows, job["evidence"])
    raw = device.package(rows, plan)
    saved = device.receipt(auth, rows)
    state = device.observe(auth, plan, raw)
    plan["machine"] = state["machine"]
    if saved:
        require(saved["plan"] == plan)
    action = job["action"]
    trace = None
    if action == "UNCHANGED" and saved and saved["trace"]:
        prior = saved["trace"]
        if prior["ruling"] == job["ruling"] and prior["stamp"] == existing.last_updated:
            trace = prior
    preview = dict(state=state, expected=plan["order"]["expected"], authority=plan["authority"],
                   action=action, trace=trace, receipt=bool(saved))
    proof = dict(plan=plan, state=state, saved=saved, request=job["request"], ruling=job["ruling"],
                 evidence=job["evidence"], action=action, existing=_instance_to_dict(existing) if existing else None)
    preview["confirmation"] = _sha(_canonical(proof))
    if not apply:
        return preview
    require(state["covered"] and preview["confirmation"] == job["confirm"])
    if action == "UNCHANGED" and saved and state["approved"] and state["synced"]:
        return preview
    if not state["synced"] and saved:
        require(saved["predecessor"] == state["info"]["profile_bundle_id"])
    if action != "UNCHANGED":
        require(existing is None or existing.last_updated != job["stamp"])
        trace = dict(action=action, stamp=job["stamp"], ruling=job["ruling"])
    record = dict(plan=plan, predecessor=state["info"]["profile_bundle_id"], trace=trace)
    auth.check()
    if record != saved:
        device.remember(auth, rows, record)
    if not state["approved"]:
        state = device.observe(auth, plan, raw, "approve", state)
        require(state["approved"])
    # No write can cross this point with a different binding, release, row set or decision.
    require(device.observe(auth, plan, raw) == state and device.receipt(auth, rows) == record)
    tooling._validate_client_fk(row.client_id)
    auth.check()
    require(reconcile.load_bindings_or_empty().get(row.client_id) == auth.machine)
    token = device.confirmed.set((plan, state))
    try:
        sync = None
        if action == "CREATE":
            sync = tooling.add_instance(row).sync
        elif action == "UPDATE":
            result = tooling.update_instance(row.runtime_profile_id, last_updated=job["stamp"], **patch)
            require(result.committed)
            sync = result.sync
        if sync is None:
            sync = reconcile.reconcile_all(store=store, bindings=reconcile.load_bindings_or_empty(),
                                           clients={row.client_id})
    finally:
        device.confirmed.reset(token)
    actual = store.get_instance(row.runtime_profile_id)
    require(profile_revision(actual) == job["revision"] and actual.client_id == row.client_id)
    preview.update(trace=trace, committed=action != "UNCHANGED", sync=sync.status.value, receipt=True)
    preview["state"] = dict(state, synced=False)
    if sync.ok:
        try:
            final = device.observe(auth, plan, raw)
            require(final["approved"] and final["synced"])
            preview["state"] = final
        except Exception:
            preview["sync"] = "READBACK_REQUIRED"
    return preview


def intake(db, governance, path):
    db, governance = str(db), str(governance)
    job = json.loads(_regular(Path(path), 32 << 20))
    apply = job["confirm"] is not None
    require(not reconcile.production_refusal())
    require(set(job["paths"]) == {"assessment", "registry", "governance"})
    for name, source in job["paths"].items():
        actual = Path(source)
        require(actual == DEFAULT_DB_REGISTRY[name].db_path and actual.resolve(strict=True) == actual
                and actual.stat().st_nlink == 1)
        _directory(actual.parent)
        for suffix in ("-wal", "-shm", "-journal"):
            side = Path(source + suffix)
            if side.exists():
                require(side.resolve(strict=True) == side and side.stat().st_nlink == 1)
    require(is_state_root_registry(job["paths"]["registry"]))
    if apply:
        require(db == job["paths"]["registry"] and governance == job["paths"]["governance"])
    else:
        require(not is_state_root_registry(db) and Path(governance) != DEFAULT_DB_REGISTRY["governance"].db_path)
    auth = _trial._authority()
    with single_flight.single_flight(auth.machine) if apply else nullcontext():
        with RegistryStore(db) as store:
            if apply:
                store.connection.execute("BEGIN IMMEDIATE")
            result = run(store, Path(governance), job, auth)
    print(json.dumps(result))
    return 0
