"""
Port classification (AC4, L2).

Port classes are *resource* classes. They are never service states and never
campaign outcomes -- keeping those three vocabularies apart is what L4 means by
"no third dialect", and it is why this module returns a `PortClass` and nothing
else. Turning a resource class into a plan action is `plan`'s job.

The TIME_WAIT rule is the whole reason this module exists. The legacy check
asked only for listeners, so a port still holding server-side TIME_WAIT sockets
reported as free and the spawn bound into a refusal that surfaced 15s later as
a health timeout (evidenced F5). Here a TIME_WAIT observation without a
listener yields `TRANSIENT_CANDIDATE` -- explicitly not a decision -- and stays
that way until a bounded usability proof turns it into `FREE` or
`TEMPORARILY_UNAVAILABLE`. Nothing is silently assumed bindable.
"""

from __future__ import annotations

import ntpath
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from .facts import (
    INSTALLATION_KEY,
    KNOWN_IMAGES,
    LANE_RECEIPTS,
    VENV_INTERPRETER,
    LaunchKind,
    ServiceFact,
    resolve_placeholders,
)
from .observations import (
    ImageFacts,
    Installation,
    PortObservation,
    PortUsabilityProof,
    ProcessObservation,
    ReceiptFacts,
)


class PortClass(StrEnum):
    """Resource class of one port. Never a service state (L4)."""

    FREE = "FREE"
    OWNED_BY_EXPECTED = "OWNED_BY_EXPECTED"
    TRANSIENT_CANDIDATE = "TRANSIENT_CANDIDATE"
    TEMPORARILY_UNAVAILABLE = "TEMPORARILY_UNAVAILABLE"
    FOREIGN_CONFLICT = "FOREIGN_CONFLICT"
    # F191-12: the TCP table could not be read -- nothing is known about the
    # port, least of all that it is free.
    UNOBSERVED = "UNOBSERVED"
    # F191-12: a listener whose process could not be read -- neither ours nor
    # foreign, and never stopped, adopted or reported healthy.
    OWNER_UNKNOWN = "OWNER_UNKNOWN"


@dataclass(frozen=True, slots=True)
class PortClassification:
    """A classified port, with the reason that produced the class.

    Every classification is reportable. AC4 requires the silent exit path to
    disappear, so no branch here returns a bare class without a `detail` a human
    can read back.
    """

    port: int
    port_class: PortClass
    detail: str
    owner_pid: int | None = None
    proof_taken: bool = False

    @property
    def is_final(self) -> bool:
        """False only for TRANSIENT_CANDIDATE, which awaits its proof."""
        return self.port_class is not PortClass.TRANSIENT_CANDIDATE


def owner_signature(fact: ServiceFact, context: dict[str, Any]) -> str:
    """Resolve the declared expected-execution identity for ``fact`` (L2)."""
    return resolve_placeholders(fact.launch.owner_signature, context)


def _normalise(text: str) -> str:
    """Fold the two differences that make Windows command lines compare unequal.

    Path case and slash direction vary between how a process was started and
    how the OS reports it back (observed live: forward-slash `--mcp.command`
    paths, backslash service argv, mixed drive-letter case). Neither difference
    carries meaning for identity, so both are folded away before matching.
    """
    return text.replace("\\", "/").casefold()


# D-24 (BL-205): the package of a declared module is `os_organism` since M2, but
# a service a `Gepetto`-layout release started is still the same service. Only
# the package token of a module name (`-m <package>.<module>`) has two spellings;
# everything else in the signature, and every root and process identity check,
# is unchanged. Compared after `_normalise`, so the tokens are case-folded.
_PACKAGE_TOKEN = re.compile(r"(?<![\w.])(os_organism|gepetto)\.(?=\w)")
_OTHER_PACKAGE = {"os_organism": "gepetto", "gepetto": "os_organism"}


def signature_needles(signature: str) -> tuple[str, ...]:
    """The normalised needles one declared signature matches with (D-24).

    The signature itself, plus its spelling under the other package layout when
    it names a module of the package. Empty for an empty signature.
    """
    needle = _normalise(signature)
    if not needle:
        return ()
    other = _PACKAGE_TOKEN.sub(lambda m: _OTHER_PACKAGE[m.group(1)] + ".", needle)
    return (needle,) if other == needle else (needle, other)


class Membership(StrEnum):
    """Whether a port holder is this installation's service (BL-205 E-18)."""

    OWNED = "OWNED"
    FOREIGN = "FOREIGN"
    # Membership could not be proven either way: never ours, never stopped.
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class OwnerLink:
    """One process of the port holder's chain, as ownership reads it."""

    command_line: str
    image: ImageFacts | None = None


def installation_from(context: Mapping[str, Any]) -> Installation | None:
    """The bootstrap's own installation carried in the resolution context."""
    value = context.get(INSTALLATION_KEY)
    return value if isinstance(value, Installation) else None


def _path_key(path: str) -> str:
    return ntpath.normcase(ntpath.normpath(path))


def known_images(signature: str) -> tuple[str, ...]:
    """The tree-relative images that may run ``signature`` (BL-205 E-21).

    A signature naming a known binary (Caddy, the Observer) runs that binary
    at its tree place; any other executable name runs nowhere known; a module
    (`-m ...`) or a script runs the tree's own venv interpreter.
    """
    name = ntpath.basename(signature.strip()).casefold()
    known = next((paths for key, paths in KNOWN_IMAGES.items() if key.casefold() == name), None)
    if known is not None:
        return known
    if name.endswith(".exe") and not signature.strip().startswith("-m "):
        return ()
    return (VENV_INTERPRETER,)


def _known_place(image: ImageFacts, signature: str, installation: Installation) -> str:
    """The tree whose known image ``image`` is, or "" (pure; E-21)."""
    if not image.executable:
        return ""
    if installation.kind == "release":
        tree = image.release
        if not tree or _path_key(ntpath.dirname(tree)) != _path_key(installation.anchor):
            return ""
    else:
        tree = installation.code_root
    target = _path_key(image.executable)
    return tree if any(
        target == _path_key(ntpath.join(tree, relative)) for relative in known_images(signature)
    ) else ""


def judge_owner(
    holder: OwnerLink,
    parent: OwnerLink | None,
    signature: str,
    installation: Installation | None,
    receipt: ReceiptFacts | None = None,
) -> tuple[Membership, str]:
    """Is the port holder this installation's service? (BL-205 E-18, E-19)

    Identity, membership and the port holder are proven in one chain: the
    process carrying the declared signature (either package spelling, D-24)
    must be the holder or its direct parent (the venv launcher of the base
    interpreter; passed only when the observer proved the relation), and that
    process's real executable must be a known image of this installation
    (E-21): `<ProdRoot>\\releases\\<tag>\\` of a materialized release, or the
    lane root, plus `known_images(signature)`. Never argv0, never a path that
    merely lies below the anchor. A lane's Observer binary lives outside the
    lane (machine-local), so for a lane its membership is the build receipt
    beside the observed binary instead (E-19). Missing evidence is UNKNOWN.
    Pure: the observer read every path and the receipt.
    """
    if installation is None:
        return Membership.UNKNOWN, "the bootstrap's own installation is unknown"
    needles = signature_needles(signature)
    if not needles:
        return Membership.UNKNOWN, "owner signature is missing; identity cannot be established"

    def carries(link: OwnerLink | None) -> bool:
        return link is not None and any(
            needle in _normalise(link.command_line) for needle in needles
        )

    carriers = [link for link in (holder, parent) if carries(link)]
    if not carriers:
        return Membership.FOREIGN, (
            f"neither the port holder nor its direct parent carries {signature!r}"
        )

    receipt_name = next(
        (name for key, name in LANE_RECEIPTS.items() if _normalise(key) == _normalise(signature)),
        "",
    )
    if installation.kind == "lane" and receipt_name:
        if not carries(holder):
            return Membership.FOREIGN, f"the port holder itself does not carry {signature!r}"
        if receipt is None:
            return Membership.UNKNOWN, f"no {receipt_name} evidence beside the observed binary"
        if receipt.problem:
            return Membership.UNKNOWN, receipt.problem
        if _path_key(receipt.lane_root) != _path_key(installation.code_root):
            return Membership.UNKNOWN, (
                f"{receipt_name} names lane {receipt.lane_root}, not this lane "
                f"{installation.code_root}"
            )
        return Membership.OWNED, f"{receipt_name} proves lane {installation.code_root}"

    seen: list[str] = []
    for link in carriers:
        image = link.image or ImageFacts()
        tree = _known_place(image, signature, installation)
        if tree:
            return Membership.OWNED, f"runs {image.executable}, a known image of {tree}"
        if image.executable:
            seen.append(image.executable)
    if seen:
        return Membership.FOREIGN, (
            f"carries {signature!r} but runs {seen[0]}, not a known image of "
            f"{installation.anchor}"
        )
    return Membership.UNKNOWN, (
        f"the real executable of the process carrying {signature!r} (or its proven "
        "parent relation) could not be read"
    )


def _judge(process: ProcessObservation, signature: str,
           installation: Installation | None) -> tuple[Membership, str]:
    parent = None
    if process.ancestor_command_lines or process.parent_image is not None:
        first = process.ancestor_command_lines[0] if process.ancestor_command_lines else ""
        parent = OwnerLink(first, process.parent_image)
    return judge_owner(
        OwnerLink(process.command_line, process.image), parent, signature,
        installation, process.receipt,
    )


def classify_port(
    observation: PortObservation | None,
    signature: str,
    proof: PortUsabilityProof | None = None,
    *,
    installation: Installation | None = None,
) -> PortClassification:
    """Classify one port from an observation, a declared signature and a proof.

    Pure. `observation is None` means the port could not be observed at all,
    which is a classification failure and not an implicit FREE -- an unobserved
    port must never be spawned into. An observation carrying `unobserved` is
    UNOBSERVED with its reason; a listener carrying `owner_unknown` is
    OWNER_UNKNOWN -- never FOREIGN_CONFLICT, never OWNED_BY_EXPECTED.

    A listener is OWNED_BY_EXPECTED only when `judge_owner` proves it is this
    `installation`'s service (BL-205 E-18); one whose membership cannot be
    proven is OWNER_UNKNOWN, and without an installation every listener is.
    """
    if observation is None:
        return PortClassification(
            port=0,
            port_class=PortClass.TEMPORARILY_UNAVAILABLE,
            detail="port state could not be observed; refusing to treat it as free",
        )

    port = observation.port

    if observation.unobserved:
        return PortClassification(
            port=port,
            port_class=PortClass.UNOBSERVED,
            detail=(
                f"port {port} was not observed: {observation.unobserved}; "
                "refusing to treat it as free"
            ),
        )

    if observation.listeners:
        unknown = [item for item in observation.listeners if item.owner_unknown]
        if unknown:
            # Checked before any match: a listener without a command line
            # matches no signature, and calling it foreign would be a guess.
            return PortClassification(
                port=port,
                port_class=PortClass.OWNER_UNKNOWN,
                detail=(
                    f"listening, owner unknown (pid {unknown[0].pid}): "
                    f"{unknown[0].owner_unknown}"
                ),
                owner_pid=unknown[0].pid,
            )
        judged = [(item, *_judge(item, signature, installation)) for item in observation.listeners]
        matched = [(item, why) for item, verdict, why in judged if verdict is Membership.OWNED]
        if matched:
            # L2: listen + owner match against the declared execution identity,
            # in this installation (E-18).
            owner, why = matched[0]
            return PortClassification(
                port=port,
                port_class=PortClass.OWNED_BY_EXPECTED,
                detail=(
                    f"listening, owned by expected identity {signature!r} "
                    f"(pid {owner.pid}; {why})"
                ),
                owner_pid=owner.pid,
            )
        unproven = [(item, why) for item, verdict, why in judged if verdict is Membership.UNKNOWN]
        if unproven:
            # E-18/E-19: membership not provable is neither ours nor foreign.
            item, why = unproven[0]
            return PortClassification(
                port=port,
                port_class=PortClass.OWNER_UNKNOWN,
                detail=(
                    f"listening, owner not provable (pid {item.pid}: "
                    f"{item.command_line!r}): {why}"
                ),
                owner_pid=item.pid,
            )
        foreign, _, why = judged[0]
        # L2: listen + unmatched owner is FOREIGN_CONFLICT. It is deliberately
        # not "someone else's copy of us" -- the bootstrap has no way to prove
        # that and must not spawn a second instance onto a held port.
        return PortClassification(
            port=port,
            port_class=PortClass.FOREIGN_CONFLICT,
            detail=(
                f"listening, owner does not match expected identity {signature!r} "
                f"(pid {foreign.pid}: {foreign.command_line!r}; {why})"
            ),
            owner_pid=foreign.pid,
        )

    if observation.time_wait > 0:
        if proof is None:
            # AC4: TIME_WAIT alone proves nothing. Candidate, never a decision.
            return PortClassification(
                port=port,
                port_class=PortClass.TRANSIENT_CANDIDATE,
                detail=(
                    f"{observation.time_wait} TIME_WAIT socket(s), no listener; "
                    "bounded usability proof required before start"
                ),
            )
        if proof.usable:
            return PortClassification(
                port=port,
                port_class=PortClass.FREE,
                detail=(
                    f"{observation.time_wait} TIME_WAIT socket(s) present but port "
                    f"proven bindable after {proof.attempts} attempt(s)"
                    + (f": {proof.detail}" if proof.detail else "")
                ),
                proof_taken=True,
            )
        return PortClassification(
            port=port,
            port_class=PortClass.TEMPORARILY_UNAVAILABLE,
            detail=(
                f"{observation.time_wait} TIME_WAIT socket(s); port still not "
                f"bindable after {proof.attempts} attempt(s)"
                + (f": {proof.detail}" if proof.detail else "")
            ),
            proof_taken=True,
        )

    # A proof may exist without TIME_WAIT (a stale observation, a retry). It is
    # honoured when it says "unusable": a measured refusal outranks the absence
    # of a listener, which is the same blind spot F5 was made of.
    if proof is not None and not proof.usable:
        return PortClassification(
            port=port,
            port_class=PortClass.TEMPORARILY_UNAVAILABLE,
            detail=(
                f"no listener and no TIME_WAIT, but port not bindable after "
                f"{proof.attempts} attempt(s)"
                + (f": {proof.detail}" if proof.detail else "")
            ),
            proof_taken=True,
        )

    return PortClassification(
        port=port,
        port_class=PortClass.FREE,
        detail="no listener, no TIME_WAIT",
        proof_taken=proof is not None,
    )


def expected_port(fact: ServiceFact, context: dict[str, Any]) -> int:
    """Resolve the declared port of ``fact`` against the resolution context."""
    raw = resolve_placeholders("{" + fact.port + "}", context)
    return int(raw)


def launch_argv(fact: ServiceFact, context: dict[str, Any], interpreter: str) -> tuple[str, ...]:
    """Resolve the full argv for ``fact``.

    Lives here rather than in apply because it is pure and is what
    `owner_signature` must stay consistent with; apply only executes it.
    """
    target = resolve_placeholders(fact.launch.target, context)
    args = tuple(resolve_placeholders(item, context) for item in fact.launch.args)
    if fact.launch.kind is LaunchKind.PYTHON_MODULE:
        return (interpreter, "-m", target, *args)
    return (target, *args)
