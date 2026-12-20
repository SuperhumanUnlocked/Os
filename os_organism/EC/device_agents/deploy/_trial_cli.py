"""Terminal Trial orchestration. No start, display, Registry or DB effects."""

import asyncio
import hashlib
import sys

from . import _trial
from ._trial_prepare import device_path, prepare
from .single_flight import DeployInProgressError, single_flight


def _report(action, value):
    # Only fixed enums and verified hex identities reach the terminal.
    result = _trial._summary(value)
    print(action, result["state"], "generation=" + result["generation"],
          "session=" + (result["session"] or "-"), "revision=" + (result["revision"] or "-"))


def _order(auth, operation, previous, changed, launch=None, package=None):
    return _trial._canonical(dict(
        target=auth.target, release=auth.release, operation=operation, previous=previous,
        changed=changed, launch=launch, bundle=hashlib.sha256(package).hexdigest() if package else None))


def _ready(auth):
    auth.check()
    if auth.unresolved():
        raise _trial.OutcomeUnknown("explicit recovery required")


def _predecessor(auth):
    # Public readback also resolves pending decisions. Only the explicit
    # recovery command may do that, even if another writer just lost a reply.
    with single_flight(auth.machine):
        _ready(auth)
        return asyncio.run(_trial._readback(auth))


def run(args):
    stage = "verify the target, Production binding and SSH trust"
    initialized = False
    try:
        auth = _trial._authority()
        if args.target != auth.machine.name:
            raise ValueError("wrong deployment binding")
        if args.action == "readback":
            value = _trial.readback()
            auth.check()
            _report("verified", value)
            return 0

        _ready(auth)
        stage = "check predecessor options and absolute Device withdrawal paths"
        initialize = getattr(args, "initialize", False)
        if initialize and args.session is not None:
            raise ValueError("pristine Trial has no session")
        if not initialize:
            _trial._hex(args.generation)
        if args.session is not None:
            _trial._hex(args.session)
        for path in args.changed:
            device_path(path)

        launch = package = None
        if args.action == "assign":
            stage = "verify the saved set, EC approval digest, placement, assets and generated launch"
            launch, package, revalidate = prepare(args, auth)

        if initialize:
            # Reserve space for the exact EMPTY summary before any Device effect.
            if len(_order(auth, "assign", None, args.changed, launch, package)) + 4096 > _trial._LIMIT:
                raise ValueError("oversized assignment")
            revalidate()
            _ready(auth)
            stage = "verify pristine state and Device vacancy before initializing"
            previous = _trial.transition(_order(auth, "initialize", None, []))
            initialized = True
            _report("initialized", previous)
        else:
            stage = "use trial readback to verify the exact generation and assigned session"
            previous = _predecessor(auth)
            if (previous["generation"], previous["session"]) != (args.generation, args.session):
                raise ValueError("stale Trial")

        stage = "recheck candidate and approval stability before a new decision"
        if launch is not None:
            revalidate()
        raw = _order(auth, args.action, previous, args.changed, launch, package)
        _ready(auth)
        stage = "check readback, withdrawals and physical vacancy before a new decision"
        _report("verified", _trial.transition(raw, package))
        return 0
    except _trial.OutcomeUnknown:
        print("trial unresolved: use trial readback on the original target and trust file. Do not replay.",
              file=sys.stderr)
        return 16
    except DeployInProgressError:
        print("trial busy: wait for deployment to finish and verify readback", file=sys.stderr)
        return 18 if initialized else 17
    except KeyboardInterrupt:
        print("trial interrupted: verify original-target readback before any new intent", file=sys.stderr)
        return 130
    except Exception:
        status = "initialized, assignment unverified" if initialized else "not confirmed"
        print(f"trial {status}: {stage}", file=sys.stderr)
        return 18 if initialized else 1
