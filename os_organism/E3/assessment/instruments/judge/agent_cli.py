"""AGENT_CLI providers: Claude Code headless (reference judge) and Codex (ADJUDICATION only).

Both run through `fence`: the prompt goes in on stdin, only stdout is parsed,
the workdir is a fresh temp dir. Each uses the host's existing login; no key
is read, named or stored here. Neither CLI exposes a sampling control, so
sampling is `{"temperature": "UNSPECIFIED"}`, nor a model revision.

Flags verified from `--help` on the host (2026-10-08; claude 2.1.292, codex-cli 0.160.1):
- Claude Code: `--tools ""` removes every built-in tool; `--strict-mcp-config`
  with an empty `--mcp-config` loads no MCP server; `--safe-mode` drops
  CLAUDE.md, skills, plugins, hooks and user MCP servers while keeping the
  login (`--bare` would not: it reads only ANTHROPIC_API_KEY);
  `--permission-prompts none` denies anything that would prompt;
  `--no-session-persistence` writes no session file. The used model is the
  key of `modelUsage` in the JSON result.
- Codex: `--sandbox read-only`, `--disable` of every tool-bearing feature
  (shell, exec, apps, plugins, browser, computer use, images, multi-agent),
  `-c web_search="disabled"`, `-c mcp_servers={}`, `--ignore-user-config`
  (auth still read from CODEX_HOME), `--ephemeral`. `codex exec --json`
  does not expose the used model: identity carries the requested `--model`.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from typing import Any, Callable, Iterable

from .fence import CliRun, fenced_workdir, run_fenced
from .identity import UNSPECIFIED, JudgeSubject, judgement_ref
from .outcome import (
    JUDGE_OUTPUT_INVALID,
    JUDGE_RUBRIC_INVALID,
    JUDGE_UNAVAILABLE,
    AssessedSubject,
    JudgeError,
    JudgeEvidence,
    JudgeFault,
    JudgeResponse,
    build_prompt,
    parse_json_object,
    parse_verdict,
    raw_ref,
    verdict_schema,
)
from .rubric import Rubric

DEFAULT_TIMEOUT_SECONDS = 300.0
SAMPLING = {"temperature": UNSPECIFIED}

CLAUDE_FENCE_FLAGS = (
    "--tools", "",
    "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
    "--safe-mode",
    "--disable-slash-commands",
    "--permission-prompts", "none",
    "--no-session-persistence",
)
CODEX_DISABLED_FEATURES = (
    "shell_tool", "unified_exec", "apps", "plugins", "browser_use", "browser_use_external",
    "in_app_browser", "computer_use", "image_generation", "multi_agent", "view_image",
    "hooks", "tool_suggest", "code_mode_host",
)
CODEX_FENCE_FLAGS = (
    "--sandbox", "read-only",
    "--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "--ignore-rules",
    *(flag for feature in CODEX_DISABLED_FEATURES for flag in ("--disable", feature)),
    "-c", 'web_search="disabled"', "-c", "mcp_servers={}",
)
CODEX_SCHEMA_FILE = "verdict.schema.json"
_VERSION = re.compile(r"\d+\.\d+\.\d+[0-9A-Za-z.+-]*")


def _version(run: CliRun) -> str | None:
    if not run.ok:
        return None
    match = _VERSION.search(run.stdout.decode("utf-8", "replace"))
    return match.group(0) if match else None


def select_executable(name: str, override: str | None = None) -> str | None:
    """The one selection of an agent CLI, for judging and for its dependency evidence."""
    return override or shutil.which(name)


class _AgentCliProvider:
    TOOL: str
    EXECUTABLE: str

    def __init__(self, model: str, *, assessed: AssessedSubject, timeout: float = DEFAULT_TIMEOUT_SECONDS,
                 executable: str | None = None,
                 run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> None:
        if not isinstance(model, str) or not model.strip():
            raise JudgeError("an agent-cli judge needs an explicit model")
        if not isinstance(assessed, AssessedSubject):
            raise JudgeError("an agent-cli judge needs the assessed Subject")
        self._model = model
        self._assessed = assessed
        self._timeout = float(timeout)
        self._executable = executable
        self._run = run

    def _subject(self, rubric: Rubric, *, version: str, model: str) -> JudgeSubject:
        return JudgeSubject("AGENT_CLI", f"{self.TOOL}/{version}", model, UNSPECIFIED,
                            rubric.digest, SAMPLING, judgement_ref(rubric.name, rubric.version))

    def _argv(self, executable: str, rubric: Rubric) -> list[str]:
        raise NotImplementedError

    def _extra_files(self, rubric: Rubric) -> dict[str, bytes]:
        return {}

    def _answer(self, stdout: bytes) -> tuple[Any, str | None] | str:
        """`(verdict payload, used model or None)`, or a defect token."""
        raise NotImplementedError

    def judge(self, rubric: Rubric, evidence: Iterable[JudgeEvidence]) -> JudgeResponse | JudgeFault:
        evidence = tuple(evidence)
        self._assessed.refuse(model=self._model)
        requested = self._subject(rubric, version=UNSPECIFIED, model=self._model)
        if rubric.defect is not None:
            return JudgeFault(JUDGE_RUBRIC_INVALID, rubric.defect, requested)
        executable = select_executable(self.EXECUTABLE, self._executable)
        if executable is None:
            return JudgeFault(JUDGE_UNAVAILABLE, "EXECUTABLE_MISSING", requested)
        prompt = build_prompt(rubric, evidence).encode("utf-8")
        with fenced_workdir(rubric, evidence, self._extra_files(rubric)) as workdir:
            probe = run_fenced([executable, "--version"], cwd=workdir, stdin=b"",
                               timeout=self._timeout, run=self._run)
            if probe.missing:
                return JudgeFault(JUDGE_UNAVAILABLE, "EXECUTABLE_MISSING", requested)
            version = _version(probe)
            if version is None:
                return JudgeFault(JUDGE_UNAVAILABLE, "VERSION_UNAVAILABLE", requested)
            done = run_fenced(self._argv(executable, rubric), cwd=workdir, stdin=prompt,
                              timeout=self._timeout, run=self._run)
        ran = self._subject(rubric, version=version, model=self._model)
        ref = raw_ref(done.stdout) if done.stdout else None  # null when nothing was produced
        if done.missing:
            return JudgeFault(JUDGE_UNAVAILABLE, "EXECUTABLE_MISSING", ran)
        if done.timed_out:
            return JudgeFault(JUDGE_UNAVAILABLE, "TIMEOUT", ran, ref, done.stdout)
        if done.returncode != 0:
            return JudgeFault(JUDGE_UNAVAILABLE, f"EXIT_{done.returncode}", ran, ref, done.stdout)
        answer = self._answer(done.stdout)
        if isinstance(answer, str):
            code = JUDGE_UNAVAILABLE if answer == "CLI_ERROR_RESULT" else JUDGE_OUTPUT_INVALID
            return JudgeFault(code, answer, ran, ref, done.stdout)
        payload, used = answer
        if used is not None:
            self._assessed.refuse(model=used)
            ran = self._subject(rubric, version=version, model=used)
        fields = parse_verdict(payload, rubric, evidence)
        if isinstance(fields, str):
            return JudgeFault(JUDGE_OUTPUT_INVALID, fields, ran, ref, done.stdout)
        return JudgeResponse(ran, raw_ref=raw_ref(done.stdout), raw=done.stdout, **fields)


class ClaudeCodeProvider(_AgentCliProvider):
    """`claude -p --output-format json --model <m> --json-schema <s>` + `CLAUDE_FENCE_FLAGS`."""

    TOOL = "claude-code"
    EXECUTABLE = "claude"

    def _argv(self, executable: str, rubric: Rubric) -> list[str]:
        schema = json.dumps(verdict_schema(rubric), sort_keys=True, separators=(",", ":"))
        return [executable, "-p", "--output-format", "json", "--model", self._model,
                "--json-schema", schema, *CLAUDE_FENCE_FLAGS]

    def _answer(self, stdout: bytes) -> tuple[Any, str | None] | str:
        result = parse_json_object(stdout.decode("utf-8", "replace"))
        if not isinstance(result, dict) or result.get("type") != "result":
            return "NOT_JSON_RESULT"
        if result.get("is_error") is not False:
            return "CLI_ERROR_RESULT"
        usage = result.get("modelUsage")
        used = [name for name, item in usage.items() if isinstance(item, dict) and item.get("outputTokens")] \
            if isinstance(usage, dict) else []
        if len(used) != 1:
            return "MODEL_NOT_EXPOSED"
        payload = result.get("structured_output")
        if payload is None:
            payload = parse_json_object(str(result.get("result") or ""))
        return payload, used[0]


class CodexProvider(_AgentCliProvider):
    """`codex exec --json --model <m> --output-schema <file> -C <workdir> -` + `CODEX_FENCE_FLAGS`.

    ADJUDICATION only (PL 2026-10-08); never the reference judge.
    """

    TOOL = "codex"
    EXECUTABLE = "codex"

    def _extra_files(self, rubric: Rubric) -> dict[str, bytes]:
        return {CODEX_SCHEMA_FILE: json.dumps(verdict_schema(rubric), sort_keys=True).encode("utf-8")}

    def _argv(self, executable: str, rubric: Rubric) -> list[str]:
        return [executable, "exec", "--json", "--color", "never", "--model", self._model,
                "--output-schema", CODEX_SCHEMA_FILE, "-C", ".", *CODEX_FENCE_FLAGS, "-"]

    def _answer(self, stdout: bytes) -> tuple[Any, str | None] | str:
        message = None
        for line in stdout.decode("utf-8", "replace").splitlines():
            event = parse_json_object(line) if line.strip() else None
            if not isinstance(event, dict):
                return "NOT_JSONL"
            if event.get("type") in {"error", "turn.failed"}:
                return "CLI_ERROR_RESULT"
            item = event.get("item")
            if event.get("type") == "item.completed" and isinstance(item, dict) \
                    and item.get("type") == "agent_message":
                message = item.get("text")
        if not isinstance(message, str):
            return "NO_AGENT_MESSAGE"
        return parse_json_object(message), None
