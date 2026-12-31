"""Private mixed release checks shared by builder and installed Agent."""

import json
import re
import shlex
from dataclasses import dataclass

from . import spec_loader
from ._asset_intake import canonical_asset_manifest
from ._trial_memory import _bound_policy
from ._trial_ple import load_trial_spec, validate_ple
from .installed_assets import _serve_locator

STUB = b"#!/bin/sh\nexit 126 # DEVICE_GUARD_REQUIRED\n"


@dataclass(frozen=True)
class Binding:
    display_name: str
    revision: str
    image: str
    bundle: str
    client: str
    device: str
    release: str
    served: str
    local_image: str


def served_name(spec):
    locator = _serve_locator(spec["metadata"]["composition"])
    flags = [shlex.split(flag) for flag in spec["qualified"]["fixed_flags"]]
    names = [parts for parts in flags if parts and parts[0] == "--served-model-name"]
    if not names:
        return locator or spec["profile"]["model"]
    if len(names) != 1 or len(names[0]) != 2 or not names[0][1].strip():
        raise ValueError("ambiguous served model")
    return names[0][1]


def validate(files):
    """Check D4 byte membership and the non-executable composed entry."""
    if len(files) > 128 or sum(map(len, files.values())) > 4 << 20:
        raise ValueError("productive release exceeds installed limits")
    required = set()
    stubs = set()
    if len({name.casefold() for name in files}) != len(files):
        raise ValueError("release name collision")
    for name, raw in files.items():
        if not name.endswith(".yaml") or name.endswith(".llmargs.yaml"):
            continue
        spec = load_trial_spec(raw)
        meta = spec.get("metadata", {})
        if "composition" not in meta:
            if "activation" in meta:
                raise ValueError("unexpected activation")
            continue
        profile = spec["profile"]
        try:
            spec_loader._validate_spec(spec, name[:-5])
        except spec_loader.SpecParseError as exc:
            raise ValueError("invalid composed Spec") from exc
        start = spec["exec_template"]["script_name"]
        composition = meta["composition"]
        if (profile["runtime"] != "vllm" or profile["id"] != name[:-5]
                or not re.fullmatch(r"[^@\s]+@sha256:[0-9a-f]{64}", profile["image"])
                or not re.fullmatch("[0-9a-f]{64}", meta["profile_revision"])
                or meta.get("activation") != "refused_pending_device_admission"
                or start != spec["qualified"]["container_name"] + "_start.sh"
                or files.get(start) != STUB or start in stubs
                or spec["exec_template"]["argv"] != ["{kv_cache_budget}", "{max_context}", "{kv_cache_dtype}"]
                or composition.keys() != {"version", "invocation", "assets", "resource_policy"}
                or not composition["assets"]):
            raise ValueError("invalid composed release")
        stubs.add(start)
        _bound_policy(spec)
        validate_ple(spec, {})
        served_name(spec)
        keys = set()
        for asset in composition["assets"]:
            path = "asset-" + asset["manifest_sha256"][7:] + ".json"
            doc = json.loads(files[path])
            digest, text = canonical_asset_manifest(doc)
            key = doc["mount_key"]
            if (key.casefold() in keys or text.encode() != files[path]
                    or asset != dict(mount_key=key, kind=doc["kind"], manifest_sha256=digest)):
                raise ValueError("wrong productive asset")
            keys.add(key.casefold())
            required.add(path)
        if sum(a["kind"] == "model_view" for a in composition["assets"]) != int(_serve_locator(composition) is not None):
            raise ValueError("wrong productive view")
    if (required != {n for n in files if n.endswith(".json")}
            or stubs != {n for n in files if b"DEVICE_GUARD_REQUIRED" in files[n] and n.endswith(".sh")}):
        raise ValueError("unexpected productive membership")


def material(slot, release, agent, request, *, proposal=None):
    """Common read-only start checks. A proposal is usable only by private intake."""
    from . import profile_inventory as inventory
    from . import resolver
    from ._weight_evidence import _pair, productive

    root, entries, files, raw = release
    profile = request.profile_id
    (entry,) = [row for row in entries if row["profile_id"] == profile]
    configuration = files[entry["spec"]]
    spec = load_trial_spec(configuration)
    command, effective = resolver._trial_default(profile, spec)
    image = spec["profile"]["image"]
    revision = spec["metadata"]["profile_revision"]
    if (request.profile_bundle_id != root.name or request.profile_revision != revision
            or request.overrides or inventory._canonical(request.effective) != inventory._canonical(effective)
            or float(command.argv[0]) != effective["kv_cache_budget"]):
        raise ValueError("wrong productive settings")
    local, digests = resolver._pinned_image(image)
    resolver._check_capabilities(spec["profile"], local, digests, effective, strict=True)
    client = json.loads(raw)["client_id"]
    key = root.name + "/" + profile
    if proposal is None:
        header, _ = inventory._asset_record(slot.device, slot.root)
        record = productive(slot, _pair(slot.root / ".installed"))[key]
        target = header["target"]
        proof = record["assets"]
    else:
        target, assets, index = proposal
    binding = Binding(profile, revision, image, root.name, client, target["device_id"],
                      json.loads(agent)["agent_payload_id"], served_name(spec), local)
    if not binding.device.strip() or target["client_id"] != client:
        raise PermissionError("wrong productive target")
    composition = spec["metadata"]["composition"]
    manifests = {"asset-" + a["manifest_sha256"][7:] + ".json" for a in composition["assets"]}
    data = dict(entry=entry, asset_counts={n: len(json.loads(files[n])["members"]) for n in manifests})
    if proposal is not None:
        from ._trial_deploy import _approved_assets

        data["files"] = {n: files[n].decode() for n in manifests | {entry["spec"]}}
        proof = _approved_assets(slot, binding, data, assets, tuple(command.argv), configuration, spec, index)
        proof = json.loads(inventory._canonical(proof))
        record = dict(assets=proof, files={n: data["files"][n] for n in manifests})
    mounts = inventory._check_trial_assets(binding, proof, command.argv, spec, files, data)
    invocation = resolver._trial_composition(spec, proof, local, command.argv)
    # Seal local roots and exact process inputs without persisting forwarded values.
    observed = inventory._sha(inventory._canonical([
        effective, invocation, [(str(path), stamp[:2]) for path, stamp in mounts]
    ]))
    if proposal is not None:
        index.productive[key] = dict(record, observed=observed)
    elif record["observed"] != observed:
        raise PermissionError("changed productive execution facts")
    facts = binding, proof, local, digests, invocation, mounts, spec, entry, files
    return facts, command.argv, composition["resource_policy"]


def approve(binding, release, request, *, target, served, image, assets, changed=(), covered_only=False, local_image=None):
    """Trusted Device intake only, for an already staged immutable generation."""
    from . import profile_inventory as inventory
    from . import resolver
    from ._asset_intake import _save_installed
    from ._trial_deploy import _bound_slot, _coverage, _current

    request = resolver.HeavyStart.model_validate(request)
    with _bound_slot(binding, release) as (slot, actual, check):
        if target != actual:
            raise PermissionError("wrong deployment")
        slot._require_free(check)
        previous = _current(slot, target) if resolver._state(slot) else None
        root = inventory._PROFILES / "releases" / request.profile_bundle_id
        staged = inventory._profile_bundle(root)
        index, approvals = _coverage(slot, target, previous, changed, check)
        index.covered_only = covered_only
        result = material(slot, staged, check.agent_manifest, request, proposal=(actual, assets, index))
        identity = result[0][0]
        if (identity.served != served or identity.image != image
                or local_image is not None and identity.local_image != local_image):
            raise PermissionError("wrong qualified model or image")
        slot._require_free(check)
        if (inventory._profile_bundle(root) != staged or resolver._pinned_image(image) != result[0][2:4]
                or resolver._trial_composition(result[0][6], result[0][1], identity.local_image,
                                               result[1]) != result[0][4]):
            raise PermissionError("changed productive inputs")
        _save_installed(slot, index, dict(target=actual, approvals=approvals), check)
        check()
        return identity


def inspect_proposal(slot, active, release, expected, assets, check):
    """Check the proposed release without staging or granting any authority."""
    from . import resolver
    from ._trial_deploy import _coverage, _current

    request = resolver.HeavyStart.model_validate(expected["request"])
    target = expected["target"]
    previous = _current(slot, target) if resolver._state(slot) else None
    index, _ = _coverage(slot, target, previous, (), check)
    index.read_only = index.covered_only = True
    key = request.profile_bundle_id + "/" + request.profile_id
    approved = key in index.productive
    if approved:
        facts, _, _ = material(slot, release, active, request)
        if facts[1]["launch_id"] != assets["qualified_launch"]:
            raise PermissionError("wrong approved settings")
    proposal, _, _ = material(slot, release, active, request, proposal=(target, assets, index))
    identity = proposal[0]
    if (identity.local_image != expected["local_image"] or identity.image != expected["image"]
            or identity.served != expected["served"] or identity.device != target["device_id"]
            or approved and facts != proposal):
        raise PermissionError("unverified proposal")
    return approved


def verify(request, *, expected_profiles, target, image, served):
    """V2 only. Require existing locks and a complete installed observation."""
    from contextlib import ExitStack

    from . import profile_inventory as inventory
    from . import resolver

    request = resolver.HeavyStart.model_validate(request)
    agent = inventory._AGENT
    state = agent / "config" / "heavy"
    with ExitStack() as stack:
        inventory._read_lock(stack, agent / ".deploy.lock", lambda: inventory._directory(agent))
        slot = inventory.TrialSlot("local", state, agent_root=agent / "releases", profiles_root=inventory._PROFILES)
        inventory._read_lock(stack, state / ".guard", slot._check_layout)
        active = inventory._agent_release()
        release = inventory._installed_profiles()
        snapshot = resolver._state(slot)

        def check():
            if (resolver._state(slot) != snapshot or inventory._agent_release() != active
                    or inventory._installed_profiles() != release):
                raise ValueError("unstable deployment")

        report = inventory.collect_profile_inventory()
        if (not report.inventory_complete or report.issues or report.profile_bundle_id != request.profile_bundle_id
                or {p.profile_id: p.profile_revision for p in report.profiles} != expected_profiles):
            raise ValueError("inexact productive inventory")
        if "composition" not in load_trial_spec(release[2][request.profile_id + ".yaml"])["metadata"]:
            raise ValueError("V2 requires composed admission")
        resolution = resolver.resolve(resolver.ResolveRequest(profile_id=request.profile_id), read_only=True)
        if (not resolution.validated or inventory._canonical(resolution.effective_launch.preview.effective)
                != inventory._canonical(request.effective)):
            raise ValueError("inexact productive resolution")
        result, plan, _ = resolver._protected_checks(slot, release, active, request, check)
        identity = result[0][0]
        if (identity.served != served or identity.image != image
                or target != dict(device_id=identity.device, client_id=identity.client)):
            raise PermissionError("wrong verified deployment")
        return identity, plan
