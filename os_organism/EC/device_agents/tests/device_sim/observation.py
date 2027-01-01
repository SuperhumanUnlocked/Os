
# Appended to the supervisor copy only in the WSL fixture.
import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.parent
AGENT = ROOT / "agent"


def _running():
    lines = (ROOT / "trace.txt").read_text().splitlines()
    if (ROOT / "survivor").exists() and any("systemctl start" in line for line in lines):
        return True
    return AGENT.joinpath("current").exists() and not (lines and "systemctl stop" in lines[-1])


def unit(name, account):
    return (42 if _running() else 0, "fixture", ["unit", "fixture", 8000])


def command(exe, *args):
    if args[:1] == ("show",):
        if args[-1] == "--property=SystemState,NJobs":
            return "SystemState=running\nNJobs=0"
        assert args[-2:] == ("docker.service", "docker.socket")
        return "\n\n".join(f"Id={name}\nJob=0\nNames={name}\nLoadState=loaded\nNeedDaemonReload=no\n"
                           "ActiveState=active\nSubState=running" for name in args[-2:])
    if exe.endswith("/ss") and _running():
        return "LISTEN 0 1 0.0.0.0:8000 *:* pid=42"
    return ""


def get(route, **kwargs):
    port = int((ROOT / "port").read_text())
    with urllib.request.urlopen("http://127.0.0.1:" + str(port) + route, timeout=4) as reply:
        return json.load(reply)
