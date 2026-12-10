from __future__ import annotations

import ntpath
from typing import Any

from os_organism.config.loader import _deep_merge, _hydrate_config
from os_organism.config.models import RuntimeConfig
from os_organism.EC.bootstrap.facts import (
    EPOPTIS_PORT_OFFSET,
    INSTALLATION_KEY,
    with_derived_keys,
)
from os_organism.EC.bootstrap.observations import (
    CampaignObservations,
    EvidenceObservation,
    ImageFacts,
    Installation,
    PortObservation,
    PortUsabilityProof,
    ProcessObservation,
    ReceiptFacts,
)
from os_organism.EC.bootstrap.preflight import (
    CheckStatus,
    PreflightCheck,
    PreflightResult,
)

# Ports mirror the productive defaults so a reader can match a failing case to a
# real service without a lookup table. Nothing in the core depends on the values.
ACCESS_PORT = 8100
ROUTER_PORT = 8000
WORKERBEE_PORT = 8300
M2_PORT = 8200
CADDY_PORT = 8080
# Derived, never configured (BL-192 AP-8): the Observer pairs with the Os port.
EPOPTIS_PORT = CADDY_PORT + EPOPTIS_PORT_OFFSET

# The lane every synthetic command line below lives in (BL-205 E-18): owned
# services resolve inside it. Its Observer runs from machine-local state and
# is owned through its build receipt (E-19).
INSTALLATION = Installation(kind="lane", anchor=r"D:\repo", code_root=r"D:\repo")
EPOPTIS_RECEIPT = ReceiptFacts(lane_root=r"D:\repo")


def make_config(**overrides: Any) -> RuntimeConfig:
    """A merged-config shape sufficient for every service fact placeholder."""
    config: dict[str, Any] = {
        "paths": {
            "caddy_bin": r"D:\repo\os_organism\EC\caddy\runtime\caddy.exe",
            "caddyfile": r"D:\repo\os_organism\EC\caddy\Caddyfile",
            "ui_root": r"D:\repo\os_organism\EC\ui",
            "logs_dir": r"D:\repo\os_organism\var\log",
            "data_dir": r"D:\repo\os_organism\var\data",
        },
        "services": {
            "access": {"host": "127.0.0.1", "port": ACCESS_PORT},
            "router": {"host": "127.0.0.1", "port": ROUTER_PORT},
            "workerbee": {"host": "127.0.0.1", "port": WORKERBEE_PORT},
            "m2": {"host": "127.0.0.1", "port": M2_PORT},
            "caddy": {"host": "127.0.0.1", "port": CADDY_PORT},
        },
        "spark": {
            "endpoint": "http://127.0.0.1:8000",
            "health_defaults": {"backoff_sec": [1, 2], "timeout_sec": 30},
        },
        "ollama": {
            "endpoint": "http://127.0.0.1:11434",
            "health_url": "http://127.0.0.1:11434/api/tags",
        },
        "ui": {"open_browser": True},
        "_bundle_root": r"D:\repo\os_organism",
    }
    return _hydrate_config(_deep_merge(config, overrides))


def make_context(config: RuntimeConfig | None = None) -> dict[str, Any]:
    """Resolution context: config, its derived keys and the launch anchors."""
    context = with_derived_keys((config or make_config()).as_context())
    context["_repo_root"] = r"D:\repo"
    context["_bundle_root"] = r"D:\repo\os_organism"
    context["_interpreter"] = r"D:\repo\.venv\Scripts\python.exe"
    context[INSTALLATION_KEY] = INSTALLATION
    return context


def passing_preflight(config: RuntimeConfig | None = None) -> PreflightResult:
    """A preflight that passed, carrying the resolution context plan() needs."""
    return PreflightResult(
        checks=(PreflightCheck("all", CheckStatus.PASSED, "synthetic"),),
        env_map={"OS_ORGANISM_CADDY_PORT": str(CADDY_PORT)},
        context=make_context(config),
    )


def failing_preflight(name: str = "caddy_binary") -> PreflightResult:
    return PreflightResult(
        checks=(
            PreflightCheck("bundle_marker", CheckStatus.PASSED, "ok"),
            PreflightCheck(name, CheckStatus.FAILED, "missing"),
        )
    )


def listening(
    port: int,
    command_line: str,
    *,
    pid: int = 4242,
    ancestors: tuple[str, ...] = (),
    receipt: ReceiptFacts | None = None,
    image: ImageFacts | None | str = "derived",
    parent_image: ImageFacts | None | str = "derived",
):
    """A port held by one listener with the given command line.

    BL-205 E-21 judges the real executable. The model here: unless given,
    a process's real executable is the absolute first token of its command
    line (and its release the `releases\\<tag>` tree that path names), and the
    first ancestor is its proven direct parent.
    """
    if image == "derived":
        image = image_from(command_line)
    if parent_image == "derived":
        parent_image = image_from(ancestors[0]) if ancestors else None
    return PortObservation(
        port=port,
        listeners=(
            ProcessObservation(
                pid=pid,
                command_line=command_line,
                ancestor_command_lines=ancestors,
                image=image,
                parent_image=parent_image,
                receipt=receipt,
            ),
        ),
    )


def image_from(command_line: str) -> ImageFacts | None:
    """The modelled real image of a synthetic command line (see `listening`)."""
    text = command_line.strip()
    token = text[1:].partition('"')[0] if text.startswith('"') else (text.split() or [""])[0]
    if not ntpath.splitdrive(token)[0] or not ntpath.isabs(token):
        return None
    parts = token.split("\\")
    lowered = [part.casefold() for part in parts]
    release = ""
    if "releases" in lowered and lowered.index("releases") + 2 < len(parts):
        release = "\\".join(parts[: lowered.index("releases") + 2])
    return ImageFacts(executable=token, release=release)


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


ACCESS_CMD = python_cmdline("os_organism.EC.file_service.adapters.http_adapter")
ROUTER_CMD = python_cmdline(
    "uvicorn os_organism.EC.router.service:app --host 127.0.0.1 --port 8000"
)
WORKERBEE_CMD = python_cmdline("os_organism.EC.workerbee.http_adapter")
M2_CMD = python_cmdline("os_organism.M2.service")
CADDY_CMD = r'"D:\repo\os_organism\EC\caddy\runtime\caddy.exe" run --config D:\repo\os_organism\EC\caddy\Caddyfile'
EPOPTIS_CMD = (
    r'"D:\Gepetto_Local\epoptis-observer\0123456789ab\bin\epoptis-observer.exe"'
    r" run --config D:\Gepetto_Local\machine-config\observer.local.json --instance lane-1"
)


def all_running_observations() -> CampaignObservations:
    """Every managed service listening under its expected identity and healthy."""
    return CampaignObservations(
        ports={
            ACCESS_PORT: listening(ACCESS_PORT, ACCESS_CMD, pid=101),
            ROUTER_PORT: listening(ROUTER_PORT, ROUTER_CMD, pid=102),
            WORKERBEE_PORT: listening(WORKERBEE_PORT, WORKERBEE_CMD, pid=103),
            M2_PORT: listening(M2_PORT, M2_CMD, pid=104),
            CADDY_PORT: listening(CADDY_PORT, CADDY_CMD, pid=105),
            EPOPTIS_PORT: listening(EPOPTIS_PORT, EPOPTIS_CMD, pid=106, receipt=EPOPTIS_RECEIPT),
        },
        evidence={
            name: evidence(name)
            for name in ("access", "router", "workerbee", "m2", "caddy", "epoptis")
        },
    )


def all_free_observations() -> CampaignObservations:
    """Cold machine: nothing listening, nothing in TIME_WAIT."""
    return CampaignObservations(
        ports={
            port: free(port)
            for port in (
                ACCESS_PORT, ROUTER_PORT, WORKERBEE_PORT, M2_PORT, CADDY_PORT, EPOPTIS_PORT
            )
        }
    )
