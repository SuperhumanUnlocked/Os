"""Fixed stdin protocol run in the installed Production interpreter under SSH."""

import hashlib
import http.client
import json
import os
import re
import signal
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

ROOT = Path("/opt/os_organism")
AGENT = ROOT / "device-agent"
DEV = Path("/opt/os_organism-dev/device-agent")
PROD_UNIT = "os-device-agent"
DEV_UNIT = "os-device-agent-dev"
CTL = "/usr/bin/systemctl"


class Refusal(ValueError):
    """Only fixed operator diagnostics may cross the wire."""


def require(condition, reason):
    if not condition:
        raise Refusal(reason)


def document(raw):
    def unique(pairs):
        doc = dict(pairs)
        require(len(doc) == len(pairs), "duplicate evidence")
        return doc

    return json.loads(raw, object_pairs_hook=unique)


def command(*argv):
    return subprocess.check_output(argv, text=True, timeout=10).strip()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def installed(root, name):
    current = root / "current"
    active = current.resolve(strict=True)
    require(current.is_symlink() and active.parent == root / "releases", "unexpected installation")
    manifest = active / name
    doc = document(manifest.read_bytes())
    files = {}
    for entry in doc["files"]:
        path = active / entry["path"]
        require(path.resolve(strict=True) == path and path.is_relative_to(active)
                and ".." not in path.parts and digest(path) == entry["sha256"]
                and path not in files, "installed file mismatch")
        files[path] = entry["sha256"]
    require(files, "empty installation")
    if root == AGENT:
        require(Path(sys.prefix).resolve() == active / "venv", "inactive interpreter")
        require(doc["release_id"] == active.name == "agent-1.0.29-" + doc["agent_payload_id"][:12]
                and doc["agent"] == dict(version="1.0.29", platform="linux", target_type="dgx_spark"),
                "wrong Production release")
        require({p for p in (active / "app").rglob("*") if p.is_file() and "__pycache__" not in p.parts}
                == {p for p in files if p.is_relative_to(active / "app")}, "unexpected Agent files")
        if sys.path[0] != str(active):
            sys.path.insert(0, str(active))
        from app.core._asset_intake import content_id

        require(content_id((p.relative_to(active).as_posix(), h.encode()) for p, h in files.items())
                == doc["agent_payload_id"], "payload mismatch")
    else:
        from app.core._asset_intake import content_id

        require(doc["client_id"] == "internal_2" and doc["profile_bundle_id"] == active.name
                and content_id((p.name, p.read_bytes()) for p in files) == active.name
                and {p for p in active.rglob("*") if p.is_file()} == set(files) | {manifest},
                "profile mismatch")
    return doc, digest(manifest)


def unit(name, account):
    dev = name == DEV_UNIT
    base = DEV if dev else AGENT
    props = ("LoadState,ActiveState,SubState,UnitFileState,Restart,MainPID,ControlPID,ControlGroup,"
             "NeedDaemonReload,User,Group,WorkingDirectory,ExecStart,FragmentPath,DropInPaths,InvocationID")
    data = dict(line.split("=", 1) for line in command(CTL, "show", "--all", name + ".service",
                                                      "--property=" + props).splitlines())
    require(data["LoadState"] == "loaded" and data["NeedDaemonReload"] == "no"
            and not data["DropInPaths"] and data["ControlPID"] == "0"
            and data["UnitFileState"] == ("disabled" if dev else "enabled")
            and data["Restart"] == ("no" if dev else "always")
            and data["User"] == account and data["WorkingDirectory"] == str(base / "current"),
            "unexpected service policy")
    bind = "127.0.0.1" if dev else "0.0.0.0"
    executable = str(base / "current/venv/bin/uvicorn")
    match = re.search(r"argv\[\]=" + re.escape(executable + " app.main:app --host " + bind)
                      + r" --port ([0-9]+)(?: --loop [\w$]+)? ;", data["ExecStart"])
    require(match and (dev or match[1] == "8000"), "unexpected service command")
    port = int(match[1])
    require(0 < port <= 65535, "service port")
    pid = int(data["MainPID"])
    group = Path("/sys/fs/cgroup/system.slice") / (name + ".service")
    if pid:
        proc = Path("/proc") / str(pid)
        args = (proc / "cmdline").read_bytes().decode().strip("\0").split("\0")
        require((data["ActiveState"], data["SubState"]) == ("active", "running")
                and data["ControlGroup"] == "/system.slice/" + name + ".service"
                and (proc / "cwd").resolve(strict=True) == (base / "current").resolve(strict=True)
                and args[1:7] == [executable, "app.main:app", "--host", bind, "--port", str(port)]
                and data["InvocationID"], "wrong service process")
    else:
        require((data["ActiveState"], data["SubState"]) == ("inactive", "dead"), "unit not down")
    try:
        members = (group / "cgroup.procs").read_text().split()
        require(not any(child.is_dir() for child in group.iterdir()), "nested service cgroup")
    except FileNotFoundError:
        group.parent.stat()
        require(group not in group.parent.iterdir(), "incomplete cgroup")
        members = []
    require(members == ([str(pid)] if pid else []), "residual service processes")
    fragment = Path(data["FragmentPath"])
    require(fragment == Path("/etc/systemd/system") / (name + ".service")
            and fragment.resolve(strict=True) == fragment, "unexpected service file")
    policy = [digest(fragment), data["Group"], port]
    return pid, data["InvocationID"] if pid else "", policy


def check_workers(allowed):
    # PL also drains other accounts, queues and dormant dispatchers. Process
    # inspection can disprove that handoff, never establish it by itself.
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal() or int(proc.name) in allowed:
            continue
        try:
            if proc.stat().st_uid != os.geteuid():
                continue
            args = (proc / "cmdline").read_bytes().replace(b"\0", b" ")
        except (FileNotFoundError, ProcessLookupError):
            continue
        require(not re.search(rb"(/opt/os_organism(?:-dev)?/|os-device-agent|\.os_organism-deploy|"
                              rb"activate\.sh|app\.main:app|\b(?:scp|sftp-server|internal-sftp|rsync|docker|uvicorn)\b)", args),
                "possible residual worker or transfer")


def services(account):
    require(not command(CTL, "list-jobs", "--no-legend", "--no-pager"), "pending jobs")
    prod, dev = unit(PROD_UNIT, account), unit(DEV_UNIT, account)
    require(not (prod[0] and dev[0]), "simultaneous Agents")
    check_workers({os.getpid(), prod[0], dev[0]})
    listeners = command("/usr/bin/ss", "-Hlnpt").splitlines()
    for port in {8000, dev[2][-1]}:
        rows = [line for line in listeners if line.split()[3].endswith(":" + str(port))]
        owner = next((u for u in (prod, dev) if u[0] and u[2][-1] == port), None)
        if owner:
            host = "0.0.0.0" if owner is prod else "127.0.0.1"
            require(len(rows) == 1 and rows[0].split()[3] == f"{host}:{port}"
                    and re.findall(r"pid=(\d+)", rows[0]) == [str(owner[0])], "wrong listener")
        else:
            require(not rows, "residual listener")
    return prod, dev


def get(route):
    conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=12)
    try:
        conn.request("GET", route)
        reply = conn.getresponse()
        raw = reply.read(65537)
        require(reply.status == 200 and len(raw) <= 65536, "Agent response")
        return document(raw)
    finally:
        conn.close()


def summary(state):
    def label(value, choices):
        return value if type(value) is str and value in choices else "UNKNOWN"

    trial = state.get("trial")
    return dict(trial=label(trial.get("state") if isinstance(trial, dict) else None, ("EMPTY", "ASSIGNED")),
                occupancy=label(state.get("occupancy"), ("FREE", "PRODUCTIVE", "TRIAL", "OLLAMA", "CONFLICT", "PENDING")),
                ollama=label(state.get("ollama"), ("INACTIVE", "ACTIVE", "ABSENT", "PENDING")),
                complete=state.get("live_complete") is True,
                live=len(state["live"]) if isinstance(state.get("live"), list) else None)


def vacant(state):
    operations = dict(productive=["heavy.start.bound", "heavy.stop.expected_instance"],
                      trial=["heavy.stop.expected_instance", "heavy.start.bound", "trial.describe"],
                      service=["ollama.start.exclusive", "ollama.stop", "ollama.status", "ollama.models"],
                      workload=["workload.observe"])
    empty = dict(state="EMPTY", session_id=None, bundle_id=None, profile_id=None,
                 profile_revision=None, expected_launch=None)
    require(state.get("version") == 2 and state.get("operations") == operations, "runtime operations mismatch")
    require(state.get("trial") == empty, "Production slot not proven EMPTY")
    require(state.get("ollama") == "INACTIVE", "Ollama not proven inactive")
    require(state.get("live_complete") is True and state.get("live") == [], "incomplete or occupied inventory")
    require(state.get("occupancy") == "FREE", "Device not FREE")


def responder(expected, facts):
    health = get("/health")
    require(health["status"] == "healthy" and health["version"] == "1.0.29"
            and get("/info") == expected, "wrong Production responder")
    state = get("/runtime/v2/state")
    facts["inventory"] = summary(state)
    vacant(state)


def installation(request, units):
    identity = document((AGENT / "config/identity.json").read_bytes())
    require(identity == request["identity"], "wrong Device")
    release, code = installed(AGENT, "release-manifest.json")
    bundle, profiles = installed(ROOT / "profiles", "profile-manifest.json")
    info = dict(identity, agent_version="1.0.29", platform="linux", target_type="dgx_spark",
                release_id=release["release_id"], profile_bundle_id=bundle["profile_bundle_id"],
                profile_bundle_version=bundle["bundle_version"])
    require(release["agent_payload_id"] == request["payload"], "unexpected payload")
    if units:
        require(units[0][2][1] == request["group"], "Production group changed")
    return dict(machine=Path("/etc/machine-id").read_text().strip(), info=info, payload=release["agent_payload_id"],
                environment=digest(AGENT / "config/agent.env"),
                code=code, profiles=profiles, units=[u[2] for u in units])


def no_development():
    # An inactive unit does not prove absence of an installed generation,
    # a Trial slot, a staged writer, or a pending activation.
    try:
        DEV.parent.lstat()
    except FileNotFoundError:
        return True
    return DEV.parent.resolve(strict=True) == DEV.parent and not any(DEV.parent.iterdir())


def installed_survey():
    from app.core.resolver import runtime_state

    return runtime_state().model_dump(mode="json")


def observe(request):
    facts = dict(state="UNKNOWN", inventory=summary({}), blockers=[])
    account = request["account"]
    before = ()
    try:
        before = services(account)
        prod, dev = before
        facts.update(state="PRODUCTION" if prod[0] else "DEVELOPMENT" if dev[0] else "DOWN",
                     process=list((prod if prod[0] else dev)[:2]),
                     boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip())
    except Refusal as exc:
        facts["blockers"].append(str(exc))
    except Exception:
        facts["blockers"].append("service evidence unavailable")
    stage = "Development evidence unavailable"
    try:
        facts["development"] = "UNBOUND" if not before or dev[0] or not no_development() else "ABSENT"
        if facts["development"] != "ABSENT":
            facts["blockers"].append("F2 generation and F3 drain unverified")
        stage = "Production installation unavailable"
        original = installation(request, before)
        facts["original"] = original
        stage = "Production inventory unavailable"
        if before and prod[0]:
            responder(original["info"], facts)
        else:
            state = installed_survey()
            facts["inventory"] = summary(state)
            vacant(state)
        stage = "unstable service evidence"
        if before:
            require(services(account) == before and installation(request, before) == original
                    and (facts["development"] != "ABSENT" or no_development()), "service changed")
    except Refusal as exc:
        facts["blockers"].append(str(exc))
    except Exception:
        facts["blockers"].append(stage)
    return facts


def read():
    header = sys.stdin.buffer.read(4)
    size = int.from_bytes(header, "big")
    require(len(header) == 4 and 0 < size <= 65536, "missing instruction")
    raw = sys.stdin.buffer.read(size)
    require(len(raw) == size, "short frame")
    return document(raw)


def send(value):
    raw = json.dumps(value).encode()
    sys.stdout.buffer.write(len(raw).to_bytes(4, "big") + raw)
    sys.stdout.buffer.flush()


@contextmanager
def activation_lock():
    from app.core import profile_inventory as inventory

    with ExitStack() as stack:
        inventory._read_lock(stack, AGENT / ".deploy.lock", lambda: inventory._directory(AGENT))
        yield


def connected():
    import select

    poller = select.poll()
    poller.register(0, select.POLLIN | select.POLLHUP | select.POLLERR | select.POLLRDHUP)
    require(not poller.poll(0), "lost or unexpected input before dispatch")


def transition(request, before, action, outer):
    predecessor, verb, name = {
        "open": ("PRODUCTION", "stop", PROD_UNIT),
        "close": ("DOWN", "start", PROD_UNIT),
    }[action]
    require(not before["blockers"] and before["development"] == "ABSENT"
            and before["state"] == predecessor and observe(request) == before, "stale predecessor")
    with activation_lock():
        current = services(request["account"])
        expected = [[0, ""], [0, ""]]
        expected[0] = before["process"]
        require([list(u[:2]) for u in current] == expected
                and no_development() and installation(request, current) == before["original"], "service changed")
        connected()
        # sudo closes extra descriptors. Preserve the outer flock on stdin.
        subprocess.run(["/usr/bin/sudo", "-n", CTL, verb, name], stdin=outer,
                       stdout=subprocess.DEVNULL, check=True, timeout=60)
    # runtime_state takes .deploy.lock itself, including via HTTP.
    if action == "close":
        for _ in range(30):
            try:
                get("/health")
                break
            except ConnectionRefusedError:
                time.sleep(1)
    after = observe(request)
    if after["blockers"]:
        return after
    require(after["state"] == ("PRODUCTION" if action == "close" else "DOWN")
            and after["original"] == before["original"] and after["boot"] == before["boot"],
            "unconfirmed transition")
    return after


def main():
    import fcntl
    import pwd

    signal.alarm(210)
    request = read()
    require(pwd.getpwuid(os.geteuid()).pw_name == request["account"], "wrong SSH account")
    outer = os.open(ROOT, os.O_DIRECTORY | os.O_RDONLY)
    fcntl.flock(outer, fcntl.LOCK_EX | fcntl.LOCK_NB)
    before = observe(request)
    send(before)
    # No pre-queued action. A disconnected observer cannot dispatch later.
    action = read()
    if action == "confirm":
        send(observe(request))
    elif action != "observe":
        send(transition(request, before, action, outer))


if __name__ == "__main__":
    try:
        main()
    except Refusal as exc:
        send(dict(terminal=True, blockers=[str(exc)]))
    except BlockingIOError:
        send(dict(terminal=True, blockers=["Device exclusion busy"]))
    except Exception:
        send(dict(terminal=True, blockers=["Device exchange or control failed"]))
