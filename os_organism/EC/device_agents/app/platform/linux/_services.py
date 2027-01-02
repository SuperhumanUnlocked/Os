"""Scoped systemd evidence shared by the installed Agent and standalone supervisor."""

import os
import subprocess

CTL = "/usr/bin/systemctl"
PROD = "os-device-agent.service"
DEV = "os-device-agent-dev.service"
BASE = "Id Names LoadState NeedDaemonReload ActiveState SubState Job"
TARGETS = ("shutdown.target", "reboot.target", "poweroff.target", "halt.target", "kexec.target")
UNITS = (PROD, DEV, "docker.service", "docker.socket", "containerd.service", "ollama.service", *TARGETS)


class Uncertain(ValueError):
    def __init__(self, unit, field):
        self.unit, self.field = unit, field
        super().__init__(f"systemd {unit} {field}")


def command(*argv):
    result = subprocess.run(argv, capture_output=True, text=True, timeout=10, check=True,
                            env={"LC_ALL": "C", "SYSTEMD_COLORS": "0", "SYSTEMD_PAGER": "cat"})
    if result.stderr:
        raise ValueError("service probe")
    return result.stdout.strip()


def properties(command, fields, *names):
    owners = names or ("manager",)
    try:
        text = command(CTL, "show", "--all", "--no-pager", "--property=" + fields.replace(" ", ","), *names)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise Uncertain(owners[0] if len(owners) == 1 else "batch", "probe") from None
    blocks = text.split("\n\n")
    if len(blocks) != len(owners):
        raise Uncertain("batch", "records")
    records = []
    for name, block in zip(owners, blocks):
        data = {}
        for line in block.splitlines():
            key, sep, value = line.partition("=")
            if not sep or key not in fields.split() or key in data:
                raise Uncertain(name, key if key in fields.split() else "record")
            data[key] = value
        for key in fields.split():
            if key not in data:
                raise Uncertain(name, key)
        records.append(data)
    return records


def check(command, *, optional=False, development=False, failed=False, serving=False):
    # Job belongs to the resolved unit, irrespective of the initiator or alias.
    # Never enumerate the manager's transaction or follow unrelated edges.
    manager, = properties(command, "SystemState")
    if manager["SystemState"] not in ("starting", "running", "degraded"):
        raise Uncertain("manager", "SystemState")
    try:
        os.lstat("/run/systemd/shutdown/scheduled")
    except FileNotFoundError:
        pass
    except OSError:
        raise Uncertain("manager", "scheduled") from None
    else:
        raise Uncertain("manager", "scheduled")
    aliases = set()
    records = properties(command, BASE, *UNITS)
    for name, data in zip(UNITS, records):
        def expect(key, allowed):
            if data[key] not in allowed:
                raise Uncertain(name, key)

        expect("Id", (name,))
        names = data["Names"].split()
        if name not in names or aliases.intersection(names) or len(names) != len(set(names)):
            raise Uncertain(name, "Names")
        aliases.update(names)
        expect("Job", ("", "0"))
        expect("NeedDaemonReload", ("no",))
        absent = optional and name in (DEV, "ollama.service") and data["LoadState"] == "not-found"
        if not absent:
            expect("LoadState", ("loaded",))
        if name in TARGETS or absent or (name == DEV and optional) or (name == PROD and development):
            states = {"inactive": ("dead",)}
        elif name == "docker.socket":
            states = {"active": ("listening", "running")}
        elif name == DEV and failed:
            states = {"failed": ("failed",)}
        elif (name == PROD and not serving) or (name == DEV and not development) or (
                name == "ollama.service" and development):
            states = {"active": ("running",), "inactive": ("dead",)}
        elif name == "ollama.service":
            states = {"inactive": ("dead",)}
        else:
            states = {"active": ("running",)}
        expect("ActiveState", states)
        expect("SubState", states[data["ActiveState"]])
    if all(row["ActiveState"] == "active" for row in records[:2]):
        raise Uncertain(DEV, "ActiveState")
    return records
