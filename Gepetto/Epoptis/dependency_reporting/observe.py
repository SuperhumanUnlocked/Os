# ---
# Header_Standard: "V1.4"
# Title: "Row Observation Assembly"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Observe"
# FilePath: "Gepetto/Epoptis/dependency_reporting/observe.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Builds one observation per manifest row: installed and upstream versions, both comparison axes capped by the declared version scheme, integrity verdict and consumer facts."
# DocID: "3033f4a60f19db2ab370034b4ef59197"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Per-row observation assembly.

Two invariants are enforced here rather than trusted.

*Caps are obeyed.* ``comparison_upstream`` is computed, then intersected with
the caps the manifest declares for that row's version scheme. An ``os-build``
row can therefore never come out ``behind``, no matter what the strings look
like — the cap is applied after the comparison, so a plausible-looking ordering
of two build identifiers is discarded rather than reported.

*Prereleases never drive "behind".* Upstream adapters return the newest stable
release and record prereleases separately. A prerelease is visible in the report
and inert in the verdict.

*A world is not a scalar.* A ``uv-world`` row has no version of its own, so it
carries a ``world_state`` block instead: lock currency, environment population
and interpreter conformity, observed independently and reported independently.
Nothing collapses those three into one verdict, because collapsing them is how
the previous shape managed to report a conforming world while never looking at a
single package.

*A world's packages are two different questions.* ``world_state`` asks whether
the environment matches its own lock — every package, direct and transitive
alike. ``direct_declarations`` asks what the index publishes for the lines a
human actually wrote, and only those. The second list is short on purpose: a
transitive package is not independently upgradable, so an upstream verdict on it
would be information nobody can act on, crowding out the ones they can.

*An unknown always says why.* ``comparison_upstream`` may only be ``unknown``
when ``observation_status`` is something other than ``ok``. Both sides feed it:
a row whose own version probe failed is as incomplete as one whose upstream was
unreachable, and the status names whichever cause applies.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packaging.version import InvalidVersion, Version

from .adapters import STATUS_MANAGER_FAILED, STATUS_OK, AdapterSet, UpstreamResult
from .constraints import evaluate_declared, resolve_all
from .consumers import ConsumerFacts
from .declarations import PEP440, observe_declarations
from .manifest import Manifest
from .probes import probe, resolve_tokens
from .worlds import UV_WORLD_CLASS, WorldState

EQUAL, BEHIND, AHEAD, INCOMPARABLE, UNKNOWN = "equal", "behind", "ahead", "incomparable", "unknown"

# The sole verdict a version_scheme of "none" may take. It is declared in the
# manifest as that scheme's only comparison cap, so this constant names a value
# the data defines — it does not decide it.
MANAGER_DELEGATED = "manager-delegated"

_SEMVER_CORE = re.compile(r"^(\d+)\.(\d+)\.(\d+)")


@dataclass
class Observation:
    id: str
    row_class: str
    manager_ref: str | None
    unmanaged_reason: str | None
    acquisition_kind: str
    version_scheme: str
    resolved_location: str | None
    location_exists: bool
    installed_version: str | None
    installed_probe_error: str | None
    declared_constraints: list[dict[str, Any]]
    latest_observed_version: str | None
    latest_release_date: str | None
    release_channel: str
    prereleases_seen: list[str]
    comparison_upstream: str
    comparison_declared: str
    comparison_declared_reasons: list[str]
    distance: str | None
    integrity: str
    conflicting_sources: list[str]
    consumer_count: int
    consumer_edges: list[str]
    on_boot_path: str
    on_deploy_path: str
    on_pm_access_path: str
    observation_status: str
    upstream_note: str | None
    upstream_error: str | None
    cache_age_seconds: float | None
    observed_at: str
    # Present only on uv-world rows; None everywhere else. Three independent
    # local observations — lock currency, environment population, interpreter
    # conformity — each carrying its own verdict and its own status.
    world_state: dict[str, Any] | None = None
    # Present only on uv-world rows; None everywhere else. The upstream axis for
    # this world's DIRECT declarations only. Transitive packages are absent by
    # design, not unknown — see :mod:`.declarations`.
    direct_declarations: list[dict[str, Any]] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _semver(value: str | None) -> Version | None:
    if not value:
        return None
    match = _SEMVER_CORE.match(value.strip().lstrip("v"))
    if not match:
        return None
    try:
        return Version(".".join(match.groups()))
    except InvalidVersion:
        return None


def _pep440(value: str | None) -> Version | None:
    """Parse as PEP 440, whole and unmodified.

    Deliberately not :func:`_semver`, which slices a three-part core out of the
    front of the string and throws the rest away. That is right for a semver row
    and wrong for a Python distribution: it would read ``26.2`` as no version at
    all, and it would read ``2.13.4rc1`` as ``2.13.4``, silently promoting a
    release candidate to the release it precedes. ``packaging`` is the reference
    implementation of the ordering PyPI itself publishes under, so it is what
    decides.
    """
    if not value:
        return None
    try:
        return Version(value.strip())
    except InvalidVersion:
        return None


def _parser_for(scheme: str):
    return _pep440 if scheme == PEP440 else _semver


def compare_upstream(installed: str | None, latest: str | None, scheme: str, caps: frozenset[str]) -> tuple[str, str | None]:
    """Compare, then apply the scheme's declared cap. Returns (verdict, distance)."""
    # A scheme whose only declared cap is manager-delegated has no scalar of its
    # own to compare — the comparison does not belong here at all, so it is not
    # attempted and not reported as a failure to attempt it. The verdict comes
    # from the manifest's cap rather than from a branch on the scheme name, so
    # renaming the scheme cannot silently strand this path.
    if MANAGER_DELEGATED in caps:
        return MANAGER_DELEGATED, None

    # Nothing to compare is not the same as nothing comparable: unknown means
    # we could not obtain one of the two sides, and is never capped away.
    if installed is None or latest is None:
        return UNKNOWN, None

    if installed.strip() == latest.strip():
        return (EQUAL if EQUAL in caps else INCOMPARABLE), None

    # Anything the scheme cannot order stops here: equality was the only
    # question it was allowed to answer, and the answer was no.
    if BEHIND not in caps and AHEAD not in caps:
        return INCOMPARABLE, None

    parse = _parser_for(scheme)
    a, b = parse(installed), parse(latest)
    if a is None or b is None:
        return INCOMPARABLE, None
    if a == b:
        return EQUAL, None

    verdict = BEHIND if a < b else AHEAD
    if verdict not in caps:
        return INCOMPARABLE, None

    distance = None
    if scheme == "semver":
        lo, hi = (a, b) if a < b else (b, a)
        if lo.major != hi.major:
            distance = "major"
        elif lo.minor != hi.minor:
            distance = "minor"
        else:
            distance = "patch"
    return verdict, distance


def evaluate_integrity(row: dict[str, Any], resolved_location: str | None) -> tuple[str, list[str]]:
    """Verdict for the row's governed digest, plus any source conflicts found."""
    pinned = row.get("expected_sha")
    if not pinned:
        return "not_applicable", []

    artifact_kind = pinned.get("artifact_kind", "unknown")
    conflicts: list[str] = []

    # A pin that covers an archive says nothing about the extracted binary on
    # disk. Reporting that as a match would be the most dangerous kind of
    # wrong: a green integrity line for something never actually checked.
    if pinned.get("covers_installed_executable") is False or artifact_kind == "archive":
        return f"not_pinned({artifact_kind})", conflicts

    if artifact_kind != "tracked-binary":
        return f"not_pinned({artifact_kind})", conflicts

    check_bin = row.get("version_check", {}).get("bin")
    if not resolved_location or not check_bin:
        return "not_pinned(no-artifact-path)", conflicts

    import hashlib

    artifact = Path(resolved_location)
    if not artifact.is_file():
        return "not_pinned(artifact-absent)", conflicts

    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    expected = str(pinned.get("value", "")).lower()
    if digest == expected:
        return "sha_match", conflicts
    conflicts.append(
        f"expected_sha {expected[:16]}… from {pinned.get('provenance')} does not match on-disk {digest[:16]}…"
    )
    return "sha_mismatch", conflicts


def resolve_observation_status(cascaded: bool, probe_failure: str | None, upstream_status: str) -> str:
    """Collapse the row's two observation sides into one typed status.

    Precedence is fixed, and the order is the order of causation:

    1. ``manager-failed`` — the manager could not enumerate, so this row was
       never asked. Nothing further about its upstream is knowable, and the
       systemic cause is the one an operator must fix first.
    2. the local probe's failure kind — the row's own installed reading is the
       primary observation; if that could not be taken, that is the most
       specific thing wrong with this row.
    3. the upstream status — reported when the local side succeeded.

    Only one value is carried, but nothing is lost: ``installed_probe_error``
    and ``upstream_error`` remain separate fields, so a row that failed on both
    sides still shows both. The status says which cause leads.
    """
    if cascaded:
        return STATUS_MANAGER_FAILED
    if probe_failure:
        return probe_failure
    return upstream_status


def observe_row(
    row: dict[str, Any],
    manifest: Manifest,
    adapters: AdapterSet,
    roots: dict[str, str],
    repo_root: Path,
    consumer_facts: ConsumerFacts,
    cascaded: set[str],
    world_observer: Any = None,
    package_caps: frozenset[str] | None = None,
) -> Observation:
    now = datetime.now(UTC).isoformat()
    caps = manifest.comparison_caps(row["version_scheme"])

    resolved_location = resolve_tokens(row.get("install_location"), roots)
    location_exists = bool(resolved_location) and Path(resolved_location).exists()

    probe_result = probe(row, roots)
    installed = probe_result.value

    declared = resolve_all(row, repo_root)
    declared_verdict, declared_reasons = evaluate_declared(installed, declared)

    is_cascaded = row["id"] in cascaded
    if is_cascaded:
        # No upstream call is made at all. The comparison is unknown — we did
        # not ask — and observation_status carries the reason, with manager_ref
        # naming the row to look at next.
        upstream = UpstreamResult(
            status=STATUS_MANAGER_FAILED,
            error=f"manager {row.get('manager_ref')!r} could not enumerate; this row was never asked",
            source_note="manager-failed",
        )
        comparison_upstream, distance = UNKNOWN, None
    else:
        upstream = adapters.lookup(row, installed, roots)
        if upstream.status == STATUS_OK:
            comparison_upstream, distance = compare_upstream(
                installed, upstream.latest_version, row["version_scheme"], caps
            )
        else:
            comparison_upstream, distance = UNKNOWN, None

    # The version_check artifact path is what integrity hashes, not the
    # directory the row installs into.
    artifact_path = resolve_tokens(row.get("version_check", {}).get("bin"), roots)
    integrity, conflicts = evaluate_integrity(row, artifact_path)

    if probe_result.error:
        conflicts.append(f"installed-version probe failed: {probe_result.error}")

    # A uv world's real state is not a scalar, so it is not squeezed into one.
    # The three checks hang off the row as their own block; the only thing that
    # crosses back into the row is a contradiction between two witnesses, which
    # belongs in conflicting_sources because that is exactly what that field is.
    world_state: WorldState | None = None
    declarations: list[dict[str, Any]] | None = None
    if row["class"] == UV_WORLD_CLASS and resolved_location:
        if world_observer is not None:
            world_state = world_observer.observe(row.get("world_id") or row["id"], Path(resolved_location))
            contradiction = world_state.interpreter_conformity.evidence.get("contradiction")
            if contradiction:
                conflicts.append(f"interpreter corroboration: {contradiction}")
        # The upstream axis for this world's direct declarations. It hangs off
        # the adapter layer alone — no uv call, no world observer — so the
        # AP-4c non-interference guard is untouched by it and an offline suite
        # that stubs the adapters gets an offline answer here for free.
        declarations = [
            observation.to_dict()
            for observation in observe_declarations(
                Path(resolved_location),
                adapters,
                package_caps if package_caps is not None else manifest.comparison_caps(PEP440),
                compare_upstream,
                declaration_source=f"{row['install_location']}/pyproject.toml",
            )
        ]

    return Observation(
        id=row["id"],
        row_class=row["class"],
        manager_ref=row.get("manager_ref"),
        unmanaged_reason=row.get("unmanaged_reason"),
        acquisition_kind=row["acquisition_kind"],
        version_scheme=row["version_scheme"],
        resolved_location=resolved_location,
        location_exists=location_exists,
        installed_version=installed,
        installed_probe_error=probe_result.error,
        declared_constraints=[
            {"source": c.source, "field": c.field, "value": c.value, "resolved": c.resolved, "note": c.note}
            for c in declared
        ],
        latest_observed_version=upstream.latest_version,
        latest_release_date=upstream.latest_release_date,
        release_channel=upstream.release_channel,
        prereleases_seen=upstream.prereleases_seen,
        comparison_upstream=comparison_upstream,
        comparison_declared=declared_verdict,
        comparison_declared_reasons=declared_reasons,
        distance=distance,
        integrity=integrity,
        conflicting_sources=conflicts,
        consumer_count=consumer_facts.consumer_count,
        consumer_edges=consumer_facts.consumer_edges,
        on_boot_path=consumer_facts.on_boot_path,
        on_deploy_path=consumer_facts.on_deploy_path,
        on_pm_access_path=consumer_facts.on_pm_access_path,
        observation_status=resolve_observation_status(is_cascaded, probe_result.failure_kind, upstream.status),
        upstream_note=upstream.source_note,
        upstream_error=upstream.error,
        cache_age_seconds=upstream.cache_age_seconds,
        observed_at=now,
        world_state=world_state.to_dict() if world_state else None,
        direct_declarations=declarations,
    )
