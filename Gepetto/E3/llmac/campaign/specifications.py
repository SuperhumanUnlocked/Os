# ---
# Header_Standard: "V1.4"
# Title: "Campaign Specification Registration"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Campaign"
# FilePath: "Gepetto/E3/llmac/campaign/specifications.py"
# Layer: "Adapter"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-31"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Registers the two W6 specification records -- the profile and the resolved launch -- as
#   REGISTER_ONLY source facts, and reads them back digest-verified. Provenance and a tamper
#   anchor; never evidence.
# Version: "0.1.0"
# DocID: "e3-llmac-campaign-specifications-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Ledger"]
# DependsOn: []
# ---

"""These two records were the only sixteen-kind dependencies with no ledger fact behind them,
so a window could be opened from a file nobody could later prove was the file that was used.
Registering them closes that: the fact carries the content digest, and every read re-checks the
file against it.

REGISTER_ONLY and `evidence_eligible=False`, both deliberately. A profile and a resolved launch
are SPECIFICATIONS -- what was asked for -- and an assessment that admitted them as evidence
would be reading its own inputs back as findings. The registration buys provenance and tamper
detection, and buys nothing else.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import writer

PROFILE_ARTIFACT_KIND = "PROFILE_RECORD"
RESOLVED_LAUNCH_ARTIFACT_KIND = "RESOLVED_LAUNCH"
SPECIFICATION_KINDS = (PROFILE_ARTIFACT_KIND, RESOLVED_LAUNCH_ARTIFACT_KIND)

# Versioned like every other importer: a change here is a change of authority.
SPECIFICATION_IMPORTER_AUTHORITY = "importer:llmac-specification-register@1"


class SpecificationError(RuntimeError):
    """A specification could not be registered, found, or verified against its fact."""


def content_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def register(
    db_path,
    *,
    artifact_ref: str,
    artifact_kind: str,
    path: Path,
    recorded_at: str | None = None,
):
    """Record that this file, at this path, had this content. Not that it is evidence."""
    if artifact_kind not in SPECIFICATION_KINDS:
        raise SpecificationError(
            f"{artifact_kind!r} is not a specification kind; expected one of "
            f"{SPECIFICATION_KINDS}"
        )
    path = Path(path)
    if not path.is_file():
        raise SpecificationError(f"specification not found: {path}")
    digest = content_digest(path)
    return writer.append_event(
        db_path,
        event_class=ev.CLASS_SOURCE_FACT_INGESTED,
        authority_ref=SPECIFICATION_IMPORTER_AUTHORITY,
        payload={
            "source_artifacts": [
                {
                    "artifact_ref": artifact_ref,
                    "artifact_kind": artifact_kind,
                    "content_digest": digest,
                    "byte_size": path.stat().st_size,
                    "provenance_status": ev.PROVENANCE_SEALED,
                    # A specification is not a finding. This is the whole ruling.
                    "evidence_eligible": False,
                    "ingest_disposition": ev.DISPOSITION_REGISTER_ONLY,
                }
            ]
        },
        recorded_at=recorded_at,
    )


def find_registered(conn, artifact_ref: str, artifact_kind: str) -> dict | None:
    """The registration fact for one specification, or None."""
    row = conn.execute(
        "SELECT artifact_ref, artifact_kind, content_digest, ingest_disposition, "
        "       evidence_eligible, origin_event_digest "
        "FROM source_artifacts WHERE artifact_ref = ? AND artifact_kind = ? "
        "ORDER BY ledger_seq LIMIT 1",
        (artifact_ref, artifact_kind),
    ).fetchone()
    return None if row is None else dict(row)


def read_verified(conn, root: Path, artifact_ref: str, artifact_kind: str) -> dict:
    """Read a registered specification, re-checking the file against its fact EVERY time.

    Verifying once at registration would only prove what the file was then. The window is
    opened from what the file is now, so that is what gets compared.
    """
    fact = find_registered(conn, artifact_ref, artifact_kind)
    if fact is None:
        raise SpecificationError(
            f"{artifact_kind} {artifact_ref!r} is not registered in this ledger; a window is "
            f"opened only from specifications the ledger can name"
        )
    path = Path(root) / artifact_ref
    if not path.is_file():
        raise SpecificationError(
            f"{artifact_kind} {artifact_ref!r} is registered but absent at {path}"
        )
    found = content_digest(path)
    if found != fact["content_digest"]:
        raise SpecificationError(
            f"{artifact_kind} {artifact_ref!r} has content {found[:12]}, but the ledger "
            f"registered {str(fact['content_digest'])[:12]}; the file changed after "
            f"registration"
        )
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SpecificationError(f"{artifact_ref!r} is not readable JSON: {exc}") from exc
