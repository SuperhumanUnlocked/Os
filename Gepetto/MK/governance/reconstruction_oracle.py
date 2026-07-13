# ---
# Header_Standard: "V1.4"
# Title: "MK Governance Reconstruction Oracle"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.ReconstructionOracle"
# FilePath: "Gepetto/MK/governance/reconstruction_oracle.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   BL-079 AP-2 reconstruction oracle: builds an ephemeral governance.db from the
#   PRODUCTION mechanisms only (migrate -> real 001_all_slots.sql seed -> real
#   TopologyPlan via the real apply path) and exposes the handle. The EXPECTED
#   durable state a from-git rebuild yields, for later semantic comparison
#   (AP-4/AP-5). No second seed representation, no hand-authored expected rows.
# DocID: "bca6510a1c0000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.TopologyApply"
#   - "Gepetto.MK.Governance.Store"
#   - "Gepetto.Persistence"
# DependsOn: []
# ---

"""Reconstruction oracle — a scratch governance.db built by the production chain.

Reconstructs an ephemeral governance.db from the canonical mechanisms only:
``migrate`` -> execute the real ``001_all_slots.sql`` seed -> apply the real
``TopologyPlan`` through the real apply path (the same loaders apply uses). The
result is the EXPECTED durable state a from-git rebuild produces, for comparison
against a live/candidate DB by the BL-079 semantic checks (AP-5). No second seed
representation and no hand-authored expected rows -- a future seed / topology /
manifest edit changes the oracle automatically.

**Temp only:** the oracle NEVER opens or writes a live DB. The caller supplies a
scratch working directory (``tmp_path`` / a ``TemporaryDirectory``). Consuming
neutral persistence infra (migrations, seed runner) is the allowed dependency
direction; check/projection logic lives elsewhere (AP-4/AP-5), not here.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.seed import apply_seeds

from .authz_manifest import DEFAULT_MANIFEST_PATH
from .store import MKStore
from .topology_apply import TopologyApplyReport, load_and_apply_topology
from .topology_local import DEFAULT_TOPOLOGY_PATH

_GOVERNANCE_DIR = Path(__file__).resolve().parent
_MIGRATIONS_DIR = _GOVERNANCE_DIR / "migrations"
_SEEDS_DIR = _GOVERNANCE_DIR / "seeds"
_GOVERNANCE_SPEC = DEFAULT_DB_REGISTRY["governance"]


@dataclass(frozen=True)
class ReconstructionOracle:
    """Handle to a freshly reconstructed scratch governance.db.

    ``db_path`` is the ephemeral DB; ``apply_report`` is the apply stage's
    ``TopologyApplyReport``. The durable-curated projection used for field-diffing
    (AP-5 C3) is deliberately NOT computed here -- this module only reconstructs
    and hands back the handle.
    """

    db_path: Path
    apply_report: TopologyApplyReport

    def store(self) -> MKStore:
        """A read/query handle onto the reconstructed scratch DB."""
        return MKStore(self.db_path)


def build_reconstruction_oracle(
    workdir: Path,
    *,
    topology_path: Path = DEFAULT_TOPOLOGY_PATH,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
) -> ReconstructionOracle:
    """Reconstruct a scratch governance.db in ``workdir`` via the production chain.

    ``migrate`` -> ``seed`` (real ``001_all_slots.sql``) -> apply the real topology
    + manifest through ``load_and_apply_topology`` (the same loaders apply uses).
    ``workdir`` MUST be a scratch/temp directory -- the oracle never touches a
    live DB.
    """
    db_path = workdir / "governance.db"
    MigrationRunner(db_path, _MIGRATIONS_DIR).migrate_up()
    apply_seeds(
        db_path,
        seeds_dir=_SEEDS_DIR,
        expected_version=expected_version(_GOVERNANCE_SPEC),
        force=False,
        db_name="governance",
    )
    report = load_and_apply_topology(
        db_path=db_path,
        topology_path=topology_path,
        manifest_path=manifest_path,
    )
    return ReconstructionOracle(db_path=db_path, apply_report=report)
