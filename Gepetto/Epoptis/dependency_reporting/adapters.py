# ---
# Header_Standard: "V1.4"
# Title: "Upstream Version Adapters"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Adapters"
# FilePath: "Gepetto/Epoptis/dependency_reporting/adapters.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Manager-native upstream lookups dispatched by latest_source scheme, each degrading to a typed observation_status rather than failing the run, so an incomplete observation always states why it is incomplete."
# DocID: "179f2c3594571d8ceea00f4749b6eaa4"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Upstream adapters, one per ``latest_source`` scheme.

Two rules shape every adapter here.

*Manager-native only.* Each ecosystem is asked in its own language — winget for
winget rows, the GitHub Releases API for vendored binaries, ``npm view`` for the
npm-global row. Nothing in this module resolves a Python dependency itself,
because a second resolver would be a second source of truth and the whole point
of BL-121 is that there is one. A uv world has no upstream channel to ask at
all; what can be observed about a world is local, and lives in :mod:`.worlds`.

*Degrade, never fail.* Offline, rate-limited and unauthenticated are all normal
conditions for a manually triggered report. They produce an ``unknown``
comparison and a successful run — but never a silent one. Every degradation
carries an ``observation_status`` naming its kind, and the report enforces the
invariant that an ``unknown`` comparison must carry a non-``ok`` status. That is
what separates "we asked and the answer was nothing" from "we never managed to
ask": ``source-unavailable`` could not reach the source, ``parse-failed``
reached it and could not read the answer, and ``manager-failed`` means the
manager this row hangs off could not enumerate at all, so nothing downstream of
it was ever asked.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .cache import ResponseCache
from .probes import resolve_tokens, run_argv

GITHUB_API = "https://api.github.com"
HTTP_TIMEOUT_SEC = 20

# HTTP is done with the standard library rather than httpx on purpose. This
# module must keep working when the project environment is incomplete — which
# is not hypothetical: the AP-4b live run found the canonical .venv missing
# httpx's own transport dependency, so an httpx call raised ModuleNotFoundError
# instead of degrading. A reporter whose job is to observe a drifting
# environment cannot itself be a casualty of that drift, and urllib is the only
# HTTP client guaranteed to be importable wherever Python runs.

# The observation_status vocabulary. It is report output, not manifest schema,
# so it lives here rather than in meta — the manifest describes dependencies,
# not the health of an attempt to observe them.
#
#   ok                 the observation completed; both sides were obtained
#   source-unavailable the upstream source could not be reached or had nothing
#                      to say (offline, rate-limited, binary absent, no stable
#                      release published)
#   parse-failed       the source answered and the answer could not be read
#                      (unparseable table, malformed JSON, regex no-match)
#   manager-failed     the manager this row hangs off could not enumerate, so
#                      this row was never asked at all
STATUS_OK = "ok"
STATUS_SOURCE_UNAVAILABLE = "source-unavailable"
STATUS_PARSE_FAILED = "parse-failed"
STATUS_MANAGER_FAILED = "manager-failed"

OBSERVATION_STATUSES = (STATUS_OK, STATUS_SOURCE_UNAVAILABLE, STATUS_PARSE_FAILED, STATUS_MANAGER_FAILED)


@dataclass
class UpstreamResult:
    latest_version: str | None = None
    latest_release_date: str | None = None
    release_channel: str = "unknown"
    status: str = STATUS_SOURCE_UNAVAILABLE
    error: str | None = None
    prereleases_seen: list[str] = field(default_factory=list)
    source_note: str | None = None
    cache_age_seconds: float | None = None


def github_token() -> str | None:
    """Read ``GITHUB_TOKEN``; empty or whitespace-only counts as unset."""
    raw = os.environ.get("GITHUB_TOKEN")
    if raw is None:
        return None
    token = raw.strip()
    return token or None


# --------------------------------------------------------------------------
# winget — ONE enumeration for every winget row
# --------------------------------------------------------------------------


_WINGET_NO_UPGRADES = "no installed package found matching input criteria"


def parse_winget_upgrade(text: str) -> dict[str, dict[str, str]]:
    """Parse ``winget upgrade`` column output into ``{id: {version, available}}``.

    winget emits width-aligned columns with no machine-readable mode, so column
    offsets are derived from the header row rather than guessed. An empty result
    set is a valid enumeration, not a failure: it means every tracked package is
    already current, which is exactly what we need to report ``equal``.
    """
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if any(_WINGET_NO_UPGRADES in ln.lower() for ln in lines):
        return {}

    header_idx = None
    for i, line in enumerate(lines):
        if "Id" in line and "Version" in line and "Available" in line:
            header_idx = i
            break
    if header_idx is None:
        raise ValueError("no winget upgrade header row (Name/Id/Version/Available) found")

    header = lines[header_idx]
    cols = {}
    for name in ("Name", "Id", "Version", "Available", "Source"):
        pos = header.find(name)
        if pos >= 0:
            cols[name] = pos
    if "Id" not in cols or "Available" not in cols:
        raise ValueError("winget upgrade header lacks Id/Available columns")

    order = sorted(cols.items(), key=lambda kv: kv[1])
    bounds = {}
    for idx, (name, start) in enumerate(order):
        end = order[idx + 1][1] if idx + 1 < len(order) else len(header) + 4096
        bounds[name] = (start, end)

    out: dict[str, dict[str, str]] = {}
    for line in lines[header_idx + 1 :]:
        if set(line.strip()) <= {"-"}:
            continue
        if line.strip().lower().startswith(("upgrades available", "package(s) have")):
            continue
        def cell(name: str) -> str:
            if name not in bounds:
                return ""
            s, e = bounds[name]
            return line[s:e].strip() if len(line) > s else ""

        pkg_id = cell("Id")
        if not pkg_id or " " in pkg_id:
            continue
        out[pkg_id] = {"version": cell("Version"), "available": cell("Available")}
    return out


class WingetAdapter:
    """One ``winget upgrade`` enumeration, shared by every winget row."""

    def __init__(self, cache: ResponseCache) -> None:
        self.cache = cache
        self._table: dict[str, dict[str, str]] | None = None
        self._error: str | None = None
        self._status: str = STATUS_OK
        self._loaded = False
        self._cache_age: float | None = None

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        key = "winget:upgrade:v1"
        cached = self.cache.get(key)
        if cached is not None:
            self._table = cached.payload
            self._cache_age = cached.age_seconds
            return
        env_backup = os.environ.get("WINGET_DISABLE_INTERACTIVITY")
        os.environ["WINGET_DISABLE_INTERACTIVITY"] = "1"
        try:
            ran, text, _rc = run_argv(
                ["winget", "upgrade", "--include-unknown", "--disable-interactivity"], timeout=180
            )
        finally:
            if env_backup is None:
                os.environ.pop("WINGET_DISABLE_INTERACTIVITY", None)
            else:
                os.environ["WINGET_DISABLE_INTERACTIVITY"] = env_backup
        if not ran:
            self._error = f"winget enumeration failed: {text}"
            self._status = STATUS_MANAGER_FAILED
            return
        try:
            table = parse_winget_upgrade(text)
        except ValueError as exc:
            self._error = f"winget enumeration unparseable: {exc}"
            self._status = STATUS_PARSE_FAILED
            return
        self._table = table
        self.cache.put(key, table)

    def lookup(self, package_id: str, installed: str | None) -> UpstreamResult:
        self._load()
        if self._table is None:
            return UpstreamResult(status=self._status, error=self._error, source_note="winget")
        row = self._table.get(package_id)
        if row is None:
            # Absent from the upgrade list means winget considers it current.
            return UpstreamResult(
                latest_version=installed,
                release_channel="stable",
                status=STATUS_OK,
                source_note="winget upgrade: package absent from upgrade list (current)",
                cache_age_seconds=self._cache_age,
            )
        return UpstreamResult(
            latest_version=row.get("available") or None,
            release_channel="stable",
            status=STATUS_OK,
            source_note="winget upgrade: upgrade available",
            cache_age_seconds=self._cache_age,
        )

    @property
    def enumeration_failed(self) -> bool:
        self._load()
        return self._table is None

    @property
    def enumeration_error(self) -> str | None:
        self._load()
        return self._error


# --------------------------------------------------------------------------
# GitHub Releases
# --------------------------------------------------------------------------

_SEMVER_TAG = re.compile(r"^v?(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.\-]+)?)$")


class GitHubAdapter:
    def __init__(self, cache: ResponseCache) -> None:
        self.cache = cache

    def lookup(self, repo: str) -> UpstreamResult:
        key = f"github:releases:{repo}:v1"
        cached = self.cache.get(key)
        if cached is not None:
            return self._from_payload(cached.payload, cache_age=cached.age_seconds)

        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "gepetto-bl121-dependency-reporter",
        }
        token = github_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"

        request = urllib.request.Request(  # noqa: S310 - fixed https host, no user input in the URL
            f"{GITHUB_API}/repos/{repo}/releases?per_page=30",
            headers=headers,
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SEC) as resp:  # noqa: S310
                body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429):
                return UpstreamResult(
                    status=STATUS_SOURCE_UNAVAILABLE,
                    error=f"github rate limited or forbidden (HTTP {exc.code})",
                    source_note="github",
                )
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE, error=f"github HTTP {exc.code}", source_note="github"
            )
        except (urllib.error.URLError, OSError, ValueError) as exc:
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE, error=f"{type(exc).__name__}: {exc}", source_note="github"
            )

        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            return UpstreamResult(
                status=STATUS_PARSE_FAILED, error=f"github body not JSON: {exc}", source_note="github"
            )
        if not isinstance(payload, list):
            return UpstreamResult(
                status=STATUS_PARSE_FAILED, error="github body was not a release list", source_note="github"
            )

        slim = [
            {
                "tag_name": r.get("tag_name"),
                "prerelease": bool(r.get("prerelease")),
                "draft": bool(r.get("draft")),
                "published_at": r.get("published_at"),
            }
            for r in payload
            if isinstance(r, dict)
        ]
        self.cache.put(key, slim)
        return self._from_payload(slim, cache_age=None)

    @staticmethod
    def _from_payload(releases: list[dict[str, Any]], cache_age: float | None) -> UpstreamResult:
        prereleases = [r["tag_name"] for r in releases if r.get("prerelease") and r.get("tag_name")]
        stable = [r for r in releases if not r.get("prerelease") and not r.get("draft")]
        if not stable:
            # The API answered and parsed cleanly; what is missing is a stable
            # release to point at. That is the source having nothing to say
            # rather than a parse problem — and it is emphatically not "ok with
            # no version", because a prerelease must never become the answer.
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE,
                error=f"no stable release published ({len(prereleases)} prerelease(s) seen, none comparable)",
                prereleases_seen=prereleases,
                source_note="github releases",
                cache_age_seconds=cache_age,
            )
        newest = stable[0]
        tag = newest.get("tag_name") or ""
        match = _SEMVER_TAG.match(tag)
        return UpstreamResult(
            latest_version=match.group(1) if match else tag or None,
            latest_release_date=newest.get("published_at"),
            release_channel="stable",
            status=STATUS_OK,
            prereleases_seen=prereleases,
            source_note="github releases (stable only; prereleases recorded, never compared)",
            cache_age_seconds=cache_age,
        )


# --------------------------------------------------------------------------
# npm
# --------------------------------------------------------------------------


class NpmAdapter:
    def __init__(self, cache: ResponseCache) -> None:
        self.cache = cache

    def lookup(self, package: str) -> UpstreamResult:
        key = f"npm:view:{package}:v1"
        cached = self.cache.get(key)
        if cached is not None:
            return self._from_payload(cached.payload, cache_age=cached.age_seconds)

        ran, text, _rc = run_argv(["npm", "view", package, "--json"], timeout=120)
        if not ran:
            return UpstreamResult(status=STATUS_SOURCE_UNAVAILABLE, error=text, source_note="npm")
        try:
            blob = json.loads(text)
        except json.JSONDecodeError as exc:
            return UpstreamResult(
                status=STATUS_PARSE_FAILED, error=f"npm view body not JSON: {exc}", source_note="npm"
            )

        dist_tags = blob.get("dist-tags") or {}
        times = blob.get("time") or {}
        latest = dist_tags.get("latest") or blob.get("version")
        slim = {
            "latest": latest,
            "published_at": times.get(latest) if latest else None,
            "prereleases": [v for tag, v in dist_tags.items() if tag != "latest"],
        }
        self.cache.put(key, slim)
        return self._from_payload(slim, cache_age=None)

    @staticmethod
    def _from_payload(slim: dict[str, Any], cache_age: float | None) -> UpstreamResult:
        if not slim.get("latest"):
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE, error="npm returned no latest dist-tag", source_note="npm"
            )
        return UpstreamResult(
            latest_version=slim["latest"],
            latest_release_date=slim.get("published_at"),
            release_channel="stable",
            status=STATUS_OK,
            prereleases_seen=[v for v in slim.get("prereleases", []) if v],
            source_note="npm view dist-tags.latest",
            cache_age_seconds=cache_age,
        )


# --------------------------------------------------------------------------
# uv worlds — uv-native, never a second resolver
# --------------------------------------------------------------------------


class UvWorldAdapter:
    """A uv world has no upstream channel, and this adapter says only that.

    It used to run ``uv lock --check`` here and report lock currency as if it
    were an upstream answer. Two things were wrong with that. ``uv lock`` is a
    forbidden verb for AP-4c in every form, flags included — the ban has no
    exception clause and does not need one. And lock currency is not an upstream
    fact at all: it is one of three *local* observations about a world, and it
    belongs beside the other two rather than smuggled into the field that
    answers "what has upstream published".

    Lock currency, environment population and interpreter conformity are now
    observed by :mod:`.worlds` and reported in the row's ``world_state`` block,
    each with its own verdict. What remains here is the honest upstream answer
    for a world: there isn't one. The scheme is ``none``, the comparison is
    ``manager-delegated`` via ``manager_ref``, and ``latest_version`` stays None
    by design.

    The status is ``ok``, not ``source-unavailable``: nothing was attempted and
    nothing failed, and the comparison this feeds is ``manager-delegated``
    rather than ``unknown``, so the unknown-needs-a-reason invariant is not in
    play. ``error`` stays None so this cannot appear as a discovery error.
    """

    def __init__(self, cache: ResponseCache) -> None:
        self.cache = cache  # kept for interface symmetry; nothing is fetched

    def lookup(self, world_root: Path) -> UpstreamResult:
        if not world_root.is_dir():
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE, error=f"world root missing: {world_root}", source_note="uv"
            )
        return UpstreamResult(
            latest_version=None,
            release_channel="n/a",
            status=STATUS_OK,
            error=None,
            source_note=(
                "uv world: no upstream release channel exists for a dependency world (by design). "
                "Local state is observed separately — see world_state."
            ),
        )


# --------------------------------------------------------------------------
# os rows — presence and version only
# --------------------------------------------------------------------------


class OsAdapter:
    """OS-delivered rows have no upstream feed to query. Presence only.

    The status is ``source-unavailable`` rather than ``ok``, and the choice is
    deliberate. These rows yield no upstream version, so their comparison is
    ``unknown``, and an ``unknown`` that claimed status ``ok`` would be an
    unexplained blank — exactly what the invariant exists to forbid. Of the four
    declared statuses this is the honest one: there is no source available to
    query, because the OS publishes none.

    ``error`` stays None on purpose. Nothing failed here, so this must not land
    in the report's discovery errors; the reason lives in ``source_note``, where
    a reader sees "by design" rather than "went wrong".
    """

    @staticmethod
    def lookup() -> UpstreamResult:
        return UpstreamResult(
            latest_version=None,
            release_channel="n/a",
            status=STATUS_SOURCE_UNAVAILABLE,
            error=None,
            source_note="os-delivered: no upstream release channel exists to query (by design, not a failure)",
        )


# --------------------------------------------------------------------------
# dispatch
# --------------------------------------------------------------------------


@dataclass
class AdapterSet:
    winget: WingetAdapter
    github: GitHubAdapter
    npm: NpmAdapter
    uv_world: UvWorldAdapter
    os_layer: OsAdapter

    @classmethod
    def build(cls, cache: ResponseCache) -> AdapterSet:
        return cls(
            winget=WingetAdapter(cache),
            github=GitHubAdapter(cache),
            npm=NpmAdapter(cache),
            uv_world=UvWorldAdapter(cache),
            os_layer=OsAdapter(),
        )

    def lookup(self, row: dict[str, Any], installed: str | None, roots: dict[str, str]) -> UpstreamResult:
        """Dispatch by ``latest_source`` scheme, degrading on anything at all.

        The blanket except is deliberate and load-bearing. "An adapter that
        cannot degrade to unknown" is an escalation condition for this work
        order, and the AP-4b live run proved that adapters fail in ways no
        narrow except clause anticipates — an incomplete environment raised
        ModuleNotFoundError from inside an HTTP client. Making degradation
        structural rather than per-adapter means a future adapter cannot
        reintroduce the failure by forgetting a clause.

        An adapter that raises is classified ``source-unavailable``: the
        exception says the lookup never completed, and attributing it to a parse
        would claim knowledge of how far it got.
        """
        try:
            return self._dispatch(row, installed, roots)
        except Exception as exc:  # noqa: BLE001 - degradation is the contract
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE,
                error=f"adapter raised {type(exc).__name__}: {exc}",
                source_note="adapter failure, degraded rather than propagated",
            )

    def _dispatch(self, row: dict[str, Any], installed: str | None, roots: dict[str, str]) -> UpstreamResult:
        latest_source = row.get("latest_source")
        if row["class"] == "uv-world":
            world_root = Path(resolve_tokens(row["install_location"], roots) or ".")
            return self.uv_world.lookup(world_root)
        if latest_source is None:
            return self.os_layer.lookup()
        scheme, _, target = str(latest_source).partition(":")
        if scheme == "winget":
            return self.winget.lookup(target, installed)
        if scheme == "github":
            return self.github.lookup(target)
        if scheme == "npm":
            return self.npm.lookup(target)
        return UpstreamResult(
            status=STATUS_SOURCE_UNAVAILABLE, error=f"no adapter for latest_source scheme {scheme!r}"
        )


def manager_subtree(rows: tuple[dict[str, Any], ...], manager_id: str) -> set[str]:
    """Every transitive descendant of ``manager_id`` via ``manager_ref`` edges.

    Transitive, not just direct children: if the manager that installs ``uv``
    cannot be enumerated, then what we believe about ``uv`` is unverified, and
    what the uv worlds delegate to ``uv`` inherits that doubt.
    """
    children: dict[str, list[str]] = {}
    for row in rows:
        parent = row.get("manager_ref")
        if parent:
            children.setdefault(parent, []).append(row["id"])
    out: set[str] = set()
    stack = list(children.get(manager_id, []))
    while stack:
        node = stack.pop()
        if node in out:
            continue
        out.add(node)
        stack.extend(children.get(node, []))
    return out
