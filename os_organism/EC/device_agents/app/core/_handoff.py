"""Installed end of EC's private, profiles-only handoff. No HTTP write entry."""

import io
import json
import os
import re
import subprocess
import tarfile
import tempfile
from contextlib import ExitStack
from pathlib import Path

from .. import __version__
from . import _productive, _window
from . import profile_inventory as inv
from ._asset_intake import MissingCoverage
from .models import RuntimeState


def require(ok):
    if not ok:
        raise PermissionError("unverified productive handoff")


def proposal(raw, expected):
    """Check the very archive used for sync, in memory even on a dry run."""
    root = inv._PROFILES / "releases" / inv._hex(expected["request"]["profile_bundle_id"])
    files, members, flat = {}, {}, {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        remaining = 8 << 20
        for item in archive:
            require(item.isfile() and item.name not in files and 0 <= item.size <= remaining
                    and re.fullmatch(r"(?:profiles/(?:scripts/|specs/)?)?[A-Za-z0-9_][A-Za-z0-9_.-]*", item.name))
            remaining -= item.size
            files[item.name] = data = archive.extractfile(item).read()
            if item.name.startswith(("profiles/scripts/", "profiles/specs/")):
                name = item.name.split("/")[-1]
                require(name not in flat)
                members[item.name[9:]] = flat[name] = data
    bundle = inv._checked_bundle(root, members, flat, files["profiles/profile-manifest.json"])
    require(json.loads(bundle[3])["client_id"] == expected["target"]["client_id"]
            and {e["profile_id"]: _productive.load_trial_spec(flat[e["spec"]])["metadata"]["profile_revision"]
                 for e in bundle[1]} == expected["expected_profiles"])
    return bundle, files


def account_name():
    import pwd

    return pwd.getpwuid(os.geteuid()).pw_name


def responder(w, order):
    """The HTTP view must come from this SSH installation and its active service."""

    account = order["account"]
    require(not inv.DEVELOPMENT and account_name() == account)
    w.check_jobs(optional=True, serving=True)
    pid, invocation, policy = w.unit(w.PROD_UNIT, account)
    require(pid and policy[1] == order["group"])
    w.check_workers({pid, os.getpid()})
    listeners = [row for row in w.command("/usr/bin/ss", "-Hlnpt").splitlines()
                 if row.split()[3].endswith((":8000", ":8001"))]
    require(len(listeners) == 1 and listeners[0].split()[3] == "0.0.0.0:8000"
            and re.findall(r"pid=(\d+)", listeners[0]) == [str(pid)])
    release = json.loads(inv._agent_release())
    current = json.loads(inv._installed_profiles()[3])
    identity = w.document(inv._regular(inv._AGENT / "config/identity.json", 4096))
    require(identity == order["identity"] and release["agent_payload_id"] == order["payload"]
            and current["client_id"] == identity["client_id"])
    info = dict(identity, agent_version=__version__, platform="linux", target_type="dgx_spark",
                release_id=release["release_id"], profile_bundle_id=current["profile_bundle_id"],
                profile_bundle_version=current["bundle_version"])
    health = w.get("/health")
    require(health["status"] == "healthy" and health["version"] == __version__ and w.get("/info") == info)
    state = w.get("/runtime/v2/state")
    require(state["version"] == 2 and state["operations"] == RuntimeState().operations
            and state["live_complete"] is True and state["live"] == [] and state["occupancy"] == "FREE"
            and state["ollama"] in ("ABSENT", "INACTIVE") and state["trial"]["state"] in ("EMPTY", "ASSIGNED"))
    machine = w.command("/usr/bin/cat", "/etc/machine-id")
    require(re.fullmatch("[0-9a-f]{32}", machine))
    return dict(info=info, invocation=invocation, machine=inv._sha(machine.encode()),
                trial=state["trial"])


def survey(w, order, bundle):
    expected = order["expected"]
    before = responder(w, order)
    with ExitStack() as stack:
        agent = inv._AGENT
        state = agent / "config/heavy"
        inv._read_lock(stack, agent / ".deploy.lock", lambda: inv._directory(agent))
        slot = inv.TrialSlot("local", state, agent_root=agent / "releases", profiles_root=inv._PROFILES)
        inv._read_lock(stack, state / ".guard", slot._check_layout)
        active = inv._agent_release()
        current = inv._installed_profiles()
        trial = inv._read_trial(state, True)

        def check():
            require(active == inv._agent_release() and current == inv._installed_profiles()
                    and trial == inv._read_trial(state, True))

        require(trial[1].model_dump() == before["trial"] and json.loads(active)["agent_payload_id"] == order["payload"])
        w.check_jobs(optional=True, serving=True)
        slot._require_free(check)
        staged = os.path.lexists(bundle[0])
        if staged:
            installed = inv._profile_bundle(bundle[0])
            require(installed[2] == bundle[2]
                    and json.loads(installed[3])["min_agent_version"] == json.loads(bundle[3])["min_agent_version"]
                    and json.loads(installed[3])["client_id"] == expected["target"]["client_id"])
        gap = None
        try:
            approved = _productive.inspect_proposal(slot, active, bundle, expected, order["assets"], check)
        except MissingCoverage as error:
            approved, gap = False, str(error)
        synced = current[0] == bundle[0]
        check()
    if synced and approved:
        args = {k: expected[k] for k in ("expected_profiles", "target", "image", "served")}
        binding, _ = _productive.verify(expected["request"], **args)
        require(binding.local_image == expected["local_image"])
    require(before == responder(w, order))
    return dict(**before, approved=approved, staged=staged, synced=synced, covered=gap is None, gap=gap)


def write_files(folder, files):
    for name, raw in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(raw)
        if name.endswith(".sh"):
            path.chmod(0o755)


def apply(w, order, bundle, files, outer, action, before):
    expected = order["expected"]
    root = bundle[0]
    inv._directory(root.parent)
    w.connected()
    if action == "approve":
        require(before["covered"] and not before["approved"])
        if not before["staged"]:
            with inv._activation(), tempfile.TemporaryDirectory(dir=inv._PROFILES) as scratch:
                write_files(Path(scratch), files)
                require(not os.path.lexists(root))
                (Path(scratch) / "profiles").rename(root)
                require(inv._profile_bundle(root)[2] == bundle[2])
        w.connected()
        w.check_jobs(optional=True, serving=True)
        _productive.approve(inv._canonical(expected["target"]), order["payload"], expected["request"],
                            target=expected["target"], served=expected["served"], image=expected["image"],
                            assets=order["assets"], covered_only=True, local_image=expected["local_image"])
    else:
        require(action == "sync" and before["approved"] and not before["synced"])
        with tempfile.TemporaryDirectory(dir=inv._PROFILES) as scratch:
            write_files(Path(scratch), files)
            w.connected()
            w.check_jobs(optional=True, serving=True)
            # The outer exclusion survives a lost SSH parent until activation exits.
            subprocess.run(["/bin/bash", scratch + "/activate.sh", "--mode", "profiles", "--bundle", scratch,
                            "--agent-root", str(inv._AGENT), "--profiles-root", str(inv._PROFILES),
                            "--bundle-id", root.name, "--port", "8000", "--outer", str(outer),
                            "--target", inv._canonical(dict(identity=order["identity"], account=order["account"],
                                                           group=order["group"], version=__version__,
                                                           payload=order["payload"])).hex()],
                           check=True, pass_fds=(outer,),
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)


def serve(w):
    order = w.document(_window._frame(32 << 20))
    bundle, files = proposal(_window._frame(16 << 20), order["expected"])
    with _window._exclusive(w) as outer:
        before = survey(w, order, bundle)
        w.send(before)
        action = w.read()
        if action != "inspect":
            require(before["covered"])
            require(before == survey(w, order, bundle))
            apply(w, order, bundle, files, outer, action, before)
            after = survey(w, order, bundle)
            require(after["approved"] and (action != "sync" or after["synced"]))
            w.send(after)
