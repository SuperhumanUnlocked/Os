"""`--judge <class:provider>` to a provider (the CLI's one place to build a Judge).

| `--judge` | Provider |
|---|---|
| `agent-cli:claude-code` | `ClaudeCodeProvider` (reference judge) |
| `agent-cli:codex` | `CodexProvider`; ADJUDICATION only (PL 2026-10-08) |
| `local-endpoint:<http(s) URL>` | `EndpointProvider`, LOCAL_ENDPOINT |
| `cloud-api:<http(s) URL>` | `EndpointProvider`, CLOUD_API (optional) |

A bad spec is a `JudgeError`, refused before anything runs.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from typing import Callable

from .agent_cli import ClaudeCodeProvider, CodexProvider
from .endpoint import EndpointProvider
from .identity import UNSPECIFIED
from .outcome import AssessedSubject, JudgeError, JudgeProvider

AGENT_CLI_TOOLS = {"claude-code": ClaudeCodeProvider, "codex": CodexProvider}
ENDPOINT_CLASSES = {"local-endpoint": "LOCAL_ENDPOINT", "cloud-api": "CLOUD_API"}
#: Agent CLIs that may only adjudicate, never give the reference judgement.
ADJUDICATION_ONLY = frozenset({"agent-cli:codex"})


@dataclass(frozen=True, slots=True)
class JudgeSpec:
    spec: str
    model: str
    timeout: float | None = None
    credential_env: str | None = None
    revision: str = UNSPECIFIED

    @property
    def adjudication_only(self) -> bool:
        return self.spec in ADJUDICATION_ONLY

    @property
    def tool(self) -> str:
        """A filename-safe provider label (`claude-code`, `codex`, `local-endpoint`)."""
        kind, _, rest = self.spec.partition(":")
        return rest if kind == "agent-cli" else kind


def parse_judge_spec(spec: str, model: str, *, timeout: float | None = None,
                     credential_env: str | None = None, revision: str = UNSPECIFIED) -> JudgeSpec:
    kind, separator, rest = spec.partition(":") if isinstance(spec, str) else ("", "", "")
    if not separator or not rest:
        raise JudgeError(f"--judge {spec!r} is not <class:provider>")
    if kind == "agent-cli":
        if rest not in AGENT_CLI_TOOLS:
            raise JudgeError(f"--judge agent-cli:<tool> must name one of {sorted(AGENT_CLI_TOOLS)}")
        if credential_env is not None or revision != UNSPECIFIED:
            raise JudgeError("an agent-cli judge takes no credential variable and no revision")
    elif kind not in ENDPOINT_CLASSES:
        raise JudgeError(f"--judge class must be agent-cli, {' or '.join(ENDPOINT_CLASSES)}")
    if not isinstance(model, str) or not model.strip():
        raise JudgeError("--judge-model must name the judge model explicitly")
    if timeout is not None and not timeout > 0:
        raise JudgeError("--judge-timeout must be positive seconds")
    return JudgeSpec(spec, model, timeout, credential_env, revision)


def build_provider(spec: JudgeSpec, *, assessed: AssessedSubject,
                   run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> JudgeProvider:
    kind, _, rest = spec.spec.partition(":")
    timing = {} if spec.timeout is None else {"timeout": spec.timeout}
    if kind == "agent-cli":
        return AGENT_CLI_TOOLS[rest](spec.model, assessed=assessed, run=run, **timing)
    return EndpointProvider(rest, spec.model, assessed=assessed, credential_env=spec.credential_env,
                            revision=spec.revision, provider_class=ENDPOINT_CLASSES[kind], **timing)
