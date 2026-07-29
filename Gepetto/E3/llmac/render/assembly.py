# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Rendered Launch Assembly"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacRender.Assembly"
# FilePath: "Gepetto/E3/llmac/render/assembly.py"
# Layer: "Adapter"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   RenderResult + E3 identity refs -> RenderedLaunchV1: assembly, payload digest, the three
#   correctness proofs and drift classification with a real re-render. Owns no rendering
#   rule — every argv token comes from the instrument.
# DocID: "023cb82aafa5d835275ac219356e7bb9461daa85eb5fbcf094a5026dc7e0bf91"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.RenderedLaunchV1", "E3.LlmacRender.E3Adapter", "Gepetto.EC.Launch.Renderer"]
# DependsOn: []
# ---

"""Proof 3 lives here rather than in the contract: semantic consistency means the artifact
reproduces from the same inputs through the same renderer, and only this module can hold
both ends. The contract stays a contract and imports no renderer.
"""

from __future__ import annotations

from Gepetto.E3.llmac.contracts import rendered_launch_v1 as rd
from Gepetto.E3.llmac.render import e3_adapter
from Gepetto.EC.launch import renderer


class AssemblyError(ValueError):
    pass


COMPARED_FIELDS = ("argv", "entrypoint_len", "environment", "secret_bindings")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AssemblyError(message)


def _bindings(result) -> list:
    return [
        {"ref": binding.ref, "destination": binding.destination, "name": binding.name}
        for binding in result.secret_bindings
    ]


def render_result(profile: object, resolved_launch: object, evidence_records=()):
    """Plan then render. Two typed refusals stay two typed refusals."""
    plan = e3_adapter.build_plan(profile, resolved_launch, evidence_records)
    try:
        return plan, renderer.render(plan)
    except renderer.RenderError as exc:
        raise AssemblyError(f"the plan does not render: {exc}") from exc


def assemble(profile: object, resolved_launch: object, evidence_records=()) -> dict:
    """One call: two sealed records in, one certified COMMAND_READY payload out."""
    record, descriptor = e3_adapter.certified_inputs(profile, resolved_launch, evidence_records)
    _plan, result = render_result(record, descriptor, evidence_records)
    payload = {
        "rendered_launch_schema_version": rd.RENDERED_LAUNCH_SCHEMA_VERSION,
        "startup_profile_hash": record["startup_profile_hash"],
        "profile_record_id": record["profile_record_id"],
        "resolved_launch_hash": descriptor["resolved_launch_hash"],
        "renderer_id": result.renderer_id,
        "renderer_version": result.renderer_version,
        "runtime_family": record["technical_config"]["runtime"]["family"],
        # The only status this slice can honestly claim; EXECUTABLE needs W6-B.
        "render_status": rd.STATUS_COMMAND_READY,
        "argv": list(result.argv),
        "entrypoint_len": result.entrypoint_len,
        "environment": dict(result.environment),
        "secret_bindings": _bindings(result),
    }
    payload[rd.RENDERED_DIGEST_FIELD] = rd.compute_rendered_digest(payload)
    try:
        # Proof 2 (the digest reproduces) and Proof 1 (the refs are the inputs' own).
        rd.verify_input_identity(payload, profile=record, resolved_launch=descriptor)
    except rd.RenderedLaunchError as exc:
        raise AssemblyError(f"the assembled payload does not certify: {exc}") from exc
    return payload


def verify_semantic_consistency(
    artifact: object, *, profile: object, resolved_launch: object, evidence_records=()
) -> dict:
    """Proof 3, now real: the payload must reproduce from profile + metadata + strategy.

    Compared field by field rather than by digest alone, so a failure names the surface that
    diverged instead of only reporting that something did.
    """
    block = rd.validate_rendered_launch(artifact)
    reproduced = assemble(profile, resolved_launch, evidence_records)
    for field in COMPARED_FIELDS:
        _require(
            block[field] == reproduced[field],
            f"{field} is not reproducible from the inputs and the renderer: artifact "
            f"{block[field]!r}, re-rendered {reproduced[field]!r}",
        )
    _require(
        block[rd.RENDERED_DIGEST_FIELD] == reproduced[rd.RENDERED_DIGEST_FIELD],
        f"the payload digest is not reproducible: artifact "
        f"{block[rd.RENDERED_DIGEST_FIELD]!r}, re-rendered {reproduced[rd.RENDERED_DIGEST_FIELD]!r}",
    )
    return block


def classify_drift(
    artifact: object, *, profile: object, resolved_launch: object, evidence_records=()
) -> str:
    """The AP-3 classifier with its re-render callable wired to the real instrument."""
    return rd.classify_drift(
        artifact,
        profile=profile,
        resolved_launch=resolved_launch,
        renderer_id=renderer.RENDERER_ID,
        renderer_version=renderer.RENDERER_VERSION,
        rerender=lambda: assemble(profile, resolved_launch, evidence_records),
    )


def proofs_answered() -> tuple:
    """All three: this module is what the contract's seam was waiting for."""
    return rd.PROOFS
