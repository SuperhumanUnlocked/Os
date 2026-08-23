# ---
# Header_Standard: "V1.4"
# Title: "BL-062 AP-2 Delta Apply Route"
# DocType: "Code"
# CodeType: "Script"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Bl062Ap2"
# FilePath: "Gepetto/MK/governance/bl062_ap2/capture_delta.py"
# Layer: "Infrastructure"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   Applies a client_bindings + workspace_root delta into a governance.db
#   through the validated GovernanceTooling writers. NOT a runtime write
#   surface. The BL-062 AP-2 Path-X capture/rehearsal/rebuild procedure that
#   once produced such a delta from the Access service.yaml is retired: that
#   file no longer exists (BL-132 AP-2A) and the v5->v6 rebuild it served is
#   long completed.
# DocID: "bca6510a050000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Identity"
#   - "Gepetto.MK.Governance.Tooling"
#   - "Gepetto.Persistence"
# DependsOn: []
# ---

"""Apply a governance delta through the validated store writers.

A *delta* is a plain dict carrying ``workspace_root`` (client_id -> path) and
``client_bindings`` (client_id / binding_kind / binding_value / status). It is
authored or held as JSON by its caller; nothing in the repository derives one
any more.

The producer side is gone deliberately. It read
``EC/file_service/config/service.yaml``, retired by BL-132 AP-2A, to migrate
that file's ``ip_client_binding`` map into ``client_bindings`` during the
one-shot v5->v6 governance rebuild. Both the file and the rebuild are history;
the rehearsal harness and live runbook that drove them were removed with it
(BL-132 AP-11). No replacement recovery procedure is implied here -- governance
recovery is snapshot-only binary restore, owned by ``Gepetto.persistence``.

The verification helper that accompanied the rebuild was removed for the same
reason: it hard-coded that cutover's expected schema version and binding values,
which is exactly how a historical cutover oracle turns into a false operational
verifier.

``apply_delta`` survives because it is a live, tested route into
``GovernanceTooling.replace_active_client_bindings`` -- see that writer's note
on why it does not enforce ``client_kind`` <-> ``binding_kind`` consistency.
"""
from __future__ import annotations

from pathlib import Path

from Gepetto.MK.governance.identity import BindingKind, BindingSpec
from Gepetto.MK.governance.tooling import GovernanceTooling

# bl062_ap2/ -> governance/
_GOV_DIR = Path(__file__).resolve().parents[1]

DEFAULT_GOVERNANCE_DB = _GOV_DIR / "data" / "governance.db"

_CAPTURE_ACTOR = "bl062_ap2_capture"

_BINDING_KIND = {
    "ip_allowlist": BindingKind.IP_ALLOWLIST,
    "process_anchor": BindingKind.PROCESS_ANCHOR,
}


def apply_delta(db_path: Path, delta: dict, *, actor: str = _CAPTURE_ACTOR) -> None:
    """Apply a delta into a governance.db.

    ``workspace_root`` is written through the validated ``GovernanceTooling``
    setter; ``client_bindings`` through ``replace_active_client_bindings``
    which owns binding_value validation and the all-or-nothing
    delete+insert transaction. The delta targets already-existing clients, so
    the writer's existing-client gate is satisfied. Bindings are grouped per
    client so each client's full set lands in one replace call (delete+insert),
    matching the delta exactly.
    """
    db_path = Path(db_path)

    tooling = GovernanceTooling(db_path)
    for cid, root in delta["workspace_root"].items():
        tooling.set_workspace_root(cid, root, actor=actor)

    # Group bindings by client; map the binding_kind string to the enum
    # (unknown kind = a corrupt delta, not a value-validity problem, so it is
    # rejected here). Value validity is the writer's job -- not re-checked.
    by_client: dict[str, list[BindingSpec]] = {}
    for b in delta["client_bindings"]:
        kind = _BINDING_KIND.get(b["binding_kind"])
        if kind is None:
            raise ValueError(f"refusing to apply unknown binding_kind: {b}")
        by_client.setdefault(b["client_id"], []).append(
            BindingSpec(kind, b["binding_value"])
        )

    for cid, specs in by_client.items():
        tooling.replace_active_client_bindings(cid, specs, actor=actor)
