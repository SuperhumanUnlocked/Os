"""Provision the sandbox image into the oracle's Docker daemon (BL-158 WO-1-F3a-1).

    python -m Gepetto.E3.assessment.instruments.sandbox.provision [--dry-run]

Pulls exactly the digest the sandbox profile pins (`compose.yaml` `image:`)
into the daemon beside the configured oracle runtime (WSL on Windows) and
verifies it with the same `docker image inspect` the run snapshot records
(`oracle_runtime.probe_sandbox_image`). `--dry-run` prints the plan and runs
nothing. The profile keeps `pull_policy: never`: a run never pulls, it only
fails closed when the image is absent. Exit 0 = the pinned image is present.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from typing import Any, Callable, Sequence

from ...oracle_runtime import OracleRuntime, probe_sandbox_image, resolve_oracle_runtime
from .contract import profile_image

PULL_TIMEOUT_SECONDS = 900


def plan(runtime: OracleRuntime, image: str) -> list[list[str]]:
    """The two commands: pull the exact digest, then inspect it."""
    return [runtime.tool_command("docker", "pull", image),
            runtime.tool_command("docker", "image", "inspect", "--format", "{{.Id}} {{.RepoDigests}}", image)]


def provision(runtime: OracleRuntime, image: str, *, run: Callable[..., Any] = subprocess.run) -> dict[str, Any]:
    """Pull, then verify. `{image, pulled, fact, present}`; never raises for a failed pull."""
    try:
        pulled = run(plan(runtime, image)[0], capture_output=True, text=True, encoding="utf-8",
                     timeout=PULL_TIMEOUT_SECONDS, check=False)
        pull = {"returncode": pulled.returncode, "stderr": (pulled.stderr or "").strip()[-300:]}
    except (OSError, subprocess.SubprocessError) as error:
        pull = {"error": f"{type(error).__name__}: {error}"}
    fact = probe_sandbox_image(runtime, image, run=run)
    present = "value" in fact and image in fact["value"]["repo_digests"]
    return {"image": image, "pull": pull, "fact": fact, "present": present}


def main(argv: Sequence[str] | None = None, *, run: Callable[..., Any] = subprocess.run) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="print the commands, run nothing")
    arguments = parser.parse_args(argv)
    runtime = resolve_oracle_runtime()
    image = profile_image()
    if image is None:
        print("the sandbox profile names no image", file=sys.stderr)
        return 2
    if arguments.dry_run:
        print(json.dumps({"image": image, "commands": plan(runtime, image)}, indent=2))
        return 0
    outcome = provision(runtime, image, run=run)
    print(json.dumps(outcome, indent=2, sort_keys=True))
    return 0 if outcome["present"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
