"""One idempotent reconciler, called from three places.

The post-commit Registry trigger, the productive startup campaign and an
explicit operator `reconcile` all enter here. That is the point of the
design: three entry points and one convergence rule, so a profile cannot be
deployed one way by a write and another way by a recovery run.

**What a reconciliation is.** For one client: read its productive rows, generate
the COMPLETE desired artefact set from them, and hand that set to the deploy
port. Not a diff, not an incremental patch — a complete immutable release is
what closes ADD, UPDATE, DELETE, client-move and orphan cases with one
mechanism. A profile deleted from the Registry disappears from the next release
because it was never generated into it, not because anything computed a
deletion.

**The universe** is `bindings ∪ EC clients`, and the two halves fail
differently:

    binding, no EC rows   a real device that should be serving nothing.
                          It gets an EMPTY release, which is a complete
                          release with zero files — and deploying it
                          is how a decommissioned client's last profile
                          actually leaves the device.
    EC rows, no binding   UNBOUND. The profiles are real; this machine has
                          no deployment configured for them. Not an error,
                          and emphatically not a remote call.
    MK only               not a case at all. MK knows clients that have
                          neither profiles nor a deployment; reconciling
                          them would be answering a question nobody asked.

**Fail-closed on the release root.** A remote mutation happens only when
`is_production_root()` says this code runs from a materialized release (a
valid, non-rehearsal `release.json` beside it, no `.git` at or above it, the release its
ProdRoot's `current` names, the state root outside it) AND
`productive_root_problem()` finds its configured state root an existing
directory with a valid marker of its own -- the deploy gate's rule, so a
`--db` outside the state root cannot reach a device from an unmarked root.
Nothing overrides it: `--allow-dev-root` is accepted and has no effect. A
dev lane holds test rows; without this gate, running the suite could deploy
them to a real device.

**Checked first at every entry**: the operator CLI
(`__main__.cmd_reconcile`), the service entry `reconcile_client_bundle` and
the write hook ask `production_refusal()` before any binding read, store
open or Agent call; the per-leg check in `reconcile_client` stays as the
backstop for a caller that enters `reconcile_all` directly.

**Sequential, with a finite budget per client.** Current scope is one Agent.
No scheduler, no concurrency: clients are processed in sorted order and
a client that times out is classified and the run continues. The alternative —
stopping at the first unreachable device — would let one offline machine block
every other client's convergence.
"""
from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from os_organism.EC.profiles.contracts import (
    PROVISIONABLE_FIELDS,
    BundleRefusal,
    ClientBundleOutcome,
    ClientSyncResult,
    ClientSyncStatus,
    ProfileChange,
    ProfileSyncResult,
    ProfileSyncStatus,
)

logger = logging.getLogger(__name__)

# Ollama rows are not launched from a generated Spec: they are pulled and served
# by the Ollama daemon itself, so they carry none of the fields an emitter needs
# and belong to no profile release. Excluded here rather than left to refuse in
# the generator, because a refusal would read as missing evidence when the row is
# simply not this mechanism's business.
_EXCLUDED_RUNTIMES = frozenset({"ollama"})

# Aggregate precedence, worst first (F3 + D8). A run is described by its most
# actionable outcome, not by a count: an operator who must fix a refusal is not
# helped by hearing that four other clients were fine.
_PRECONDITION_FAILURES = frozenset({
    ClientSyncStatus.REFUSED,
    # Remote, but semantic rather than unavailable: the release itself did not
    # validate, or a rollback did not complete. Neither is fixed by retrying
    # later, which is what DEGRADED implies, so neither belongs there.
    ClientSyncStatus.ACTIVATION_REFUSED,
    ClientSyncStatus.INVALID_RELEASE_ROLLED_BACK,
    ClientSyncStatus.ROLLBACK_FAILED,
    ClientSyncStatus.FAILED,
})
_DEGRADING = frozenset({
    ClientSyncStatus.UNREACHABLE,
    ClientSyncStatus.ACTIVATION_UNVERIFIED,
    ClientSyncStatus.DEPLOYMENT_BUSY,
    # Degrading, not a precondition failure: a host that
    # has not been provisioned yet is the NORMAL state of a fresh MainHost, and
    # exit 3 would fail its first boot on the one condition a first boot is
    # guaranteed to have. The operator still has work to do -- the run says so,
    # per profile and per field -- but it is provisioning work, not a repair.
    ClientSyncStatus.PROVISIONING_REQUIRED,
    # Degrading, not a precondition failure,
    # because the guard HELD: nothing was deployed, nothing is corrupt, and the
    # code running from a checkout rather than a release root is the permanent
    # and correct condition of every dev host. Exit 3 here meant every dev host with a binding failed
    # to start, which is a guard punishing the situation it exists to protect.
    #
    # The CLI keeps exit 3 for REFUSED and binding errors: those say the
    # desired state cannot be produced, which no amount of waiting fixes.
    ClientSyncStatus.NOT_PRODUCTION_ROOT,
    # Degrading for NOT_PRODUCTION_ROOT's reason rather than
    # PROVISIONING_REQUIRED's: the guard HELD. Nothing generated, nothing
    # deployed, no device can diverge. A row staged by `add-instance` and not
    # yet completed is the NORMAL intermediate state of the two-step write
    # path, and as a precondition failure it made ONE such row exit 3 on the
    # next MainHost start and spawn nothing — a boot refusing over work
    # nobody had started yet.
    ClientSyncStatus.PROFILE_COMPLETION_REQUIRED,
    # Degrading for exactly NOT_PRODUCTION_ROOT's reason: the guard
    # HELD, nothing was generated, nothing was deployed and nothing is corrupt.
    # Writing to a database that is not the state root's Registry is also the
    # NORMAL condition of every test and every copy, so a precondition failure
    # here would make exit 3 the ordinary outcome of ordinary work.
    ClientSyncStatus.NOT_STATE_ROOT_REGISTRY,
    # Someone else is converging this device right now. Retrying later is
    # precisely the right advice, which is what DEGRADED means.
    ClientSyncStatus.DEPLOY_IN_PROGRESS,
})

# The generator's codes for "this column is NULL and I need it". The only
# refusal codes that can ever be provisioning rather than a real evidence gap.
#
# `SCRIPT_NAME_NULL` is the lifecycle-script half: the
# generator refuses a row whose `start_script` / `stop_script` does not name
# the artefact it writes, and an EMPTY such column is the normal state of a
# Registry restored from the public baseline. Its sibling
# `SCRIPT_NAME_MISMATCH` -- the column is filled and wrong -- is deliberately
# absent: nothing about the host is missing there, so provisioning is the
# wrong advice and the client stays REFUSED.
#
# Spelled as literals rather than imported, like the code above it: this
# module reads refusals duck-typed and takes no import edge on the generator
# to hold a string.
_REQUIRED_FIELD_NULL = "REQUIRED_FIELD_NULL"
_SCRIPT_NAME_NULL = "SCRIPT_NAME_NULL"
_PROVISIONABLE_CODES = frozenset({_REQUIRED_FIELD_NULL, _SCRIPT_NAME_NULL})


# What every production-predicate (D1) refusal says, wherever it is asked.
NOT_PRODUCTION_DETAIL = (
    "not the active production release (no valid non-rehearsal release.json "
    "beside the code, a .git at or above it, a ProdRoot whose `current` names "
    "another release, or the state root inside it); refusing to mutate a "
    "device -- nothing overrides this"
)


# BL-203 F203-08: the active production release whose configured state root is
# absent, unmarked or carries an invalid marker. The spelling of
# `state_root.UNMARKED_PRODUCTION_ROOT` and of the deploy gate
# (`device_agents/deploy/binding.production_refusal`), held here as a literal.
UNMARKED_PRODUCTION_ROOT = "UNMARKED_PRODUCTION_ROOT"


def production_refusal(is_production: Optional[Callable[[], bool]] = None) -> Optional[str]:
    """D1 at an entry: ``None`` when this code may mutate a device, else why not.

    Two questions, in order, the deploy gate's own: is this code the active
    production release (`persistence.state_root.is_production_root`; refusal
    `NOT_PRODUCTION_DETAIL`), and may it use its configured state root
    (`state_root.productive_root_problem`; refusal
    ``UNMARKED_PRODUCTION_ROOT: <problem>``, a check that raises refusing
    too). Without the second, `--db` outside the state root and a binding file
    in an unmarked root still reached a device and its deploy lock.

    Both are imported at the call so importing this module resolves nothing;
    `is_production` is the test seam the per-leg check already had and
    replaces the first question only. Asked FIRST by every entry, before a
    binding read, a store open or an Agent call. Nothing overrides it.
    """
    from os_organism.persistence.state_root import (
        is_production_root,
        productive_root_problem,
    )

    if not (is_production or is_production_root)():
        return NOT_PRODUCTION_DETAIL
    try:
        problem = productive_root_problem()
    except Exception as exc:  # noqa: BLE001 - a failed check refuses, never deploys
        problem = f"the state root check failed ({type(exc).__name__}: {exc})"
    if problem is None:
        return None
    return (
        f"{UNMARKED_PRODUCTION_ROOT}: {problem}; refusing to mutate a device "
        "-- nothing overrides this"
    )


def not_production_sync(clients: Any = (), detail: Optional[str] = None) -> ProfileSyncResult:
    """The run a D1 refusal reports: every named client NOT_PRODUCTION_ROOT.

    `detail` is the refusal `production_refusal` returned; left out (the
    operator CLI, which only tests it for None), it is asked again with the
    real predicates. Both refusals keep the leg status and degrading class
    `reconcile_client` has always returned -- the guard held, nothing was
    deployed -- so the CLI exits 2 and the boot campaign stays tolerant (a
    warning, never a failed start); the detail says which rule refused. No
    client universe is computed -- that would need the binding file and the
    Registry -- so the operator CLI names none and says so in the message.
    """
    if detail is None:
        detail = production_refusal() or NOT_PRODUCTION_DETAIL
    results = tuple(
        ClientSyncResult(
            client_id=client_id,
            status=ClientSyncStatus.NOT_PRODUCTION_ROOT,
            detail=detail,
        )
        for client_id in sorted(clients)
    )
    return ProfileSyncResult(
        status=ProfileSyncStatus.DEGRADED,
        per_client={r.client_id: r.status for r in results},
        message=(
            f"{ProfileSyncStatus.DEGRADED.value}: "
            f"{ClientSyncStatus.NOT_PRODUCTION_ROOT.value}: {detail}; "
            "no binding read, no Registry opened, no device contacted"
        ),
        clients=results,
    )


def classify_refusals(refusals: Any) -> tuple[ClientSyncStatus, tuple[str, ...]]:
    """Split a refused release into "not provisioned yet" and "not evidenced".

    THE CODE decides whether this is a defect; THE FIELDS decide whose job it
    is to fix. Two independent questions, asked in that order:

      every code is `REQUIRED_FIELD_NULL` / `SCRIPT_NAME_NULL`
        -> nothing is WRONG, something is merely ABSENT. Degrading.
           every missing field in `PROVISIONABLE_FIELDS`  PROVISIONING_REQUIRED
           otherwise                                 PROFILE_COMPLETION_REQUIRED
      any other code
        -> an unsupported runtime, a name collision, or a script column
           filled with the WRONG name, is a defect, not an absence. REFUSED,
           and it stays REFUSED when mixed with absences: one defect is
           enough, because the release it describes will not improve on its
           own.

    The field split is advice, not severity. `PROVISIONABLE_FIELDS` are the
    per-host facts nobody can know before a host exists, so "provision this
    host" is the action; anything else is a column of the row itself, so
    "finish the row" is. Telling an operator to provision a host when what is
    missing is a `dtype` sends them to the wrong machine.

    Both degrading statuses are all-or-nothing per CLIENT, matching the
    release they describe: a release is complete or it is not, and a client
    two thirds provisioned still deploys nothing.

    Returns the status and the per-profile report lines. A provisioning line
    names the fields -- the status already says they were NULL, and repeating
    the code in every line buries the one thing the operator has to go and
    set. When the refusal knows the value the column must hold, the line
    carries it: for a lifecycle script the operator is not choosing a name,
    they are copying the one the generator already derived. That string comes
    from the refusal's own `expected`, never from a second derivation here --
    `Emitter.lifecycle_scripts` is the one authority on what a generated file
    is called, and this module must not grow a private copy of the rule.
    """
    missing: set[str] = set()
    absences_only = True
    for item in refusals:
        fields = tuple(getattr(item, "missing_fields", ()) or ())
        if getattr(item, "code", "") not in _PROVISIONABLE_CODES or not fields:
            absences_only = False
        missing.update(fields)

    if absences_only and missing:
        status = (
            ClientSyncStatus.PROVISIONING_REQUIRED
            if missing <= PROVISIONABLE_FIELDS
            else ClientSyncStatus.PROFILE_COMPLETION_REQUIRED
        )
        # One line shape for both: the operator needs the row and the columns,
        # and the status above already said which machine to go to.
        return status, tuple(
            f"{item.runtime_profile_id}: {', '.join(item.missing_fields)}"
            + (f" (expected '{item.expected}')"
               if getattr(item, "expected", "") else "")
            for item in refusals
        )

    return ClientSyncStatus.REFUSED, tuple(
        f"{item.runtime_profile_id}: {item.code}"
        + (f" ({', '.join(item.missing_fields)})"
           if getattr(item, "missing_fields", None) else "")
        for item in refusals
    )


def _client_rows(store: Any, client_id: str) -> list[Any]:
    """This client's productive, generator-eligible rows, in a stable order."""
    return sorted(
        (
            row for row in store.list_instances()
            if row.client_id == client_id
            and row.runtime not in _EXCLUDED_RUNTIMES
        ),
        key=lambda row: row.runtime_profile_id,
    )


def reconcile_client(
    client_id: str,
    *,
    store: Any,
    bindings: Mapping[str, Any],
    budget: Any = None,
    deploy: Optional[Callable[..., Any]] = None,
    is_production: Optional[Callable[[], bool]] = None,
) -> ClientSyncResult:
    """Converge one client, and never raise for a remote condition.

    Order is deliberate and is the reason an UNBOUND client still reports a
    `profile_bundle_id`: the release is generated FIRST, so an operator can
    see what a device would receive before there is any device to send it
    to. It also means a refusal is found on a dev lane exactly as it would
    be found in production, rather than hiding behind a missing binding.

        generate → REFUSED?  → stop, no remote call
                 → binding?  → UNBOUND
                 → root?     → NOT_PRODUCTION_ROOT
                 → deploy    → the deploy port's class, verbatim

    `deploy` and `is_production` are injected so the tests can drive every
    branch without a device and without a state-root move; production leaves
    both `None` and gets the real ports. They are imported inside the call,
    not at module scope, so importing this module costs no config resolution.

    The release lives in a temporary directory for exactly as long as the
    deploy call needs it. It is derived, reproducible from the rows, and
    identified by `profile_bundle_id`; leaving it on disk would create a
    second copy of the desired state that nothing keeps in step.
    """
    # ONE import, from the PACKAGE. Registration is the
    # generator's own business now, so a release cannot be built against a
    # half-registered emitter table — which would have produced a bundle that
    # silently omitted a whole runtime family and still looked complete.
    from os_organism.EC.registry.generator import generate_client_release

    rows = _client_rows(store, client_id)
    profile_ids = tuple(row.runtime_profile_id for row in rows)

    from os_organism.EC.device_agents.deploy import _handoff
    from os_organism.EC.registry.launch_schema import (
        CliFlagsShapeError,
        composition_for_row,
    )

    try:
        composed = any(composition_for_row(row) for row in rows)
    except CliFlagsShapeError:
        composed = False  # The generator reports malformed rows below.
    if _handoff.confirmed.get() is not None or composed:
        return _reconcile_approved(client_id, rows, bindings, store, is_production, deploy)

    if deploy is None:
        from os_organism.EC.device_agents.deploy.ops import deploy_profiles as deploy

    with tempfile.TemporaryDirectory(prefix=f"os-organism-release-{client_id}-") as tmp:
        release_dir = Path(tmp)
        release = generate_client_release(rows, release_dir, client_id=client_id)

        if release.refusals:
            # A partial release is not a release. Shipping the profiles that
            # did generate would leave the device serving a set the Registry
            # never described, and the missing one would look deleted. That
            # holds for both classes below -- neither makes a remote call.
            status, refusals = classify_refusals(release.refusals)
            logger.warning(
                "reconcile %s: %s, no remote call (%s)",
                client_id, status.value, "; ".join(refusals),
            )
            # Each status says WHERE the work is. The per-profile lines beside
            # it already name the rows and their columns, so this says only
            # what kind of work it is and, for provisioning, which columns the
            # host owns at all.
            if status is ClientSyncStatus.PROVISIONING_REQUIRED:
                detail = (
                    "awaiting per-host provisioning: "
                    + ", ".join(sorted(PROVISIONABLE_FIELDS))
                )
            elif status is ClientSyncStatus.PROFILE_COMPLETION_REQUIRED:
                detail = (
                    f"{len(refusals)} Registry row(s) are not finished; "
                    "complete the columns named above. Nothing was generated "
                    "and the device keeps what it has."
                )
            else:
                detail = f"{len(refusals)} profile(s) could not be generated"
            return ClientSyncResult(
                client_id=client_id,
                status=status,
                profile_ids=profile_ids,
                refusals=refusals,
                detail=detail,
            )

        binding = bindings.get(client_id)
        if binding is None:
            return ClientSyncResult(
                client_id=client_id,
                status=ClientSyncStatus.UNBOUND,
                profile_bundle_id=release.profile_bundle_id,
                profile_ids=profile_ids,
                detail="no deployment binding configured for this client",
            )

        refusal = production_refusal(is_production)
        if refusal is not None:
            return ClientSyncResult(
                client_id=client_id,
                status=ClientSyncStatus.NOT_PRODUCTION_ROOT,
                profile_bundle_id=release.profile_bundle_id,
                profile_ids=profile_ids,
                detail=refusal,
            )

        outcome = deploy(binding, release_dir, budget=budget)

    return ClientSyncResult(
        client_id=client_id,
        # Verbatim. The deploy port already classified what it observed, and a
        # reconciler that re-judged it would be a second opinion on a fact only
        # the port witnessed.
        status=ClientSyncStatus(outcome.status),
        profile_bundle_id=outcome.profile_bundle_id or release.profile_bundle_id,
        profile_ids=profile_ids,
        phase=outcome.phase,
        detail=outcome.detail,
    )


def _reconcile_approved(client_id, rows, bindings, store, is_production, deploy):
    """Only EC's confirmed generation can supply manifests. Never grant approval here."""
    from contextlib import nullcontext

    from os_organism.EC.device_agents.deploy import _handoff, _trial, single_flight
    from os_organism.EC.registry.store import is_state_root_registry

    try:
        binding = bindings[client_id]
        if (production_refusal(is_production) or not is_state_root_registry(store.db_path)
                or deploy is not None):
            raise PermissionError("unverified production reconciliation")
        auth = _trial._authority()
        held = _handoff.confirmed.get() is not None
        with nullcontext() if held else single_flight.single_flight(auth.machine):
            result = _handoff.converge(auth, rows, binding)
            record = _handoff.receipt(auth, rows)
            bundle = record["plan"]["order"]["expected"]["request"]["profile_bundle_id"]
        return ClientSyncResult(client_id, ClientSyncStatus(result), bundle,
                                tuple(_handoff.revisions(rows)), phase="activate")
    except Exception as error:
        return ClientSyncResult(client_id, ClientSyncStatus.FAILED,
                                detail=f"approved reconciliation requires readback ({type(error).__name__})")


def aggregate(results: tuple[ClientSyncResult, ...]) -> ProfileSyncStatus:
    """Fold per-client legs into the run's single aggregate status.

    Precedence is worst-first and deliberate: a precondition failure outranks a
    degradation because the two ask different things of the operator. DEGRADED
    means "try again when the device is back"; a refusal or a failed rollback
    means "nothing will improve until you act", and reporting the milder of the
    two on a run containing both would send someone away to wait.

    An empty run is UNCHANGED, not SYNCED: nothing was converged, so claiming a
    sync would be a claim about zero devices.
    """
    statuses = {result.status for result in results}
    if statuses & _PRECONDITION_FAILURES:
        return ProfileSyncStatus.FAILED
    if statuses & _DEGRADING:
        return ProfileSyncStatus.DEGRADED
    if ClientSyncStatus.ACTIVATED in statuses:
        return ProfileSyncStatus.SYNCED
    return ProfileSyncStatus.UNCHANGED


def reconcile_all(
    *,
    store: Any,
    bindings: Mapping[str, Any],
    budget: Any = None,
    clients: Optional[set[str]] = None,
    deploy: Optional[Callable[..., Any]] = None,
    is_production: Optional[Callable[[], bool]] = None,
    is_authoritative: Optional[Callable[[], bool]] = None,
) -> ProfileSyncResult:
    """Converge every client in the universe, sequentially, and report once.

    `clients` restricts the universe to a named subset — what the trigger hook
    passes when a write touched two clients out of six. Left `None`, the
    universe is `bindings ∪ {row.client_id}`: both halves matter, and
    taking only the EC half would never send an empty release to a device whose
    last profile was just deleted.

    Idempotent by construction, because each leg regenerates the complete
    desired set and the deploy port answers UNCHANGED when the device already
    holds that bundle id. Two runs against an unchanged world therefore report
    only UNCHANGED and UNBOUND — asserted by test, not assumed.

    AUTHORITY GATE. Asked once, here, before anything
    is generated: are these rows the Registry of the ACTIVE state root? A
    reconciliation publishes what a database says onto a real device, so the
    database it read has to be the one this host is run from. The question
    belongs to the RUN and not to a client leg — it has the same answer for
    every client, and `reconcile_client` cannot be reached with a different
    one — so it is asked where the store is bound rather than N times inside
    the loop.

    This binds EVERY entry to the rule `registry.cli` already applies at the
    write hook's composition: the hook (through `make_reconcile_hook`), the
    boot campaign's out-of-process `reconcile --all`, and the operator's
    `--db`. Before this, `python -m os_organism.EC.profiles --db <anything>
    reconcile` was unguarded, which is how a temp database published a
    one-profile bundle onto `spark-509a` during AP-1.
    """
    if is_authoritative is None:
        from os_organism.EC.registry.store import is_state_root_registry

        def _is_state_root_registry() -> bool:
            return is_state_root_registry(store.db_path)

        is_authoritative = _is_state_root_registry

    universe = set(bindings) | {
        row.client_id
        for row in store.list_instances()
        if row.client_id and row.runtime not in _EXCLUDED_RUNTIMES
    }
    if clients is not None:
        universe &= set(clients)

    if not is_authoritative():
        # Fail closed and say so per client, so the answer reads the same way
        # every other refusal does. Nothing was generated -- the guard sits
        # ahead of the loop precisely so that no release is even built from
        # rows that may not be published.
        logger.warning(
            "reconcile refused: the rows are not the Registry of the active "
            "state root; no release generated, no device contacted"
        )
        results = tuple(
            ClientSyncResult(
                client_id=client_id,
                status=ClientSyncStatus.NOT_STATE_ROOT_REGISTRY,
                detail=(
                    "the Registry read is not the database of the active "
                    "state root; converge the authoritative Registry with "
                    "`python -m os_organism.EC.profiles reconcile --all`"
                ),
            )
            for client_id in sorted(universe)
        )
        status = aggregate(results)
        return ProfileSyncResult(
            status=status,
            per_client={r.client_id: r.status for r in results},
            # Stated rather than derived from the legs: an empty universe has
            # no legs to summarise, and the refusal must be readable even
            # then -- otherwise a non-authoritative run with no clients is
            # indistinguishable from an authoritative run with nothing to do.
            message=(
                f"{ClientSyncStatus.NOT_STATE_ROOT_REGISTRY.value}: the "
                "Registry read is not the database of the active state root; "
                "nothing was generated and no device was contacted. Converge "
                "the authoritative Registry with "
                "`python -m os_organism.EC.profiles reconcile --all`"
            ),
            clients=results,
        )

    results = tuple(
        reconcile_client(
            client_id,
            store=store,
            bindings=bindings,
            budget=budget,
            deploy=deploy,
            is_production=is_production,
        )
        # Sorted so a report reads the same way twice and a diff between two
        # runs is a diff in outcomes, not in ordering.
        for client_id in sorted(universe)
    )

    status = aggregate(results)
    return ProfileSyncResult(
        status=status,
        per_client={result.client_id: result.status for result in results},
        message=_summary(status, results),
        clients=results,
    )


def _summary(status: ProfileSyncStatus, results: tuple[ClientSyncResult, ...]) -> str:
    """One line naming the aggregate and the clients that are not converged.

    Names the outliers rather than counting them: "3 of 5 ok" tells an operator
    to go looking, and the point of the message is to have already looked.
    """
    if not results:
        return "no clients in the universe (no bindings, no productive profiles)"
    outliers = [
        f"{r.client_id}={r.status.value}" for r in results
        if not r.status.converged and r.status is not ClientSyncStatus.UNBOUND
    ]
    if not outliers:
        return f"{status.value}: {len(results)} client(s), none outstanding"
    return f"{status.value}: " + ", ".join(outliers)


def make_reconcile_hook(
    *,
    store: Any,
    bindings_loader: Callable[[], Mapping[str, Any]],
    budget: Any = None,
    deploy: Optional[Callable[..., Any]] = None,
    is_production: Optional[Callable[[], bool]] = None,
    is_authoritative: Optional[Callable[[], bool]] = None,
):
    """Build the post-commit `ReconcileHook` a productive composition wires.

    The factory lives here and never in `persistence`: the hook needs a
    reconciler, a binding loader and a deploy port, and a persistence layer that
    knew about any of those would be the wrong place for all three.

    `bindings_loader` is a callable, not a loaded mapping, because the hook
    outlives the composition that built it. A long-running writer must see a
    binding file the operator edited since startup, and a mapping captured once
    would pin the process to whatever was configured when it booted.

    The change's `old_clients ∪ new_clients` is the reconcile set: a client
    move owes work to the client that lost the profile just as much as to the
    one that gained it.

    Every exception becomes `REGISTRY_COMMITTED_PROFILE_SYNC_FAILED`. The
    Registry write is committed by the time this runs, and the one thing this
    hook must never do is make a successful write look failed — so a missing
    binding file, an unreadable release directory and a bug in here all arrive
    at the caller as a sync failure over a committed row, which is exactly what
    AC11 asks to be sayable.
    """

    def reconcile_hook(change: ProfileChange) -> ProfileSyncResult:
        targets = change.clients
        if not targets:
            # Rows with no client_id have no deployment target, so there is
            # nothing to converge and nothing to report a status for.
            return ProfileSyncResult(
                status=ProfileSyncStatus.UNCHANGED,
                message="committed change affects no client with a binding target",
            )
        # D1 before the binding file is read: the write is committed, and a
        # host that may not mutate a device reports so for every target.
        refusal = production_refusal(is_production)
        if refusal is not None:
            return not_production_sync(targets, refusal)
        try:
            return reconcile_all(
                store=store,
                bindings=bindings_loader(),
                budget=budget,
                clients=set(targets),
                deploy=deploy,
                is_production=is_production,
                is_authoritative=is_authoritative,
            )
        except Exception as error:  # noqa: BLE001 - surfaced as a result, by contract
            logger.error(
                "reconcile hook failed after a committed %s of %s: %s",
                change.op.value, list(change.profile_ids), error,
            )
            return ProfileSyncResult(
                status=ProfileSyncStatus.REGISTRY_COMMITTED_PROFILE_SYNC_FAILED,
                per_client={client: ClientSyncStatus.FAILED for client in targets},
                message=(
                    f"Registry {change.op.value} of "
                    f"{', '.join(change.profile_ids) or '(no rows)'} is committed; "
                    f"reconciliation raised {type(error).__name__}: {error}"
                ),
            )

    return reconcile_hook


def load_bindings_or_empty() -> Mapping[str, Any]:
    """The default binding loader: every configured binding, or none.

    A machine with no `deployment_targets.yaml` is not misconfigured — it is a
    machine that deploys to nothing, which is the normal state of every dev
    lane. Returning an empty mapping makes every EC client UNBOUND, which is
    the honest answer and keeps a write on such a host from failing on a file
    it was never supposed to have.

    Any OTHER binding error propagates: a file that exists and is malformed, or
    one claiming a duplicate `client_id`, is a real fault and must not be
    silently read as "no deployments".
    """
    from os_organism.EC.device_agents.deploy.binding import BindingError, list_bindings

    try:
        return list_bindings()
    except BindingError as error:
        if "not found" in str(error):
            return {}
        raise


def reconcile_client_bundle(
    *,
    db_path: Any,
    client_id: str,
    deploy: Optional[Callable[..., Any]] = None,
    budget: Any = None,
) -> ClientBundleOutcome:
    """Converge ONE client's whole profile bundle. The service entry.

    THE entry for "make this client's device hold what the Registry says",
    and the only thing an out-of-package caller needs. Before it existed, the
    Router's D6 route composed the steps itself: it loaded the bindings,
    imported `BindingError` from `device_agents.deploy.binding` to classify
    what the loader raised, opened its own store and called `reconcile_all`.
    That put binding resolution and its failure vocabulary in an HTTP layer —
    PL declined to certify the edge — and it meant a second
    caller would have had to repeat all four steps correctly.

    SCOPE IS THE CLIENT. The reconciler generates the client's COMPLETE
    desired release and ships it as one immutable bundle; that is how a
    profile deleted from the Registry actually leaves the device. There is no
    single-profile reconcile and this is not one.

    ENTERS THROUGH `reconcile_all`, never `reconcile_client`. The F152-01B
    authority gate — *are these rows the Registry of the active state root?* —
    sits at the top of `reconcile_all` and `reconcile_client` does not pass
    it. The per-device single-flight applies underneath either way.

    BLOCKING, and takes a DB PATH rather than a store. A `sqlite3` connection
    belongs to the thread that made it, and this function is written to be run
    off an event loop by a caller that has one — handing it a connection made
    on the loop raises "SQLite objects created in a thread can only be used in
    that same thread", in production exactly as in a test. So it opens its own
    connection to the same file, and closes it with the `with`: a connection
    left open in a pool thread outlives the request that needed it.

    A malformed `deployment_targets.yaml` comes back as a typed
    `BundleRefusal`, not an exception. It is a real fault and the reconciler
    would raise on it, but the caller asked a question and is owed a
    classified answer rather than a traceback; a file that merely does not
    exist is already "this host deploys to nothing" and yields an ordinary
    run in which every client is UNBOUND.

    `deploy` is the injected deploy port, `None` meaning the real
    `device_agents.deploy.ops.deploy_profiles`, which opens ssh to a device.
    Every test must replace it.

    D1 FIRST: a host that is not the active production release
    answers NOT_PRODUCTION_ROOT for the client before the binding file is
    read or the Registry opened -- the same leg a bound client already got
    from `reconcile_client`, so no caller sees a new vocabulary.
    """
    refusal = production_refusal()
    if refusal is not None:
        return ClientBundleOutcome(client_id=client_id, sync=not_production_sync({client_id}, refusal))

    from os_organism.EC.device_agents.deploy.binding import BindingError
    from os_organism.EC.registry.store import RegistryStore

    try:
        bindings = load_bindings_or_empty()
    except BindingError as error:
        logger.warning(
            "Bundle reconcile for %s refused: binding file unreadable (%s)",
            client_id, error,
        )
        return ClientBundleOutcome(
            client_id=client_id,
            refusal=BundleRefusal.BINDING_FILE_UNREADABLE,
            detail=str(error),
        )

    with RegistryStore(db_path) as store:
        sync = reconcile_all(
            store=store,
            bindings=bindings,
            clients={client_id},
            deploy=deploy,
            budget=budget,
        )
    return ClientBundleOutcome(client_id=client_id, sync=sync)
