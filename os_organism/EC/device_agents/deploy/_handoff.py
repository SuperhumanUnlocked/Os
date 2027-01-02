"""Private EC handoff. Retain exact generation inputs for verify-only reconciliation."""

import asyncio
import base64
import json
import os
import shlex
import tempfile
import zlib
from contextvars import ContextVar
from dataclasses import asdict
from pathlib import Path

from os_organism.EC.registry.generator import generate_client_release
from os_organism.EC.registry.launch_schema import (
    composition_for_row,
    load_launch_json,
    profile_revision,
)
from os_organism.persistence.state_root import generation_id

from ..app.core import _productive, resolver
from ..app.core.installed_assets import _settings
from ..app.core.profile_inventory import _canonical, _directory, _regular, _sha
from . import _trial, _trial_prepare, _trial_ssh, build
from .manifests import content_id

# A synchronous post-commit hook cannot silently fall back to another bundle.
confirmed = ContextVar("confirmed_handoff", default=None)


def require(condition):
    if not condition:
        raise PermissionError("changed or unverified productive target")


def identity(auth):
    return dict(_trial._identity(auth), machine_binding=asdict(auth.machine), generation=generation_id())


def revisions(rows):
    return {row.runtime_profile_id: profile_revision(row) for row in rows}


def prepare(auth, rows, evidence):
    """Regenerate the original isolated launch before building the whole client."""
    item = evidence["approval"]
    profile = item["profile"]
    (row,) = [r for r in rows if composition_for_row(r)]
    require(row.runtime_profile_id == profile and row.worker_capable)
    require(item["target"] == auth.machine.name and row.client_id == auth.machine.client_id
            and item["client_id"] == row.client_id and auth.machine.device_id == item["device_id"] == evidence["device_id"]
            and row.device == item["device"] and row.runtime == item["runtime"]
            and row.container_image == item["image"] and item["revision"] == profile_revision(row)
            and item["upstream"] == [row.model_id, row.model_revision]
            and item["budget"] == row.kv_cache_budget_default and type(item["budget"]) in (float, int))
    flags = load_launch_json(row.cli_flags)
    assets, manifests = _trial_prepare._assets(item, flags)
    launch, files, data, _ = _trial_prepare._generate(row, manifests)
    require(launch == item["expected_launch"] == evidence["expected_launch"])
    configuration = files[data["entry"]["spec"]]
    spec = _productive.load_trial_spec(configuration)
    _, effective = resolver._trial_default(profile, spec)
    settings = _settings(tuple(assets["upstream"]), row.container_image, configuration,
                         flags["composition"], assets["container"])
    assets["qualified_launch"] = content_id([("launch", settings)])
    with tempfile.TemporaryDirectory() as tmp:
        release = generate_client_release(rows, Path(tmp), client_id=row.client_id, productive_composition=True,
                                          asset_manifests=manifests, dry_run=True)
    require(release.ok and set(release.generated_profiles) == set(revisions(rows)))
    request = dict(namespace="productive", profile_id=profile, profile_revision=profile_revision(row),
                   profile_bundle_id=release.profile_bundle_id, effective=effective)
    expected = dict(request=request, expected_profiles=revisions(rows), target=auth.target, image=row.container_image,
                    served=_productive.served_name(spec), local_image=evidence["local_image"])
    machine = auth.machine
    report = {k: getattr(machine, k) for k in ("device_id", "client_id", "device_name", "agent_id")}
    order = dict(expected=expected, assets=assets, identity=report, payload=auth.release,
                 account=machine.ssh_user, group=machine.service_group)
    return dict(authority=identity(auth), order=order)


def package(rows, plan):
    order = plan["order"]
    expected = order["expected"]
    require(revisions(rows) == expected["expected_profiles"])
    manifests = tuple(item["manifest"] for item in order["assets"]["inputs"].values())
    client = expected["target"]["client_id"]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        release = generate_client_release(rows, root, client_id=client, productive_composition=True,
                                          asset_manifests=manifests)
        require(release.ok and release.profile_bundle_id == expected["request"]["profile_bundle_id"]
                and set(release.generated_profiles) == set(expected["expected_profiles"]))
        return build.build_profiles_bundle(root, client, root / "handoff.tar.gz").read_bytes()


def channel(machine):
    # Same fixed account, known-hosts policy and isolated installed interpreter as Trial.
    from ._window_device import standalone

    source = standalone(Path(__file__).parent).decode()
    source = source.split('if __name__ == "__main__":')[0] + """
from app.core import _handoff
_handoff.serve(sys.modules[__name__])
"""
    encoded = base64.b64encode(zlib.compress(source.encode(), 9))
    argv = _trial_ssh._argv(machine)
    argv[-1] = argv[-1].split(" -c ")[0] + " -c " + shlex.quote(
        _trial_ssh._BRIDGE + f"import base64,zlib;exec(zlib.decompress(base64.b64decode({encoded!r})))")
    return _trial_ssh._transport(argv)


async def exchange(auth, plan, raw, action, prior):
    require(action in ("inspect", "approve", "sync") and identity(auth) == plan["authority"])
    auth.check()
    require(not auth.unresolved())
    async with channel(auth.machine) as stream:
        await stream.send(_canonical(plan["order"]), raw)
        before = json.loads(await stream.receive())
        auth.check()
        if prior is not None:
            require(before == prior)
        if "machine" in plan:
            require(before["machine"] == plan["machine"])
        if action == "sync":
            require(before["approved"] and not before["synced"])
        if action == "approve":
            require(before["covered"] and not before["approved"])
        await stream.send(_canonical(action))
        after = before if action == "inspect" else json.loads(await stream.receive(timeout=150))
    auth.check()
    require(after["machine"] == before["machine"] and after["invocation"] == before["invocation"])
    if action == "approve":
        require(after["info"] == before["info"] and after["trial"] == before["trial"] and after["approved"])
    return after


def observe(auth, plan, raw, action="inspect", prior=None):
    # Every new channel first reads back under the same Device-wide exclusion.
    # Transport loss never causes a second mutation on this invocation.
    return asyncio.run(exchange(auth, plan, raw, action, prior))


def receipt_path(auth, rows):
    _directory(auth.locks)

    # deploy-locks is shared across Host generations. Never inherit an
    # equal collection's receipt (or trace) from another release.
    key = _sha(_canonical([generation_id(), auth.machine.client_id, auth.release, revisions(rows)]))
    return auth.locks / ("handoff-" + key + ".json")


def receipt(auth, rows):
    path = receipt_path(auth, rows)
    if not os.path.lexists(path):
        return None
    data = _regular(path, 32 << 20)
    checksum, body = data.split(b"\n", 1)
    require(checksum.decode() == _sha(body))
    record = json.loads(body)
    require(record["plan"]["authority"] == identity(auth))
    return record


def remember(auth, rows, record):
    path = receipt_path(auth, rows)
    body = _canonical(record)
    require(len(body) + 65 <= 32 << 20)
    with tempfile.NamedTemporaryFile(dir=auth.locks, delete=False) as handle:
        tmp = Path(handle.name)
        handle.write(_sha(body).encode() + b"\n" + body)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        if os.path.lexists(path):
            _regular(path, 32 << 20)
        os.replace(tmp, path)
        require(receipt(auth, rows) == record)
    finally:
        tmp.unlink(missing_ok=True)


def converge(auth, rows, binding):
    """Called only under single-flight. No approval capability at this entry."""
    record = receipt(auth, rows)
    require(record and binding == auth.machine)
    plan = record["plan"]
    pinned = confirmed.get()
    if pinned is not None:
        require(pinned[0] == plan)
    raw = package(rows, plan)
    state = observe(auth, plan, raw)
    require(state["approved"] and (pinned is None or pinned[1] == state))
    if not state["synced"]:
        require(state["info"]["profile_bundle_id"] == record["predecessor"])
        state = observe(auth, plan, raw, "sync", state)
        require(state["approved"] and state["synced"])
        return "ACTIVATED"
    return "UNCHANGED"
