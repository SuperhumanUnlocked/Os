"""Manifest content + cross-layer (catalog <-> M2 action_registry) drift guards."""

from __future__ import annotations

from dataclasses import fields

import pytest

from Gepetto.EC.contracts import facet_model
from Gepetto.EC.contracts.capability_manifest import (
    CLUSTER_FILE_ACCESS,
    MANIFEST,
    McpParam,
    PollBinding,
    ToolCapability,
    _validate,
    declared_clusters,
    write_tool_names,
)
from Gepetto.EC.contracts.tool_catalog import catalog_tool_names
from Gepetto.M2.flow.action_registry import REGISTRY, ActionCategory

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


def test_all_records_carry_the_file_access_cluster() -> None:
    for cap in MANIFEST.values():
        assert cap.cluster == CLUSTER_FILE_ACCESS


def test_cluster_and_special_are_catalog_sourced() -> None:
    from Gepetto.EC.contracts.tool_catalog import _CATALOG

    for name, cap in MANIFEST.items():
        assert cap.cluster == _CATALOG[name]["cluster"], name
        assert cap.special is _CATALOG[name]["special"], name
    assert [n for n, cap in MANIFEST.items() if cap.special] == ["access_poll"]


def test_declared_clusters_is_sorted_unique_file_access() -> None:
    assert declared_clusters() == ("file_access",)


def test_fields_sourced_from_catalog() -> None:
    # Spot-check a representative read + write tool against the catalog SSoT.
    from Gepetto.EC.contracts.tool_catalog import _CATALOG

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
    # Every other tool is a single action = its name minus the access_ prefix.
    for name, cap in MANIFEST.items():
        if name in ("access_edit", "access_poll"):
            continue
        assert cap.actions == (name.removeprefix("access_"),)


def test_meta_tool_has_no_http_route() -> None:
    poll = MANIFEST["access_poll"]
    assert poll.http_endpoint is None
    assert poll.http_method is None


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


def test_validate_rejects_forbidden_schema_keyword() -> None:
    with pytest.raises(ValueError):
        _validate(_cap(parameters={"path": {"anyOf": [{"type": "string"}]}}))


def test_validate_rejects_misspelled_keyword() -> None:
    """The typo guard the meta-model swap had to preserve: `descriptoin`."""
    with pytest.raises(ValueError, match="descriptoin"):
        _validate(_cap(parameters={"path": {"type": "string", "descriptoin": "p"}}))


def test_validate_rejects_semantic_facet_name_used_as_a_keyword() -> None:
    """Facet NAMES are not dialect spellings -- `allows_null` is not a keyword."""
    with pytest.raises(ValueError, match="allows_null"):
        _validate(_cap(parameters={"path": {"type": "string", "allows_null": True}}))


def test_validate_rejects_misspelled_keyword_nested_in_items() -> None:
    """Recursion into `items` still carries the guard after the swap."""
    bad = {
        "type": "array",
        "description": "edits",
        "items": {"type": "object", "properties": {"old_text": {"tpye": "string"}}},
    }
    with pytest.raises(ValueError, match="tpye"):
        _validate(_cap(parameters={"edits": bad}))


def test_validate_accepts_a_declared_but_unused_facet_keyword() -> None:
    """A modelled facet the catalog doesn't use yet is still in-profile."""
    _validate(_cap(parameters={"path": {"type": "string", "pattern": "^a", "nullable": True}}))


def test_validate_rejects_blank_action_name() -> None:
    with pytest.raises(ValueError):
        _validate(_cap(actions=("read", "")))


@pytest.mark.parametrize("cluster", ["", "   ", None, 7])
def test_validate_rejects_missing_or_non_string_cluster(cluster) -> None:
    with pytest.raises(ValueError, match="cluster"):
        _validate(_cap(cluster=cluster))


def test_validate_rejects_undeclared_cluster() -> None:
    with pytest.raises(ValueError, match="not in declared"):
        _validate(_cap(cluster="shell_access"))


def test_validate_rejects_non_bool_special() -> None:
    with pytest.raises(ValueError, match="special"):
        _validate(_cap(special=1))


def test_validate_accepts_empty_actions_for_special_tool() -> None:
    # An empty actions tuple is legitimate for a special (meta) tool such as
    # access_poll; "action-names non-empty" means each NAME is non-blank.
    _validate(_cap(special=True, actions=()))


def test_validate_rejects_empty_actions_on_a_non_special_tool() -> None:
    with pytest.raises(ValueError, match="special=False"):
        _validate(_cap(special=False, actions=()))


def test_validate_rejects_actions_on_a_special_tool() -> None:
    with pytest.raises(ValueError, match="special=True"):
        _validate(_cap(special=True, actions=("read",)))


def test_validate_rejects_incomplete_exposure_kind() -> None:
    # Missing a transport -> not total.
    with pytest.raises(ValueError):
        _validate(_cap(exposure_kind={"mcp": "tool", "http": "tool"}))


def test_validate_rejects_unknown_exposure_value() -> None:
    with pytest.raises(ValueError):
        _validate(
            _cap(exposure_kind={"mcp": "tool", "http": "tool", "worker": "bogus"})
        )


def test_validate_rejects_blank_bounds_key() -> None:
    with pytest.raises(ValueError):
        _validate(_cap(bounds_keys=("LINES", "")))


def test_validate_rejects_unknown_mcp_kind() -> None:
    with pytest.raises(ValueError):
        _validate(_cap(mcp_signature=(McpParam(name="path", kind="bytes", required=True),)))


def test_validate_rejects_required_param_with_default() -> None:
    with pytest.raises(ValueError):
        _validate(
            _cap(mcp_signature=(McpParam(name="path", kind="str", required=True, default="x"),))
        )


def test_validate_rejects_list_object_without_item_schema() -> None:
    with pytest.raises(ValueError):
        _validate(_cap(mcp_signature=(McpParam(name="edits", kind="list[object]", required=True),)))


def test_validate_rejects_item_schema_on_non_object_kind() -> None:
    with pytest.raises(ValueError):
        _validate(
            _cap(
                mcp_signature=(
                    McpParam(name="path", kind="str", required=True, item_schema={"x": 1}),
                )
            )
        )


def test_edit_mcp_signature_carries_item_schema() -> None:
    edits = {mp.name: mp for mp in MANIFEST["access_edit"].mcp_signature}["edits"]
    assert edits.kind == "list[object]"
    assert edits.item_schema is not None and "properties" in edits.item_schema


def test_validate_rejects_malformed_poll_binding() -> None:
    with pytest.raises(ValueError):
        _validate(
            _cap(poll_binding=PollBinding(contract_name="x", http_bindings=(("GET",),)))
        )
    with pytest.raises(ValueError):
        _validate(_cap(poll_binding=PollBinding(contract_name="", http_bindings=(("GET", "/p"),))))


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
    for name, cap in MANIFEST.items():
        if name in _NON_UNIFORM_EXPOSURE:
            continue
        assert cap.exposure_kind == {"mcp": "tool", "http": "tool", "worker": "tool"}, name


def test_both_bl084_verbs_are_uniformly_exposed() -> None:
    """The MK decision, asserted as data -- now the other way.

    AP-1 withheld the worker surface and this test pinned the withholding.
    PL R7 granted it at AP-3, and access_move arrived on all three transports,
    so what the data has to say is that both governed write verbs are
    first-class everywhere. The `_NON_UNIFORM_EXPOSURE` guard above now covers
    this from the other side: anything but access_poll being non-uniform fails
    there.
    """
    for name in ("access_edit_range", "access_move"):
        assert MANIFEST[name].exposure_kind == {
            "mcp": "tool",
            "http": "tool",
            "worker": "tool",
        }, name


def test_access_poll_asymmetry_declared_as_data() -> None:
    # The asymmetry: one capability, three physical realizations.
    poll = MANIFEST["access_poll"]
    assert poll.exposure_kind == {
        "mcp": "tool",
        "http": "ops-route",
        "worker": "internal-loop",
    }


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
    from Gepetto.EC.contracts.tool_catalog import _CATALOG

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
    covered_actions = set().union(*(set(cap.actions) for cap in MANIFEST.values()))
    assert covered_actions == set(REGISTRY)
    assert MANIFEST["access_poll"].actions == ()


_HINT_CATEGORY = {
    "read_only": ActionCategory.READ,
    "write": ActionCategory.WRITE,
    "destructive": ActionCategory.WRITE,
}


def test_single_action_tools_hint_agrees_with_action_category() -> None:
    """mcp_hint read_only <=> READ, write|destructive <=> WRITE for every
    single-action tool -- the catalog's risk classifier and M2's routing
    category cannot disagree about whether a tool mutates."""
    single = {n: cap for n, cap in MANIFEST.items() if len(cap.actions) == 1}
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
    for name, cap in MANIFEST.items():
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
    for name, cap in MANIFEST.items():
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
    assert write_tool_names() == frozenset(
        name for name, cap in MANIFEST.items() if cap.mcp_hint in ("write", "destructive")
    )


# --- test-copy seam (BL-165 AP-5): a fixture cluster never touches production


def _probe_catalog() -> dict:
    from Gepetto.EC.contracts import tool_catalog

    catalog = dict(tool_catalog._CATALOG)
    spec = dict(catalog["access_stat"])
    spec.update(cluster="probe", actions=("run",), http_endpoint="/probe_run")
    catalog["probe_run"] = spec
    return catalog


def test_a_test_copy_declares_its_own_cluster_and_actions() -> None:
    from Gepetto.EC.contracts.capability_manifest import build_manifest

    with pytest.raises(ValueError, match="probe"):
        build_manifest(_probe_catalog())  # the closed production vocabulary
    copy = build_manifest(_probe_catalog(), clusters=frozenset({CLUSTER_FILE_ACCESS, "probe"}))
    assert copy["probe_run"].cluster == "probe"
    assert copy["probe_run"].actions == ("run",)
    assert declared_clusters(copy) == ("file_access", "probe")
    # Production is untouched.
    assert declared_clusters() == ("file_access",)
    assert "probe_run" not in MANIFEST
    assert build_manifest() == MANIFEST
