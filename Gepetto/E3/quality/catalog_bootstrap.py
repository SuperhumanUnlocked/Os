# ---
# Header_Standard: "V1.4"
# Title: "EC.Bootstrap Evidence Family"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.E3.BootstrapCatalog"
# FilePath: "Gepetto/E3/quality/catalog_bootstrap.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "The EC.Bootstrap-owned evidence Family: one prefix-triggered, directory-selecting Family whose completeness is structural, so the MainHost bootstrap module plans bounded instead of falling back to GLOBAL."
# DocID: "bl085-e3-bootstrap-catalog-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityContracts"]
# DependsOn: []
# ---

"""The EC.Bootstrap Family — one Family, deliberately.

`Gepetto/EC/bootstrap/` matched no owner boundary and no Family, so every change
to it planned `UNMAPPED_CHANGED_PATH` -> GLOBAL 58/58 (BL-085 AP-1, E-1). This
module is the registration that ends that.

**Why one Family and not several.** The catalog's S1/M2 Families each name a
distinct behavioural property and enumerate the files that prove it, because
those domains have many properties over many modules. The bootstrap module has
one property worth gating -- that the start decision core turns facts and
observations into a deterministic, classified plan -- proven by one cohesive
suite that runs in a tenth of a second. Splitting it would multiply Families
without changing a single test that executes, and the boundary would still
select all of them together. Smallest sufficient set is therefore one.

**Why the completeness is structural rather than enumerated.** The trigger is a
prefix and the member selects the module directory, so a module or test added
under `Gepetto/EC/bootstrap/` later is both triggered and executed the day it
lands -- with no catalog edit, and therefore no `CATALOG_CHANGE` broadening for
the next bootstrap AP. Enumerating files would have made `complete=True` a claim
that decays silently on the first new file; here it cannot decay, which is what
lets the boundary carry `complete=True` honestly.

Two known limits, both deliberate and both fail-closed:

  * A prefix trigger can never satisfy the planner's introduced-completeness
    check, which demands an exact trigger. A NEW file under this prefix whose
    path is also *structural* (an `adapter`/`adapters`, `contract`/`contracts`,
    `provider`/`providers` or `route`/`routes` component, or a stem ending in
    `_adapter`/`_contract`/`_provider`/`_route`) still broadens to GLOBAL. The
    bootstrap module avoids those names for exactly this reason; keep it that
    way when adding files.
  * The member carries no marker deselection, because the bootstrap suite is
    pure unit evidence with no `live` or `process` cases. If one is ever added,
    it must be declared here -- an undeclared marked test would be dropped by a
    substituting run and silently attested as passed.
"""

from __future__ import annotations

from .contracts import (
    SCHEMA_VERSION,
    EdgeQuality,
    EvidenceFamily,
    EvidenceMember,
    MemberDerivation,
    MemberRole,
)

PYTEST_PROVIDER = "pytest"

BOOTSTRAP_OWNER = "EC.Bootstrap"

# The one path prefix the boundary owns. Trailing slash: `owner_for_path` does a
# plain `startswith`, and without it a sibling `Gepetto/EC/bootstrapper/` would
# be silently claimed by this owner.
BOOTSTRAP_PREFIX = "Gepetto/EC/bootstrap/"

# The module root, used as the member selector. Deliberately the whole tree and
# not `.../tests`: a suite added in a future subpackage is then covered without
# a catalog edit, which is the property `complete=True` rests on.
BOOTSTRAP_ROOT = "Gepetto/EC/bootstrap"

BOOTSTRAP_FAMILY_IDS: tuple[str, ...] = ("ec_bootstrap.start_decision_core",)


def bootstrap_families() -> tuple[EvidenceFamily, ...]:
    """The EC.Bootstrap-owned Family set."""
    return (
        EvidenceFamily(
            schema_version=SCHEMA_VERSION,
            id="ec_bootstrap.start_decision_core",
            property=(
                "The MainHost bootstrap turns service facts, preflight results and "
                "injected observations into a deterministic, classified start plan: "
                "port classes, per-service actions and the campaign verdict are pure "
                "functions of their inputs, and no outcome is unexplained."
            ),
            owner=BOOTSTRAP_OWNER,
            category="start_decision_core",
            triggers=(f"{BOOTSTRAP_ROOT}/**",),
            edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
            fallback=f"OWNER:{BOOTSTRAP_OWNER}",
            semantic_proof_required=True,
            non_vacuity_required=False,
            members=(
                EvidenceMember(
                    f"pytest:{BOOTSTRAP_ROOT}",
                    PYTEST_PROVIDER,
                    MemberRole.ORACLE,
                    MemberDerivation.INDEPENDENT,
                ),
            ),
        ),
    )
