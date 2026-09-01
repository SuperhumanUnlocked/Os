# ---
# Header_Standard: "V1.4"
# Title: "EC Capability Evidence Families"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.E3.CapabilityCatalog"
# FilePath: "Gepetto/E3/quality/catalog_capabilities.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "One prefix-triggered, directory-selecting Family per registered capability - Registry, Router and runtime Config - each backed by a measured two-directional partition, so an ordinary edit inside one plans bounded instead of falling back to GLOBAL."
# DocID: "bl138-e3-capability-catalog-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityContracts"]
# DependsOn: []
# ---

"""The registered EC capability Families — three, deliberately.

`Gepetto/EC/registry/`, `Gepetto/EC/router/` and `Gepetto/config/` matched no
owner boundary and no Family, so every change inside them planned
`UNMAPPED_CHANGED_PATH` -> GLOBAL. AP-1 measured 40, 41 and 14 tracked paths and
244, 195 and 80 collected nodes behind that fallback; BL-139 paid it on almost
every AP. This module is the registration that ends it.

**Why one Family per capability.** The boundary selects every Family it blocks
on together, so splitting a capability into several Families would multiply
Families without changing one test that executes. Smallest sufficient set is
therefore one each — the same argument `catalog_bootstrap.py` records, and the
same shape: a prefix trigger and a member that selects the module root.

**Why the completeness is structural rather than enumerated.** The trigger is a
prefix and the member selects the directory, so a module or test added under one
of these prefixes later is both triggered and executed the day it lands — with
no catalog edit, and therefore no `CATALOG_CHANGE` broadening for the next AP in
that capability. Enumerating files would have made `complete=True` a claim that
decays silently on the first new file.

**These boundaries are separate on purpose.** One `EC` boundary over all three
would contain a Registry change by running the Router and Config suites too,
which is the cost this registration exists to remove. EC is a set of bounded
capabilities, never one boundary.

Three known limits, all deliberate and all fail-closed:

  * A prefix trigger can never satisfy the planner's introduced-completeness
    check, which demands an exact trigger. A NEW file under one of these
    prefixes whose path is also *structural* (an `adapter`/`adapters`,
    `contract`/`contracts`, `provider`/`providers` or `route`/`routes` path
    component, or a stem ending in `_adapter`/`_contract`/`_provider`/`_route`)
    still broadens to GLOBAL. `Gepetto/EC/router/api/routes.py` is safe — the
    check reads path components and the stem, and `routes.py` matches neither —
    but a future `Gepetto/EC/router/adapters/` would not be.
  * Evidence about these capabilities that lives OUTSIDE their prefix is not
    covered by the directory member. `Gepetto/tests/test_dto_discipline.py`
    reads five Router API modules and is the reason
    `cross.ui_endpoint_dto_discipline` had to land in the same change: without
    it a Router API edit would become bounded and silently stop running the
    cross-domain DTO oracle.
  * The members carry no marker deselection, because none of the three suites
    has a `live` or `process` case. If one is ever added it must be declared
    here, or a substituting run would drop it and still attest the member.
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

REGISTRY_OWNER = "EC.Registry"
ROUTER_OWNER = "EC.Router"
CONFIG_OWNER = "Gepetto.Config"

# The one path prefix each boundary owns. Trailing slash: `owner_for_path` does a
# plain `startswith`, and without it a sibling `Gepetto/EC/routerkit/` would be
# silently claimed by this owner.
REGISTRY_PREFIX = "Gepetto/EC/registry/"
ROUTER_PREFIX = "Gepetto/EC/router/"
CONFIG_PREFIX = "Gepetto/config/"

# The module roots, used as the member selectors. Deliberately the whole tree and
# not `.../tests`: a suite added in a future subpackage is then covered without a
# catalog edit, which is the property `complete=True` rests on.
REGISTRY_ROOT = "Gepetto/EC/registry"
ROUTER_ROOT = "Gepetto/EC/router"
CONFIG_ROOT = "Gepetto/config"

CAPABILITY_FAMILY_IDS: tuple[str, ...] = (
    "config.runtime_configuration_contract",
    "ec_registry.instance_lifecycle_authority",
    "ec_router.runtime_orchestration",
)

CAPABILITY_PREFIXES: dict[str, str] = {
    REGISTRY_OWNER: REGISTRY_PREFIX,
    ROUTER_OWNER: ROUTER_PREFIX,
    CONFIG_OWNER: CONFIG_PREFIX,
}


def _capability_family(
    family_id: str, owner: str, category: str, root: str, prop: str,
) -> EvidenceFamily:
    return EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id=family_id,
        property=prop,
        owner=owner,
        category=category,
        triggers=(f"{root}/**",),
        edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
        fallback=f"OWNER:{owner}",
        semantic_proof_required=True,
        non_vacuity_required=False,
        members=(
            EvidenceMember(
                f"pytest:{root}",
                PYTEST_PROVIDER,
                MemberRole.ORACLE,
                MemberDerivation.INDEPENDENT,
            ),
        ),
    )


def capability_families() -> tuple[EvidenceFamily, ...]:
    """The registered EC capability Family set."""
    return (
        _capability_family(
            "ec_registry.instance_lifecycle_authority",
            REGISTRY_OWNER,
            "instance_lifecycle_authority",
            REGISTRY_ROOT,
            "The Registry is the single enforcing writer of runtime instance "
            "identity and lifecycle status: membership, transitions, idempotency "
            "and the RUNNING endpoint invariant hold for every write, and the "
            "schema its migrations produce is the one its stores read.",
        ),
        _capability_family(
            "ec_router.runtime_orchestration",
            ROUTER_OWNER,
            "runtime_orchestration",
            ROUTER_ROOT,
            "The Router turns runtime configuration and API requests into "
            "deterministic orchestration decisions: profile resolution, launch "
            "and stop transitions, health projection and the UI-facing DTOs it "
            "returns are pure functions of configuration and observed state.",
        ),
        _capability_family(
            "config.runtime_configuration_contract",
            CONFIG_OWNER,
            "runtime_configuration_contract",
            CONFIG_ROOT,
            "Runtime configuration loading obeys declared precedence, validates "
            "against its schema, and resolves every declared environment key to "
            "one value or a refusal - never to a silent default.",
        ),
    )
