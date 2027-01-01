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

if __package__:
    from . import _development as development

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
    result = subprocess.run(argv, capture_output=True, text=True, timeout=10, check=True,
                            env={"LC_ALL": "C", "SYSTEMD_COLORS": "0", "SYSTEMD_PAGER": "cat"})
    require(not result.stderr, "uncertain service probe")
    return result.stdout.strip()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def installed(root, name, *, offline=False):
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
        require(offline or Path(sys.prefix).resolve() == active / "venv", "inactive interpreter")
        require(doc["release_id"] == active.name == "agent-1.0.29-" + doc["agent_payload_id"][:12]
                and doc["agent"] == dict(version="1.0.29", platform="linux", target_type="dgx_spark"),
                "wrong Production release")
        require({p for p in (active / "app").rglob("*") if p.is_file() and "__pycache__" not in p.parts}
                == {p for p in files if p.is_relative_to(active / "app")}, "unexpected Agent files")
        if not offline and sys.path[0] != str(active):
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


_LAUNCH = ("InvocationID,ExecMainPID,ExecMainStartTimestampMonotonic,"
           "ExecMainExitTimestampMonotonic,Result,ExecMainCode,ExecMainStatus")


def launch(since, expected=None):
    props = "ActiveState,SubState,MainPID," + _LAUNCH
    data = dict(line.split("=", 1) for line in command(
        CTL, "show", "--all", DEV_UNIT + ".service", "--property=" + props).splitlines())
    identity = (int(data["ExecMainPID"]), data["InvocationID"], int(data["ExecMainStartTimestampMonotonic"]))
    require(identity[0] > 0 and re.fullmatch("[a-f0-9]{32}", identity[1])
            and since <= identity[2] <= time.monotonic_ns() // 1000
            and (expected is None or expected == identity), "unknown Development invocation")
    if data["ActiveState"] == "failed":
        require(terminal(data, identity), "uncertain Development exit")
        return identity, True
    require(data["ActiveState"] == "active" and data["SubState"] == "running"
            and int(data["MainPID"]) == identity[0], "unresolved Development start")
    return identity, False


def terminal(data, identity):
    return (data["ActiveState"] == data["SubState"] == "failed" and data["MainPID"] == "0"
            and data["Result"] == "exit-code" and data["ExecMainCode"] == "1"
            and 0 < int(data["ExecMainStatus"]) <= 255
            and (int(data["ExecMainPID"]), data["InvocationID"],
                 int(data["ExecMainStartTimestampMonotonic"])) == identity
            and identity[2] <= int(data["ExecMainExitTimestampMonotonic"]) <= time.monotonic_ns() // 1000)


def unit(name, account, failed=None, *, supervising=False):
    dev = name == DEV_UNIT
    base = DEV if dev else AGENT
    props = ("LoadState,ActiveState,SubState,UnitFileState,Restart,MainPID,ControlPID,ControlGroup,"
             "NeedDaemonReload,User,Group,WorkingDirectory,ExecStart,FragmentPath,DropInPaths,InvocationID")
    if failed:
        props += "," + _LAUNCH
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
    prefix = r"argv\[\]=/usr/bin/env -i [^;]+ " if dev else r"argv\[\]="
    match = re.search(prefix + re.escape(executable + " app.main:app --host " + bind)
                      + r" --port ([0-9]+)(?: --loop [\w$]+)? ;", data["ExecStart"])
    require(match and match[1] == ("8001" if dev else "8000"), "unexpected service command")
    port = int(match[1])
    require(0 < port <= 65535, "service port")
    pid = int(data["MainPID"])
    group = Path("/sys/fs/cgroup/system.slice") / (name + ".service")
    if failed:
        require(dev and terminal(data, failed), "failed invocation changed")
        try:
            (Path("/proc") / str(failed[0])).stat()
        except FileNotFoundError:
            pass
        else:
            raise Refusal("failed PID still present")
    if pid:
        proc = Path("/proc") / str(pid)
        args = (proc / "cmdline").read_bytes().decode().strip("\0").split("\0")
        require((proc / "exe").resolve(strict=True) == (base / "current/venv/bin/python").resolve(strict=True),
                "wrong service executable")
        require((data["ActiveState"], data["SubState"]) == ("active", "running")
                and data["ControlGroup"] == "/system.slice/" + name + ".service"
                and (proc / "cwd").resolve(strict=True) == (base / "current").resolve(strict=True)
                and args[1:7] == [executable, "app.main:app", "--host", bind, "--port", str(port)]
                and data["InvocationID"], "wrong service process")
    elif not failed:
        require((data["ActiveState"], data["SubState"]) == ("inactive", "dead"), "unit not down")
    try:
        members = (group / "cgroup.procs").read_text().split()
        require(not any(child.is_dir() for child in group.iterdir()), "nested service cgroup")
    except FileNotFoundError:
        group.parent.stat()
        require(group not in group.parent.iterdir(), "incomplete cgroup")
        members = []
    if dev and pid and supervising and len(members) == 2 and str(pid) in members:
        child, = [p for p in members if p != str(pid)]
        proc = Path("/proc") / child
        require((proc / "cmdline").read_bytes().endswith(b"-B\0-m\0app.platform.linux._trial_runner\0")
                and (proc / "cwd").resolve(strict=True) == (DEV / "current").resolve(strict=True)
                and (proc / "exe").resolve(strict=True) == (DEV / "current/venv/bin/python").resolve(strict=True),
                "unexpected service child")
    else:
        require(members == ([str(pid)] if pid else []), "residual service processes")
    fragment = Path(data["FragmentPath"])
    require(fragment == Path("/etc/systemd/system") / (name + ".service")
            and fragment.resolve(strict=True) == fragment, "unexpected service file")
    policy = [digest(fragment), data["Group"], port]
    return pid, data["InvocationID"] if pid else "", policy


def check_workers(allowed, *, supervising=False):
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
        if supervising and args.endswith(b" -B -m app.platform.linux._trial_runner "):
            require((proc / "cwd").resolve(strict=True) == (DEV / "current").resolve(strict=True)
                    and (proc / "exe").resolve(strict=True) == (DEV / "current/venv/bin/python").resolve(strict=True),
                    "foreign supervisor")
            continue
        require(not re.search(rb"(/opt/os_organism(?:-dev)?/|os-device-agent|\.os_organism-deploy|"
                              rb"activate\.sh|app\.main:app|\b(?:scp|sftp-server|internal-sftp|rsync|docker|uvicorn)\b)", args),
                "possible residual worker or transfer")


# systemd has already expanded the transaction. Ordering and a target's
# Wants are not pending operations on every member. Check the actual jobs,
# canonical names, propagation and deferred actions under the G3 writer drain.
_UNIT = r"[A-Za-z0-9_@.:-]+(?:\\x[0-9a-f]{2}[A-Za-z0-9_@.:-]*)*\.[a-z]+"
_PROTECTED = re.compile(
    r"(?i)(?:^|[^a-z0-9])(?:os[-_]device[-_]agent|os_organism|docker[d]?|containerd|"
    r"ollama|vllm|nvidia-cuda-mps|nvidia-smi|ctr|runc|nerdctl|podman|uvicorn|systemctl|loginctl|"
    r"shutdown|reboot|poweroff|halt|kexec|soft-reboot|"
    r"sleep|suspend|hibernate|hybrid-sleep|rescue|emergency|umount|exit|ctrl-alt-del|"
    r"sshd?|runlevel[016])(?:[^a-z0-9]|$)")
_BASE = "Id Names LoadState NeedDaemonReload ActiveState SubState Job"
_EDGES = ("Conflicts ConflictedBy BoundBy RequiredBy ConsistsOf PropagatesStopTo "
          "PropagatesReloadTo BindsTo PartOf Requisite Requires Wants")
_ACTIONS = "FailureAction SuccessAction JobTimeoutAction StartLimitAction"
_DEFERRED = "OnFailure OnSuccess Triggers"
_EXEC = "ExecCondition ExecStartPre ExecStart ExecStartPost ExecReload ExecStop ExecStopPost"


def _properties(fields, *names):
    text = command(CTL, "show", "--all", "--no-pager", "--property=" + fields.replace(" ", ","), *names)
    records = []
    for block in text.split("\n\n"):
        data = {}
        for line in block.splitlines():
            key, sep, value = line.partition("=")
            require(sep and key in fields.split() and key not in data, "ambiguous systemd property")
            data[key] = value
        require(set(fields.split()) - data.keys() <= set(_EXEC.split()), "missing systemd property")
        records.append(data)
    require(len(records) == (len(names) or 1), "incomplete systemd evidence")
    return records


def _units(value):
    names = value.split()
    require(len(set(names)) == len(names) and all(re.fullmatch(_UNIT, n) for n in names),
            "invalid systemd names")
    return set(names)


def _sensitive(value):
    return _PROTECTED.search(re.sub(r"\\x([a-fA-F0-9]{2})", lambda m: chr(int(m[1], 16)), value))


def _unrelated(data, verb, state):
    name = data["Id"]
    require(not _sensitive(data["Names"]) and name.endswith((".service", ".target", ".slice")),
            "protected or unresolved job")
    require(all(data[key] == "none" for key in _ACTIONS.split())
            and not any(data[key] for key in _DEFERRED.split()), "deferred systemd action")
    for key in _EDGES.split():
        # Normal boot units conflict with shutdown. Starting one cannot
        # initiate shutdown through that negative dependency.
        for other in _units(data[key]):
            if (verb == "start" and name.endswith(".target") and key in ("Requires", "Wants")
                    and other.endswith((".service", ".socket"))):
                continue
            if key in ("Conflicts", "ConflictedBy") and other in {
                    "shutdown.target", "rescue.target", "rescue.service", "emergency.target", "emergency.service"}:
                continue
            require(not _sensitive(other), "indirect service transition")
    active = data["ActiveState"]
    if verb == "start" and state == "waiting":
        require(data["SubState"] in ("dead", "failed"), "inconsistent waiting unit")
    require(data["SubState"] and (
        (verb == "start" and active in (("inactive", "failed") if state == "waiting" else ("activating",)))
        or (verb == "stop" and active == ("active" if state == "waiting" else "deactivating"))
        or (verb == "reload" and active == ("active" if state == "waiting" else "reloading"))
        or (verb == "restart" and active in ("active", "deactivating", "activating"))),
        "inconsistent job state")
    if name.endswith(".service"):
        require(data.get("ExecStart") and re.fullmatch(
            r"/(?:usr/)?lib/systemd/system/[A-Za-z0-9_@.:-]+\.service", data["FragmentPath"])
            and all(path.startswith(("/usr/lib/systemd/system/", "/lib/systemd/system/"))
                    for path in data["DropInPaths"].split()), "unknown service command")
        for key in _EXEC.split():
            value = data.get(key)
            if value:
                require(re.match(r"^\{ path=/(?:usr/)?(?:s?bin|lib(?:exec)?)/[\w./+-]+ ; argv\[\]=", value)
                        and value.endswith(" }") and "/../" not in value and not _sensitive(value)
                        and not re.search(r"/(?:ba|da|z)?sh |/(?:env|python[\d.]*|perl|sudo|busctl) ", value),
                        "unresolved service effect")


def _queue():
    jobs = {}
    ids = set()
    for row in command(CTL, "list-jobs", "--no-legend", "--no-pager", "--full", "--plain").splitlines():
        parts = row.split()
        require(len(parts) == 4, "malformed systemd job")
        number, name, verb, state = parts
        require(re.fullmatch("[1-9][0-9]{0,9}", number) and int(number) < 2**32 and number not in ids
                and re.fullmatch(_UNIT, name) and not name.startswith("-") and name not in jobs
                and state in ("waiting", "running"), "ambiguous systemd job")
        jobs[name] = (number, verb, state)
        ids.add(number)
    return jobs


def _snapshot():
    jobs = _queue()
    manager, = _properties("SystemState NJobs")
    require(manager["NJobs"] == str(len(jobs)) and manager["SystemState"] in ("starting", "running", "degraded"),
            "unstable system manager")
    docker = {"docker.service": ("running",), "docker.socket": ("running", "listening")}
    require(not jobs.keys() & docker.keys(), "pending Docker job")
    fields = " ".join((_BASE, _EDGES, _ACTIONS, _DEFERRED, "FragmentPath DropInPaths", _EXEC))
    records = _properties(_BASE, *docker)
    if jobs:
        records.extend(_properties(fields, *jobs))
    aliases = set()
    for name, data in zip([*docker, *jobs], records, strict=True):
        names = _units(data["Names"])
        require(data["Id"] == name and name in names and not aliases.intersection(names)
                and data["LoadState"] == "loaded" and data["NeedDaemonReload"] == "no",
                "unresolved unit identity")
        aliases.update(names)
        if name in docker:
            require(data["Job"] in ("", "0") and data["ActiveState"] == "active" and data["SubState"] in docker[name],
                    "Docker service or socket unavailable")
        else:
            require(data["Job"] == jobs[name][0], "inconsistent unit job")
            _unrelated(data, *jobs[name][1:])
    return jobs, manager, records


def check_jobs():
    try:
        proof = _snapshot()
        require(_snapshot() == proof and _queue() == proof[0], "systemd evidence changed")
        return proof[0]
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        if isinstance(exc, Refusal):
            raise
        raise Refusal("systemd evidence unavailable") from None


def services(account, failed=None, *, evidence=None):
    jobs = check_jobs()
    if evidence is not None:
        evidence["unrelated_jobs"] = len(jobs)
        evidence["queue"] = hashlib.sha256(json.dumps(jobs, sort_keys=True).encode()).hexdigest()
    prod = unit(PROD_UNIT, account)
    dev = unit(DEV_UNIT, account, failed) if failed else unit(DEV_UNIT, account)
    require(not (prod[0] and dev[0]), "simultaneous Agents")
    check_workers({os.getpid(), prod[0], dev[0]})
    listeners = command("/usr/bin/ss", "-Hlnpt").splitlines()
    for port in {8000, dev[2][-1]}:
        rows = [line for line in listeners if line.split()[3].endswith(":" + str(port))]
        owner = next((u for u in (prod, dev) if u[0] and u[2][-1] == port), None)
        if owner:
            require(rows or owner is prod, "Development listener pending")
            host = "0.0.0.0" if owner is prod else "127.0.0.1"
            require(len(rows) == 1 and rows[0].split()[3] == f"{host}:{port}"
                    and re.findall(r"pid=(\d+)", rows[0]) == [str(owner[0])], "wrong listener")
        else:
            require(not rows, "residual listener")
    return prod, dev


def get(route, *, development=False, startup=False):
    conn = http.client.HTTPConnection("127.0.0.1", 8001 if development else 8000, timeout=12)
    try:
        conn.request("GET", route)
        reply = conn.getresponse()
        raw = reply.read(65537)
        require(reply.status == 200 and len(raw) <= 65536, "Agent response")
        if startup:
            require(reply.headers.get_all("X-Os-Startup") == ["1"], "missing startup contract")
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


def vacant(state, *, development=False, mixed=False, profiles_only=False, optional_service=False):
    operations = dict(productive=["heavy.start.bound", "heavy.stop.expected_instance"],
                      trial=["heavy.stop.expected_instance", "heavy.start.bound", "trial.describe"],
                      service=["ollama.start.exclusive", "ollama.stop", "ollama.status", "ollama.models"],
                      workload=["workload.observe"])
    empty = dict(state="EMPTY", session_id=None, bundle_id=None, profile_id=None,
                 profile_revision=None, expected_launch=None)
    require(state.get("version") == 2 and state.get("operations") == operations, "runtime operations mismatch")
    require(state.get("trial") == empty or (profiles_only and state["trial"]["state"] == "ASSIGNED"),
            "Production slot not proven EMPTY")
    require(state.get("ollama") == "INACTIVE" or (optional_service and state["ollama"] == "ABSENT"),
            "Ollama not proven inactive")
    require(state.get("live_complete") is True and state.get("live") == [], "incomplete or occupied inventory")
    require(state.get("occupancy") == "FREE", "Device not FREE")


def responder(expected, facts):
    health = get("/health")
    require(health["status"] == "healthy" and health["version"] == "1.0.29"
            and get("/info") == expected, "wrong Production responder")
    state = get("/runtime/v2/state")
    facts["inventory"] = summary(state)
    vacant(state)


def installation(request, units, *, offline=False):
    identity = document((AGENT / "config/identity.json").read_bytes())
    require(identity == request["identity"], "wrong Device")
    release, code = installed(AGENT, "release-manifest.json", offline=offline)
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


def observe(request, failed=None):
    facts = dict(state="UNKNOWN", inventory=summary({}), blockers=[])
    account = request["account"]
    before = ()
    try:
        before = services(account, failed, evidence=facts)
        prod, dev = before
        facts.update(state="PRODUCTION" if prod[0] else "DEVELOPMENT" if dev[0] else "DOWN",
                     process=list((prod if prod[0] else dev)[:2]),
                     boot=development.boot_id())
    except Refusal as exc:
        facts["blockers"].append(str(exc))
    except Exception:
        facts["blockers"].append("service evidence unavailable")
    stage = "Development evidence unavailable"
    try:
        facts["development"] = "UNBOUND"
        stage = "Production installation unavailable"
        require(before, "service prerequisites unavailable")
        original = installation(request, before)
        facts["original"] = original
        stage = "Production inventory unavailable"
        if before and prod[0]:
            responder(original["info"], facts)
        else:
            state = installed_survey()
            facts["inventory"] = summary(state)
            vacant(state)
        stage = "Development evidence unavailable"
        facts["development"] = development.inspect(request, before)
        stage = "unstable service evidence"
        if before:
            final = {}
            require(services(account, failed, evidence=final) == before and final["queue"] == facts["queue"]
                    and installation(request, before) == original, "service changed")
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


def service(verb, name, outer):
    require(verb in ("start", "stop") and name in (PROD_UNIT, DEV_UNIT), "unknown service operation")
    connected()
    # sudo closes extra descriptors. Preserve the outer flock on stdin.
    subprocess.run(["/usr/bin/sudo", "-n", CTL, verb, name], stdin=outer,
                   stdout=subprocess.DEVNULL, check=True, timeout=60)


def transition(request, before, action, outer):
    predecessor, verb, name = {
        "open": ("PRODUCTION", "stop", PROD_UNIT),
        "close": ("DOWN", "start", PROD_UNIT),
    }[action]
    require(not before["blockers"] and before["development"] in ("ABSENT", "INACTIVE")
            and before["state"] == predecessor and observe(request) == before, "stale predecessor")
    with activation_lock():
        current = services(request["account"])
        expected = [[0, ""], [0, ""]]
        expected[0] = before["process"]
        development.audit(request)
        require([list(u[:2]) for u in current] == expected
                and installation(request, current) == before["original"], "service changed")
        service(verb, name, outer)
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

    signal.alarm(1500)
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
    elif action == "stage":
        request["candidate"] = read()
        size = int.from_bytes(sys.stdin.buffer.read(4), "big")
        require(0 < size <= development.LIMIT, "invalid archive length")
        raw = sys.stdin.buffer.read(size)
        require(len(raw) == size, "partial transfer")
        send(development.change(request, before, action, outer, raw))
    elif action in ("activate", "drain"):
        send(development.change(request, before, action, outer))
    elif action != "observe":
        send(transition(request, before, action, outer))


if __name__ == "__main__":
    import types

    development = types.ModuleType("development")
    exec(_DEVELOPMENT_SOURCE, development.__dict__)  # noqa: F821 - fixed companion embedded by channel()
    try:
        main()
    except Refusal as exc:
        send(dict(terminal=True, blockers=[str(exc)]))
    except BlockingIOError:
        send(dict(terminal=True, blockers=["Device exclusion busy"]))
    except Exception:
        send(dict(terminal=True, blockers=["Device exchange or control failed"]))
