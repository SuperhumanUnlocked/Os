"""
---
Header_Standard: "V1.4"
Title: "Deploy Single-Flight"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.DeviceAgents"
FilePath: "Gepetto/EC/device_agents/deploy/single_flight.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Cross-process, non-blocking, OS-released single-flight over one target
  device's deploy sequence. Held from the first shared-effect step through
  activation; a second caller is refused and performs no leg.
DocID: "da-deploy-single-flight-001"
Visibility: "Visible"
Calls: ["Gepetto.Persistence"]
DependsOn:
  - "Gepetto.Persistence"
---

Runs on the MainHost only, like the rest of `deploy/`.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

# The result class a refused caller reports. Named here, beside the mechanism
# that produces it, and re-exported by `ops` with the other D8 classes.
DEPLOY_IN_PROGRESS = "DEPLOY_IN_PROGRESS"

_LOCKS_DIR_NAME = "deploy-locks"

# Test seam, mirroring `binding._DEFAULT_BINDING_PATH`: `None` means "ask the
# state-root resolver", which happens per call, so importing this module reads
# no config. A test points it at `tmp_path` instead of reaching the operator's
# state root.
_DEFAULT_LOCKS_DIR: Optional[Path] = None

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


class DeployInProgressError(Exception):
    """Another process holds this device's deploy lock.

    Raised only by `single_flight`, and only before any leg has run. The
    callers in `ops` turn it into their own result shape; nothing else in the
    tree should let it escape.
    """

    def __init__(self, key: str, lock_path: Path) -> None:
        super().__init__(
            f"{DEPLOY_IN_PROGRESS}: another deploy to {key!r} is in flight "
            f"(lock {lock_path}); no step was taken"
        )
        self.key = key
        self.lock_path = lock_path


def device_key(binding: Any) -> str:
    """The identity this lock serialises on: `<ssh_user>@<host>`.

    What is actually contended is ONE directory — `~/.gepetto-deploy` in the
    remote account's home — which every deploy wipes and re-unpacks
    (`ops._activate_remote_cmd`, `ops._profiles_remote_cmd`). That directory is
    determined by the account the transport logs into and by nothing else, so
    the account is what the key must name.

    `device_id` is deliberately NOT the key even though it is the provisioned
    device identity. Two bindings for one host carrying different `device_id`s
    would take different locks and still race on the same directory, which is
    the failure this exists to prevent. The key names the shared resource, not
    the administrative label.

    Known limit, stated rather than hidden: two SPELLINGS of one host — a name
    and its IP, or a short name and an FQDN — produce two keys and therefore do
    not exclude each other. Closing that needs a resolution step on the
    MainHost, which is a larger question than this lock.
    """
    ssh_user = getattr(binding, "ssh_user", None)
    host = getattr(binding, "host", None)
    if not ssh_user or not host:
        # Fail closed: a binding that cannot name its target cannot be
        # serialised against other deploys to that target, and proceeding
        # unserialised is the exact condition this module removes.
        raise ValueError(
            "deploy single-flight needs a binding with ssh_user and host; "
            f"got ssh_user={ssh_user!r} host={host!r}"
        )
    return f"{ssh_user}@{host}"


def locks_dir(*, override: Optional[Path] = None) -> Path:
    """Where device lock files live: `<state root>/deploy-locks`.

    On the state root rather than in the checkout, because the lock is
    operator state about a live machine, and because two worktrees of the same
    repository must contend on ONE file — a lock under a lane's own tree would
    let two lanes deploy to one device at the same moment, which is the
    scenario `device_agents/FACT_SHEET.md` already names as forbidden.
    """
    if override is not None:
        return Path(override)
    if _DEFAULT_LOCKS_DIR is not None:
        return Path(_DEFAULT_LOCKS_DIR)
    from Gepetto.persistence.state_root import resolve_state_root

    return resolve_state_root() / _LOCKS_DIR_NAME


def lock_path_for(key: str, *, override: Optional[Path] = None) -> Path:
    """The lock file for one device key.

    The readable part is sanitised for the filesystem and a digest of the RAW
    key is appended, so two keys that sanitise to the same characters still get
    different files. Without the digest, `a@b/c` and `a@b_c` would share a lock
    and silently serialise two unrelated devices against each other.
    """
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
    readable = _SAFE.sub("_", key)[:64]
    return locks_dir(override=override) / f"{readable}.{digest}.lock"


# ---------------------------------------------------------------------------
# The primitive
#
# Requirements, in the order they constrain the choice:
#
#   cross-process  the four deploy triggers do not share a process, and the
#                  boot campaign runs its reconcile out-of-process on purpose
#                  (`bootstrap/campaign.py:850-862`), so an in-process lock
#                  cannot see it.
#   non-blocking   a second caller must be REFUSED, not queued. A queued
#                  deploy would run later against rows that have moved on.
#   OS-released    the holder dying must free it with no cleanup step and no
#                  PID or timestamp heuristic. `bootstrap/lock.py` is the
#                  other cross-process lock in the tree, but it is a HOLDER
#                  RECORD classified LIVE/STALE/UNKNOWN by psutil, and it
#                  carries one fixed meaning (the MainHost lifecycle mutation
#                  scope). It is therefore neither reusable here nor safe to
#                  widen.
#
# A byte-range lock on an open handle satisfies all three on both platforms:
# the kernel owns it, so it is gone the moment the process is, crash included.
# ---------------------------------------------------------------------------

if os.name == "nt":
    import msvcrt

    def _try_lock(handle) -> bool:
        # `msvcrt.locking` locks `nbytes` from the CURRENT position, so the
        # seek is part of the contract: every holder must lock the same byte
        # or two processes would take disjoint ranges and both proceed.
        # Locking past EOF is legal on Windows, so the file may stay empty.
        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(handle) -> None:
        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            # Closing the handle releases it regardless; an explicit unlock
            # that fails must not mask the outcome of the deploy itself.
            pass

else:  # pragma: no cover - the deploy path runs on the MainHost (Windows)
    import fcntl

    def _try_lock(handle) -> bool:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(handle) -> None:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass


@contextmanager
def single_flight(binding: Any, *, locks_dir_override: Optional[Path] = None):
    """Hold one target device's deploy lock for the whole `with` body.

    Yields the lock path. Raises `DeployInProgressError` — before yielding, so
    the body never starts — when another process already holds it.

    The body is expected to be the COMPLETE dangerous sequence: bundle build,
    transfer, remote unpack and activation. Acquiring later, around activation
    alone, would leave the staging wipe outside the lock, and the staging wipe
    is the step that destroys another deploy's unpacked bundle. The device's
    own `flock` in `activate.sh` is not a substitute for the same reason: it is
    taken after the unpack has already happened.

    Released on success and on every failure path, including an exception, by
    the `finally` below; and by the kernel if this process does not reach it.
    """
    key = device_key(binding)
    path = lock_path_for(key, override=locks_dir_override)
    path.parent.mkdir(parents=True, exist_ok=True)

    # "a+b": creates the file if absent, never truncates an existing one. A
    # truncating mode would rewrite a file another process currently holds a
    # range lock on.
    handle = open(path, "a+b")  # noqa: SIM115 - closed in the finally below
    try:
        if not _try_lock(handle):
            raise DeployInProgressError(key, path)
    except BaseException:
        handle.close()
        raise

    logger.debug("deploy single-flight acquired for %s (%s)", key, path)
    try:
        yield path
    finally:
        _unlock(handle)
        handle.close()
        logger.debug("deploy single-flight released for %s", key)
