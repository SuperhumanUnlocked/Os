"""Private, synchronous EC deployment exchange. No service or command entry point."""

import json
import os
import secrets
import time
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

import yaml

from ..platform.linux import container_inspector as linux
from . import profile_inventory as inventory
from ._asset_intake import (
    LocalAsset,
    _observe_assets,
    _provision,
    _save_installed,
    _scope,
    _verify_assets,
)
from ._weight_evidence import Coverage
from .installed_assets import _local_path
from .resolver import Intent, _check_command


def _frame(raw, keys, limit):
    if type(raw) is not bytes or len(raw) > limit:
        raise ValueError("invalid Trial frame")
    return inventory._document(raw, keys)


def _exact(value, *keys):
    if type(value) is not dict or value.keys() != set(keys):
        raise ValueError("invalid Trial fields")


def _exchange(request, deployment, phase):
    previous = request.previous
    nonce = request.challenge if phase == "prepare" else secrets.token_hex(32)
    if phase == "commit" and nonce == request.challenge:
        raise PermissionError("repeated Trial nonce")
    challenge = dict(phase=phase, deployment=deployment, nonce=nonce,
                     previous=asdict(previous) if previous else None, proposed=asdict(request.proposed))
    started = time.monotonic()
    reply = yield inventory._canonical(challenge)
    former = None
    if previous and previous.session:
        former = dict(session=previous.session, generation=previous.generation)
    expected = inventory._canonical(dict(authorize=challenge, former=former))
    if type(reply) is not bytes or len(reply) > 65536 or reply != expected or time.monotonic() - started > 30:
        raise PermissionError("missing or stale Trial authority")
    return started + 30


def _assets(slot, proposed, data, launch, index):
    _exact(launch, "profile", "revision", "expected_launch", "image", "argv", "budget", "assets",
           *(("device",) if "device" in launch else ()))
    if "device" in launch and (not isinstance(launch["device"], str) or not launch["device"].strip()):
        raise ValueError("invalid Trial placement")
    if (launch["profile"], launch["revision"], launch["expected_launch"], launch["image"]) != (
            proposed.display_name, proposed.revision, proposed.expected_identity, proposed.image):
        raise PermissionError("wrong approved Trial launch")
    configuration = data["files"][data["entry"]["spec"]].encode()
    spec = yaml.safe_load(configuration)
    script = data["entry"]["start_script"]
    if (type(launch["argv"]) is not list or not all(type(arg) is str for arg in launch["argv"])
            or (launch["budget"] is not None and type(launch["budget"]) not in (float, int))):
        raise ValueError("missing approved argv")
    argv = tuple(launch["argv"])
    intent = Intent("trial", proposed.display_name, proposed.revision, proposed.bundle,
                    script, argv, proposed.session, launch["budget"])
    _check_command(intent, spec, script)
    assets = launch["assets"]
    if "composition" not in spec["metadata"]:
        if (assets is not None or "activation" in spec["metadata"]
                or "COMPOSED_LAUNCH_NOT_ADMITTED" in data["files"][script]):
            raise ValueError("unexpected Trial assets")
        return None

    return _approved_assets(slot, proposed, data, assets, argv, configuration, spec, index)


def _approved_assets(slot, proposed, data, assets, argv, configuration, spec, index):
    _exact(assets, "inputs", "container", "upstream", "qualified_launch")
    if type(assets["upstream"]) is not list:
        raise ValueError("invalid approved upstream")
    inputs, roots = {}, {}
    for key, item in assets["inputs"].items():
        _exact(item, "manifest", "source", "sources", "recipe_hex", "directory", "roots")
        recipe = item["recipe_hex"]
        if type(item["roots"]) is not list or type(item["source"]) is not str:
            raise ValueError("invalid approved roots")
        inputs[key] = LocalAsset(item["manifest"].encode(), Path(item["source"]), item["sources"],
                                 None if recipe is None else bytes.fromhex(recipe), item["directory"])
        roots[key] = tuple(map(Path, item["roots"]))
        for root in roots[key]:
            if root.is_relative_to(slot.root) or slot.root.is_relative_to(root):
                raise ValueError("asset roots overlap private slot")
    _, proof = _verify_assets(
        slot, proposed, data, proposed, index, argv=argv, upstream=tuple(assets["upstream"]),
        image=proposed.image, configuration=configuration, composition=spec["metadata"]["composition"],
        container=assets["container"], inputs=inputs, approved_roots=roots,
        qualified_launch=assets["qualified_launch"])
    return proof


def _coverage(slot, target, previous, changed, check):
    proof, raw = inventory._asset_record(slot.device, slot.root)
    index = json.loads(raw, object_pairs_hook=inventory._unique)
    approvals = {}
    if proof is not None:
        _exact(proof, "target", "approvals")
        if proof["target"] != target:
            raise ValueError("foreign installed coverage")
        if type(proof["approvals"]) is not dict or len(proof["approvals"]) > 2:
            raise ValueError("invalid installed approvals")
        if previous is None and proof["approvals"]:
            raise ValueError("missing Trial generation")
        if previous is not None and previous.generation in proof["approvals"]:
            entry = proof["approvals"][previous.generation]
            if (entry["launch"] != previous.expected_identity
                    or (entry["assets"] is not None and entry["assets"]["assignment"] != asdict(previous))):
                raise ValueError("conflicting installed approval")
            approvals[previous.generation] = entry
    if type(index) is not dict or inventory._canonical(index) != raw:
        raise ValueError("invalid coverage index")
    for digest, members in index.items():
        inventory._hex(digest)
        for name, (source, resolved, dev, ino) in members.items():
            if not name or type(dev) is not int or type(ino) is not int or not ino:
                raise ValueError("invalid installed evidence")
            _local_path(Path(source))
            _local_path(Path(resolved))
    index = Coverage(slot, index, check, tuple(map(Path, changed)))
    if changed:
        approvals.clear()
        _save_installed(slot, index, dict(target=target, approvals={}), check)
    index.approval = dict(target=target, approvals=approvals.copy())
    return index, approvals


@contextmanager
def _bound_slot(binding, release):
    target = _frame(binding, {"device_id", "client_id"}, 4096)
    if any(type(v) is not str or not v.strip() or len(v) > 256 for v in target.values()):
        raise ValueError("invalid deployment target")
    with inventory._deployment() as (slot, profiles, check):
        if (json.loads(check.agent_manifest)["agent_payload_id"] != release
                or json.loads(profiles[3])["client_id"] != target["client_id"]):
            raise PermissionError("wrong active deployment")
        if os.path.lexists(slot.root / ".writer"):
            raise ValueError("unresolved Trial transition")
        yield slot, target, check


def _current(slot, target):
    previous = slot.summary()
    prior = slot._record(previous.generation).get("deployment")
    if not prior or prior["target"] != target:
        raise PermissionError("missing or foreign deployed Trial binding")
    return previous


def provision_weights(binding: bytes, release: str, *, changed=(), **inventory):
    """Trusted Device operator only. No Trial order, candidate or execution approval."""
    with _bound_slot(binding, release) as (slot, target, check):
        slot._require_free(check)
        previous = _current(slot, target)
        index, approvals = _coverage(slot, target, previous, changed, check)
        prior = index.weights.copy()
        if inventory.get("verify") is True:
            # Retain expectations only for comparison during this pass.
            index.withdraw((inventory["source"],))
            approvals.clear()
            _save_installed(slot, index, dict(target=target, approvals={}), check)
            index.approval = None
        scope = _scope(inventory["kind"], inventory["source"], inventory["upstream"])
        with _observe_assets(index, (scope,)):
            result = _provision(index, prior, **inventory)
        _save_installed(slot, index, dict(target=target, approvals=approvals), check)
        return result


def _readback(binding: bytes, release: str):
    """Recover the exact committed summary after a lost reply. Never initialize."""
    with _bound_slot(binding, release) as (slot, target, check):
        summary = _current(slot, target)
        check()
        return inventory._canonical(asdict(summary))


def _predecessor(slot, previous):
    """Bind only the installed predecessor, never a name from the proposal."""
    current, data = slot._snapshot()
    if current != previous:
        raise PermissionError("Trial predecessor changed")
    # _trial_package has verified this filename against the exact Spec name.
    name = data["entry"]["start_script"].removesuffix("_start.sh")
    return name, linux.inactive_trial(name, previous)


def _receive(binding: bytes, order: bytes, raw: bytes | None = None, *, window=None):
    """EC supplies a trusted channel binding separately from the approved order.

    Drive with next/send under closing(). Keep EC single-flight until return.
    The two short challenge windows exclude the potentially long intake.
    """
    command = _frame(order, {"target", "release", "operation", "previous", "bundle", "launch", "changed"},
                     32 << 20)
    op = command["operation"]
    changed = command["changed"]
    if (op not in ("initialize", "assign", "clear")
            or type(changed) is not list or not all(type(path) is str for path in changed)
            or (op == "initialize" and changed)
            or (op == "assign" and (raw is None or command["launch"] is None))
            or (op != "assign" and any(v is not None for v in (raw, command["bundle"], command["launch"])))):
        raise ValueError("invalid Trial order")
    if inventory.DEVELOPMENT != (window is not None):
        raise PermissionError("wrong Trial installation")
    with inventory.dispatch_guard(), _bound_slot(binding, command["release"]) as (slot, target, check):
        if window:
            check.pass_fds = (*check.pass_fds, window[0])
        if command["target"] != target:
            raise ValueError("wrong Trial target")
        previous = None if op == "initialize" else _current(slot, target)
        if op == "clear" and not previous.session:
            raise PermissionError("empty Trial")
        if command["previous"] != (asdict(previous) if previous else None):
            raise PermissionError("stale Trial assignment")
        release = command["release"]
        deployment = dict(target=target, release=release, order=inventory._sha(order))
        publication = inventory._Publication(deployment)
        with slot._stage(previous, raw, command["bundle"], check, publication=publication) as staged:
            request, data, held = staged
            yield from _exchange(request, deployment, "prepare")
            slot._require_free(held)
            former = _predecessor(slot, previous) if previous and previous.session else None
            proposed = request.proposed
            if previous:
                index, approvals = _coverage(slot, target, previous, changed, held)
                if data is not None:
                    proof = _assets(slot, proposed, data, command["launch"], index)
                    approvals[proposed.generation] = dict(release=release, assets=proof,
                                                         launch=command["launch"]["expected_launch"])
                    if "device" in command["launch"]:
                        approvals[proposed.generation]["device"] = command["launch"]["device"]
                publication.snapshot = _save_installed(slot, index, dict(target=target, approvals=approvals), held)
            publication.deadline = yield from _exchange(request, deployment, "commit")
            if former is not None:
                # Before committing EMPTY or a fresh session, retire the old
                # inactive ID while its assignment is still authoritative.
                # _stage surveys again after removal and before publication.
                name, identity = former
                held()
                if identity is not None:
                    slot._require_free(held)
                if _predecessor(slot, previous) != former:
                    raise PermissionError("Trial container changed")
                if identity is not None:
                    publication.verify(slot, proposed)
                    held()
                    if window:
                        window[1]()
                    linux.remove_inactive(identity, name, check)
        return inventory._canonical(asdict(proposed))
