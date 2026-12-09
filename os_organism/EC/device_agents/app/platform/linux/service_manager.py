"""
---
Header_Standard: "V1.4"
Title: "Linux Service Manager"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "os_organism.EC.DeviceAgents"
FilePath: "os_organism/EC/device_agents/app/platform/linux/service_manager.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  systemctl touchpoints for OS-native service lifecycle (start/stop/status),
  extracted from the runtime API. Each returns the raw CompletedProcess; the
  API layer owns HTTP/error mapping. Subprocess I/O is injectable.
DocID: "da-service-manager-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "system:systemctl"
---
"""

import subprocess

# sudo start/stop are privileged and slower; is-active is an unprivileged read.
ACTION_TIMEOUT_SEC = 30
STATUS_TIMEOUT_SEC = 10


def start_service(name: str, runner=subprocess.run) -> subprocess.CompletedProcess:
    """`sudo systemctl start <name>` — returns the raw CompletedProcess."""
    return runner(
        ["sudo", "systemctl", "start", name],
        capture_output=True,
        text=True,
        timeout=ACTION_TIMEOUT_SEC,
    )


def stop_service(name: str, runner=subprocess.run) -> subprocess.CompletedProcess:
    """`sudo systemctl stop <name>` — returns the raw CompletedProcess."""
    return runner(
        ["sudo", "systemctl", "stop", name],
        capture_output=True,
        text=True,
        timeout=ACTION_TIMEOUT_SEC,
    )


def service_status(name: str, runner=subprocess.run) -> subprocess.CompletedProcess:
    """`systemctl is-active <name>` — no sudo — returns the raw CompletedProcess."""
    return runner(
        ["systemctl", "is-active", name],
        capture_output=True,
        text=True,
        timeout=STATUS_TIMEOUT_SEC,
    )
