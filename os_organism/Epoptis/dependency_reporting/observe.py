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

from .adapters import (
    CARGO_WORLD_CLASS,
    STATUS_MANAGER_FAILED,
    STATUS_OK,
    AdapterSet,
    UpstreamResult,
    crate_version_key,
)
from .cargo_world import CargoOrigin, CargoWorldError
from .cargo_world import observe as observe_cargo_world
from .constraints import evaluate_declared, resolve_all
from .consumers import ConsumerFacts
from .declarations import PEP440, observe_declarations
from .manifest import Manifest
from .probes import PACKAGE_ROOT_TOKEN, probe, resolve_tokens
from .worlds import UV_WORLD_CLASS, EnvironmentOrigin, WorldState, classify_origin

EQUAL, BEHIND, AHEAD, INCOMPARABLE, UNKNOWN = "equal", "behind", "ahead", "incomparable", "unknown"

# The sole verdict a version_scheme of "none" may take. It is declared in the
# manifest as that scheme's only comparison cap, so this constant names a value
# the data defines — it does not decide it.
MANAGER_DELEGATED = "manager-delegated"

_SEMVER_CORE = re.compile(r"^(\d+)\.(\d+)\.(\d+)")


def _package_root(roots: dict[str, str]) -> Path | None:
    """The observed tree's package directory this run resolved from its
    validated layout (BL-205), or ``None`` when none was resolved."""
    value = roots.get(PACKAGE_ROOT_TOKEN)
    return None if value is None else Path(value)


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
    # Present only on cargo-world rows; None everywhere else. What
    # the project's three declaration files declare, or why they could not be
    # read — see :func:`cargo_state`. ``world_state`` is not reused: a Cargo
    # world is read, never synced or projected.
    cargo_state: dict[str, Any] | None = None
    # crates.io rows only: ``license`` and ``yanked`` of the
    # installed version, as the registry states them. None everywhere else.
    # Value-neutral: nothing here feeds a status, comparison or coverage entry.
    crate_facts: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# --------------------------------------------------------------------------
# cargo worlds
# --------------------------------------------------------------------------

CARGO_APPLICABLE = "applicable"
CARGO_NOT_APPLICABLE = "not-applicable"

# The seed is a cache reserve (BL-183 concept §3.2): its row reports cache
# population and is never compared with upstream (PL ruling). Every other
# cargo-world row looks up its direct crates. Named here rather than flagged in
# the manifest, whose vocabulary AP-5 fixed (classes and acquisition kinds).
SEED_ROWS = frozenset({"cargo-world-seed"})

# Per direct crate of a non-seed world. New values of a new field;
# no existing status or comparison enum is touched.
CRATE_OK = "ok"
CRATE_UNKNOWN = "unknown"
CRATE_NOT_APPLICABLE = "not-applicable"
SEMVER = "semver"

# Cargo's user registry cache: one directory per index, one .crate per package.
# Resolved against the run's %USERPROFILE% root; CARGO_HOME is not consulted.
CARGO_REGISTRY_CACHE = "%USERPROFILE%/.cargo/registry/cache"
CRATES_IO_CACHE_GLOB = "index.crates.io-*"
CRATES_IO_SOURCES = frozenset(
    {"registry+https://github.com/rust-lang/crates.io-index", "sparse+https://index.crates.io/"}
)

CACHE_OBSERVED = "observed"
CACHE_UNKNOWN = "unknown"


def cargo_state(
    row: dict[str, Any],
    world_root: Path,
    repo_root: Path,
    roots: dict[str, str],
    adapters: AdapterSet | None = None,
    semver_caps: frozenset[str] | None = None,
) -> dict[str, Any]:
    """The ``cargo_state`` block of one cargo-world row.

    Three outcomes, never a fourth that looks like an empty world:

    * the project directory is absent in the observed root (a release built
      before it existed): ``not-applicable`` with the reason;
    * it is present and :func:`.cargo_world.observe` refuses a file:
      ``applicable`` with ``fault`` naming the file and its reason, ``state`` None;
    * it is read: ``applicable`` with ``state``.

    The origin handed to the observer is the observed root's own identity, as
    :func:`.worlds.classify_origin` evidences it for the root world.

    A seed row gets ``cache_population`` and no upstream lookup at all; every
    other read world gets ``crates``, one upstream entry per direct dependency
    (:func:`direct_crate_upstream`), when an adapter set is given.
    """
    block: dict[str, Any] = {
        "applicability": CARGO_APPLICABLE,
        "reason": None,
        "fault": None,
        "state": None,
        "cache_population": None,
        "crates": None,
    }
    if not world_root.is_dir():
        block["applicability"] = CARGO_NOT_APPLICABLE
        block["reason"] = (
            f"project directory {row['install_location']} is absent in the observed root {repo_root} "
            "(a release built before the project existed)"
        )
        return block

    root_origin = classify_origin(repo_root, repo_root)
    origin = CargoOrigin(root_origin.kind, {"reason": root_origin.reason, **root_origin.evidence})
    try:
        state = observe_cargo_world(world_root, origin)
    except CargoWorldError as exc:
        block["reason"] = str(exc)
        block["fault"] = {"file": exc.file, "reason": exc.reason}
        return block

    block["state"] = state.to_dict()
    if row["id"] in SEED_ROWS:
        block["cache_population"] = cache_population(state.locked, roots)
    elif adapters is not None:
        block["crates"] = direct_crate_upstream(state, adapters, semver_caps or frozenset())
    return block


def direct_crate_upstream(state: Any, adapters: AdapterSet, caps: frozenset[str]) -> list[dict[str, Any]]:
    """Upstream facts for each direct dependency of a read Cargo world.

    Each entry stands alone: a lookup that fails makes only its own entry
    ``unknown``, with the reason. A dependency that is not a crates.io registry
    crate (path, git, workspace, another registry) is ``not-applicable``.

    The locked version is the crates.io lock entry of that name. A name locked
    in several versions is represented by the highest one, and all of them are
    listed in ``locked_all``: without Cargo's resolver this module cannot say
    which entry the direct edge selects, and the highest is the one a
    requirement written for the newest API would select.

    ``license`` and ``yanked`` are carried as found; they change no status,
    comparison or coverage entry.
    """
    out: list[dict[str, Any]] = []
    for dep in state.direct:
        entry: dict[str, Any] = {
            "name": dep.name,
            "alias": dep.alias,
            "kind": dep.kind,
            "target": dep.target,
            "requirement": dep.requirement,
            "locked": None,
            "locked_all": [],
            "latest": None,
            "comparison": None,
            "distance": None,
            "license": None,
            "yanked": None,
            "prereleases_seen": [],
            "status": CRATE_OK,
            "reason": None,
        }
        out.append(entry)
        if dep.source_kind != "registry" or dep.source_location is not None:
            entry["status"] = CRATE_NOT_APPLICABLE
            entry["reason"] = (
                f"{dep.source_kind} dependency"
                + (f" ({dep.source_location})" if dep.source_location else "")
                + ": not a crates.io registry crate"
            )
            continue
        locked = sorted(
            (p for p in state.locked if p.name == dep.name and p.source in CRATES_IO_SOURCES),
            key=lambda p: crate_version_key(p.version) or (-1, -1, -1),
        )
        entry["locked_all"] = [p.version for p in locked]
        if not locked:
            entry["status"] = CRATE_UNKNOWN
            entry["reason"] = "not locked as a crates.io package in Cargo.lock"
            continue
        entry["locked"] = locked[-1].version
        upstream = adapters.lookup_crate(dep.name, entry["locked"])
        entry["prereleases_seen"] = list(upstream.prereleases_seen)
        facts = upstream.crate_facts or {}
        entry["license"] = facts.get("license")
        entry["yanked"] = facts.get("yanked")
        if upstream.status != STATUS_OK or upstream.latest_version is None:
            entry["status"] = CRATE_UNKNOWN
            entry["comparison"] = UNKNOWN
            entry["reason"] = upstream.error or upstream.source_note or "no upstream answer"
            continue
        entry["latest"] = upstream.latest_version
        entry["comparison"], entry["distance"] = compare_upstream(entry["locked"], entry["latest"], SEMVER, caps)
        if facts.get("reason"):
            entry["reason"] = facts["reason"]
    return out


def cache_population(locked: Any, roots: dict[str, str]) -> dict[str, Any]:
    """Which locked crates.io packages have a ``.crate`` in the user registry cache.

    File existence only: nothing is hashed and nothing is judged. A package of
    another registry, or git and local entries, cannot be looked up this way
    and is counted, not guessed. Without a crates.io cache directory the answer
    is ``unknown``. Lock entries of platforms nobody fetched are locked but not
    cached, so ``absent`` is a fact about the cache, not a defect.
    """
    cache_root = Path(resolve_tokens(CARGO_REGISTRY_CACHE, roots) or CARGO_REGISTRY_CACHE)
    index_dirs = sorted(p for p in cache_root.glob(CRATES_IO_CACHE_GLOB) if p.is_dir()) if cache_root.is_dir() else []
    crates_io = [p for p in locked if p.source in CRATES_IO_SOURCES]
    out: dict[str, Any] = {
        "status": CACHE_OBSERVED,
        "reason": None,
        "cache_root": str(cache_root),
        "index_dirs": [p.name for p in index_dirs],
        "locked_crates_io": len(crates_io),
        "not_looked_up": len(locked) - len(crates_io),
        "present": None,
        "absent": None,
        "absent_packages": None,
    }
    if not index_dirs:
        out["status"] = CACHE_UNKNOWN
        out["reason"] = f"no crates.io registry cache ({CRATES_IO_CACHE_GLOB}) under {cache_root}"
        return out
    absent = [
        f"{p.name} {p.version}"
        for p in crates_io
        if not any((d / f"{p.name}-{p.version}.crate").is_file() for d in index_dirs)
    ]
    out["present"] = len(crates_io) - len(absent)
    out["absent"] = len(absent)
    out["absent_packages"] = absent
    return out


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

    declared = resolve_all(row, repo_root, _package_root(roots))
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
            observed: WorldState = world_observer.observe(row.get("world_id") or row["id"], Path(resolved_location))
            world_state = observed
            contradiction = observed.interpreter_conformity.evidence.get("contradiction")
            if contradiction:
                conflicts.append(f"interpreter corroboration: {contradiction}")
        # The upstream axis for this world's direct declarations. It hangs off
        # the adapter layer alone — no uv call, no world observer — so the
        # AP-4c non-interference guard is untouched by it and an offline suite
        # that stubs the adapters gets an offline answer here for free.
        # It expects what the environment axis expects: the
        # observer's origin (for an absent root: `unknown`, F205-30), or the
        # same classification taken here when no observer classified one (the
        # null observer of the offline suite).
        recorded = world_state.environment_origin if world_state else None
        origin = (
            EnvironmentOrigin.from_dict(recorded)
            if recorded
            else classify_origin(repo_root, Path(resolved_location))
        )
        declarations = [
            observation.to_dict()
            for observation in observe_declarations(
                Path(resolved_location),
                adapters,
                package_caps if package_caps is not None else manifest.comparison_caps(PEP440),
                compare_upstream,
                declaration_source=f"{row['install_location']}/pyproject.toml",
                origin=origin,
            )
        ]

    cargo: dict[str, Any] | None = None
    if row["class"] == CARGO_WORLD_CLASS and resolved_location:
        cargo = cargo_state(
            row, Path(resolved_location), repo_root, roots, adapters, manifest.comparison_caps(SEMVER)
        )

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
        cargo_state=cargo,
        crate_facts=upstream.crate_facts,
    )
