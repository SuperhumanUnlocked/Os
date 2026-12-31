"""Offline archive proof and optional independent observation of the selected Host's Device."""

import argparse
import hashlib
import json
from pathlib import Path

from os_organism.EC.device_agents.deploy import _return, binding, single_flight
from os_organism.EC.device_agents.deploy._window_device import require


def prove(host, state, machine, archive, digest, payload, bundle, *, live=False, retain=False,
          prepare_legacy=False):
    dist = state / "dist"
    require(dist.resolve(strict=True) == dist and archive.parent == dist and archive.resolve(strict=True) == archive
            and archive.stat().st_size <= 32 << 20, "expected original distribution archive")
    raw = archive.read_bytes()
    release, profiles, refs = _return.verify(raw, digest, machine.client_id, payload, bundle)
    identity = _return.match_host(host, release)
    require(not (state / "deploy-locks/trial.pending").exists(), "unresolved Trial operation")
    if prepare_legacy:
        require(not live and not retain and (host.parent.parent / "current").resolve(strict=True) == host,
                "prepare only for an active legacy return")
        prepared = _return.legacy_distribution(raw, machine, release, profiles)
        checksum = hashlib.sha256(prepared).hexdigest()
        require(_return.verify(prepared, checksum, machine.client_id, payload, bundle) == (release, profiles, refs),
                "repack changed return contents")
        path = _return.retain(dist, host.name + "-supervised", prepared, checksum)
        return dict(prepared=str(path), digest=checksum, source=digest, live=False)
    if live:
        require((host.parent.parent / "current").resolve(strict=True) == host, "inactive return target")
        _return.inspect(machine, release, profiles)
    if retain:
        require(live, "retain only the verified current pair")
        archive = _return.retain(dist, host.name, raw, digest)
    require(archive.read_bytes() == raw, "archive changed during verification")
    return dict(host=host.name, commit=identity.commit, archive=str(archive), digest=digest, payload=payload,
                bundle=bundle, release=release["release_id"], dependencies=refs, live=live)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("host", "state", "archive"):
        parser.add_argument("--" + key, type=Path, required=True)
    for key in ("target", "digest", "payload", "bundle"):
        parser.add_argument("--" + key, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--retain", action="store_true")
    parser.add_argument("--prepare-legacy", action="store_true")
    args = vars(parser.parse_args())
    state = args["state"]
    machine = binding.load_binding(args.pop("target"), state / "deployment_targets.yaml")
    with single_flight.single_flight(machine, locks_dir_override=state / "deploy-locks"):
        print(json.dumps(prove(machine=machine, **args), sort_keys=True))


if __name__ == "__main__":
    main()
