# ---
# Header_Standard: "V1.4"
# Title: "Dependency Manifest Loader"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Manifest"
# FilePath: "Gepetto/Epoptis/dependency_reporting/manifest.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Loads dependency_manifest.yaml behind a hard-fail contract of eleven checks. Every check is a load error, never a warning, so no consumer can read a manifest that lies about itself."
# DocID: "7f8b0a27577792514df4b34d34c544eb"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Manifest loading with a hard-fail validation contract.

The eleven checks below are the AP-4a validation set promoted from hand-run
commands into load-time enforcement, plus the BL-133 AP-2 anchor check and the
watchlist check. They are deliberately *errors*, not warnings: a manifest that
fails any of them describes a dependency graph that does not exist, and a report
generated from it would be confidently wrong.

Comparison capability per version scheme is read from ``meta.version_schemes``,
never from a constant in this module. That is the point of the meta block: a
scheme that may not be ordered cannot become orderable because somebody edited
Python instead of the manifest.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from yaml.constructor import ConstructorError
from yaml.nodes import MappingNode

from .constraints import AnchorError, anchor_of

_MERGE_TAG = "tag:yaml.org,2002:merge"


class _StrictSafeLoader(yaml.SafeLoader):
    """``SafeLoader`` that refuses a mapping declaring one key twice.

    A deliberate local copy of ``Gepetto.config.yaml_strict``. Epoptis observes
    the rest of the system and imports nothing from it — the package has no
    cross-domain edges at all — and one small duplicated loader is a cheaper
    price than the first such edge, which the Target-Architecture §11.2 import
    direction has not been ruled on (BL-148). Revisit when it is.

    Duplicate keys matter here for the same reason as everywhere else, plus one
    local reason: check ``2-unique-ids`` compares ids across the dependencies
    *list*, so a key written twice inside one row collapses before that check
    can see the collision.
    """

    def construct_mapping(
        self, node: MappingNode, deep: bool = False
    ) -> dict[Any, Any]:
        # Checked before flattening: a merge key plus an explicit key of the
        # same name is valid YAML in which the explicit one wins, not a
        # duplicate, and after flattening the two are indistinguishable.
        seen: dict[Any, int] = {}
        for key_node, _ in node.value:
            if key_node.tag == _MERGE_TAG:
                continue
            key = self.construct_object(key_node, deep=deep)
            try:
                hash(key)
            except TypeError:
                continue
            first = seen.get(key)
            if first is not None:
                raise ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found duplicate key {key!r} (first declared on line {first})",
                    key_node.start_mark,
                )
            seen[key] = key_node.start_mark.line + 1

        # Load-bearing: without it `<<` reaches the constructor as an ordinary
        # key and every merge document fails to parse.
        self.flatten_mapping(node)
        return super().construct_mapping(node, deep=deep)


# A citation that ends in a position rather than a name. Banned since BL-133
# AP-2: the form was false in five of twenty-one entries when BL-132 audited it,
# and a wrong line number points confidently at unrelated text instead of failing.
_LINE_ANCHOR = re.compile(r":\d+(?:[-,]\d+)*$")

# The same ban, applied to PROSE (BL-133 AP-4.6). AP-2 migrated the structured
# citations and the form promptly survived in two `prerequisite_notes` entries,
# one of which — `.gitignore:166-168` — pointed at unrelated lines. A rule that
# only guards the structured fields teaches the habit to move into free text, so
# it is enforced everywhere the manifest cites a file.
#
# The extension list is an allowlist on purpose. A bare `<word>:<digits>` rule
# cannot be used here: this manifest legitimately writes `127.0.0.1:8085` and
# `api.openai.com:443`, and both would match it. Only the file kinds this
# manifest actually cites are treated as citations.
_CITED_FILE_KINDS = (
    "ps1", "psm1", "py", "json", "yaml", "yml", "toml", "cmd", "bat", "vbs",
    "md", "txt", "lock", "cfg", "ini", "gitignore", "gitattributes",
)
_PROSE_LINE_ANCHOR = re.compile(
    r"[\w./\\-]*\.(?:" + "|".join(_CITED_FILE_KINDS) + r"):\d+(?:[-,]\d+)*"
)

# Keys a watchlist entry may never carry. The watchlist observes; it does not
# grade. Each of these would turn a recorded question into a recorded answer,
# and the instrument would become a recommendation engine one merge at a time.
_VERDICT_KEYS = frozenset(
    {"status", "verdict", "met", "satisfied", "triggered", "action", "due", "priority", "severity"}
)

_WATCHLIST_REQUIRED = ("id", "subject", "kind", "condition", "rationale", "recorded")

_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")

# Terms that assert a dependency ought to change. They are forbidden in the
# manifest and in every report this package emits (BL-121 AP-4a).
FORBIDDEN_TERMS = ("update_required", "recommended_version", "should_upgrade")

# A drive letter, a UNC root, or a POSIX absolute root.
_ABSOLUTE_PATH = re.compile(r"(?:[A-Za-z]:[\\/])|(?:^|[^%\w])(?://|\\\\)|(?:^|[^%\w])/(?:home|usr|opt|etc|var)/")

_KEBAB = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")

_REQUIRED_ROW_FIELDS = (
    "id",
    "class",
    "manager_ref",
    "acquisition_kind",
    "install_location",
    "declared_constraints",
    "version_check",
    "latest_source",
    "version_scheme",
    "prerequisite_notes",
    "aliases",
    "source_annotation",
)


class ManifestError(Exception):
    """The manifest cannot be trusted. Always fatal — never downgraded."""

    def __init__(self, check: str, detail: str) -> None:
        super().__init__(f"[{check}] {detail}")
        self.check = check
        self.detail = detail


@dataclass(frozen=True)
class Manifest:
    """A validated manifest. Constructing one is the only way to get here."""

    path: Path
    meta: dict[str, Any]
    rows: tuple[dict[str, Any], ...]
    # Additive since BL-133 AP-4.6, and optional: a manifest with no watch
    # conditions is a valid manifest, so this defaults to empty rather than
    # making every existing test fixture declare a section it does not use.
    watchlist: tuple[dict[str, Any], ...] = ()

    @property
    def by_id(self) -> dict[str, dict[str, Any]]:
        return {r["id"]: r for r in self.rows}

    def comparison_caps(self, version_scheme: str) -> frozenset[str]:
        """Verdicts ``comparison_upstream`` may take for this scheme.

        Read from ``meta.version_schemes``. A scheme absent from the meta block
        is a load-time failure (check 8), so this never guesses.
        """
        for entry in self.meta["version_schemes"]:
            if entry["value"] == version_scheme:
                return frozenset(entry["comparison"])
        raise ManifestError("version-scheme-cap", f"no declared caps for scheme {version_scheme!r}")

    def location_tokens(self) -> tuple[str, ...]:
        return tuple(t["token"] for t in self.meta["location_tokens"])


# --------------------------------------------------------------------------
# the eleven checks
# --------------------------------------------------------------------------


def _check_1_parses(path: Path) -> tuple[str, dict[str, Any]]:
    raw = path.read_text(encoding="utf-8")
    try:
        doc = yaml.load(raw, Loader=_StrictSafeLoader)
    except yaml.YAMLError as exc:
        raise ManifestError("1-yaml-parse", f"{path.name} is not valid YAML: {exc}") from exc
    if not isinstance(doc, dict) or "meta" not in doc or "dependencies" not in doc:
        raise ManifestError("1-yaml-parse", "expected a mapping with 'meta' and 'dependencies' keys")
    if not isinstance(doc["dependencies"], list) or not doc["dependencies"]:
        raise ManifestError("1-yaml-parse", "'dependencies' must be a non-empty list")
    return raw, doc


def _check_2_unique_ids(rows: list[dict[str, Any]]) -> None:
    seen: set[str] = set()
    for row in rows:
        rid = row.get("id")
        if not isinstance(rid, str) or not _KEBAB.match(rid):
            raise ManifestError("2-unique-ids", f"id {rid!r} is missing or not kebab-case")
        if rid in seen:
            raise ManifestError("2-unique-ids", f"duplicate id {rid!r}")
        seen.add(rid)


def _check_3_manager_refs_resolve(rows: list[dict[str, Any]]) -> None:
    ids = {r["id"] for r in rows}
    for row in rows:
        if "manager_ref" not in row:
            raise ManifestError("3-manager-ref", f"{row['id']}: manager_ref key absent (use null, not omission)")
        ref = row["manager_ref"]
        if ref is not None and ref not in ids:
            raise ManifestError("3-manager-ref", f"{row['id']}: manager_ref {ref!r} resolves to no row")
        if ref == row["id"]:
            raise ManifestError("3-manager-ref", f"{row['id']}: manager_ref points at itself")


def _check_4_no_cycles(rows: list[dict[str, Any]]) -> None:
    """manager_ref edges must form a forest, not a graph with cycles."""
    parent = {r["id"]: r["manager_ref"] for r in rows}
    for start in parent:
        seen = [start]
        node = parent[start]
        while node is not None:
            if node in seen:
                cycle = " -> ".join([*seen, node])
                raise ManifestError("4-no-cycles", f"manager_ref cycle: {cycle}")
            seen.append(node)
            node = parent.get(node)


def _check_5_no_absolute_paths(raw: str) -> None:
    for lineno, line in enumerate(raw.splitlines(), start=1):
        if _ABSOLUTE_PATH.search(line):
            raise ManifestError("5-no-absolute-paths", f"line {lineno} contains an absolute path: {line.strip()!r}")


def _check_6_forbidden_terms(raw: str) -> None:
    for lineno, line in enumerate(raw.splitlines(), start=1):
        for term in FORBIDDEN_TERMS:
            if term in line:
                raise ManifestError("6-forbidden-terms", f"line {lineno} contains forbidden term {term!r}")


def _check_7_unmanaged_reason_iff(rows: list[dict[str, Any]], declared: set[str]) -> None:
    for row in rows:
        managed = row["manager_ref"] is not None
        present = "unmanaged_reason" in row
        if not managed and not present:
            raise ManifestError(
                "7-unmanaged-reason-iff",
                f"{row['id']}: manager_ref is null but unmanaged_reason is absent",
            )
        if managed and present:
            raise ManifestError(
                "7-unmanaged-reason-iff",
                f"{row['id']}: manager_ref is set but unmanaged_reason is present",
            )
        if present and row["unmanaged_reason"] not in declared:
            raise ManifestError(
                "7-unmanaged-reason-iff",
                f"{row['id']}: unmanaged_reason {row['unmanaged_reason']!r} is not a declared value",
            )


def _check_8_enum_values(rows: list[dict[str, Any]], meta: dict[str, Any]) -> None:
    for key in ("classes", "acquisition_kinds", "version_check_strategies", "version_schemes", "unmanaged_reasons"):
        if key not in meta:
            raise ManifestError("8-enum-values", f"meta.{key} is not declared")

    classes = set(meta["classes"])
    kinds = set(meta["acquisition_kinds"])
    strategies = set(meta["version_check_strategies"])
    schemes = {e["value"] for e in meta["version_schemes"]}

    for row in rows:
        for field in _REQUIRED_ROW_FIELDS:
            if field not in row:
                raise ManifestError("8-enum-values", f"{row['id']}: required field {field!r} is absent")
        if row["class"] not in classes:
            raise ManifestError("8-enum-values", f"{row['id']}: class {row['class']!r} undeclared")
        if row["acquisition_kind"] not in kinds:
            raise ManifestError("8-enum-values", f"{row['id']}: acquisition_kind {row['acquisition_kind']!r} undeclared")
        if row["version_scheme"] not in schemes:
            raise ManifestError("8-enum-values", f"{row['id']}: version_scheme {row['version_scheme']!r} undeclared")
        strategy = row.get("version_check", {}).get("strategy")
        if strategy not in strategies:
            raise ManifestError("8-enum-values", f"{row['id']}: version_check.strategy {strategy!r} undeclared")

    for entry in meta["version_schemes"]:
        if not entry.get("comparison"):
            raise ManifestError("8-enum-values", f"version_scheme {entry.get('value')!r} declares no comparison set")


def _check_9_location_tokens(rows: list[dict[str, Any]], meta: dict[str, Any]) -> None:
    tokens = tuple(t["token"] for t in meta["location_tokens"])
    for row in rows:
        loc = row.get("install_location")
        if loc and not loc.startswith(tokens):
            raise ManifestError("9-location-tokens", f"{row['id']}: install_location {loc!r} uses no declared token")
        check = row.get("version_check", {})
        for key in ("path", "bin"):
            value = check.get(key)
            if value and ("/" in value or "\\" in value) and not value.startswith(tokens):
                raise ManifestError(
                    "9-location-tokens",
                    f"{row['id']}: version_check.{key} {value!r} is a path with no declared token",
                )


def _check_10_anchors_well_formed(rows: list[dict[str, Any]]) -> None:
    """Every provenance anchor is one of the declared kinds, and none is a line.

    A load-time check rather than a report-time degradation, for the same reason
    the other ten are: a malformed anchor describes provenance that does not
    exist, and a report built on it would cite a location nobody can check. The
    line-number ban is enforced here too — the form is gone from the manifest
    (BL-133 AP-2), and this is what stops it coming back one entry at a time.
    """
    for row in rows:
        for entry in row.get("declared_constraints", []):
            source = str(entry.get("source", ""))
            if _LINE_ANCHOR.search(source):
                raise ManifestError(
                    "10-anchors",
                    f"{row['id']}: source {source!r} carries a line number; anchors are key, text or "
                    "whole_file, never a position in a file this manifest does not own",
                )
            try:
                anchor_of(entry)
            except AnchorError as exc:
                raise ManifestError("10-anchors", f"{row['id']}: {source}: {exc}") from exc
        for block in ("expected_sha",):
            provenance = (row.get(block) or {}).get("provenance")
            if provenance and _LINE_ANCHOR.search(str(provenance)):
                raise ManifestError(
                    "10-anchors",
                    f"{row['id']}: {block}.provenance {provenance!r} carries a line number",
                )
        # The two evidence classes added in AP-4.6 are provenance-bearing too,
        # so they are held to the same rule rather than inheriting an exemption
        # by being newer than the check.
        for block in ("vendor_attested_digests", "local_witness_digests"):
            for entry in row.get(block) or []:
                provenance = entry.get("provenance")
                if provenance and _LINE_ANCHOR.search(str(provenance)):
                    raise ManifestError(
                        "10-anchors",
                        f"{row['id']}: {block} provenance {provenance!r} carries a line number",
                    )

        # Prose citations. Same ban, the place it actually reappeared.
        for field in ("prerequisite_notes", "aliases"):
            for note in row.get(field) or []:
                hit = _PROSE_LINE_ANCHOR.search(str(note))
                if hit:
                    raise ManifestError(
                        "10-anchors",
                        f"{row['id']}: {field} cites {hit.group(0)!r} by line number; describe the fact or "
                        "anchor it in declared_constraints, where it can be verified",
                    )
        hit = _PROSE_LINE_ANCHOR.search(str(row.get("source_annotation") or ""))
        if hit:
            raise ManifestError(
                "10-anchors",
                f"{row['id']}: source_annotation cites {hit.group(0)!r} by line number",
            )


def _check_11_watchlist_observes_only(watchlist: Any, meta: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    """The watchlist is well-formed, and structurally cannot carry a verdict.

    The shape rules are ordinary. The verdict-key ban is the one that matters:
    P1 says Epoptis observes and does not recommend, and a watch entry is the
    single most natural place for that boundary to erode — one ``status: met``
    field looks harmless and turns the section into a to-do list with a
    conclusion attached. Rejecting the key at load time means the erosion cannot
    happen quietly; it has to be argued for by editing this check.
    """
    if watchlist is None:
        return
    if not isinstance(watchlist, list):
        raise ManifestError("11-watchlist", "'watchlist' must be a list when present")

    kinds = {k["value"] for k in meta.get("watchlist_kinds", [])}
    if watchlist and not kinds:
        raise ManifestError("11-watchlist", "meta.watchlist_kinds is not declared but watch entries exist")
    row_ids = {r["id"] for r in rows}
    seen: set[str] = set()

    for entry in watchlist:
        if not isinstance(entry, dict):
            raise ManifestError("11-watchlist", f"entry {entry!r} is not a mapping")

        wid = entry.get("id")
        if not isinstance(wid, str) or not _KEBAB.match(wid):
            raise ManifestError("11-watchlist", f"watch id {wid!r} is missing or not kebab-case")
        if wid in seen:
            raise ManifestError("11-watchlist", f"duplicate watch id {wid!r}")
        seen.add(wid)

        for field in _WATCHLIST_REQUIRED:
            if field not in entry:
                raise ManifestError("11-watchlist", f"{wid}: required field {field!r} is absent")

        forbidden = sorted(set(entry) & _VERDICT_KEYS)
        if forbidden:
            raise ManifestError(
                "11-watchlist",
                f"{wid}: carries verdict field(s) {forbidden}. A watch entry records what is being "
                "watched for, never whether it happened — that judgement is not this instrument's to make",
            )

        if entry["kind"] not in kinds:
            raise ManifestError("11-watchlist", f"{wid}: kind {entry['kind']!r} undeclared in meta.watchlist_kinds")

        subject = entry["subject"]
        if subject is not None and subject not in row_ids:
            raise ManifestError(
                "11-watchlist",
                f"{wid}: subject {subject!r} resolves to no row (use null for a watch with no row)",
            )

        for field in ("condition", "rationale"):
            if not str(entry.get(field) or "").strip():
                raise ManifestError("11-watchlist", f"{wid}: {field} is empty")

        if not _ISO_DATE.match(str(entry["recorded"])):
            raise ManifestError("11-watchlist", f"{wid}: recorded {entry['recorded']!r} is not an ISO date")


CHECKS = (
    "1-yaml-parse",
    "2-unique-ids",
    "3-manager-ref",
    "4-no-cycles",
    "5-no-absolute-paths",
    "6-forbidden-terms",
    "7-unmanaged-reason-iff",
    "8-enum-values",
    "9-location-tokens",
    "10-anchors",
    "11-watchlist",
)


def load_manifest(path: str | Path) -> Manifest:
    """Load and fully validate a manifest, or raise :class:`ManifestError`.

    Check order matters: parse first, then identity, then the graph, then the
    field-level rules. An earlier failure would make a later check's message
    meaningless, so the first failure is always the most explanatory one.
    """
    path = Path(path)
    raw, doc = _check_1_parses(path)
    rows: list[dict[str, Any]] = doc["dependencies"]
    meta: dict[str, Any] = doc["meta"]

    _check_2_unique_ids(rows)
    _check_3_manager_refs_resolve(rows)
    _check_4_no_cycles(rows)
    _check_5_no_absolute_paths(raw)
    _check_6_forbidden_terms(raw)

    if "unmanaged_reasons" not in meta:
        raise ManifestError("8-enum-values", "meta.unmanaged_reasons is not declared")
    _check_7_unmanaged_reason_iff(rows, {u["value"] for u in meta["unmanaged_reasons"]})
    _check_8_enum_values(rows, meta)
    _check_9_location_tokens(rows, meta)
    _check_10_anchors_well_formed(rows)
    _check_11_watchlist_observes_only(doc.get("watchlist"), meta, rows)

    return Manifest(
        path=path,
        meta=meta,
        rows=tuple(rows),
        watchlist=tuple(doc.get("watchlist") or ()),
    )
