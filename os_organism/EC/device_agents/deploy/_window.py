"""MainHost side of the supervised Lane 2 Spark window."""

import asyncio
import base64
import hashlib
import json
import os
import re
import shlex
import tempfile
import time
import zlib
from pathlib import Path

from . import _development, _trial_ssh, single_flight
from ._window_admission import admit
from ._window_device import Refusal, document, require

_KEY = "window.internal_2"
_NEXT = {"open": "OPEN", "stage": "STAGED", "activate": "DEVELOPMENT", "drain": "DRAINED", "close": "CLOSED"}
_EXPECT = {"open": {"READY"}, "stage": {"OPEN", "STAGED"}, "activate": {"STAGED", "OPEN", "DRAINED", "DEVELOPMENT"},
           "drain": {"OPEN", "STAGED", "DEVELOPMENT"}, "close": {"DRAINED"}}


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def save(path, record):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            tmp = Path(out.name)
            out.write(encode(record))
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def bridge(*, trial=False):
    # Windows command lines are bounded. Both programs come from the same
    # admitted checkout, never from a frame or the archive being installed.
    root = Path(__file__).parent
    source = ("_DEVELOPMENT_SOURCE=" + repr((root / "_development.py").read_text(encoding="utf-8"))
              + "\n" + (root / "_window_device.py").read_text(encoding="utf-8"))
    if trial:
        source = source.split('if __name__ == "__main__":')[0] + """
import types
development = types.ModuleType("development")
exec(_DEVELOPMENT_SOURCE, development.__dict__)
from app.core import _window
_window.serve(sys.modules[__name__])
"""
    encoded = base64.b64encode(zlib.compress(source.encode(), 9))
    return f"import base64,zlib;exec(zlib.decompress(base64.b64decode({encoded!r})))"


def channel(machine):
    argv = _trial_ssh._argv(machine)
    argv[-1] = (
        'exec /usr/bin/env -i HOME=/opt/os_organism-dev/home TMPDIR=/opt/os_organism-dev/tmp '
        'PATH=/usr/local/bin:/usr/bin:/bin '
        'OS_ORGANISM_SPECS_DIR=/opt/os_organism/profiles/current/specs '
        'OS_ORGANISM_SCRIPTS_DIR=/opt/os_organism/profiles/current/scripts '
        '/opt/os_organism/device-agent/current/venv/bin/python -I -B -c ' + shlex.quote(bridge())
    )
    return _trial_ssh._transport(argv)


def phase(old, owner, facts):
    state = facts["state"]
    if not old or (old["phase"] == "CLOSED" and old["owner"]["attempt"] != owner["attempt"]):
        return "READY" if state == "PRODUCTION" else "RECOVERY"
    require(old["owner"] == owner and old["original"] == facts["original"], "original binding changed")
    if facts["boot"] != old["boot"]:
        return "RECOVERY"
    if old["phase"] == "CLOSED" and old["result"]["process"] != facts["process"]:
        return "RECOVERY"
    if state == "DEVELOPMENT":
        require(old["phase"] == state and old["result"]["process"] == facts["process"],
                "unbound Development process")
        return state
    if (old["phase"], state) in {("OPEN", "DOWN"), ("STAGED", "DOWN"), ("DRAINED", "DOWN"), ("CLOSED", "PRODUCTION")}:
        return old["phase"]
    return "RECOVERY"


def predecessor(owner, old, facts, stamp):
    return f"{stamp}." + hashlib.sha256(encode([stamp, owner, old, facts])).hexdigest()


def verify_proof(args, owner, old, facts):
    proof = args.predecessor or ""
    require(args.drained and re.fullmatch(r"[0-9]{10}\.[a-f0-9]{64}", proof), "fresh status and PL drain required")
    stamp = int(proof[:10])
    require(0 <= time.time() - stamp <= 120 and proof == predecessor(owner, old, facts, stamp),
            "expired or changed predecessor")


def verify(facts, owner):
    require(facts["blockers"] == [], "Device refused")
    require((facts["state"] in ("PRODUCTION", "DOWN") and facts.get("development") in ("ABSENT", "INACTIVE"))
            or (facts["state"] == "DEVELOPMENT" and facts.get("development") == "BOUND"),
            "Development ownership or drain unknown")
    require(facts["inventory"] == dict(trial="EMPTY", occupancy="FREE", ollama="INACTIVE", complete=True, live=0),
            "incomplete Production inventory")
    require(re.fullmatch("[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}", facts["boot"]), "missing boot identity")
    pid, invocation = facts["process"]
    require(type(pid) is int and ((facts["state"] == "DOWN" and [pid, invocation] == [0, ""])
            or (facts["state"] in ("PRODUCTION", "DEVELOPMENT") and pid > 0 and re.fullmatch("[0-9a-f]{32}", invocation))),
            "unverified service process")
    original = facts["original"]
    require(all(original[k] == owner[k] for k in ("machine", "payload", "code", "profiles", "environment"))
            and original["info"]["profile_bundle_id"] == owner["bundle"]
            and original["info"]["device_id"] == owner["device_id"]
            and original["info"]["client_id"] == "internal_2"
            and original["units"][0][0] == owner["unit"], "original Production evidence changed")


def report(facts, blockers, phase="RECOVERY", proof=None):
    # No paths, config, account, command output, manifest text or exception details.
    view = {}
    for key in ("state", "development", "boot"):
        if key in facts and re.fullmatch("[A-Z_]{1,16}|[0-9a-f-]{36}", facts[key]):
            view[key] = facts[key]
    count = facts.get("unrelated_jobs")
    if type(count) is int and 0 <= count < 2**32:
        view["unrelated_jobs"] = count
    if "process" in facts:
        pid, invocation = facts["process"]
        if type(pid) is int and 0 <= pid < 2**31 and re.fullmatch("(?:[0-9a-f]{32})?", invocation):
            view["process"] = [pid, invocation]
    if "inventory" in facts:
        inventory = facts["inventory"]
        view["inventory"] = {
            key: inventory[key] for key in ("trial", "occupancy", "ollama", "live", "complete")
            if key in inventory and re.fullmatch("[A-Z_]{1,16}|True|False|None|[0-9]{1,9}", str(inventory[key]))
        }
    reasons = [b if isinstance(b, str) and re.fullmatch("[A-Za-z0-9 ,_-]{1,80}", b) else "invalid diagnostic"
               for b in blockers[:6]]
    return dict(phase=phase, blockers=reasons, facts=view, predecessor=proof)


def journal(path, owner):
    try:
        stat = path.lstat()
    except FileNotFoundError:
        return None
    require(path.resolve(strict=True) == path and path.is_file() and stat.st_nlink == 1,
            "unsafe recovery evidence")
    raw = path.read_bytes()
    old = document(raw)
    require(old and raw == encode(old) and old["phase"] in {"RECOVERY", *_NEXT.values()}
            and old["owner"]["attempt"] in old["attempts"], "invalid recovery evidence")
    if old["owner"] != owner:
        require(old["phase"] == "CLOSED" and owner["attempt"] not in old["attempts"], "reservation mismatch")
        if old.get("store"):
            require(all(old["owner"][k] == owner[k] for k in ("machine", "device_id", "endpoint", "binding", "trust")),
                    "different Development target")
    return old


def check(auth):
    auth.check()
    require(not auth.pending(), "pending Trial transaction")


async def exchange(auth, args):
    machine, owner = auth.machine, auth.approval
    path = auth.home / (_KEY + ".json")
    old = journal(path, owner)
    if old and any(i.get("v2") for i in old.get("store", {}).get("items", {}).values()):
        from ._window_trial import drained

        drained(auth)
    request = dict(account=machine.ssh_user, group=machine.service_group, payload=owner["payload"],
                   attempt=owner["attempt"], source=owner["source"], unit=_development.unit_hash(machine),
                   uv=machine.uv_bin,
                   identity={k: getattr(machine, k) for k in ("client_id", "agent_id", "device_id", "device_name")})
    if old and old.get("store"):
        request["store"] = old["store"]
        if old["phase"] == "DEVELOPMENT":
            request.update(process=old["result"]["process"], owner=old["owner"]["attempt"], boot=old["boot"])
    auth.check()
    action = args.action
    if action == "activate":
        request["candidate"], _ = _development.prepare(auth)
        auth.check()
    async with channel(machine) as wire:
        await wire.send(encode(request))
        facts = document(await wire.receive())
        if facts.get("terminal"):
            return report({}, facts["blockers"])
        blockers = list(facts["blockers"])
        if auth.pending():
            blockers.append("pending Trial transaction")
        try:
            auth.check()
            if not blockers:
                verify(facts, owner)
                current = phase(old, owner, facts)
        except Refusal as exc:
            blockers.append(str(exc))
        if blockers or action == "status":
            await wire.send(encode("observe"))
            if blockers:
                return report(facts, blockers)
            reasons = ["interrupted or unexpected predecessor"] if current == "RECOVERY" else []
            return report(facts, reasons, current, predecessor(owner, old, facts, int(time.time())))

        verify_proof(args, owner, old, facts)
        store = request.get("store", {})
        candidate = raw = None
        reentry = False if action == "open" else (old or {}).get("reentry", False)
        if action == "recover":
            require(old and old["owner"] == owner and old["original"] == facts["original"]
                    and current == "RECOVERY" and old["phase"] != "DEVELOPMENT"
                    and old["action"] not in ("stage", "activate")
                    and not old.get("stopping"), "no matching reconciled window")
            final = {"DOWN": "DRAINED", "PRODUCTION": "CLOSED"}[facts["state"]]
        else:
            require(current in _EXPECT[action], "invalid predecessor")
            final = _NEXT[action]
        if action == "stage":
            candidate, raw = _development.prepare(auth)
            existing = store.get("items", {}).get(candidate["release"])
            if (any(i.get("bundle", _development.EMPTY) == candidate.get("bundle", _development.EMPTY)
                    and i["profiles"] != candidate["profiles"] for i in store.get("items", {}).values())
                    or (existing and not _development.equivalent(existing, candidate))):
                await wire.send(encode("observe"))
                return report(facts, ["generation conflict, window unchanged"], current)
            if existing:
                # The observer already verified the original archive and install.
                # Only select it in the local journal after a second observation.
                store = dict(store, selected=existing["release"])
                raw = None
        if action == "activate":
            candidate = request["candidate"]
            if not store or not _development.equivalent(_development.selected(store), candidate):
                await wire.send(encode("observe"))
                return report(facts, ["stage matching generation first"], current)
            if current == "DRAINED":
                require(not reentry and store.get("current") == store["selected"], "stopped reentry unavailable")
                reentry = True
        record = dict(owner=owner, original=facts["original"], boot=facts["boot"],
                      store=store, candidate=candidate, reentry=reentry,
                      stopping=current == "DEVELOPMENT" and action == "drain",
                      initial=facts if action == "open" else old["initial"],
                      attempts=sorted(set(old["attempts"] if old else []) | {owner["attempt"]}),
                      predecessor=facts, phase="RECOVERY", action=action)
        check(auth)
        save(path, record)
        check(auth)
        verify_proof(args, owner, old, facts)
        dispatch = action if (action in ("open", "close", "activate") or raw
                              or record["stopping"]) else "confirm"
        await wire.send(encode(dispatch))
        if raw:
            await wire.send(encode(candidate), raw)
        after = document(await wire.receive(timeout=1200 if raw else 240))
        if after["blockers"]:
            return report(after, after["blockers"])
        verify(after, owner)
        updated = after.pop("store", store)
        if dispatch == "confirm":
            require(after == facts, "changed during reconciliation")
        else:
            require(after["original"] == facts["original"] and after["boot"] == facts["boot"]
                    and after["state"] == {"close": "PRODUCTION", "activate": "DEVELOPMENT"}.get(action, "DOWN"),
                    "unverified completion")
            if raw:
                require(all(_development.selected(updated)[k] == v for k, v in candidate.items()),
                        "wrong staged generation")
            facts = after
    check(auth)
    save(path, dict(record, phase=final, result=facts, store=updated, stopping=False))
    if facts.get("rolled_back"):
        return report(facts, ["candidate failed, predecessor live"], "ROLLED_BACK")
    result = report(facts, [], final)
    if action == "drain" and record["stopping"] and _development.selected(updated, "current").get("v2"):
        result["drain"] = dict(trial="EMPTY", occupancy="FREE", tunnels=0, writers=0, listeners=0)
    if updated:
        item = _development.selected(updated)
        result["generation"] = {key: item[key] for key in ("source", "release", "archive", "lock")}
    return result


def run(args):
    try:
        auth = admit(args.attempt)
        with single_flight._hold(_KEY, auth.home), single_flight.single_flight(
                auth.machine, locks_dir_override=auth.locks):
            result = asyncio.run(exchange(auth, args))
    except single_flight.DeployInProgressError:
        print(encode(report({}, ["DEPLOY_IN_PROGRESS"])).decode())
        return 17
    except Refusal as exc:
        result = report({}, [str(exc)])
    except (TimeoutError, ConnectionError, asyncio.IncompleteReadError, KeyboardInterrupt):
        result = report({}, ["interrupted exchange, reconcile original target"])
    except Exception:
        result = report({}, ["unavailable or malformed admission, journal or transport evidence"])
    print(encode(result).decode())
    return 16 if result["blockers"] or result["phase"] in ("RECOVERY", "ROLLED_BACK") else 0
