# ---
# Header_Standard: "V1.4"
# Title: "LLMAC File Content Digest"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/ledger/digests.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-01"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The one digest of a file's bytes, streamed so an evidence bundle does not have to fit in
#   memory. Public because both the ledger and the campaign depend on it; it holds no ledger
#   state and imports nothing from this package.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-digests-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""This is the digest of a FILE'S CONTENT -- the bytes on disk, read in 1 MiB chunks.

`digest` is overloaded in this package and the ambiguity is worth naming. Event, payload and
record digests belong to `events.py` and are a different thing: they hash a canonicalized
object, so two files differing only in whitespace share one of those and not one of these.
Nothing here canonicalizes; what is on disk is what is hashed.
"""

from __future__ import annotations

import hashlib
from pathlib import Path


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
