"""Manifest content + cross-layer (catalog <-> M2 action_registry) drift guards."""

from __future__ import annotations

from dataclasses import fields

import pytest

from os_organism.EC.contracts import facet_model
from os_organism.EC.contracts.capability_manifest import (
    CLUSTER_FILE_ACCESS,
    CLUSTER_OBSERVER_CONTROL,
    MANIFEST,
    McpParam,
    PollBinding,
    ToolCapability,
    _validate,
    declared_clusters,
    write_tool_names,
)
from os_organism.EC.contracts.tool_catalog import catalog_tool_names
from os_organism.M2.flow.action_registry import REGISTRY, ActionCategory

pytestmark = [
    pytest.mark.os_organism_proof("shared.tool_catalog_contract.oracle.contracts"),
    pytest.mark.os_organism_proof("m2.action_vocabulary.wiring.contracts"),
]

# The file-access tools: every cross-layer agreement with M2's REGISTRY below
# is about these. The observer_control pair (BL-192 AP-6b) routes outside the
# file vocabulary and has its own exact assertions.
FILE_TOOLS = {n: cap for n, cap in MANIFEST.items() if cap.cluster == CLUSTER_FILE_ACCESS}
OBSERVER_ENTRIES = {
    "observer_request_scan": ("request_scan", ("POST", "/ops/observer/request-scan")),
    "observer_configure_schedule": (
        "configure_schedule",
        ("POST", "/ops/observer/configure-schedule"),
    ),
}

# Params handled entirely in the adapter, not present as an action params_type
# field (mirrors the former test-local table in test_adapter_parity).
ADAPTER_CONTROL_PARAMS = {
    "access_edit": {"dry_run"},
    # `full` is a whole-file-mode switch handled in the adapter (route "read" vs
    # "read_preview" per path); it is not a ReadMultiParams field.
    "access_read_multi": {"full"},
}
# Action params_type fields deliberately not advertised to the model.
ACTION_ONLY_PARAMS = {
    "access_search_content": {"context_lines"},
    "access_tree": {"exclude_patterns"},
}


# Manifest content


def test_manifest_covers_every_catalog_tool() -> None:
    assert set(MANIFEST) == set(catalog_tool_names())


def test_cluster_and_special_are_catalog_sourced() -> None:
    from os_organism.EC.contracts.tool_catalog import _CATALOG

    for name, cap in MANIFEST.items():
        assert cap.cluster == _CATALOG[name]["cluster"], name
        assert cap.special is _CATALOG[name]["special"], name
    assert [n for n, cap in MANIFEST.items() if cap.special] == ["access_poll"]


def test_fields_sourced_from_catalog() -> None:
    # Spot-check a representative read + write tool against the catalog SSoT.
    from os_organism.EC.contracts.tool_catalog import _CATALOG

    for name in ("access_read", "access_write"):
        cap = MANIFEST[name]
        spec = _CATALOG[name]
        assert cap.channels == tuple(spec["channels"])
        assert cap.http_endpoint == spec["http_endpoint"]
        assert cap.http_method == spec["http_method"]
        assert cap.governance_fields == tuple(spec["governance_fields"])
        assert cap.mcp_docstring == spec["mcp_docstring"]
        assert cap.mcp_hint == spec["mcp_hint"]
        assert cap.parameters is spec["parameters"]
        assert cap.required == tuple(spec["required"])


def test_action_derivation() -> None:
    # The two non-1:1 tools: multi-action edit and the actionless meta poll.
    assert MANIFEST["access_edit"].actions == ("edit", "edit_dry_run")
    assert MANIFEST["access_poll"].actions == ()
    # Every other file tool is a single action = its name minus the access_ prefix.
    for name, cap in FILE_TOOLS.items():
        if name in ("access_edit", "access_poll"):
            continue
        assert cap.actions == (name.removeprefix("access_"),)
    # The observer_control entries name their one action explicitly.
    for name, (action, _route) in OBSERVER_ENTRIES.items():
        assert MANIFEST[name].actions == (action,), name
    assert set(MANIFEST) == set(FILE_TOOLS) | set(OBSERVER_ENTRIES)


# Facet meta-model profile conformance (repo-wide)


def _walk_keywords(node):
    """Yield every schema-node keyword key (not property names) recursively."""
    if not isinstance(node, dict):
        return
    yield from node.keys()
    props = node.get("properties")
    if isinstance(props, dict):
        for prop_node in props.values():
            yield from _walk_keywords(prop_node)
    items = node.get("items")
    if items is not None:
        yield from _walk_keywords(items)


def test_all_param_schemas_within_facet_model_profile() -> None:
    for name, cap in MANIFEST.items():
        for param, schema in cap.parameters.items():
            forbidden = facet_model.unknown_keywords(_walk_keywords(schema))
            assert not forbidden, f"{name}.{param} uses forbidden keyword(s): {forbidden}"


def test_every_live_catalog_keyword_maps_to_a_facet_or_structure() -> None:
    """The keywords the catalog actually uses are all modelled (no accidents)."""
    used: set[str] = set()
    for cap in MANIFEST.values():
        for schema in cap.parameters.values():
            used.update(_walk_keywords(schema))
    assert used <= facet_model.PROFILE_KEYWORDS
    for keyword in used - facet_model.STRUCTURAL_KEYWORDS:
        assert facet_model.facet_for_keyword(keyword) is not None


# Builder validation (malformed record -> ValueError at construction)


def _cap(**overrides) -> ToolCapability:
    base = dict(
        name="access_read",
        cluster=CLUSTER_FILE_ACCESS,
        special=False,
        channels=("worker", "mcp"),
        http_endpoint="/access_read",
        http_method="POST",
        governance_fields=("client_id",),
        worker_description="Read a file.",
        mcp_docstring="Read a file.",
        mcp_hint="read_only",
        mcp_brevity_exempt=False,
        parameters={"path": {"type": "string", "description": "p"}},
        required=("path",),
        actions=("read",),
        exposure_kind={"mcp": "tool", "http": "tool", "worker": "tool"},
        bounds_keys=(),
        poll_binding=None,
        mcp_signature=(McpParam(name="path", kind="str", required=True),),
    )
    base.update(overrides)
    return ToolCapability(**base)


_EXPOSURE = {"mcp": "tool", "http": "tool", "worker": "tool"}

# One malformed (or explicitly admissible) record per row: `None` = accepted.
_VALIDATION = [
    pytest.param({"parameters": {"path": {"anyOf": [{"type": "string"}]}}}, "", id="forbidden-keyword"),
    # The typo guard the meta-model swap had to preserve.
    pytest.param({"parameters": {"path": {"type": "string", "descriptoin": "p"}}}, "descriptoin",
                 id="misspelled-keyword"),
    # Facet NAMES are not dialect spellings.
    pytest.param({"parameters": {"path": {"type": "string", "allows_null": True}}}, "allows_null",
                 id="facet-name-as-keyword"),
    pytest.param({"parameters": {"edits": {
        "type": "array", "description": "edits",
        "items": {"type": "object", "properties": {"old_text": {"tpye": "string"}}},
    }}}, "tpye", id="misspelled-keyword-in-items"),
    # A modelled facet the catalog does not use yet is still in-profile.
    pytest.param({"parameters": {"path": {"type": "string", "pattern": "^a", "nullable": True}}}, None,
                 id="declared-unused-facet-accepted"),
    pytest.param({"actions": ("read", "")}, "", id="blank-action"),
    pytest.param({"cluster": ""}, "cluster", id="cluster-empty"),
    pytest.param({"cluster": None}, "cluster", id="cluster-none"),
    pytest.param({"cluster": 7}, "cluster", id="cluster-non-string"),
    pytest.param({"cluster": "shell_access"}, "not in declared", id="cluster-undeclared"),
    pytest.param({"special": 1}, "special", id="special-non-bool"),
    # access_poll's shape: a special (meta) tool has no actions.
    pytest.param({"special": True, "actions": ()}, None, id="special-without-actions-accepted"),
    pytest.param({"special": False, "actions": ()}, "special=False", id="non-special-without-actions"),
    pytest.param({"special": True, "actions": ("read",)}, "special=True", id="special-with-actions"),
    pytest.param({"exposure_kind": {"mcp": "tool", "http": "tool"}}, "", id="exposure-not-total"),
    pytest.param({"exposure_kind": {**_EXPOSURE, "worker": "bogus"}}, "", id="exposure-unknown-value"),
    pytest.param({"bounds_keys": ("LINES", "")}, "", id="blank-bounds-key"),
    pytest.param({"mcp_signature": (McpParam(name="path", kind="bytes", required=True),)}, "",
                 id="mcp-kind-unknown"),
    pytest.param({"mcp_signature": (McpParam(name="path", kind="str", required=True, default="x"),)}, "",
                 id="required-param-with-default"),
    pytest.param({"mcp_signature": (McpParam(name="edits", kind="list[object]", required=True),)}, "",
                 id="list-object-without-item-schema"),
    pytest.param({"mcp_signature": (McpParam(name="path", kind="str", required=True, item_schema={"x": 1}),)},
                 "", id="item-schema-on-non-object"),
    pytest.param({"poll_binding": PollBinding(contract_name="x", http_bindings=(("GET",),))}, "",
                 id="poll-binding-malformed-route"),
    pytest.param({"poll_binding": PollBinding(contract_name="", http_bindings=(("GET", "/p"),))}, "",
                 id="poll-binding-blank-contract"),
]


@pytest.mark.tier_b
@pytest.mark.parametrize(("overrides", "refusal"), _VALIDATION)
def test_validate_judges_the_record(overrides, refusal) -> None:
    if refusal is None:
        assert _validate(_cap(**overrides)) is None
    else:
        with pytest.raises(ValueError, match=refusal):
            _validate(_cap(**overrides))


def test_edit_mcp_signature_carries_item_schema() -> None:
    edits = {mp.name: mp for mp in MANIFEST["access_edit"].mcp_signature}["edits"]
    assert edits.kind == "list[object]"
    assert edits.item_schema is not None and "properties" in edits.item_schema


# topology axes: exposure-kind, bounds_keys, poll_binding


# Tools that are deliberately NOT first-class on every transport. Each entry
# is a decision with an owner, not an oversight:
#   access_poll        one capability, three physical realizations (below).
# access_edit_range left this set at BL-084 AP-3: the worker grant AP-1
# deferred to MK was made (PL R7, worker_policy.yaml), and access_move joined
# uniformly, so every access_* tool but the poll meta-capability is now
# first-class on all three transports.
_NON_UNIFORM_EXPOSURE = {"access_poll"}


def test_exposure_kind_uniform_for_access_tools() -> None:
    # Every other access_* tool is first-class on every transport.
    for name, cap in FILE_TOOLS.items():
        if name in _NON_UNIFORM_EXPOSURE:
            continue
        assert cap.exposure_kind == {"mcp": "tool", "http": "tool", "worker": "tool"}, name


def test_observer_control_is_operator_route_only() -> None:
    """BL-192 AP-6b: the observer_control entries are on no channel and have no
    fileops route; their one realization is the S1 operator route."""
    for name, (_action, route) in OBSERVER_ENTRIES.items():
        cap = MANIFEST[name]
        assert cap.cluster == CLUSTER_OBSERVER_CONTROL, name
        assert cap.channels == () and cap.special is False, name
        assert (cap.http_endpoint, cap.http_method) == (None, None), name
        assert cap.operator_route == route, name
        assert cap.exposure_kind == {
            "mcp": "not-exposed", "http": "operator-route", "worker": "not-exposed"
        }, name
    for name, cap in FILE_TOOLS.items():
        assert cap.operator_route is None, name


def test_an_operator_route_entry_cannot_carry_a_channel_or_fileops_route() -> None:
    from os_organism.EC.contracts.capability_manifest import build_manifest
    from os_organism.EC.contracts.tool_catalog import _CATALOG, MCP, WORKER

    for change in (
        {"channels": (MCP,)},
        {"channels": (WORKER,)},
        {"http_endpoint": "/observer_request_scan", "http_method": "POST"},
        {"operator_route": ("GET", "/ops/observer/request-scan")},
        {"operator_route": ("POST", "/observer/request-scan")},
    ):
        catalog = dict(_CATALOG)
        catalog["observer_request_scan"] = {**_CATALOG["observer_request_scan"], **change}
        with pytest.raises(ValueError, match="operator"):
            build_manifest(catalog)


# The declared exposure shapes: the poll's asymmetry (one capability, three
# physical realizations, no HTTP tool route) and the two governed write verbs
# PL R7 made first-class on every transport.
_DECLARED_SHAPES = [
    pytest.param("access_poll", {"mcp": "tool", "http": "ops-route", "worker": "internal-loop"}, False,
                 id="access_poll"),
    pytest.param("access_edit_range", _EXPOSURE, True, id="access_edit_range"),
    pytest.param("access_move", _EXPOSURE, True, id="access_move"),
]


@pytest.mark.tier_b
@pytest.mark.parametrize(("name", "exposure", "http_route"), _DECLARED_SHAPES)
def test_record_has_its_declared_shape(name, exposure, http_route) -> None:
    cap = MANIFEST[name]
    assert cap.cluster == CLUSTER_FILE_ACCESS
    assert cap.exposure_kind == exposure
    assert (cap.http_endpoint is not None) is http_route
    assert (cap.http_method is not None) is http_route


def test_bounds_keys_match_declared_mapping() -> None:
    expected = {
        "access_read_preview": ("LINES",),
        "access_read_tail": ("LINES",),
        "access_read_multi": ("PATHS_LEN", "LINES", "BATCH_BYTE_CEILING"),
        "access_search_content": ("MAX_RESULTS", "CONTEXT_LINES"),
        "access_find": ("MAX_RESULTS", "MAX_SCANNED_ENTRIES"),
        "access_tree": ("MAX_DEPTH",),
    }
    for name, cap in MANIFEST.items():
        assert cap.bounds_keys == expected.get(name, ()), name


def test_poll_binding_only_on_access_poll_and_sourced_from_catalog() -> None:
    from os_organism.EC.contracts.tool_catalog import _CATALOG

    for name, cap in MANIFEST.items():
        if name == "access_poll":
            assert cap.poll_binding is not None
        else:
            assert cap.poll_binding is None, name

    poll = MANIFEST["access_poll"].poll_binding
    spec = _CATALOG["access_poll"]
    assert poll.contract_name == spec["contract_name"]
    assert poll.http_bindings == tuple((m, p) for m, p in spec["http_bindings"])


# Cross-layer: catalog manifest <-> M2 action_registry
#
# cross-layer-binding trigger: agreement here is a TEST assertion, not a
# runtime import (the leaf must not import M2). If a runtime "action not found
# in registry" mismatch ever appears, evaluate a stronger binding than this.


def test_manifest_and_registry_cover_same_actions() -> None:
    """Every routable action belongs to a declared tool, and vice versa.

    Restored to a plain equality at BL-084 AP-3 WO-3-C. WO-3-A had to widen it
    for one AP because `access_move` was staged outside `_CATALOG` -- its
    action was registered (that is where a verb becomes governable) while the
    tool itself was served by nothing. The tool is in the catalog now, so the
    exception is gone rather than left standing as a hole the next staged tool
    could slip through.
    """
    covered_actions = set().union(*(set(cap.actions) for cap in FILE_TOOLS.values()))
    assert covered_actions == set(REGISTRY)
    assert MANIFEST["access_poll"].actions == ()
    # The observer_control actions are outside the file vocabulary entirely.
    observer = set().union(*(set(MANIFEST[n].actions) for n in OBSERVER_ENTRIES))
    assert observer == {"request_scan", "configure_schedule"}
    assert observer.isdisjoint(REGISTRY)


_HINT_CATEGORY = {
    "read_only": ActionCategory.READ,
    "write": ActionCategory.WRITE,
    "destructive": ActionCategory.WRITE,
}


def test_single_action_tools_hint_agrees_with_action_category() -> None:
    """mcp_hint read_only <=> READ, write|destructive <=> WRITE for every
    single-action tool -- the catalog's risk classifier and M2's routing
    category cannot disagree about whether a tool mutates."""
    single = {n: cap for n, cap in FILE_TOOLS.items() if len(cap.actions) == 1}
    assert single, "no single-action tools found"
    for name, cap in single.items():
        (action,) = cap.actions
        assert REGISTRY[action].category is _HINT_CATEGORY[cap.mcp_hint], name


def test_multi_action_and_special_tools_are_the_declared_exceptions() -> None:
    edit = MANIFEST["access_edit"]
    assert edit.actions == ("edit", "edit_dry_run")
    assert REGISTRY["edit"].category is ActionCategory.WRITE
    assert REGISTRY["edit_dry_run"].category is ActionCategory.READ
    poll = MANIFEST["access_poll"]
    assert poll.special is True and poll.actions == ()
    exceptions = {n for n, cap in MANIFEST.items() if len(cap.actions) != 1}
    assert exceptions == {"access_edit", "access_poll"}


def test_manifest_parameters_match_registry_params() -> None:
    for name, cap in FILE_TOOLS.items():
        parameters = set(cap.parameters)
        assert set(cap.required) <= parameters, name
        for action in cap.actions:
            param_fields = {f.name for f in fields(REGISTRY[action].params_type)}
            adapter_params = ADAPTER_CONTROL_PARAMS.get(name, set())
            action_only_params = ACTION_ONLY_PARAMS.get(name, set())
            assert parameters - param_fields == adapter_params, (name, action)
            assert param_fields - parameters == action_only_params, (name, action)


# mcp_hint <-> ActionCategory consistency (load-bearing governance guard)


def test_mcp_hint_agrees_with_action_category() -> None:
    """For every tool: (mcp_hint in {write, destructive}) <=> (any action is WRITE).

    Nails the worker's write classification (mcp_hint -> WRITE_TOOL_NAMES) to the
    governance read/write classification (ActionCategory, drives auto-vs-workflow
    approval). NOT 1:1 at the action level -- access_edit has mcp_hint=destructive
    with actions edit(WRITE)+edit_dry_run(READ). A mismatch is a FINDING (real
    drift), not a bug in this assertion: STOP and report, do not "fix".
    """
    for name, cap in FILE_TOOLS.items():
        hint_is_mutating = cap.mcp_hint in ("write", "destructive")
        any_action_writes = any(
            REGISTRY[action].category is ActionCategory.WRITE for action in cap.actions
        )
        assert hint_is_mutating == any_action_writes, (
            name,
            cap.mcp_hint,
            [(a, REGISTRY[a].category.value) for a in cap.actions],
        )


def test_write_tool_names_derivation() -> None:
    from os_organism.EC.contracts.tool_catalog import WORKER

    assert write_tool_names() == frozenset(
        name
        for name, cap in MANIFEST.items()
        if cap.mcp_hint in ("write", "destructive") and WORKER in cap.channels
    )
    # Every mutating file tool is a worker tool, so the set is the same as
    # before the observer_control entries, which are no worker tools.
    assert write_tool_names() == frozenset(
        name for name, cap in FILE_TOOLS.items() if cap.mcp_hint in ("write", "destructive")
    )
    assert write_tool_names().isdisjoint(OBSERVER_ENTRIES)


# --- test-copy seam (BL-165 AP-5): a fixture cluster never touches production


def _probe_catalog() -> dict:
    from os_organism.EC.contracts import tool_catalog

    catalog = dict(tool_catalog._CATALOG)
    spec = dict(catalog["access_stat"])
    spec.update(cluster="probe", actions=("run",), http_endpoint="/probe_run")
    catalog["probe_run"] = spec
    return catalog


def test_a_test_copy_declares_its_own_cluster_and_actions() -> None:
    from os_organism.EC.contracts.capability_manifest import build_manifest

    with pytest.raises(ValueError, match="probe"):
        build_manifest(_probe_catalog())  # the closed production vocabulary
    copy = build_manifest(
        _probe_catalog(),
        clusters=frozenset({CLUSTER_FILE_ACCESS, CLUSTER_OBSERVER_CONTROL, "probe"}),
    )
    assert copy["probe_run"].cluster == "probe"
    assert copy["probe_run"].actions == ("run",)
    assert declared_clusters(copy) == ("file_access", "observer_control", "probe")
    # Production is untouched.
    assert declared_clusters() == ("file_access", "observer_control")
    assert "probe_run" not in MANIFEST
    assert build_manifest() == MANIFEST
