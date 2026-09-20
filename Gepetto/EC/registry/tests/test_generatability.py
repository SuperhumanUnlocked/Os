# ---
# Header_Standard: "V1.4"
# Title: "Generatability Authority Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_generatability.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "check_generatable: purity, and refusal-for-refusal agreement with generate_client_release across both emitter families."
# DocID: "bl152-ap1-generatability-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest"]
# ---
"""
The generatability authority — purity, and agreement with the generator.

Two properties carry this module, and they are the two that make
``check_generatable`` worth having at all:

  * **Agreement.** For every way a row can refuse, asking
    ``check_generatable`` must give the same answer as generating a
    release and reading its refusals. Not "the same code" — the same
    ``ProfileRefusal``, ``missing_fields`` and detail included. A
    predicate that agreed only on the code would let an intake tell an
    operator which rule they broke but not which field, and the whole
    point of the refusal contract is that it names the field.

  * **Purity.** Asking must not write, connect, or read a database. The
    caller this was built for is an intake validating a candidate row that
    has never been in the Registry; if asking cost a file, the answer
    would arrive too late to be useful.

The parametrizations are driven from each emitter's own
``required_fields`` rather than from a list copied into the test. An
emitter that gains a required field gains a case here automatically, which
is what "complete" has to mean — a hand-written list is complete only
until the next change.
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path

import pytest

import Gepetto.EC.registry.generator.tensorrt  # noqa: F401 - registers the emitter
import Gepetto.EC.registry.generator.vllm  # noqa: F401 - registers the emitter
from Gepetto.EC.registry.generator import check_generatable, generate_client_release
from Gepetto.EC.registry.generator.core import _EMITTERS
from Gepetto.EC.registry.generator.tensorrt import TensorrtEmitter
from Gepetto.EC.registry.generator.vllm import VllmEmitter
from Gepetto.EC.registry.launch_schema import FIELD_UNITS

# The row builders are imported from the emitter test modules rather than
# restated. This test asserts that two functions agree about a row, so it
# has to be the SAME row the generator tests already pin behaviour on; a
# third copy of the fixture would drift and the agreement would then be
# asserted about a shape nothing else generates.
from Gepetto.EC.registry.tests.test_generator_tensorrt import _QWEN_FLAGS, _qwen
from Gepetto.EC.registry.tests.test_generator_vllm import _row as _vllm_row


def _generator_refusals(row, tmp_path):
    """What ``generate_client_release`` says about exactly this one row."""
    return generate_client_release([row], tmp_path).refusals


def _trt_without_batch_size():
    """The nested required fact removed — the one required field that is not
    a column, so the one that could only be checked by the emitter."""
    flags = json.loads(_QWEN_FLAGS)
    del flags["runtime"]["max_batch_size"]
    return _qwen(cli_flags=json.dumps(flags))


# =====================================================================
# Agreement with the generator
# =====================================================================

class TestAgreesWithTheGenerator:
    """Same row, same refusals — object for object, not code for code."""

    def test_a_complete_vllm_row_refuses_nothing(self, tmp_path):
        row = _vllm_row()
        assert check_generatable(row) == []
        assert check_generatable(row) == _generator_refusals(row, tmp_path)

    def test_a_complete_tensorrt_row_refuses_nothing(self, tmp_path):
        row = _qwen()
        assert check_generatable(row) == []
        assert check_generatable(row) == _generator_refusals(row, tmp_path)

    @pytest.mark.parametrize("field", VllmEmitter.required_fields)
    def test_every_vllm_required_field_agrees_when_null(self, tmp_path, field):
        """Driven from the emitter's own tuple: all ten, and any eleventh."""
        row = _vllm_row(**{field: None})
        refusals = check_generatable(row)
        assert refusals == _generator_refusals(row, tmp_path)
        assert refusals[0].code == "REQUIRED_FIELD_NULL"
        assert refusals[0].missing_fields == (field,)

    @pytest.mark.parametrize(
        "field",
        [name for name in TensorrtEmitter.required_fields if "." not in name],
    )
    def test_every_tensorrt_required_column_agrees_when_null(self, tmp_path, field):
        row = _qwen(**{field: None})
        refusals = check_generatable(row)
        assert refusals == _generator_refusals(row, tmp_path)
        assert refusals[0].code == "REQUIRED_FIELD_NULL"
        assert refusals[0].missing_fields == (field,)

    def test_the_nested_required_field_agrees_when_absent(self, tmp_path):
        """`cli_flags.runtime.max_batch_size` is not a column. It must refuse
        by its dotted name through both doors, rather than crashing the
        emitter in one of them."""
        row = _trt_without_batch_size()
        refusals = check_generatable(row)
        assert refusals == _generator_refusals(row, tmp_path)
        assert refusals[0].missing_fields == ("cli_flags.runtime.max_batch_size",)

    def test_the_nested_case_is_the_only_dotted_required_field(self):
        """Guards the parametrization above: if an emitter grows a second
        nested required field, the column-only split silently stops covering
        it, and this is what says so."""
        dotted = {
            name
            for emitter in _EMITTERS.values()
            for name in emitter.required_fields
            if "." in name
        }
        assert dotted == {"cli_flags.runtime.max_batch_size"}

    def test_unsupported_runtime_agrees(self, tmp_path):
        """`sglang` is a canonical runtime family with no registered
        emitter — refusal, not a silent skip, through both doors."""
        row = _vllm_row(runtime="sglang")
        refusals = check_generatable(row)
        assert refusals == _generator_refusals(row, tmp_path)
        assert refusals[0].code == "UNSUPPORTED_RUNTIME"

    def test_emitter_refused_agrees(self, tmp_path):
        """The third code, and the only one that cannot be decided without
        running the emitter: a false boolean flag has no evidenced
        projection, so the emitter refuses inside `emit()`."""
        row = _vllm_row(cli_flags=json.dumps({"runtime": {"prefix_caching": False}}))
        refusals = check_generatable(row)
        assert refusals == _generator_refusals(row, tmp_path)
        assert refusals[0].code == "EMITTER_REFUSED"
        assert refusals[0].detail

    def test_all_three_codes_are_exercised(self, tmp_path):
        """States the coverage claim as an assertion rather than leaving it
        to be counted by eye."""
        seen = {
            check_generatable(row)[0].code
            for row in (
                _vllm_row(port=None),
                _vllm_row(runtime="sglang"),
                _vllm_row(cli_flags=json.dumps({"runtime": {"prefix_caching": False}})),
            )
        }
        assert seen == {"REQUIRED_FIELD_NULL", "UNSUPPORTED_RUNTIME", "EMITTER_REFUSED"}

    def test_several_null_required_fields_report_all_of_them(self, tmp_path):
        """A refusal names every missing field, not the first — an operator
        fixing one at a time is the failure this avoids."""
        row = _vllm_row(port=None, dtype=None)
        refusals = check_generatable(row)
        assert refusals == _generator_refusals(row, tmp_path)
        assert refusals[0].missing_fields == ("port", "dtype")


# =====================================================================
# Purity
# =====================================================================

class TestPurity:
    """No filesystem, no network, no device, no Registry.

    Enforced by removing the primitives for the duration of the call
    rather than by inspecting the source: an emitter that grows an
    ``open()`` two calls deep is exactly the case a source-level check
    would miss, and it is the case that matters, because every caller of
    ``check_generatable`` inherits whatever the emitter does.
    """

    @pytest.fixture
    def no_io(self, monkeypatch):
        def forbidden(name):
            def fail(*args, **kwargs):
                raise AssertionError(
                    f"check_generatable reached {name}(); it must be pure"
                )
            return fail

        import builtins
        import io
        import os
        import socket

        monkeypatch.setattr(builtins, "open", forbidden("builtins.open"))
        monkeypatch.setattr(io, "open", forbidden("io.open"))
        monkeypatch.setattr(os, "open", forbidden("os.open"))
        monkeypatch.setattr(os, "mkdir", forbidden("os.mkdir"))
        monkeypatch.setattr(socket, "socket", forbidden("socket.socket"))
        monkeypatch.setattr(sqlite3, "connect", forbidden("sqlite3.connect"))
        monkeypatch.setattr(subprocess, "Popen", forbidden("subprocess.Popen"))
        monkeypatch.setattr(Path, "open", forbidden("Path.open"))
        monkeypatch.setattr(Path, "read_text", forbidden("Path.read_text"))
        monkeypatch.setattr(Path, "write_text", forbidden("Path.write_text"))
        monkeypatch.setattr(Path, "mkdir", forbidden("Path.mkdir"))

    @pytest.mark.parametrize("row_of", [
        _vllm_row,
        _qwen,
        lambda: _vllm_row(port=None),
        lambda: _vllm_row(runtime="sglang"),
        _trt_without_batch_size,
    ])
    def test_no_io_on_any_path(self, no_io, row_of):
        """Every branch, not just the happy one: the refusal paths are the
        ones an intake will hit most, and a diagnostic that read a file to
        explain itself would be the easiest way to lose this property."""
        check_generatable(row_of())

    def test_it_writes_nothing_into_the_working_tree(self, tmp_path, monkeypatch):
        """The complementary check to `no_io`: the emitters could in
        principle write through a primitive the fixture does not patch, and
        an empty directory afterwards catches that without having to
        enumerate every way to create a file."""
        monkeypatch.chdir(tmp_path)
        check_generatable(_vllm_row())
        check_generatable(_qwen())
        check_generatable(_vllm_row(port=None))
        assert list(tmp_path.iterdir()) == []

    def test_it_does_not_mutate_the_row(self):
        """A frozen dataclass cannot be reassigned, but its JSON columns are
        strings an emitter parses — and a parse that wrote back would make
        the second call answer about a different row."""
        row = _qwen()
        before = {
            name: getattr(row, name)
            for name in ("cli_flags", "quirks", "kv_cache_dtype_allowed",
                         "capabilities", "port", "container_name")
        }
        check_generatable(row)
        assert {name: getattr(row, name) for name in before} == before

    def test_it_is_repeatable(self):
        """Same row, same verdict, however many times it is asked."""
        row = _trt_without_batch_size()
        assert check_generatable(row) == check_generatable(row)

    def test_it_does_not_disturb_the_emitter_registry(self):
        """Asking must not register, unregister or reorder an emitter — the
        answer for the next row would otherwise depend on who asked first."""
        before = dict(_EMITTERS)
        check_generatable(_vllm_row())
        check_generatable(_vllm_row(runtime="sglang"))
        assert _EMITTERS == before


# =====================================================================
# Required fields carry a declared unit
# =====================================================================

class TestRequiredFieldsAreDeclared:

    @pytest.mark.parametrize("runtime", sorted(_EMITTERS))
    def test_every_required_field_has_a_field_unit(self, runtime):
        """A field an emitter cannot launch without is a field an intake has
        to be able to validate. Anything in `required_fields` without a
        `FIELD_UNITS` entry is a value the Registry will accept on any scale
        and the generator will then hand to a device.

        Keyed by the same spelling in both places, dotted paths included, so
        the two tables cannot disagree about what a name points at.
        """
        missing = [
            name
            for name in _EMITTERS[runtime].required_fields
            if name not in FIELD_UNITS
        ]
        assert missing == [], (
            f"{runtime} requires {missing} but launch_schema declares no unit "
            "for them"
        )

    def test_there_is_at_least_one_emitter_to_check(self):
        """The test above passes vacuously if the emitter modules were not
        imported; registration is an import side effect."""
        assert set(_EMITTERS) >= {"vllm", "tensorrt"}
