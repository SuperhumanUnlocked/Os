"""Tool capability manifest -- one typed record per tool, built from the catalog.

The record carries Axis-A declaration truth (catalog-sourced)
plus the `cluster` namespace and `action` name(s) as STRINGS. The M2-side
classification (ActionCategory / params_type) is NOT imported here -- that would
invert layering (contracts -> M2); cross-layer agreement lives in the tests.

Scope: the record, its builder and build-time validation, the per-transport
topology axes (exposure kind, bounds keys, poll binding) and the MCP signature
source the generated adapters register from.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from Gepetto.EC.contracts import facet_model, tool_catalog

# Capability clusters: the thin capability-group namespace every catalog entry
# declares in its `cluster` key. One value today; projections/grants may filter
# by it. No lifecycle machinery. _DECLARED_CLUSTERS is the closed vocabulary a
# catalog entry is validated against at import (declared_clusters() reports the
# clusters actually in use).
CLUSTER_FILE_ACCESS = "file_access"
# BL-192 AP-6b: the Observer control actions, realized only by operator routes.
CLUSTER_OBSERVER_CONTROL = "observer_control"
_DECLARED_CLUSTERS: frozenset[str] = frozenset({CLUSTER_FILE_ACCESS, CLUSTER_OBSERVER_CONTROL})

# The JSON-Schema profile a catalog param schema must stay inside is no longer
# a keyword list here: it is the static, versioned facet meta-model in
# facet_model.py (facet_model.PROFILE_KEYWORDS = facet spellings + structural
# keys). Composition/reference keywords ($ref, anyOf, ...) are outside it and
# still raise. Widening the profile = a new Facet record + a MODEL_VERSION
# bump there, never a tolerated keyword here.

# Leaf-side tool -> action-name derivation. Rule: strip the "access_" prefix;
# the two exceptions are the only non-1:1 tools: the multi-action tool below,
# and a catalog `special` tool (access_poll), which is realized as an MCP tool
# but has no action_registry action -- its actions tuple is legitimately empty
# ("action-names non-empty" means each NAME is non-blank, not that the tuple is
# non-empty). These action-name STRINGS are agreed against M2
# action_registry.REGISTRY in the tests -- never by importing M2 here.
_MULTI_ACTION_TOOLS: dict[str, tuple[str, ...]] = {
    "access_edit": ("edit", "edit_dry_run"),
}

# --- topology axes: declarative DATA, no execution change ---

# How a capability surfaces on a given transport. `tool` = first-class,
# model-selectable tool (an HTTP fileops route is the HTTP realization of a
# tool); `ops-route` = realized via operator/Ops GET bindings, not a fileops
# route (access_poll on HTTP); `internal-loop` = realized worker-side as a
# hidden blocking loop, never LLM-exposed (access_poll on worker); `not-exposed`
# = absent on that transport; `operator-route` = realized only by one S1
# operator route behind the operator check (observer_control on HTTP; such an
# entry is on no channel, so it is `not-exposed` on mcp and worker).
EXPOSURE_TOOL = "tool"
EXPOSURE_OPS_ROUTE = "ops-route"
EXPOSURE_INTERNAL_LOOP = "internal-loop"
EXPOSURE_NOT_EXPOSED = "not-exposed"
EXPOSURE_OPERATOR_ROUTE = "operator-route"
_EXPOSURE_VALUES = frozenset(
    {
        EXPOSURE_TOOL,
        EXPOSURE_OPS_ROUTE,
        EXPOSURE_INTERNAL_LOOP,
        EXPOSURE_NOT_EXPOSED,
        EXPOSURE_OPERATOR_ROUTE,
    }
)
# exposure_kind is TOTAL across exactly these transports.
_EXPOSURE_TRANSPORTS: tuple[str, ...] = ("mcp", "http", "worker")

# Per-call adapter INPUT bounds each capability enforces, by bounds.py constant
# name. REFERENCE ONLY -- enforcement is not relocated. DEFAULT_BYTE_CEILING
# is intentionally absent: bounds.py flags it as a file_ops OUTPUT safety cap,
# not a per-call adapter input bound. Tools absent here are unbounded (()).
# Every key is verified to resolve to a real bounds.py attribute in the tests
# (the leaf must not import file_service).
# bounds-relocation trigger: if MCP/HTTP bounds enforcement ever drifts,
# relocate enforcement to the capability keyed by these references.
_BOUNDS_KEYS: dict[str, tuple[str, ...]] = {
    "access_read_preview": ("LINES",),
    "access_read_tail": ("LINES",),
    "access_read_multi": ("PATHS_LEN", "LINES", "BATCH_BYTE_CEILING"),
    "access_search_content": ("MAX_RESULTS", "CONTEXT_LINES"),
    "access_find": ("MAX_RESULTS", "MAX_SCANNED_ENTRIES"),
    "access_tree": ("MAX_DEPTH",),
}


# --- MCP signature source: the data to regenerate each tool's current
# MCP function signature byte-identically (bundled mcp 1.x derives inputSchema
# from the signature). `kind` is the annotation KIND for MCP reproduction --
# SEPARATE from the canonical rich `parameters.items` (which serves Worker and
# future clients and stays untouched). `additionalProperties` is pydantic output,
# never a manifest keyword.
# list[object] = an array of objects with an explicit per-field item
# schema (access_edit.edits: old_text/new_text). It replaces the
# list[dict] flattening: the MCP schema enumerates the item's properties (no
# additionalProperties). str/int/bool/list[str] carry no item_schema.
_MCP_PARAM_KINDS = frozenset({"str", "int", "bool", "list[str]", "list[object]"})
_TYPE_TO_KIND: dict[str, str] = {"string": "str", "integer": "int", "boolean": "bool"}
# array element type -> annotation kind. object arrays are always rich
# (explicit properties) -- a propertyless object array raises in _param_kind.
_ITEMS_TYPE_TO_KIND: dict[str, str] = {"string": "list[str]", "object": "list[object]"}


# Facet keywords the MCP projection carries onto the wire, by facet name.
# Conservative rule (concept section 3): a projection emits only facets some
# catalog schema actually declares, so an unexercised facet cannot silently
# ship a wrong wire form. const/pattern/format/allows_null/examples are
# modelled but NOT sourced here -- facet_model records that omission per
# projection, and a test asserts this set agrees with those slots.
_EMITTED_CONSTRAINT_KEYWORDS: tuple[str, ...] = (
    "enum",
    "minimum",
    "maximum",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
)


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
    # the explicit item object schema for a `list[object]` param
    # (catalog-sourced: {type:object, properties, required}). None otherwise.
    # The MCP seam emits it inline via pydantic WithJsonSchema.
    item_schema: dict[str, Any] | None = None
    # catalog-sourced param prose; None when the schema declares none.
    description: str | None = None
    # catalog-sourced constraint facets, already in dialect spelling and
    # restricted to _EMITTED_CONSTRAINT_KEYWORDS. Empty when unconstrained.
    constraints: dict[str, Any] = field(default_factory=dict)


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


def _constraints_for(schema: dict[str, Any]) -> dict[str, Any]:
    """The emitted constraint facets a param schema declares, in model order."""
    return {k: schema[k] for k in _EMITTED_CONSTRAINT_KEYWORDS if k in schema}


def _mcp_param(tool: str, pname: str, schema: dict[str, Any], required: bool) -> McpParam:
    kind = _param_kind(pname, schema)
    # a list[object] param carries its explicit item object schema
    # (catalog-sourced), which the MCP seam emits inline.
    item_schema = dict(schema["items"]) if kind == "list[object]" else None
    common = {
        "item_schema": item_schema,
        "description": schema.get("description"),
        "constraints": _constraints_for(schema),
    }
    if required:
        return McpParam(name=pname, kind=kind, required=True, **common)
    # Optional -> the signature default must be sourced (guard: a sourcing gap
    # is a hard failure, not a silent None).
    if "default" not in schema:
        raise ValueError(f"{tool}.{pname}: optional param missing a sourced default")
    return McpParam(
        name=pname, kind=kind, required=False, default=schema["default"], **common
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

    Fields are catalog-sourced except `actions` (leaf-derived name strings).
    `cluster` and `special` are catalog declarations that no channel projection
    reads. `http_endpoint`/`http_method` are None for
    MCP-only meta tools (access_poll), which bind HTTP transport differently
    (catalog contract_name/http_bindings) -- tolerated, not required.

    record-versioning trigger: this record is in-process only. If it is ever
    serialized/persisted or read cross-process, add a `schema_version` field.
    """

    name: str
    cluster: str
    # True for a meta tool that realizes no routable action (access_poll);
    # _validate pins special <=> actions == ().
    special: bool
    channels: tuple[str, ...]
    http_endpoint: str | None
    http_method: str | None
    governance_fields: tuple[str, ...]
    worker_description: str | None
    mcp_docstring: str
    # effect-promotion trigger: `mcp_hint` is a transport-named field used
    # here as the risk classifier (read_only|write|destructive). If an API-line
    # or governance consumer needs a transport-neutral read/write/destructive
    # effect, promote it to `effect` and project `mcp_hint` from that.
    mcp_hint: str
    mcp_brevity_exempt: bool
    parameters: dict[str, Any]
    required: tuple[str, ...]
    actions: tuple[str, ...]
    # topology axes (declarative data; no execution change).
    exposure_kind: dict[str, str]
    bounds_keys: tuple[str, ...]
    poll_binding: PollBinding | None
    # ordered MCP-signature source (params + kind + defaults) sufficient
    # to regenerate the current MCP function signature byte-identically. The
    # registration seam consumes this; the worker projection does not.
    mcp_signature: tuple[McpParam, ...]
    # (method, path) of the S1 operator route that is the entry's only
    # realization (observer_control); None for every tool.
    operator_route: tuple[str, str] | None = None


def _actions_for_tool(name: str, spec: Mapping[str, Any]) -> tuple[str, ...]:
    """Action-name string(s) for a tool. Empty tuple for catalog `special` tools.

    A catalog entry outside the file vocabulary names its actions itself
    (`actions`, e.g. a test copy's `run_tests` -> `run`); no production entry
    does, so the derivation below is the production truth."""
    if spec["special"]:
        return ()
    if "actions" in spec:
        return tuple(spec["actions"])
    if name in _MULTI_ACTION_TOOLS:
        return _MULTI_ACTION_TOOLS[name]
    return (name.removeprefix("access_"),)


def _exposure_for(name: str, spec: dict[str, Any]) -> dict[str, str]:
    """Derive per-transport exposure-kind from catalog data.

    Data-driven, not hand-invented per tool:
      - mcp: `tool` if the MCP channel exposes it, else not-exposed.
      - http: `tool` if it has a fileops route (http_endpoint); else `ops-route`
        if it carries Ops http_bindings (access_poll); else not-exposed.
      - worker: `tool` if the WORKER channel exposes it; else `internal-loop`
        for the poll meta capability (hidden worker blocking loops); else
        not-exposed.
    Every access_* tool but access_poll carries an http_endpoint; only
    access_poll falls through to http_bindings. exposure vs adapter/route reality is asserted
    in the tests.
    """
    channels = spec["channels"]
    mcp = EXPOSURE_TOOL if tool_catalog.MCP in channels else EXPOSURE_NOT_EXPOSED

    if spec["http_endpoint"] is not None:
        http = EXPOSURE_TOOL
    elif spec.get("operator_route"):
        http = EXPOSURE_OPERATOR_ROUTE
    elif spec.get("http_bindings"):
        http = EXPOSURE_OPS_ROUTE
    else:
        http = EXPOSURE_NOT_EXPOSED

    if tool_catalog.WORKER in channels:
        worker = EXPOSURE_TOOL
    elif spec["special"]:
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
    """Recursively assert a param schema stays inside the facet meta-model.

    A schema node's KEYS must each be a facet spelling or a structural key
    declared in facet_model. Recurse into `properties` values and `items` --
    but property NAMES (the keys under `properties`) are identifiers, not
    keywords, so they are not checked. Fail-closed at import: a misspelled
    keyword and an undeclared extension are indistinguishable here, and both
    raise.
    """
    if not isinstance(node, dict):
        return
    forbidden = facet_model.unknown_keywords(node)
    if forbidden:
        raise ValueError(
            f"{ctx}: keyword(s) {list(forbidden)} are outside the "
            f"{facet_model.profile_description()}"
        )
    props = node.get("properties")
    if isinstance(props, dict):
        for prop_name, prop_node in props.items():
            _assert_schema_profile(prop_node, f"{ctx}.{prop_name}")
    items = node.get("items")
    if items is not None:
        _assert_schema_profile(items, f"{ctx}.items")


def _validate(cap: ToolCapability, clusters: frozenset[str] = _DECLARED_CLUSTERS) -> None:
    """Build-time record validation. Malformed -> ValueError (fails at import).

    Validates FORM only: JSON-Schema profile conformance, non-blank action
    names, cluster declared, special <=> no actions, exposure-kind totality + enum, non-blank
    bounds_keys, well-formed poll_binding. Cross-layer facts -- bounds_keys
    resolve to real bounds.py attributes, exposure matches adapter/route
    reality -- are asserted in the tests (the leaf must not import file_service).
    """
    if not isinstance(cap.cluster, str) or not cap.cluster.strip():
        raise ValueError(f"{cap.name}: cluster missing or not a string: {cap.cluster!r}")
    if cap.cluster not in clusters:
        raise ValueError(
            f"{cap.name}: cluster {cap.cluster!r} not in declared {sorted(clusters)}"
        )
    if not isinstance(cap.special, bool):
        raise ValueError(f"{cap.name}: special must be a bool, got {cap.special!r}")
    if cap.special != (cap.actions == ()):
        raise ValueError(
            f"{cap.name}: special={cap.special} but actions={cap.actions!r} "
            "(a special tool realizes no action; every other tool realizes one or more)"
        )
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

    if cap.operator_route is not None:
        # An operator-route entry is reachable through that route only: no
        # model-facing channel and no fileops route may carry it.
        method, path = cap.operator_route
        if method != "POST" or not path.startswith("/ops/"):
            raise ValueError(f"{cap.name}: operator_route {cap.operator_route!r} is not POST /ops/...")
        if cap.channels or cap.http_endpoint is not None or cap.special:
            raise ValueError(
                f"{cap.name}: an operator-route entry has no channel, no http_endpoint "
                f"and is not special (channels={cap.channels!r}, "
                f"http_endpoint={cap.http_endpoint!r})"
            )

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


def build_manifest(
    catalog: Mapping[str, Mapping[str, Any]] | None = None,
    *,
    clusters: frozenset[str] | None = None,
) -> dict[str, ToolCapability]:
    """One validated ``ToolCapability`` per catalog entry, in catalog order.

    ``catalog`` / ``clusters`` default to the production catalog and its
    closed cluster vocabulary. A caller passes both only to build a test copy
    (BL-165 AP-5: a fixture cluster is declared there, never here).
    """
    catalog = tool_catalog._CATALOG if catalog is None else catalog
    clusters = _DECLARED_CLUSTERS if clusters is None else clusters
    manifest: dict[str, ToolCapability] = {}
    for name, spec in catalog.items():
        # mcp_extra_params are NOT carried on ToolCapability (they are
        # MCP-signature source only), so _validate never sees them. Validate
        # them here against the same profile -- without this they would be the
        # one catalog region where a typo or an out-of-profile keyword could
        # reach a projection unchecked (the AP-1 gap).
        for pname, schema in spec.get("mcp_extra_params", {}).items():
            _assert_schema_profile(schema, f"{name}.mcp_extra_params.{pname}")
        cap = ToolCapability(
            name=name,
            cluster=spec["cluster"],
            special=spec["special"],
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
            actions=_actions_for_tool(name, spec),
            exposure_kind=_exposure_for(name, spec),
            bounds_keys=_BOUNDS_KEYS.get(name, ()),
            poll_binding=_poll_binding_for(spec),
            mcp_signature=_mcp_signature_for(name, spec),
            operator_route=(
                tuple(spec["operator_route"]) if spec.get("operator_route") else None
            ),
        )
        _validate(cap, clusters)
        manifest[name] = cap
    return manifest


MANIFEST: dict[str, ToolCapability] = build_manifest()


def write_tool_names() -> frozenset[str]:
    """Worker-channel tools whose mcp_hint denotes a mutating effect (write |
    destructive).

    The single source for the worker's WRITE_TOOL_NAMES -- replaces the former
    hardcoded set (guarded by an equality assertion in the worker tests). Only
    worker-channel tools: an operator-route entry (observer_control) is no
    worker tool, whatever its effect.
    """
    return frozenset(
        name
        for name, cap in MANIFEST.items()
        if cap.mcp_hint in ("write", "destructive") and tool_catalog.WORKER in cap.channels
    )


def declared_clusters(
    manifest: Mapping[str, ToolCapability] | None = None,
) -> tuple[str, ...]:
    """The clusters a manifest's entries declare, sorted and unique.

    For the production ``MANIFEST`` (the default) every value is a member of
    _DECLARED_CLUSTERS (_validate refuses any other at import), so this is the
    in-use subset of the closed vocabulary.
    """
    manifest = MANIFEST if manifest is None else manifest
    return tuple(sorted({cap.cluster for cap in manifest.values()}))
