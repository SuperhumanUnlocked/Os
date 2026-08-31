# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Test Builders"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Tests.Support"
# FilePath: "Gepetto/EC/bootstrap/tests/support.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Shared builders for the bootstrap decision-core suite: a synthetic config,
#   a passing preflight, and terse constructors for port/evidence observations.
#   Deliberately NOT conftest.py: a conftest is global test infrastructure to
#   the evidence planner and would broaden every future plan that touches it.
# DocID: "ec-bootstrap-test-support-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Bootstrap.Preflight"
# DependsOn: []
# ---

from __future__ import annotations

from typing import Any

from Gepetto.config.loader import _deep_merge, _hydrate_config
from Gepetto.config.models import RuntimeConfig

from Gepetto.EC.bootstrap.observations import (
    CampaignObservations,
    EvidenceObservation,
    PortObservation,
    PortUsabilityProof,
    ProcessObservation,
)
from Gepetto.EC.bootstrap.preflight import CheckStatus, PreflightCheck, PreflightResult

# Ports mirror the productive defaults so a reader can match a failing case to a
# real service without a lookup table. Nothing in the core depends on the values.
ACCESS_PORT = 8100
ROUTER_PORT = 8000
WORKERBEE_PORT = 8300
M2_PORT = 8200
CADDY_PORT = 8080


def make_config(**overrides: Any) -> RuntimeConfig:
    """A merged-config shape sufficient for every service fact placeholder."""
    config: dict[str, Any] = {
        "paths": {
            "caddy_bin": r"D:\repo\Gepetto\EC\caddy\runtime\caddy.exe",
            "caddyfile": r"D:\repo\Gepetto\EC\caddy\Caddyfile",
            "ui_root": r"D:\repo\Gepetto\EC\ui",
            "logs_dir": r"D:\repo\Gepetto\var\log",
            "data_dir": r"D:\repo\Gepetto\var\data",
        },
        "services": {
            "access": {"host": "127.0.0.1", "port": ACCESS_PORT},
            "router": {"host": "127.0.0.1", "port": ROUTER_PORT},
            "workerbee": {"host": "127.0.0.1", "port": WORKERBEE_PORT},
            "m2": {"host": "127.0.0.1", "port": M2_PORT},
            "caddy": {"host": "127.0.0.1", "port": CADDY_PORT},
        },
        "spark": {
            "host": "127.0.0.1",
            "endpoint": "http://127.0.0.1:8000",
            "timeout_ms": 5000,
            "agent_port": 8000,
            "health_defaults": {"backoff_sec": [1, 2], "timeout_sec": 30},
        },
        "ollama": {
            "endpoint": "http://127.0.0.1:11434",
            "health_url": "http://127.0.0.1:11434/api/tags",
        },
        "ui": {"open_browser": True},
        "_bundle_root": r"D:\repo\Gepetto",
    }
    return _hydrate_config(_deep_merge(config, overrides))


def make_context(config: RuntimeConfig | None = None) -> dict[str, Any]:
    """Resolution context: config plus the derived launch anchors."""
    context = (config or make_config()).as_context()
    context["_repo_root"] = r"D:\repo"
    context["_bundle_root"] = r"D:\repo\Gepetto"
    context["_interpreter"] = r"D:\repo\.venv\Scripts\python.exe"
    return context


def passing_preflight(config: RuntimeConfig | None = None) -> PreflightResult:
    """A preflight that passed, carrying the resolution context plan() needs."""
    return PreflightResult(
        checks=(PreflightCheck("all", CheckStatus.PASSED, "synthetic"),),
        env_map={"GEPETTO_CADDY_PORT": str(CADDY_PORT)},
        context=make_context(config),
    )


def failing_preflight(name: str = "caddy_binary") -> PreflightResult:
    return PreflightResult(
        checks=(
            PreflightCheck("bundle_marker", CheckStatus.PASSED, "ok"),
            PreflightCheck(name, CheckStatus.FAILED, "missing"),
        )
    )


def listening(port: int, command_line: str, *, pid: int = 4242, ancestors: tuple[str, ...] = ()):
    """A port held by one listener with the given command line."""
    return PortObservation(
        port=port,
        listeners=(
            ProcessObservation(pid=pid, command_line=command_line, ancestor_command_lines=ancestors),
        ),
    )


def free(port: int) -> PortObservation:
    return PortObservation(port=port)


def time_wait(port: int, count: int = 3) -> PortObservation:
    return PortObservation(port=port, time_wait=count)


def evidence(service: str, satisfied: bool = True, detail: str = "") -> EvidenceObservation:
    return EvidenceObservation(service=service, satisfied=satisfied, detail=detail)


def proof(port: int, usable: bool, attempts: int = 1) -> PortUsabilityProof:
    return PortUsabilityProof(port=port, usable=usable, attempts=attempts)


# Command lines shaped like the live ones: quoted interpreter, module after -m.
# The trampoline pair (F4) is reproduced where owner matching is under test.
def python_cmdline(module_and_args: str) -> str:
    return rf'"D:\repo\.venv\Scripts\python.exe" -m {module_and_args}'


ACCESS_CMD = python_cmdline("Gepetto.EC.file_service.adapters.http_adapter")
ROUTER_CMD = python_cmdline(
    "uvicorn Gepetto.EC.router.service:app --host 127.0.0.1 --port 8000"
)
WORKERBEE_CMD = python_cmdline("Gepetto.EC.workerbee.http_adapter")
M2_CMD = python_cmdline("Gepetto.M2.service")
CADDY_CMD = r'"D:\repo\Gepetto\EC\caddy\runtime\caddy.exe" run --config D:\repo\Gepetto\EC\caddy\Caddyfile'


def all_running_observations() -> CampaignObservations:
    """Every managed service listening under its expected identity and healthy."""
    return CampaignObservations(
        ports={
            ACCESS_PORT: listening(ACCESS_PORT, ACCESS_CMD, pid=101),
            ROUTER_PORT: listening(ROUTER_PORT, ROUTER_CMD, pid=102),
            WORKERBEE_PORT: listening(WORKERBEE_PORT, WORKERBEE_CMD, pid=103),
            M2_PORT: listening(M2_PORT, M2_CMD, pid=104),
            CADDY_PORT: listening(CADDY_PORT, CADDY_CMD, pid=105),
        },
        evidence={
            name: evidence(name)
            for name in ("access", "router", "workerbee", "m2", "caddy")
        },
    )


def all_free_observations() -> CampaignObservations:
    """Cold machine: nothing listening, nothing in TIME_WAIT."""
    return CampaignObservations(
        ports={
            port: free(port)
            for port in (ACCESS_PORT, ROUTER_PORT, WORKERBEE_PORT, M2_PORT, CADDY_PORT)
        }
    )
