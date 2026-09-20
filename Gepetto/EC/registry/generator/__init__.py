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

# --- Emitter registration is the PACKAGE's job, not the caller's -------------
#
# BL-152 AP-4 WO-4a-L1 (F152-09). Registration happens as an import side effect
# of an emitter module, and until now every consumer performed that import
# itself:
#
#     import Gepetto.EC.registry.generator.tensorrt   # noqa: F401
#     import Gepetto.EC.registry.generator.vllm       # noqa: F401
#     from Gepetto.EC.registry.generator.core import check_generatable
#
# That made the answer to "would this row generate?" depend on what the CALLER
# remembered to import. Two consequences, and the second is the serious one:
#
#   * every consumer knew the names of the concrete emitters, so the Router —
#     which must not know a runtime family exists — carried `vllm` and
#     `tensorrt` in its source (CI-4/CI-9), and PL declined to certify that
#     boundary;
#   * a THIRD emitter would have been registered only where someone
#     remembered to add the line. Everywhere else the row would have read
#     `UNSUPPORTED_RUNTIME` — a refusal that looks exactly like a genuinely
#     unsupported runtime, from a row that is perfectly generatable.
#
# Importing them here makes `from Gepetto.EC.registry.generator import
# check_generatable` complete on its own: the package cannot be imported
# without its emitters, so no consumer can observe a half-registered one.
#
# EXPLICIT, not discovered — deliberately, and for the reason
# `core.register_emitter` already states: a family without an emitter must
# refuse loudly, never be silently skipped by a scan that found no plugin. The
# cost of an explicit list is that a new emitter module must be added to it,
# and `tests/test_generator_registration.py` fails if one is not.
#
# Imported for the side effect alone; nothing below is re-exported. Concrete
# emitter classes stay private to the package — a consumer that wants one is a
# consumer that has stopped going through `check_generatable`.
from Gepetto.EC.registry.generator import tensorrt as _tensorrt  # noqa: F401,E402
from Gepetto.EC.registry.generator import vllm as _vllm  # noqa: F401,E402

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
