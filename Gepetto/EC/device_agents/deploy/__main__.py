"""
---
Header_Standard: "V1.4"
Title: "Device Agent Deploy CLI"
DocType: "Code"
CodeType: "CLI"
System: "Gepetto"
Component: "Gepetto.EC.DeviceAgents"
FilePath: "Gepetto/EC/device_agents/deploy/__main__.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  CLI for the device-agent deploy pipeline. argparse subparsers with
  set_defaults leaf dispatch (BL-097 pattern). Subcommands: build (local
  bundle), deploy (non-interactive push+activate), bootstrap (interactive
  first-time provisioning).
DocID: "da-deploy-cli-001"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

import argparse
import json
import sys

from . import ops
from .binding import BindingError, load_binding, load_target_manifest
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


def cmd_deploy(args: argparse.Namespace) -> int:
    try:
        binding = load_binding(args.target)
        manifest = load_target_manifest(binding.target_type)
    except BindingError as e:
        print(f"binding error: {e}", file=sys.stderr)
        return 3
    return ops.deploy(binding, manifest, args.bundle, timeout=args.timeout)


def cmd_bootstrap(args: argparse.Namespace) -> int:
    try:
        binding = load_binding(args.target)
        manifest = load_target_manifest(binding.target_type)
    except BindingError as e:
        print(f"binding error: {e}", file=sys.stderr)
        return 3
    return ops.bootstrap(binding, manifest, args.bundle)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m Gepetto.EC.device_agents.deploy",
        description="Device-agent deploy pipeline.",
    )
    subs = parser.add_subparsers(dest="command", required=True)

    p_build = subs.add_parser("build", help="Build a bundle (tar.gz) from a generated release.")
    p_build.add_argument("--kind", choices=("full", "profiles"), default="full",
                         help="full = agent + profiles; profiles = profiles only "
                              "(no agent payload, no agent restart). Default: full.")
    p_build.add_argument("--profiles-dir", dest="profiles_dir", required=True,
                         help="Generated release directory "
                              "(python -m Gepetto.EC.registry.cli generate --out).")
    p_build.add_argument("--client-id", dest="client_id", required=True,
                         help="client_id the release was generated for.")
    p_build.add_argument("--target-type", dest="target_type", default=None,
                         help="Target class (e.g. dgx_spark). Required for --kind full.")
    p_build.add_argument("--output", default=None,
                         help="Output bundle path (.tar.gz). Default: "
                              "Gepetto/var/dist/bundle-<release_id>.tar.gz "
                              "or profiles-<client_id>-<profile_bundle_id>.tar.gz.")
    p_build.add_argument("--bundle-version", dest="bundle_version", default=None,
                         help="Override bundle_version (default: UTC YYYY.MM.DD.1).")
    p_build.add_argument("--min-agent-version", dest="min_agent_version", default=None,
                         help="Override min_agent_version (default: the paired agent version).")

    p_deploy = subs.add_parser("deploy", help="Push a bundle and activate it (non-interactive).")
    p_deploy.add_argument("--target", required=True, help="Deployment name in deployment_targets.local.yaml.")
    p_deploy.add_argument("--bundle", required=True, help="Path to the built bundle (.tar.gz).")
    p_deploy.add_argument("--timeout", type=int, default=ops.DEFAULT_TIMEOUT,
                          help=f"ssh activate timeout seconds (default: {ops.DEFAULT_TIMEOUT}).")

    p_bootstrap = subs.add_parser("bootstrap", help="One-time interactive device provisioning + first deploy.")
    p_bootstrap.add_argument("--target", required=True, help="Deployment name in deployment_targets.local.yaml.")
    p_bootstrap.add_argument("--bundle", required=True, help="Path to the built bundle (.tar.gz).")

    # Leaf dispatch (BL-097): each leaf binds its handler; no if/elif ladder.
    p_build.set_defaults(func=cmd_build)
    # --target-type is meaningless for a profiles bundle (no agent part, so no
    # platform/target_type to stamp) but mandatory for a full one; argparse
    # cannot express that conditional, so it is checked at parse time here.
    p_build.set_defaults(_validate=_validate_build_args)
    p_deploy.set_defaults(func=cmd_deploy)
    p_bootstrap.set_defaults(func=cmd_bootstrap)
    return parser


def _validate_build_args(parser: argparse.ArgumentParser, args) -> None:
    if args.kind == "full" and not args.target_type:
        parser.error("--target-type is required for --kind full")


def main(argv: list[str] | None = None) -> int:
    """Entry point. Exit 0 success, 1 build refusal, 2 argparse usage error."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    validate = getattr(args, "_validate", None)
    if validate is not None:
        validate(parser, args)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
