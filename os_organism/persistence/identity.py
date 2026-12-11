"""
DB identity & authority.

Both managed system DBs are valid SQLite at the same schema, so path +
schema alone cannot tell a swapped or wrong-role file apart. A small
persisted stamp in ``_sys_metadata`` lets any consumer confirm it opened
the authoritative DB for a given role/owner, independently of how the path
was resolved (path resolution is duplicated across services with no single
resolver — the stamp is the cross-check that does not depend on it).

Two operations:

  - ``stamp_identity`` writes the role/owner stamp. Validate-before-
    overwrite: it refuses to re-stamp a DB that already carries a
    *different* role or owner (that is exactly the swapped-file signal we
    must surface, not silently overwrite). Re-stamping the same identity
    is idempotent.

  - ``verify_identity`` is read-only and yields a failure class distinct
    from corruption: ``OK`` / ``UNSTAMPED`` / ``DIVERGENT``. ``UNSTAMPED``
    is the pre-first-stamp transitional state; ``DIVERGENT`` is a real
    identity fault (wrong role/owner).

The stamp deliberately does NOT carry ``schema_version``: ``_schema_version``
is the framework's single source of truth for version, and duplicating it
here would create a second source that can drift. Identity = role + owner.

``_sys_metadata`` is ``_``-prefixed, so adopt's domain-schema fingerprint
(which excludes ``sqlite_`` and ``_`` tables) ignores it — stamping never
breaks adoption verification.

File corruption (a file that is not valid SQLite) propagates as
``sqlite3.DatabaseError``, exactly as in ``bootstrap.check``. Classifying
corruption is not identity's job.
"""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path

from os_organism.persistence._db import connect_read, connect_write

# Single-row framework metadata table. The CHECK(id=1) + PK enforce exactly
# one stamp per DB. CREATE TABLE IF NOT EXISTS so it can run inside an open
# transaction via conn.execute().
_SYS_METADATA_DDL = """\
CREATE TABLE IF NOT EXISTS _sys_metadata (
    id             INTEGER PRIMARY KEY CHECK (id = 1),
    db_role        TEXT NOT NULL,
    schema_owner   TEXT NOT NULL,
    db_instance_id TEXT,
    created_from   TEXT,
    stamped_at     TEXT NOT NULL
)"""


class IdentityState(StrEnum):
    """Result of verifying a DB's identity stamp against expectation."""
    OK = "ok"
    UNSTAMPED = "unstamped"
    DIVERGENT = "divergent"


class IdentityError(RuntimeError):
    """Base for identity-stamp failures."""


class IdentityStampRefused(IdentityError):
    """Refused to overwrite an existing stamp carrying a different identity.

    Attributes:
        observed_role:  Role currently stamped in the DB.
        observed_owner: Owner currently stamped in the DB.
        attempted_role:  Role the caller tried to stamp.
        attempted_owner: Owner the caller tried to stamp.
    """

    def __init__(
        self,
        message: str,
        *,
        observed_role: str,
        observed_owner: str,
        attempted_role: str,
        attempted_owner: str,
    ):
        super().__init__(message)
        self.observed_role = observed_role
        self.observed_owner = observed_owner
        self.attempted_role = attempted_role
        self.attempted_owner = attempted_owner


@dataclass(frozen=True)
class IdentityResult:
    """Outcome of ``verify_identity``.

    Attributes:
        ok:             ``True`` iff ``state == IdentityState.OK``.
        state:          OK / UNSTAMPED / DIVERGENT.
        reason:         Human-readable explanation suitable for logs.
        db_path:        Path that was checked.
        observed_role:  Role read from the stamp, or ``None`` if unstamped.
        observed_owner: Owner read from the stamp, or ``None`` if unstamped.
        expected_role:  Role the caller expected.
        expected_owner: Owner the caller expected.
    """
    ok: bool
    state: IdentityState
    reason: str
    db_path: Path
    observed_role: str | None
    observed_owner: str | None
    expected_role: str
    expected_owner: str


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_stamp(conn) -> tuple[str, str] | None:
    """Return ``(db_role, schema_owner)`` from the stamp, or ``None``.

    ``None`` if the ``_sys_metadata`` table is absent or carries no row.
    Read-only.
    """
    table = conn.execute(
        "SELECT 1 FROM sqlite_schema "
        "WHERE type='table' AND name='_sys_metadata'"
    ).fetchone()
    if table is None:
        return None
    row = conn.execute(
        "SELECT db_role, schema_owner FROM _sys_metadata WHERE id = 1"
    ).fetchone()
    if row is None:
        return None
    return (row[0], row[1])


#: Public name of the connection-taking stamp read (BL-194 AP B1-2).
read_stamp = _read_stamp


def stamp_identity(
    db_path: str | Path,
    *,
    db_role: str,
    schema_owner: str,
    created_from: str | None = None,
    db_instance_id: str | None = None,
) -> None:
    """Write the identity stamp into ``db_path``.

    Idempotent for an identical ``(db_role, schema_owner)``. Refuses with
    ``IdentityStampRefused`` if a stamp already exists carrying a different
    role or owner — re-stamping a swapped/wrong DB into a new role is the
    fault we want surfaced, not silently performed.

    Args:
        db_path:        Path to the SQLite DB file. Must exist.
        db_role:        Authoritative role for this DB (e.g. ``"registry"``).
        schema_owner:   Owning domain (e.g. ``"MK"``, ``"EC"``).
        created_from:   Provenance of this stamp (e.g. ``"manual"``,
                        ``"adopt"``). Free text; recorded only on first
                        stamp.
        db_instance_id: Optional opaque instance id. No UUID lifecycle in v1.

    Raises:
        IdentityError:          ``db_path`` does not exist.
        IdentityStampRefused:   an existing stamp carries a different identity.
        sqlite3.DatabaseError:  ``db_path`` is not a valid SQLite database.
    """
    db_path = Path(db_path)
    if not db_path.exists():
        raise IdentityError(
            f"Cannot stamp identity: database file does not exist: {db_path}"
        )

    with closing(connect_write(db_path)) as conn:
        try:
            conn.execute("BEGIN")
            conn.execute(_SYS_METADATA_DDL)
            existing = _read_stamp(conn)
            if existing is not None:
                obs_role, obs_owner = existing
                if obs_role != db_role or obs_owner != schema_owner:
                    raise IdentityStampRefused(
                        f"Database at {db_path} is already stamped as "
                        f"role={obs_role!r} owner={obs_owner!r}; refusing to "
                        f"overwrite with role={db_role!r} owner={schema_owner!r}. "
                        f"A differing stamp indicates a swapped or "
                        f"wrong-role DB — investigate, do not re-stamp.",
                        observed_role=obs_role,
                        observed_owner=obs_owner,
                        attempted_role=db_role,
                        attempted_owner=schema_owner,
                    )
                # Identical identity: idempotent no-op.
                conn.execute("COMMIT")
                return
            conn.execute(
                "INSERT INTO _sys_metadata "
                "(id, db_role, schema_owner, db_instance_id, created_from, "
                "stamped_at) VALUES (1, ?, ?, ?, ?, ?)",
                (db_role, schema_owner, db_instance_id, created_from,
                 _now_iso()),
            )
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise


def read_identity_origin(db_path: str | Path) -> str | None:
    """The stamp's provenance (``created_from``), or ``None`` when unstamped.

    Read-only in the same sense as ``verify_identity`` (a ``connect_read``
    open). ``None`` also for a stamp written without ``created_from``.

    Raises:
        IdentityError:          ``db_path`` does not exist.
        sqlite3.DatabaseError:  ``db_path`` is not a valid SQLite database.
    """
    db_path = Path(db_path)
    if not db_path.exists():
        raise IdentityError(
            f"Cannot read identity origin: database file does not exist: {db_path}"
        )
    with closing(connect_read(db_path)) as conn:
        if _read_stamp(conn) is None:
            return None
        row = conn.execute(
            "SELECT created_from FROM _sys_metadata WHERE id = 1"
        ).fetchone()
    return row[0]


def verify_identity(
    db_path: str | Path,
    *,
    expected_role: str,
    expected_owner: str,
) -> IdentityResult:
    """Verify the identity stamp of ``db_path`` against expectation.

    Strictly read-only. Returns an ``IdentityResult`` with state:

      - ``OK``        — stamp present and matches role + owner.
      - ``UNSTAMPED`` — no ``_sys_metadata`` stamp yet (transitional).
      - ``DIVERGENT`` — stamp present but role and/or owner differ.

    Args:
        db_path:        Path to the SQLite DB file. Must exist.
        expected_role:  Role this DB is expected to carry.
        expected_owner: Owner this DB is expected to carry.

    Returns:
        ``IdentityResult`` describing the outcome.

    Raises:
        IdentityError:          ``db_path`` does not exist.
        sqlite3.DatabaseError:  ``db_path`` is not a valid SQLite database.
    """
    db_path = Path(db_path)
    if not db_path.exists():
        raise IdentityError(
            f"Cannot verify identity: database file does not exist: {db_path}"
        )

    with closing(connect_read(db_path)) as conn:
        stamp = _read_stamp(conn)

    if stamp is None:
        return IdentityResult(
            ok=False,
            state=IdentityState.UNSTAMPED,
            reason=(
                f"No identity stamp ({db_path}). Expected role="
                f"{expected_role!r} owner={expected_owner!r}. Run "
                f"`python -m os_organism.persistence stamp` to stamp a "
                f"known-good DB."
            ),
            db_path=db_path,
            observed_role=None,
            observed_owner=None,
            expected_role=expected_role,
            expected_owner=expected_owner,
        )

    obs_role, obs_owner = stamp
    if obs_role == expected_role and obs_owner == expected_owner:
        return IdentityResult(
            ok=True,
            state=IdentityState.OK,
            reason=(
                f"Identity confirmed: role={obs_role!r} owner={obs_owner!r}."
            ),
            db_path=db_path,
            observed_role=obs_role,
            observed_owner=obs_owner,
            expected_role=expected_role,
            expected_owner=expected_owner,
        )

    return IdentityResult(
        ok=False,
        state=IdentityState.DIVERGENT,
        reason=(
            f"Identity mismatch at {db_path}: stamped role={obs_role!r} "
            f"owner={obs_owner!r}, expected role={expected_role!r} "
            f"owner={expected_owner!r}. This DB is not authoritative for "
            f"the expected role — an identity fault, not corruption."
        ),
        db_path=db_path,
        observed_role=obs_role,
        observed_owner=obs_owner,
        expected_role=expected_role,
        expected_owner=expected_owner,
    )
