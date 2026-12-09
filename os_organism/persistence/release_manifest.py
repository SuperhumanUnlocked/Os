"""Release manifest schema and layout rules (BL-205 AP-2a).

A materialized release carries ``release.json`` beside its code. This module
owns what a manifest IS: the accepted schema versions, the closed key set of
each, every value rule, and the layout a manifest states -- the package
directory that holds the code and the environment-variable prefix that
package reads. It decides nothing else: whether a release is productive,
active or the executing code is ``state_root``'s question, asked on top of
these rules.

* **v1** is the manifest the materializer writes today: exactly the v1 keys,
  and its layout is ``Gepetto`` (implied; v1 predates the layout key).
* **v2** is v1 plus a required ``package`` naming an entry of ``LAYOUTS``.

Anything else is refused: an unknown ``schema_version``, a v2 without
``package``, a ``package`` outside the table, a missing or an extra key. A
reader that skipped unknown keys could not tell a newer release from a
corrupted one, so a materializer that writes something new bumps the schema.

Stdlib only and free of every other ``os_organism`` import, so the rules can be
read wherever a manifest is read. The Assessment provenance and Epoptis
world readers keep local copies with identical rules instead of importing
this module (the cross-domain import baseline and PL ruling b, BL-205
WO-2-B1); ``E3/assessment/tests/test_assessment_db.py`` pins the Assessment
copy to ``state_root.release_identity``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

MANIFEST_NAME = "release.json"
#: The release's file listing, sorted ``<sha256>  <path>`` lines; its sha256
#: is the manifest's ``tree_digest``.
FILE_LISTING_NAME = "release.files.sha256"


@dataclass(frozen=True)
class ReleaseLayout:
    """Where a release keeps its code and which environment prefix it reads."""

    package: str
    env_prefix: str


#: The layouts a manifest may state, fixed in code: a release cannot name a
#: layout the reading code does not know.
LAYOUTS: Mapping[str, ReleaseLayout] = MappingProxyType({
    "Gepetto": ReleaseLayout("Gepetto", "GEPETTO_"),
    "os_organism": ReleaseLayout("os_organism", "OS_ORGANISM_"),
})
#: The layout of every manifest v1.
V1_LAYOUT = LAYOUTS["Gepetto"]

_V1_KEYS: frozenset[str] = frozenset({
    "schema_version", "tag", "commit", "source_digest", "tree_digest",
    "lock_digest", "python", "uv_version", "materializer_version", "caddy",
    "venv_digest", "rehearsal", "materialized_at",
})
#: The closed key set of each accepted ``schema_version``.
SCHEMA_KEYS: Mapping[int, frozenset[str]] = MappingProxyType({
    1: _V1_KEYS,
    2: _V1_KEYS | {"package"},
})
_TEXT_KEYS = ("tag", "commit", "python", "uv_version", "materializer_version")
_DIGEST_KEYS = ("source_digest", "tree_digest", "lock_digest", "venv_digest")
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
# The full object name of the tagged commit, never an abbreviation: a short sha
# is ambiguous by construction and names no commit on its own (BL-162 WO-3-B1).
_COMMIT = re.compile(r"[0-9a-f]{40}")
_CADDY_KEYS: frozenset[str] = frozenset({"version", "sha256"})


def manifest_problem(data: Any) -> str | None:
    """The first way ``data`` is not an accepted manifest, or ``None`` when it is.

    Full structural validation: the schema version, its closed key set, then
    every value's type and shape. Partial checking is how a hand-edited or
    truncated manifest would pass as an identity, so nothing here is optional.
    Each refusal names the offending field and value.
    """
    if not isinstance(data, dict):
        return "not a JSON object"
    if "schema_version" not in data:
        return "missing keys ['schema_version']"
    version = data["schema_version"]
    if type(version) is not int or version not in SCHEMA_KEYS:
        return f"schema_version {version!r}, expected one of {sorted(SCHEMA_KEYS)}"
    expected = SCHEMA_KEYS[version]
    missing = sorted(expected - data.keys())
    extra = sorted(data.keys() - expected)
    if missing or extra:
        parts = []
        if missing:
            parts.append(f"missing keys {missing}")
        if extra:
            parts.append(f"unknown keys {extra}")
        return f"schema_version {version}: " + "; ".join(parts)
    for key in _TEXT_KEYS:
        value = data[key]
        if not isinstance(value, str) or not value.strip():
            return f"{key} must be a non-empty string, got {value!r}"
    if not _COMMIT.fullmatch(data["commit"]):
        return f"commit must be 40 lowercase hex (the full commit sha), got {data['commit']!r}"
    for key in _DIGEST_KEYS:
        value = data[key]
        if not isinstance(value, str) or not _DIGEST.fullmatch(value):
            return f"{key} must match sha256:<64 lowercase hex>, got {value!r}"
    if type(data["rehearsal"]) is not bool:
        return f"rehearsal must be a boolean, got {data['rehearsal']!r}"
    caddy = data["caddy"]
    if not isinstance(caddy, dict) or set(caddy) != _CADDY_KEYS:
        return f"caddy must be an object with exactly {sorted(_CADDY_KEYS)}, got {caddy!r}"
    if not isinstance(caddy["version"], str) or not caddy["version"].strip():
        return f"caddy.version must be a non-empty string, got {caddy['version']!r}"
    if not isinstance(caddy["sha256"], str) or not _HEX64.fullmatch(caddy["sha256"]):
        return f"caddy.sha256 must be 64 lowercase hex, got {caddy['sha256']!r}"
    stamp = data["materialized_at"]
    if not isinstance(stamp, str) or not stamp.strip():
        return f"materialized_at must be an ISO-8601 string, got {stamp!r}"
    try:
        datetime.fromisoformat(stamp)
    except ValueError:
        return f"materialized_at {stamp!r} is not ISO-8601"
    if version >= 2 and (not isinstance(data["package"], str) or data["package"] not in LAYOUTS):
        return f"package {data['package']!r} is not a known layout, expected one of {sorted(LAYOUTS)}"
    return None


def manifest_layout(data: Mapping[str, Any]) -> ReleaseLayout:
    """The layout an accepted manifest states (call after ``manifest_problem``)."""
    return V1_LAYOUT if data["schema_version"] == 1 else LAYOUTS[data["package"]]


def layout_listing_problem(root: Path, layout: ReleaseLayout) -> str | None:
    """``None`` when ``root``'s file listing lists ``<package>/__init__.py``.

    A manifest that states a layout its own release does not carry contradicts
    itself; an unreadable or absent listing cannot confirm it. Reads only the
    listing -- no listed file is hashed (that is the release tools' integrity
    check).
    """
    listing = Path(root) / FILE_LISTING_NAME
    entry = f"{layout.package}/__init__.py"
    try:
        lines = listing.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        return f"package {layout.package!r}: {FILE_LISTING_NAME} unreadable ({type(error).__name__})"
    if entry not in {line.split("  ", 1)[1] for line in lines if "  " in line}:
        return f"package {layout.package!r}: {entry} is not listed in {FILE_LISTING_NAME}"
    return None
