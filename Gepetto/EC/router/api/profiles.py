"""
---
Header_Standard: "V1.4"
Title: "S2 Profiles API — /api/profiles"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.Router.API.Profiles"
FilePath: "Gepetto/EC/router/api/profiles.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  GET /api/profiles — list of RuntimeProfileDTO for the runtime-launch UI.
  Distinct from /api/heavy/profiles, which keeps the HeavyProfileResponse
  contract for its existing consumers.
DocID: "api-profiles-001"
Visibility: "Visible"
Calls:
  - "Gepetto.EC.Registry.Store"
  - "Gepetto.EC.Router.Dtos.Ui.Factory"
DependsOn:
  - "pip:fastapi"
---

"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, List, Optional

from fastapi import APIRouter, HTTPException

from ..config.runtimes_schema import (
    ClientDeployLeg,
    ClientDeployRequest,
    ClientDeployResponse,
)
from ..core.runtime_manager import OperationInProgress
from ..dtos.ui import RuntimeProfileDTO
from ..dtos.ui.factory import runtime_instance_to_profile_dto

if TYPE_CHECKING:
    from Gepetto.EC.registry.store import RegistryStore

logger = logging.getLogger(__name__)


router = APIRouter(prefix="/api", tags=["profiles"])


_registry_store: Optional["RegistryStore"] = None


def set_registry_store(store: Optional["RegistryStore"]) -> None:
    """Inject (or reset) the RegistryStore for this router module.

    Called from service.py during startup. Tests pass ``None`` to reset
    the module-level reference between cases.
    """
    global _registry_store
    _registry_store = store
    if store is None:
        logger.info("RegistryStore cleared from Profiles API")
    else:
        logger.info("RegistryStore injected into Profiles API")


_runtime_manager = None


def set_runtime_manager(manager) -> None:
    """Inject (or reset) the RuntimeManager this router uses for the operation
    slot. Called from service.py during startup."""
    global _runtime_manager
    _runtime_manager = manager


def _get_manager():
    """Return the injected RuntimeManager or raise 503."""
    if _runtime_manager is None:
        raise HTTPException(
            status_code=503,
            detail="RuntimeManager not initialized",
        )
    return _runtime_manager


def _get_store() -> "RegistryStore":
    """Return the injected RegistryStore or raise 503."""
    if _registry_store is None:
        raise HTTPException(
            status_code=503,
            detail="RegistryStore not initialized",
        )
    return _registry_store


# =============================================================================
# GET /api/profiles
# =============================================================================

@router.get("/profiles", response_model=List[RuntimeProfileDTO])
async def get_profiles() -> List[RuntimeProfileDTO]:
    """List runtime-launch profiles as RuntimeProfileDTO.

    Ollama is excluded: it runs as an always-on Agent service whose model list
    comes from the Agent, and it carries no KV-cache or context surface, so it
    has no RuntimeProfileDTO projection. What remains is what the panel can
    actually start and stop.
    """
    store = _get_store()
    instances = store.list_instances()

    result: List[RuntimeProfileDTO] = []
    for inst in instances:
        if inst.runtime == "ollama":
            continue
        result.append(runtime_instance_to_profile_dto(inst))

    return result


# =============================================================================
# POST /api/profiles/deploy — redeploy one client's whole profile bundle (D6)
# =============================================================================
#
# PRECONDITION F152-05: this is an unauthenticated control action that reaches
# a device over ssh. It is safe only because the Router's control surface is
# LOOPBACK-ONLY — `services.router.host` and `services.caddy.host` are both
# `127.0.0.1` (`Gepetto/config/runtime.json`), and no tunnel or external
# ingress reaches `/api/*` (BL-152 AP-3B-0 Q2). Binding the Router or Caddy to
# anything else makes this route reachable by anything that can open a socket
# to the host, and nothing in the Router stands in front of it.

#: Test seam for the deploy PORT. `None` means the real
#: `device_agents.deploy.ops.deploy_profiles`, which opens ssh to a device.
#:
#: Injected rather than patched so a test states its intent: every test module
#: that touches this route replaces it, and `TestTheDeployRouteCannotReachADevice`
#: fails the suite if one does not.
_deploy_port = None


def set_deploy_port(port) -> None:
    """Inject (or reset with ``None``) the deploy port used by this route."""
    global _deploy_port
    _deploy_port = port
    logger.info(
        "Deploy port %s in Profiles API",
        "cleared" if port is None else "injected",
    )


def _leg(result) -> "ClientDeployLeg":
    return ClientDeployLeg(
        client_id=result.client_id,
        status=result.status.value,
        profile_bundle_id=result.profile_bundle_id,
        profile_ids=list(result.profile_ids),
        refusals=list(result.refusals),
        phase=result.phase,
        detail=result.detail,
    )


def _response(client_id: str, sync) -> "ClientDeployResponse":
    """The reconciler's verdict, carried verbatim.

    `ok` is the reconciler's own `converged` reading of every leg, not a
    second judgement: the Router adds nothing to what the deploy port
    observed, and a status this layer re-decided would be a second opinion on
    a fact only that layer witnessed.
    """
    legs = [_leg(result) for result in sync.clients]
    return ClientDeployResponse(
        ok=bool(legs) and all(
            result.status.converged for result in sync.clients
        ),
        client_id=client_id,
        status=sync.status.value,
        message=sync.message or "",
        clients=legs,
    )


@router.post("/profiles/deploy", response_model=ClientDeployResponse)
async def deploy_client_profiles(
    request: ClientDeployRequest,
) -> "ClientDeployResponse":
    """Re-run reconcile for ONE client, redeploying its WHOLE profile bundle.

    SCOPE. There is no single-profile deploy and this is not one. The
    reconciler generates the client's COMPLETE desired release and hands it to
    the deploy port as one immutable bundle — that is how a profile deleted
    from the Registry actually leaves the device — so the unit of this route
    is the client, never a profile. The response says so in `scope`.

    SYNCHRONOUS, deliberately. The caller is an operator who asked whether the
    device now has what the Registry says, and the answer is the point. A 202
    would need a polling surface to carry the outcome, which is a new DTO and
    a UI decision that belongs to AP-4 — and until it existed the outcome
    would live in a log line nobody reads, which is precisely the failure this
    BL has spent three WOs removing. The work is BOUNDED by `RemoteBudget`
    (60 s transfer + 180 s activate per client, one client here), and it runs
    OFF the event loop, so holding the request open costs this caller its wait
    and costs the Router nothing.

    ENTERS THROUGH `reconcile_all`, never `reconcile_client` and never `ops`
    directly. That is not a stylistic preference: the F152-01B authority gate
    — *are these rows the Registry of the active state root?* — sits at the
    top of `reconcile_all`, and `reconcile_client` does not pass it. The
    per-device single-flight (AP-3B-1) applies underneath either way.

    EXCLUSIVE with Heavy start and stop through the one operation slot, held
    for the entire reconcile. While this runs, `/api/heavy/load` and `/stop`
    refuse as for any operation in progress; during a load or stop, this
    refuses 409.

    Errors:
    - 409: another operation is in progress
    - 503: the Router has no Registry store or no runtime manager
    - 500 is NOT how a refusal is reported: an unknown client, an absent
      binding and a non-authoritative Registry are all TYPED outcomes in the
      200 body (`UNBOUND`, `NOT_STATE_ROOT_REGISTRY`, ...), because they are
      answers rather than faults.
    """
    from Gepetto.EC.device_agents.deploy.binding import BindingError
    from Gepetto.EC.profiles.reconcile import load_bindings_or_empty, reconcile_all

    manager = _get_manager()
    client_id = request.client_id

    # The DB PATH, not the store. A `sqlite3` connection belongs to the thread
    # that made it, and the reconcile below runs in a worker thread — handing
    # it this module's injected connection raises
    # "SQLite objects created in a thread can only be used in that same
    # thread", in production exactly as in a test. So the work opens its own
    # connection to the same file, which is what every other out-of-process
    # reconcile entry already does.
    db_path = _get_store().db_path

    try:
        bindings = load_bindings_or_empty()
    except BindingError as e:
        # A malformed binding file is a real fault and the reconciler would
        # raise on it. Reported as a refusal rather than a 500: the operator
        # asked a question and is owed a classified answer.
        raise HTTPException(
            status_code=503,
            detail={
                "error": "binding_error",
                "client_id": client_id,
                "message": str(e),
            },
        ) from e

    def work():
        """The blocking reconcile. Runs in a worker thread, never on the loop.

        Opens its own read connection for the reason above, and closes it with
        the `with`: a connection left open in a pool thread outlives the
        request that needed it.
        """
        from Gepetto.EC.registry.store import RegistryStore

        with RegistryStore(db_path) as thread_store:
            return reconcile_all(
                store=thread_store,
                bindings=bindings,
                clients={client_id},
                deploy=_deploy_port,
            )

    try:
        sync = await manager.run_exclusive(
            f"deploy client {client_id}", work
        )
    except OperationInProgress as e:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "operation_in_progress",
                "client_id": client_id,
                "message": str(e),
            },
        ) from e

    response = _response(client_id, sync)
    logger.info(
        "Deploy for client %s: %s (%s)",
        client_id, response.status,
        ", ".join(f"{leg.client_id}={leg.status}" for leg in response.clients)
        or "no legs",
    )
    return response
