"""ssh/scp orchestration of deploy, profiles-only deploy and bootstrap with
bounded, phase-classified legs; every failure maps to a result class and all
I/O goes through an injectable runner.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .binding import load_target_manifest
from .build import build_profiles_bundle
from .single_flight import (
    DEPLOY_IN_PROGRESS,
    DeployInProgressError,
    single_flight,
)
from .unit import SERVICE_NAME, render_unit

# === deployment result classes ===============================
#
# Every deploy_profiles() outcome is exactly one of these. They are the whole
# vocabulary the caller reasons over; nothing else escapes the function.
ACTIVATED = "ACTIVATED"
UNCHANGED = "UNCHANGED"
UNREACHABLE = "UNREACHABLE"
# The DEVICE refused because its own activate.sh lock was held. Distinct from
# DEPLOY_IN_PROGRESS, which is this MainHost refusing before it touched the
# device at all -- one says "the far end is busy", the other says "we did not
# go". `DEPLOY_IN_PROGRESS` is imported above from `single_flight`, which owns
# the mechanism that produces it, and re-exported here so a caller reads the
# whole D8 vocabulary off one module.
DEPLOYMENT_BUSY = "DEPLOYMENT_BUSY"
ACTIVATION_REFUSED = "ACTIVATION_REFUSED"
INVALID_RELEASE_ROLLED_BACK = "INVALID_RELEASE_ROLLED_BACK"
ROLLBACK_FAILED = "ROLLBACK_FAILED"
# The local side lost contact after activate.sh had started, or the device
# reported that it could not confirm the flip. Either way the activation may
# have completed, failed, or still be running: an operator must look. This is
# deliberately NOT folded into UNREACHABLE -- "never started" and "started, then
# I lost sight of it" call for different next actions.
ACTIVATION_UNVERIFIED = "ACTIVATION_UNVERIFIED"

# Which leg was in flight when the outcome was decided. A transfer failure is
# UNREACHABLE because activate.sh provably never ran; the same timeout during
# activation is UNVERIFIED because it provably did.
PHASE_BUILD = "build"
PHASE_TRANSFER = "transfer"
PHASE_ACTIVATE = "activate"
# Before any leg. A result carrying this phase is the proof that nothing was
# built, nothing was copied and the device was never addressed.
PHASE_LOCK = "lock"

# Process exit for a MainHost-side refusal. Outside activate.sh's declared
# 10-16 range on purpose: those codes are the DEVICE's answers, and this one
# says the device was never asked.
EXIT_DEPLOY_IN_PROGRESS = 17

# activate.sh exit codes -> result class. Every code the script's header
# declares appears here; an unlisted code is a contract gap and is surfaced as
# such rather than being guessed into the nearest class.
_ACTIVATE_EXIT_CLASS = {
    10: ACTIVATION_REFUSED,
    11: ACTIVATION_REFUSED,
    12: DEPLOYMENT_BUSY,
    13: ROLLBACK_FAILED,               # FIRST_ACTIVATION_FAILED: no prior state
    14: INVALID_RELEASE_ROLLED_BACK,
    15: ROLLBACK_FAILED,
    16: ACTIVATION_UNVERIFIED,
}

# How much stdout/stderr a result carries back. Enough to name the cause,
# bounded so a runaway remote cannot flood a caller's log.
_TAIL_BYTES = 4000


@dataclass(frozen=True)
class RemoteBudget:
    """Finite wall-clock ceiling for each remote leg, in seconds.

    Defaults are chosen from what each leg actually does, not from one blanket
    number: a profiles bundle is small (tens of KB) so a transfer that has not
    finished in a minute is a network fault, not slowness; activation stages,
    chmods, flips a symlink and asks the agent two questions, none of which
    involves a venv build, so it is bounded well under the 900 s the FULL
    deploy needs for `uv sync`.
    """

    transfer_s: float = 60.0
    activate_s: float = 180.0


@dataclass(frozen=True)
class ProfileDeployResult:
    """Outcome of one deploy_profiles() call. Never raises past the caller."""

    status: str
    phase: str
    profile_bundle_id: str | None = None
    returncode: int | None = None
    detail: str = ""
    stdout_tail: str = ""

    @property
    def ok(self) -> bool:
        return self.status in (ACTIVATED, UNCHANGED)


def _tail(text) -> str:
    if not text:
        return ""
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    return text[-_TAIL_BYTES:]

# activate.sh exit-code contract (D-4). 0 is OK or UNCHANGED (stdout token decides).
STATUS_MAP = {
    0: "OK",
    10: "VALIDATION_FAILED",
    11: "INTEGRITY_CONFLICT",
    12: "DEPLOYMENT_BUSY",
    13: "FIRST_ACTIVATION_FAILED",
    14: "ACTIVATION_FAILED_ROLLED_BACK",
    15: "ROLLBACK_FAILED",
    16: ACTIVATION_UNVERIFIED,
}

REMOTE_STAGING = "~/.os_organism-deploy"
DEFAULT_TIMEOUT = 900  # venv build on target is slow


# === low-level argv builders + announce-before-run ===

def _scp_argv(src, dst, *, batch):
    argv = ["scp"]
    if batch:
        argv += ["-o", "BatchMode=yes"]  # deploy: never prompt
    argv += [str(src), dst]
    return argv


def _ssh_argv(host, remote_cmd, *, interactive):
    argv = ["ssh"]
    if interactive:
        argv.append("-t")               # bootstrap: sudo/password prompts are fine
    else:
        argv += ["-o", "BatchMode=yes"]  # deploy: NOPASSWD is the precondition
    argv += [host, remote_cmd]
    return argv


def _run(runner, argv, *, capture=False, timeout=None):
    # Echo-before-run: the operator sees each command before it executes.
    print("+ " + " ".join(argv))
    kwargs = {}
    if capture:
        kwargs.update(capture_output=True, text=True)
    if timeout is not None:
        kwargs["timeout"] = timeout
    return runner(argv, **kwargs)


class _LegFailure(Exception):
    """One remote leg did not complete. Carries the phase that was in flight."""

    def __init__(self, phase, detail, *, timed_out=False):
        self.phase = phase
        self.detail = detail
        self.timed_out = timed_out
        super().__init__(detail)


def _run_leg(runner, argv, *, phase, timeout, capture=True):
    """Run one remote leg under a finite budget.

    Every way the leg can fail to produce a CompletedProcess -- timeout, a
    missing ssh/scp binary, any OSError from the spawn -- becomes a _LegFailure
    naming the phase. A non-zero exit code is NOT a failure here: the caller
    classifies it, because what a code means depends on which leg returned it.
    """
    try:
        return _run(runner, argv, capture=capture, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise _LegFailure(
            phase, f"{phase} exceeded its {timeout:g}s budget", timed_out=True,
        ) from None
    except FileNotFoundError as e:
        raise _LegFailure(phase, f"{phase} could not start: {e}") from None
    except OSError as e:
        raise _LegFailure(phase, f"{phase} failed to spawn: {e}") from None


# === bundle inspection (local tar read) ===

def read_bundle_ids(bundle_path):
    """(release_id, profile_bundle_id) read from the bundle's manifests.

    release_id is None for a profiles-only bundle, which carries no agent part
    and therefore no agent release to name. profile_bundle_id is the content
    identity of the profile set — not bundle_version, which is metadata and
    moves with the calendar even when the artefacts are identical.
    """
    with tarfile.open(bundle_path, "r:gz") as tar:
        names = set(tar.getnames())
        pm = json.load(tar.extractfile("profiles/profile-manifest.json"))
        release_id = None
        if "agent/release-manifest.json" in names:
            release_id = json.load(
                tar.extractfile("agent/release-manifest.json")
            )["release_id"]
    return release_id, pm["profile_bundle_id"]


def _target(binding):
    from . import _trial, build

    report = {k: getattr(binding, k) for k in ("device_id", "client_id", "agent_id", "device_name")}
    return dict(identity=report, account=binding.service_user, group=binding.service_group,
                payload=_trial._payload(), version=build.AGENT_VERSION)


def _transport_guard(name, digest):
    import re

    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", name):
        raise ValueError("unsafe bundle name")
    return [
        "exec 8</opt/os_organism",
        "flock -n 8 || exit 12",
        f'test "$(sha256sum < ~/{name} | cut -d" " -f1)" = {digest} || exit 11',
    ]


def _activate_remote_cmd(bundle_name, layout, agent, release_id, bundle_id, uv_bin, target, digest):
    activate = " ".join([
        "bash", f"{REMOTE_STAGING}/bundle/activate.sh",
        "--bundle", f"{REMOTE_STAGING}/bundle",
        "--agent-root", layout["agent_root"],
        "--profiles-root", layout["profiles_root"],
        "--release-id", release_id,
        "--bundle-id", bundle_id,
        "--service", SERVICE_NAME,
        "--port", str(agent["port"]),
        "--uv-bin", uv_bin, "--outer", "8", "--target", json.dumps(target).encode().hex(),
    ])
    return "\n".join([
        "set -e",
        *_transport_guard(bundle_name, digest),
        f"mkdir -p {REMOTE_STAGING}",
        f"mv -f ~/{bundle_name} {REMOTE_STAGING}/{bundle_name}",
        f"rm -rf {REMOTE_STAGING}/bundle && mkdir -p {REMOTE_STAGING}/bundle",
        f"tar xzf {REMOTE_STAGING}/{bundle_name} -C {REMOTE_STAGING}/bundle",
        activate,
    ])


def _profiles_remote_cmd(bundle_name, layout, agent, bundle_id, target, digest):
    """Unpack and activate a profiles-only bundle. No --release-id: the script
    refuses it in this mode, and there is no agent release to name."""
    activate = " ".join([
        "bash", f"{REMOTE_STAGING}/bundle/activate.sh",
        "--mode", "profiles", "--outer", "8", "--target", json.dumps(target).encode().hex(),
        "--bundle", f"{REMOTE_STAGING}/bundle",
        "--agent-root", layout["agent_root"],
        "--profiles-root", layout["profiles_root"],
        "--bundle-id", bundle_id,
        "--port", str(agent["port"]),
    ])
    return "\n".join([
        "set -e",
        *_transport_guard(bundle_name, digest),
        f"mkdir -p {REMOTE_STAGING}",
        f"mv -f ~/{bundle_name} {REMOTE_STAGING}/{bundle_name}",
        f"rm -rf {REMOTE_STAGING}/bundle && mkdir -p {REMOTE_STAGING}/bundle",
        f"tar xzf {REMOTE_STAGING}/{bundle_name} -C {REMOTE_STAGING}/bundle",
        activate,
    ])


def _classify_activation(result) -> tuple[str, str]:
    """(status, detail) for a completed activate.sh run."""
    rc = result.returncode
    out = (getattr(result, "stdout", "") or "")
    if isinstance(out, bytes):
        out = out.decode("utf-8", "replace")
    if rc == 0:
        return (UNCHANGED if "UNCHANGED" in out else ACTIVATED), ""
    status = _ACTIVATE_EXIT_CLASS.get(rc)
    if status is None:
        # An exit code activate.sh's header does not declare. Refusing to guess
        # is the point: a wrong class here either hides a live rollback failure
        # or invents one.
        return ACTIVATION_UNVERIFIED, (
            f"activate.sh returned undeclared exit {rc}; treat as unverified "
            "and inspect the device"
        )
    return status, STATUS_MAP.get(rc, f"UNKNOWN_{rc}")


def deploy_profiles(binding, release_dir, *, manifest=None, budget=None,
                    runner=subprocess.run, locks_dir=None) -> ProfileDeployResult:
    """Build a profiles-only bundle from `release_dir` and activate it.

    Three bounded legs -- build (local), transfer, activate -- each classified
    by the phase it was in. Nothing propagates: the caller always receives a
    ProfileDeployResult carrying one of the D8 classes.

    The phase distinction carries the meaning. A transfer that times out means
    activate.sh provably never started, so the device is untouched and the
    honest class is UNREACHABLE. The same timeout one leg later means it
    provably did start, and the outcome is genuinely unknown: ACTIVATION_UNVERIFIED.

    SINGLE-FLIGHT. All three legs run under one cross-process
    lock on this target device, taken before the build and released however the
    body ends. A second caller gets DEPLOY_IN_PROGRESS and runs no leg at all:
    the remote unpack wipes `~/.os_organism-deploy/bundle` before `activate.sh`
    takes the device's own flock, so two overlapping deploys could otherwise
    delete each other's staged bundle mid-flight.
    """
    try:
        with single_flight(binding, locks_dir_override=locks_dir):
            return _deploy_profiles_locked(
                binding, release_dir, manifest=manifest, budget=budget,
                runner=runner,
            )
    except DeployInProgressError as refusal:
        return ProfileDeployResult(
            status=DEPLOY_IN_PROGRESS, phase=PHASE_LOCK, detail=str(refusal),
        )


def _deploy_profiles_locked(binding, release_dir, *, manifest, budget,
                            runner) -> ProfileDeployResult:
    """The body of `deploy_profiles`, run with the device lock held."""
    budget = budget or RemoteBudget()
    if manifest is None:
        manifest = load_target_manifest(binding.target_type)
    layout, agent = manifest["layout"], manifest["agent"]
    host = f"{binding.ssh_user}@{binding.host}"

    tmp = Path(tempfile.mkdtemp(prefix="os_organism-profiles-"))
    try:
        try:
            bundle_path = build_profiles_bundle(
                release_dir, binding.client_id, tmp / "profiles.tar.gz",
            )
            _, bundle_id = read_bundle_ids(bundle_path)
        except Exception as e:  # noqa: BLE001 - build refusal is a result, not a crash
            return ProfileDeployResult(
                status=ACTIVATION_REFUSED, phase=PHASE_BUILD,
                detail=f"bundle build refused: {type(e).__name__}: {e}",
            )

        print(f"deploy profiles {bundle_id[:12]} -> {host} (client {binding.client_id})")
        bundle_name = bundle_path.name
        try:
            scp = _run_leg(
                runner, _scp_argv(bundle_path, f"{host}:{bundle_name}", batch=True),
                phase=PHASE_TRANSFER, timeout=budget.transfer_s,
            )
            if scp.returncode != 0:
                return ProfileDeployResult(
                    status=UNREACHABLE, phase=PHASE_TRANSFER,
                    profile_bundle_id=bundle_id, returncode=scp.returncode,
                    detail=f"scp failed (exit {scp.returncode})",
                    stdout_tail=_tail(getattr(scp, "stderr", "")),
                )

            remote = _profiles_remote_cmd(bundle_name, layout, agent, bundle_id, _target(binding),
                                          hashlib.sha256(bundle_path.read_bytes()).hexdigest())
            activate = _run_leg(
                runner, _ssh_argv(host, remote, interactive=False),
                phase=PHASE_ACTIVATE, timeout=budget.activate_s,
            )
        except _LegFailure as failure:
            # Transfer never reached the script; activation may have completed.
            status = (
                UNREACHABLE if failure.phase == PHASE_TRANSFER
                else ACTIVATION_UNVERIFIED
            )
            return ProfileDeployResult(
                status=status, phase=failure.phase,
                profile_bundle_id=bundle_id, detail=failure.detail,
            )

        status, detail = _classify_activation(activate)
        return ProfileDeployResult(
            status=status, phase=PHASE_ACTIVATE, profile_bundle_id=bundle_id,
            returncode=activate.returncode, detail=detail,
            stdout_tail=_tail(getattr(activate, "stdout", "")),
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def full_transfer(bundle_path, release_id, bundle_id, send):
    """Bind both IDs to one transfer snapshot. The window streams it under flock."""
    path = Path(bundle_path)
    raw = path.read_bytes()
    if read_bundle_ids(path) != (release_id, bundle_id) or path.read_bytes() != raw:
        raise OSError("full bundle changed before transfer")
    return send(path, raw, hashlib.sha256(raw).hexdigest())


def _push_and_activate(runner, host, layout, agent, bundle_path, release_id, bundle_id, uv_bin,
                       *, binding, interactive, timeout, transfer_timeout=None):
    """scp the bundle then run activate.sh in one ssh. Returns the activate
    CompletedProcess, or the failed scp CompletedProcess if the copy failed.

    Both legs are bounded. The transfer previously had no ceiling at all, so a
    stalled copy hung the deploy indefinitely with no way to tell that from a
    slow one.
    """
    bundle_name = Path(bundle_path).name
    if transfer_timeout is None:
        transfer_timeout = RemoteBudget().transfer_s
    target = _target(binding)
    checksum = None

    def copy(path, raw, digest):
        nonlocal checksum
        checksum = digest
        from . import _return, build

        try:
            release, profiles, _, scripts = _return.verify_contents(
                raw, digest, binding.client_id, target["payload"], bundle_id)
            tools = Path(build.__file__).parent
            if (release["release_id"] != release_id or release["agent"]["version"] != target["version"]
                    or profiles["min_agent_version"] != target["version"]
                    or scripts["_window_device.py"] != _return.standalone(tools)
                    or any(scripts[p.name] != p.read_bytes() for p in
                           (tools / "remote/activate.sh", tools / "remote/bundle_verify.py"))):
                raise ValueError("unexpected deployment tools or release")
        except (ValueError, TypeError, KeyError, tarfile.TarError):
            return subprocess.CompletedProcess([], 10, stdout="VALIDATION_FAILED")
        result = _run(runner, _scp_argv(path, f"{host}:{bundle_name}", batch=not interactive),
                      timeout=transfer_timeout)
        if not result.returncode and hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise OSError("full bundle changed during transfer")
        return result

    scp = full_transfer(bundle_path, release_id, bundle_id, copy)
    if scp.returncode != 0:
        return scp
    remote = _activate_remote_cmd(bundle_name, layout, agent, release_id, bundle_id, uv_bin, target, checksum)
    return _run(runner, _ssh_argv(host, remote, interactive=interactive),
                capture=not interactive, timeout=timeout)


def _report_activation(result) -> int:
    out = getattr(result, "stdout", "") or ""
    if out:
        print(out)
    rc = result.returncode
    if rc == 0:
        status = "UNCHANGED" if "UNCHANGED" in out else "OK"
    else:
        status = STATUS_MAP.get(rc, f"UNKNOWN_{rc}")
    print(f"activation status: {status} (exit {rc})")
    return rc


# === deploy (non-interactive) ===

def deploy(binding, manifest, bundle_path, *, timeout=DEFAULT_TIMEOUT,
           transfer_timeout=None, runner=subprocess.run, locks_dir=None) -> int:
    """Push a FULL bundle and activate it, under the same device lock.

    The full deploy stages into the same `~/.os_organism-deploy` the profiles
    deploy does (`_activate_remote_cmd`), so the two must exclude each other —
    a full deploy and a profiles reconcile overlapping on one device is exactly
    the collision the lock exists for, not a pair of unrelated operations.
    """
    try:
        with single_flight(binding, locks_dir_override=locks_dir):
            return _deploy_locked(
                binding, manifest, bundle_path, timeout=timeout,
                transfer_timeout=transfer_timeout, runner=runner,
            )
    except DeployInProgressError as refusal:
        print(str(refusal), file=sys.stderr)
        return EXIT_DEPLOY_IN_PROGRESS


def _deploy_locked(binding, manifest, bundle_path, *, timeout,
                   transfer_timeout, runner) -> int:
    host = f"{binding.ssh_user}@{binding.host}"
    release_id, bundle_id = read_bundle_ids(bundle_path)
    layout, agent = manifest["layout"], manifest["agent"]
    print(f"deploy {release_id} / {bundle_id} -> {host} (service {SERVICE_NAME})")
    try:
        result = _push_and_activate(
            runner, host, layout, agent, bundle_path, release_id, bundle_id,
            binding.uv_bin, binding=binding, interactive=False, timeout=timeout,
            transfer_timeout=transfer_timeout,
        )
    except subprocess.TimeoutExpired as e:
        # After the transfer the script has started, so a timeout leaves the
        # device in an unknown state -- say so instead of raising a traceback
        # that names neither the phase nor what to do about it.
        print(
            f"{ACTIVATION_UNVERIFIED}: a remote leg exceeded its budget "
            f"({e.timeout:g}s); the device state is unknown, inspect it before "
            "redeploying",
            file=sys.stderr,
        )
        return 16
    except OSError as e:
        print(f"{UNREACHABLE}: could not run the remote leg: {e}", file=sys.stderr)
        return 1
    if result.returncode != 0 and getattr(result, "stdout", None) is None:
        print(f"scp failed (exit {result.returncode})", file=sys.stderr)
        return result.returncode
    return _report_activation(result)


# === bootstrap (interactive; ssh -t) ===

class BootstrapStepFailed(Exception):
    """One bootstrap step did not succeed. Bootstrap stops rather than
    continuing over a device that is not in the state the next step assumes."""


def _checked(runner, argv, *, what, timeout=None, interactive=False):
    """Run a bootstrap leg and FAIL CLOSED on anything but exit 0.

    These legs used to discard their result entirely, so a failed identity write
    or a unit that never installed was silently followed by the next step -- and
    the first sign of it was a device that would not start.
    """
    try:
        result = _run(runner, argv, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        # Interactive legs pass timeout=None; report whatever bound actually fired.
        bound = timeout if timeout is not None else getattr(e, "timeout", None)
        limit = f"{bound:g}s" if bound is not None else "its"
        raise BootstrapStepFailed(f"{what}: exceeded {limit} budget") from None
    except OSError as e:
        raise BootstrapStepFailed(f"{what}: could not run ({e})") from None
    rc = getattr(result, "returncode", 0)
    if rc != 0:
        raise BootstrapStepFailed(f"{what}: exit {rc}")
    return result


def _provision_file(runner, host, content, home_name, dest, owner, *, extra_after="",
                    only_if_absent=False, transfer_timeout=None):
    # Render locally, scp to the operator's home, then sudo-place with correct owner.
    # only_if_absent: skip cp/chown when dest exists (re-bootstrap must not clobber
    # an active fallback); the home-temp cleanup still runs unconditionally.
    if transfer_timeout is None:
        transfer_timeout = RemoteBudget().transfer_s
    fd, tmp = tempfile.mkstemp(suffix=".provision")
    os.close(fd)
    try:
        Path(tmp).write_text(content, encoding="utf-8")
        _checked(
            runner, _scp_argv(tmp, f"{host}:{home_name}", batch=False),
            what=f"copy {dest}", timeout=transfer_timeout,
        )
        place = f"sudo cp {home_name} {dest} && sudo chown {owner} {dest}"
        if only_if_absent:
            place = f"test -f {dest} || ( {place} )"
        cmd = f"{place} && rm -f {home_name}"
        if extra_after:
            cmd += " && " + extra_after
        # Interactive (sudo may prompt), so no timeout: a human is at the keyboard.
        _checked(runner, _ssh_argv(host, cmd, interactive=True), what=f"place {dest}")
    finally:
        os.unlink(tmp)


def bootstrap(binding, manifest, bundle_path, *, runner=subprocess.run,
              locks_dir=None) -> int:
    """One-time interactive provisioning + first deploy.

    Every step fails closed: the first one that does not succeed stops the run
    and names itself, because each later step assumes the device reached the
    state the earlier ones were supposed to establish.

    Holds the device lock for the whole run, not only step 5. The provisioning
    steps write the layout, identity and unit that step 5's activation then
    depends on, so a concurrent deploy landing between them would be acting on
    a half-provisioned device.
    """
    try:
        with single_flight(binding, locks_dir_override=locks_dir):
            return _bootstrap(binding, manifest, bundle_path, runner=runner)
    except DeployInProgressError as refusal:
        print(str(refusal), file=sys.stderr)
        return EXIT_DEPLOY_IN_PROGRESS
    except BootstrapStepFailed as e:
        print(f"bootstrap stopped: {e}", file=sys.stderr)
        return 4


def _bootstrap(binding, manifest, bundle_path, *, runner=subprocess.run) -> int:
    host = f"{binding.ssh_user}@{binding.host}"
    layout, agent = manifest["layout"], manifest["agent"]
    agent_root, profiles_root = layout["agent_root"], layout["profiles_root"]
    owner = f"{binding.service_user}:{binding.service_group}"
    secrets = (manifest.get("prerequisites") or {}).get("secrets_env", "~/.config/os_organism/secrets.env")

    # Step 1 - preflight (report-only, no mutation).
    print("== step 1: preflight (report-only) ==")
    preflight = "; ".join([
        "python3 --version || echo 'python3: MISSING'",
        "docker --version || echo 'docker: MISSING'",
        f"test -f {secrets} && echo 'secrets: OK' || echo 'secrets: MISSING ({secrets})'",
        f"test -w $(dirname {REMOTE_STAGING}) && echo 'staging-parent: writable' || echo 'staging-parent: NOT writable'",
        "sudo -n true 2>/dev/null && echo 'nopasswd: yes (informational)' || echo 'nopasswd: no (bootstrap is password-gated anyway)'",
    ])
    # Report-only by design: a MISSING prerequisite is printed, not raised, but
    # the step itself must still have run.
    _checked(runner, _ssh_argv(host, preflight, interactive=True), what="preflight")

    # Step 2 - privileged one-time layout. Both roots are created and handed to
    # the service user here: activate.sh runs unprivileged and only creates
    # their subdirectories, so a profiles root under a root-owned parent
    # (/opt/os_organism) that bootstrap left out could never be activated.
    print("== step 2: create agent-root and profiles-root layout (sudo) ==")
    priv = (f"sudo mkdir -p {agent_root}/releases {agent_root}/config {profiles_root}/releases "
            f"&& sudo chown -R {owner} {agent_root} {profiles_root}")
    _checked(runner, _ssh_argv(host, priv, interactive=True),
             what="create agent-root and profiles-root layout")

    # Step 3 - identity.json (provisioning act; four binding fields only, D-8).
    print("== step 3: write identity.json ==")
    identity = json.dumps({
        "client_id": binding.client_id,
        "agent_id": binding.agent_id,
        "device_id": binding.device_id,
        "device_name": binding.device_name,
    }, indent=2)
    _provision_file(runner, host, identity, "~/.os_organism-identity.json",
                    f"{agent_root}/config/identity.json", owner)

    # Step 3b - loop fallback seed: agent.env=auto, only if absent. A re-bootstrap
    # must never overwrite an operator's active OS_ORGANISM_LOOP=asyncio fallback.
    _provision_file(runner, host, "OS_ORGANISM_LOOP=auto\n", "~/.os_organism-agent.env",
                    f"{agent_root}/config/agent.env", owner, only_if_absent=True)

    # Step 4 - systemd unit.
    print("== step 4: install systemd unit ==")
    unit_text = render_unit({
        "service_user": binding.service_user,
        "service_group": binding.service_group,
        "agent_root": agent_root,
        "profiles_root": profiles_root,
        "bind_host": agent["bind_host"],
        "port": agent["port"],
    })
    _provision_file(
        runner, host, unit_text, "~/.os_organism-unit.service",
        f"/etc/systemd/system/{SERVICE_NAME}.service", "root:root",
        extra_after=f"sudo systemctl daemon-reload && sudo systemctl enable {SERVICE_NAME}",
    )

    # Step 5 - first deploy (interactive; activate's first-deploy branch triggers naturally).
    print("== step 5: first deploy ==")
    release_id, bundle_id = read_bundle_ids(bundle_path)
    try:
        result = _push_and_activate(
            runner, host, layout, agent, bundle_path, release_id, bundle_id,
            binding.uv_bin, binding=binding, interactive=True, timeout=DEFAULT_TIMEOUT,
        )
    except subprocess.TimeoutExpired as e:
        raise BootstrapStepFailed(
            f"first deploy exceeded its {e.timeout:g}s budget; the device state "
            "is unknown"
        ) from None
    except OSError as e:
        raise BootstrapStepFailed(f"first deploy could not run: {e}") from None
    return _report_activation(result)
