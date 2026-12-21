"""Report orchestration and CLI.

Canonical invocation, from anywhere::

    os_organism\\Epoptis\\dependency_reporting\\Invoke-DependencyReport.ps1

**Observation non-interference: running dependency reporting MUST NOT install,
remove, upgrade, synchronize, rewrite locks, or otherwise reconcile the
dependency state it observes.**

That line is held in two places, because there are two ways to break it.

*The startup path.* uv reconciles the project environment **before** the
interpreter exists. On 2026-08-16 a bare ``uv run`` did exactly that against a
drifted pin and deleted roughly 34 of 113 packages from the canonical ``.venv``.
No in-process guard could have stopped it, because no in-process code was
running yet. The launcher therefore removes uv from startup altogether: it
resolves ``<repo-root>\\.venv\\Scripts\\python.exe`` and runs it directly. The
older ``uv run --frozen --no-sync`` form is not the canonical command any more —
it merely made uv's reconciliation withhold itself, which is a weaker guarantee
than not asking uv to start the process at all.

*Every other uv call.* Observation itself shells out to uv to read a world's
lock and its projection. Those argvs are built behind
:func:`.worlds.assert_noninterfering`, which refuses any verb outside a
read-only allowlist, any flag that could upgrade, refresh or write a file, and
any call that does not carry ``--frozen`` or ``--locked``.

Running the module directly with the canonical interpreter remains supported and
is what the launcher does; the launcher exists so the resolution of "canonical
interpreter" is not left to whoever is typing.

The run succeeds when the manifest loads and every row is observed, whatever
the network did. Offline is not an error condition for a dependency report; it
is a normal Tuesday, and the honest output is ``unknown`` — carrying an
``observation_status`` that says why — rather than a failed run that tells the
operator nothing at all.

Two conditions are fatal, and both mean the output would be untrustworthy
rather than merely incomplete: a manifest that fails its load contract, and an
observation that breaks the status invariant.

**The reporter never deletes.** There is no cleanup path, no retention rule and
no startup purge anywhere in this package, and the timestamped report series it
used to write is simply no longer produced rather than tidied away — the files
already on disk stay exactly where they are. A tool whose entire claim is that it
observes without changing anything cannot begin its run by removing files, and
the day it does, every prior guarantee in this package becomes a matter of
trusting that the removal was the harmless kind.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import CACHE_DIRNAME, MANIFEST_FILENAME, REPORTS_DIRNAME
from .adapters import (
    OBSERVATION_STATUSES,
    STATUS_MANAGER_FAILED,
    STATUS_OK,
    AdapterSet,
    manager_subtree,
)
from .cache import ResponseCache
from .capabilities import REGISTRY as CAPABILITY_REGISTRY
from .capabilities import observe_capability
from .capabilities import scan_evidence as scan_capability_evidence
from .constraints import ANCHOR_FAILED, ANCHOR_VERIFIED
from .constraints import verify_all as verify_anchors
from .consumers import scan as scan_consumers
from .declarations import (
    PEP440,
    capped_declarations,
    liveness_is_undated,
    oldest_release,
)
from .declarations import summarise as summarise_declarations
from .manifest import Manifest, ManifestError, load_manifest
from .observe import observe_row
from .probes import (
    ENVELOPE_REMOVED_PREFIXES,
    ENVELOPE_REMOVED_VARIABLES,
    INSTANCE_ROOT_TOKEN,
    PACKAGE_ROOT_TOKEN,
    TOOLS_ROOT_TOKEN,
    child_envelope,
    default_roots,
    observed_envelope,
)
from .render import render_markdown
from .runtimes import observe_governed_runtimes, observe_host_inventory
from .worlds import RELEASE_MANIFEST_NAME, UvWorldObserver, observed_package

MODULE_DIR = Path(__file__).resolve().parent

# Output defaults are module-local (`.upstream_cache/`, `reports/`, both
# gitignored): Epoptis observes the checkout it runs from and imports neither
# persistence nor config (BL-162 PL ruling b). A productive invocation passes
# `--cache-dir` / `--reports-dir` explicitly (Invoke-DependencyReport.ps1
# `-CacheDir` / `-ReportsDir`), production: `<productive state root>\epoptis`.
# Neither directory may lie inside a release root — default or explicit, the
# CLI refuses before anything is written (exit 4): a sealed release is
# observed, never written into.
EXIT_OUTPUT_INSIDE_RELEASE = 4

# Files an instance root holds (tools/release/README.md layout). Presence only:
# their values are runtime configuration and belong to config, not to Epoptis.
INSTANCE_FILES = ("runtime.local.json", "client_topology.local.json")

# Surfaces this report deliberately does not cover, with the ruling that
# excluded them. Recorded in every report so a reader never has to guess
# whether an absence is a gap or a decision.
#
# Two entries carry declaration counts and are written as `{...}` templates
# filled per run by `_coverage_prose`. They used to be literals, and they drifted
# the moment a declaration was added (BL-132 AP-5 took the root world from 16 to
# 17), leaving a generated document that contradicted its own tables. Counts
# belong to the worlds the run just observed, not to prose written months ago.
DEFERRED = (
    "R1 — LLM runtimes and models (Ollama, HuggingFace CLI, vLLM/TRT-LLM): out of scope by operator ruling.",
    "R2 — Spark device state (targets/dgx_spark scripts and specs, on-target activate.sh): out of scope by operator ruling.",
    "External-client configuration under %USERPROFILE% and %APPDATA% (Claude Desktop, Codex): not readable from the "
    "engineering root; last captured by the BL-121 AP-1 operator checklist and NOT refreshed by this run — treat that "
    "data as of its own capture date, not this report's.",
    "Upstream versions for TRANSITIVE packages in either uv project: not observed, and deliberately not reported as "
    "unknown either. A transitive package is chosen by the resolver to satisfy a direct declaration and pinned by "
    "uv.lock; nobody can upgrade it on its own, so a behind/ahead verdict on it would be unactionable, and 100+ such "
    "rows would bury the {actionable} that are actionable. Their presence and installed version ARE observed — see world_state.",
    "Whether anything ought to be adopted, and any judgement about maintenance — stale, abandoned, replace, a score, "
    "or how long a gap has stood: not computed anywhere. The report states installed, latest observed, and the date "
    "that release was published. What follows from those is the reader's call.",
    "Any comparison of this run against an earlier one: impossible by construction. The reporter is stateless and "
    "keeps exactly two artifacts, latest.json and latest.md, each replaced whole. The timestamped report series was "
    "removed in AP-4d-ADD because nothing ever read it; files already on disk from it are left untouched.",
    "Environment state remains a local observation: the uv calls that read an environment still carry --offline and the AP-4c verb "
    "allowlist is unchanged. The upstream axis reaches the index over HTTP through the adapter layer, never through uv.",
    "Runtime-bundled capabilities with no positive consumer evidence: not enumerated at all, and deliberately not "
    "listed as absent either. This report carries no negative capability inventory — a capability missing from "
    "runtime_context is one the evidence scan did not prove is used, never one proven unused.",
    "Upstream for runtime-bundled capabilities: not observed. A bundled capability has no acquisition channel of "
    "its own — it moves when its runtime moves — so a behind/ahead verdict against a published SQLite release "
    "would name an upgrade nobody in this system can perform.",
    "Any judgement that a governed interpreter or a bundled capability ought to move: not computed. Conformity "
    "states whether the runtime satisfies the floor the code already refuses to run below, and stops there.",
    "Host inventory as runtime truth: nothing is derived from it. No capability version, no floor comparison and "
    "no environment verdict reads the host interpreter, which on this machine reports the same Python version as the "
    "governed runtimes while bundling a different SQLite.",
    "For Cargo projects: lock currency, the target-selected graph, transitive crates and build state are not "
    "observed — they need Cargo's own resolver. The seed's crates are not compared with upstream at all.",
)

COVERED = (
    "All manifest rows: resolved location, installed version via typed version_check, declared constraints joined live.",
    "Upstream: winget (one enumeration), GitHub Releases (stable only), npm dist-tags asked of the row's own "
    "verified npm. A bundled row (npm inside Node.js) has no channel of its own: it names its parent row instead.",
    "Host tools: Node.js and its bundled npm, read at the setup-managed %PROGRAMFILES%/nodejs installation, never "
    "through a PATH shim; the chain winget -> node -> npm -> git-mcp-server follows manager_ref.",
    "Upstream for DIRECT declarations of every uv project ({per_world}): the PEP 691 simple API of the "
    "default index, stable releases only, fully yanked releases and prereleases recorded and never compared. "
    "Compared under version_scheme pep440, whose caps are declared in the manifest like every other scheme.",
    "upstream_liveness per direct declaration: the upload date of the newest stable release, the dates of the five "
    "most recent, and the withdrawal markers the index itself states (PEP 792 project status, PEP 592 yanks at or "
    "above the installed version, with the publisher's own reason). Dates come from PEP 700 upload-time on the same "
    "PEP 691 response — no second endpoint, no second cache.",
    "Declaration-capped rows: where a row is behind upstream and its own declared specifier excludes the latest "
    "published version, both views say so. Derived at render time from the declared specifier and the latest "
    "observed version; no verdict field was added to the record.",
    "uv projects, three independent local checks each: lock currency (uv export --locked), environment population "
    "against a uv-native projection of the frozen lock (uv tree --frozen --format json, markers resolved for the "
    "environment's own interpreter and the dependency groups its evidenced origin was synced with: default groups for a "
    "checkout with .git, --no-dev for a release whose manifest-v1 release.json names the observed uv.lock, no "
    "projection at all when nothing or something contradictory evidences the origin), and interpreter conformity "
    "(.python-version against the interpreter that actually runs the environment, with pyvenv.cfg as "
    "corroboration).",
    "Integrity: governed expected_sha digests for vendor-binary rows.",
    "Consumer edges: repository-wide grep over scripts, configs and Python, excluding documentation, caches and "
    "vendored trees.",
    "Governed runtimes, one per uv project: the interpreter that project's own environment runs, asked directly, "
    "carrying its declarations as key-addressed provenance — .python-version as a whole file, "
    "[project] requires-python and [tool.uv] required-version as TOML key paths. No line-number anchor and no "
    "version literal originates in this reporter; every value was read from the file on this run.",
    "Embedded runtime capabilities, gated on positive repository evidence: SQLite through "
    "sqlite3.sqlite_version, read INSIDE each governed interpreter and compared against the floor the consuming "
    "code itself declares. The floor is extracted from that code, so it moves when the code moves.",
    "Host interpreter rows, restated as bootstrap inventory and verified rather than labelled: each one's probe "
    "binary is resolved and compared against every governed interpreter, and a row that turned out to be one "
    "would be reported as a contradiction.",
    "Rust: the toolchain's rustc read inside its toolchain directory, never through the rustup "
    "proxy; the six governed cargo tools by their own --version; both anchored on tools/rust/tool-pins.toml. "
    "Each Cargo project's three declaration files read into cargo_state (toolchain request, direct dependencies, "
    "locked packages, file digests); for the seed, which locked crates.io packages have a .crate in the user "
    "registry cache, by file existence.",
    "Rust upstream: latest stable Rust from static.rust-lang.org channel-rust-stable.toml; for the "
    "cargo tools and the Observer's direct crates, the latest stable unyanked version from the crates.io sparse "
    "index (prereleases and yanked versions recorded, never compared), and license and yanked of the installed or "
    "locked version (license from the crates.io API, at most one request per second). License and yanked are "
    "value-neutral facts. The seed is never compared with upstream.",
)


_WORLD_PROSE_LABEL = {
    "uv-world-root": "root",
    "uv-world-device-agents": "device-agent",
    "uv-world-assessment": "assessment",
}


def _coverage_prose(
    template: tuple[str, ...], observations: list[dict[str, Any]]
) -> list[str]:
    """Fill the coverage templates from the worlds this run actually observed.

    A world contributes only if it produced direct declarations; one that could
    not be read states that through its own observation_status and must not
    silently lower a count here. Unknown world ids fall back to their id, so a
    third world added later appears rather than disappearing.
    """
    per_world = {
        o["id"]: len(o["direct_declarations"])
        for o in observations
        if o["direct_declarations"] is not None
    }
    values = {
        "actionable": sum(per_world.values()),
        "per_world": ", ".join(
            f"{count} {_WORLD_PROSE_LABEL.get(world_id, world_id)}"
            for world_id, count in sorted(per_world.items())
        ),
    }
    return [item.format(**values) for item in template]


class ObservationInvariantError(Exception):
    """A row's status contradicts its own comparison.

    Fatal, and deliberately not degraded. Every other failure in this package
    means the report is incomplete, which is survivable and stated. This one
    means the report is *misleading* — an unexplained blank that reads like a
    completed observation — and there is no honest way to publish it.
    """


def _enforce_status_invariant(observations: list[dict[str, Any]]) -> None:
    """Every ``unknown`` comparison must name a reason. No exceptions.

    Applied to rows and, since AP-4d, to every direct-declaration observation
    under them. A package observation is an observation: it carries the same two
    fields, it can go unknown for the same reasons, and an unexplained blank
    would read exactly as misleading in a table of sixteen packages as in a table
    of twelve rows.
    """
    for obs in observations:
        _enforce_one(obs["id"], obs)
        for declaration in obs.get("direct_declarations") or []:
            _enforce_one(f"{obs['id']} → {declaration['name']}", declaration)


def _enforce_one(label: str, observation: dict[str, Any]) -> None:
    status = observation["observation_status"]
    if status not in OBSERVATION_STATUSES:
        raise ObservationInvariantError(
            f"{label}: observation_status {status!r} is outside the declared vocabulary "
            f"{list(OBSERVATION_STATUSES)}"
        )
    if observation["comparison_upstream"] == "unknown" and status == STATUS_OK:
        raise ObservationInvariantError(
            f"{label}: comparison_upstream is 'unknown' while observation_status is 'ok' — "
            "an unknown comparison must state why it is unknown"
        )


def repo_root_from(module_dir: Path) -> Path:
    """``os_organism/Epoptis/dependency_reporting`` → repository root."""
    return module_dir.parent.parent.parent


def release_root_containing(path: Path) -> Path | None:
    """The nearest directory at or above ``path`` that carries ``release.json``.

    ``path`` need not exist yet — an output directory is checked before it is
    created — so the walk is lexical over the resolved path.
    """
    resolved = Path(path).resolve()
    for candidate in (resolved, *resolved.parents):
        if (candidate / RELEASE_MANIFEST_NAME).is_file():
            return candidate
    return None


def _root_entry(path: Path | None, source: str) -> dict[str, Any]:
    return {
        "path": str(path) if path is not None else None,
        "source": source,
        "exists": bool(path is not None and Path(path).is_dir()),
    }


def observed_roots(
    root: Path, repo_root_given: bool, tools_root: Path | None, instance_root: Path | None
) -> dict[str, dict[str, Any]]:
    """Every root this run resolved a token against, and where it came from.

    The instance root is reported by file presence only; its contents are
    runtime configuration, which Epoptis observes nothing of (P7).
    """
    instance = _root_entry(instance_root, "--instance-root" if instance_root is not None else "not given")
    instance["files"] = {
        name: bool(instance_root is not None and (Path(instance_root) / name).is_file())
        for name in INSTANCE_FILES
    }
    package = observed_package(root)
    if package is None:
        package_entry = _root_entry(None, f"no validated layout: {RELEASE_MANIFEST_NAME} is not accepted")
    else:
        source = f"{RELEASE_MANIFEST_NAME} layout" if (Path(root) / RELEASE_MANIFEST_NAME).exists() else (
            "no release manifest: a checkout of this code")
        package_entry = _root_entry(Path(root) / package, source)
    return {
        "%OS_ORGANISM_OS_ROOT%": _root_entry(root, "--repo-root" if repo_root_given else "module location"),
        PACKAGE_ROOT_TOKEN: package_entry,
        TOOLS_ROOT_TOKEN: _root_entry(tools_root, "--tools-root" if tools_root is not None else "not given"),
        INSTANCE_ROOT_TOKEN: instance,
    }


def generate_report(
    manifest_path: Path | None = None,
    repo_root: Path | None = None,
    adapters: AdapterSet | None = None,
    cache_dir: Path | None = None,
    world_observer: Any = None,
    tools_root: Path | None = None,
    instance_root: Path | None = None,
) -> dict[str, Any]:
    """Build the report structure. Pure of I/O side effects except adapter reads.

    ``world_observer`` is injectable so the offline suite can run without
    spawning uv at all; :class:`.worlds.NullWorldObserver` declines loudly rather
    than quietly, so a test that forgets to install the real one cannot pass by
    mistaking silence for conformance. The default observer classifies each
    world's origin against ``repo_root`` — the observation target, never the
    executing code.

    Every child the run starts against an observed environment runs inside the
    envelope bound here to the cache directory (:func:`.probes.child_envelope`),
    so the safety of a run does not depend on which entry point started it.
    """
    cache_path = Path(cache_dir) if cache_dir else MODULE_DIR / CACHE_DIRNAME
    with child_envelope(cache_path):
        return _build_report(
            manifest_path, repo_root, adapters, cache_path, world_observer, tools_root, instance_root
        )


def _build_report(
    manifest_path: Path | None,
    repo_root: Path | None,
    adapters: AdapterSet | None,
    cache_dir: Path | None,
    world_observer: Any,
    tools_root: Path | None,
    instance_root: Path | None,
) -> dict[str, Any]:
    root = Path(repo_root) if repo_root else repo_root_from(MODULE_DIR)
    mpath = Path(manifest_path) if manifest_path else MODULE_DIR / MANIFEST_FILENAME

    manifest: Manifest = load_manifest(mpath)

    # Package observations compare under pep440, and its caps are declared in the
    # manifest like every other scheme's. Resolve them ONCE, here, so a manifest
    # that does not declare the scheme fails as a manifest problem before any
    # observation is taken. Resolving it lazily inside a row meant the same
    # failure arrived from the middle of a run, attributed to whichever world
    # happened to be observed first.
    package_caps = manifest.comparison_caps(PEP440)

    package = observed_package(root)
    roots = default_roots(root, tools_root=tools_root, instance_root=instance_root,
                          package=package)
    cache = ResponseCache(Path(cache_dir) if cache_dir else MODULE_DIR / CACHE_DIRNAME)
    adapters = adapters or AdapterSet.build(cache)
    observer = world_observer if world_observer is not None else UvWorldObserver(origin_root=root)

    consumer_facts = scan_consumers(manifest.rows, root, package)

    # A manager that cannot enumerate poisons its whole subtree. Resolve that
    # first so no child is probed against an upstream we already know is blind.
    cascaded: set[str] = set()
    discovery_errors: list[str] = []
    for row in manifest.rows:
        if row["id"] == "winget" and adapters.winget.enumeration_failed:
            subtree = manager_subtree(manifest.rows, "winget")
            cascaded |= subtree
            discovery_errors.append(
                f"winget could not enumerate ({adapters.winget.enumeration_error}); "
                f"observation_status 'manager-failed' applied to its subtree: {sorted(subtree)}"
            )

    observations = [
        observe_row(
            row, manifest, adapters, roots, root, consumer_facts[row["id"]], cascaded, observer, package_caps
        ).to_dict()
        for row in manifest.rows
    ]
    _enforce_status_invariant(observations)

    # --- runtime context (BL-133 AP-1) ------------------------------------
    #
    # Three additive blocks, and the split between them is the point. The
    # governed runtimes are the interpreters Os actually runs; the host
    # inventory is what is merely installed on the machine; the embedded
    # capabilities are read from the former and never from the latter. On this
    # host both interpreters report the same Python version while bundling
    # different SQLite builds, so a report that had only one "python" row could
    # state a capability version that no governed code would ever see.
    governed_runtimes = observe_governed_runtimes(manifest.rows, roots, root)
    host_inventory = observe_host_inventory(manifest.rows, observations, governed_runtimes, roots)
    capability_evidence = scan_capability_evidence(root, CAPABILITY_REGISTRY, package)
    embedded_capabilities = [
        observe_capability(capability, capability_evidence[capability.capability_id], governed_runtimes)
        for capability in CAPABILITY_REGISTRY
    ]

    conflicting = [
        f"{o['id']}: {c}" for o in observations for c in o["conflicting_sources"]
    ]
    unresolved = [
        f"{o['id']}: declared constraint {c['source']} unresolved ({c['note']})"
        for o in observations
        for c in o["declared_constraints"]
        if not c["resolved"]
    ]
    # A non-ok status is only a discovery *error* when something actually went
    # wrong. Rows with no upstream channel at all carry no error text, and are
    # correctly absent from this list.
    for o in observations:
        if o["observation_status"] != STATUS_OK and o["upstream_error"]:
            discovery_errors.append(f"{o['id']}: {o['observation_status']} — {o['upstream_error']}")

    # A world check that could not be TAKEN is a discovery error, exactly like an
    # upstream lookup that never landed. A world check that was taken and came
    # out `violates` is not — that is the observation working, and it belongs in
    # the world table where it can be read against the other two checks.
    world_checks: dict[str, dict[str, str]] = {}
    world_origins: dict[str, str | None] = {}
    for o in observations:
        state = o["world_state"]
        if not state:
            continue
        world_origins[o["id"]] = (state.get("environment_origin") or {}).get("kind")
        world_checks[o["id"]] = {}
        for key in ("lock_currency", "environment", "interpreter_conformity"):
            check = state[key]
            world_checks[o["id"]][check["check"]] = check["verdict"]
            if check["observation_status"] != STATUS_OK:
                discovery_errors.append(
                    f"{o['id']}: environment check '{check['check']}' could not be taken "
                    f"({check['observation_status']}) — {check['detail']}"
                )

    # A Cargo world whose declaration files are present but could not be read is
    # a discovery error, like a world check that could not be taken. One that is
    # not applicable (its directory predates the observed root) is not: that is
    # a stated fact about the root, carried on the row's cargo_state.
    for o in observations:
        cargo = o["cargo_state"]
        if cargo and cargo["fault"]:
            discovery_errors.append(f"{o['id']}: Cargo project not read — {cargo['reason']}")
        # A direct crate whose upstream could not be asked, exactly like a uv
        # direct declaration. Its license/yanked never enter here (PL ruling).
        for crate in (cargo or {}).get("crates") or []:
            if crate["status"] == "unknown":
                discovery_errors.append(f"{o['id']} → {crate['name']}: upstream not observed — {crate['reason']}")

    # Direct declarations: verdict counts per world, and one discovery error per
    # declaration that could not be asked. A declaration that WAS asked and came
    # back `behind` is not an error — that is the observation working.
    declaration_counts: dict[str, dict[str, int]] = {}
    for o in observations:
        declarations = o["direct_declarations"]
        if declarations is None:
            continue
        declaration_counts[o["id"]] = summarise_declarations(declarations)
        for declaration in declarations:
            if declaration.get("expected_installed") is False:
                # The origin's sync contract leaves this group out: its absence
                # was the expectation, so nothing failed to land.
                continue
            if declaration["observation_status"] != STATUS_OK:
                discovery_errors.append(
                    f"{o['id']} → {declaration['name']}: upstream not observed "
                    f"({declaration['observation_status']}) — "
                    f"{declaration['upstream_error'] or declaration['upstream_note'] or 'no reason recorded'}"
                )
            elif liveness_is_undated(declaration["upstream_liveness"]):
                # The version axis answered; only the dates did not. That is a
                # partial degradation and it says so, rather than silently
                # shipping a liveness block full of nulls.
                discovery_errors.append(
                    f"{o['id']} → {declaration['name']}: upstream_liveness dates unknown — "
                    "the index attributed no upload time to any version of this project"
                )

    # A governed runtime that could not be asked, and a capability a runtime could
    # not answer for, are discovery errors for the same reason a failed upstream
    # lookup is: the observation was attempted and did not land. A capability that
    # was never probed because nothing consumes it is NOT an error — the evidence
    # gate declining to probe is the mechanism working, and it is recorded on the
    # capability entry itself.
    for runtime in governed_runtimes:
        if runtime["observation_status"] != STATUS_OK:
            discovery_errors.append(
                f"governed runtime '{runtime['world_id']}': not observed "
                f"({runtime['observation_status']}) — {runtime['observation_error']}"
            )
    for capability in embedded_capabilities:
        for reading in capability["runtime_observations"]:
            if reading["observation_status"] != STATUS_OK:
                discovery_errors.append(
                    f"capability '{capability['capability_id']}' in runtime '{reading['world_id']}': "
                    f"not read ({reading['observation_status']}) — {reading['error']}"
                )
    for entry in host_inventory:
        conflicting.extend(f"{entry['row_id']}: {c}" for c in entry["conflicting_sources"])

    # Per capability, per world, the conformity verdict — the same compact shape
    # `world_checks` uses, so a consumer reading the run block gets every verdict
    # without walking the detail structures.
    capability_conformity = {
        capability["capability_id"]: {
            reading["world_id"]: reading["contract_conformity"]
            for reading in capability["runtime_observations"]
        }
        for capability in embedded_capabilities
    }

    status_counts: dict[str, int] = {s: 0 for s in OBSERVATION_STATUSES}
    for o in observations:
        status_counts[o["observation_status"]] += 1
    manager_failed_ids = sorted(o["id"] for o in observations if o["observation_status"] == STATUS_MANAGER_FAILED)

    return {
        "run": {
            "bl": "BL-121",
            "ap": "AP-4c",
            "generated_at": datetime.now(UTC).isoformat(),
            "manifest_path": mpath.relative_to(root).as_posix() if mpath.is_relative_to(root) else str(mpath),
            "repo_root_token": "%OS_ORGANISM_OS_ROOT%",
            # Additive: the roots behind every token, and per
            # world the evidenced origin that selected its projection.
            "observed_roots": observed_roots(root, repo_root is not None, tools_root, instance_root),
            "world_origins": world_origins,
            # Additive: where every observed-environment child ran.
            "child_envelope": {
                "cwd": str(observed_envelope().cwd),
                "uv_cache_dir": str(observed_envelope().uv_cache),
                "set": {"PYTHONDONTWRITEBYTECODE": "1"},
                "removed": [*ENVELOPE_REMOVED_VARIABLES, *(f"{p}*" for p in ENVELOPE_REMOVED_PREFIXES)],
            },
            "host": platform.node(),
            "python": platform.python_version(),
            "status": "SUCCESS",
            "row_count": len(observations),
            "observation_status_counts": status_counts,
            "manager_failed_rows": manager_failed_ids,
            "world_checks": world_checks,
            "direct_declaration_counts": declaration_counts,
            "governed_runtimes": [r["world_id"] for r in governed_runtimes],
            "embedded_capability_conformity": capability_conformity,
            "watchlist_count": len(manifest.watchlist),
        },
        "observations": observations,
        # Additive since BL-133 AP-1. Nothing above changed shape: `observations`
        # still holds exactly the manifest's rows, and every key a previous
        # consumer read is still where it was.
        "runtime_context": {
            "governed_runtimes": governed_runtimes,
            "host_inventory": host_inventory,
            "embedded_capabilities": embedded_capabilities,
        },
        # Additive since BL-133 AP-4.6. A verbatim projection of the manifest's
        # declared watch conditions — no evaluation, no join against the
        # observations above, no verdict. The reporter carries the question
        # forward; answering it is a decision, and P1 puts decisions elsewhere.
        "watchlist": [dict(entry) for entry in manifest.watchlist],
        "coverage": {
            "covered_surfaces": _coverage_prose(COVERED, observations),
            "explicitly_deferred": _coverage_prose(DEFERRED, observations),
            "unresolved_discoveries": unresolved,
            "discovery_errors": discovery_errors,
            "conflicting_sources": conflicting,
        },
    }


def _replace_atomically(path: Path, text: str) -> Path:
    """Write ``text`` to ``path`` so no reader can ever see it half-written.

    Same directory, then rename. The temp file must be a sibling because
    ``os.replace`` is only atomic within one filesystem, and it must carry both
    the target name and the pid: ``Path.with_suffix('.tmp')`` maps *both*
    ``latest.json`` and ``latest.md`` onto ``latest.tmp``, so two writes in one
    run would have raced each other through a single scratch file.

    **Nothing is unlinked, here or anywhere in this package.** ``os.replace``
    renames over the destination; it is not a delete, and a failed write leaves
    its ``.tmp`` behind rather than being cleaned up. That litter is deliberate:
    it is visible evidence of a run that did not finish, it cannot be mistaken
    for a view because it does not carry a view's name, and removing it would
    mean this reporter deletes files — which is the one thing this AP series
    exists to guarantee it never does.
    """
    scratch = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    scratch.write_text(text, encoding="utf-8")
    os.replace(scratch, path)
    return path


def write_report(report: dict[str, Any], reports_dir: Path) -> dict[str, Path]:
    """Replace the two views. Exactly two artifacts, and no third.

    The timestamped ``report_YYYYMMDD_HHMMSS.json`` is gone. Nothing ever read
    it: this reporter is stateless and never compares a run against an earlier
    one, so the series was an append-only pile that grew forever and answered no
    question. Any such files already on disk are left exactly where they are —
    removing them would be a deletion, and this package does not delete.
    """
    reports_dir.mkdir(parents=True, exist_ok=True)
    latest_json = _replace_atomically(
        reports_dir / "latest.json", json.dumps(report, indent=2, ensure_ascii=False)
    )
    latest_md = _replace_atomically(reports_dir / "latest.md", render_markdown(report))
    return {"latest_json": latest_json, "latest_md": latest_md}


def _verify_anchors(manifest_path: Path | None, repo_root: Path | None) -> int:
    """Anchor verification as its own answer, separate from a report run.

    It writes nothing and observes nothing: the question is whether the manifest's
    citations still hold, and that is answerable from files alone. Keeping it out
    of the report run means it can be asked cheaply — in a gate, or by hand before
    an edit — without a network round trip or a single subprocess.

    ``unanchored`` is not a failure. Those entries name a whole-file property or a
    source outside this repository, and reporting them as broken would train a
    reader to skim past the one line that matters.
    """
    root = Path(repo_root) if repo_root else repo_root_from(MODULE_DIR)
    mpath = Path(manifest_path) if manifest_path else MODULE_DIR / MANIFEST_FILENAME
    try:
        manifest = load_manifest(mpath)
    except ManifestError as exc:
        print(f"MANIFEST REJECTED: {exc}", file=sys.stderr)
        return 2

    package = observed_package(root)
    verdicts = verify_anchors(manifest.rows, root, None if package is None else root / package)
    width = max((len(v["source"]) for v in verdicts), default=10)
    for verdict in verdicts:
        anchor = verdict["anchor"] if verdict["anchor"] is not None else "—"
        print(f"{verdict['status']:<10} {verdict['row']:<24} {verdict['source']:<{width}}  {anchor}")
        if verdict["status"] != ANCHOR_VERIFIED:
            print(f"{'':<10} {'':<24} {verdict['detail']}")

    counts = Counter(v["status"] for v in verdicts)
    print(f"\nanchors       : {len(verdicts)} — " + ", ".join(f"{k}={counts[k]}" for k in sorted(counts)))
    failed = counts[ANCHOR_FAILED]
    print(f"result        : {'FAIL' if failed else 'PASS'}")
    return 1 if failed else 0


def _inventory(args: argparse.Namespace) -> int:
    """``--inventory``: the offline snapshot as exactly one JSON object on stdout."""
    from .inventory import InventoryInvariantError, collect_inventory

    # The only directory the view touches is the neutral child cwd its probes
    # run in; a release is observed, never written into.
    envelope = observed_envelope()
    release = release_root_containing(envelope.cwd)
    if release is not None:
        print(
            f"OUTPUT INSIDE A RELEASE: the child envelope {envelope.cwd} lies inside release root {release}. "
            "Nothing was written.",
            file=sys.stderr,
        )
        return EXIT_OUTPUT_INSIDE_RELEASE
    try:
        snapshot, code = collect_inventory(
            manifest_path=Path(args.manifest) if args.manifest else None,
            repo_root=Path(args.repo_root) if args.repo_root else None,
            tools_root=Path(args.tools_root) if args.tools_root else None,
            instance_root=Path(args.instance_root) if args.instance_root else None,
            evidence_files=tuple(Path(f) for f in args.evidence),
        )
    except ManifestError as exc:
        print(f"MANIFEST REJECTED: {exc}", file=sys.stderr)
        return 2
    except InventoryInvariantError as exc:
        print(f"INVARIANT BROKEN: {exc}", file=sys.stderr)
        print("No snapshot was emitted.", file=sys.stderr)
        return 3
    sys.stdout.write(json.dumps(snapshot, indent=2, sort_keys=True, ensure_ascii=True) + "\n")
    sys.stdout.flush()
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="Invoke-DependencyReport.ps1",
        description=(
            "Generate a BL-121 dependency observation report. Manual trigger only. "
            "Observation non-interference: this run must not install, remove, upgrade, "
            "synchronize, rewrite locks, or otherwise reconcile the dependency state it observes."
        ),
    )
    parser.add_argument("--manifest", default=None, help="Manifest path (default: the module's own).")
    parser.add_argument(
        "--repo-root",
        default=None,
        help=(
            "Root to OBSERVE (default: derived from this file). It never changes which interpreter runs — "
            "point it at a throwaway fixture to observe a drifting environment without touching the canonical one. "
            "Its release.json or .git selects each environment's expected projection."
        ),
    )
    parser.add_argument(
        "--tools-root", default=None,
        help=(
            "Machine-local tools root behind %%OS_ORGANISM_TOOLS_ROOT%% (production: <ProdRoot>\\tools). "
            "No default: unset, rows under it stay unexpanded and unobserved."
        ),
    )
    parser.add_argument(
        "--instance-root", default=None,
        help=(
            "Instance root behind %%OS_ORGANISM_INSTANCE_ROOT%% (production: <ProdRoot>\\instance). "
            "Observed by file presence only. No default."
        ),
    )
    parser.add_argument(
        "--reports-dir", default=None,
        help="Output directory (default: module reports/; production: <StateRoot>\\epoptis\\reports). "
        "Refused inside a release root.",
    )
    parser.add_argument(
        "--cache-dir", default=None,
        help="Upstream response cache directory (default: module .upstream_cache/; production: "
        "<StateRoot>\\epoptis\\cache). Refused inside a release root.",
    )
    # One view per run: the regular report (optionally printed), the anchor
    # proof, or the offline inventory. argparse refuses a combination (exit 2).
    view = parser.add_mutually_exclusive_group()
    view.add_argument("--print-md", action="store_true", help="Print the rendered markdown to stdout.")
    view.add_argument(
        "--verify-anchors",
        action="store_true",
        help=(
            "Prove every provenance anchor still points at what it names, then exit. "
            "Writes no report, makes no network call. Non-zero if any anchor failed."
        ),
    )
    view.add_argument(
        "--inventory",
        action="store_true",
        help=(
            "Print one offline InventorySnapshot v1 JSON object to stdout, then exit (BL-207 D5). No network, "
            "no report or cache write. Exit 0 complete, 5 partial (both emit JSON); 2, 3 and 4 emit none."
        ),
    )
    parser.add_argument(
        "--evidence", action="append", default=[], metavar="FILE",
        help="With --inventory: an owner evidence envelope to read as data (repeatable).",
    )
    args = parser.parse_args(argv)

    if args.evidence and not args.inventory:
        parser.error("--evidence is read only with --inventory")
    if args.inventory:
        return _inventory(args)

    if args.verify_anchors:
        return _verify_anchors(
            Path(args.manifest) if args.manifest else None,
            Path(args.repo_root) if args.repo_root else None,
        )

    reports_dir = Path(args.reports_dir) if args.reports_dir else MODULE_DIR / REPORTS_DIRNAME
    cache_dir = Path(args.cache_dir) if args.cache_dir else MODULE_DIR / CACHE_DIRNAME
    for label, directory in (("--reports-dir", reports_dir), ("--cache-dir", cache_dir)):
        release = release_root_containing(directory)
        if release is not None:
            given = "given" if getattr(args, label[2:].replace("-", "_")) else "defaulted"
            print(
                f"OUTPUT INSIDE A RELEASE: {label} ({given}) {directory} lies inside release root {release}. "
                "A release is observed, never written into; pass an output directory outside it "
                "(production: <StateRoot>\\epoptis). Nothing was written.",
                file=sys.stderr,
            )
            return EXIT_OUTPUT_INSIDE_RELEASE

    try:
        report = generate_report(
            manifest_path=Path(args.manifest) if args.manifest else None,
            repo_root=Path(args.repo_root) if args.repo_root else None,
            cache_dir=Path(args.cache_dir) if args.cache_dir else None,
            tools_root=Path(args.tools_root) if args.tools_root else None,
            instance_root=Path(args.instance_root) if args.instance_root else None,
        )
    except ManifestError as exc:
        print(f"MANIFEST REJECTED: {exc}", file=sys.stderr)
        print("No report was written. Fix the manifest; do not fix the reporter.", file=sys.stderr)
        return 2
    except ObservationInvariantError as exc:
        print(f"INVARIANT BROKEN: {exc}", file=sys.stderr)
        print("No report was written. The reporter would have published a blank it could not explain.", file=sys.stderr)
        return 3

    written = write_report(report, reports_dir)

    run = report["run"]
    print(f"status        : {run['status']}")
    print(f"rows observed : {run['row_count']}")
    counts = ", ".join(f"{name}={n}" for name, n in run["observation_status_counts"].items() if n)
    print(f"row statuses  : {counts}")
    if run["manager_failed_rows"]:
        print(f"manager-failed: {', '.join(run['manager_failed_rows'])}")
    for token, entry in run["observed_roots"].items():
        print(f"{token[1:-1][:14].lower():14}: {entry['path'] or '(not given)'} ({entry['source']})")
    for world_id, checks in run["world_checks"].items():
        summary = ", ".join(f"{name}={verdict}" for name, verdict in checks.items())
        print(f"{world_id[:14]:14}: origin={run['world_origins'].get(world_id)}, {summary}")
    for o in report["observations"]:
        cargo = o["cargo_state"]
        if not cargo:
            continue
        if cargo["state"] is None:
            print(f"{o['id'][:14]:14}: Cargo project {cargo['applicability']} — {cargo['reason']}")
            continue
        state = cargo["state"]
        line = (
            f"{o['id'][:14]:14}: Cargo project {state['package_name']}, {len(state['direct'])} direct, "
            f"{len(state['locked'])} locked (lock v{state['lock']['version']}), "
            f"toolchain {state['toolchain']['declared']['channel']}"
        )
        crates = cargo.get("crates")
        if crates is not None:
            counts = Counter(c["comparison"] or c["status"] for c in crates)
            line += "; upstream " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
        population = cargo["cache_population"]
        if population:
            line += (
                f"; cache {population['status']}"
                + (f" present={population['present']} absent={population['absent']}" if population["present"] is not None else "")
            )
        print(line)
    for world_id, counts in run["direct_declaration_counts"].items():
        total = sum(counts.values())
        summary = ", ".join(f"{verdict}={n}" for verdict, n in counts.items() if n)
        print(f"{world_id[:14]:14}: {total} direct declarations upstream — {summary or 'none observed'}")

    context = report.get("runtime_context") or {}
    for runtime in context.get("governed_runtimes", []):
        print(
            f"{runtime['world_id'][:14]:14}: governed interpreter {runtime['interpreter_version'] or '?'} "
            f"({runtime['observation_status']}) at {runtime['interpreter_path'] or 'not resolved'}"
        )
    for capability in context.get("embedded_capabilities", []):
        evidence = capability["evidence"]
        if not capability["probe_performed"]:
            print(f"{capability['capability_id'][:14]:14}: not probed — no positive consumer evidence")
            continue
        readings = ", ".join(
            f"{r['world_id']}={r['version'] or '?'}/{r['contract_conformity']}"
            for r in capability["runtime_observations"]
        )
        print(
            f"{capability['capability_id'][:14]:14}: runtime-bundled, {evidence['consumer_count']} consumers, "
            f"floor {evidence['declared_floor'] or evidence['floor_status']} — {readings}"
        )
    for entry in context.get("host_inventory", []):
        print(
            f"{entry['row_id'][:14]:14}: {entry['category']} {entry['installed_version'] or '?'} "
            f"(not the Os runtime)"
        )

    # Derived at print time from what the report already holds — no run-level
    # field was added for any of this.
    declarations = [d for o in report["observations"] for d in (o["direct_declarations"] or [])]
    capped = capped_declarations(declarations)
    print(f"capped by decl : {len(capped)}" + (f" — {', '.join(d['name'] for d in capped)}" if capped else ""))
    signals = [
        (d["name"], s)
        for d in declarations
        for s in ((d["upstream_liveness"] or {}).get("deprecation_signals") or [])
    ]
    print(f"deprec signals : {len(signals)}")
    for name, signal in signals:
        detail = signal.get("detail", "")
        version = f" {signal['version']}" if signal.get("kind") == "yanked-release" else ""
        print(f"                 {name}{version}: {signal['kind']} — {detail[:80]}")
    oldest = oldest_release(declarations)
    if oldest:
        print(f"oldest release : {oldest[0]} last published {oldest[1]}")
    cov = report["coverage"]
    print(f"discovery errs: {len(cov['discovery_errors'])}")
    print(f"conflicts     : {len(cov['conflicting_sources'])}")
    for key, path in written.items():
        print(f"{key:14}: {path}")
    if args.print_md:
        print()
        print(render_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
