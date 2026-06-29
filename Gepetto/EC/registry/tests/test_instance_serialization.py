# ---
# Header_Standard: "V1.4"
# Title: "Registry Instance Serialization Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_instance_serialization.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Drift guard: _instance_to_dict + InstanceWriteModel must stay complete vs the store column SSOT."
# DocID: "b1c2d3e4f5a6789012345678901bcd10"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["Gepetto.EC.Registry"]
# ---
"""
Drift guard for registry backup serialization.

``_INSTANCE_COLUMNS`` (store) is the single source of truth for the
runtime_instances column set. The backup serializer ``_instance_to_dict``
and the write validator ``InstanceWriteModel`` historically drifted behind
it (migration 007 added 7 UI/state columns that the serializer + validator
never picked up) — a silent recovery gap, since a backup omitting columns
loses them on restore.

These tests bind both surfaces to the store SSOT so the gap cannot silently
reopen: every live column must be serialized, and a full serialized row must
validate (so a complete backup round-trips through the import path's
``extra="forbid"`` validation).
"""
from __future__ import annotations

from dataclasses import fields

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import _INSTANCE_COLUMNS
from Gepetto.EC.registry.tooling import InstanceWriteModel, _instance_to_dict


def _sample() -> RuntimeInstance:
    """A minimal valid RuntimeInstance (defaults cover the rest)."""
    return RuntimeInstance(
        runtime_profile_id="vllm-test",
        model_id="test-model",
        runtime="vllm",
        device="spark",
        last_updated="2026-01-01T00:00:00+00:00",
        registered_at="2026-01-01T00:00:00+00:00",
        client_id="internal",
    )


def test_instance_to_dict_covers_all_store_columns():
    """The backup serializer must emit exactly the store column set."""
    keys = set(_instance_to_dict(_sample()).keys())
    assert keys == set(_INSTANCE_COLUMNS)


def test_full_serialized_row_validates():
    """A complete serialized row must pass InstanceWriteModel (import path).

    Guards the symmetry: if _instance_to_dict gains a column the model
    forbids, import (extra="forbid") would reject a full backup.
    """
    InstanceWriteModel.model_validate(_instance_to_dict(_sample()))


def _distinct_instance() -> RuntimeInstance:
    """A RuntimeInstance with a unique value per field, to catch value swaps.

    Built by introspecting the dataclass so the test cannot drift behind the
    field set. Each column gets a value distinct from every other within its
    type group, so a key mapped to the wrong source attribute fails loudly.
    """
    kwargs: dict[str, object] = {}
    n_int = n_float = 0
    for f in fields(RuntimeInstance):
        ann = str(f.type)
        if "bool" in ann:
            kwargs[f.name] = True
        elif "float" in ann:
            n_float += 1
            kwargs[f.name] = 100.0 + n_float
        elif "int" in ann:
            n_int += 1
            kwargs[f.name] = 1000 + n_int
        else:
            kwargs[f.name] = f.name  # unique string = field name
    return RuntimeInstance(**kwargs)


def test_value_fidelity_per_column():
    """Every column must serialize the VALUE of its own attribute.

    The completeness test catches missing keys; this catches a present key
    wired to the wrong source attribute (a value swap) — structurally valid,
    so neither completeness, validation, nor a smoke would flag it; only a
    real disaster-recovery would. Distinct per-field values make a swap fail.
    """
    inst = _distinct_instance()
    d = _instance_to_dict(inst)
    for col in _INSTANCE_COLUMNS:
        assert d[col] == getattr(inst, col), f"value mismatch at {col!r}"
