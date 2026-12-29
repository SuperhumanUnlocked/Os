"""MainHost side of the supervised Lane 2 Spark window."""

import asyncio
import hashlib
import json
import os
import re
import shlex
import tempfile
import time
from pathlib import Path

from . import _trial_ssh, single_flight
from ._window_admission import admit
from ._window_device import Refusal, document, require

_KEY = "window.internal_2"
_NEXT = {"open": "OPEN", "drain": "DRAINED", "close": "CLOSED"}
_EXPECT = {"open": "READY", "drain": "OPEN", "close": "DRAINED"}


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


def channel(machine):
    argv = _trial_ssh._argv(machine)
    source = Path(__file__).with_name("_window_device.py").read_text(encoding="utf-8")
    argv[-1] = (
        'exec /usr/bin/env -i HOME="$HOME" PATH=/usr/local/bin:/usr/bin:/bin '
        'OS_ORGANISM_SPECS_DIR=/opt/os_organism/profiles/current/specs '
        'OS_ORGANISM_SCRIPTS_DIR=/opt/os_organism/profiles/current/scripts '
        '/opt/os_organism/device-agent/current/venv/bin/python -I -B -c ' + shlex.quote(source)
    )
    return _trial_ssh._transport(argv)


def phase(old, owner, facts):
    state = facts["state"]
    if state == "DEVELOPMENT" or facts.get("development") != "ABSENT":
        return "RECOVERY"
    if not old or (old["phase"] == "CLOSED" and old["owner"]["attempt"] != owner["attempt"]):
        return "READY" if state == "PRODUCTION" else "RECOVERY"
    require(old["owner"] == owner and old["original"] == facts["original"], "original binding changed")
    if facts["boot"] != old["boot"]:
        return "RECOVERY"
    if old["phase"] == "CLOSED" and old["result"]["process"] != facts["process"]:
        return "RECOVERY"
    if (old["phase"], state) in {("OPEN", "DOWN"), ("DRAINED", "DOWN"), ("CLOSED", "PRODUCTION")}:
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
    require(facts["state"] in ("PRODUCTION", "DOWN") and facts.get("development") == "ABSENT",
            "Development ownership or drain unknown")
    require(facts["inventory"] == dict(trial="EMPTY", occupancy="FREE", ollama="INACTIVE", complete=True, live=0),
            "incomplete Production inventory")
    require(re.fullmatch("[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}", facts["boot"]), "missing boot identity")
    pid, invocation = facts["process"]
    require(type(pid) is int and ((facts["state"] == "DOWN" and [pid, invocation] == [0, ""])
            or (facts["state"] == "PRODUCTION" and pid > 0 and re.fullmatch("[0-9a-f]{32}", invocation))),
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
    require(old and raw == encode(old) and old["phase"] in {"RECOVERY", "OPEN", "DRAINED", "CLOSED"}
            and old["owner"]["attempt"] in old["attempts"], "invalid recovery evidence")
    if old["owner"] != owner:
        require(old["phase"] == "CLOSED" and owner["attempt"] not in old["attempts"], "reservation mismatch")
    return old


def check(auth):
    auth.check()
    require(not auth.pending(), "pending Trial transaction")


async def exchange(auth, args):
    machine, owner = auth.machine, auth.approval
    path = auth.home / (_KEY + ".json")
    old = journal(path, owner)
    request = dict(account=machine.ssh_user, group=machine.service_group, payload=owner["payload"],
                   identity={k: getattr(machine, k) for k in ("client_id", "agent_id", "device_id", "device_name")})
    auth.check()
    action = args.action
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
        if action == "recover":
            require(old and old["owner"] == owner and old["original"] == facts["original"]
                    and current == "RECOVERY", "no matching interrupted window")
            final = {"DOWN": "DRAINED", "PRODUCTION": "CLOSED"}[facts["state"]]
        else:
            require(current == _EXPECT[action], "invalid predecessor")
            final = _NEXT[action]
        record = dict(owner=owner, original=facts["original"], boot=facts["boot"],
                      initial=facts if action == "open" else old["initial"],
                      attempts=sorted(set(old["attempts"] if old else []) | {owner["attempt"]}),
                      predecessor=facts, phase="RECOVERY", action=action)
        check(auth)
        save(path, record)
        check(auth)
        verify_proof(args, owner, old, facts)
        dispatch = action if action in ("open", "close") else "confirm"
        await wire.send(encode(dispatch))
        after = document(await wire.receive(timeout=160))
        if after["blockers"]:
            return report(after, after["blockers"])
        verify(after, owner)
        if dispatch == "confirm":
            require(after == facts, "changed during reconciliation")
        else:
            require(after["original"] == facts["original"] and after["boot"] == facts["boot"]
                    and after["state"] == ("PRODUCTION" if action == "close" else "DOWN"),
                    "unverified completion")
            facts = after
    check(auth)
    save(path, dict(record, phase=final, result=facts))
    return report(facts, [], final)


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
    return 16 if result["phase"] == "RECOVERY" else 0
