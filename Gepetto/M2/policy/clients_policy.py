# ---
# Header_Standard: "V1.4"
# Title: "M2 Clients Policy Evaluation"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Policy.ClientsPolicy"
# FilePath: "Gepetto/M2/policy/clients_policy.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Evaluates client-level authorization from MK clients.yaml. Fail-closed:
#   unknown client → False. Consumed by execution_router as one of the
#   three legs of the worker-eligibility triple-AND (BL-032 AP-c1a,
#   Concept v1.0.0 §3.1).
# DocID: "m2-clientspolicy-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Clients Policy Evaluation (BL-032 AP-c1a)

AP-a3 added the `worker_authorized` field to clients.yaml. This helper
exposes it to M² in a fail-closed form: if the client_id is unknown or
the flag is missing, the answer is False.

Design:
  - MK owns the policy file, M² reads only (Prohibition #1).
  - Unknown client → False. Missing flag → False. Non-bool truthy
    values are explicitly rejected — only the literal True authorizes.
  - Orthogonal to profile-level authorization. The full worker
    eligibility check (Concept §3.1 triple-AND) combines this with
    profile.worker_capable, profile.capabilities.tools, and s5_online.
"""

from __future__ import annotations

from typing import Any


def is_worker_authorized(
    clients: dict[str, Any],
    client_id: str,
) -> bool:
    """
    Check whether a client is worker-authorized per MK clients.yaml.

    Args:
        clients: Contents of clients.yaml under the 'clients' key —
            mapping of client_id to client config dict.
        client_id: The client identifier to look up.

    Returns:
        True only when clients[client_id]['worker_authorized'] is the
        literal boolean True. Every other shape (missing client,
        missing flag, None, string "true", 1) → False.
    """
    client_cfg = clients.get(client_id)
    if not isinstance(client_cfg, dict):
        return False
    return client_cfg.get("worker_authorized") is True
