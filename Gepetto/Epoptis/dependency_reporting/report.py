# ---
# Header_Standard: "V1.4"
# Title: "Dependency Report Entry Point"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Report"
# FilePath: "Gepetto/Epoptis/dependency_reporting/report.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Callable generate_report() plus a thin CLI. Manual trigger only; writes a timestamped JSON report, a latest.json copy and a rendered latest.md, and never writes back into the manifest."
# DocID: "cd79bd673b60459b18986f3f46d67293"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Report orchestration and CLI.

Canonical invocation, from anywhere::

    Gepetto\\Epoptis\\dependency_reporting\\Invoke-DependencyReport.ps1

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
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import sys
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
from .consumers import scan as scan_consumers
from .manifest import Manifest, ManifestError, load_manifest
from .observe import observe_row
from .probes import default_roots
from .render import render_markdown
from .worlds import UvWorldObserver

MODULE_DIR = Path(__file__).resolve().parent

# Surfaces this report deliberately does not cover, with the ruling that
# excluded them. Recorded in every report so a reader never has to guess
# whether an absence is a gap or a decision.
DEFERRED = (
    "R1 — LLM runtimes and models (Ollama, HuggingFace CLI, vLLM/TRT-LLM): out of scope by operator ruling.",
    "R2 — Spark device state (targets/dgx_spark scripts and specs, on-target activate.sh): out of scope by operator ruling.",
    "External-client configuration under %USERPROFILE% and %APPDATA% (Claude Desktop, Codex): not readable from the "
    "engineering root; last captured by the BL-121 AP-1 operator checklist and NOT refreshed by this run — treat that "
    "data as of its own capture date, not this report's.",
    "Upstream package versions for the contents of either uv world: this report compares each world's environment "
    "against its own frozen lock and takes no position on what any index publishes. The manifest still carries no "
    "package rows — the expected set is projected from uv.lock at report time, never restated in the manifest.",
    "AP-4c is a local observation: no network call is made for world state, and the uv calls that read a world carry "
    "--offline. Upstream comparison for the uv worlds belongs to a later AP.",
)

COVERED = (
    "All manifest rows: resolved location, installed version via typed version_check, declared constraints joined live.",
    "Upstream: winget (one enumeration), GitHub Releases (stable only), npm dist-tags.",
    "uv worlds, three independent local checks each: lock currency (uv export --locked), environment population "
    "against a uv-native projection of the frozen lock (uv tree --frozen --format json, markers resolved for the "
    "world's own interpreter and its active dependency groups), and interpreter conformity (.python-version against "
    "the interpreter that actually runs the world's environment, with pyvenv.cfg as corroboration).",
    "Integrity: governed expected_sha digests for vendor-binary rows.",
    "Consumer edges: repository-wide grep over scripts, configs, Python and markdown, excluding caches and vendored trees.",
)


class ObservationInvariantError(Exception):
    """A row's status contradicts its own comparison.

    Fatal, and deliberately not degraded. Every other failure in this package
    means the report is incomplete, which is survivable and stated. This one
    means the report is *misleading* — an unexplained blank that reads like a
    completed observation — and there is no honest way to publish it.
    """


def _enforce_status_invariant(observations: list[dict[str, Any]]) -> None:
    """Every ``unknown`` comparison must name a reason. No exceptions."""
    for obs in observations:
        status = obs["observation_status"]
        if status not in OBSERVATION_STATUSES:
            raise ObservationInvariantError(
                f"{obs['id']}: observation_status {status!r} is outside the declared vocabulary "
                f"{list(OBSERVATION_STATUSES)}"
            )
        if obs["comparison_upstream"] == "unknown" and status == STATUS_OK:
            raise ObservationInvariantError(
                f"{obs['id']}: comparison_upstream is 'unknown' while observation_status is 'ok' — "
                "an unknown comparison must state why it is unknown"
            )


def repo_root_from(module_dir: Path) -> Path:
    """``Gepetto/Epoptis/dependency_reporting`` → repository root."""
    return module_dir.parent.parent.parent


def generate_report(
    manifest_path: Path | None = None,
    repo_root: Path | None = None,
    adapters: AdapterSet | None = None,
    cache_dir: Path | None = None,
    world_observer: Any = None,
) -> dict[str, Any]:
    """Build the report structure. Pure of I/O side effects except adapter reads.

    ``world_observer`` is injectable so the offline suite can run without
    spawning uv at all; :class:`.worlds.NullWorldObserver` declines loudly rather
    than quietly, so a test that forgets to install the real one cannot pass by
    mistaking silence for conformance.
    """
    root = Path(repo_root) if repo_root else repo_root_from(MODULE_DIR)
    mpath = Path(manifest_path) if manifest_path else MODULE_DIR / MANIFEST_FILENAME

    manifest: Manifest = load_manifest(mpath)
    roots = default_roots(root)
    cache = ResponseCache(Path(cache_dir) if cache_dir else MODULE_DIR / CACHE_DIRNAME)
    adapters = adapters or AdapterSet.build(cache)
    observer = world_observer if world_observer is not None else UvWorldObserver()

    consumer_facts = scan_consumers(manifest.rows, root)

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
        observe_row(row, manifest, adapters, roots, root, consumer_facts[row["id"]], cascaded, observer).to_dict()
        for row in manifest.rows
    ]
    _enforce_status_invariant(observations)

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
    for o in observations:
        state = o["world_state"]
        if not state:
            continue
        world_checks[o["id"]] = {}
        for key in ("lock_currency", "environment", "interpreter_conformity"):
            check = state[key]
            world_checks[o["id"]][check["check"]] = check["verdict"]
            if check["observation_status"] != STATUS_OK:
                discovery_errors.append(
                    f"{o['id']}: world check '{check['check']}' could not be taken "
                    f"({check['observation_status']}) — {check['detail']}"
                )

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
            "repo_root_token": "%GEPETTO_OS_ROOT%",
            "host": platform.node(),
            "python": platform.python_version(),
            "status": "SUCCESS",
            "row_count": len(observations),
            "observation_status_counts": status_counts,
            "manager_failed_rows": manager_failed_ids,
            "world_checks": world_checks,
        },
        "observations": observations,
        "coverage": {
            "covered_surfaces": list(COVERED),
            "explicitly_deferred": list(DEFERRED),
            "unresolved_discoveries": unresolved,
            "discovery_errors": discovery_errors,
            "conflicting_sources": conflicting,
        },
    }


def write_report(report: dict[str, Any], reports_dir: Path) -> dict[str, Path]:
    """Append a timestamped report and refresh the two ``latest`` views."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    primary = reports_dir / f"report_{stamp}.json"
    primary.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    latest_json = reports_dir / "latest.json"
    shutil.copyfile(primary, latest_json)

    latest_md = reports_dir / "latest.md"
    latest_md.write_text(render_markdown(report), encoding="utf-8")

    return {"primary": primary, "latest_json": latest_json, "latest_md": latest_md}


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
            "point it at a throwaway fixture to observe a drifting world without touching the canonical one."
        ),
    )
    parser.add_argument("--reports-dir", default=None, help="Output directory (default: module reports/).")
    parser.add_argument("--print-md", action="store_true", help="Print the rendered markdown to stdout.")
    args = parser.parse_args(argv)

    try:
        report = generate_report(
            manifest_path=Path(args.manifest) if args.manifest else None,
            repo_root=Path(args.repo_root) if args.repo_root else None,
        )
    except ManifestError as exc:
        print(f"MANIFEST REJECTED: {exc}", file=sys.stderr)
        print("No report was written. Fix the manifest; do not fix the reporter.", file=sys.stderr)
        return 2
    except ObservationInvariantError as exc:
        print(f"INVARIANT BROKEN: {exc}", file=sys.stderr)
        print("No report was written. The reporter would have published a blank it could not explain.", file=sys.stderr)
        return 3

    reports_dir = Path(args.reports_dir) if args.reports_dir else MODULE_DIR / REPORTS_DIRNAME
    written = write_report(report, reports_dir)

    run = report["run"]
    print(f"status        : {run['status']}")
    print(f"rows observed : {run['row_count']}")
    counts = ", ".join(f"{name}={n}" for name, n in run["observation_status_counts"].items() if n)
    print(f"row statuses  : {counts}")
    if run["manager_failed_rows"]:
        print(f"manager-failed: {', '.join(run['manager_failed_rows'])}")
    for world_id, checks in run["world_checks"].items():
        summary = ", ".join(f"{name}={verdict}" for name, verdict in checks.items())
        print(f"{world_id[:14]:14}: {summary}")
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
