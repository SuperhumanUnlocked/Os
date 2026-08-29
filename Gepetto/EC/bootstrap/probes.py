# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Read-Only Probes"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Probes"
# FilePath: "Gepetto/EC/bootstrap/probes.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The impure edge: read-only collectors that turn machine state into the
#   frozen observations the pure core consumes. Reads only - no spawn, no
#   mutation, no lifecycle authority. The TIME_WAIT usability proof binds and
#   releases immediately so it never holds the target port at spawn time.
# DocID: "ec-bootstrap-probes-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Config.Loader"
# DependsOn: []
# ---

"""
Read-only probes — everything in this package that touches the real machine.

Kept deliberately thin and separate so the decision core stays a pure function
of injected values (AC7). Nothing here starts, stops or signals a process; the
strongest thing it does is open and immediately close a listening socket to
measure bindability.
"""

from __future__ import annotations

import shutil
import socket
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from Gepetto.config.loader import (
    load_config,
    resolve_bundle_root,
    spark_defaulted_warning,
)

from .observations import EnvironmentObservation, PersistenceDryRun, PortUsabilityProof

_MARKER = Path("config") / "runtime.json"


def load_config_safely() -> tuple[Mapping[str, Any] | None, str]:
    """Load merged config through the canonical loader (AC8).

    Returns `(config, error)` rather than raising: an unreadable config is a
    preflight verdict, not a traceback. Imported as `Gepetto.config.loader` --
    never as `config.loader`, which is the dual module identity the legacy
    launcher created (U-4).
    """
    try:
        return load_config(), ""
    except Exception as exc:  # noqa: BLE001 - any loader fault is one verdict
        return None, f"{type(exc).__name__}: {exc}"


def spark_warning() -> str | None:
    """The loader's degraded-provisioning signal, or None. Pure in the loader."""
    try:
        return spark_defaulted_warning()
    except Exception:  # noqa: BLE001 - absence of a warning must not fail preflight
        return None


def observe_environment(
    config: Mapping[str, Any] | None,
    *,
    interpreter: str | None = None,
) -> EnvironmentObservation:
    """Collect the machine facts preflight needs. Read-only."""
    interpreter_path = interpreter or sys.executable
    try:
        bundle_root = Path(resolve_bundle_root())
    except Exception:  # noqa: BLE001 - an unresolvable root is a failed check
        bundle_root = None

    caddy_bin = _config_path(config, "caddy_bin")
    caddyfile = _config_path(config, "caddyfile")

    return EnvironmentObservation(
        bundle_marker_present=bool(bundle_root and (bundle_root / _MARKER).is_file()),
        interpreter_path=interpreter_path,
        interpreter_present=bool(interpreter_path) and Path(interpreter_path).is_file(),
        interpreter_version=sys.version.split()[0] if interpreter is None else "",
        caddy_bin_present=bool(caddy_bin and Path(caddy_bin).is_file()),
        caddyfile_present=bool(caddyfile and Path(caddyfile).is_file()),
        windows_terminal_present=shutil.which("wt.exe") is not None,
        repo_root=str(bundle_root.parent) if bundle_root else "",
        bundle_root=str(bundle_root) if bundle_root else "",
    )


def _config_path(config: Mapping[str, Any] | None, key: str) -> str:
    if not config:
        return ""
    paths = config.get("paths")
    if not isinstance(paths, Mapping):
        return ""
    value = paths.get(key)
    return str(value) if value else ""


def collect_persistence_dry_run(
    interpreter: str | None = None, *, timeout: float = 120.0
) -> PersistenceDryRun:
    """Run `Gepetto.persistence preflight --dry-run` and capture it (F3).

    The dry-run mutates nothing -- that is the entire reason the bootstrap
    consumes it in the fact phase. The mutating run belongs to apply and is
    never invoked from this package.
    """
    argv = [
        interpreter or sys.executable,
        "-m",
        "Gepetto.persistence",
        "preflight",
        "--dry-run",
    ]
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return PersistenceDryRun(
            exit_code=-1, report=(f"{type(exc).__name__}: {exc}",), executed=False
        )
    report = tuple(
        line for line in (completed.stdout + completed.stderr).splitlines() if line.strip()
    )
    return PersistenceDryRun(exit_code=completed.returncode, report=report)


def prove_port_usable(
    port: int, host: str = "127.0.0.1", *, attempts: int = 3, timeout: float = 0.25
) -> PortUsabilityProof:
    """Bounded usability proof for a TIME_WAIT candidate (AC4).

    Binds a listening socket and closes it again immediately. Two properties
    make this safe to run before a spawn:

      * the socket is released before the function returns, so the proof never
        holds the target port at spawn time;
      * no connection is ever accepted, so the proof cannot itself create the
        TIME_WAIT state it is measuring.

    `SO_REUSEADDR` is deliberately NOT set. On Windows it permits binding over
    an existing socket, which would make the proof answer a different question
    than the one the service's own bind will ask.
    """
    detail = ""
    for attempt in range(1, max(1, attempts) + 1):
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            probe.settimeout(timeout)
            probe.bind((host, port))
            probe.listen(1)
            return PortUsabilityProof(
                port=port,
                usable=True,
                attempts=attempt,
                detail="bind succeeded and was released immediately",
            )
        except OSError as exc:
            detail = f"{type(exc).__name__}: {exc}"
        finally:
            probe.close()
    return PortUsabilityProof(
        port=port, usable=False, attempts=max(1, attempts), detail=detail
    )
