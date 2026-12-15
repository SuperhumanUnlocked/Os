"""CLI for the device-agent deploy pipeline: build a local bundle, deploy
(non-interactive push and activate), or bootstrap a device interactively.
"""

import argparse
import json
import sys

from . import ops
from .binding import (
    BindingError,
    load_binding,
    load_target_manifest,
    production_refusal,
)
from .build import BuildError, build_bundle, build_profiles_bundle
from .manifests import DEFAULT_MIN_AGENT_VERSION


def cmd_build(args: argparse.Namespace) -> int:
    try:
        if args.kind == "profiles":
            path = build_profiles_bundle(
                args.profiles_dir,
                args.client_id,
                args.output,
                bundle_version=args.bundle_version,
                min_agent_version=(
                    args.min_agent_version or DEFAULT_MIN_AGENT_VERSION
                ),
            )
            summary = {"kind": "profiles", "bundle_path": str(path)}
        else:
            summary = build_bundle(
                args.target_type,
                args.output,
                profiles_dir=args.profiles_dir,
                client_id=args.client_id,
                bundle_version=args.bundle_version,
                min_agent_version=args.min_agent_version,
            )
            summary = {"kind": "full", **summary}
    except BuildError as e:
        print("Build refused:", file=sys.stderr)
        for err in e.errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


# A NOT_PRODUCTION_ROOT refusal exits with the precondition class the binding
# errors already use: the desired action cannot happen from this host, and no
# amount of retrying changes that.
EXIT_PRECONDITION = 3


def _refused_off_production() -> bool:
    """Asked FIRST by every device-mutating command: print and refuse, or pass."""
    refusal = production_refusal()
    if refusal is None:
        return False
    print(f"refused: {refusal}", file=sys.stderr)
    return True


def cmd_deploy(args: argparse.Namespace) -> int:
    if _refused_off_production():
        return EXIT_PRECONDITION
    try:
        binding = load_binding(args.target)
        manifest = load_target_manifest(binding.target_type)
    except BindingError as e:
        print(f"binding error: {e}", file=sys.stderr)
        return 3
    return ops.deploy(binding, manifest, args.bundle, timeout=args.timeout)


# Result class -> process exit code. Distinct codes so a caller (an operator,
# or AP-3's reconciler) can branch without parsing prose.
_PROFILE_EXIT = {
    ops.ACTIVATED: 0,
    ops.UNCHANGED: 0,
    ops.UNREACHABLE: 5,
    ops.DEPLOYMENT_BUSY: 12,
    ops.INVALID_RELEASE_ROLLED_BACK: 14,
    ops.ROLLBACK_FAILED: 15,
    ops.ACTIVATION_UNVERIFIED: 16,
    # MainHost-side refusal: this host declined to start, so no device code
    # ran and none of activate.sh's 10-16 answers applies.
    ops.DEPLOY_IN_PROGRESS: ops.EXIT_DEPLOY_IN_PROGRESS,
}


def cmd_deploy_profiles(args: argparse.Namespace) -> int:
    if _refused_off_production():
        return EXIT_PRECONDITION
    try:
        binding = load_binding(args.target)
    except BindingError as e:
        print(f"binding error: {e}", file=sys.stderr)
        return 3

    budget = ops.RemoteBudget(
        transfer_s=args.transfer_timeout, activate_s=args.activate_timeout,
    )
    result = ops.deploy_profiles(binding, args.release, budget=budget)

    print(json.dumps({
        "status": result.status,
        "phase": result.phase,
        "profile_bundle_id": result.profile_bundle_id,
        "returncode": result.returncode,
        "detail": result.detail,
    }, indent=2))
    if result.stdout_tail:
        print(result.stdout_tail, file=sys.stderr)
    # An unmapped status would be a contract gap; 1 rather than a silent 0.
    return _PROFILE_EXIT.get(result.status, 1)


def cmd_bootstrap(args: argparse.Namespace) -> int:
    if _refused_off_production():
        return EXIT_PRECONDITION
    try:
        binding = load_binding(args.target)
        manifest = load_target_manifest(binding.target_type)
    except BindingError as e:
        print(f"binding error: {e}", file=sys.stderr)
        return 3
    return ops.bootstrap(binding, manifest, args.bundle)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m os_organism.EC.device_agents.deploy",
        description="Device-agent deploy pipeline.",
    )
    subs = parser.add_subparsers(dest="command", required=True)

    p_build = subs.add_parser("build", help="Build a bundle (tar.gz) from a generated release.")
    p_build.add_argument("--kind", choices=("full", "profiles"), default="full",
                         help="full = agent + profiles; profiles = profiles only "
                              "(no agent payload, no agent restart). Default: full.")
    p_build.add_argument("--profiles-dir", dest="profiles_dir", required=True,
                         help="Generated release directory "
                              "(python -m os_organism.EC.registry.cli generate --out).")
    p_build.add_argument("--client-id", dest="client_id", required=True,
                         help="client_id the release was generated for.")
    p_build.add_argument("--target-type", dest="target_type", default=None,
                         help="Target class (e.g. dgx_spark). Required for --kind full.")
    p_build.add_argument("--output", default=None,
                         help="Output bundle path (.tar.gz). Default: "
                              "<data_dir>\\dist\\bundle-<release_id>.tar.gz "
                              "or profiles-<client_id>-<profile_bundle_id>.tar.gz "
                              "(<data_dir> = the state root; never inside the checkout or release).")
    p_build.add_argument("--bundle-version", dest="bundle_version", default=None,
                         help="Override bundle_version (default: UTC YYYY.MM.DD.1).")
    p_build.add_argument("--min-agent-version", dest="min_agent_version", default=None,
                         help="Override min_agent_version (default: the paired agent version).")

    p_deploy = subs.add_parser("deploy", help="Push a bundle and activate it (non-interactive).")
    p_deploy.add_argument("--target", required=True, help="Deployment name in <state_root>/deployment_targets.yaml.")
    p_deploy.add_argument("--bundle", required=True, help="Path to the built bundle (.tar.gz).")
    p_deploy.add_argument("--timeout", type=int, default=ops.DEFAULT_TIMEOUT,
                          help=f"ssh activate timeout seconds (default: {ops.DEFAULT_TIMEOUT}).")

    p_profiles = subs.add_parser(
        "deploy-profiles",
        help="Build a profiles-only bundle from a generated release and activate it.",
    )
    p_profiles.add_argument("--target", required=True,
                            help="Deployment name in <state_root>/deployment_targets.yaml.")
    p_profiles.add_argument("--release", required=True,
                            help="Generated release directory "
                                 "(registry.cli generate --out).")
    p_profiles.add_argument(
        "--transfer-timeout", dest="transfer_timeout", type=float,
        default=ops.RemoteBudget().transfer_s,
        help=f"Seconds for the scp leg (default: {ops.RemoteBudget().transfer_s:g}).",
    )
    p_profiles.add_argument(
        "--activate-timeout", dest="activate_timeout", type=float,
        default=ops.RemoteBudget().activate_s,
        help=f"Seconds for the activate leg (default: {ops.RemoteBudget().activate_s:g}).",
    )

    p_bootstrap = subs.add_parser("bootstrap", help="One-time interactive device provisioning + first deploy.")
    p_bootstrap.add_argument("--target", required=True, help="Deployment name in <state_root>/deployment_targets.yaml.")
    p_bootstrap.add_argument("--bundle", required=True, help="Path to the built bundle (.tar.gz).")

    # Leaf dispatch: each leaf binds its handler; no if/elif ladder.
    p_build.set_defaults(func=cmd_build)
    # --target-type is meaningless for a profiles bundle (no agent part, so no
    # platform/target_type to stamp) but mandatory for a full one; argparse
    # cannot express that conditional, so it is checked at parse time here.
    p_build.set_defaults(_validate=_validate_build_args)
    p_deploy.set_defaults(func=cmd_deploy)
    p_profiles.set_defaults(func=cmd_deploy_profiles)
    p_bootstrap.set_defaults(func=cmd_bootstrap)
    return parser


def _validate_build_args(parser: argparse.ArgumentParser, args) -> None:
    if args.kind == "full" and not args.target_type:
        parser.error("--target-type is required for --kind full")


def main(argv: list[str] | None = None) -> int:
    """Entry point.

    Exit codes: 0 success/unchanged, 1 build refusal or an unclassified fault,
    2 argparse usage, 3 binding error or NOT_PRODUCTION_ROOT (deploy,
    deploy-profiles and bootstrap run only from the active production release;
    `build` touches no device and is not gated), 4 bootstrap step failed,
    5 unreachable, 12 deployment busy, 14 invalid release rolled back,
    15 rollback failed, 16 activation unverified, 17 deploy in progress
    (`ops.EXIT_DEPLOY_IN_PROGRESS`: deploy, deploy-profiles or bootstrap found
    this host's single-flight lock for the device held by another run, so
    nothing was built or copied and the device was never addressed; retry
    once that run ends. 12 is the device's own answer, 17 this host's).

    Nothing reaches the shell as a traceback: a remote leg that times out or
    cannot spawn is a classified outcome, and an unexpected fault is still
    reported as one line naming its type rather than forty naming its frames.
    """
    parser = _build_parser()
    args = parser.parse_args(argv)
    validate = getattr(args, "_validate", None)
    if validate is not None:
        validate(parser, args)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except Exception as e:  # noqa: BLE001 - the CLI boundary reports, never dumps
        print(f"deploy failed: {type(e).__name__}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
