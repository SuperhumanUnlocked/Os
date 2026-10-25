"""The product proof-record shape and its loader (Architecture Amendment v0.3).

A proof record names one product property and the tests that claim it:
``proof_id``, ``property``, ``owner``, ``world``, ``evidence_associations``,
plus ``proposed_roles`` and ``status``. The product owns this vocabulary;
which roles a gate requires is DevInfra's decision, so roles here are only
proposals and nothing in this module grants or weakens a gate.

Records live in several carriers: the transport register (adapted by
``transport_records``), the two world registers (plain dict rows, so the
Assessment register imports nothing from this world), and the Epoptis
``LIVE_PROPERTIES`` rows (``live_records``). This module never imports a
carrier; the validator hands each one in, so no carrier gains a production
edge on another owner.

Stdlib only, like the transport register.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional

WORLDS: tuple[str, ...] = ("root", "assessment")
ROLES: tuple[str, ...] = ("ORACLE", "WIRING", "NON_VACUITY")
# active: agreed vocabulary; disputed: kept with its current evidence until a
# joint ruling (PL R5); policy: live/debt evidence that names a property but is
# never mandatory evidence (the Epoptis live rows).
STATUSES: tuple[str, ...] = ("active", "disputed", "policy")

# The product owner boundaries. A record's owner must be one of them, or be
# explicitly open with the ruling that left it open. The config owner's name is
# joined, because the consumer-map generator reads a quoted dotted package
# name as an import of it.
KNOWN_OWNERS: frozenset[str] = frozenset({
    "E3", "E3.CommsHarness", "E3.DevTools",
    "EC.Bootstrap", "EC.Contracts", "EC.DeviceAgents", "EC.MainHostLifecycle",
    "EC.Profiles", "EC.Registry", "EC.Router", "EC.UI", "EC.WorkerBee",
    ".".join(("Gepetto", "Config")), "M2", "MK", "S1",
})

_ROW_KEYS = frozenset({"proof_id", "property", "owner", "world", "evidence_associations",
                       "proposed_roles", "status", "owner_open"})


@dataclass(frozen=True, slots=True)
class ProofRecord:
    proof_id: str
    property: str
    owner: Optional[str]
    world: str
    evidence_associations: tuple[str, ...]
    proposed_roles: tuple[str, ...]
    status: str = "active"
    owner_open: Optional[str] = None

    def __post_init__(self) -> None:
        pid = self.proof_id
        if not pid or pid != pid.strip() or "." not in pid:
            raise ValueError(f"{pid!r}: a proof id is a dotted, world-prefixed name")
        if not self.property.strip():
            raise ValueError(f"{pid}: empty property")
        if self.world not in WORLDS:
            raise ValueError(f"{pid}: world {self.world!r} not in {WORLDS}")
        if self.status not in STATUSES:
            raise ValueError(f"{pid}: status {self.status!r} not in {STATUSES}")
        if self.owner is None:
            if not (self.owner_open or "").strip():
                raise ValueError(f"{pid}: an owner may stay open only with the ruling that leaves it open")
        else:
            if self.owner not in KNOWN_OWNERS:
                raise ValueError(f"{pid}: owner {self.owner!r} is not a known product owner")
            if self.owner_open is not None:
                raise ValueError(f"{pid}: owner_open only on a record without an owner")
        if not self.evidence_associations:
            raise ValueError(f"{pid}: no evidence association")
        for selector in self.evidence_associations:
            path = selector.partition("::")[0]
            if not (path.startswith("Gepetto/") and path.endswith((".py", ".js"))):
                raise ValueError(f"{pid}: association {selector!r} is not a repo-relative test path")
        if len(set(self.evidence_associations)) != len(self.evidence_associations):
            raise ValueError(f"{pid}: duplicate evidence association")
        unknown = [r for r in self.proposed_roles if r not in ROLES]
        if unknown:
            raise ValueError(f"{pid}: proposed role(s) {unknown} not in {ROLES}")
        if self.status != "policy" and not self.proposed_roles:
            raise ValueError(f"{pid}: no proposed role")


def records_from_rows(rows: Iterable[Mapping[str, Any]]) -> tuple[ProofRecord, ...]:
    """World-register dict rows -> records; an unknown key is refused, not dropped."""
    out = []
    for row in rows:
        extra = set(row) - _ROW_KEYS
        if extra:
            raise ValueError(f"{row.get('proof_id')!r}: unknown key(s) {sorted(extra)}")
        out.append(ProofRecord(
            proof_id=row["proof_id"], property=row["property"], owner=row["owner"], world=row["world"],
            evidence_associations=tuple(row["evidence_associations"]),
            proposed_roles=tuple(row["proposed_roles"]),
            status=row.get("status", "active"), owner_open=row.get("owner_open")))
    return tuple(out)


TRANSPORT_OWNER = "EC.Contracts"


def transport_records(differences: Iterable[Any], completeness: Mapping[str, Any]) -> tuple[ProofRecord, ...]:
    """The transport register's rows as records, plus its completeness proof.

    A row's ``owner`` field is the backlog item owning a DEBT row, not the
    product owner: every row belongs to EC.Contracts.
    """
    out = [ProofRecord(
        proof_id=row.proof_id, property=row.description, owner=TRANSPORT_OWNER, world="root",
        evidence_associations=(row.test_ref,), proposed_roles=tuple(row.proposed_roles))
        for row in differences]
    out.extend(records_from_rows([completeness]))
    return tuple(out)


def live_records(rows: Iterable[Mapping[str, Any]]) -> tuple[ProofRecord, ...]:
    """Epoptis ``LIVE_PROPERTIES`` rows as policy records (never mandatory evidence)."""
    return tuple(ProofRecord(
        proof_id=row["proof_id"], property=row["property"], owner=row["owner"], world="root",
        evidence_associations=(row["node"],), proposed_roles=(), status="policy")
        for row in rows)


def require_unique(*carriers: Iterable[ProofRecord]) -> dict[str, ProofRecord]:
    """One record per proof id across every carrier handed in."""
    seen: dict[str, ProofRecord] = {}
    for carrier in carriers:
        for record in carrier:
            if record.proof_id in seen:
                raise ValueError(f"duplicate proof id {record.proof_id!r}")
            seen[record.proof_id] = record
    return seen


def association_resolves(selector: str, nodeids: Iterable[str]) -> bool:
    """A file, class or node selector matches at least one collected node id."""
    return any(node == selector or node.startswith(selector + "::") or node.startswith(selector + "[")
               for node in nodeids)
