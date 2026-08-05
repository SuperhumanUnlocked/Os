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
from .build import BuildError, build_bundle


def cmd_build(args: argparse.Namespace) -> int:
    try:
        summary = build_bundle(
            args.target_type,
            args.output,
            bundle_version=args.bundle_version,
            min_agent_version=args.min_agent_version,
        )
    except BuildError as e:
        print("Build refused - spec/script pairing is invalid:", file=sys.stderr)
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

    p_build = subs.add_parser("build", help="Build a versioned profile bundle (tar.gz).")
    p_build.add_argument("--target-type", dest="target_type", required=True,
                         help="Target class (e.g. dgx_spark).")
    p_build.add_argument("--output", default=None,
                         help="Output bundle path (.tar.gz). Default: "
                              "Gepetto/var/dist/bundle-<release_id>.tar.gz.")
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
    p_deploy.set_defaults(func=cmd_deploy)
    p_bootstrap.set_defaults(func=cmd_bootstrap)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point. Exit 0 success, 1 build refusal, 2 argparse usage error."""
    args = _build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
