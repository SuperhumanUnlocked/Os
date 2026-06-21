# ---
# Header_Standard: "V1.4"
# Title: "S5 Worker Bee Package"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee"
# FilePath: "Gepetto/EC/workerbee/__init__.py"
# Layer: "Execution"
# C4_Level: "Container"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   S5 Worker Bee — agentic execution loop for local LLMs.
#   Receives tasks via HTTP POST /run, executes multi-turn
#   tool-calling cycles against S1 Access Service, returns
#   structured WorkerResult. Governed by M2 via inline bundle.
# DocID: "wb-pkg-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:fastapi@0.104.1"
#   - "pip:uvicorn@0.24.0"
#   - "pip:httpx@0.27.0"
#   - "pip:pydantic@2.5.0"
#   - "pip:pyyaml@6.0.1"
# ---

"""
S5 Worker Bee — Agentic Execution for Local LLMs

Port 8300 | POST /run | GET /health

Architecture:
  - Tool Schema: canonical defs + OpenAI formatter
  - Result Envelope: uniform tool result + pipeline metadata
  - Turn Degeneration: identical-success-signature + empty-turn detection
  - Loop Control: semantic failure-class budgets (BL-060 fix)
  - Tool Decode: anti-corruption S1-failure decode layer
  - Execution Profiles: YAML-based parser/flags per model
  - Preflight: health + FC verify + context budget (AD-3.4)
  - Worker Loop: multi-turn cycle with termination guards

Boundary:
  - Receives governance bundle inline from M2 (AD-3.6)
  - Speaks outbound to S1 (tools) and vLLM (LLM calls)
  - Does NOT call back to M2 during task execution
  - Does NOT expose through Caddy — M2 is sole entry point (AD-3.2)
"""

__version__ = "0.1.0-dev"
__all__: list[str] = []
