# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Client Release Generator"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/generator/__init__.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Public API of the client-release generator: Agent Specs and lifecycle scripts from canonical Registry rows."
# DocID: "c5d6e7f8a9b0123456789012345cdef3"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: []
# ---
"""
Client-release generator — canonical Registry rows -> Agent Spec + scripts.

One generated artefact per fact: the Spec says what the Device Agent may
resolve, the start script says what the container is launched with, and both
come from the same row. Nothing here reads a legacy script or a manifest;
the Registry is the only input, which is what makes the output verifiable
against the row that produced it.
"""
from Gepetto.EC.registry.generator.core import (
    GeneratedFile,
    GenerationError,
    ProfileRefusal,
    ReleaseResult,
    check_generatable,
    generate_client_release,
    verify_specs,
)

__all__ = [
    "GeneratedFile",
    "GenerationError",
    "ProfileRefusal",
    "ReleaseResult",
    # The callable authority on "would this row generate?" — the same
    # verdict `generate_client_release` acts on, askable without writing
    # anything (BL-152 AP-1).
    "check_generatable",
    "generate_client_release",
    "verify_specs",
]
