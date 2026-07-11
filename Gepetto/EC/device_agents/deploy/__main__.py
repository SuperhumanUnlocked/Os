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
  set_defaults leaf dispatch (BL-097 pattern). `build` is implemented here;
  `deploy` / `bootstrap` are AP-5 stubs that raise NotImplementedError.
DocID: "da-deploy-cli-001"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

import argparse
import json
import sys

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


def cmd_deploy_stub(args: argparse.Namespace) -> int:
    raise NotImplementedError("`deploy` subcommand is not implemented yet (AP-5).")


def cmd_bootstrap_stub(args: argparse.Namespace) -> int:
    raise NotImplementedError("`bootstrap` subcommand is not implemented yet (AP-5).")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m Gepetto.EC.device_agents.deploy",
        description="Device-agent deploy pipeline.",
    )
    subs = parser.add_subparsers(dest="command", required=True)

    p_build = subs.add_parser("build", help="Build a versioned profile bundle (tar.gz).")
    p_build.add_argument("--target-type", dest="target_type", required=True,
                         help="Target class (e.g. dgx_spark).")
    p_build.add_argument("--output", required=True,
                         help="Output bundle path (.tar.gz).")
    p_build.add_argument("--bundle-version", dest="bundle_version", default=None,
                         help="Override bundle_version (default: UTC YYYY.MM.DD.1).")
    p_build.add_argument("--min-agent-version", dest="min_agent_version", default=None,
                         help="Override min_agent_version (default: the paired agent version).")

    # AP-5 stubs: registered so the parser knows them; handlers refuse.
    p_deploy = subs.add_parser("deploy", help="(AP-5) Deploy a bundle to a device.")
    p_bootstrap = subs.add_parser("bootstrap", help="(AP-5) Bootstrap a device.")

    # Leaf dispatch (BL-097): each leaf binds its handler; no if/elif ladder.
    p_build.set_defaults(func=cmd_build)
    p_deploy.set_defaults(func=cmd_deploy_stub)
    p_bootstrap.set_defaults(func=cmd_bootstrap_stub)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point. Exit 0 success, 1 build refusal, 2 argparse usage error."""
    args = _build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
