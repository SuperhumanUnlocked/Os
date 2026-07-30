# ---
# Header_Standard: "V1.4"
# Title: "EC Launch Docker Bash Projector"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Launch.DockerBashProjector"
# FilePath: "Gepetto/EC/launch/docker_bash_projector.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   ScriptPlan -> Bash start script text for a docker runtime. The dialect is in the name: this
#   projector emits one shell and one container runtime, and a second target gets its own
#   module rather than a branch here. Owns the projector identity a consumer pins to.
# DocID: "ec-launch-docker-bash-projector-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Launch.ScriptPlan"]
# DependsOn: []
# ---

"""Canonical bytes: same plan in, byte-identical script out, on any host. That is why nothing
here reads a clock, an environment variable or a filesystem, and why the payload is base64 —
a byte-exact literal cannot be reflowed by an editor or a line-ending setting.

The payload is opaque. This module never parses it, and the import law forbids the one library
it would need to.
"""

from __future__ import annotations

import base64

from . import plan as pl
from . import script_plan as sp

PROJECTOR_ID = "docker-bash-projector"
PROJECTOR_VERSION = "0.1.0"
SHELL_DIALECT = "BASH"

SHEBANG = "#!/bin/bash"
# D-B10: the real scripts set -e late and leave unset variables to expand empty. A start that
# lost its secret must fail, not run without it.
SHELL_OPTIONS = "set -eu"
ENCODING = "utf-8"
NEWLINE = "\n"

MANIFEST_HEREDOC = "GEPETTO_MANIFEST_B64"
BASE64_LINE_LENGTH = 76

# The name-race prologue the real scripts carry, kept verbatim in shape: docker rm -f is not
# synchronous, so a start that skipped the wait would collide with its own predecessor.
RACE_ATTEMPTS = 10
RACE_INTERVAL = "0.5"

CLASS_EMITTED = "EMITTED"
CLASS_NOT_APPLICABLE = "NOT_APPLICABLE"
AXIS_CLASSES = (CLASS_EMITTED, CLASS_NOT_APPLICABLE)

# Every ScriptPlan axis, classified exactly once. Two classes rather than the renderer's four:
# a script either contributes tokens to the emitted text or it does not, and this instrument
# has no readiness or provenance surface to carry an axis onto.
AXIS_CLASSIFICATION = {
    "container_name": CLASS_EMITTED,
    "image_pin": CLASS_EMITTED,
    "argv": CLASS_EMITTED,
    # The split is the renderer's statement about its own output; docker run takes one argv and
    # has no place to put a boundary, so nothing is emitted from it.
    "entrypoint_len": CLASS_NOT_APPLICABLE,
    "manifest_path": CLASS_EMITTED,
    "manifest_payload": CLASS_EMITTED,
    "network_mode": CLASS_EMITTED,
    "ipc_mode": CLASS_EMITTED,
    "gpu_request": CLASS_EMITTED,
    "ulimits": CLASS_EMITTED,
    "publish": CLASS_EMITTED,
    "mounts": CLASS_EMITTED,
    "environment": CLASS_EMITTED,
    "secret_names": CLASS_EMITTED,
    "secrets_source_path": CLASS_EMITTED,
}


class ProjectionError(ValueError):
    pass


def classified_axes() -> tuple:
    return tuple(sorted(AXIS_CLASSIFICATION))


def quote(value: object, label: str = "value") -> str:
    """The one quoting function. POSIX single quotes, so nothing inside is ever interpreted.

    A control character has no quoted form that survives a round trip through a shell, so it is
    refused rather than escaped.
    """
    if not isinstance(value, str):
        raise ProjectionError(f"{label} must be a string to be quoted, got {type(value).__name__}")
    for index, char in enumerate(value):
        if char == "\x00" or (ord(char) < 0x20 or ord(char) == 0x7F):
            raise ProjectionError(
                f"{label} carries control character {char!r} at position {index}; a start script "
                f"cannot state it and no quoting makes it safe"
            )
    return "'" + value.replace("'", "'\\''") + "'"


def _identifier(value: str, label: str) -> str:
    """Validated, not quoted: an identifier that needed quoting would not be one."""
    if not isinstance(value, str) or not sp.CONTAINER_NAME_RE.fullmatch(value):
        raise ProjectionError(f"{label} is not an identifier: {value!r}")
    return value


def _ulimit_argument(limit) -> str:
    """One number when both halves agree, which is the form all sixteen real scripts use."""
    if limit.soft == limit.hard:
        return f"{limit.name}={limit.soft}"
    return f"{limit.name}={limit.soft}:{limit.hard}"


def _docker_run(plan) -> list:
    lines = [f'docker run --name "$CONTAINER_NAME" -d \\']
    options = [f"--gpus {plan.gpu_request}", f"--ipc={plan.ipc_mode}", f"--network {plan.network_mode}"]
    for limit in plan.ulimits:
        options.append(f"--ulimit {_ulimit_argument(limit)}")
    for entry in plan.publish:
        options.append(f"-p {entry.host_port}:{entry.container_port}")
    for option in options:
        lines.append(f"  {option} \\")
    # Name-only: the value is exported by the sourced file, so no secret ever reaches the
    # argument list this script writes down.
    for name in plan.secret_names:
        lines.append(f"  -e {name} \\")
    for entry in plan.environment:
        lines.append(f"  -e {name_value(entry)} \\")
    for mount in plan.mounts:
        lines.append(f"  -v {quote(f'{mount.source}:{mount.target}:{mount.mode}', 'mount')} \\")
    lines.append(f"  {quote(plan.image_pin, 'image_pin')} \\")
    for index, argument in enumerate(plan.argv):
        suffix = "" if index == len(plan.argv) - 1 else " \\"
        lines.append(f"  {quote(argument, f'argv[{index}]')}{suffix}")
    return lines


def name_value(entry) -> str:
    """NAME='value' — the name is a validated variable name, the value is always quoted."""
    if not pl.ENVIRONMENT_NAME_RE.fullmatch(entry.name):
        raise ProjectionError(f"environment name is not a variable name: {entry.name!r}")
    return f"{entry.name}={quote(entry.value, f'environment[{entry.name}]')}"


def _manifest_block(plan) -> list:
    """Base64 in, decoded to a temp file, renamed into place. An aborted start therefore never
    leaves a half-written manifest for the agent's post-mortem to misread."""
    encoded = base64.b64encode(plan.manifest_payload).decode("ascii")
    wrapped = [
        encoded[start:start + BASE64_LINE_LENGTH]
        for start in range(0, len(encoded), BASE64_LINE_LENGTH)
    ]
    return [
        f"MANIFEST_PATH={quote(plan.manifest_path, 'manifest_path')}",
        f'base64 -d <<\'{MANIFEST_HEREDOC}\' > "$MANIFEST_PATH.tmp"',
        *wrapped,
        MANIFEST_HEREDOC,
        'mv "$MANIFEST_PATH.tmp" "$MANIFEST_PATH"',
    ]


HOME_WORD_PREFIX = sp.HOME_PREFIX + "/"


def home_relative_word(path: str, label: str) -> str:
    """The tilde-prefix must be unquoted through its slash or bash does not expand it at all —
    `~'/x'` stays literal where `~/'x'` becomes the home path. Verified against bash, not
    assumed from the quoting rules. The remainder is still quoted by the one function.
    """
    if path.startswith(HOME_WORD_PREFIX):
        return HOME_WORD_PREFIX + quote(path[len(HOME_WORD_PREFIX):], label)
    return quote(path, label)


def _secret_prologue(plan) -> list:
    if not plan.secret_names:
        return []
    lines = [f"source {home_relative_word(plan.secrets_source_path, 'secrets_source_path')}"]
    for name in plan.secret_names:
        # The expansion happens here and nowhere else: a missing secret stops the start with a
        # named message instead of forwarding an empty variable into the container.
        lines.append(f': "${{{name}:?missing secret binding {name}}}"')
    return lines


def _cleanup_prologue() -> list:
    return [
        'docker rm -f "$CONTAINER_NAME" 2>/dev/null || true',
        f"for _attempt in {{1..{RACE_ATTEMPTS}}}; do",
        "  if ! docker ps -a --format '{{.Names}}' | grep -qx \"$CONTAINER_NAME\"; then",
        "    break",
        "  fi",
        f"  sleep {RACE_INTERVAL}",
        "done",
        "if docker ps -a --format '{{.Names}}' | grep -qx \"$CONTAINER_NAME\"; then",
        '  echo "!!! CRITICAL: container name still present after rm -f" >&2',
        "  exit 1",
        "fi",
    ]


def _epilogue(plan) -> list:
    """The health hint needs a port. Under bridge networking a published mapping states one;
    under host networking the port lives in the in-container argv, and reading a runtime flag
    out of it would make this projector a second owner of the rendering rules.
    """
    lines = ['echo ""', 'echo "Started $CONTAINER_NAME"']
    if plan.publish:
        port = plan.publish[0].host_port
        lines.append(f'echo "Health check: curl http://localhost:{port}/v1/models"')
    lines.append('echo "Logs:         docker logs -f $CONTAINER_NAME"')
    return lines


def project(plan) -> str:
    """Plan in, script text out. Pure: no clock, no environment, no filesystem."""
    if not isinstance(plan, sp.ScriptPlan):
        raise ProjectionError(f"plan must be a ScriptPlan, got {type(plan).__name__}")
    unclassified = sorted(set(sp.SCRIPT_PLAN_AXES) - set(AXIS_CLASSIFICATION))
    if unclassified:
        raise ProjectionError(
            f"plan axis/axes {', '.join(unclassified)} reach this projector unclassified; "
            f"a silently ignored axis is a launch fact nobody emitted"
        )
    sections = [
        [
            SHEBANG,
            f"# Generated by {PROJECTOR_ID} {PROJECTOR_VERSION}. Do not edit; re-project instead.",
            SHELL_OPTIONS,
        ],
        [f"CONTAINER_NAME={_identifier(plan.container_name, 'container_name')}"],
        _secret_prologue(plan),
        _cleanup_prologue(),
        _manifest_block(plan),
        _docker_run(plan),
        _epilogue(plan),
    ]
    lines = []
    for section in sections:
        if not section:
            continue
        if lines:
            lines.append("")
        lines.extend(section)
    return NEWLINE.join(lines) + NEWLINE


def script_bytes(plan) -> bytes:
    """The canonical bytes a digest is taken over: UTF-8, no BOM, LF, one final newline."""
    return project(plan).encode(ENCODING)
