# ---
# Header_Standard: "V1.4"
# Title: "M2 Clients Policy Loader"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.ClientsPolicy"
# FilePath: "Gepetto/M2/clients_policy.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "clients.yaml loader + worker_authorized gate (BL-032 AP-a3). Isolated from service.py to avoid the Router/S5 import chain during testing."
# DocID: "m2-cp-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pyyaml@6.0.1"
# ---
"""
M2 Clients Policy — BL-032 AP-a3.

Loader for MK/policies/clients.yaml and the `worker_authorized` MK-gate.
Intentionally isolated from service.py so tests can exercise these helpers
without triggering the Router/S5 import chain (which will only become
v2-compatible in AP-c1/c2/c3).

Public API:
  load_clients(policies_dir=None) -> dict[str, dict]
  is_worker_authorized(clients, client_id) -> bool

service.py re-uses both via `from .clients_policy import ...`.
"""
from __future__ import annotations

import logging
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

# MK/policies directory, co-located with the Gepetto repo layout.
# Duplicated with service.py by design: this module must stay importable
# without pulling in service.py's Router/S5 dependency chain.
MK_POLICIES_DIR = Path(__file__).parent.parent / "MK" / "policies"


def load_clients(policies_dir: Path | None = None) -> dict[str, dict]:
    """Load clients.yaml — client definitions keyed by client_id (BL-032 AP-a3).

    Returns the `clients` subtree as a dict: {client_id: {type, worker_authorized, ...}}.
    Missing file → empty dict + warning (fail-open read; consumers apply their own
    fail-closed defaults via `is_worker_authorized`).
    """
    path = (policies_dir or MK_POLICIES_DIR) / "clients.yaml"
    if not path.exists():
        logger.warning("clients.yaml not found: %s", path)
        return {}
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return raw.get("clients", {}) if raw else {}


def is_worker_authorized(clients: dict[str, dict], client_id: str) -> bool:
    """Return True if client is worker-authorized; fail-closed (BL-032 AP-a3).

    Contract: returns False for unknown clients, missing field, or non-True values.
    Caller should pass the dict from load_clients() (or app.state.clients).

    BL-032 note: this gate is read here in AP-a3 but NOT yet enforced in routing.
    Routing integration (Worker path deny for worker_authorized=False) arrives in
    AP-c1 together with the profile.worker_capable gate.
    """
    client = clients.get(client_id)
    if not client:
        return False
    return client.get("worker_authorized", False) is True
