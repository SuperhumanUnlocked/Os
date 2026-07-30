# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Evidence-Root Cutover"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/cutover.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The evidence-root rename as a repeatable, reversible procedure: quiesce, preflight, a
#   rename round-trip as the fail-closed lock test, the real rename, the config switch,
#   postflight, and a rollback that puts both back.
# Version: "0.1.0"
# DocID: "e3-llmac-cutover-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Evidence", "Gepetto.Config.Loader"]
# DependsOn: []
# ---

"""Renaming a directory that holds every run this system has ever recorded is a one-way move
unless the procedure makes it otherwise, so every step here is ordered by what it costs to
undo. Nothing is renamed until a rename has already been proven to work and been undone.

The lock test is the rename itself, performed and reversed. It is the only check that answers
the question that matters -- can this directory move right now -- and it answers it without
claiming to know who else holds a handle. An enumeration of foreign processes would be a guess;
a round-trip is a measurement.

After the real rename there are exactly two mutations left, the directory and the config key,
and rollback undoes both in the reverse order it made them.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from Gepetto.E3.llmac import evidence as store

TARGET_DIR_NAME = "llmac-evidence"
LOCK_TEST_SUFFIX = "-locktest"
CONFIG_KEY = "llmac_evidence_root"

# Retired at the read cutover: the ledger answers what these were meant to index, and
# nothing ever wrote one.
RETIRED_DIRS = ("indexes",)

STEP_QUIESCE = "quiesce"
STEP_PREFLIGHT = "preflight"
STEP_LOCK_TEST = "lock_test"
STEP_RETIRE = "retire_indexes"
STEP_RENAME = "rename"
STEP_CONFIG = "config_switch"
STEP_POSTFLIGHT = "postflight"

STEPS = (
    STEP_QUIESCE,
    STEP_PREFLIGHT,
    STEP_LOCK_TEST,
    STEP_RETIRE,
    STEP_RENAME,
    STEP_CONFIG,
    STEP_POSTFLIGHT,
)


class CutoverError(RuntimeError):
    """A cutover step refused. Nothing after the failing step ran."""


@dataclass
class StepResult:
    step: str
    ok: bool
    detail: str
    mutated: bool = False


@dataclass
class CutoverReport:
    source: Path
    target: Path
    config_path: Path
    dry_run: bool
    steps: list[StepResult] = field(default_factory=list)
    rolled_back: bool = False
    cause: str | None = None

    @property
    def ok(self) -> bool:
        return all(step.ok for step in self.steps) and not self.rolled_back

    def record(self, step: str, ok: bool, detail: str, mutated: bool = False) -> StepResult:
        result = StepResult(step=step, ok=ok, detail=detail, mutated=mutated)
        self.steps.append(result)
        return result


# ==========================================================================
# Steps
# ==========================================================================


def own_process_holds(root: Path) -> list[str]:
    """Best effort, and only about THIS process.

    Every llmac surface opens the evidence root, reads, and closes; nothing holds it across
    commands. No claim is made about handles held by other processes -- the lock test is
    what actually answers that, by measurement rather than by enumeration.
    """
    held = []
    cwd = Path.cwd().resolve()
    root = root.resolve()
    if cwd == root or root in cwd.parents:
        held.append(f"the current working directory is inside {root}")
    return held


def check_preflight(config_path: Path, source: Path, target: Path) -> list[str]:
    """Everything that can be known before anything moves."""
    faults = []
    if not config_path.is_file():
        faults.append(f"config file not found: {config_path}")
    else:
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
        except ValueError as exc:
            faults.append(f"config file is not readable JSON: {exc}")
            config = {}
        if not (config.get("paths") or {}).get(CONFIG_KEY):
            faults.append(f"config carries no paths.{CONFIG_KEY} to switch")
    if not source.is_dir():
        faults.append(f"evidence root not found: {source}")
    if target.exists():
        faults.append(f"target already exists: {target}")
    parent = source.parent
    probe = parent / f".cutover-write-probe-{os.getpid()}"
    try:
        probe.write_text("probe\n", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        faults.append(f"parent directory is not writable ({parent}): {exc}")
    return faults


def lock_test(source: Path) -> None:
    """Rename away and back. If either half fails the root is not movable right now.

    A failure on the way back is the dangerous case, so it is reported as exactly that:
    the directory is named for the test and must be renamed by hand.
    """
    probe = source.with_name(source.name + LOCK_TEST_SUFFIX)
    if probe.exists():
        raise CutoverError(f"a previous lock test left {probe} behind; resolve it by hand")
    try:
        os.replace(source, probe)
    except OSError as exc:
        raise CutoverError(
            f"the evidence root cannot be renamed right now ({exc}); nothing was changed"
        ) from exc
    try:
        os.replace(probe, source)
    except OSError as exc:
        raise CutoverError(
            f"the lock test renamed {source.name} to {probe.name} but could not rename it "
            f"back ({exc}); the tree is intact at {probe} and must be restored by hand"
        ) from exc


def retire_dirs(root: Path) -> list[str]:
    """Delete the layout directories nothing ever wrote. Empty-only, by construction."""
    removed = []
    for name in RETIRED_DIRS:
        target = root / name
        if not target.is_dir():
            continue
        if any(target.iterdir()):
            raise CutoverError(
                f"{target} is not empty; retirement removes only directories nothing wrote"
            )
        target.rmdir()
        removed.append(name)
    return removed


def switch_config(config_path: Path, value: Path) -> str:
    """Rewrite the one key, atomically, leaving the rest of the file as it was."""
    config = json.loads(config_path.read_text(encoding="utf-8"))
    previous = (config.get("paths") or {}).get(CONFIG_KEY)
    config.setdefault("paths", {})[CONFIG_KEY] = str(value)
    staging = config_path.with_name(config_path.name + ".tmp")
    staging.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    os.replace(staging, config_path)
    return previous


# ==========================================================================
# The procedure
# ==========================================================================


def run_cutover(
    *,
    config_path: str | Path,
    source: str | Path,
    target_name: str = TARGET_DIR_NAME,
    execute: bool = False,
    postflight=None,
) -> CutoverReport:
    """The seven steps, in the order that keeps them reversible.

    `postflight` is injected so the caller decides what "healthy afterwards" means; a
    postflight that raises triggers the rollback, which is the point of running it here
    rather than afterwards.
    """
    config_path = Path(config_path)
    source = Path(source)
    target = source.with_name(target_name)
    report = CutoverReport(
        source=source, target=target, config_path=config_path, dry_run=not execute
    )

    held = own_process_holds(source)
    report.record(
        STEP_QUIESCE,
        not held,
        "; ".join(held)
        or "no handle held by this process (no claim is made about other processes)",
    )
    if held:
        report.cause = "quiesce"
        return report

    faults = check_preflight(config_path, source, target)
    report.record(
        STEP_PREFLIGHT, not faults, "; ".join(faults) or "config, source, target and write probe all clear"
    )
    if faults:
        report.cause = "preflight"
        return report

    if not execute:
        for step in (STEP_LOCK_TEST, STEP_RETIRE, STEP_RENAME, STEP_CONFIG, STEP_POSTFLIGHT):
            report.record(step, True, "not run: dry run")
        return report

    try:
        lock_test(source)
    except CutoverError as exc:
        report.record(STEP_LOCK_TEST, False, str(exc))
        report.cause = "lock_test"
        return report
    report.record(STEP_LOCK_TEST, True, f"{source.name} renamed away and back")

    try:
        removed = retire_dirs(source)
    except CutoverError as exc:
        report.record(STEP_RETIRE, False, str(exc))
        report.cause = "retire_indexes"
        return report
    report.record(
        STEP_RETIRE, True, f"removed {', '.join(removed) or 'nothing'}", mutated=bool(removed)
    )

    os.replace(source, target)
    report.record(STEP_RENAME, True, f"{source} -> {target}", mutated=True)

    previous = None
    try:
        previous = switch_config(config_path, target)
        report.record(STEP_CONFIG, True, f"paths.{CONFIG_KEY}: {previous} -> {target}", mutated=True)
    except (OSError, ValueError) as exc:
        report.record(STEP_CONFIG, False, str(exc))
        _rollback(report, previous)
        report.cause = "config_switch"
        return report

    if postflight is not None:
        try:
            detail = postflight(target)
        except Exception as exc:  # noqa: BLE001 - any postflight failure rolls back
            report.record(STEP_POSTFLIGHT, False, str(exc))
            _rollback(report, previous)
            report.cause = "postflight"
            return report
        report.record(STEP_POSTFLIGHT, True, detail)
    else:
        report.record(STEP_POSTFLIGHT, True, "no postflight supplied")
    return report


def _rollback(report: CutoverReport, previous_config_value: str | None) -> None:
    """Undo the two mutations, config first, in the reverse order they were made."""
    report.rolled_back = True
    if previous_config_value is not None:
        try:
            switch_config(report.config_path, Path(previous_config_value))
        except (OSError, ValueError) as exc:
            report.record("rollback_config", False, f"config not restored: {exc}")
        else:
            report.record("rollback_config", True, f"paths.{CONFIG_KEY} restored to {previous_config_value}")
    if report.target.is_dir() and not report.source.exists():
        try:
            os.replace(report.target, report.source)
        except OSError as exc:
            report.record("rollback_rename", False, f"directory not restored: {exc}")
        else:
            report.record("rollback_rename", True, f"{report.target} -> {report.source}")


def render(report: CutoverReport) -> list[str]:
    lines = [
        f"source         {report.source}",
        f"target         {report.target}",
        f"config         {report.config_path}",
        f"mode           {'DRY RUN' if report.dry_run else 'EXECUTE'}",
    ]
    for step in report.steps:
        mark = "OK  " if step.ok else "FAIL"
        lines.append(f"  {mark} {step.step:16s} {step.detail}")
    if report.rolled_back:
        lines.append(f"ROLLBACK performed; cause: {report.cause}")
    elif report.ok:
        lines.append("CUTOVER COMPLETE" if not report.dry_run else "DRY RUN CLEAN")
    else:
        lines.append(f"ABORTED at {report.cause}; nothing was changed")
    return lines


def tree_digest(root: str | Path) -> tuple[int, str]:
    """File count and an order-stable digest over every file, for before/after comparison."""
    import hashlib

    root = Path(root)
    files = sorted(p for p in root.rglob("*") if p.is_file())
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return len(files), digest.hexdigest()


def layout_without_retired() -> tuple[str, ...]:
    """What `ensure_layout` should create once the retired directories are gone."""
    return tuple(name for name in store.LAYOUT_DIRS if name not in RETIRED_DIRS)
