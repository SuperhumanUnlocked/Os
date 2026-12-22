"""Upstream adapters, one per ``latest_source`` scheme.

Two rules shape every adapter here.

*Manager-native only.* Each ecosystem is asked in its own language — winget for
winget rows, the GitHub Releases API for vendored binaries, ``npm view`` for the
npm-global row, the PEP 691 simple API for Python distributions. Nothing in this
module resolves a Python dependency itself, because a second resolver would be a
second source of truth and the whole point of BL-121 is that there is one:
:class:`PyPIAdapter` reads a published version list and never decides which
version a constraint would select. A uv world has no upstream channel to ask at
all; what can be observed about a world is local, and lives in :mod:`.worlds`.

*Degrade, never fail.* Offline, rate-limited and unauthenticated are all normal
conditions for a manually triggered report. They produce an ``unknown``
comparison and a successful run — but never a silent one. Every degradation
carries an ``observation_status`` naming its kind, and the report enforces the
invariant that an ``unknown`` comparison must carry a non-``ok`` status. That is
what separates "we asked and the answer was nothing" from "we never managed to
ask": ``source-unavailable`` could not reach the source, ``parse-failed``
reached it and could not read the answer, and ``manager-failed`` means the
manager whose listing this lookup needs could not enumerate. It never spreads
along ``manager_ref``: a row acquired through that manager but asked elsewhere
keeps its own answer.
"""

from __future__ import annotations

import json
import os
import re
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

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
#   manager-failed     the manager whose listing this lookup reads could not
#                      enumerate
STATUS_OK = "ok"
STATUS_SOURCE_UNAVAILABLE = "source-unavailable"
STATUS_PARSE_FAILED = "parse-failed"
STATUS_MANAGER_FAILED = "manager-failed"

OBSERVATION_STATUSES = (STATUS_OK, STATUS_SOURCE_UNAVAILABLE, STATUS_PARSE_FAILED, STATUS_MANAGER_FAILED)

# The manifest class of Cargo project rows. Like a uv world, a
# Cargo world has no upstream release channel of its own.
CARGO_WORLD_CLASS = "cargo-world"

# latest_source schemes of the Rust rows.
CRATES_IO_SCHEME = "crates-io"
RUST_DIST_SCHEME = "rust-dist"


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
    # Only a package channel can answer these. None everywhere else, which is
    # exactly what the report should show for a row that has no such channel.
    liveness: dict[str, Any] | None = None
    # crates.io only: `license` and `yanked` of the INSTALLED
    # version. Value-neutral facts; nothing reads them into a status or verdict.
    crate_facts: dict[str, Any] | None = None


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


# The three outcomes for a row whose upstream is winget (BL-207 D2). The report
# has no field for them: they are read back from ``upstream_note`` by
# :func:`winget_offer`, so ``comparison_upstream`` and ``observation_status``
# keep their closed vocabularies.
UPDATE_AVAILABLE = "UPDATE_AVAILABLE"
NO_UPDATE_OFFERED = "NO_UPDATE_OFFERED"
OFFER_UNKNOWN = "UNKNOWN"

_WINGET_NOTE = "winget"
_WINGET_OFFER_NOTE = "winget upgrade: upgrade available"


def winget_offer(upstream_note: str | None) -> str | None:
    """The offer outcome a winget lookup recorded; ``None`` for any other source.

    Reports written before the outcomes existed called an unlisted package
    current. That note reads as UNKNOWN here: it was also written when the
    listing could not support it.
    """
    if upstream_note == NO_UPDATE_OFFERED:
        return NO_UPDATE_OFFERED
    if upstream_note == _WINGET_OFFER_NOTE:
        return UPDATE_AVAILABLE
    return OFFER_UNKNOWN if (upstream_note or "").startswith(_WINGET_NOTE) else None


_WINGET_COLUMNS = ["Name", "Id", "Version", "Available", "Source"]
_WINGET_EMPTY = "No installed package found matching input criteria."
# The one non-zero exit read as an answer: winget 1.30 ended an `upgrade` that
# matched no package with the empty notice alone and this code (2026-12-22).
_WINGET_NO_MATCH_EXIT = 0x8A150014
_WINGET_EXPLICIT = (
    "The following packages have an upgrade available, but require explicit targeting for upgrade:"
)
_WINGET_COUNT = re.compile(r"(\d+) upgrades? available\.")
_WINGET_WITHHELD = re.compile(
    r"\d+ package\(s\) have (?:version numbers that cannot be determined|pins that prevent upgrade)\..*"
)
# Spinner frames and progress bars, which carry no statement.
_WINGET_PROGRESS = re.compile(r"[-\\|/]|[█▓▒░ ]+(?:\d.*)?")


def _winget_row(line: str, starts: dict[str, int]) -> dict[str, str]:
    order = list(starts.values())
    if len(line) <= starts["Available"] or any(s and line[s - 1 : s] not in ("", " ") for s in order):
        raise ValueError(f"row does not fit the header's columns: {line!r}")
    cells = {
        name: line[start:end].rstrip()
        for (name, start), end in zip(starts.items(), [*order[1:], None], strict=True)
    }
    for name in ("Id", "Version", "Available"):
        cell = cells[name]
        if not cell or cell[0] == " " or "…" in cell or (name != "Version" and " " in cell):
            raise ValueError(f"{name} is empty, misaligned or truncated: {line!r}")
    return {"id": cells["Id"], "version": cells["Version"], "available": cells["Available"]}


def parse_winget_upgrade(text: str) -> dict[str, Any]:
    """``winget upgrade`` column output as ``{"offers": [...], "withheld": str | None}``.

    winget has no machine-readable mode, so column offsets come from the header
    row. An ID that is missing from the result is later read as "no offer", so
    the text is accepted only when it proves itself complete: every line is
    recognised, every row fits the header's columns untruncated, and winget's
    own count (or its empty notice) agrees with the rows. Anything else raises
    ``ValueError``. ``withheld`` is winget's statement that it left packages
    out; the offers hold, but absence from them then proves nothing.
    """
    offers: list[dict[str, str]] = []
    starts: dict[str, int] | None = None
    header_seen = explicit = empty = separator_due = False
    listed = 0  # rows of the main table, before the explicit-targeting one
    count: int | None = None
    withheld: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        stated = line.strip()
        if separator_due:
            if not stated or set(stated) != {"-"}:
                raise ValueError(f"the header is not followed by its separator but by {line!r}")
            separator_due = False
        elif not stated:
            continue
        elif stated.split() in (_WINGET_COLUMNS, _WINGET_COLUMNS[:-1]):
            if (header_seen or empty) and not explicit or starts is not None:
                raise ValueError("a second table without the explicit-targeting notice")
            starts = {m.group(): m.start() for m in re.finditer(r"\S+", line)}
            header_seen = separator_due = True
        elif stated == _WINGET_EMPTY:
            if offers:
                raise ValueError("the empty notice contradicts the listed rows")
            empty, starts = True, None
        elif stated == _WINGET_EXPLICIT:
            explicit, starts = True, None
        elif match := _WINGET_COUNT.fullmatch(stated):
            if count is not None:
                raise ValueError("two upgrade counts")
            count, starts = int(match.group(1)), None
        elif _WINGET_WITHHELD.fullmatch(stated):
            withheld.append(stated)
            starts = None
        elif starts is not None:
            offers.append(_winget_row(line, starts))
            listed += not explicit
        elif not _WINGET_PROGRESS.fullmatch(stated):
            raise ValueError(f"unrecognised line {line!r}")
    if separator_due or (count is None and not empty):
        raise ValueError("the listing ends without winget's upgrade count or empty notice")
    if count is not None and count not in (listed, len(offers)):
        raise ValueError(f"winget counts {count} upgrades, {len(offers)} rows were read")
    return {"offers": offers, "withheld": "; ".join(withheld) or None}


def _release(value: str) -> Version | None:
    try:
        return Version(value)
    except InvalidVersion:
        return None


def _offer_problem(installed: str, listed: str, available: str) -> str | None:
    """Why a listed offer does not apply to the probed installation, if it does not.

    winget may carry a fourth component the probe does not read (Git's
    ``2.55.0.2``), so the two installed versions are held against each other
    at the shorter one's precision.
    """
    ours, theirs, offered = _release(installed), _release(listed), _release(available)
    if ours is None or theirs is None:
        return f"the installed version {installed} cannot be matched to winget's {listed!r}"
    width = min(len(ours.release), len(theirs.release))
    if ours.release[:width] != theirs.release[:width]:
        return f"winget lists {listed} as installed, the probe read {installed}"
    if offered is None or offered <= theirs:
        return f"the offered version {available!r} is not newer than winget's installed {listed}"
    return None


class WingetAdapter:
    """One ``winget upgrade`` enumeration, shared by every winget row."""

    def __init__(self, cache: ResponseCache) -> None:
        self.cache = cache
        self._listing: dict[str, Any] | None = None
        self._error: str | None = None
        self._status: str = STATUS_OK
        self._loaded = False
        self._cache_age: float | None = None

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        # v2: v1 entries were stored without a check of exit code or completeness.
        key = "winget:upgrade:v2"
        cached = self.cache.get(key)
        if cached is not None:
            self._listing = cached.payload
            self._cache_age = cached.age_seconds
            return
        env_backup = os.environ.get("WINGET_DISABLE_INTERACTIVITY")
        os.environ["WINGET_DISABLE_INTERACTIVITY"] = "1"
        try:
            ran, text, rc = run_argv(
                ["winget", "upgrade", "--include-unknown", "--disable-interactivity"], timeout=180
            )
        finally:
            if env_backup is None:
                os.environ.pop("WINGET_DISABLE_INTERACTIVITY", None)
            else:
                os.environ["WINGET_DISABLE_INTERACTIVITY"] = env_backup
        empty = rc == _WINGET_NO_MATCH_EXIT and text.strip() == _WINGET_EMPTY
        if not ran or (rc != 0 and not empty):
            detail = text if not ran else f"exited {rc}; output starts {text.strip().splitlines()[:1]!r}"
            self._error = f"winget enumeration failed: {detail}"
            self._status = STATUS_MANAGER_FAILED
            return
        try:
            listing = parse_winget_upgrade(text)
        except ValueError as exc:
            self._error = f"winget enumeration unparseable: {exc}"
            self._status = STATUS_PARSE_FAILED
            return
        self._listing = listing
        self.cache.put(key, listing)

    def _unknown(self, reason: str, *, failed: bool = True) -> UpstreamResult:
        return UpstreamResult(
            status=STATUS_SOURCE_UNAVAILABLE,
            error=reason if failed else None,
            source_note=f"winget upgrade: {reason}",
            cache_age_seconds=self._cache_age,
        )

    def lookup(self, package_id: str, installed: str | None) -> UpstreamResult:
        self._load()
        if self._listing is None:
            return UpstreamResult(status=self._status, error=self._error, source_note=_WINGET_NOTE)
        if installed is None:
            # The local probe already carries the failure; winget did not fail.
            return self._unknown("the installed version is unknown, so no offer or absence is stated", failed=False)
        rows = [o for o in self._listing["offers"] if o["id"].casefold() == package_id.casefold()]
        if not rows:
            withheld = self._listing["withheld"]
            if withheld:
                return self._unknown(f"{package_id} is not listed, but the listing is incomplete: {withheld}")
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE,
                source_note=NO_UPDATE_OFFERED,
                cache_age_seconds=self._cache_age,
            )
        if len(rows) > 1:
            return self._unknown(f"{package_id} is listed {len(rows)} times; which installation is meant is ambiguous")
        problem = _offer_problem(installed, rows[0]["version"], rows[0]["available"])
        if problem:
            return self._unknown(f"{package_id}: {problem}")
        return UpstreamResult(
            latest_version=rows[0]["available"],
            release_channel="stable",
            status=STATUS_OK,
            source_note=_WINGET_OFFER_NOTE,
            cache_age_seconds=self._cache_age,
        )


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
            "User-Agent": "os-organism-bl121-dependency-reporter",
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

    def lookup(self, package: str, npm: str = "npm") -> UpstreamResult:
        """``npm view <package> --json``, asked of ``npm``.

        ``npm`` is the row's own verified npm (its resolved absolute
        ``version_check.bin``, BL-207 AP-1a): the registry is asked by the same
        installation that reported the global tree, never by whatever shim
        leads PATH. The exit code is read before the body: on failure npm
        still prints a JSON document (``{"error": ...}``), and parsing that
        as package metadata would cache an error as an answer.
        """
        key = f"npm:view:{package}:v1"
        cached = self.cache.get(key)
        if cached is not None:
            return self._from_payload(cached.payload, cache_age=cached.age_seconds)

        ran, text, rc = run_argv([npm, "view", package, "--json"], timeout=120)
        if not ran:
            return UpstreamResult(status=STATUS_SOURCE_UNAVAILABLE, error=text, source_note="npm")
        if rc != 0:
            head = text.strip().splitlines()[:1]
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE,
                error=f"npm view exited {rc}; output starts {head!r}",
                source_note="npm",
            )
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
# PyPI — direct declarations only
# --------------------------------------------------------------------------

PYPI_SIMPLE_URL = "https://pypi.org/simple"
PYPI_SIMPLE_ACCEPT = "application/vnd.pypi.simple.v1+json"


class PyPIAdapter:
    """The published version history of one project on the default index.

    **Reached over HTTP, never through uv.** AP-4c put a non-interference guard
    on every uv argv — a two-verb allowlist with a mandatory ``--offline`` — and
    that guard stays exactly as shipped. Asking uv to fetch from an index would
    mean widening the allowlist and relaxing ``--offline``, which would put the
    thing that once deleted a third of the canonical ``.venv`` back on the
    network path for the sake of a version string. This adapter is an ordinary
    member of the adapter layer, alongside GitHub and npm, and it inherits that
    layer's cache and its degradation contract.

    **Endpoint: the PEP 691 JSON Simple API**, ``/simple/<name>/`` under
    ``Accept: application/vnd.pypi.simple.v1+json``, whose PEP 700 ``versions``
    key is the published version list. The older ``/pypi/<name>/json`` endpoint
    answers the same question and was measured at roughly 1.5x the bytes for
    every package tried. The deciding reason is not size, though: the simple API
    is the *standard index interface*, so "the default index" in this reporter
    means an interface any index implements rather than one vendor's private
    JSON shape.

    Two classes of version are excluded from the answer and recorded rather than
    dropped:

    *Prereleases.* ``26.0rc3`` is not what ``packaging>=24,<27`` resolves to, and
    reporting it as "latest" would manufacture a ``behind`` verdict against a
    release nobody is expected to be on. Prereleases newer than the chosen answer
    are listed in ``prereleases_seen`` — visible, and inert in the verdict. This
    matches what the GitHub adapter already does with prerelease tags.

    *Fully yanked releases.* A release whose every file is yanked has been
    withdrawn by its publisher (PEP 592). Naming it as the latest version would
    point an operator at something the publisher has explicitly retracted.

    Files are attributed to versions by parsing their filenames with
    ``packaging.utils``. Legacy artefacts that no longer parse — ``.egg``,
    bdist_wininst ``.exe``, 450 of them under ``psutil`` alone — are simply not
    attributed, so an unparseable filename can never contribute a yank. The
    failure direction is deliberate: not knowing must not become "withdrawn".
    """

    def __init__(self, cache: ResponseCache, base_url: str = PYPI_SIMPLE_URL) -> None:
        self.cache = cache
        self.base_url = base_url.rstrip("/")

    def lookup(self, package: str, installed: str | None = None) -> UpstreamResult:
        name = canonicalize_name(package)
        # v2: the slim payload gained per-version yank REASONS, which a v1 entry
        # does not carry. Bumping the key retires the old entries by not reading
        # them rather than by deleting them — this package never deletes.
        key = f"pypi:simple:{name}:v2"
        cached = self.cache.get(key)
        if cached is not None:
            return self._from_payload(cached.payload, cache_age=cached.age_seconds, installed=installed)

        request = urllib.request.Request(  # noqa: S310 - fixed https host, canonicalised name only
            f"{self.base_url}/{name}/",
            headers={"Accept": PYPI_SIMPLE_ACCEPT, "User-Agent": "os-organism-bl121-dependency-reporter"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SEC) as resp:  # noqa: S310
                body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                # The index answered and does not carry this project. That is a
                # complete answer to a different question than "we could not
                # reach the index", and the note says which.
                return UpstreamResult(
                    status=STATUS_SOURCE_UNAVAILABLE,
                    error=f"the default index has no project named {name!r} (HTTP 404)",
                    source_note="pypi simple api",
                )
            if exc.code in (403, 429):
                return UpstreamResult(
                    status=STATUS_SOURCE_UNAVAILABLE,
                    error=f"pypi rate limited or forbidden (HTTP {exc.code})",
                    source_note="pypi simple api",
                )
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE, error=f"pypi HTTP {exc.code}", source_note="pypi simple api"
            )
        except (urllib.error.URLError, OSError, ValueError) as exc:
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE, error=f"{type(exc).__name__}: {exc}", source_note="pypi simple api"
            )

        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            return UpstreamResult(
                status=STATUS_PARSE_FAILED, error=f"pypi body not JSON: {exc}", source_note="pypi simple api"
            )
        if not isinstance(payload, dict) or "versions" not in payload:
            # PEP 700 added `versions`. An index that answers the negotiated
            # content type without it is not one this adapter can read, and
            # guessing from filenames would be inventing an answer.
            return UpstreamResult(
                status=STATUS_PARSE_FAILED,
                error="pypi simple response carries no 'versions' key (PEP 700)",
                source_note="pypi simple api",
            )

        slim = slim_simple_payload(payload)
        self.cache.put(key, slim)
        return self._from_payload(slim, cache_age=None, installed=installed)

    @staticmethod
    def _from_payload(
        slim: dict[str, Any], cache_age: float | None, installed: str | None = None
    ) -> UpstreamResult:
        latest, upload, ahead_prereleases, considered = choose_latest(slim)
        status_note = slim.get("project_status")
        suffix = "" if status_note in (None, "active") else f"; index reports project status {status_note!r}"
        liveness = liveness_facts(slim, installed)
        if latest is None:
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE,
                error=(
                    f"the index lists {considered} version(s) but none is a usable stable release "
                    f"(all are prereleases or fully yanked)"
                ),
                prereleases_seen=ahead_prereleases,
                source_note=f"pypi simple api{suffix}",
                cache_age_seconds=cache_age,
                liveness=liveness,
            )
        return UpstreamResult(
            latest_version=latest,
            latest_release_date=upload,
            release_channel="stable",
            status=STATUS_OK,
            prereleases_seen=ahead_prereleases,
            source_note=(
                "pypi simple api (PEP 691 JSON; stable only — prereleases and fully yanked "
                f"releases recorded, never compared){suffix}"
            ),
            cache_age_seconds=cache_age,
            liveness=liveness,
        )


# --------------------------------------------------------------------------
# crates.io and the Rust release channel
# --------------------------------------------------------------------------

# Verified against the live services on 2026-11-21 (crates.io/data-access):
# the sparse index "No rate limits are required"; the API allows "A maximum of
# 1 request per second" with a User-Agent that identifies the application, and
# refuses a request without one (HTTP 403). The index is tried first, as the
# policy asks; the API is asked only for what the index does not carry, the
# license of one version.
CRATES_IO_INDEX_URL = "https://index.crates.io"
CRATES_IO_API_URL = "https://crates.io/api/v1"
RUST_DIST_URL = "https://static.rust-lang.org/dist"
# Identifies the application; deliberately no personal contact address.
RUST_USER_AGENT = "os-organism-dependency-reporter/1 (Epoptis dependency observation)"
CRATES_IO_API_INTERVAL_SEC = 1.0

_CRATE_SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.\-]+))?(?:\+[0-9A-Za-z.\-]+)?$")


def crate_version_key(version: str) -> tuple[int, int, int] | None:
    """Core precedence of a SemVer string; build metadata never orders (SemVer §10)."""
    match = _CRATE_SEMVER.match(version.strip())
    return (int(match.group(1)), int(match.group(2)), int(match.group(3))) if match else None


def crate_is_prerelease(version: str) -> bool:
    match = _CRATE_SEMVER.match(version.strip())
    return bool(match and match.group(4))


def sparse_index_path(name: str) -> str:
    """The Cargo sparse-index path of a crate name (1/, 2/, 3/<c>/, then two-and-two)."""
    lowered = name.lower()
    if len(lowered) <= 2:
        return f"{len(lowered)}/{lowered}"
    if len(lowered) == 3:
        return f"3/{lowered[0]}/{lowered}"
    return f"{lowered[:2]}/{lowered[2:4]}/{lowered}"


def choose_crate_latest(versions: list[dict[str, Any]]) -> tuple[str | None, list[str], int]:
    """Newest stable, not-yanked version; prereleases newer than it are only recorded.

    Returns ``(latest, prereleases_ahead, considered)``. A version that does not
    parse as SemVer is not considered at all rather than guessed at.
    """
    stable: list[tuple[tuple[int, int, int], str]] = []
    pre: list[tuple[tuple[int, int, int], str]] = []
    for entry in versions:
        number = str(entry.get("vers") or "")
        key = crate_version_key(number)
        if key is None:
            continue
        if crate_is_prerelease(number):
            pre.append((key, number))
        elif not entry.get("yanked"):
            stable.append((key, number))
    if not stable:
        return None, [v for _, v in sorted(pre)], len(versions)
    best_key, best = max(stable)
    ahead = [v for k, v in sorted(pre) if k >= best_key]
    return best, ahead, len(versions)


def _http_get(url: str, accept: str | None = None) -> tuple[str | None, str | None, int | None]:
    """GET with the Rust user agent. Returns (body, error, http status)."""
    headers = {"User-Agent": RUST_USER_AGENT}
    if accept:
        headers["Accept"] = accept
    request = urllib.request.Request(url, headers=headers, method="GET")  # noqa: S310 - fixed https hosts
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SEC) as resp:  # noqa: S310
            return resp.read().decode("utf-8", errors="replace"), None, resp.status
    except urllib.error.HTTPError as exc:
        return None, f"HTTP {exc.code}", exc.code
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return None, f"{type(exc).__name__}: {exc}", None


class CratesIoAdapter:
    """Latest stable version of a crate, and ``license``/``yanked`` of the installed one.

    The version list and every version's ``yanked`` flag come from the sparse
    index (no rate limit). Only the license, which the index does not carry,
    comes from ``/api/v1/crates/<name>/<version>``, paced to at most one API
    request per second across the whole run. Both answers are cached in the
    run's ResponseCache (its 24 h minimum TTL), so a repeated run asks nothing.
    """

    _last_api_call = 0.0

    def __init__(
        self,
        cache: ResponseCache,
        index_url: str = CRATES_IO_INDEX_URL,
        api_url: str = CRATES_IO_API_URL,
        fetch: Callable[[str], tuple[str | None, str | None, int | None]] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.cache = cache
        self.index_url = index_url.rstrip("/")
        self.api_url = api_url.rstrip("/")
        self.fetch = fetch or (lambda url: _http_get(url, "application/json"))
        self.sleep = sleep
        self.clock = clock

    def index_versions(self, name: str) -> tuple[list[dict[str, Any]] | None, str | None, float | None]:
        key = f"crates-io:index:{name.lower()}:v1"
        cached = self.cache.get(key)
        if cached is not None:
            return cached.payload, None, cached.age_seconds
        body, error, code = self.fetch(f"{self.index_url}/{sparse_index_path(name)}")
        if body is None:
            if code == 404:
                return None, f"crates.io index has no crate named {name!r} (HTTP 404)", None
            return None, f"crates.io index unreachable: {error}", None
        versions: list[dict[str, Any]] = []
        for line in body.splitlines():
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                return None, "crates.io index line is not JSON", None
            if isinstance(entry, dict):
                versions.append({"vers": entry.get("vers"), "yanked": bool(entry.get("yanked"))})
        self.cache.put(key, versions)
        return versions, None, None

    def version_license(self, name: str, version: str) -> tuple[str | None, str | None]:
        """License expression of one published version, or (None, reason)."""
        key = f"crates-io:api:version:{name.lower()}:{version}:v1"
        cached = self.cache.get(key)
        if cached is not None:
            return cached.payload.get("license"), None
        wait = CRATES_IO_API_INTERVAL_SEC - (self.clock() - CratesIoAdapter._last_api_call)
        if wait > 0:
            self.sleep(wait)
        CratesIoAdapter._last_api_call = self.clock()
        quoted = urllib.parse.quote(version, safe="")
        body, error, _code = self.fetch(f"{self.api_url}/crates/{name}/{quoted}")
        if body is None:
            return None, f"crates.io API: {error}"
        try:
            record = json.loads(body).get("version") or {}
        except (json.JSONDecodeError, AttributeError):
            return None, "crates.io API body is not the expected JSON"
        license_ = record.get("license")
        self.cache.put(key, {"license": license_})
        return license_, None

    def lookup(self, name: str, installed: str | None) -> UpstreamResult:
        versions, error, cache_age = self.index_versions(name)
        if versions is None:
            return UpstreamResult(status=STATUS_SOURCE_UNAVAILABLE, error=error, source_note="crates.io sparse index")
        latest, ahead, considered = choose_crate_latest(versions)
        facts = self.installed_facts(name, installed, versions)
        if latest is None:
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE,
                error=f"the index lists {considered} version(s) but none is a stable, unyanked release",
                prereleases_seen=ahead,
                source_note="crates.io sparse index",
                cache_age_seconds=cache_age,
                crate_facts=facts,
            )
        return UpstreamResult(
            latest_version=latest,
            release_channel="stable",
            status=STATUS_OK,
            prereleases_seen=ahead,
            source_note="crates.io sparse index (stable only; prereleases and yanked versions never compared)",
            cache_age_seconds=cache_age,
            crate_facts=facts,
        )

    def installed_facts(
        self, name: str, installed: str | None, versions: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        """``license`` and ``yanked`` of the installed version; each says why when unknown."""
        if not installed:
            return None
        matches = [v for v in versions if v.get("vers") == installed]
        yanked = matches[0]["yanked"] if matches else None
        license_, license_error = self.version_license(name, installed) if matches else (None, None)
        reasons = []
        if not matches:
            reasons.append(f"version {installed} is not in the crates.io index")
        if license_error:
            reasons.append(license_error)
        return {
            "version": installed,
            "license": license_,
            "yanked": yanked,
            "reason": "; ".join(reasons) or None,
        }


class RustDistAdapter:
    """Latest stable Rust from the release channel manifest ``channel-rust-stable.toml``.

    That manifest is what rustup itself reads to install ``stable``; its
    ``[pkg.rust] version`` is ``"<semver> (<hash> <date>)"``. Only the version
    and the manifest ``date`` are cached.
    """

    def __init__(
        self,
        cache: ResponseCache,
        dist_url: str = RUST_DIST_URL,
        fetch: Callable[[str], tuple[str | None, str | None, int | None]] | None = None,
    ) -> None:
        self.cache = cache
        self.dist_url = dist_url.rstrip("/")
        self.fetch = fetch or (lambda url: _http_get(url))

    def lookup(self, channel: str) -> UpstreamResult:
        if channel != "stable":
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE, error=f"rust-dist channel {channel!r} is not read", source_note="rust-dist"
            )
        key = "rust-dist:channel:stable:v1"
        cached = self.cache.get(key)
        if cached is not None:
            return self._from_payload(cached.payload, cached.age_seconds)
        body, error, _code = self.fetch(f"{self.dist_url}/channel-rust-stable.toml")
        if body is None:
            return UpstreamResult(status=STATUS_SOURCE_UNAVAILABLE, error=f"rust-dist: {error}", source_note="rust-dist")
        try:
            manifest = tomllib.loads(body)
            raw = str(manifest["pkg"]["rust"]["version"])
        except (tomllib.TOMLDecodeError, KeyError, TypeError) as exc:
            return UpstreamResult(
                status=STATUS_PARSE_FAILED, error=f"channel manifest unreadable: {exc}", source_note="rust-dist"
            )
        slim = {"version": raw.split(" ", 1)[0], "date": manifest.get("date")}
        self.cache.put(key, slim)
        return self._from_payload(slim, None)

    @staticmethod
    def _from_payload(slim: dict[str, Any], cache_age: float | None) -> UpstreamResult:
        return UpstreamResult(
            latest_version=slim.get("version"),
            latest_release_date=slim.get("date"),
            release_channel="stable",
            status=STATUS_OK if slim.get("version") else STATUS_PARSE_FAILED,
            error=None if slim.get("version") else "channel manifest has no rust version",
            source_note="static.rust-lang.org channel-rust-stable.toml [pkg.rust] version",
            cache_age_seconds=cache_age,
        )


def slim_simple_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Reduce a simple-API response to the few facts a verdict needs.

    The response is mostly a file index — 4.3 MB for ``ruff`` — and almost none
    of it answers "what is the newest usable release". What is kept is the
    version list, the versions whose every file is yanked, and an upload time per
    version. The *inputs* are cached rather than a computed answer, so changing
    how the answer is chosen does not require every cache entry to expire first.
    """
    from packaging.utils import (
        InvalidSdistFilename,
        InvalidWheelFilename,
        parse_sdist_filename,
        parse_wheel_filename,
    )

    yanked_flags: dict[str, list[bool]] = {}
    yank_reasons: dict[str, str] = {}
    upload_times: dict[str, str] = {}
    for entry in payload.get("files") or []:
        if not isinstance(entry, dict):
            continue
        filename = str(entry.get("filename") or "")
        try:
            if filename.endswith(".whl"):
                version = str(parse_wheel_filename(filename)[1])
            else:
                version = str(parse_sdist_filename(filename)[1])
        except (InvalidWheelFilename, InvalidSdistFilename, InvalidVersion, ValueError):
            # Unattributable legacy artefact. It contributes nothing — in
            # particular it never contributes a yank.
            continue
        yanked = entry.get("yanked")
        yanked_flags.setdefault(version, []).append(bool(yanked))
        # PEP 592 allows the yank flag to be `true` or a reason string. The
        # reason is the whole value of a withdrawal signal — "1.4.0 was yanked"
        # says far less than "yanked: fatal regression when combined with
        # pytest-cov" — so it is kept verbatim and never summarised.
        if isinstance(yanked, str) and yanked.strip() and version not in yank_reasons:
            yank_reasons[version] = yanked.strip()
        uploaded = entry.get("upload-time")
        if uploaded and (version not in upload_times or str(uploaded) > upload_times[version]):
            upload_times[version] = str(uploaded)

    return {
        "versions": [str(v) for v in payload.get("versions") or []],
        "yanked": sorted(v for v, flags in yanked_flags.items() if flags and all(flags)),
        "yank_reasons": yank_reasons,
        "upload_times": upload_times,
        "project_status": ((payload.get("project-status") or {}).get("status")),
        "api_version": ((payload.get("meta") or {}).get("api-version")),
    }


# How many recent stable releases `recent_release_dates` carries. Five is enough
# to read a cadence — four releases in a month reads differently from four in
# four years — and few enough that the list stays a fact rather than a changelog.
RECENT_RELEASE_COUNT = 5


def liveness_facts(slim: dict[str, Any], installed: str | None) -> dict[str, Any]:
    """Facts about whether a project is still being published to. No verdict.

    Three facts, and deliberately nothing derived from them: when the newest
    stable release was uploaded, when the last few before it were, and what
    withdrawal markers the index itself states. There is no "stale", no
    "abandoned", no age in days and no score, because every one of those would be
    this reporter deciding something it was built not to decide. A reader who
    sees four releases in the last month and a reader who sees four in the last
    four years are both looking at the same three fields; the conclusion is
    theirs.

    ``deprecation_signals`` carries only what the index states, never an
    inference from silence:

    * the PEP 792 project status, when the index reports anything but ``active``;
    * yanked releases (PEP 592) **at or above the installed version**, with the
      publisher's own reason verbatim.

    The yank scope is stated rather than unlimited on purpose. Every mature
    project has old withdrawals — ``inspect-ai`` yanked 0.0.1 for not being a
    valid version of ``inspect`` — and archaeology from before the installed
    version says nothing about whether the project is maintained now or about any
    move the operator could make. A yank at or above what is installed is the one
    that can still reach them.
    """
    upload_times = slim.get("upload_times") or {}
    yanked = {str(v) for v in slim.get("yanked") or []}
    reasons = slim.get("yank_reasons") or {}

    stable: list[tuple[Version, str]] = []
    for raw in slim.get("versions") or []:
        try:
            version = Version(raw)
        except InvalidVersion:
            continue
        if version.is_prerelease or raw in yanked:
            continue
        stable.append((version, raw))
    stable.sort(reverse=True)

    recent = [
        {"version": raw, "released": upload_times[raw]}
        for _version, raw in stable[:RECENT_RELEASE_COUNT]
        if raw in upload_times
    ]

    signals: list[dict[str, Any]] = []
    status = slim.get("project_status")
    if status and status != "active":
        signals.append(
            {
                "kind": "project-status",
                "detail": f"the index reports this project's status as {status!r} (PEP 792)",
            }
        )

    floor = None
    if installed:
        try:
            floor = Version(installed)
        except InvalidVersion:
            floor = None
    for raw in sorted(yanked, key=_sort_key):
        if floor is not None:
            try:
                if Version(raw) < floor:
                    continue
            except InvalidVersion:
                continue
        signals.append(
            {
                "kind": "yanked-release",
                "version": raw,
                "detail": reasons.get(raw) or "withdrawn by the publisher; the index states no reason",
            }
        )

    return {
        # Null rather than an empty string when the index carried no upload time
        # for the newest release: an absent date must never read as a date.
        "latest_release_date": upload_times.get(stable[0][1]) if stable else None,
        # Null rather than [] when nothing could be dated. An empty list would
        # read as "this project has published no releases", which is a claim, and
        # a false one.
        "recent_release_dates": recent or None,
        "deprecation_signals": signals,
    }


def _sort_key(raw: str) -> tuple[int, Version | str]:
    try:
        return (0, Version(raw))
    except InvalidVersion:
        return (1, raw)


def choose_latest(slim: dict[str, Any]) -> tuple[str | None, str | None, list[str], int]:
    """Newest stable, unyanked release. Returns (version, uploaded, prereleases_ahead, considered)."""
    yanked = {str(v) for v in slim.get("yanked") or []}
    parsed: list[tuple[Version, str]] = []
    prereleases: list[tuple[Version, str]] = []
    considered = 0
    for raw in slim.get("versions") or []:
        considered += 1
        try:
            version = Version(raw)
        except InvalidVersion:
            continue
        if version.is_prerelease:
            prereleases.append((version, raw))
            continue
        if raw in yanked or str(version) in yanked:
            continue
        parsed.append((version, raw))

    if not parsed:
        return None, None, [raw for _, raw in sorted(prereleases)], considered

    best_version, best_raw = max(parsed, key=lambda item: item[0])
    # Only prereleases NEWER than the answer are worth surfacing: they are the
    # ones a reader might otherwise think were being ignored. Older ones are
    # simply history.
    ahead = [raw for version, raw in sorted(prereleases) if version > best_version]
    uploaded = (slim.get("upload_times") or {}).get(best_raw)
    return best_raw, uploaded, ahead, considered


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
                status=STATUS_SOURCE_UNAVAILABLE, error=f"project root missing: {world_root}", source_note="uv"
            )
        return UpstreamResult(
            latest_version=None,
            release_channel="n/a",
            status=STATUS_OK,
            error=None,
            source_note=(
                "uv project: no upstream release channel exists for a locked project (by design). "
                "Local state is observed separately — see world_state."
            ),
        )


def cargo_world_upstream() -> UpstreamResult:
    """A Cargo world, like a uv world, has no upstream release channel (by design).

    Status ``ok`` with no version: the scheme is ``none``, so the comparison is
    ``manager-delegated`` via ``manager_ref``, and nothing failed, so ``error``
    stays None. A world directory that is absent is not an upstream failure
    either; ``cargo_state`` states it as not applicable.
    """
    return UpstreamResult(
        latest_version=None,
        release_channel="n/a",
        status=STATUS_OK,
        error=None,
        source_note=(
            "cargo project: no upstream release channel exists for a locked project (by design). "
            "Its declarations are observed separately — see cargo_state."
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
# bundled rows — delivered inside their manager's installation
# --------------------------------------------------------------------------

#: The acquisition kind of a row shipped inside another row's installation
#: (BL-207 AP-1a: npm inside Node.js).
BUNDLED_KIND = "bundled"


def bundled_upstream(row: dict[str, Any]) -> UpstreamResult:
    """A bundled row has no upstream channel: it moves when its parent moves.

    Same status reasoning as :class:`OsAdapter` — no version is obtained, so
    the comparison is ``unknown`` and the status must not be ``ok``, while
    nothing failed and ``error`` stays None. The note names the parent row,
    which is where the version this row will move to is decided. Answered
    before the null-source fallback, which would call the row OS-delivered.
    """
    return UpstreamResult(
        latest_version=None,
        release_channel="n/a",
        status=STATUS_SOURCE_UNAVAILABLE,
        error=None,
        source_note=(
            f"bundled: delivered inside the installation of {row.get('manager_ref')!r} and moves with it; "
            "no independent upstream channel exists to query (by design, not a failure)"
        ),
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
    pypi: PyPIAdapter | None = None
    # Optional like pypi, so an adapter set built without them
    # answers "not installed" instead of reaching the network.
    crates: CratesIoAdapter | None = None
    rust_dist: RustDistAdapter | None = None

    @classmethod
    def build(cls, cache: ResponseCache) -> AdapterSet:
        return cls(
            winget=WingetAdapter(cache),
            github=GitHubAdapter(cache),
            npm=NpmAdapter(cache),
            uv_world=UvWorldAdapter(cache),
            os_layer=OsAdapter(),
            pypi=PyPIAdapter(cache),
            crates=CratesIoAdapter(cache),
            rust_dist=RustDistAdapter(cache),
        )

    def lookup_crate(self, name: str, installed: str | None) -> UpstreamResult:
        """Upstream for one direct crate of a Cargo world; degrades like :meth:`lookup`."""
        if self.crates is None:
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE, error="no crates.io adapter is installed in this adapter set"
            )
        try:
            return self.crates.lookup(name, installed)
        except Exception as exc:  # noqa: BLE001 - degradation is the contract
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE,
                error=f"adapter raised {type(exc).__name__}: {exc}",
                source_note="adapter failure, degraded rather than propagated",
            )

    def lookup_package(self, package: str, installed: str | None = None) -> UpstreamResult:
        """Upstream for one Python distribution, on the same terms as a row.

        A separate entry point from :meth:`lookup` because a package is not a
        manifest row and must never become one — the manifest carries no package
        rows by construction (AP-2), and the expected set is projected from
        ``uv.lock`` at report time rather than stored. This is the upstream half
        of that same arrangement: asked per package, answered per package,
        recorded nowhere but the report.

        The blanket except mirrors :meth:`lookup` and is load-bearing for the
        same reason: degradation has to be structural, so that a future adapter
        cannot reintroduce a hard failure by forgetting a clause.
        """
        if self.pypi is None:
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE,
                error="no PyPI adapter is installed in this adapter set",
                source_note="pypi",
            )
        try:
            return self.pypi.lookup(package, installed)
        except Exception as exc:  # noqa: BLE001 - degradation is the contract
            return UpstreamResult(
                status=STATUS_SOURCE_UNAVAILABLE,
                error=f"adapter raised {type(exc).__name__}: {exc}",
                source_note="adapter failure, degraded rather than propagated",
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
        if row["class"] == CARGO_WORLD_CLASS:
            return cargo_world_upstream()
        if row.get("acquisition_kind") == BUNDLED_KIND:
            return bundled_upstream(row)
        if latest_source is None:
            return self.os_layer.lookup()
        scheme, _, target = str(latest_source).partition(":")
        if scheme == CRATES_IO_SCHEME:
            if self.crates is None:
                return UpstreamResult(
                    status=STATUS_SOURCE_UNAVAILABLE, error="no crates.io adapter is installed in this adapter set"
                )
            return self.crates.lookup(target, installed)
        if scheme == RUST_DIST_SCHEME:
            if self.rust_dist is None:
                return UpstreamResult(
                    status=STATUS_SOURCE_UNAVAILABLE, error="no rust-dist adapter is installed in this adapter set"
                )
            return self.rust_dist.lookup(target)
        if scheme == "winget":
            return self.winget.lookup(target, installed)
        if scheme == "github":
            return self.github.lookup(target)
        if scheme == "npm":
            npm = resolve_tokens(row.get("version_check", {}).get("bin"), roots) or "npm"
            return self.npm.lookup(target, npm)
        return UpstreamResult(
            status=STATUS_SOURCE_UNAVAILABLE, error=f"no adapter for latest_source scheme {scheme!r}"
        )
