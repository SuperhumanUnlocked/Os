# ---
# Header_Standard: "V1.4"
# Title: "MK Governance Bootstrap Helpers"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Bootstrap"
# FilePath: "Gepetto/MK/governance/bootstrap.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   One-shot bootstrap helpers for governance.db invoked by operators
#   via the operator CLI. Currently hosts pre_fill_workspace_root_bl051
#   — a single-purpose helper that pre-fills the workspace_root
#   column for occupied slots from the legacy global service.yaml.
#   Scheduled for retirement via BL-053 Phase III.
# DocID: "bca6510a0e0000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Tooling"
# DependsOn:
#   - "pip:pyyaml@6.0.1"
# ---

"""One-shot bootstrap helpers for governance.db (BL-051 AP-1).

Scope discipline (Concept v0.8.3 §4 AP-1):
    This module hosts single-purpose, operator-invoked helpers that
    mediate between external configuration sources and
    ``GovernanceTooling`` setters. Each function corresponds to a
    specific migration moment; none is intended for repeated
    invocation in production paths.

    The module is deliberately NOT a generic bootstrap layer.
    Catch-up item BL-05V will revisit if multiple competing helpers
    accumulate; until then, additions here require thematic
    justification per BL.

Current contents:
    pre_fill_workspace_root_bl051 — BL-051 AP-1.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import yaml


def pre_fill_workspace_root_bl051(
    yaml_path: Path,
    tooling,
    *,
    actor: str,
    dry_run: bool = True,
) -> dict:
    """Pre-fill ``clients.workspace_root`` for occupied slots from ``service.yaml``.

    BL-051 AP-1, Concept v0.8.3 §4 AP-1.

    After Migration 003 the ``workspace_root`` column exists and is
    NULL for every slot. This helper reads the legacy global value
    from ``service.yaml.workspace.root`` and writes it to every slot
    that is occupied (``display_name IS NOT NULL``) and not yet
    boundary-configured (``workspace_root IS NULL``). Reserved slots
    (those without a ``display_name``) are deliberately left at NULL
    — they only acquire a boundary when an operator binds an occupant.

    The default ``dry_run=True`` is mutation discipline: an accidental
    invocation without an explicit ``dry_run=False`` argument cannot
    write to the DB. The CLI subcommand layers an additional
    ``--apply`` flag on top so the operator surface requires two
    affirmations to mutate.

    Args:
        yaml_path: Path to ``service.yaml``. Must exist and contain a
            non-empty ``workspace.root`` string at the top level.
            Loaded with ``yaml.safe_load`` (no custom tags).
        tooling: A ``GovernanceTooling`` instance. The helper invokes
            ``tooling.set_workspace_root`` per slot. Passed by the
            caller (CLI / tests) so this module has no DB-path
            knowledge of its own.
        actor: Recorded as ``updated_by`` on every successful UPDATE.
            Validated as non-empty/non-whitespace by the underlying
            setter; this helper additionally rejects empty actor up
            front to preserve fail-fast ordering.
        dry_run: When ``True`` (default), compute the plan and return
            it without touching the DB. When ``False``, additionally
            apply each plan entry via ``tooling.set_workspace_root``.

    Returns:
        Dict with keys:
            ``dry_run`` (bool)         — what was requested.
            ``yaml_path`` (str)        — path that was read.
            ``yaml_root`` (str)        — value extracted from
                                         ``workspace.root``.
            ``plan`` (dict)            — present when ``dry_run=True``.
            ``applied`` (dict)         — present when ``dry_run=False``.

        The plan/applied value is a ``{slot_id: {...}}`` mapping where
        each entry has the keys ``display_name`` (current value) and
        ``workspace_root`` (the value that was or would be written).
        Empty mapping is legal — every occupied slot may already have
        a non-NULL boundary, in which case the helper is a clean
        no-op.

    Raises:
        FileNotFoundError: ``yaml_path`` does not exist.
        ValueError: YAML lacks a ``workspace.root`` mapping; the
            value is missing, not a string, empty, or whitespace-only;
            ``actor`` is empty or whitespace-only.

    Idempotency:
        Re-running with ``dry_run=False`` after a successful apply
        produces an empty plan (all previously-NULL slots now hold
        the YAML value). The helper is safe to invoke repeatedly.

    Logging:
        On every invocation, prints exactly one line summarising the
        action to stdout via ``print``:

            ``[pre-fill] dry_run=<bool>: N bound slots {would be|were}
            updated with workspace_root=<value>``

        This is the operator's primary feedback channel for the CLI
        subcommand. Quiet operation by design — the dict return is
        the structured result.
    """
    _require_nonempty_actor(actor)
    yaml_path = Path(yaml_path)
    if not yaml_path.exists():
        raise FileNotFoundError(
            f"service.yaml not found at {yaml_path}. "
            f"BL-051 AP-1 pre-fill needs the legacy global "
            f"workspace.root value to seed per-client boundaries."
        )

    yaml_root = _read_workspace_root(yaml_path)

    plan = _build_plan(tooling, yaml_root)

    n = len(plan)
    verb = "would be" if dry_run else "were"
    print(
        f"[pre-fill] dry_run={dry_run}: {n} bound slot(s) {verb} "
        f"updated with workspace_root={yaml_root!r}"
    )

    result: dict = {
        "dry_run": dry_run,
        "yaml_path": str(yaml_path),
        "yaml_root": yaml_root,
    }
    if dry_run:
        result["plan"] = plan
        return result

    for slot, entry in plan.items():
        tooling.set_workspace_root(
            slot, entry["workspace_root"], actor=actor
        )
    result["applied"] = plan
    return result


# ==========================================================================
# Internals
# ==========================================================================


def _require_nonempty_actor(actor: str) -> None:
    """Reject empty/whitespace-only actor up front.

    The underlying ``GovernanceTooling.set_workspace_root`` would also
    reject this, but doing it here means we never read the YAML on a
    call that cannot succeed — fail-fast ordering for operator
    feedback (and also keeps test fixtures simpler).
    """
    if not actor or not actor.strip():
        raise ValueError(
            "actor must be a non-empty, non-whitespace string"
        )


def _read_workspace_root(yaml_path: Path) -> str:
    """Read and validate ``workspace.root`` from a service.yaml file.

    Returns the root string; raises ``ValueError`` for any structural
    or value-level problem. Centralising the validation here keeps
    the main function focused on the orchestration logic.
    """
    with open(yaml_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    workspace = data.get("workspace")
    if not isinstance(workspace, dict):
        raise ValueError(
            f"service.yaml at {yaml_path} lacks a 'workspace:' "
            f"mapping; cannot extract workspace.root for pre-fill."
        )
    root = workspace.get("root")
    if root is None:
        raise ValueError(
            f"service.yaml at {yaml_path} lacks 'workspace.root'; "
            f"BL-051 AP-1 pre-fill requires a global value to seed "
            f"per-client boundaries."
        )
    if not isinstance(root, str) or not root.strip():
        raise ValueError(
            f"service.yaml.workspace.root must be a non-empty, "
            f"non-whitespace string; got {root!r}"
        )
    return root


def _build_plan(tooling, yaml_root: str) -> dict[str, dict]:
    """Compute the per-slot plan: occupied + unbounded slots.

    Reads the live state via the tooling's underlying DB. We open a
    short-lived read connection here rather than going through
    ``MKStore`` so this module can stay narrowly scoped (it already
    depends on ``GovernanceTooling`` for writes).

    Returns ``{slot_id: {display_name, workspace_root}}`` for every
    slot where ``display_name IS NOT NULL AND workspace_root IS NULL``.
    Reserved slots (no display_name) are skipped: they remain NULL
    and acquire a boundary only at occupant binding time.
    Already-configured slots (workspace_root IS NOT NULL) are also
    skipped — re-runs are a clean no-op.
    """
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(str(tooling.db_path))) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT client_id, display_name FROM clients "
            "WHERE display_name IS NOT NULL "
            "  AND workspace_root IS NULL "
            "ORDER BY client_id"
        ).fetchall()

    return {
        row["client_id"]: {
            "display_name": row["display_name"],
            "workspace_root": yaml_root,
        }
        for row in rows
    }
