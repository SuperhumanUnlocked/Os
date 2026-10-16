"""Upstream observation for direct declarations.

**Direct only, and the boundary is the point.** A direct declaration is a line a
human wrote in ``pyproject.toml`` — ``[project] dependencies`` or a
``[dependency-groups]`` entry. Sixteen in the root world, seven in the
device-agent world. Everything else in those environments is transitive: chosen
by the resolver to satisfy those sixteen and seven, pinned by ``uv.lock``, and
not independently upgradable by anyone. Telling an operator that ``botocore`` is
``behind`` would be telling them something they cannot act on and did not ask
for, and a hundred such rows would bury the seven that mean something. So a
transitive package gets no upstream lookup, no ``behind``, no ``ahead`` and no
distance — not "unknown", but absent from this axis entirely. Its presence and
version are already observed by :mod:`.worlds`, which is the axis it belongs to.

**The index is a precondition, not an assumption.** A declaration is only
comparable against PyPI if PyPI is where it comes from. A ``pkg @ https://…``
direct reference, a ``[tool.uv.sources]`` entry, a configured alternative index —
each means the version history on PyPI is a different project's history, or none
at all. Any of them yields ``unknown`` with an ``observation_status`` naming the
reason, never a silent comparison against the wrong publisher. The root and
device-agent worlds use the default index; the assessment world's two
``[tool.uv.sources]`` Git entries (``instruction-following-eval``, ``ifbench``)
take the source branch. The rule is contractual rather than reactive, because
the day a branch fires unannounced is the day a wrong ``behind`` would be most
convincing.

**No resolution happens here.** The declared specifier is recorded verbatim as
observed text. This module does not decide whether the installed version
satisfies it, whether the latest one would, or whether anything ought to move.
"installed 2.4, latest observed 2.6, behind" is the whole verdict.
"""

from __future__ import annotations

import tomllib
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion

from .adapters import (
    STATUS_OK,
    STATUS_PARSE_FAILED,
    STATUS_SOURCE_UNAVAILABLE,
    AdapterSet,
)
from .worlds import (
    ORIGIN_UNKNOWN,
    EnvironmentOrigin,
    installed_distributions,
    site_packages,
)

# The version scheme every package observation is compared under. Registered in
# the manifest's ``meta.version_schemes`` like every other value, and read back
# from there for its comparison caps — this constant names the scheme, it does
# not define what may be done with it.
PEP440 = "pep440"

# How a declaration's artefacts are obtained, which decides whether PyPI can
# answer for it at all. These are report vocabulary, not manifest schema.
INDEX_DEFAULT = "default-index"
INDEX_DIRECT_URL = "direct-url"
INDEX_UV_SOURCE = "tool-uv-source"
INDEX_CUSTOM = "custom-index"
INDEX_UNPARSEABLE = "unparseable-declaration"


@dataclass(frozen=True)
class DirectDeclaration:
    """One line a human wrote, parsed but not interpreted."""

    name: str
    raw: str
    section: str
    group: str | None
    extras: list[str]
    specifier: str
    marker: str | None
    url: str | None


@dataclass
class DeclarationObservation:
    name: str
    section: str
    group: str | None
    extras: list[str]
    declared_specifier: str
    declaration_marker: str | None
    declaration_source: str
    index_resolution: str
    index_note: str | None
    version_scheme: str
    installed_version: str | None
    latest_observed_version: str | None
    latest_release_date: str | None
    release_channel: str
    prereleases_seen: list[str] = field(default_factory=list)
    comparison_upstream: str = "unknown"
    distance: str | None = None
    observation_status: str = STATUS_SOURCE_UNAVAILABLE
    upstream_note: str | None = None
    upstream_error: str | None = None
    cache_age_seconds: float | None = None
    observed_at: str = ""
    # Facts about whether the project is still being published to, never a
    # verdict about it. None when this declaration has no upstream package
    # channel — not asked, or the index never answered. See
    # :func:`.adapters.liveness_facts`.
    upstream_liveness: dict[str, Any] | None = None
    # BL-168 AP-3 WO-3-C, additive. The evidenced origin of the world's
    # environment (`worlds.classify_origin`), and whether that origin's sync
    # contract installs this declaration at all. False only for a group the
    # origin excludes — a release's `dev` group — never because of what happens
    # to be installed.
    environment_origin: str | None = None
    expected_installed: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# --------------------------------------------------------------------------
# enumeration
# --------------------------------------------------------------------------


def _pyproject(world_root: Path) -> dict[str, Any] | None:
    try:
        return tomllib.loads((world_root / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None


def enumerate_declarations(world_root: Path) -> list[DirectDeclaration]:
    """Every direct declaration of a world, in declaration order.

    ``[project] dependencies`` first, then each dependency group. Group
    membership is carried rather than flattened: "which group is this in" is the
    first question asked of a dependency that turns out to be behind, and
    recovering it later would mean re-reading the file.
    """
    data = _pyproject(world_root)
    if data is None:
        return []

    entries: list[tuple[str, str | None, str]] = []
    for raw in data.get("project", {}).get("dependencies") or []:
        if isinstance(raw, str):
            entries.append(("[project] dependencies", None, raw))
    for group, items in (data.get("dependency-groups") or {}).items():
        for raw in items or []:
            # A dependency group may also include another group, as a table
            # rather than a string. That is a reference, not a declaration, and
            # its members are picked up when that group itself is walked.
            if isinstance(raw, str):
                entries.append((f"[dependency-groups] {group}", str(group), raw))

    out: list[DirectDeclaration] = []
    for section, group, raw in entries:
        try:
            requirement = Requirement(raw)
        except InvalidRequirement:
            out.append(
                DirectDeclaration(
                    name=raw.strip(),
                    raw=raw,
                    section=section,
                    group=group,
                    extras=[],
                    specifier="",
                    marker=None,
                    url=None,
                )
            )
            continue
        out.append(
            DirectDeclaration(
                name=canonicalize_name(requirement.name),
                raw=raw,
                section=section,
                group=group,
                extras=sorted(requirement.extras),
                specifier=str(requirement.specifier),
                marker=str(requirement.marker) if requirement.marker else None,
                url=requirement.url,
            )
        )
    return out


def resolve_index(world_root: Path, declaration: DirectDeclaration) -> tuple[str, str | None]:
    """Where this declaration's artefacts come from. Returns (kind, note).

    Only ``default-index`` may be compared against PyPI. Everything else is a
    different publisher answering a different question, and is reported as such.
    """
    if declaration.specifier == "" and declaration.url is None and " " in declaration.raw.strip():
        return INDEX_UNPARSEABLE, f"declaration {declaration.raw!r} is not a valid PEP 508 requirement"
    if declaration.url:
        return INDEX_DIRECT_URL, (
            f"declared as a direct reference to {declaration.url} (PEP 508 URL), so the default index "
            "does not publish this artefact and its version history is not this project's"
        )

    data = _pyproject(world_root) or {}
    tool_uv = (data.get("tool") or {}).get("uv") or {}

    sources = tool_uv.get("sources") or {}
    for key in sources:
        if canonicalize_name(str(key)) == declaration.name:
            return INDEX_UV_SOURCE, (
                f"[tool.uv.sources] redirects {declaration.name!r} away from the default index "
                f"({sources[key]!r})"
            )

    # A configured alternative or additional index changes what "latest" means
    # for every declaration in the world, so it is answered per world and
    # attributed to each declaration.
    configured: list[str] = []
    if tool_uv.get("index"):
        configured.append("[tool.uv] index")
    for legacy in ("index-url", "extra-index-url", "default-index"):
        if tool_uv.get(legacy):
            configured.append(f"[tool.uv] {legacy}")
    if (world_root / "uv.toml").is_file():
        configured.append("uv.toml is present and may configure an index this reporter did not read")
    if configured:
        return INDEX_CUSTOM, (
            "this world configures a non-default index (" + "; ".join(configured) + "), so a PyPI "
            "version history would not describe what this world actually resolves against"
        )
    return INDEX_DEFAULT, None


# --------------------------------------------------------------------------
# observation
# --------------------------------------------------------------------------


def observe_declarations(
    world_root: Path,
    adapters: AdapterSet,
    caps: frozenset[str],
    compare: Any,
    declaration_source: str,
    origin: EnvironmentOrigin | None = None,
) -> list[DeclarationObservation]:
    """Observe every direct declaration of one world against the default index.

    ``compare`` is :func:`.observe.compare_upstream`, passed in rather than
    imported, because importing it here would close a cycle between this module
    and the one that assembles rows. ``caps`` comes from the manifest's
    ``meta.version_schemes`` entry for ``pep440``, so what verdicts a package may
    take is still declared in the manifest and not decided in Python.

    ``origin`` is the world's evidenced origin, the same one its environment
    check projects from. A declaration in a group that origin excludes (a
    release's ``dev``) is not expected installed: it is not asked upstream and
    not reported missing. Under an ``unknown`` origin nothing is excluded, and a
    missing declaration says that the origin is unknown and why.
    """
    now = datetime.now(UTC).isoformat()
    declarations = enumerate_declarations(world_root)
    if not declarations:
        return []

    packages_dir = site_packages(world_root / ".venv")
    installed = installed_distributions(packages_dir) if packages_dir else {}
    excluded = set(origin.excluded_groups) if origin is not None else set()

    observations: list[DeclarationObservation] = []
    for declaration in declarations:
        kind, note = resolve_index(world_root, declaration)
        observation = DeclarationObservation(
            name=declaration.name,
            section=declaration.section,
            group=declaration.group,
            extras=declaration.extras,
            declared_specifier=declaration.specifier or "(unconstrained)",
            declaration_marker=declaration.marker,
            declaration_source=declaration_source,
            index_resolution=kind,
            index_note=note,
            version_scheme=PEP440,
            installed_version=installed.get(declaration.name),
            latest_observed_version=None,
            latest_release_date=None,
            release_channel="unknown",
            observed_at=now,
            environment_origin=origin.kind if origin is not None else None,
        )

        if origin is not None and declaration.group in excluded:
            # Not asked, and not missing: the origin's sync contract leaves this
            # group out, so its absence IS the expected state.
            observation.expected_installed = False
            observation.observation_status = STATUS_SOURCE_UNAVAILABLE
            observation.upstream_note = (
                f"not asked: group {declaration.group!r} is not installed by this environment's origin "
                f"({origin.kind}, {' '.join(origin.projection_flags)}) — not expected installed, not missing"
            )
            observations.append(observation)
            continue

        if kind == INDEX_UNPARSEABLE:
            observation.observation_status = STATUS_PARSE_FAILED
            observation.upstream_error = note
            observation.upstream_note = "not asked: the declaration itself could not be read"
            observations.append(observation)
            continue
        if kind != INDEX_DEFAULT:
            # Not asked, deliberately. The status says the source is unavailable
            # to *this* adapter, and the note says why that is a property of the
            # declaration rather than a failure of the network.
            observation.observation_status = STATUS_SOURCE_UNAVAILABLE
            observation.upstream_error = note
            observation.upstream_note = f"not asked: {kind}"
            observations.append(observation)
            continue

        upstream = adapters.lookup_package(declaration.name, observation.installed_version)
        observation.latest_observed_version = upstream.latest_version
        observation.latest_release_date = upstream.latest_release_date
        observation.release_channel = upstream.release_channel
        observation.prereleases_seen = upstream.prereleases_seen
        observation.observation_status = upstream.status
        observation.upstream_note = upstream.source_note
        observation.upstream_error = upstream.error
        observation.cache_age_seconds = upstream.cache_age_seconds
        observation.upstream_liveness = upstream.liveness

        if upstream.status == STATUS_OK:
            verdict, distance = compare(
                observation.installed_version, upstream.latest_version, PEP440, caps
            )
            observation.comparison_upstream = verdict
            observation.distance = distance
            if verdict == "unknown" and observation.installed_version is None:
                # Both sides were obtainable in principle; this one is not
                # installed, and an unknown comparison may never carry `ok`.
                observation.observation_status = STATUS_SOURCE_UNAVAILABLE
                observation.upstream_error = (
                    f"{declaration.name} is declared but not installed in this world's environment"
                    + (f" (declaration carries marker {declaration.marker!r})" if declaration.marker else "")
                    + (
                        f"; environment origin unknown — {origin.reason}"
                        if origin is not None and origin.kind == ORIGIN_UNKNOWN
                        else ""
                    )
                )
        else:
            observation.comparison_upstream = "unknown"

        # The capped fact is DERIVED, not stored: it goes into the note field
        # that already exists to say how to read an observation, so both views
        # carry it without the record gaining a verdict field.
        if declaration_is_ceiling(observation.to_dict()) is True:
            observation.upstream_note = (
                f"{observation.upstream_note or ''}; the declared specifier "
                f"{observation.declared_specifier} excludes the latest observed "
                f"{observation.latest_observed_version} — this row's ceiling is its own declaration, "
                "not the index"
            ).lstrip("; ")

        # An upstream that answered about versions but could not date them is
        # degraded on the liveness axis alone. The version verdict stays exactly
        # as observed — downgrading a perfectly good `behind` because a date was
        # missing would misreport the thing that WAS observed — and the reason
        # goes in the note, so "dates unknown" can never be read as "no releases".
        if liveness_is_undated(observation.upstream_liveness):
            observation.upstream_note = (
                f"{observation.upstream_note or ''}; release dates UNKNOWN — the index attributed no "
                "upload time to any version of this project, which is not the same as it having "
                "published none"
            ).lstrip("; ")

        observations.append(observation)
    return observations


def liveness_is_undated(liveness: dict[str, Any] | None) -> bool:
    """The index answered about versions but dated none of them.

    Distinct from ``liveness is None``, which means there was no package channel
    to ask at all. Both are "unknown"; only this one means the project exists and
    its release history could not be timed.
    """
    if liveness is None:
        return False
    return liveness.get("latest_release_date") is None or liveness.get("recent_release_dates") is None


def declaration_is_ceiling(observation: dict[str, Any]) -> bool | None:
    """Is this row's own declaration what stops it moving? Returns True/False/None.

    Derived, never stored. It answers a question from two facts the report
    already holds — the declared specifier and the latest observed version — and
    the answer is recomputed by whoever renders it rather than frozen into a
    verdict field, because a verdict field is a judgement and this is arithmetic.

    ``mcp`` is the live case: installed 1.28.1, published 2.0.0, declared
    ``<2.0,>=1.28``. The row is behind upstream, the installed version satisfies
    the declaration, and the newest published version does not. Reporting only
    "behind" would send someone to look for a stale dependency; the actual state
    is that the ceiling is a line in this repository's own ``pyproject.toml``,
    and that is a different problem with a different owner.

    ``ruff`` shows why "behind and conforming" is not sufficient on its own:
    installed 0.16.2, latest 0.16.3, declared ``>=0.16.1``. Also behind, also
    conforming — and NOT capped, because 0.16.3 satisfies the declaration. Only
    the containment check separates the two.

    **This is a PEP 440 predicate, not resolution.** ``SpecifierSet.contains``
    answers "does this one version satisfy this one specifier". It does not
    choose among candidates, walk a dependency graph, or decide what should be
    installed — which is what :mod:`.constraints` means when it declines to
    judge ranges, and what this reporter is forbidden from doing.
    """
    if observation.get("comparison_upstream") != "behind":
        return False
    latest = observation.get("latest_observed_version")
    declared = observation.get("declared_specifier")
    if not latest or not declared or declared == "(unconstrained)":
        return None
    try:
        specifier = SpecifierSet(declared)
    except InvalidSpecifier:
        return None
    try:
        # prereleases=True so the predicate answers about the version it was
        # handed rather than silently declining a prerelease.
        return not specifier.contains(latest, prereleases=True)
    except InvalidVersion:
        return None


def oldest_release(observations: list[dict[str, Any]]) -> tuple[str, str] | None:
    """The declaration whose newest published release is the oldest of the set.

    A fact, and only a fact. It says which project has gone longest without
    publishing — not that it is stale, not that anything should be done, and
    with no elapsed time attached. The reader has a calendar.
    """
    dated = [
        (o["upstream_liveness"]["latest_release_date"], o["name"])
        for o in observations
        if o.get("upstream_liveness") and o["upstream_liveness"].get("latest_release_date")
    ]
    if not dated:
        return None
    released, name = min(dated)
    return name, released


def capped_declarations(observations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every row whose own declaration is the ceiling, in name order."""
    return sorted(
        (o for o in observations if declaration_is_ceiling(o) is True),
        key=lambda o: o["name"],
    )


def summarise(observations: list[dict[str, Any]]) -> dict[str, int]:
    """Verdict counts, in a fixed order so an absent verdict still reads as 0."""
    counts = {"equal": 0, "behind": 0, "ahead": 0, "incomparable": 0, "unknown": 0}
    for observation in observations:
        verdict = observation["comparison_upstream"]
        counts[verdict] = counts.get(verdict, 0) + 1
    return counts
