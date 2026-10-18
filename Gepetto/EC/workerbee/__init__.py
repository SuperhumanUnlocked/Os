"""
S5 Worker Bee — Agentic Execution for Local LLMs

services.workerbee.port (production 8300) | POST /run | GET /health

Architecture:
  - Tool Schema: canonical defs + OpenAI formatter
  - Result Envelope: uniform tool result + pipeline metadata
  - Tool-Result Projection: lean model view of S1 results
  - Turn Degeneration: identical-success-signature + empty-turn detection
  - Loop Control: semantic failure-class budgets (governed worker_policy.yaml)
  - Tool Decode: anti-corruption S1-failure decode layer
  - Tool Executor / Approval Polling: S1 HTTP calls, write/read approvals
  - Preflight: S1 health + runtime/model health + context budget (AD-3.4)
  - Worker Loop: multi-turn cycle with termination guards

Boundary:
  - Receives governance bundle inline from M2 (AD-3.6)
  - Speaks outbound to S1 (tools) and vLLM (LLM calls)
  - Does NOT call back to M2 during task execution
  - Does NOT expose through Caddy — M2 is sole entry point (AD-3.2)
"""

__version__ = "0.1.0-dev"
__all__: list[str] = []
