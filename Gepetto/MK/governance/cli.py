# ---
# Header_Standard: "V1.4"
# Title: "MK Governance CLI"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Cli"
# FilePath: "Gepetto/MK/governance/cli.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Concept"
# Status: "Draft"
# Summary: >
#   Operator CLI for MK/governance.db. Target subcommands: client
#   list/show/set-name/set-approval/set-profile/set-limits/set-authz,
#   migrate-from-yaml. STUB — implementation in AP A-5, migration in A-6.
# DocID: "bca6510a050000000000000000000000"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Governance CLI — operator interface for MK/governance.db (BL-046 Slice 1).

STUB: Full CLI lands in AP A-5. The ``python -m Gepetto.MK.governance``
entry point (``__main__.py``) is intentionally deferred to A-5 as well —
creating it now would import a non-functional ``main`` and break discovery.
"""


def main() -> int:
    """CLI entry point. Implementation lands in A-5."""
    raise NotImplementedError("A-5")
