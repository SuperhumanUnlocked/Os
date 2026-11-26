"""The build context of a store generation (BL-195): who may build which one.

A candidate release builds its own store generation before it is current,
under the release lock, as a direct child of the lock holder. It is not the
active release, so ``admit_state_path`` refuses it everywhere -- except inside
its own generation while that generation is BUILDING and the context this
module opened is still open (``state_root._admit_build``). Nothing else grants
that: no environment variable, flag, argument or file.

``open_build_context(release_lock)`` makes five checks, in order, every
refusal before any write (``AdmissionRefused``, each its own code):

1. ``BUILD_IDENTITY_INVALID`` -- the executing tree: a valid, non-rehearsal
   release manifest at ``<ProdRoot>/releases/<id>``, capable
   (``store_generation.tree_is_capable``), no ``.git`` at or above it, the
   state root outside it. Not the active release: that is the point.
2. ``RELEASE_LOCK_NOT_HELD`` -- the release lock: closed key set, op release,
   tag, token, ``pid`` == this process's parent, attempt id
   (``migration_admission._read_lock``).
3. ``RELEASE_RECEIPT_INVALID`` / ``GENERATION_FREEZE_INVALID`` -- the receipt
   the lock names: tag, commit, phase BUILDING, and its ``generation`` block,
   whose ``outgoing`` names a freeze record that is present, valid, complete,
   of that generation, and whose file sha256 equals ``freeze_sha256``.
4. ``BUILD_SOURCE_INVALID`` -- the source, from what ``current`` resolves to:
   a capable outgoing tree is copied from ``generations/<outgoing id>``, which
   must exist and be valid (never a fallback to base); a pre-generation
   outgoing tree is copied from the base stores, and the record is
   ``base.json``. A receipt that disagrees with the tree refuses.
5. ``BUILD_TARGET_INVALID`` -- the paths: the target is
   ``<state root>/generations/<this release id>`` (canonical, parent the
   generations directory), absent; no reparse point below the state root on
   the source or the target.

One context per process. ``BuildContext.recheck()`` re-proves the lock and the
receipt before every write; build admission runs it at every admission.
``is_production_root`` stays False for the candidate throughout.
"""
from __future__ import annotations

import hmac
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from Gepetto.persistence import state_root as _state_root
from Gepetto.persistence import store_generation as generation
from Gepetto.persistence.migration_admission import (
    BUILD_PHASES,
    LOCK_NAME,
    RECEIPT_DIR,
    RELEASE_LOCK_NOT_HELD,
    RELEASE_RECEIPT_INVALID,
    AdmissionRefused,
    _read_json,
    _read_lock,
    _read_receipt,
    read_generation_block,
)
from Gepetto.persistence.state_root import ReleaseIdentity, ReleaseManifestError

BUILD_IDENTITY_INVALID = "BUILD_IDENTITY_INVALID"
GENERATION_FREEZE_INVALID = "GENERATION_FREEZE_INVALID"
BUILD_SOURCE_INVALID = "BUILD_SOURCE_INVALID"
BUILD_TARGET_INVALID = "BUILD_TARGET_INVALID"
BUILD_CONTEXT_OPEN = "BUILD_CONTEXT_OPEN"

_RELEASES_DIR_NAME = "releases"
_CURRENT_LINK_NAME = "current"
_PURPOSE = "a store-generation build"


@dataclass(frozen=True)
class BuildContext:
    """The leave to build ``target`` from ``source`` in this attempt.

    ``identity`` is the candidate's own tree; ``source`` the outgoing
    generation directory, or the state root when the source is the base
    layout; ``frozen`` the source files the freeze record lists. Used as a
    context manager it closes itself.
    """

    attempt_id: str
    lock_path: Path
    lock_pid: int
    lock_token: str
    identity: ReleaseIdentity
    source: Path
    target: Path
    frozen: tuple[generation.FileRecord, ...]
    outgoing: str
    freeze_record: Path
    freeze_sha256: str
    receipt_path: Path

    def recheck(self) -> None:
        """Re-prove, right before a write: the same lock holder (this process's
        parent), the same receipt in phase BUILDING with the same generation
        block, and the freeze record unchanged. ``AdmissionRefused`` otherwise."""
        try:
            doc = _read_json(self.lock_path)
        except (OSError, UnicodeDecodeError, ValueError) as error:
            raise AdmissionRefused(RELEASE_LOCK_NOT_HELD, self.lock_path,
                                   f"gone or unreadable ({error})") from error
        if (not isinstance(doc, dict) or doc.get("pid") != self.lock_pid
                or doc.get("pid") != os.getppid() or doc.get("attempt_id") != self.attempt_id
                or not isinstance(doc.get("token"), str)
                or not hmac.compare_digest(doc["token"], self.lock_token)):
            raise AdmissionRefused(RELEASE_LOCK_NOT_HELD, self.lock_path,
                                   "the lock changed since the build context was opened")
        prod_root = self.lock_path.parent
        receipt = _read_receipt(prod_root, self.identity, self.attempt_id,
                                phases=BUILD_PHASES, purpose=_PURPOSE)
        block = read_generation_block(receipt, self.receipt_path)
        if block != {"outgoing": self.outgoing, "freeze_sha256": self.freeze_sha256}:
            raise AdmissionRefused(RELEASE_RECEIPT_INVALID, self.receipt_path,
                                   "the generation block changed since the build context was opened")
        try:
            digest = generation.file_sha256(self.freeze_record)
        except OSError as error:
            raise AdmissionRefused(GENERATION_FREEZE_INVALID, self.freeze_record,
                                   f"unreadable ({error})") from error
        if digest != self.freeze_sha256:
            raise AdmissionRefused(GENERATION_FREEZE_INVALID, self.freeze_record,
                                   "the freeze record changed since the build context was opened")

    def close(self) -> None:
        """Close this context: build admission ends with it."""
        global _OPEN
        if _OPEN is self:
            _OPEN = None

    def __enter__(self) -> "BuildContext":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


_OPEN: Optional[BuildContext] = None


def open_context() -> Optional[BuildContext]:
    """The build context open in this process, or ``None``."""
    return _OPEN


def open_build_context(release_lock: Optional[str]) -> BuildContext:
    """Check the five conditions (module docstring) and open the context.

    Every refusal comes before any write, and this function writes nothing.
    """
    global _OPEN
    identity = _check_identity()
    if _OPEN is not None:
        raise AdmissionRefused(BUILD_CONTEXT_OPEN, _OPEN.target,
                               "a build context is already open in this process")
    prod_root = identity.root.parent.parent
    lock_path = prod_root / LOCK_NAME
    if not release_lock:
        raise AdmissionRefused(RELEASE_LOCK_NOT_HELD, lock_path, "no release lock token was given")
    lock = _read_lock(prod_root, identity, release_lock)
    receipt_path = prod_root / RECEIPT_DIR / f"{lock['attempt_id']}.json"
    receipt = _read_receipt(prod_root, identity, lock["attempt_id"],
                            phases=BUILD_PHASES, purpose=_PURPOSE)
    block = read_generation_block(receipt, receipt_path)
    record_path, record = _check_freeze(identity, block)
    state = _state_root.resolve_state_root().resolve()
    source = _check_source(prod_root, identity, receipt, receipt_path, block, state)
    target = _check_target(identity, state, source)
    context = BuildContext(
        attempt_id=lock["attempt_id"], lock_path=lock_path, lock_pid=lock["pid"],
        lock_token=lock["token"], identity=identity, source=source, target=target,
        frozen=record.files, outgoing=block["outgoing"], freeze_record=record_path,
        freeze_sha256=block["freeze_sha256"], receipt_path=receipt_path,
    )
    _OPEN = context
    return context


# --------------------------------------------------------------------------
# The five checks
# --------------------------------------------------------------------------


def _identity_refused(path: Path, detail: str) -> AdmissionRefused:
    return AdmissionRefused(BUILD_IDENTITY_INVALID, path, detail)


def _check_identity() -> ReleaseIdentity:
    try:
        identity = _state_root.release_identity()
    except ReleaseManifestError as error:
        raise _identity_refused(error.path, str(error)) from error
    if identity is None:
        raise _identity_refused(Path.cwd(), "the executing code has no release manifest")
    root = identity.root
    if identity.rehearsal:
        raise _identity_refused(root, "a rehearsal release never gets a store generation")
    if root.parent.name.lower() != _RELEASES_DIR_NAME:
        raise _identity_refused(root, f"the tree does not lie at <ProdRoot>\\{_RELEASES_DIR_NAME}\\<id>")
    if not generation.tree_is_capable(root):
        raise _identity_refused(root, f"the tree is not capable (no {generation.CAPABILITY_FILE})")
    if _state_root._inside_vcs_tree(root):
        raise _identity_refused(root, "a .git entry lies at or above the tree")
    try:
        state = _state_root.resolve_state_root().resolve()
    except Exception as error:  # noqa: BLE001 -- any unresolvable state root refuses
        raise _identity_refused(root, f"the state root cannot be resolved ({error})") from error
    if state.is_relative_to(root):
        raise _identity_refused(root, f"the state root {state} lies inside the tree")
    return identity


def _check_freeze(identity: ReleaseIdentity, block: dict[str, str]
                  ) -> tuple[Path, generation.FreezeRecord]:
    outgoing = block["outgoing"]
    if outgoing != generation.BASE_GENERATION and generation.release_id_problem(outgoing) is not None:
        raise AdmissionRefused(GENERATION_FREEZE_INVALID, identity.root,
                               f"generation.outgoing {outgoing!r} names no freeze record")
    path = generation.freeze_record_path(identity.root, outgoing)
    try:
        record = generation.read_freeze_record(path)
        digest = generation.file_sha256(path)
    except (generation.FreezeRecordError, OSError) as error:
        raise AdmissionRefused(GENERATION_FREEZE_INVALID, path, str(error)) from error
    if record.generation != outgoing:
        raise AdmissionRefused(GENERATION_FREEZE_INVALID, path,
                               f"the record freezes {record.generation!r}, the receipt names {outgoing!r}")
    if not record.complete:
        raise AdmissionRefused(GENERATION_FREEZE_INVALID, path, "the freeze record is not complete")
    if digest != block["freeze_sha256"]:
        raise AdmissionRefused(GENERATION_FREEZE_INVALID, path,
                               f"sha256 {digest}, the receipt binds {block['freeze_sha256']}")
    return path, record


def _source_refused(path: Path, detail: str) -> AdmissionRefused:
    return AdmissionRefused(BUILD_SOURCE_INVALID, path, detail)


def _check_source(prod_root: Path, identity: ReleaseIdentity, receipt: dict[str, Any],
                  receipt_path: Path, block: dict[str, str], state: Path) -> Path:
    current = prod_root / _CURRENT_LINK_NAME
    try:
        outgoing_tree = current.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise _source_refused(current, f"current does not resolve ({error})") from error
    if os.path.normcase(str(outgoing_tree.parent)) != os.path.normcase(str((prod_root / _RELEASES_DIR_NAME).resolve())):
        raise _source_refused(current, f"current names {outgoing_tree}, not a release of this ProdRoot")
    if os.path.normcase(str(outgoing_tree)) == os.path.normcase(str(identity.root)):
        raise _source_refused(current, "current already names this release; there is no outgoing one")
    outgoing_id = outgoing_tree.name
    if receipt.get("outgoing_release_id") != outgoing_id:
        raise _source_refused(receipt_path, f"the receipt's outgoing_release_id "
                              f"{receipt.get('outgoing_release_id')!r} is not what current names ({outgoing_id!r})")
    if generation.tree_is_capable(outgoing_tree):
        if block["outgoing"] != outgoing_id:
            raise _source_refused(receipt_path, f"the outgoing tree {outgoing_id} is capable, so the source is its "
                                  f"generation; the receipt names {block['outgoing']!r} (never a fallback to base)")
        try:
            outgoing_identity = _state_root.release_identity(root=outgoing_tree)
        except ReleaseManifestError as error:
            raise _source_refused(outgoing_tree, str(error)) from error
        if outgoing_identity is None:
            raise _source_refused(outgoing_tree, "the outgoing tree has no release manifest")
        source = state / generation.GENERATIONS_DIR_NAME / outgoing_id
        problem = generation.validity_problem(source, release_id=outgoing_id,
                                              commit=outgoing_identity.commit)
        if problem is not None:
            raise _source_refused(source, f"the outgoing generation is not valid: {problem}")
        return source
    if block["outgoing"] != generation.BASE_GENERATION:
        raise _source_refused(receipt_path, f"the outgoing tree {outgoing_id} has no store generations, so the "
                              f"source is the base layout; the receipt names {block['outgoing']!r}")
    return state


def _is_reparse(path: Path) -> bool:
    attributes = getattr(os.lstat(path), "st_file_attributes", 0)
    return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)) or path.is_symlink()


def _reparse_below(state: Path, path: Path) -> Optional[Path]:
    """The first existing component of ``path`` below ``state`` that is a
    reparse point, or ``None``."""
    probe = state
    for part in path.relative_to(state).parts:
        probe = probe / part
        try:
            if _is_reparse(probe):
                return probe
        except FileNotFoundError:
            return None
        except OSError:
            return probe                 # not inspectable: fail closed
    return None


def _check_target(identity: ReleaseIdentity, state: Path, source: Path) -> Path:
    gid = identity.root.name
    problem = generation.release_id_problem(gid)
    if problem is not None:
        raise AdmissionRefused(BUILD_TARGET_INVALID, identity.root, problem)
    generations = state / generation.GENERATIONS_DIR_NAME
    target = generations / gid
    if os.path.normcase(os.path.abspath(target.parent)) != os.path.normcase(str(generations)):
        raise AdmissionRefused(BUILD_TARGET_INVALID, target, f"the target's parent is not {generations}")
    # The source's role directories and store files (the base layout's lie
    # directly under the state root), and every component of the target.
    probes = [target] + [source / role / generation.store_file_name(role)
                         for role in sorted(generation.GENERATION_ROLES)]
    for probe in probes:
        link = _reparse_below(state, probe)
        if link is not None:
            raise AdmissionRefused(BUILD_TARGET_INVALID, link,
                                   "a reparse point below the state root on the build's source or target")
    if os.path.lexists(target):
        raise AdmissionRefused(BUILD_TARGET_INVALID, target, "the target generation already exists")
    return target
