"""Runtime-launch profile routes: the profile listing with derived deploy
state, its Registry-only change token, and whole-bundle redeploy for one
client.
"""

from __future__ import annotations

import json
import logging
import re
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
from .models import ProfilesTokenResponse

if TYPE_CHECKING:
    from os_organism.EC.registry.store import RegistryStore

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
    """Inject (or reset) the RuntimeManager this router uses.

    Two callers need it: `POST /api/profiles/deploy` claims the operation slot
    through it, and `GET /api/profiles` derives deploy state through it.
    Called from service.py during startup.
    """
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

def _unique_fields(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("ambiguous snapshot")
    return result


def _assessment_rows(path, instance):
    """Read one display generation. Never infer assignment from its contents."""
    limit = 256 * 1024
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError("snapshot unavailable")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("snapshot too large")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
    if (not isinstance(data, dict) or set(data) != {"schema_version", "instance", "candidates"}
            or type(data["schema_version"]) is not int or data["schema_version"] != 1
            or data["instance"] != instance):
        raise ValueError("wrong snapshot")
    rows = data["candidates"]
    if not isinstance(rows, list) or len(rows) > 64:
        raise ValueError("invalid candidate list")
    previous = ""
    labels = set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {
            "device", "runtime", "runtime_profile_id", "runtime_version",
            "profile_revision", "display_name", "status",
        } or not all(isinstance(v, str) and v.strip() and v.isprintable() for v in row.values())):
            raise ValueError("invalid candidate")
        key = row["runtime_profile_id"].casefold()
        label = row["device"].casefold(), row["runtime"], row["display_name"].casefold()
        if (key <= previous or label in labels or row["runtime"] not in {"vllm", "tensorrt"}
                or row["status"] not in {"unqualified", "failed", "qualified"}
                or not re.fullmatch("[a-f0-9]{64}", row["profile_revision"])
                or not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,126}", row[k])
                           for k in ("device", "runtime_profile_id"))
                or not re.fullmatch(r"v?\d+(?:\.\d+)+(?:[-+._]?[A-Za-z0-9][A-Za-z0-9_.+-]*)?",
                                    row["runtime_version"])):
            raise ValueError("ambiguous or invalid candidate")
        previous = key
        labels.add(label)
    return rows


def trial_projection():
    from .routes import assessment_snapshot

    return _assessment_rows(*assessment_snapshot())


@router.get("/profiles/assessment", include_in_schema=False)
def assessment_candidates():
    """Launcher-only projection. No boot, token or productive inventory dependency."""
    from fastapi.responses import JSONResponse

    try:
        rows = trial_projection()
    except (OSError, ValueError, RuntimeError, OverflowError):
        rows = None
    return JSONResponse(rows, headers={"Cache-Control": "no-store"})


@router.get("/profiles", response_model=List[RuntimeProfileDTO])
async def get_profiles() -> List[RuntimeProfileDTO]:
    """List runtime-launch profiles as RuntimeProfileDTO.

    Ollama is excluded: it runs as an always-on Agent service whose model list
    comes from the Agent, and it carries no KV-cache or context surface, so it
    has no RuntimeProfileDTO projection. What remains is what the panel can
    actually start and stop.

    DEPLOY STATE IS DERIVED HERE, per request and never stored.
    `get_profile_deploy_states` issues exactly ONE agent read per agent URL for
    the whole listing — not one per profile — bounded by the 3.0 s inventory
    budget. That budget is a ceiling on the answer, not a condition for it: the
    reader is total, so an agent that does not reply in time yields
    `UNVERIFIED / AGENT_UNREACHABLE` for every profile of that device and this
    listing still returns 200.

    THE TWO PROFILE LISTS STAY SEPARATE. This route still reads RAW Registry
    rows, and the derivation is a lookup beside them — never a filter over
    them. That is what keeps AC4 true: a row that cannot be generated or
    cannot be projected is STILL LISTED, carrying `NOT_GENERATABLE` and the
    field that names the problem. A listing built from the manager's projected
    profiles would drop exactly the rows the operator most needs to see.

    A row the derivation did not cover answers `null` on both deploy fields —
    an always-on runtime, or a row that left the Registry between the two
    reads. `null` is "no deploy axis here", never "unknown"; `UNVERIFIED` is
    how not-knowing is said.

    Errors:
    - 503: the Router has no Registry store, or no runtime manager to derive
      deploy state with. A listing that silently dropped the deploy axis
      because the manager was missing would be indistinguishable from a
      Registry full of always-on rows.
    """
    store = _get_store()
    manager = _get_manager()

    instances = store.list_instances()
    verdicts = await manager.get_profile_deploy_states()

    result: List[RuntimeProfileDTO] = []
    for inst in instances:
        if inst.runtime == "ollama":
            continue
        result.append(
            runtime_instance_to_profile_dto(
                inst, verdicts.get(inst.runtime_profile_id)
            )
        )

    return result


# =============================================================================
# GET /api/profiles/token — "has anything changed?", at Registry cost
# =============================================================================
#
# Registered BEFORE the parameterless listing above is irrelevant — the paths
# are distinct — but it is placed here, next to it, because the two answer the
# same question at two prices and a reader must see that choice in one place.

#: Domain separator for the digest below. A row id may not contain a tab or a
#: newline, so no two different row sets can serialise to the same string.
_TOKEN_FIELD_SEP = "\t"
_TOKEN_ROW_SEP = "\n"


def _profiles_token(instances) -> str:
    """Digest the identity and mtime of every row, in a stable order.

    OVER `runtime_profile_id` + `last_updated`, and nothing else. Those two
    cover every change a sanctioned writer can make: `add-instance` and
    `delete-instance` move the id set, and `update_instance` stamps
    `last_updated` on every write it performs (it sets the column itself when
    the caller did not). Digesting the whole row instead would cost a
    `profile_revision` per row for the one case this does not catch — a column
    edited by something that is not a sanctioned writer — which is not a case
    the operator surface is entitled to assume happens.

    Sorted here rather than trusted from the store: `list_instances` orders by
    id today, and a token whose value depended on that staying true would break
    silently the day a caller passes a differently-ordered sequence.
    """
    import hashlib

    payload = _TOKEN_ROW_SEP.join(
        f"{inst.runtime_profile_id}{_TOKEN_FIELD_SEP}{inst.last_updated or ''}"
        for inst in sorted(instances, key=lambda i: i.runtime_profile_id)
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@router.get("/profiles/token", response_model=ProfilesTokenResponse)
async def get_profiles_token() -> ProfilesTokenResponse:
    """A change token for the profile listing. ONE Registry read, NO device.

    THE ABSENCE OF A DEVICE READ IS THE CONTRACT, not an optimisation. This
    route exists so the UI can ask "should I refetch?" as often as it likes;
    the moment it consulted an agent it would be `/api/profiles` with extra
    steps, and the 3.0 s inventory budget would be on a timer.

    It therefore needs NO RuntimeManager and asks for none — a deploy state is
    a statement about a device, and this route makes no statement about any
    device. It answers 503 for a missing Registry store alone.

    THE TOKEN IS NOT A LISTING AND NOT A SUBSTITUTE FOR ONE. It says only
    whether the rows moved. Everything the operator reads — deploy state,
    readiness, which column a refusal names — still comes from `/api/profiles`,
    which still pays for the device read that makes those answers true.

    Errors:
    - 503: no Registry store. There is no honest token for a Registry this
      Router cannot read, and an empty-set digest is a real value that would
      read as "seven rows became zero".
    """
    instances = _get_store().list_instances()
    return ProfilesTokenResponse(
        token=_profiles_token(instances),
        profile_count=len(instances),
    )


# =============================================================================
# POST /api/profiles/deploy — redeploy one client's whole profile bundle
# =============================================================================
#
# PRECONDITION F152-05: this is an unauthenticated control action that reaches
# a device over ssh. It is safe only because the Router's control surface is
# LOOPBACK-ONLY — `services.router.host` and `services.caddy.host` are both
# `127.0.0.1` (`os_organism/config/runtime.json`), and no tunnel or external
# ingress reaches `/api/*`. Binding the Router or Caddy to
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
    would need a polling surface to carry the outcome (a new DTO and a UI
    decision); without one the outcome would live in a log line nobody reads.
    The work is BOUNDED by `RemoteBudget`
    (60 s transfer + 180 s activate per client, one client here), and it runs
    OFF the event loop, so holding the request open costs this caller its wait
    and costs the Router nothing.

    ENTERS THROUGH `EC.profiles.reconcile_client_bundle` — ONE call, and
    deliberately nothing below it. Loading the bindings, classifying what the
    loader raises, opening the store and reaching `reconcile_all` (never
    `reconcile_client`, which does not pass the state-root authority gate) are
    all that package's composition: binding resolution and `device_agents`'
    failure vocabulary do not belong inside an HTTP layer.
    What is left here is what an API layer is for: turn a typed outcome into a
    status code and a body.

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
    from os_organism.EC.profiles import BundleRefusal, reconcile_client_bundle

    manager = _get_manager()
    client_id = request.client_id

    # The DB PATH, not the store. A `sqlite3` connection belongs to the thread
    # that made it, and the bundle reconcile below runs in a worker thread —
    # handing it this module's injected connection raises "SQLite objects
    # created in a thread can only be used in that same thread", in production
    # exactly as in a test. `reconcile_client_bundle` opens its own connection
    # to the same file, which is what every other out-of-process reconcile
    # entry already does.
    db_path = _get_store().db_path

    def work():
        """The blocking bundle reconcile. In a worker thread, never the loop."""
        return reconcile_client_bundle(
            db_path=db_path, client_id=client_id, deploy=_deploy_port,
        )

    try:
        outcome = await manager.run_exclusive(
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

    if outcome.refusal is BundleRefusal.BINDING_FILE_UNREADABLE:
        # A malformed binding file is a real fault and the reconciler would
        # raise on it. Reported as a refusal rather than a 500: the operator
        # asked a question and is owed a classified answer.
        raise HTTPException(
            status_code=503,
            detail={
                "error": "binding_error",
                "client_id": client_id,
                "message": outcome.detail,
            },
        )

    response = _response(client_id, outcome.sync)
    logger.info(
        "Deploy for client %s: %s (%s)",
        client_id, response.status,
        ", ".join(f"{leg.client_id}={leg.status}" for leg in response.clients)
        or "no legs",
    )
    return response
