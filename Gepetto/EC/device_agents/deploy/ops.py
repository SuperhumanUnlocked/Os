"""
---
Header_Standard: "V1.4"
Title: "Remote Deploy and Bootstrap Ops"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.DeviceAgents"
FilePath: "Gepetto/EC/device_agents/deploy/ops.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  ssh/scp orchestration. deploy(): non-interactive push + run activate.sh,
  mapping its exit codes to named statuses. bootstrap(): interactive (ssh -t)
  one-time provisioning (dirs, identity.json, unit, first deploy). All I/O
  goes through an injectable runner so tests mock it (zero real ssh).
DocID: "da-ops-001"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

import json
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from .unit import SERVICE_NAME, render_unit

# The local side lost contact before the device reported an outcome: the
# activation may have completed, failed or still be running. Declared here so
# both sides name the same state; nothing raises it yet (WO-4-B2 owns the
# timeout path that produces it, WO-4-B1b the device half).
ACTIVATION_UNVERIFIED = "ACTIVATION_UNVERIFIED"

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

REMOTE_STAGING = "~/.gepetto-deploy"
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


def _activate_remote_cmd(bundle_name, layout, agent, release_id, bundle_id, uv_bin):
    activate = " ".join([
        "bash", f"{REMOTE_STAGING}/bundle/activate.sh",
        "--bundle", f"{REMOTE_STAGING}/bundle",
        "--agent-root", layout["agent_root"],
        "--profiles-root", layout["profiles_root"],
        "--release-id", release_id,
        "--bundle-id", bundle_id,
        "--service", SERVICE_NAME,
        "--port", str(agent["port"]),
        "--uv-bin", uv_bin,
    ])
    return "\n".join([
        "set -e",
        f"mkdir -p {REMOTE_STAGING}",
        f"mv -f ~/{bundle_name} {REMOTE_STAGING}/{bundle_name}",
        f"rm -rf {REMOTE_STAGING}/bundle && mkdir -p {REMOTE_STAGING}/bundle",
        f"tar xzf {REMOTE_STAGING}/{bundle_name} -C {REMOTE_STAGING}/bundle",
        activate,
    ])


def _push_and_activate(runner, host, layout, agent, bundle_path, release_id, bundle_id, uv_bin,
                       *, interactive, timeout):
    """scp the bundle then run activate.sh in one ssh. Returns the activate
    CompletedProcess, or the failed scp CompletedProcess if the copy failed."""
    bundle_name = Path(bundle_path).name
    scp = _run(runner, _scp_argv(bundle_path, f"{host}:{bundle_name}", batch=not interactive))
    if scp.returncode != 0:
        return scp
    remote = _activate_remote_cmd(bundle_name, layout, agent, release_id, bundle_id, uv_bin)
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

def deploy(binding, manifest, bundle_path, *, timeout=DEFAULT_TIMEOUT, runner=subprocess.run) -> int:
    host = f"{binding.ssh_user}@{binding.host}"
    release_id, bundle_id = read_bundle_ids(bundle_path)
    layout, agent = manifest["layout"], manifest["agent"]
    print(f"deploy {release_id} / {bundle_id} -> {host} (service {SERVICE_NAME})")
    result = _push_and_activate(runner, host, layout, agent, bundle_path, release_id, bundle_id,
                                binding.uv_bin, interactive=False, timeout=timeout)
    if result.returncode != 0 and getattr(result, "stdout", None) is None:
        print(f"scp failed (exit {result.returncode})", file=sys.stderr)
        return result.returncode
    return _report_activation(result)


# === bootstrap (interactive; ssh -t) ===

def _provision_file(runner, host, content, home_name, dest, owner, *, extra_after="", only_if_absent=False):
    # Render locally, scp to the operator's home, then sudo-place with correct owner.
    # only_if_absent: skip cp/chown when dest exists (re-bootstrap must not clobber
    # an active fallback); the home-temp cleanup still runs unconditionally.
    fd, tmp = tempfile.mkstemp(suffix=".provision")
    os.close(fd)
    try:
        Path(tmp).write_text(content, encoding="utf-8")
        _run(runner, _scp_argv(tmp, f"{host}:{home_name}", batch=False))
        place = f"sudo cp {home_name} {dest} && sudo chown {owner} {dest}"
        if only_if_absent:
            place = f"test -f {dest} || ( {place} )"
        cmd = f"{place} && rm -f {home_name}"
        if extra_after:
            cmd += " && " + extra_after
        _run(runner, _ssh_argv(host, cmd, interactive=True))
    finally:
        os.unlink(tmp)


def bootstrap(binding, manifest, bundle_path, *, runner=subprocess.run) -> int:
    host = f"{binding.ssh_user}@{binding.host}"
    layout, agent = manifest["layout"], manifest["agent"]
    agent_root, profiles_root = layout["agent_root"], layout["profiles_root"]
    owner = f"{binding.service_user}:{binding.service_group}"
    secrets = (manifest.get("prerequisites") or {}).get("secrets_env", "~/.config/gepetto/secrets.env")

    # Step 1 - preflight (report-only, no mutation).
    print("== step 1: preflight (report-only) ==")
    preflight = "; ".join([
        "python3 --version || echo 'python3: MISSING'",
        "docker --version || echo 'docker: MISSING'",
        f"test -f {secrets} && echo 'secrets: OK' || echo 'secrets: MISSING ({secrets})'",
        f"test -w $(dirname {REMOTE_STAGING}) && echo 'staging-parent: writable' || echo 'staging-parent: NOT writable'",
        "sudo -n true 2>/dev/null && echo 'nopasswd: yes (informational)' || echo 'nopasswd: no (bootstrap is password-gated anyway)'",
    ])
    _run(runner, _ssh_argv(host, preflight, interactive=True))

    # Step 2 - privileged one-time layout.
    print("== step 2: create agent-root layout (sudo) ==")
    priv = (f"sudo mkdir -p {agent_root}/releases {agent_root}/config "
            f"&& sudo chown -R {owner} {agent_root}")
    _run(runner, _ssh_argv(host, priv, interactive=True))

    # Step 3 - identity.json (provisioning act; four binding fields only, D-8).
    print("== step 3: write identity.json ==")
    identity = json.dumps({
        "client_id": binding.client_id,
        "agent_id": binding.agent_id,
        "device_id": binding.device_id,
        "device_name": binding.device_name,
    }, indent=2)
    _provision_file(runner, host, identity, "~/.gepetto-identity.json",
                    f"{agent_root}/config/identity.json", owner)

    # Step 3b - loop fallback seed: agent.env=auto, only if absent (D5). A re-bootstrap
    # must never overwrite an operator's active GEPETTO_LOOP=asyncio fallback.
    _provision_file(runner, host, "GEPETTO_LOOP=auto\n", "~/.gepetto-agent.env",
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
        runner, host, unit_text, "~/.gepetto-unit.service",
        f"/etc/systemd/system/{SERVICE_NAME}.service", "root:root",
        extra_after=f"sudo systemctl daemon-reload && sudo systemctl enable {SERVICE_NAME}",
    )

    # Step 5 - first deploy (interactive; activate's first-deploy branch triggers naturally).
    print("== step 5: first deploy ==")
    release_id, bundle_id = read_bundle_ids(bundle_path)
    result = _push_and_activate(runner, host, layout, agent, bundle_path, release_id, bundle_id,
                                binding.uv_bin, interactive=True, timeout=DEFAULT_TIMEOUT)
    return _report_activation(result)
