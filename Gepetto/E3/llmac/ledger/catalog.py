# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Catalog Mechanism"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/ledger/catalog.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The catalog owner: entries and result schemas authored as SPECIFICATION_AUTHORIZED
#   events, frozen at their authorizing event digest, and resolved through a binding ref
#   that refuses missing, divergent and unauthorized bindings before any consumer proceeds.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-catalog-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""A catalog entry is an authorizing event and nothing else. There is no catalog table, no
registry file and no second place an entry could exist: the frozen digest of an entry IS its
event's digest, so an entry cannot be frozen at a digest its own authorization does not have.

Immutability is enforced before the append, not after. Re-authoring identical content is a
reported no-op; re-authoring *different* content under the same `entry_id@version` is refused
outright rather than becoming a second event, because two events claiming one version is
exactly the ambiguity a frozen digest exists to prevent. A change is a new version.

Resolution refuses three ways and does so before returning anything, because this is the gate
a runtime start calls: an entry that is missing, one whose digest disagrees with the binding,
and one whose authority the calling context does not admit. The authority is re-checked here
even though the append already checked it -- a binding is read long after it was written, and
the reader's admissible set is not always the author's.

Versions coexist. A new `entry_version` never hides an older one and never rewrites its
digest, so a binding sealed months ago still resolves to exactly what it named.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from Gepetto.E3.llmac.identity import canonical_bytes
from Gepetto.E3.llmac.ledger import connection as conn_mod
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import writer

ENTRY_KIND_CATALOG = "CATALOG_ENTRY"
ENTRY_KIND_RESULT_SCHEMA = "RESULT_SCHEMA"
# A platform descriptor is a specification like any other, so it is authored through
# this path rather than through a second spec store of its own.
ENTRY_KIND_DEVICE_DESCRIPTOR = "DEVICE_DESCRIPTOR"
ENTRY_KINDS = (
    ENTRY_KIND_CATALOG,
    ENTRY_KIND_RESULT_SCHEMA,
    ENTRY_KIND_DEVICE_DESCRIPTOR,
)

BINDING_SCHEME = "catalog"

# Refusal codes. Each names a different way a binding can fail to mean what it says.
CATALOG_MISSING = "CATALOG_MISSING"
CATALOG_DIVERGENT = "CATALOG_DIVERGENT"
CATALOG_UNAUTHORIZED = "CATALOG_UNAUTHORIZED"
CATALOG_BINDING_MALFORMED = "CATALOG_BINDING_MALFORMED"
CATALOG_VERSION_CONFLICT = "CATALOG_VERSION_CONFLICT"

_LABEL = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_HEX64 = r"[0-9a-f]{64}"

# Slash-separated, not `@`/`#`: a binding ref has to survive `window_handoff_v1`'s
# reference charset, which admits neither. Same three parts, spelling that travels.
BINDING_RE = re.compile(rf"\A{BINDING_SCHEME}:(?P<entry>{_LABEL})/(?P<version>{_LABEL})/(?P<digest>{_HEX64})\Z")

# The read default is deliberately narrower than the author matrix: authoring may root an
# I9 chain on the sentinel, reading admits it only when a caller opts in for that call.
DEFAULT_ADMISSIBLE_SCHEMES = (ev.SCHEME_CATALOG,)
SENTINEL_ADMISSIBLE_SCHEMES = (ev.SCHEME_CATALOG, ev.AUTHORITY_OPERATOR_INTERIM)

_ENTRY_ID_RE = re.compile(rf"\A{_LABEL}\Z")
_VERSION_RE = re.compile(rf"\A{_LABEL}\Z")


class CatalogError(RuntimeError):
    """A catalog operation was refused. `code` names which refusal."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


@dataclass(frozen=True)
class CatalogEntry:
    catalog_entry_id: str
    entry_version: str
    entry_kind: str
    body_digest: str
    frozen_digest: str
    authority_ref: str
    operation_id: str | None
    recorded_at: str
    ledger_seq: int

    @property
    def binding_ref(self) -> str:
        return binding_ref(self.catalog_entry_id, self.entry_version, self.frozen_digest)

    @property
    def authority_scheme(self) -> str:
        return ev.authority_scheme(self.authority_ref)


@dataclass(frozen=True)
class AuthorResult:
    entry: CatalogEntry
    authored: bool


def binding_ref(catalog_entry_id: str, entry_version: str, frozen_digest: str) -> str:
    """The reference a consumer stores. Parseable, and legal in a handoff record."""
    return f"{BINDING_SCHEME}:{catalog_entry_id}/{entry_version}/{frozen_digest}"


def parse_binding_ref(value: object) -> tuple[str, str, str]:
    """Fail closed: a ref that does not parse never becomes a lookup with a guessed part."""
    if not isinstance(value, str):
        raise CatalogError(
            CATALOG_BINDING_MALFORMED,
            f"catalog_binding_ref must be a string, got {type(value).__name__}",
        )
    match = BINDING_RE.fullmatch(value)
    if match is None:
        raise CatalogError(
            CATALOG_BINDING_MALFORMED,
            f"catalog_binding_ref must be "
            f"'{BINDING_SCHEME}:<entry_id>/<version>/<64-hex frozen digest>', got {value!r}",
        )
    return match.group("entry"), match.group("version"), match.group("digest")


# ==========================================================================
# Authoring
# ==========================================================================


def body_digest(body: object) -> str:
    return hashlib.sha256(canonical_bytes(body)).hexdigest()


def build_payload(
    *, catalog_entry_id: str, entry_version: str, entry_kind: str, body: object
) -> dict:
    """The event payload for one entry. Content is carried whole; its digest is derived."""
    if not isinstance(catalog_entry_id, str) or not _ENTRY_ID_RE.fullmatch(catalog_entry_id):
        raise CatalogError(
            CATALOG_BINDING_MALFORMED, f"malformed catalog_entry_id {catalog_entry_id!r}"
        )
    if not isinstance(entry_version, str) or not _VERSION_RE.fullmatch(entry_version):
        raise CatalogError(
            CATALOG_BINDING_MALFORMED, f"malformed entry_version {entry_version!r}"
        )
    if entry_kind not in ENTRY_KINDS:
        raise CatalogError(
            CATALOG_BINDING_MALFORMED,
            f"entry_kind must be one of {ENTRY_KINDS}, got {entry_kind!r}",
        )
    if not isinstance(body, dict) or not body:
        raise CatalogError(
            CATALOG_BINDING_MALFORMED, "a catalog entry needs a non-empty body mapping"
        )
    return {
        "catalog_entry_id": catalog_entry_id,
        "entry_version": entry_version,
        "entry_kind": entry_kind,
        "body_digest": body_digest(body),
        "body": body,
    }


def load_spec(path: str | Path) -> dict:
    """Read an authoring spec file. Shape is checked here, content is not interpreted."""
    path = Path(path)
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CatalogError(
            CATALOG_BINDING_MALFORMED, f"spec file is unreadable: {exc}"
        ) from exc
    if not isinstance(spec, dict):
        raise CatalogError(CATALOG_BINDING_MALFORMED, "spec file must contain a JSON object")
    missing = [
        key
        for key in ("catalog_entry_id", "entry_version", "entry_kind", "body")
        if key not in spec
    ]
    if missing:
        raise CatalogError(
            CATALOG_BINDING_MALFORMED, f"spec file is missing {', '.join(missing)}"
        )
    return spec


def _row_to_entry(row) -> CatalogEntry:
    return CatalogEntry(
        catalog_entry_id=row["catalog_entry_id"],
        entry_version=row["entry_version"],
        entry_kind=row["entry_kind"],
        body_digest=row["body_digest"],
        frozen_digest=row["frozen_digest"],
        authority_ref=row["authority_ref"],
        operation_id=row["operation_id"],
        recorded_at=row["recorded_at"],
        ledger_seq=int(row["ledger_seq"]),
    )


def find_entry(conn: sqlite3.Connection, catalog_entry_id: str, entry_version: str):
    """The entry authored under this exact id and version, or None."""
    row = conn.execute(
        "SELECT * FROM catalog_entries WHERE catalog_entry_id = ? AND entry_version = ? "
        "ORDER BY ledger_seq LIMIT 1",
        (catalog_entry_id, entry_version),
    ).fetchone()
    return None if row is None else _row_to_entry(row)


def list_entries(conn: sqlite3.Connection, *, latest_only: bool = False) -> list[CatalogEntry]:
    view = "catalog_entries_latest" if latest_only else "catalog_entries"
    rows = conn.execute(
        f"SELECT * FROM {view} ORDER BY catalog_entry_id, entry_version, ledger_seq"
    ).fetchall()
    return [_row_to_entry(row) for row in rows]


def author_entry(
    db_path: str | Path,
    *,
    catalog_entry_id: str,
    entry_version: str,
    entry_kind: str,
    body: object,
    authority_ref: str,
    operation_id: str,
    recorded_at: str | None = None,
) -> AuthorResult:
    """Author one entry, or report that it already exists.

    `operation_id` is the caller's, generated at the CLI entry point. Because it varies
    between invocations, idempotence cannot come from the event digest alone -- the existing
    entry is looked up first, and only a genuinely new id@version reaches the append.
    """
    payload = build_payload(
        catalog_entry_id=catalog_entry_id,
        entry_version=entry_version,
        entry_kind=entry_kind,
        body=body,
    )
    db_path = Path(db_path)

    with conn_mod.read_session(db_path) as conn:
        existing = find_entry(conn, catalog_entry_id, entry_version)
    if existing is not None:
        if existing.body_digest != payload["body_digest"]:
            raise CatalogError(
                CATALOG_VERSION_CONFLICT,
                f"{catalog_entry_id}@{entry_version} is already frozen at body digest "
                f"{existing.body_digest[:12]}; the supplied content hashes to "
                f"{payload['body_digest'][:12]}. A frozen version is never rewritten -- "
                f"author a new entry_version.",
            )
        return AuthorResult(entry=existing, authored=False)

    result = writer.append_event(
        db_path,
        event_class=ev.CLASS_SPECIFICATION_AUTHORIZED,
        authority_ref=authority_ref,
        payload=payload,
        operation_id=operation_id,
        recorded_at=recorded_at,
    )
    with conn_mod.read_session(db_path) as conn:
        entry = find_entry(conn, catalog_entry_id, entry_version)
    if entry is None:
        raise CatalogError(
            CATALOG_MISSING,
            f"{catalog_entry_id}@{entry_version} did not appear in the catalog after append",
        )
    return AuthorResult(entry=entry, authored=result.inserted)


# ==========================================================================
# Resolution -- the pre-start gate
# ==========================================================================


def resolve_binding(
    conn: sqlite3.Connection,
    binding: object,
    *,
    admissible_schemes: tuple[str, ...] = DEFAULT_ADMISSIBLE_SCHEMES,
) -> CatalogEntry:
    """Resolve a binding ref to its authorizing entry, or refuse.

    Every refusal raises before anything is returned, so a consumer cannot half-proceed on a
    binding that did not check out. Admits the I9 chain only; a caller that must accept a
    sentinel-rooted entry passes `SENTINEL_ADMISSIBLE_SCHEMES` and owns that widening.
    """
    entry_id, version, supplied_digest = parse_binding_ref(binding)

    entry = find_entry(conn, entry_id, version)
    if entry is None:
        raise CatalogError(
            CATALOG_MISSING,
            f"no catalog entry {entry_id}@{version} has been authored in this ledger",
        )
    if entry.frozen_digest != supplied_digest:
        raise CatalogError(
            CATALOG_DIVERGENT,
            f"{entry_id}@{version} is frozen at {entry.frozen_digest}, the binding names "
            f"{supplied_digest}. The entry changed, or the binding was rewritten.",
        )
    scheme = entry.authority_scheme
    if scheme not in admissible_schemes:
        raise CatalogError(
            CATALOG_UNAUTHORIZED,
            f"{entry_id}@{version} is authorized by {scheme!r}, which this context does not "
            f"admit; admissible: {admissible_schemes}",
        )
    # The append validated this too. A binding is read long after it was written, so the
    # check is repeated against the class rather than trusted from history.
    try:
        ev.validate_authority_ref(ev.CLASS_SPECIFICATION_AUTHORIZED, entry.authority_ref)
    except ev.EventContractError as exc:
        raise CatalogError(
            CATALOG_UNAUTHORIZED,
            f"{entry_id}@{version} carries an authority the event contract refuses: {exc}",
        ) from exc
    return entry


def read_body(conn: sqlite3.Connection, entry: CatalogEntry) -> dict:
    """The entry's content, straight from its authorizing event."""
    row = conn.execute(
        "SELECT payload FROM events WHERE event_digest = ?", (entry.frozen_digest,)
    ).fetchone()
    if row is None:
        raise CatalogError(
            CATALOG_MISSING, f"the event {entry.frozen_digest[:12]} froze no payload"
        )
    return json.loads(row["payload"])["body"]
