"""
Read-only probes — everything in this package that touches the real machine.

Kept deliberately thin and separate so the decision core stays a pure function
of injected values (AC7). Nothing here starts, stops or signals a process; the
strongest thing it does is open and immediately close a listening socket to
measure bindability.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from os_organism.config.errors import RuntimeConfigError
from os_organism.config.loader import (
    load_config,
    resolve_bundle_root,
    spark_defaulted_warning,
)
from os_organism.config.models import RuntimeConfig

from .facts import LANE_RECEIPTS
from .observations import (
    EnvironmentObservation,
    ImageFacts,
    Installation,
    PersistenceDryRun,
    PortObservation,
    PortUsabilityProof,
    ProcessObservation,
    ReceiptFacts,
)
from .spawn import NO_WINDOW

_MARKER = Path("config") / "runtime.json"


def load_config_safely() -> tuple[RuntimeConfig | None, str]:
    """Load merged config through the canonical loader (AC8).

    Returns `(config, error)` rather than raising: an unreadable config is a
    preflight verdict, not a traceback. Imported as `os_organism.config.loader` --
    never as `config.loader`, which is the dual module identity the legacy
    launcher created (U-4).
    """
    try:
        return load_config(), ""
    except RuntimeConfigError as exc:
        return None, f"{type(exc).__name__}: {exc}"


def spark_warning() -> str | None:
    """The loader's degraded-provisioning signal, or None. Pure in the loader."""
    try:
        return spark_defaulted_warning()
    except Exception:  # noqa: BLE001 - absence of a warning must not fail preflight
        return None


def observe_environment(
    config: RuntimeConfig | None,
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
        installation=own_installation(),
    )


def _config_path(config: RuntimeConfig | None, key: str) -> str:
    if not config:
        return ""
    value = getattr(config.paths, key, None)
    return str(value) if value else ""


def collect_persistence_dry_run(
    interpreter: str | None = None, *, timeout: float = 120.0
) -> PersistenceDryRun:
    """Run `os_organism.persistence preflight --dry-run` and capture it (F3).

    The dry-run recovers, snapshots and writes nothing of its own -- that is
    why the bootstrap consumes it in the fact phase. Its diagnosis reads a
    store at rest that has sidecars from a byte copy, so its write-ahead log
    is not folded; a store without sidecars is read live, which changes
    nothing; a store a process holds is read live (its own connections fold
    it anyway). On a host without the Windows open-handle probe a store with
    sidecars is still read live, and that read can fold its `-wal`. The
    mutating run belongs to apply and is never invoked from this package.
    """
    argv = [
        interpreter or sys.executable,
        "-m",
        "os_organism.persistence",
        "preflight",
        "--dry-run",
    ]
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            argv,
            cwd=_code_root(),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            creationflags=NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return PersistenceDryRun(
            exit_code=-1, report=(f"{type(exc).__name__}: {exc}",), executed=False
        )
    report = tuple(
        line for line in (completed.stdout + completed.stderr).splitlines() if line.strip()
    )
    return PersistenceDryRun(exit_code=completed.returncode, report=report)


# `persistence/cli.py` RELEASE_*_MARKER and `persistence/state_root.py`'s
# manifest name, restated rather than imported: this package reaches
# persistence only across a process boundary, and `tests/test_release_stop.py`
# pins the spellings equal.
RELEASE_OK_MARKER = "release | OK |"
RELEASE_INVALID_MARKER = "release | INVALID |"
RELEASE_MANIFEST_NAME = "release.json"


def _code_root() -> Path:
    """The directory holding the `os_organism` package this module runs from.

    Also the cwd of every `python -m` child: `-m` puts the cwd first on
    sys.path, so the operator's cwd would otherwise shadow this code.
    """
    return Path(__file__).resolve().parents[3]


def check_release_identity(
    interpreter: str | None = None,
    *,
    timeout: float = 60.0,
    root: Path | None = None,
) -> str | None:
    """R-3: `None` to boot on, else the operator-readable reason to stop.

    Three outcomes, fail-closed (F162-24):

      * no `release.json` beside the code (a filesystem check, no process):
        a dev checkout -- boot on;
      * a manifest, and `os_organism.persistence release-identity` answers exit 0
        WITH the OK line -- a proven identity, boot on;
      * a manifest and anything else -- the INVALID line (the manifest's own
        reason), a non-zero exit without it, an exit 0 without the OK line, a
        timeout, a missing interpreter, any exception -- stop. A release root
        never starts on an identity nobody proved.

    The subprocess is the same process boundary as the dry-run above, so this
    package takes no import edge on persistence. `root` is a test seam.
    """
    base = _code_root() if root is None else Path(root)
    if not (base / RELEASE_MANIFEST_NAME).exists():
        return None

    argv = [
        interpreter or sys.executable,
        "-m",
        "os_organism.persistence",
        "release-identity",
    ]
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            argv,
            cwd=_code_root(),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            creationflags=NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return f"release identity probe failed: no answer within {timeout:g} s"
    except (OSError, subprocess.SubprocessError) as exc:
        return f"release identity probe failed: {type(exc).__name__}: {exc}"

    lines = [
        line for line in (completed.stdout + completed.stderr).splitlines() if line.strip()
    ]
    if completed.returncode == 0 and any(
        line.startswith(RELEASE_OK_MARKER) for line in lines
    ):
        return None
    if completed.returncode == 1 and any(
        line.startswith(RELEASE_INVALID_MARKER) for line in lines
    ):
        return "\n".join(lines)
    tail = " | ".join(lines[-3:]) or "no output"
    return (
        f"release identity probe failed: exit {completed.returncode} without a "
        f"definitive answer ({tail})"
    )


# BL-203 F203-08: the answer lines of the state-root probe below. The child
# asks `state_root.productive_root_problem` -- the one place that decides
# whether the active production release may use its configured state root --
# across the same process boundary as the release-identity probe, so this
# package still takes no import edge on persistence.
STATE_ROOT_OK_MARKER = "state-root | OK |"
STATE_ROOT_REFUSED_MARKER = "state-root | REFUSED |"
_STATE_ROOT_PROBE = (
    "import sys\n"
    "from os_organism.persistence.state_root import productive_root_problem\n"
    "problem = productive_root_problem()\n"
    f"print({STATE_ROOT_OK_MARKER!r} if problem is None "
    f"else {STATE_ROOT_REFUSED_MARKER!r} + ' ' + ' | '.join(problem.splitlines()))\n"
    "sys.exit(0 if problem is None else 1)\n"
)


def check_productive_root(
    interpreter: str | None = None,
    *,
    timeout: float = 60.0,
    root: Path | None = None,
) -> str | None:
    """`None` to boot on, else why the production state root is not admitted.

    The active production release never boots on its own configured state
    root while that root is absent or carries no valid marker of its own
    (`productive_root_problem`). Fail-closed like `check_release_identity`:

      * no `release.json` beside the code (a filesystem check, no process):
        not a release, so never production -- boot on;
      * the child answers exit 0 WITH the OK line -- boot on (this covers a
        rehearsal, an inactive release and a valid marked root);
      * the REFUSED line with exit 1 -- stop with its reason, which names the
        root;
      * anything else (other exit, missing line, timeout, missing
        interpreter, exception) -- stop.

    Reads only: the child creates nothing. `root` is a test seam.
    """
    base = _code_root() if root is None else Path(root)
    if not (base / RELEASE_MANIFEST_NAME).exists():
        return None

    argv = [interpreter or sys.executable, "-c", _STATE_ROOT_PROBE]
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            argv,
            cwd=_code_root(),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            creationflags=NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return f"state root probe failed: no answer within {timeout:g} s"
    except (OSError, subprocess.SubprocessError) as exc:
        return f"state root probe failed: {type(exc).__name__}: {exc}"

    lines = [
        line for line in (completed.stdout + completed.stderr).splitlines() if line.strip()
    ]
    if completed.returncode == 0 and any(
        line.startswith(STATE_ROOT_OK_MARKER) for line in lines
    ):
        return None
    refused = [line for line in lines if line.startswith(STATE_ROOT_REFUSED_MARKER)]
    if completed.returncode == 1 and refused:
        return "\n".join(refused)
    tail = " | ".join(lines[-3:]) or "no output"
    return (
        f"state root probe failed: exit {completed.returncode} without a "
        f"definitive answer ({tail})"
    )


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


def probe_startup_evidence(
    fact, context: Mapping[str, Any], *, timeout: float = 2.0
) -> tuple[bool, str]:
    """Ask one service's declared startup evidence whether it answers yet.

    Read-only: an HTTP GET against a health endpoint, or a listen check for a
    `PORT_LISTEN` service. The bootstrap consumes the evidence each service
    already publishes and defines no readiness contract of its own (D3 fence) --
    notably S2's 200, which is process liveness and not a backend verdict.
    """
    from .facts import EvidenceKind, resolve_placeholders

    evidence = fact.startup_evidence
    if evidence.kind is EvidenceKind.PORT_LISTEN:
        port = int(resolve_placeholders("{" + fact.port + "}", dict(context)))
        proof = prove_port_usable(port, attempts=1)
        # A port that can still be bound is a port nothing is listening on.
        return (not proof.usable), (
            f"port {port} listening" if not proof.usable else f"port {port} still free"
        )

    url = resolve_placeholders(evidence.target, dict(context))
    request = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            body = response.read(400).decode("utf-8", errors="replace").strip()
    except urllib.error.HTTPError as exc:
        return False, f"{url} -> HTTP {exc.code}"
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return False, f"{url} -> {type(exc).__name__}: {exc}"
    return status == 200, f"{url} -> {status} {body[:160]}"


# Windows `netstat` prints the listening state as `LISTENING`. This matched
# `LISTEN` only, so no listener was ever recognised: every managed port looked
# unoccupied, `OWNED_BY_EXPECTED` / `ALREADY_RUNNING` / `FOREIGN_CONFLICT` were
# all unreachable, and a convergence run planned START against the live stack --
# which then tried to truncate a running service's own log. Both spellings are
# accepted because the classifier must not depend on one tool's vocabulary.
_LISTEN_STATES = frozenset({"LISTENING", "LISTEN"})
_TCP_STATES = _LISTEN_STATES | {
    "CLOSED", "SYN_SENT", "SYN_RECEIVED", "SYN_RCVD", "ESTABLISHED", "FIN_WAIT_1",
    "FIN_WAIT_2", "CLOSE_WAIT", "CLOSING", "LAST_ACK", "TIME_WAIT", "DELETE_TCB", "BOUND",
}

# The two OS reads behind every port and owner answer. Module constants so a
# release-tools case can make the real call fail on a copy of this file.
_NETSTAT_ARGV = ("netstat", "-ano", "-p", "TCP")
_PROCESS_SHELLS = ("pwsh", "powershell")


class ObservationNotMade(RuntimeError):
    """A read-only observation that could not be made; `reason` names it.

    F191-12: "netstat could not run" and "no listener" used to be the same
    empty answer. The reason travels on the observation instead, so no caller
    can mistake an observation nobody made for a quiet port.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def observe_ports(ports: Sequence[int]) -> dict[int, PortObservation]:
    """Observe listeners and server-side TIME_WAIT for each port. Read-only.

    Listener ownership is resolved tree-aware (F4): the uv trampoline means the
    process holding the socket is the spawn's grandchild, so each listener
    carries its ancestor command lines and the classifier matches against the
    holder and its direct parent (`ports.judge_owner`) rather than one pid.

    Fail-closed (F191-12): a TCP table that could not be read gives every port
    an `unobserved` reason and no listener; a process table that could not be
    read gives every listener an `owner_unknown` reason and no command line.
    """
    wanted = {int(port) for port in ports}
    try:
        rows = _tcp_rows()
    except ObservationNotMade as exc:
        return {port: PortObservation(port=port, unobserved=exc.reason) for port in sorted(wanted)}

    listeners: dict[int, list[ProcessObservation]] = {port: [] for port in wanted}
    time_wait: dict[int, int] = dict.fromkeys(wanted, 0)
    for local_port, state, pid in rows:
        if local_port not in wanted:
            continue
        if state in _LISTEN_STATES and pid:
            # The process table is read only once a listener needs an owner.
            listeners[local_port].append(
                _process_observation(pid, owner_unknown=_process_table_failure())
            )
        elif state == "TIME_WAIT":
            time_wait[local_port] += 1

    return {
        port: PortObservation(
            port=port,
            listeners=tuple(listeners[port]),
            time_wait=time_wait[port],
        )
        for port in sorted(wanted)
    }


def _tcp_rows() -> list[tuple[int, str, int]]:
    """(local_port, state, pid) for every IPv4/IPv6 TCP row `netstat` reports.

    Raises `ObservationNotMade` when netstat cannot be run, exits non-zero, or
    answers with an unreadable or empty table. A Windows host always has listening
    TCP sockets of its own, so an empty table is unreadable output, never an
    idle machine.
    """
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            list(_NETSTAT_ARGV),
            capture_output=True, timeout=30.0, check=False,
            creationflags=NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        raise ObservationNotMade("the TCP table (netstat) gave no answer within 30 s") from None
    except (OSError, subprocess.SubprocessError) as exc:
        raise ObservationNotMade(
            f"the TCP table (netstat) could not be run: {type(exc).__name__}: {exc}"
        ) from None
    if completed.returncode != 0:
        raise ObservationNotMade(
            f"the TCP table (netstat) exited {completed.returncode}"
            + _tail(completed.stderr or completed.stdout)
        )
    if not isinstance(completed.stdout, bytes) or completed.stderr != b"":
        raise ObservationNotMade("the TCP table (netstat) returned unusable streams")
    # netstat owns its localized headings. Only the numeric -ano TCP rows
    # have an ASCII contract. Never discard a damaged row beside a good one.
    rows: list[tuple[int, str, int]] = []
    lines = [line.strip() for line in completed.stdout.split(b"\n") if line.strip()]
    if len(lines) >= 2 and lines[1].endswith(b"PID") and all(b":" not in line for line in lines[:2]):
        lines = lines[2:]
    for raw in lines:
        try:
            protocol, local, remote, state, pid_text = raw.decode("ascii").split()
            port_text = local.rpartition(":")[2]
            if (protocol.upper() not in {"TCP", "TCPV6"} or ":" not in local or ":" not in remote
                    or not port_text.isdecimal() or not pid_text.isdecimal()
                    or state.upper() not in _TCP_STATES):
                raise ValueError
            port, pid = int(port_text), int(pid_text)
            if not 0 <= port <= 65535 or pid > 0xFFFFFFFF or (state.upper() in _LISTEN_STATES and not pid):
                raise ValueError
        except ValueError:
            raise ObservationNotMade("the TCP table (netstat) returned an unreadable TCP row") from None
        rows.append((port, state.upper(), pid))
    if not rows:
        raise ObservationNotMade(
            "the TCP table (netstat) answered without a readable TCP row"
            + _tail(completed.stdout)
        )
    return rows


def _tail(raw: bytes | None) -> str:
    """The last non-empty line of a tool's output, for a failure reason."""
    if not isinstance(raw, bytes) or not raw:
        return ""
    try:
        text = raw.decode("oem" if os.name == "nt" else "ascii")
    except UnicodeDecodeError:
        return " (unreadable diagnostic)"
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return f" ({lines[-1][:160]})" if lines else ""


# ---------------------------------------------------------------------------
# Installation membership evidence (BL-205 E-18, E-19). Gathered here, at the
# impure edge, for `ports.judge_owner` to decide on. Shared by the MainHost
# stop path (`win_process`), so start, status and stop judge the same facts.
# ---------------------------------------------------------------------------

_SHA256_HEX = re.compile(r"[0-9a-fA-F]{64}")


def _resolved(path: str) -> str:
    """``path`` with junctions and links followed; "" for a non-absolute one."""
    if not path or not os.path.isabs(path) or not os.path.splitdrive(path)[0]:
        return ""
    try:
        return os.path.realpath(path)
    except (OSError, ValueError):
        return ""


def own_installation(code_root: Path | None = None) -> Installation:
    """The installation of the code running (default) or of ``code_root``.

    A release tree (``release.json`` beside the code) directly under a
    ``releases`` folder belongs to ``<ProdRoot>\\releases``: it owns what any
    release of its own ProdRoot started (7a). Anything else is a lane: its
    own root. The same distinction the Observer contract makes.
    """
    root = Path(os.path.realpath(code_root if code_root is not None else _code_root()))
    if (root / RELEASE_MANIFEST_NAME).is_file() and root.parent.name.casefold() == "releases":
        return Installation(kind="release", anchor=str(root.parent), code_root=str(root))
    return Installation(kind="lane", anchor=str(root), code_root=str(root))


def image_facts(executable: str) -> ImageFacts:
    """The real image of one observed process (BL-205 E-21): its resolved path
    and the materialized release holding it, if any. Never the command line."""
    resolved = _resolved(executable)
    return ImageFacts(executable=resolved, release=_materialized_release(resolved))


def _materialized_release(path: str) -> str:
    """The release tree holding ``path``: an ancestor with ``release.json``
    directly under a ``releases`` folder; "" when there is none."""
    if not path:
        return ""
    for parent in Path(path).parents:
        if parent.parent.name.casefold() == "releases" and (parent / RELEASE_MANIFEST_NAME).is_file():
            return str(parent)
    return ""


def receipt_facts(executable: str, receipt_name: str) -> ReceiptFacts:
    """Read the build receipt beside the observed binary ``executable``.

    Read only, never cached: the hash is of the running process's own file.
    Any fault is a `problem`, which `judge_owner` turns into UNKNOWN.
    """
    binary = _resolved(executable)
    if not binary:
        return ReceiptFacts(problem="the observed process's executable could not be read")
    receipt = Path(binary).with_name(receipt_name)
    try:
        raw = receipt.read_bytes()
    except FileNotFoundError:
        return ReceiptFacts(problem=f"{receipt} is missing")
    except OSError as exc:
        return ReceiptFacts(problem=f"{receipt} cannot be read: {type(exc).__name__}: {exc}")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        return ReceiptFacts(problem=f"{receipt} is not valid JSON: {exc}")
    lane_root = data.get("lane_root") if isinstance(data, dict) else None
    expected = data.get("binary_sha256") if isinstance(data, dict) else None
    if not isinstance(lane_root, str) or not lane_root.strip():
        return ReceiptFacts(problem=f"{receipt} has no lane_root")
    if not isinstance(expected, str) or not _SHA256_HEX.fullmatch(expected):
        return ReceiptFacts(problem=f"{receipt} has no valid binary_sha256")
    digest = hashlib.sha256()
    try:
        with open(binary, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
    except OSError as exc:
        return ReceiptFacts(problem=f"{binary} cannot be hashed: {type(exc).__name__}: {exc}")
    resolved_lane = _resolved(lane_root) or lane_root
    if digest.hexdigest() != expected.lower():
        return ReceiptFacts(
            lane_root=resolved_lane,
            problem=f"{receipt} binary_sha256 does not match the running {binary}",
        )
    return ReceiptFacts(lane_root=resolved_lane)


def membership_receipt(executable: str, installation: Installation) -> ReceiptFacts | None:
    """The receipt evidence ``judge_owner`` needs for this image, if any: only
    a lane's binaries named in `LANE_RECEIPTS` are proven by a receipt."""
    if installation.kind != "lane" or not executable:
        return None
    image = Path(executable).name.casefold()
    name = next((value for key, value in LANE_RECEIPTS.items() if key.casefold() == image), "")
    return receipt_facts(executable, name) if name else None


def _process_observation(pid: int, *, owner_unknown: str = "") -> ProcessObservation:
    """The listener `pid` with its ancestry, or with `owner_unknown` and no
    command line when the process table could not be read."""
    if owner_unknown:
        return ProcessObservation(pid=pid, command_line="", owner_unknown=owner_unknown)
    command_lines = _command_lines()
    parents = _parent_map()
    executables = _executable_map()
    started = _creation_map()
    chain: list[str] = []
    seen: set[int] = set()
    parent = parents.get(pid, 0)
    current = parent
    while current and current not in seen:
        seen.add(current)
        chain.append(command_lines.get(current, ""))
        current = parents.get(current, 0)
    # The direct parent keeps its place even with an empty line: ownership is
    # proven on the port holder or its direct parent only (`ports.judge_owner`).
    ancestors = tuple(chain[:1]) + tuple(line for line in chain[1:] if line)
    command_line = command_lines.get(pid, "")
    executable = executables.get(pid, "")
    # E-21: the parent is evidence only while the relation is proven -- it
    # started no later than the holder (Windows reuses pids; a parent pid whose
    # process is younger than its "child" names someone else).
    linked = bool(parent) and 0 < started.get(parent, 0) <= started.get(pid, 0)
    return ProcessObservation(
        pid=pid,
        command_line=command_line,
        ancestor_command_lines=ancestors,
        image=image_facts(executable),
        parent_image=image_facts(executables.get(parent, "")) if linked else None,
        receipt=membership_receipt(executable, own_installation()),
    )


@functools.lru_cache(maxsize=1)
def _process_table() -> tuple[
    dict[int, str], dict[int, int], str, dict[int, str], dict[int, int]
]:
    """One CIM query for every process: command line, parent pid, the reason
    the query failed ("" when it answered), the executable path ("" where the
    OS does not report one) and the creation time as FILETIME (absent where
    unreported); BL-205 E-18/E-21 ownership reads the last two.

    The failure is returned, not raised, because the answer is cached for the
    process: an exception would re-run the query for every listener. It fails
    when no pwsh/powershell is found or it cannot be run, exits non-zero, or
    answers with an unreadable or empty table (a running host always lists itself).
    """
    # Bypass both shells' text formatting and the caller's code page. Windows
    # command lines may contain tabs and newlines, but never a NUL. Use real
    # tabs for fields and an empty final record to detect a truncated table.
    script = (
        "$ErrorActionPreference = 'Stop'; "
        "$rows = Get-CimInstance Win32_Process | "
        "ForEach-Object { '{0}\t{1}\t{2}\t{3}\t{4}' -f "
        "$_.ProcessId, $_.ParentProcessId, "
        "$(if ($_.CreationDate) { $_.CreationDate.ToFileTimeUtc() } else { '' }), "
        "$_.ExecutablePath, $_.CommandLine }; "
        "$bytes = [Text.UTF8Encoding]::new($false, $true).GetBytes(($rows -join [char]0) + [char]0 + [char]0); "
        "[Console]::OpenStandardOutput().Write($bytes, 0, $bytes.Length)"
    )
    command_lines: dict[int, str] = {}
    parents: dict[int, int] = {}
    executables: dict[int, str] = {}
    creations: dict[int, int] = {}
    shell = next((found for name in _PROCESS_SHELLS if (found := shutil.which(name))), None)
    if shell is None:
        return command_lines, parents, (
            "the process table (Win32_Process) could not be run: no pwsh or powershell found"
        ), executables, creations
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [shell, "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, timeout=60.0, check=False,
            creationflags=NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return command_lines, parents, (
            "the process table (Win32_Process) gave no answer within 60 s"
        ), executables, creations
    except (OSError, subprocess.SubprocessError) as exc:
        return command_lines, parents, (
            f"the process table (Win32_Process) could not be run: {type(exc).__name__}: {exc}"
        ), executables, creations
    if completed.returncode != 0:
        return command_lines, parents, (
            f"the process table (Win32_Process) exited {completed.returncode}"
            + _tail(completed.stderr)
        ), executables, creations
    if not isinstance(completed.stdout, bytes) or completed.stderr != b"":
        return {}, {}, "the process table (Win32_Process) returned unusable streams", {}, {}
    try:
        table = completed.stdout.decode("utf-8")
        if not table.endswith("\0\0"):
            raise ValueError
        for record in table[:-2].split("\0"):
            pid_text, parent_text, created_text, executable, cmdline = record.split("\t", 4)
            if not all(re.fullmatch("[0-9]+", n) for n in (pid_text, parent_text, created_text or "0")):
                raise ValueError
            pid = int(pid_text)
            if pid in command_lines:
                raise ValueError
            command_lines[pid] = cmdline
            parents[pid] = int(parent_text)
            if executable:
                executables[pid] = executable
            if created_text:
                creations[pid] = int(created_text)
    except ValueError:
        # Never publish a partial ownership chain or quote process data.
        return {}, {}, "the process table (Win32_Process) answered without a readable row", {}, {}
    return command_lines, parents, "", executables, creations


def _command_lines() -> dict[int, str]:
    return _process_table()[0]


def _parent_map() -> dict[int, int]:
    return _process_table()[1]


def _process_table_failure() -> str:
    """Why the process table could not be read, or "" when it was."""
    return _process_table()[2]


def _executable_map() -> dict[int, str]:
    return _process_table()[3]


def _creation_map() -> dict[int, int]:
    return _process_table()[4]
