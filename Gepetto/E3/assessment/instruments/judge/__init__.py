"""The Judge seam (BL-158 AP-1, WO-1-E1; concept D11, PL amendment 2026-10-08).

- `identity`: `JudgeSubject`, the explicit Judge identity and its digest.
- `rubric`: versioned rubrics under `rubrics/<name>/<version>.md`, their
  content digest and closed verdict set.
- `outcome`: the one `JudgeProvider` interface, `JudgeResponse` /
  `JudgeFault`, the self-judging guard, the prompt and the verdict parser.
- `fence`: the isolated temp workdir and the subprocess run for agent CLIs.
- `agent_cli`: `ClaudeCodeProvider` (reference judge) and `CodexProvider`
  (ADJUDICATION only).
- `endpoint`: `EndpointProvider`, the Inspect OpenAI-compatible client.
- `record`: the frozen `judge_json` shape and its writer helper.

Nothing writes to the store yet and no runner consumes a Judge (WO-1-E2, 1-F).
Nothing here is imported at package import time.
"""
