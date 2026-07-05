# ---
# Header_Standard: "V1.4"
# Title: "Tool Capability Manifest"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.CapabilityManifest"
# FilePath: "Gepetto/EC/contracts/capability_manifest.py"
# Layer: "Contract"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   Production ToolCapability manifest -- the joined Axis-A capability record,
#   promoted from the former test-only _operation_manifest(). One record per
#   tool: catalog-sourced declaration (name, channels, HTTP binding, param
#   schema, MCP/worker text, mcp_hint) plus the thin `toolset` namespace and
#   leaf-derived action-name strings. Builder validates every record on
#   construction (JSON-Schema Phase-1 profile + non-blank action names +
#   toolset present). stdlib-only leaf: imports ONLY tool_catalog; the M2-side
#   category/params_type agreement stays TEST-asserted (a contracts leaf must
#   not import M2). First live consumer: worker WRITE_TOOL_NAMES via
#   write_tool_names().
# DocID: "bl090-capability-manifest-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "Gepetto.EC.Contracts.ToolCatalog"
# ---

"""Tool capability manifest -- one typed record per tool, built from the catalog.

Promotes the BL-069 test-only `_operation_manifest()` join to a production,
stdlib-only leaf. The record carries Axis-A declaration truth (catalog-sourced)
plus the `toolset` namespace and `action` name(s) as STRINGS. The M2-side
classification (ActionCategory / params_type) is NOT imported here -- that would
invert layering (contracts -> M2); cross-layer agreement lives in the tests.

Phase-1 scope (BL-090 AP-1): the record + builder + build-time validation. The
per-transport exposure-kind / bounds_key / poll_binding topology axes arrive in
AP-2; MCP store-driven param registration in AP-3.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from Gepetto.EC.contracts import tool_catalog

# Thin capability-group namespace. One value in Phase 1; projections/grants may
# filter by it. No lifecycle machinery (§3.2).
TOOLSET_FILE_ACCESS = "file_access"

# Phase-1 JSON-Schema profile (§3.2.1): the param subset every live Axis-A
# format can express AND the hand-written Pydantic (Axis B) can validate.
# Composition/reference keywords ($ref, anyOf, ...) are forbidden until the
# git/SQL ToolSet BL defines the richer subset + a static meta-model.
_ALLOWED_SCHEMA_KEYWORDS = frozenset(
    {"type", "description", "properties", "required", "items", "enum", "default"}
)

# Leaf-side tool -> action-name derivation. Rule: strip the "access_" prefix;
# the two exceptions below are the only non-1:1 tools. These action-name STRINGS
# are agreed against M2 action_registry.REGISTRY in the tests (§2.9, §3.4) --
# never by importing M2 here.
_MULTI_ACTION_TOOLS: dict[str, tuple[str, ...]] = {
    "access_edit": ("edit", "edit_dry_run"),
}
# Meta/poll capability: realized as an MCP tool but has no action_registry
# action (its actions tuple is legitimately empty; do not treat empty as an
# error -- "action-names non-empty" means each NAME is non-blank, not that the
# tuple is non-empty).
_META_TOOLS: frozenset[str] = frozenset({"access_poll"})

# --- AP-2 topology axes (§3.2, §2.5): declarative DATA, no execution change ---

# How a capability surfaces on a given transport. `tool` = first-class,
# model-selectable tool (an HTTP fileops route is the HTTP realization of a
# tool); `ops-route` = realized via operator/Ops GET bindings, not a fileops
# route (access_poll on HTTP); `internal-loop` = realized worker-side as a
# hidden blocking loop, never LLM-exposed (access_poll on worker); `not-exposed`
# = absent on that transport.
EXPOSURE_TOOL = "tool"
EXPOSURE_OPS_ROUTE = "ops-route"
EXPOSURE_INTERNAL_LOOP = "internal-loop"
EXPOSURE_NOT_EXPOSED = "not-exposed"
_EXPOSURE_VALUES = frozenset(
    {EXPOSURE_TOOL, EXPOSURE_OPS_ROUTE, EXPOSURE_INTERNAL_LOOP, EXPOSURE_NOT_EXPOSED}
)
# exposure_kind is TOTAL across exactly these transports.
_EXPOSURE_TRANSPORTS: tuple[str, ...] = ("mcp", "http", "worker")

# Per-call adapter INPUT bounds each capability enforces, by bounds.py constant
# name. REFERENCE ONLY -- enforcement is not relocated (§4). DEFAULT_BYTE_CEILING
# is intentionally absent: bounds.py flags it as a file_ops OUTPUT safety cap,
# not a per-call adapter input bound. Tools absent here are unbounded (()).
# Every key is verified to resolve to a real bounds.py attribute in the tests
# (the leaf must not import file_service).
# §8c bounds-relocation trigger: if MCP/HTTP bounds enforcement ever drifts,
# relocate enforcement to the capability keyed by these references.
_BOUNDS_KEYS: dict[str, tuple[str, ...]] = {
    "access_read_preview": ("LINES",),
    "access_read_tail": ("LINES",),
    "access_read_multi": ("PATHS_LEN", "LINES", "BATCH_BYTE_CEILING"),
    "access_search_content": ("MAX_RESULTS", "CONTEXT_LINES"),
    "access_find": ("MAX_RESULTS", "MAX_SCANNED_ENTRIES"),
    "access_tree": ("MAX_DEPTH",),
}


# --- AP-3b MCP signature source: the data to regenerate each tool's current
# MCP function signature byte-identically (bundled mcp 1.x derives inputSchema
# from the signature). `kind` is the annotation KIND for MCP reproduction --
# SEPARATE from the canonical rich `parameters.items` (which serves Worker and
# future clients and stays untouched). `additionalProperties` is pydantic output
# for AP-3c, never a manifest keyword.
# list[object] (AP-3d) = an array of objects with an explicit per-field item
# schema (access_edit.edits: old_text/new_text). It replaces the AP-3c
# list[dict] flattening: the MCP schema enumerates the item's properties (no
# additionalProperties). str/int/bool/list[str] carry no item_schema.
_MCP_PARAM_KINDS = frozenset({"str", "int", "bool", "list[str]", "list[object]"})
_TYPE_TO_KIND: dict[str, str] = {"string": "str", "integer": "int", "boolean": "bool"}
# array element type -> annotation kind. object arrays are always rich
# (explicit properties) -- a propertyless object array raises in _param_kind.
_ITEMS_TYPE_TO_KIND: dict[str, str] = {"string": "list[str]", "object": "list[object]"}


@dataclass(frozen=True, slots=True)
class McpParam:
    """One MCP-signature parameter: name, annotation kind, required/default.

    `default` is meaningful only when `required` is False (a required param
    carries no default). Ordered position within ToolCapability.mcp_signature is
    the signature parameter order.
    """

    name: str
    kind: str
    required: bool
    default: Any = None
    # AP-3d: the explicit item object schema for a `list[object]` param
    # (catalog-sourced: {type:object, properties, required}). None otherwise.
    # The MCP seam emits it inline via pydantic WithJsonSchema.
    item_schema: dict[str, Any] | None = None


def _param_kind(name: str, schema: dict[str, Any]) -> str:
    """Annotation kind for an MCP param, derived from its catalog `type`/`items`."""
    ptype = schema["type"]
    if ptype == "array":
        items = schema.get("items", {})
        items_type = items.get("type")
        kind = _ITEMS_TYPE_TO_KIND.get(items_type)
        if kind is None:
            raise ValueError(f"{name}: unsupported array items type {items_type!r}")
        if kind == "list[object]" and "properties" not in items:
            raise ValueError(
                f"{name}: object-array items must carry explicit properties "
                "(no propertyless list[dict] -- AP-3d)"
            )
        return kind
    kind = _TYPE_TO_KIND.get(ptype)
    if kind is None:
        raise ValueError(f"{name}: unsupported param type {ptype!r}")
    return kind


def _mcp_signature_for(name: str, spec: dict[str, Any]) -> tuple[McpParam, ...]:
    """Ordered MCP signature: catalog `parameters` then `mcp_extra_params`.

    Reproduces the current hand-written MCP def: the worker param core (with
    defaults) followed by MCP-channel-only params. Required params take no
    default; optional params carry their sourced default value.
    """
    required = set(spec["required"])
    params: list[McpParam] = []
    for pname, schema in spec["parameters"].items():
        params.append(_mcp_param(name, pname, schema, pname in required))
    for pname, schema in spec.get("mcp_extra_params", {}).items():
        # MCP-only params are always optional (they carry signature defaults).
        params.append(_mcp_param(name, pname, schema, required=False))
    return tuple(params)


def _mcp_param(tool: str, pname: str, schema: dict[str, Any], required: bool) -> McpParam:
    kind = _param_kind(pname, schema)
    # AP-3d: a list[object] param carries its explicit item object schema
    # (catalog-sourced), which the MCP seam emits inline.
    item_schema = dict(schema["items"]) if kind == "list[object]" else None
    if required:
        return McpParam(name=pname, kind=kind, required=True, item_schema=item_schema)
    # Optional -> the signature default must be sourced (guard: a sourcing gap
    # is a hard failure, not a silent None).
    if "default" not in schema:
        raise ValueError(f"{tool}.{pname}: optional param missing a sourced default")
    return McpParam(
        name=pname, kind=kind, required=False, default=schema["default"], item_schema=item_schema
    )


@dataclass(frozen=True, slots=True)
class PollBinding:
    """HTTP transport binding for a poll capability (access_poll).

    Sourced verbatim from the catalog's contract_name/http_bindings. Describes
    where the poll capability is realized on HTTP (Ops GET routes) -- it does
    not route or execute anything.
    """

    contract_name: str
    http_bindings: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class ToolCapability:
    """One tool's joined Axis-A capability record.

    Fields are catalog-sourced except `toolset` (the namespace) and `actions`
    (leaf-derived name strings). `http_endpoint`/`http_method` are None for
    MCP-only meta tools (access_poll), which bind HTTP transport differently
    (catalog contract_name/http_bindings) -- tolerated, not required.

    §8c record-versioning trigger: this record is in-process only. If it is ever
    serialized/persisted or read cross-process, add a `schema_version` field.
    """

    name: str
    toolset: str
    channels: tuple[str, ...]
    http_endpoint: str | None
    http_method: str | None
    governance_fields: tuple[str, ...]
    worker_description: str | None
    mcp_docstring: str
    # §8c effect-promotion trigger: `mcp_hint` is a transport-named field used
    # here as the risk classifier (read_only|write|destructive). If an API-line
    # or governance consumer needs a transport-neutral read/write/destructive
    # effect, promote it to `effect` and project `mcp_hint` from that.
    mcp_hint: str
    mcp_brevity_exempt: bool
    parameters: dict[str, Any]
    required: tuple[str, ...]
    actions: tuple[str, ...]
    # AP-2 topology axes (declarative data; no execution change).
    exposure_kind: dict[str, str]
    bounds_keys: tuple[str, ...]
    poll_binding: PollBinding | None
    # AP-3b: ordered MCP-signature source (params + kind + defaults) sufficient
    # to regenerate the current MCP function signature byte-identically. The
    # AP-3c registration seam consumes this; the worker projection does not.
    mcp_signature: tuple[McpParam, ...]


def _actions_for_tool(name: str) -> tuple[str, ...]:
    """Action-name string(s) for a tool. Empty tuple for meta/poll tools."""
    if name in _META_TOOLS:
        return ()
    if name in _MULTI_ACTION_TOOLS:
        return _MULTI_ACTION_TOOLS[name]
    return (name.removeprefix("access_"),)


def _exposure_for(name: str, spec: dict[str, Any]) -> dict[str, str]:
    """Derive per-transport exposure-kind from catalog data (§2.5, §3.2).

    Data-driven, not hand-invented per tool:
      - mcp: `tool` if the MCP channel exposes it, else not-exposed.
      - http: `tool` if it has a fileops route (http_endpoint); else `ops-route`
        if it carries Ops http_bindings (access_poll); else not-exposed.
      - worker: `tool` if the WORKER channel exposes it; else `internal-loop`
        for the poll meta capability (hidden worker blocking loops); else
        not-exposed.
    Verified live: exactly the 14 access_* carry http_endpoint; only access_poll
    falls through to http_bindings. exposure vs adapter/route reality is asserted
    in the tests.
    """
    channels = spec["channels"]
    mcp = EXPOSURE_TOOL if tool_catalog.MCP in channels else EXPOSURE_NOT_EXPOSED

    if spec["http_endpoint"] is not None:
        http = EXPOSURE_TOOL
    elif spec.get("http_bindings"):
        http = EXPOSURE_OPS_ROUTE
    else:
        http = EXPOSURE_NOT_EXPOSED

    if tool_catalog.WORKER in channels:
        worker = EXPOSURE_TOOL
    elif name in _META_TOOLS:
        worker = EXPOSURE_INTERNAL_LOOP
    else:
        worker = EXPOSURE_NOT_EXPOSED

    return {"mcp": mcp, "http": http, "worker": worker}


def _poll_binding_for(spec: dict[str, Any]) -> PollBinding | None:
    """PollBinding from catalog contract_name/http_bindings (access_poll only)."""
    if not spec.get("http_bindings"):
        return None
    return PollBinding(
        contract_name=spec["contract_name"],
        http_bindings=tuple((m, p) for m, p in spec["http_bindings"]),
    )


def _assert_schema_profile(node: Any, ctx: str) -> None:
    """Recursively assert a param schema uses only Phase-1 profile keywords.

    A schema node's KEYS must be a subset of the allowed keywords. Recurse into
    `properties` values and `items` -- but property NAMES (the keys under
    `properties`) are identifiers, not keywords, so they are not checked.
    """
    if not isinstance(node, dict):
        return
    forbidden = set(node) - _ALLOWED_SCHEMA_KEYWORDS
    if forbidden:
        raise ValueError(
            f"{ctx}: forbidden JSON-Schema keyword(s) {sorted(forbidden)} "
            f"outside the Phase-1 profile {sorted(_ALLOWED_SCHEMA_KEYWORDS)}"
        )
    props = node.get("properties")
    if isinstance(props, dict):
        for prop_name, prop_node in props.items():
            _assert_schema_profile(prop_node, f"{ctx}.{prop_name}")
    items = node.get("items")
    if items is not None:
        _assert_schema_profile(items, f"{ctx}.items")


def _validate(cap: ToolCapability) -> None:
    """Build-time record validation. Malformed -> ValueError (fails at import).

    Validates FORM only: JSON-Schema profile conformance, non-blank action
    names, toolset present, exposure-kind totality + enum, non-blank
    bounds_keys, well-formed poll_binding. Cross-layer facts -- bounds_keys
    resolve to real bounds.py attributes, exposure matches adapter/route
    reality -- are asserted in the tests (the leaf must not import file_service).
    """
    if not cap.toolset:
        raise ValueError(f"{cap.name}: toolset missing")
    for action in cap.actions:
        if not action or not action.strip():
            raise ValueError(f"{cap.name}: blank action name in {cap.actions!r}")
    for param_name, schema in cap.parameters.items():
        _assert_schema_profile(schema, f"{cap.name}.{param_name}")

    # exposure_kind: TOTAL across exactly {mcp, http, worker}, each value in enum.
    if set(cap.exposure_kind) != set(_EXPOSURE_TRANSPORTS):
        raise ValueError(
            f"{cap.name}: exposure_kind transports {sorted(cap.exposure_kind)} "
            f"!= required {sorted(_EXPOSURE_TRANSPORTS)}"
        )
    for transport, value in cap.exposure_kind.items():
        if value not in _EXPOSURE_VALUES:
            raise ValueError(
                f"{cap.name}: exposure_kind[{transport!r}] = {value!r} "
                f"not in {sorted(_EXPOSURE_VALUES)}"
            )

    for key in cap.bounds_keys:
        if not key or not key.strip():
            raise ValueError(f"{cap.name}: blank bounds key in {cap.bounds_keys!r}")

    for mp in cap.mcp_signature:
        if mp.kind not in _MCP_PARAM_KINDS:
            raise ValueError(
                f"{cap.name}.{mp.name}: mcp kind {mp.kind!r} not in {sorted(_MCP_PARAM_KINDS)}"
            )
        if mp.required and mp.default is not None:
            raise ValueError(f"{cap.name}.{mp.name}: required param carries a default")
        # item_schema present iff list[object], and carries explicit properties.
        if mp.kind == "list[object]":
            if not (mp.item_schema and "properties" in mp.item_schema):
                raise ValueError(
                    f"{cap.name}.{mp.name}: list[object] needs an item_schema with properties"
                )
        elif mp.item_schema is not None:
            raise ValueError(f"{cap.name}.{mp.name}: item_schema only valid for list[object]")

    if cap.poll_binding is not None:
        pb = cap.poll_binding
        if not pb.contract_name or not pb.contract_name.strip():
            raise ValueError(f"{cap.name}: poll_binding.contract_name blank")
        if not pb.http_bindings:
            raise ValueError(f"{cap.name}: poll_binding has no http_bindings")
        for binding in pb.http_bindings:
            if len(binding) != 2 or not all(binding):
                raise ValueError(
                    f"{cap.name}: malformed poll http_binding {binding!r} "
                    "(expected non-empty (method, path))"
                )


def build_manifest() -> dict[str, ToolCapability]:
    """Build and validate the ToolCapability manifest from the tool catalog."""
    manifest: dict[str, ToolCapability] = {}
    for name, spec in tool_catalog._CATALOG.items():
        cap = ToolCapability(
            name=name,
            toolset=TOOLSET_FILE_ACCESS,
            channels=tuple(spec["channels"]),
            http_endpoint=spec["http_endpoint"],
            http_method=spec["http_method"],
            governance_fields=tuple(spec["governance_fields"]),
            worker_description=spec["worker_description"],
            mcp_docstring=spec["mcp_docstring"],
            mcp_hint=spec["mcp_hint"],
            mcp_brevity_exempt=bool(spec.get("mcp_brevity_exempt", False)),
            parameters=spec["parameters"],
            required=tuple(spec["required"]),
            actions=_actions_for_tool(name),
            exposure_kind=_exposure_for(name, spec),
            bounds_keys=_BOUNDS_KEYS.get(name, ()),
            poll_binding=_poll_binding_for(spec),
            mcp_signature=_mcp_signature_for(name, spec),
        )
        _validate(cap)
        manifest[name] = cap
    return manifest


MANIFEST: dict[str, ToolCapability] = build_manifest()


def write_tool_names() -> frozenset[str]:
    """Tools whose mcp_hint denotes a mutating effect (write | destructive).

    The single source for the worker's WRITE_TOOL_NAMES -- replaces the former
    hardcoded set (guarded by an equality assertion in the worker tests).
    """
    return frozenset(
        name for name, cap in MANIFEST.items() if cap.mcp_hint in ("write", "destructive")
    )
