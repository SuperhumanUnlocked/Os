"""Token resolution and typed ``version_check`` execution.

Every probe runs as an argv list with ``shell=False``. That is not stylistic:
the manifest is data, and if data could become a shell string then editing a
YAML comment would be a code-execution path. The three strategies differ only
in where the text comes from — a process, a file, or a manager — never in how
it is invoked.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROBE_TIMEOUT_SEC = 60


# --------------------------------------------------------------------------
# the child envelope
#
# Every child run against an OBSERVED environment — uv on a world, a world's
# own interpreter, a row's version_check — runs inside this envelope, whatever
# entry point started the reporter:
#
#   * an empty, neutral cwd: `python -c` puts the cwd first on sys.path, so a
#     launcher's checkout as cwd would let observed-venv code import from it;
#   * PYTHONDONTWRITEBYTECODE=1: an interpreter start in a sealed release must
#     not try to write bytecode into it;
#   * the variables below REMOVED, never set empty — an empty UV_PROJECT made
#     uv read `--project` without a value;
#   * uv's cache under the run's --cache-dir, not the user's global one.
#
# Host-side calls (winget/npm enumeration in adapters.py) keep their env.
# --------------------------------------------------------------------------

ENVELOPE_REMOVED_VARIABLES = ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "VIRTUAL_ENV")
# Every variable with this prefix goes too: UV_PROJECT, UV_PROJECT_ENVIRONMENT.
ENVELOPE_REMOVED_PREFIXES = ("UV_PROJECT",)
CHILD_CWD_DIRNAME = "child-cwd"
UV_CACHE_DIRNAME = "uv-cache"


@dataclass(frozen=True)
class ChildEnvelope:
    """Where and with what environment an observed-environment child runs."""

    cwd: Path
    uv_cache: Path

    @classmethod
    def under(cls, cache_dir: Path) -> ChildEnvelope:
        return cls(Path(cache_dir) / CHILD_CWD_DIRNAME, Path(cache_dir) / UV_CACHE_DIRNAME)

    def environment(self, base: dict[str, str] | None = None) -> dict[str, str]:
        source = dict(os.environ if base is None else base)
        env = {
            key: value
            for key, value in source.items()
            if key.upper() not in ENVELOPE_REMOVED_VARIABLES
            and not key.upper().startswith(ENVELOPE_REMOVED_PREFIXES)
            and key.upper() != "UV_CACHE_DIR"
        }
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["UV_CACHE_DIR"] = str(self.uv_cache)
        return env

    def prepare(self) -> str | None:
        """Create the two directories; the problem that forbids a spawn, or None.

        The cwd must be EMPTY at every spawn. Something a child left there would
        sit first on the next child's import path, so a non-empty cwd refuses
        the spawn instead of being cleaned — this package never deletes.
        """
        try:
            self.cwd.mkdir(parents=True, exist_ok=True)
            self.uv_cache.mkdir(parents=True, exist_ok=True)
            leftover = sorted(entry.name for entry in self.cwd.iterdir())
        except OSError as exc:
            return f"child envelope unavailable: {type(exc).__name__}: {exc}"
        if leftover:
            return f"child envelope refused: neutral cwd {self.cwd} is not empty ({leftover[:5]})"
        return None


# A library call outside generate_report (a test, a REPL) still gets an
# envelope: one fixed location under the system temp dir, reused, never
# multiplied per run.
_FALLBACK_ENVELOPE = ChildEnvelope.under(Path(tempfile.gettempdir()) / "epoptis-child-envelope")
_ACTIVE_ENVELOPE: ContextVar[ChildEnvelope | None] = ContextVar("epoptis_child_envelope", default=None)


def observed_envelope() -> ChildEnvelope:
    """The envelope for the run in progress (``child_envelope``), else the fallback."""
    return _ACTIVE_ENVELOPE.get() or _FALLBACK_ENVELOPE


@contextmanager
def child_envelope(cache_dir: Path) -> Iterator[ChildEnvelope]:
    """Bind the envelope of one report run to its ``--cache-dir``."""
    envelope = ChildEnvelope.under(cache_dir)
    token = _ACTIVE_ENVELOPE.set(envelope)
    try:
        yield envelope
    finally:
        _ACTIVE_ENVELOPE.reset(token)


# A probe fails in exactly two ways, and the difference is worth keeping: the
# version source could not be read at all, or it was read and its answer could
# not be interpreted. These map onto the report's observation_status values, so
# an installed-side failure is typed the same way an upstream-side failure is.
PROBE_SOURCE_UNAVAILABLE = "source-unavailable"
PROBE_PARSE_FAILED = "parse-failed"


@dataclass(frozen=True)
class ProbeResult:
    value: str | None
    raw: str
    ok: bool
    error: str | None = None
    failure_kind: str | None = None
    #: The verified executable that answered, and why it is trusted; only for a
    #: binary whose origin is checked before it runs (``trusted_pwsh``).
    executable: str | None = None
    trust: str | None = None


def resolve_tokens(value: str | None, roots: dict[str, str]) -> str | None:
    """Expand ``%TOKEN%`` placeholders against the supplied roots.

    An unknown token is left untouched rather than blanked, so a resolution
    failure shows up as a visibly unexpanded path instead of a plausible-looking
    wrong one.
    """
    if not value:
        return value
    out = value
    for token, root in roots.items():
        out = out.replace(token, root)
    return out


TOOLS_ROOT_TOKEN = "%OS_ORGANISM_TOOLS_ROOT%"
INSTANCE_ROOT_TOKEN = "%OS_ORGANISM_INSTANCE_ROOT%"
PROGRAMFILES_X86_TOKEN = "%PROGRAMFILES_X86%"
#: The observed tree's code package directory, from its validated layout
#: (``worlds.observed_package``, BL-205): ``<root>/os_organism`` for a checkout
#: or a v2 release of that layout, ``<root>/Gepetto`` for a v1 release.
PACKAGE_ROOT_TOKEN = "%OS_ORGANISM_PACKAGE_ROOT%"


def default_roots(
    repo_root: Path,
    pm_root: str | None = None,
    *,
    tools_root: Path | None = None,
    instance_root: Path | None = None,
    package: str | None = None,
) -> dict[str, str]:
    """Token → root for one run.

    The tools and instance roots have no default and no environment fallback:
    both name machine-local locations outside every repository and release, so
    only the caller can say where they are. Unset, the token is
    simply absent and stays visibly unexpanded in every path that uses it.
    The package root follows the same rule: ``package`` is the observed tree's
    code package from its validated layout; ``None`` (no layout validates)
    leaves every package-relative path unexpanded.

    The 32-bit program root follows the same rule from the other side: it comes
    only from ``ProgramFiles(x86)``, which a 64-bit Windows sets and nothing else
    does. No default is invented for a host without one, so a row under it reads
    as unexpanded rather than as a guessed path.
    """
    roots = {
        "%OS_ORGANISM_OS_ROOT%": str(repo_root),
        "%PM_ROOT%": pm_root or os.environ.get("OS_PM_HOME", ""),
        "%USERPROFILE%": os.environ.get("USERPROFILE", str(Path.home())),
        "%PROGRAMFILES%": os.environ.get("ProgramFiles", r"C:\Program Files"),
        "%SYSTEMROOT%": os.environ.get("SystemRoot", r"C:\Windows"),
    }
    program_files_x86 = os.environ.get("ProgramFiles(x86)")
    if program_files_x86:
        roots[PROGRAMFILES_X86_TOKEN] = program_files_x86
    if tools_root is not None:
        roots[TOOLS_ROOT_TOKEN] = str(tools_root)
    if instance_root is not None:
        roots[INSTANCE_ROOT_TOKEN] = str(instance_root)
    if package is not None:
        roots[PACKAGE_ROOT_TOKEN] = str(Path(repo_root) / package)
    return roots


def run_argv(
    argv: list[str], timeout: int = PROBE_TIMEOUT_SEC, envelope: ChildEnvelope | None = None
) -> tuple[bool, str, int]:
    """Run an argv vector, capturing merged output and the exit code.

    With ``envelope`` the child runs in its neutral cwd and environment (see
    :class:`ChildEnvelope`); an envelope that cannot be prepared is a spawn that
    did not happen, reported like a missing binary. Without one, the child
    inherits this process's cwd and environment (host-side calls).

    Returns ``(spawned, text, returncode)``. ``spawned`` is False only when the
    process could not be started at all; a non-zero exit is a *result*, not a
    failure, because several callers read meaning from it — ``uv export
    --locked`` exits non-zero precisely to say "this lock is not current".

    stdout and stderr are merged. That is deliberate for the probes, whose
    subjects write their version to either stream, and it is why
    :func:`.worlds.extract_tree_json` has to find a JSON document inside prose
    rather than assume it owns the whole buffer.
    """
    # Resolve argv[0] through PATH/PATHEXT before spawning. On Windows a
    # manager frequently ships as a .cmd shim — npm is the case that caught
    # this — and CreateProcess will not find a bare name that has no .exe.
    # shutil.which applies PATHEXT the way the shell would, without a shell.
    resolved = shutil.which(argv[0])
    if resolved:
        argv = [resolved, *argv[1:]]

    placement: dict[str, Any] = {}
    if envelope is not None:
        problem = envelope.prepare()
        if problem is not None:
            return False, problem, -1
        placement = {"cwd": str(envelope.cwd), "env": envelope.environment()}

    try:
        proc = subprocess.run(  # noqa: S603 - argv list, shell=False, no interpolation
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            encoding="utf-8",
            errors="replace",
            **placement,
        )
    except FileNotFoundError:
        return False, f"binary not found: {argv[0]}", -1
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout}s: {argv[0]}", -1
    except OSError as exc:
        return False, f"{type(exc).__name__}: {exc}", -1
    return True, (proc.stdout or "") + (proc.stderr or ""), proc.returncode


def run_argv_bytes(
    argv: list[str], timeout: int = PROBE_TIMEOUT_SEC, envelope: ChildEnvelope | None = None
) -> tuple[bool, bytes, bytes, int, str | None]:
    """Run an argv vector of an ALREADY RESOLVED executable, keeping raw bytes.

    For callers that must decode or bound the output themselves: an owner's
    response is size-checked before it is read as text, and ``wsl.exe`` writes
    UTF-16. No PATH resolution happens here — ``argv[0]`` must already be the
    verified executable — so this can never run an unverified shim.

    Returns ``(spawned, stdout, stderr, returncode, problem)``.
    """
    placement: dict[str, Any] = {}
    if envelope is not None:
        problem = envelope.prepare()
        if problem is not None:
            return False, b"", b"", -1, problem
        placement = {"cwd": str(envelope.cwd), "env": envelope.environment()}
    try:
        proc = subprocess.run(  # noqa: S603 - argv list, shell=False, no interpolation
            argv, capture_output=True, timeout=timeout, check=False, **placement
        )
    except FileNotFoundError:
        return False, b"", b"", -1, f"binary not found: {argv[0]}"
    except subprocess.TimeoutExpired:
        return False, b"", b"", -1, f"timed out after {timeout}s: {argv[0]}"
    except OSError as exc:
        return False, b"", b"", -1, f"{type(exc).__name__}: {exc}"
    return True, proc.stdout or b"", proc.stderr or b"", proc.returncode, None


def decode_console(raw: bytes) -> str:
    """Console bytes as text: UTF-16LE when the bytes say so, else UTF-8.

    ``wsl.exe`` writes UTF-16LE without a BOM; read as UTF-8 every second
    character would be a NUL and no regex would match. A NUL in the second
    byte of the first character is the signature, as is a UTF-16 BOM.
    """
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le", errors="replace")
    if len(raw) >= 2 and raw[1] == 0 and raw[0] != 0:
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8", errors="replace")


# --------------------------------------------------------------------------
# host consumers (BL-207 AP-1a, G8)
#
# A host tool that code invokes is resolved the way THAT consumer resolves it:
# a bare argv[0] through PATH, a declared absolute path as itself. The two
# modes never stand in for each other — a fixed path that is absent is
# absence, not a reason to look on PATH, and a PATH consumer gets what PATH
# gives even when a better-known copy exists elsewhere. Every PATH candidate
# is listed, because a name that more than one PATH entry answers (ssh: Git's
# and the System32 OpenSSH) is resolved by whichever entry the consumer's own
# launch environment puts first.
# --------------------------------------------------------------------------

CONSUMER_PATH = "path"
CONSUMER_FIXED = "fixed"


@dataclass(frozen=True)
class ConsumerResolution:
    name: str
    mode: str
    declared: str
    resolved: str | None
    candidates: tuple[str, ...]
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "mode": self.mode,
            "declared": self.declared,
            "resolved": self.resolved,
            "candidates": list(self.candidates),
            "reason": self.reason,
        }


def path_candidates(name: str, search_path: str | None = None) -> tuple[str, ...]:
    """Every PATH entry that answers ``name``, in PATH order, applying PATHEXT."""
    # os.get_exec_path: the PATH shutil.which itself searches, no environment read of our own.
    entries = os.get_exec_path() if search_path is None else search_path.split(os.pathsep)
    found: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        if not entry.strip():
            continue
        hit = shutil.which(name, path=entry)
        if hit is None:
            continue
        key = os.path.normcase(os.path.abspath(hit))
        if key not in seen:
            seen.add(key)
            found.append(hit)
    return tuple(found)


def resolve_consumer(
    name: str, mode: str, fixed: str | None = None, roots: dict[str, str] | None = None,
    search_path: str | None = None,
) -> ConsumerResolution:
    """Resolve one consumer's executable by that consumer's own mode."""
    if mode == CONSUMER_PATH:
        candidates = path_candidates(name, search_path)
        if not candidates:
            return ConsumerResolution(name, mode, name, None, (), f"no PATH entry answers {name!r}")
        reason = "first PATH entry that answers the bare name"
        if len(candidates) > 1:
            reason += f"; {len(candidates)} PATH entries answer it, so the consumer's launch PATH decides"
        return ConsumerResolution(name, mode, name, candidates[0], candidates, reason)
    if mode == CONSUMER_FIXED:
        if not fixed:
            raise ValueError(f"{name}: a fixed-path consumer declares its path")
        path = resolve_tokens(fixed, roots or {}) or fixed
        if "%" in path:
            return ConsumerResolution(name, mode, fixed, None, (), f"path token not expanded: {path}")
        if Path(path).is_file():
            return ConsumerResolution(name, mode, fixed, path, (path,), "declared absolute path")
        return ConsumerResolution(name, mode, fixed, None, (), f"declared path absent: {path} (PATH is not consulted)")
    raise ValueError(f"{name}: unknown consumer mode {mode!r}")


# --------------------------------------------------------------------------
# trusted PowerShell (BL-207 F207-09)
#
# The regular `pwsh --version` probe and the inventory's Rust Verify start the
# same shell, so one decision serves both: whose executable the first PATH
# entry leads to, settled before anything is started. Trusted is
#
#   * the machine-wide MSI location, <Program Files>\PowerShell\7\pwsh.exe, with
#     Program Files read from the machine's registry (an environment variable
#     belongs to whoever launched this process);
#   * the pwsh.exe of a Microsoft PowerShell package that Windows itself lists
#     as registered for this user and as deployed from the Store. The family
#     name carries the publisher id, a hash of the package's publisher.
#
# PATH decides which copy is meant, never whether it is trusted: a later
# trusted copy does not stand in for an untrusted first one, because a bare
# `pwsh` starts the first. What runs is always the verified payload, not the
# PATH entry. A path that merely looks like WindowsApps proves nothing.
# --------------------------------------------------------------------------

PWSH_PACKAGE_FAMILY = "Microsoft.PowerShell_8wekyb3d8bbwe"
PWSH_ORIGIN_MSI = "msi"
PWSH_ORIGIN_STORE = "store"
_PWSH_NAMES = ("pwsh", "pwsh.exe")
_PACKAGE_ORIGIN_STORE = 3  # appmodel.h PackageOrigin_Store
_FSCTL_GET_REPARSE_POINT = 0x000900A8


@dataclass(frozen=True)
class PwshDecision:
    """``path`` is the verified executable to start, or None: then ``reason`` says why nothing may run."""

    path: str | None
    origin: str | None
    reason: str


def _program_files() -> Path | None:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion") as key:
            return Path(winreg.QueryValueEx(key, "ProgramFilesDir")[0])
    except OSError:
        return None


def _store_pwsh() -> tuple[Path, ...]:
    """The pwsh.exe of every registered Store package of the PowerShell family."""
    import ctypes
    from ctypes import wintypes

    api = ctypes.WinDLL("kernelbase")
    count, length = wintypes.UINT(0), wintypes.UINT(0)
    # The sizing call: it "fails" with ERROR_INSUFFICIENT_BUFFER when there are packages.
    api.GetPackagesByPackageFamily(PWSH_PACKAGE_FAMILY, ctypes.byref(count), None, ctypes.byref(length), None)
    if not count.value:
        return ()
    names = (wintypes.LPWSTR * count.value)()
    buffer = ctypes.create_unicode_buffer(length.value)
    if api.GetPackagesByPackageFamily(
        PWSH_PACKAGE_FAMILY, ctypes.byref(count), names, ctypes.byref(length), buffer
    ):
        return ()
    found: list[Path] = []
    for name in names[: count.value]:
        origin = ctypes.c_int(-1)
        size = wintypes.UINT(32768)
        path = ctypes.create_unicode_buffer(size.value)
        if api.GetStagedPackageOrigin(name, ctypes.byref(origin)) or origin.value != _PACKAGE_ORIGIN_STORE:
            continue
        if api.GetPackagePathByFullName(name, ctypes.byref(size), path) == 0:
            found.append(Path(path.value) / "pwsh.exe")
    return tuple(found)


def _app_exec_target(path: str) -> str | None:
    """What a WindowsApps execution alias starts; None when ``path`` is no such alias.

    The alias is a reparse point no ordinary open follows. Its data is a
    version number and then NUL-separated strings: package family, application
    id, target executable, type. Read only to learn which copy PATH means; the
    target is compared with the verified ones, never started on its own word.
    """
    if os.lstat(path).st_reparse_tag != stat.IO_REPARSE_TAG_APPEXECLINK:
        return None
    import ctypes
    from ctypes import wintypes

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateFileW.restype = wintypes.HANDLE
    api.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    api.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                    wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID, wintypes.LPVOID]
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    # No access right, all sharing, OPEN_EXISTING, BACKUP_SEMANTICS | OPEN_REPARSE_POINT.
    handle = api.CreateFileW(path, 0, 7, None, 3, 0x02200000, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        buffer, returned = ctypes.create_string_buffer(16384), wintypes.DWORD(0)
        if not api.DeviceIoControl(handle, _FSCTL_GET_REPARSE_POINT, None, 0, buffer, len(buffer),
                                   ctypes.byref(returned), None):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        api.CloseHandle(handle)
    strings = buffer.raw[12:returned.value].decode("utf-16-le", errors="replace").split("\0")
    if len(strings) < 3 or not strings[2]:
        raise OSError(f"execution alias {path} names no target")
    return strings[2]


def trusted_pwsh(search_path: str | None = None) -> PwshDecision:
    """The one decision which PowerShell may be started. Starts nothing."""
    candidates = path_candidates("pwsh", search_path)
    if not candidates:
        return PwshDecision(None, None, "binary not found: no PATH entry answers 'pwsh'")
    first = candidates[0]
    if os.name != "nt":
        return PwshDecision(None, None, f"untrusted executable: {first} (no verifiable PowerShell origin off Windows)")
    try:
        target = _app_exec_target(first) or first
        program_files = _program_files()
        known = [] if program_files is None else [
            (program_files / "PowerShell" / "7" / "pwsh.exe", PWSH_ORIGIN_MSI,
             "the machine-wide installation under Program Files")
        ]
        known += [(exe, PWSH_ORIGIN_STORE, f"registered Store package {PWSH_PACKAGE_FAMILY}")
                  for exe in _store_pwsh()]
        for exe, origin, why in known:
            if exe.is_file() and os.path.samefile(target, exe):
                return PwshDecision(str(exe), origin, f"{why}; first PATH entry {first}")
    except OSError as exc:
        return PwshDecision(None, None, f"untrusted executable: {first}: its origin cannot be read "
                                        f"({type(exc).__name__}: {exc})")
    leads = "" if target == first else f" (leads to {target})"
    return PwshDecision(None, None, f"untrusted executable: {first}{leads} is neither the installation under "
                                    f"Program Files\\PowerShell\\7 nor a registered Store package "
                                    f"{PWSH_PACKAGE_FAMILY}; not started")


def probe(row: dict[str, Any], roots: dict[str, str]) -> ProbeResult:
    """Execute one row's ``version_check`` and apply its regex."""
    check = row["version_check"]
    strategy = check["strategy"]
    pattern = check["regex"]
    shell: PwshDecision | None = None

    if strategy == "file_read":
        path = Path(resolve_tokens(check["path"], roots) or "")
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError as exc:
            return ProbeResult(
                None, "", ok=False, error=f"{type(exc).__name__}: {exc}", failure_kind=PROBE_SOURCE_UNAVAILABLE
            )
    elif strategy in ("cli_regex", "manager_query"):
        binary = resolve_tokens(check["bin"], roots) or check["bin"]
        if binary.lower() in _PWSH_NAMES:
            shell = trusted_pwsh()
            if shell.path is None:
                return ProbeResult(None, "", ok=False, error=shell.reason, failure_kind=PROBE_SOURCE_UNAVAILABLE)
            binary = shell.path
        argv = [binary, *check.get("args", [])]
        ran, raw, _rc = run_argv(argv, envelope=observed_envelope())
        if not ran:
            return ProbeResult(None, "", ok=False, error=raw, failure_kind=PROBE_SOURCE_UNAVAILABLE)
    else:  # pragma: no cover - check 8 makes this unreachable
        return ProbeResult(
            None, "", ok=False, error=f"unknown strategy {strategy!r}", failure_kind=PROBE_SOURCE_UNAVAILABLE
        )

    match = re.search(pattern, raw.strip(), flags=re.MULTILINE)
    if not match:
        head = raw.strip().splitlines()[:1]
        return ProbeResult(
            None,
            raw.strip(),
            ok=False,
            error=f"regex {pattern!r} did not match output starting {head!r}",
            failure_kind=PROBE_PARSE_FAILED,
        )
    return ProbeResult(
        match.group(1), raw.strip(), ok=True,
        executable=shell.path if shell else None, trust=shell.reason if shell else None,
    )
