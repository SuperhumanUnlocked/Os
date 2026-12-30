"""Private MainHost EC client. The caller supplies independently approved bytes."""

import asyncio
import hashlib
import os
import re
from dataclasses import asdict, dataclass
from ipaddress import ip_address
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from os_organism.config import loader

from ..app.core.profile_inventory import TrialSummary, _canonical, _document, _hex
from . import binding, single_flight
from ._trial_ssh import channel
from .manifests import FileEntry, compute_agent_payload_id

_LIMIT = 32 << 20
_ROOT = Path(__file__).resolve().parents[1]


class OutcomeUnknown(RuntimeError):
    """Do not authorize another transition until original-target readback."""


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _payload():
    # Same inputs as build_bundle, without building or touching any profiles.
    paths = [_ROOT / name for name in ("pyproject.toml", "uv.lock", ".python-version")]
    paths.extend(p for p in (_ROOT / "app").rglob("*") if "__pycache__" not in p.parts and p.is_file())
    return compute_agent_payload_id([
        FileEntry(path=p.relative_to(_ROOT).as_posix(), sha256=_sha(p.read_bytes())) for p in paths
    ])


def _host(name):
    try:
        return ip_address(name)
    except ValueError:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", name):
            raise ValueError("invalid deployment host") from None
        return name.lower()


@dataclass(frozen=True)
class _Authority:
    machine: binding.Binding
    endpoint: str
    release: str
    trust: str
    locks: Path

    @property
    def target(self):
        return dict(device_id=self.machine.device_id, client_id=self.machine.client_id)

    @property
    def pending(self):
        # There is one configured target. Rebinding either name or ID must
        # not silently bypass the unresolved decision.
        return self.locks / "trial.pending"

    def unresolved(self):
        try:
            self.pending.lstat()
        except FileNotFoundError:
            return False
        return True

    def check(self):
        if _authority() != self:
            raise PermissionError("Trial deployment authority changed")


def _authority():
    refusal = binding.production_refusal()
    if refusal:
        raise PermissionError(refusal)
    if loader.spark_endpoint_is_defaulted():
        raise PermissionError("unprovisioned Agent endpoint")
    endpoint = loader.load_config().runtime_target.agent.endpoint
    url = urlsplit(endpoint)
    if (not url.hostname or url.scheme != "http" or url.port != 8000 or url.username is not None
            or url.query or url.fragment or url.path not in ("", "/")):
        raise ValueError("unexpected Agent endpoint")
    machines = list(binding.list_bindings().values())
    expected = _host(url.hostname)
    matches = [m for m in machines if _host(m.host) == expected]
    if len(matches) != 1:
        raise PermissionError("expected one deployment binding")
    machine = matches[0]
    if (machine.target_type != "dgx_spark" or machine.ssh_user != machine.service_user
            or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,63}", machine.ssh_user)
            or any(type(v) is not str or not v.strip() or v != v.strip() or len(v) > 256
                   or v.lower() == "local" or v.startswith("<") for v in (machine.client_id, machine.device_id))
            or sum(m.device_id == machine.device_id for m in machines) != 1):
        raise PermissionError("ambiguous or unprovisioned Trial target")
    trust = (Path.home() / ".ssh/known_hosts").read_bytes()
    if not trust.strip():
        raise PermissionError("missing SSH trust")
    return _Authority(machine, endpoint, _payload(), _sha(trust), single_flight.locks_dir())


def _summary(data):
    value = TrialSummary(**data)
    _hex(value.generation)
    if value.state == "EMPTY":
        expected = TrialSummary("local", "trial", value.generation, "EMPTY", None, None)
    else:
        if (not isinstance(value.display_name, str) or not value.display_name.strip()
                or not re.fullmatch(r"[^@\s]+@sha256:[a-f0-9]{64}", value.image)):
            raise ValueError("invalid Trial identity")
        expected = TrialSummary("local", "trial", value.generation, "ASSIGNED", _hex(value.session),
                                _hex(value.bundle), value.display_name, _hex(value.expected_identity),
                                _hex(value.revision), value.image)
    if data != asdict(expected):
        raise ValueError("invalid installed Trial summary")
    return data


def _intent(auth, order, package):
    if type(order) is not bytes or not 0 < len(order) <= _LIMIT:
        raise ValueError("invalid Trial order")
    cmd = _document(order, {"target", "release", "operation", "previous", "changed", "bundle", "launch"})
    if cmd["target"] != auth.target or cmd["release"] != auth.release:
        raise PermissionError("wrong target or payload")
    op, changed = cmd["operation"], cmd["changed"]
    if (type(changed) is not list or any(type(p) is not str or not PurePosixPath(p).is_absolute()
                                       or ".." in PurePosixPath(p).parts for p in changed)):
        raise ValueError("invalid withdrawals")
    if op == "initialize":
        if cmd["previous"] is not None or changed:
            raise ValueError("expected pristine initialization")
    elif op in ("assign", "clear"):
        if _summary(cmd["previous"])["state"] == "EMPTY" and op == "clear":
            raise ValueError("cannot clear empty Trial")
    else:
        raise ValueError("invalid Trial operation")
    launch = cmd["launch"]
    if op == "assign":
        if (type(package) is not bytes or not 0 < len(package) <= _LIMIT or _sha(package) != cmd["bundle"]
                or type(launch) is not dict or set(launch) - {"device"} != {
                    "profile", "revision", "expected_launch", "image", "argv", "budget", "assets"}):
            raise ValueError("unapproved Trial package")
    elif any(item is not None for item in (package, launch, cmd["bundle"])):
        raise ValueError("unexpected Trial launch")
    return cmd


def _challenge(raw, phase, deployment, previous, cmd, prepared):
    item = _document(raw, {"phase", "nonce", "deployment", "previous", "proposed"})
    nonce = _hex(item["nonce"])
    proposed = _summary(item["proposed"])
    if (item["phase"] != phase or item["deployment"] != deployment or item["previous"] != previous
            or (prepared and (nonce == prepared["nonce"] or proposed != prepared["proposed"]))
            or (previous and proposed["generation"] == previous["generation"])):
        raise PermissionError("stale or inconsistent Trial challenge")
    if cmd["operation"] == "assign":
        launch = cmd["launch"]
        if (proposed["state"] != "ASSIGNED" or proposed["session"] == previous["session"]
                or proposed["bundle"] != cmd["bundle"] or proposed["display_name"] != launch["profile"]
                or proposed["revision"] != launch["revision"] or proposed["image"] != launch["image"]
                or proposed["expected_identity"] != launch["expected_launch"]):
            raise PermissionError("unexpected Trial proposal")
    elif proposed["state"] != "EMPTY":
        raise PermissionError("expected empty Trial")
    return item


def _header(auth, order=b""):
    target = _canonical(auth.target)
    if len(target) > 4096:
        raise ValueError("oversized binding")
    return target, auth.release.encode(), auth.machine.ssh_user.encode(), order


def _channel(auth):
    if isinstance(auth, _Authority):
        return channel(auth.machine)
    return auth.open()


async def _readback(auth):
    auth.check()
    async with _channel(auth) as stream:
        await stream.send(*_header(auth))
        raw = await stream.receive()
    auth.check()
    return _summary(_document(raw, TrialSummary.__dataclass_fields__.keys()))


def _identity(auth):
    return dict(target=auth.target, release=auth.release, endpoint=auth.endpoint,
                account=single_flight.device_key(auth.machine), trust=auth.trust)


async def _recover(auth):
    try:
        with auth.pending.open("rb") as source:
            raw = source.read(65537)
            if len(raw) > 65536:
                raise ValueError("oversized pending Trial decision")
            saved = _document(raw, {"identity", "previous", "proposed"})
        if saved["identity"] != _identity(auth):
            raise PermissionError("original target required")
        actual = await _readback(auth)
        if actual not in (saved["previous"], saved["proposed"]):
            raise ValueError("unexpected installed generation")
        auth.pending.unlink()
        return actual
    except Exception as exc:
        raise OutcomeUnknown("original Trial outcome unresolved") from exc


async def _transition(auth, order, package):
    cmd = _intent(auth, order, package)
    previous = None if cmd["operation"] == "initialize" else await _readback(auth)
    if previous != cmd["previous"]:
        raise PermissionError("stale Trial predecessor")
    former = None
    if previous and previous["session"]:
        former = dict(generation=previous["generation"], session=previous["session"])
    deployment = dict(target=auth.target, release=auth.release, order=_sha(order))
    prepared = None
    armed = False
    auth.check()
    try:
        async with _channel(auth) as stream:
            await stream.send(*_header(auth, order), package or b"")
            for phase in ("prepare", "commit"):
                raw = await stream.receive(90 if phase == "prepare" else 3630)
                item = _challenge(raw, phase, deployment, previous, cmd, prepared)
                reply = _canonical(dict(authorize=item, former=former))
                if len(reply) > 65536:
                    raise ValueError("oversized authorization")
                auth.check()
                if phase == "prepare":
                    prepared = item
                else:
                    # A crash after this point must also require reconciliation
                    # in the next CLI process, including lost initialization.
                    with auth.pending.open("xb") as marker:
                        marker.write(_canonical(dict(identity=_identity(auth), previous=previous,
                                                     proposed=item["proposed"])))
                        marker.flush()
                        os.fsync(marker.fileno())
                    armed = True
                await stream.send(reply)
            if await stream.receive() != _canonical(prepared["proposed"]):
                raise ValueError("unexpected Trial result")
        auth.check()
        auth.pending.unlink()
        return prepared["proposed"]
    except Exception as exc:
        if not armed:
            raise
        if not isinstance(auth, _Authority):
            raise OutcomeUnknown("reconcile Development receipt explicitly") from exc
        actual = await _recover(auth)
        if actual == prepared["proposed"]:
            return actual
        raise RuntimeError("Trial predecessor retained; verify withdrawals before new intent") from exc


def readback():
    """Return current verified summary, resolving any pending decision first."""
    auth = _authority()
    with single_flight.single_flight(auth.machine):
        auth.check()
        return asyncio.run(_recover(auth) if auth.unresolved() else _readback(auth))


def transition(order: bytes, package: bytes | None = None):
    """Consume canonical EC-approved bytes once. Never infer initialization."""
    auth = _authority()
    with single_flight.single_flight(auth.machine):
        auth.check()
        if auth.unresolved():
            raise OutcomeUnknown("explicit original-target readback required")
        return asyncio.run(_transition(auth, order, package))
