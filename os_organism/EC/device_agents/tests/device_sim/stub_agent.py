#!/usr/bin/env python3

"""Stub agent for the activation tests.

Runs beside activate.sh inside the same (WSL) namespace, so bundle_verify.py's
real urllib code paths are the ones under test -- nothing is monkeypatched.

Config JSON:
    info              object returned by GET /info, or null for 404
    resolve_validated true | false | {"<profile_id>": bool, ...}

Writes the bound port to <port_file> once listening, and appends every resolved
profile_id to <calls_file> so the test can assert which profiles were checked.
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

CONFIG = json.loads(open(sys.argv[1], encoding="utf-8").read())
PORT_FILE = sys.argv[2]
CALLS_FILE = sys.argv[3]


def _validated(profile_id):
    rule = CONFIG.get("resolve_validated", True)
    if isinstance(rule, dict):
        return bool(rule.get(profile_id, True))
    return bool(rule)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body):
        payload = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        info = CONFIG.get("info")
        work = Path(PORT_FILE).parent
        agent = json.loads((work / "agent/current/release-manifest.json").read_bytes())
        profile = json.loads((work / "profiles/current/profile-manifest.json").read_bytes())
        if self.path == "/health":
            self._send(200, dict(status="healthy", version=agent["agent"]["version"]))
            return
        if self.path == "/runtime/v2/state":
            import fcntl

            with (work / "agent/.deploy.lock").open("rb") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._send(200, dict(version=2, live_complete=True, live=[], occupancy="FREE", ollama="INACTIVE",
                                     trial=dict(state="EMPTY", session_id=None, bundle_id=None, profile_id=None,
                                                profile_revision=None, expected_launch=None),
                                     operations=dict(productive=["heavy.start.bound", "heavy.stop.expected_instance"],
                                                     trial=["heavy.stop.expected_instance", "heavy.start.bound",
                                                            "trial.describe"],
                                                     service=["ollama.start.exclusive", "ollama.stop",
                                                              "ollama.status", "ollama.models"],
                                                     workload=["workload.observe"])))
            return
        if self.path != "/info" or info is None:
            self._send(404, {"detail": "not found"})
            return
        answer = json.loads((work / "agent/config/identity.json").read_bytes())
        answer.update(agent_version=agent["agent"]["version"], release_id=agent["release_id"],
                      platform="linux", target_type="dgx_spark", profile_bundle_version=profile["bundle_version"],
                      profile_bundle_id=profile["profile_bundle_id"])
        if profile["profile_bundle_id"] == json.loads((work / "spec.json").read_bytes())["bundle_id"]:
            answer.update(info)
        self._send(200, answer)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        try:
            request = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            request = {}
        profile_id = request.get("profile_id", "")
        with open(CALLS_FILE, "a", encoding="utf-8") as fh:
            fh.write(profile_id + "\n")
        ok = _validated(profile_id)
        self._send(200, {
            "validated": ok,
            "errors": [] if ok else [{"code": "NOT_VALIDATED", "message": "stub refusal"}],
        })


server = HTTPServer(("127.0.0.1", 0), Handler)
with open(PORT_FILE, "w", encoding="utf-8") as fh:
    fh.write(str(server.server_port))
server.serve_forever()
