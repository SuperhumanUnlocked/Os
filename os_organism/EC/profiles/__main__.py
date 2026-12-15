"""`python -m os_organism.EC.profiles reconcile` — the out-of-process entry point.

Two callers, one command. An operator runs it to recover a device whose
profiles drifted; the productive startup campaign runs the identical
`reconcile --all` as a bootstrap step (R17 way 1). That is why this is a
module entry point and not a function the campaign imports: the campaign must
hold no `RegistryStore`, no binding and no deploy code, and a subprocess
boundary is the only way to guarantee it.

**Exit classes carry the operator's next action** (R17), which is why there are
three and not two:

    0  converged — every client ACTIVATED, UNCHANGED or UNBOUND. Startup
       proceeds.
    2  DEGRADED — a device was unreachable, busy, or its activation could not
       be confirmed; the host is not provisioned yet; or this is not a
       production release root, so the dev-lane guard held. Nothing is wrong with
       the release and nothing was deployed; the run should be repeated when
       the condition clears. Startup continues, degraded.
    3  precondition failure — a release refused to generate, a binding file is
       malformed, the Registry refused to open (its refusal code is printed),
       a release did not validate on the device, or a rollback failed.
       Retrying changes nothing until someone acts. Startup fails.

The split matters at boot: exit 2 must not stop a MainHost from starting
because a device is offline, and exit 3 must stop it, because the desired state
is not something the system can currently produce.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Optional

from os_organism.EC.profiles.contracts import ProfileSyncStatus
from os_organism.EC.profiles.reconcile import (
    load_bindings_or_empty,
    not_production_sync,
    production_refusal,
    reconcile_all,
)

EXIT_OK = 0
EXIT_DEGRADED = 2
EXIT_PRECONDITION = 3

# Aggregate -> process exit. Kept as a table rather than a chain of ifs so the
# mapping is one readable object a test can assert against in full: an exit code
# that drifted from its status would otherwise only show up at a boot.
_EXIT_FOR_STATUS = {
    ProfileSyncStatus.SYNCED: EXIT_OK,
    ProfileSyncStatus.UNCHANGED: EXIT_OK,
    ProfileSyncStatus.DEGRADED: EXIT_DEGRADED,
    ProfileSyncStatus.FAILED: EXIT_PRECONDITION,
    ProfileSyncStatus.REGISTRY_COMMITTED_PROFILE_SYNC_FAILED: EXIT_PRECONDITION,
    # Never an aggregate (D8 says it is a leg result), but mapped rather than
    # left to a KeyError: an unmapped status must not turn a reported outcome
    # into a crash with no report at all.
    ProfileSyncStatus.ACTIVATION_UNVERIFIED: EXIT_DEGRADED,
}


def exit_code_for(status: ProfileSyncStatus) -> int:
    return _EXIT_FOR_STATUS.get(status, EXIT_PRECONDITION)


def _render(result: Any, *, as_json: bool) -> str:
    if as_json:
        return json.dumps(
            {
                "status": result.status.value,
                "message": result.message,
                "exit_code": exit_code_for(result.status),
                "clients": [
                    {
                        "client_id": c.client_id,
                        "status": c.status.value,
                        "profile_bundle_id": c.profile_bundle_id,
                        "profile_ids": list(c.profile_ids),
                        "refusals": list(c.refusals),
                        "phase": c.phase,
                        "detail": c.detail,
                    }
                    for c in result.clients
                ],
            },
            indent=2,
            sort_keys=False,
        )

    lines = []
    if not result.clients:
        lines.append("No clients in the universe: no bindings, no productive profiles.")
    else:
        width = max(len(c.client_id) for c in result.clients)
        for c in result.clients:
            # The bundle id is the one field an operator compares against a
            # device, so it is shown even for legs that never contacted one.
            bundle = c.profile_bundle_id[:12] if c.profile_bundle_id else "-"
            lines.append(
                f"  {c.client_id:<{width}}  {c.status.value:<27} "
                f"{len(c.profile_ids):>2} profile(s)  {bundle}"
            )
            if c.refusals:
                for refusal in c.refusals:
                    lines.append(f"  {'':<{width}}    refused: {refusal}")
            elif c.detail:
                lines.append(f"  {'':<{width}}    {c.detail}")
    lines.append("")
    # `message` already opens with the aggregate status; printing the status
    # again would read as two different verdicts on one run.
    lines.append(result.message or result.status.value)
    return "\n".join(lines)


def cmd_reconcile(args: argparse.Namespace) -> int:
    """Run one reconciliation and report it.

    A binding-file fault is caught here rather than left to propagate: the
    operator asked for a reconciliation and is owed a classified answer, and an
    unhandled traceback out of a boot step is indistinguishable from a crash.

    The production gate is asked FIRST, with its two refusals: not the active
    production release, or production whose configured state root is absent,
    unmarked or invalidly marked (UNMARKED_PRODUCTION_ROOT). On either nothing
    is read -- no binding file, no Registry -- and the run reports
    NOT_PRODUCTION_ROOT with the refusal as its detail, exit 2, which every
    lane and rehearsal boot already tolerates as a warning.

    A Registry open refusal (`store.OPEN_REFUSALS`: missing store, productive
    root this code may not open, refused store generation) is a precondition
    failure, exit 3, with its code and detail on stderr. Only the open is
    guarded: the refusal is raised before any connection exists, and nothing
    is reconciled after it. Faults inside a reconciliation keep their own path.
    """
    if production_refusal() is not None:
        print(_render(not_production_sync(), as_json=args.json))
        return exit_code_for(ProfileSyncStatus.DEGRADED)

    from os_organism.EC.device_agents.deploy.binding import BindingError
    from os_organism.EC.registry.store import OPEN_REFUSALS, RegistryStore

    try:
        bindings = load_bindings_or_empty()
    except BindingError as error:
        print(f"binding error: {error}", file=sys.stderr)
        return EXIT_PRECONDITION

    clients = None if args.all else {args.client}
    try:
        registry = RegistryStore(args.db)
    except OPEN_REFUSALS as refusal:
        path = getattr(refusal, "db_path", None) or getattr(refusal, "path", "")
        print(
            f"reconcile | REFUSED | {refusal.code} | {path} {refusal.detail}",
            file=sys.stderr,
        )
        return EXIT_PRECONDITION
    with registry as store:
        result = reconcile_all(
            store=store,
            bindings=bindings,
            clients=clients,
        )

    print(_render(result, as_json=args.json))
    return exit_code_for(result.status)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m os_organism.EC.profiles",
        description=(
            "Converge generated profile releases onto their devices. "
            "Exit 0 converged, 2 degraded (retry), 3 precondition failure (act)."
        ),
    )
    parser.add_argument("--db", default=None, help="Registry DB path (default: state root)")
    sub = parser.add_subparsers(dest="command")

    rec = sub.add_parser("reconcile", help="Reconcile one client or all of them")
    scope = rec.add_mutually_exclusive_group(required=True)
    # Mutually exclusive AND required: a reconcile with no scope would have to
    # default to one of them, and either default is wrong to guess -- `--all`
    # touches every device, `--client` touches none of the others.
    scope.add_argument("--all", action="store_true", help="Every client in bindings u EC")
    scope.add_argument("--client", metavar="CLIENT_ID", help="Just this client")
    rec.add_argument(
        "--allow-dev-root", action="store_true",
        help=(
            "Accepted for compatibility and has NO effect: a device is mutated "
            "only from the active production release, and nothing "
            "overrides that -- not this flag, not a dry run."
        ),
    )
    rec.add_argument("--json", action="store_true", help="Machine-readable report")
    rec.set_defaults(func=cmd_reconcile)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "func", None) is None:
        parser.print_help()
        return EXIT_PRECONDITION
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
