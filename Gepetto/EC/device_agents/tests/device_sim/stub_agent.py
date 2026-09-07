#!/usr/bin/env python3
# ---
# Header_Standard: "V1.4"
# Title: "Device Agent HTTP Stub"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents.Tests"
# FilePath: "Gepetto/EC/device_agents/tests/device_sim/stub_agent.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Stdlib HTTP stub standing in for the device agent's /info and /resolve while
#   activate.sh --mode profiles is exercised. Behaviour comes from a JSON file so
#   the test states what the agent says, not how the stub says it.
# DocID: "da-stub-agent-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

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
        if self.path != "/info" or info is None:
            self._send(404, {"detail": "not found"})
            return
        self._send(200, info)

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
