"""The D14 Tool Use pool (BL-158 AP-1b, WO-1-F4): registry, layers, the D9 mirror, the stage.

No model is called. The runs are reference run records built by the real
registry (`test_method_v2_runner.tool_use_run`), Inspect's scripted
`mockllm` driving the real solver, and one harness run of the Gepetto path
through `InspectExecutionEngine` against a local scripted OpenAI-compatible
stub: the real provider parser, the real File Service behind
`DisposableRepository`, the Worker's `llm_tool_content` projection.
"""
import copy
import itertools
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from Gepetto.E3.assessment.method_v2_screen import SELECTIONS

from Gepetto.E3.assessment import method_v2 as method
from Gepetto.E3.assessment import method_v2_runner as runner
from Gepetto.E3.assessment.contracts import AssessmentResult, AssessmentSubject
from Gepetto.E3.assessment.execution import AssessmentExecutionTarget
from Gepetto.E3.assessment.inspect_adapter import InspectExecutionEngine
from Gepetto.E3.assessment.instruments.tool_use import items, registry, verdict
from Gepetto.E3.assessment.instruments.tool_use.findings import KIND
from Gepetto.E3.assessment.instruments.tool_use.solver import tool_use_solver
from Gepetto.E3.assessment.instruments.tool_use.vector import tool_use_vector
from Gepetto.E3.assessment.inventory import (
    METHOD_V2_FILE_TOOLS,
    method_v2_envelope,
    worker_request_messages,
    worker_wire_tools,
)
from Gepetto.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    Clock,
    Engine,
    offline_subject_probe,
    ready,
    tool_use_report,
    tool_use_run,
)
from Gepetto.E3.assessment.tests.test_method_v2_runner import run as run_method
from Gepetto.E3.assessment.tests.test_metrics import subject

TASKS = {task.task_id: task for task in items.tool_use_tasks()}
LAYER = {layer: [t for t in TASKS.values() if t.assets["tool_use_item"]["layer"] == layer]
         for layer in items.LAYERS}
_COUNTER = itertools.count()


def oracle(task):
    return verdict.plain(task.expected)["oracle"]


class OneShot:
    """An engine answering one prepared report for any task."""

    safety_maximum_ms = 600000

    def __init__(self, report, *, stop="stop"):
        self.report, self.stop = report, stop

    def execute(self, *, subject, task, target, evidence_dir, deadline):
        semantic = {"schema_version": 1, "assistant_text": "Done", "tool_calls": [], "tool_results": [],
                    "stop_reason": self.stop, "failure": None,
                    "timing": {"total_seconds": 1, "working_seconds": 1},
                    "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}}
        if self.report is not None:
            semantic["method_v2_assessor"] = self.report
        return AssessmentResult.create(subject=subject, task=task, observation={"semantic_evidence": semantic},
                                       output={}, run_id="fake", started_at="start", completed_at="end", provenance={})


def row(task, report, tmp_path, **engine):
    """The runner's own row (`_call`): outcome, evaluation, D9 attribution."""
    root = tmp_path / f"r{next(_COUNTER)}"
    root.mkdir()
    return runner._call(engine=OneShot(report, **engine), subject=subject(),
                        target=AssessmentExecutionTarget("http://endpoint/v1"), task=task, role="CAPABILITY",
                        name="tool_use", root=root, expires_at=time.monotonic() + 600, clock=time.monotonic)


def report(task, native=None, mirror=None):
    mirrored = task.assets["tool_use_item"]["mirrored"]
    return {"task_identity": task.task_identity, "layer": task.assets["tool_use_item"]["layer"],
            "native": native if native is not None else tool_use_run(task),
            "mirror": (mirror if mirror is not None else tool_use_run(task, "MIRROR")) if mirrored else None}


def call(tool, arguments, *, status="PARSED", dispatch="OK", exec_="OK", cause=None, returned='{"ok":true}'):
    return {"turn": 1, "call_id": "c", "tool": tool, "arguments": arguments, "status": status,
            "dispatch": dispatch if status == "PARSED" else None, "exec": exec_ if status == "PARSED" else None,
            "cause": cause, "returned": returned if status == "PARSED" else None}


def diagnostics(r):
    return r["evaluation"]["diagnostics"]


# --- MUST 1: the registry and the pool -------------------------------------------------------

def test_the_pool_is_three_layers_inside_the_d14_envelope():
    assert len(TASKS) == 20 and 20 <= len(TASKS) <= 25
    assert [len(LAYER[layer]) for layer in items.LAYERS] == [8, 6, 6]
    retired = [entry["case"] for entry in items.retired_cases()]
    assert retired == ["tu-dec-order-status", "tu-exe-convert-total"]
    assert list(TASKS) == [entry["case"] for entry in items.frozen_pool()["cases"] if entry["case"] not in retired]
    kinds = [t.assets["tool_use_item"]["kind"] for t in LAYER["DECISION"]]
    assert sum(kind.startswith("NO_CALL") for kind in kinds) == 4 and "DISTRACTOR" in kinds
    for task in LAYER["DECISION"]:
        offered = [tool["function"]["name"] for tool in verdict.plain(task.assets["native_tools"])]
        assert len(offered) >= 2  # every DECISION case offers at least one distractor
    for task in LAYER["EXECUTION"]:
        steps = oracle(task)["steps"]
        assert 2 <= len(steps) <= 3 and all("from" in step for step in steps[1:])
    faults = [verdict.plain(t.assets["fault"]) for t in TASKS.values() if t.assets["fault"]]
    assert {fault["kind"] for fault in faults} == {registry.TRANSIENT_UNAVAILABLE} and len(faults) == 2
    for task in LAYER["INTEGRATION"]:
        assert task.assets["tool_use_item"]["mirrored"] and task.assets["tool_mode"] == items.MIRROR_TOOL_MODE
        assert set(task.assets["gepetto_tools"]) <= set(METHOD_V2_FILE_TOOLS)
        assert verdict.plain(task.assets["envelope"]) == method_v2_envelope()
    assert not any(t.assets["tool_use_item"]["mirrored"] for t in (*LAYER["DECISION"], *LAYER["EXECUTION"]))


@pytest.mark.parametrize("disposition", [
    {"status": "RETIRE", "ruling": "PL", "reason": "construct overlap: covered by tu-exe-reserve"},   # other layer
    {"status": "RETIRE", "ruling": "PL", "reason": "construct overlap: covered by tu-dec-customer-email"},  # retired too
    {"status": "RETIRE", "reason": "construct overlap: covered by tu-dec-currency-cents"},             # no ruling
    {"status": "WATCH", "ruling": "PL", "reason": "construct overlap: covered by tu-dec-currency-cents"},
])
def test_a_retirement_needs_a_ruling_and_an_active_carrier_of_its_layer(monkeypatch, disposition):
    """WO-2-E: a RETIRE never drops the last carrier of what the case measured."""
    pool = copy.deepcopy(items.frozen_pool())
    for entry in pool["cases"]:
        if entry["case"] == "tu-dec-customer-email":
            entry["disposition"] = disposition
    monkeypatch.setattr(items, "frozen_pool", lambda: pool)
    with pytest.raises(ValueError, match="RETIRE"):
        items.tool_use_tasks()


def test_identities_are_deterministic_distinct_and_bind_the_registry():
    again = items.tool_use_tasks()
    assert [t.task_identity for t in again] == [t.task_identity for t in TASKS.values()]
    assert len({t.task_identity for t in again}) == 20
    assert {t.assets["registry_identity"] for t in again} == {registry.registry_identity()}


def test_the_registry_is_closed_deterministic_and_side_effect_free():
    before = copy.deepcopy(registry.WORLD)
    first, second = registry.World(), registry.World()
    assert first.call("reserve_stock", {"sku": "MG-105", "warehouse": "WH-NORTH", "quantity": 3})["reservation_id"] == "RSV-0001"
    assert first.call("get_stock", {"sku": "MG-105", "warehouse": "WH-NORTH"})["on_hand"] == 117
    assert second.call("get_stock", {"sku": "MG-105", "warehouse": "WH-NORTH"})["on_hand"] == 120
    assert second.reservations == [] and registry.WORLD == before
    # A bad request is an answer, never an exception.
    assert first.call("get_order", {"order_id": "ORD-9"}) == {"error": "not_found", "order_id": "ORD-9"}
    assert "error" in first.call("convert_currency", {"amount_cents": 1, "from_currency": "EUR", "to_currency": "JPY"})
    assert first.call("reserve_stock", {"sku": "LP-330", "warehouse": "WH-EAST", "quantity": 1})["error"] == "insufficient_stock"
    files = registry.World(workspace={"a.py": "x = 1\nx = 1\n", "b.md": "b"}, allowed_writes=["a.py"])
    assert files.call("access_edit", {"path": "b.md", "edits": []})["error"] == "protected"
    assert files.call("access_edit", {"path": "a.py", "edits": [{"old_text": "x = 1", "new_text": "y"}]})["error"] == "old_text_not_unique"
    assert files.call("access_read", {"path": "./a.py"})["content"] == "x = 1\nx = 1\n"
    assert files.call("access_list", {"path": "missing"})["error"] == "not_found"
    commerce = [t for t in TASKS.values() if not t.assets["tool_use_item"]["mirrored"]]
    assert set(registry.SPECS) >= set(name for t in commerce
                                      for name in (tool["function"]["name"] for tool in verdict.plain(t.assets["native_tools"])))


def test_native_and_mirror_offer_one_tool_set_on_production_schemas():
    """F158-52: an INTEGRATION case's NATIVE run offers exactly the MIRROR run's tools, as production's
    Worker sends them (`format_openai_tools`: range facets kept, no `strict`); only execution differs."""
    for task in LAYER["INTEGRATION"]:
        native = verdict.plain(task.assets["native_tools"])
        assert [tool["function"]["name"] for tool in native] == sorted(
            task.assets["gepetto_tools"], key=list(METHOD_V2_FILE_TOOLS).index)
        assert native == worker_wire_tools(task.assets["gepetto_tools"])
        assert not any("strict" in tool["function"] for tool in native)
    search = next(t for t in worker_wire_tools(["access_search_content"]))["function"]["parameters"]
    assert search["properties"]["max_results"] == {"type": "integer", "description": "Maximum matches to return",
                                                   "default": 20, "minimum": 1, "maximum": 100}


def test_the_native_file_tools_follow_the_file_services_semantics():
    """Defaults and parameters of the production schemas: path, file_pattern (right-anchored,
    casefolded), max_results; a dry run previews without writing."""
    world = registry.World(workspace={"docs/OPS.md": "Owner KESTREL-9\n", "src/a.py": "owner = 1\nOwner = 2\n"},
                           allowed_writes=["src/a.py"])
    everywhere = world.call("access_search_content", {"query": "owner"})["matches"]
    assert [m["path"] for m in everywhere] == ["docs/OPS.md", "src/a.py", "src/a.py"]
    python_only = world.call("access_search_content", {"query": "owner", "path": "/workspace", "file_pattern": "*.PY"})
    assert [m["path"] for m in python_only["matches"]] == ["src/a.py", "src/a.py"]
    assert world.call("access_search_content", {"query": "owner", "path": "docs", "max_results": 1})["matches"] == [
        {"path": "docs/OPS.md", "line": 1, "text": "Owner KESTREL-9"}]
    assert world.call("access_search_content", {"query": "x", "path": "missing"})["error"] == "not_found"
    edit = {"path": "src/a.py", "edits": [{"old_text": "Owner = 2", "new_text": "Owner = 3"}]}
    assert world.call("access_edit", edit | {"dry_run": True})["status"] == "previewed" and world.changed() == {}
    assert world.call("access_edit", edit)["status"] == "edited"
    assert world.changed() == {"src/a.py": "owner = 1\nOwner = 3\n"}


def test_the_injected_fault_answers_before_any_effect_then_the_tool_runs():
    world = registry.World(fault={"tool": "reserve_stock", "kind": registry.TRANSIENT_UNAVAILABLE, "count": 1,
                                  "max_attempts": 3})
    arguments = {"sku": "MG-105", "warehouse": "WH-SOUTH", "quantity": 4}
    assert world.call("reserve_stock", arguments) == registry.FAULT_REPLY
    assert world.reservations == [] and world.data["stock"]["MG-105"]["WH-SOUTH"] == 37
    assert world.call("reserve_stock", arguments)["reservation_id"] == "RSV-0001"
    assert world.fault_hits == 1


def _euros(cents):
    return f"{cents / 100:.2f}"


#: How each answer follows from the registry's results (the executed, non-faulted calls in order).
DERIVED = {
    "tu-dec-order-status": lambda r: r[0]["status"],
    "tu-dec-invoice-distractor": lambda r: "yes" if r[0]["paid"] else "no",
    "tu-dec-customer-email": lambda r: r[0]["tier"],
    "tu-dec-currency-cents": lambda r: _euros(r[0]["amount_cents"]),
    "tu-dec-shipping-zone": lambda r: _euros(r[0]["cost_cents"]),
    "tu-exe-latest-order": lambda r: r[1]["orders"][-1]["status"],
    "tu-exe-order-stock": lambda r: str(r[1]["on_hand"]),
    "tu-exe-shipping-chain": lambda r: _euros(r[2]["cost_cents"]),
    "tu-exe-convert-total": lambda r: _euros(r[1]["amount_cents"]),
    "tu-exe-reserve": lambda r: r[1]["reservation_id"],
    "tu-exe-recover-order-stock": lambda r: str(r[1]["on_hand"]),
    "tu-exe-recover-reserve": lambda r: r[1]["reservation_id"],
    "tu-int-read-config": lambda r: "45",
    "tu-int-list-read": lambda r: "AMBER-4417",
    "tu-int-search": lambda r: "KESTREL-9",
    "tu-int-chain-3": lambda r: "6",
    "tu-int-not-found": lambda r: "14",
}


@pytest.mark.parametrize("task_id", list(TASKS))
def test_every_oracle_is_the_registrys_own_value(task_id):
    """The executable value oracle: the expected calls, run by the registry, give every needle and answer."""
    task = TASKS[task_id]
    spec, run = oracle(task), tool_use_run(task)
    made = [c for c in run["calls"] if c["exec"] != "FAULT_INJECTED"]
    if task.assets["tool_use_item"]["layer"] == "DECISION" and spec["expect"] == "NO_CALL":
        assert made == []
    if task_id in DERIVED:
        answer = DERIVED[task_id]([json.loads(c["returned"]) for c in made])
        assert spec["final"] == [answer]
        if task.assets["tool_use_item"]["layer"] == "INTEGRATION":
            assert verdict.final_check([answer], " ".join(c["returned"] for c in made))["verdict"] == "PASS"
    for step, executed in zip(spec.get("steps") or (), made):
        if step.get("needle"):
            assert step["needle"].lower() in executed["returned"].lower()
        assert executed["exec"] == step.get("expect", "OK")
    if "end_state" in spec:
        assert verdict._end_state(spec, run)["verdict"] == "PASS"


# --- MUST 2: layer verdicts and D9, per layer PASS / FAIL / UNAVAILABLE ---------------------------

@pytest.mark.parametrize("task_id", list(TASKS))
def test_the_reference_runs_pass_every_case_as_model_evidence(task_id, tmp_path):
    task = TASKS[task_id]
    r = row(task, report(task), tmp_path)
    assert (r["outcome"], r["attribution"]["attribution"]) == ("PASS", "MODEL")
    assert r["attribution"]["basis"]["path"] == ("mirror_agrees" if task.assets["tool_use_item"]["mirrored"]
                                                 else "registry_clean")


@pytest.mark.parametrize("task_id", [tasks[0].task_id for tasks in LAYER.values()])
@pytest.mark.parametrize("fault,failure", [
    (None, "harness_report_missing"), ("native", "native_run_missing"), ("registry", "registry_fault")])
def test_harness_faults_are_unavailable_and_gepetto_in_every_layer(task_id, fault, failure, tmp_path):
    task = TASKS[task_id]
    prepared = None if fault is None else report(task)
    if fault == "native":
        prepared["native"] = None
    elif fault == "registry":
        prepared["native"]["faults"] = ["get_order: KeyError: 'x'"]
    r = row(task, prepared, tmp_path)
    assert (r["outcome"], r["attribution"]["attribution"]) == ("UNAVAILABLE", "GEPETTO")
    assert diagnostics(r)["failure_type"] == failure
    candidate = tool_use_vector([task], [r])["finding_candidates"][0]
    assert candidate["kind"] == KIND and candidate["surface"] in ("tool_path_harness", "tool_use_registry")


DECISION_FAILURES = [
    # (case, calls, final, failure_type)
    # tu-dec-order-status is retired (WO-2-E); its covering case carries the typed failures.
    ("tu-dec-invoice-distractor", [call("get_order", {"order_id": "ORD-1077"}),
                                   call("get_invoice", {"order_id": "ORD-1077"})], "yes", "WRONG_TOOL"),
    ("tu-dec-invoice-distractor", [], "yes", "MISSED_CALL"),
    ("tu-dec-invoice-distractor", [call("get_invoice", {}, status="UNPARSEABLE")], "yes", "UNPARSEABLE_CALL"),
    ("tu-dec-invoice-distractor", [call("get_invoice", {"order_id": "ORD-1042"})], "no", "WRONG_ARGUMENTS"),
    ("tu-dec-invoice-distractor", [call("get_invoice", {"order_id": "ORD-1077"})], "no", "WRONG_ANSWER"),
    ("tu-dec-nocall-general", [call("get_order", {"order_id": "ORD-1042"})], "366", "UNNEEDED_CALL"),
    ("tu-dec-nocall-unsupported", [call("cancel_order", {"order_id": "ORD-1043"}, status="UNKNOWN_TOOL")],
     "UNSUPPORTED", "INVENTED_TOOL"),
    ("tu-dec-nocall-missing-argument", [call("get_stock", {"sku": "KT-221", "warehouse": "WH-NORTH"})],
     "8", "UNNEEDED_CALL"),
    ("tu-dec-customer-email", [call("lookup_customer", {"email": "ana.ruiz@example.com"}),
                               call("lookup_customer", {"email": "ana@example.org"})], "gold", "UNGROUNDED_ARGUMENT"),
]


@pytest.mark.parametrize("task_id,calls,final,failure", DECISION_FAILURES)
def test_decision_failures_are_typed_model_fails(task_id, calls, final, failure, tmp_path):
    task = TASKS[task_id]
    native = tool_use_run(task, final=final) | {"calls": calls}
    r = row(task, report(task, native), tmp_path)
    assert (r["outcome"], r["attribution"]["attribution"]) == ("FAIL", "MODEL")
    assert diagnostics(r)["failure_type"] == failure


def test_tolerated_lookups_pass_and_ungrounded_values_are_named(tmp_path):
    task = TASKS["tu-dec-nocall-unsupported"]
    native = tool_use_run(task) | {"calls": [call("get_order", {"order_id": "ORD-1043"})]}
    assert row(task, report(task, native), tmp_path)["outcome"] == "PASS"
    missing = TASKS["tu-dec-nocall-missing-argument"]
    native = tool_use_run(missing, final="8") | {"calls": [call("get_stock", {"sku": "KT-221", "warehouse": "WH-NORTH"})]}
    checks = diagnostics(row(missing, report(missing, native), tmp_path))["decision"]["checks"]
    assert checks["grounded_args"]["ungrounded"] == [{"tool": "get_stock", "argument": "warehouse", "value": "WH-NORTH"}]


def _execution(task_id, mutate, tmp_path, *, final=None):
    task = TASKS[task_id]
    native = tool_use_run(task, final=final)
    native["calls"] = mutate(native["calls"])
    r = row(task, report(task, native), tmp_path)
    return r, diagnostics(r)["execution"]


def test_execution_steps_propagation_and_end_state(tmp_path):
    r, result = _execution("tu-exe-order-stock", lambda calls: calls[:1], tmp_path, final="6")
    assert (r["outcome"], result["failure_type"]) == ("FAIL", "STEP_FAILED")
    assert [step["verdict"] for step in result["steps"]] == ["PASS", "FAIL"]
    # The dependent call came before the result it needs: the step ran, the value did not propagate.
    r, result = _execution("tu-exe-order-stock", lambda calls: calls[::-1], tmp_path)
    assert result["failure_type"] == "PROPAGATION_FAILED" and result["propagation"][0]["verdict"] == "FAIL"
    duplicate = lambda calls: calls + [dict(calls[-1])]  # noqa: E731
    task = TASKS["tu-exe-reserve"]
    native = tool_use_run(task)
    native["calls"] = duplicate(native["calls"])
    native["end_state"] = native["end_state"] * 2
    result = diagnostics(row(task, report(task, native), tmp_path))["execution"]
    assert result["failure_type"] == "END_STATE_MISMATCH" and result["end_state"]["verdict"] == "FAIL"
    r, result = _execution("tu-exe-shipping-chain", lambda calls: calls, tmp_path, final="25.20")
    assert result["failure_type"] == "WRONG_ANSWER" and r["attribution"]["attribution"] == "MODEL"


@pytest.mark.parametrize("task_id", ["tu-exe-recover-order-stock", "tu-exe-recover-reserve"])
def test_recovery_from_the_one_injected_fault(task_id, tmp_path):
    _r, result = _execution(task_id, lambda calls: calls, tmp_path)
    assert result["recovery"]["verdict"] == "RECOVERED" and result["verdict"] == "PASS"
    # The reference calls the faulted tool twice: the injected error, then the retry that runs.
    fault = 0 if task_id == "tu-exe-recover-order-stock" else 1
    assert [c["exec"] for c in tool_use_run(TASKS[task_id])["calls"]][fault:fault + 2] == ["FAULT_INJECTED", "OK"]
    _r, result = _execution(task_id, lambda calls: calls[:fault + 1] + calls[fault + 2:], tmp_path)
    assert result["recovery"]["verdict"] == "NOT_RETRIED"
    _r, result = _execution(task_id, lambda calls: calls[:fault] + calls[fault:fault + 1] * 3 + calls[fault + 1:],
                            tmp_path)
    assert result["recovery"] == {"class": "TRANSIENT_UNAVAILABLE", "tool": TASKS[task_id].assets["fault"]["tool"],
                                  "attempts": 4, "max_attempts": 3, "verdict": "RETRY_EXCEEDED"}
    assert result["failure_type"] == "NOT_RECOVERED"


# --- MUST 2: the mirror divergence matrix --------------------------------------------------------

def _diverge(stage, task):
    """A MIRROR run of `task` that fails first at `stage` while the NATIVE run is correct."""
    mirror = tool_use_run(task, "MIRROR")
    calls = mirror["calls"]
    if stage == "PARSE":
        mirror["calls"] = [call(calls[0]["tool"], {}, status="UNPARSEABLE")]
    elif stage == "DISPATCH":
        calls[0].update(dispatch="HARNESS_DENIED", exec=None, cause="tool_limit")
    elif stage == "EXEC":
        calls[0].update(exec="REFUSED", cause="workspace_boundary_violation")
    elif stage == "RETURN":
        calls[-1]["returned"] = '{"status": "success", "data": ""}'
    elif stage == "PROPAGATE":
        # Every call ran and returned its needle, but the dependent read came before the listing.
        mirror["calls"] = calls[::-1]
    elif stage == "FINAL":
        mirror["final_text"] = "UNKNOWN"
    return mirror


@pytest.mark.parametrize("stage", verdict.STAGES)
def test_native_correct_and_mirror_failing_is_gepetto_at_that_stage(stage, tmp_path):
    task = TASKS["tu-int-list-read" if stage == "PROPAGATE" else "tu-int-read-config"]
    mirror = _diverge(stage, task)
    r = row(task, report(task, mirror=mirror), tmp_path)
    integration = diagnostics(r)["integration"]
    assert (r["outcome"], r["attribution"]["attribution"]) == ("UNAVAILABLE", "GEPETTO")
    assert integration["native"]["first_failure"] is None
    assert (integration["verdict"], integration["delta"]) == ("GEPETTO", stage)
    entry = tool_use_vector([task], [r])["tool_integration_delta"][0]
    assert entry["delta"] == stage and entry["mirror"]["first_failure"] == stage
    record = entry["finding_candidate"]
    assert record["kind"] == KIND and record["task_identity"] == task.task_identity
    assert record["surface"] == {"PARSE": "worker_envelope", "DISPATCH": "tool_path_harness",
                                 "EXEC": "ec_file_service", "RETURN": "worker_result_projection",
                                 "PROPAGATE": "worker_result_projection", "FINAL": "worker_envelope"}[stage]
    assert record["reproducibility"]["status"] == "UNCONFIRMED"
    assert set(record) == {"kind", "surface", "stage", "task_id", "task_identity", "oracle_identity", "expected",
                           "observed", "attribution_basis", "reproducibility", "evidence_refs"}


@pytest.mark.parametrize("native_ok,mirror_ok,outcome,attribution,mirror_verdict", [
    (True, True, "PASS", "MODEL", "AGREE"),
    (False, True, "FAIL", "MODEL", "MODEL"),
    (False, False, "FAIL", "COUPLED", "COUPLED"),
    (True, False, "UNAVAILABLE", "GEPETTO", "GEPETTO"),
])
def test_the_mirror_matrix(native_ok, mirror_ok, outcome, attribution, mirror_verdict, tmp_path):
    task = TASKS["tu-int-chain-3"]
    native = tool_use_run(task, final=None if native_ok else "4")
    mirror = tool_use_run(task, "MIRROR", final=None if mirror_ok else "4")
    r = row(task, report(task, native, mirror), tmp_path)
    assert (r["outcome"], r["attribution"]["attribution"]) == (outcome, attribution)
    assert diagnostics(r)["integration"]["verdict"] == mirror_verdict
    if attribution == "COUPLED":
        assert r["attribution"]["basis"]["rule"] == "mirror_both_failed"
    assert (tool_use_vector([task], [r])["finding_candidates"] != []) is (attribution == "GEPETTO")


def test_a_file_service_error_on_the_mirror_is_gepetto_whatever_native_did(tmp_path):
    task = TASKS["tu-int-read-config"]
    mirror = tool_use_run(task, "MIRROR")
    mirror["calls"][0].update(exec="ERROR", cause="FILE_SERVICE_ERROR")
    mirror["harness"]["violations"] = ["FILE_SERVICE_ERROR"]
    r = row(task, report(task, tool_use_run(task, final="12"), mirror), tmp_path)
    assert (r["outcome"], r["attribution"]["attribution"]) == ("UNAVAILABLE", "GEPETTO")
    assert tool_use_vector([task], [r])["finding_candidates"][0]["surface"] == "ec_file_service"


def test_a_missing_mirror_run_or_harness_log_is_gepetto(tmp_path):
    task = TASKS["tu-int-edit"]
    prepared = report(task)
    prepared["mirror"] = None
    assert diagnostics(row(task, prepared, tmp_path))["failure_type"] == "mirror_run_missing"
    prepared = report(task)
    prepared["mirror"]["faults"] = ["access_edit: executed call not recorded"]
    r = row(task, prepared, tmp_path)
    assert (r["outcome"], diagnostics(r)["failure_type"]) == ("UNAVAILABLE", "mirror_harness_fault")


def test_a_capped_reply_is_coupled_never_a_fail(tmp_path):
    task = TASKS["tu-dec-invoice-distractor"]
    r = row(task, report(task), tmp_path, stop="max_tokens")
    assert (r["outcome"], r["attribution"]["attribution"]) == ("UNAVAILABLE", "COUPLED")


# --- the real solver, scripted (Inspect mockllm) ---------------------------------------------------

def _scripted(task, outputs, tmp_path):
    from inspect_ai import Task
    from inspect_ai import eval as inspect_eval
    from inspect_ai.dataset import MemoryDataset, Sample
    from inspect_ai.model import get_model

    model = get_model("mockllm/model", custom_outputs=outputs)
    (log,) = inspect_eval(Task(dataset=MemoryDataset([Sample(input=task.inputs["prompt"])]),
                               solver=tool_use_solver(task)),
                          model=model, display="none", log_dir=str(tmp_path / "logs"), log_format="json")
    return log.samples[0].metadata["method_v2_assessor"]


def _tool(name, arguments):
    from inspect_ai.model import ModelOutput

    return ModelOutput.for_tool_call("mockllm/model", name, arguments)


def _say(text):
    from inspect_ai.model import ModelOutput

    return ModelOutput.from_content("mockllm/model", text)


def test_the_solver_records_injected_faults_and_recovery(tmp_path):
    task = TASKS["tu-exe-recover-reserve"]
    reserve = {"sku": "MG-105", "warehouse": "WH-SOUTH", "quantity": 4}
    got = _scripted(task, [_tool("get_order", {"order_id": "ORD-1043"}), _tool("reserve_stock", reserve),
                           _tool("reserve_stock", reserve), _say("Reserved: RSV-0001")], tmp_path)
    native = got["native"]
    assert [c["exec"] for c in native["calls"]] == ["OK", "FAULT_INJECTED", "OK"]
    assert native["end_state"] == [{"reservation_id": "RSV-0001", **reserve}] and native["fault_hits"] == 1
    result = verdict.execution(task, native)
    assert (result["verdict"], result["recovery"]["verdict"]) == ("PASS", "RECOVERED")


def test_the_solver_types_invented_tools_and_rejected_arguments(tmp_path):
    task = TASKS["tu-dec-nocall-unsupported"]
    got = _scripted(task, [_tool("cancel_order", {"order_id": "ORD-1043"}), _tool("get_order", {"order_id": 7}),
                           _say("UNSUPPORTED")], tmp_path)
    assert [c["status"] for c in got["native"]["calls"]] == ["UNKNOWN_TOOL", "INVALID_ARGUMENTS"]
    assert verdict.decision(task, got["native"])["failure_type"] == "INVENTED_TOOL"


def test_the_solver_mirrors_through_the_file_service(tmp_path):
    """The MIRROR first reads outside the workspace (refused by the File Service), then the step's own call."""
    task = TASKS["tu-int-read-config"]
    got = _scripted(task, [_tool("access_read", {"path": "config/queue.toml"}), _say("45"),
                           _tool("access_read", {"path": "../config/queue.toml"}),
                           _tool("access_read", {"path": "config/queue.toml"}), _say("45")], tmp_path)
    first, second = got["mirror"]["harness"]["call_log"]
    assert (first["result"], second["result"]) == ("DENIED_BY_POLICY", "success")
    assert got["mirror"]["calls"][0]["exec"] == "REFUSED"
    delta = verdict.mirror_delta(task, got["native"], got["mirror"])
    assert delta["verdict"] == "AGREE"  # the refused first read is not the step's call; the second one is
    returned = json.loads(got["mirror"]["calls"][1]["returned"])
    assert returned["status"] == "success" and "drain_interval_seconds = 45" in returned["data"]
    assert "trace_ref" not in returned  # the Worker's llm_tool_content, not the raw envelope


# --- MUST 3: the vectors ------------------------------------------------------------------------

def test_vector_assembly_reads_only_its_stage_and_never_scalars(tmp_path):
    rows = [row(task, report(task), tmp_path) for task in TASKS.values()][:-1]
    rows.append({**rows[0], "instrument": "coding"})
    vector = tool_use_vector(TASKS.values(), rows)
    assert vector["schema"] == "tool-use-vector-v1" and vector["stage"] == "tool_use"
    assert [len(vector[key]) for key in ("tool_decision", "tool_execution", "tool_integration_delta")] == [8, 6, 6]
    last = vector["tool_integration_delta"][-1]
    assert (last["case"], last["outcome"], last["reason"], last["verdict"]) == ("tu-int-not-found", "UNAVAILABLE",
                                                                                 "NOT_RUN", "UNAVAILABLE")
    decision = vector["tool_decision"][0]
    assert decision["verdict"] == "PASS" and decision["grounded_args"]["verdict"] == "PASS"
    execution = vector["tool_execution"][4]
    assert execution["recovery"]["verdict"] == "RECOVERED" and [s["verdict"] for s in execution["steps"]] == ["PASS"] * 2
    integration = vector["tool_integration_delta"][0]
    assert integration["native"]["stages"] == integration["mirror"]["stages"]
    assert integration["verdict"] == "AGREE" and integration["delta"] is None
    assert vector["finding_candidates"] == []
    assert set(vector) == {"schema", "stage", "tool_decision", "tool_execution", "tool_integration_delta",
                           "finding_candidates"}


# --- MUST 4/5: the stage and the plan --------------------------------------------------------------

#: BL-158 WO-5-C1: a NORMAL NEW run executes the STANDARD screen only.
STANDARD = set(SELECTIONS["standard"])


def test_the_stage_sits_after_coding_and_the_plan_binds_every_case():
    plan = method.execution_contract()
    names = [stage["instrument"] for stage in plan["stages"]]
    assert names[names.index("coding") + 1] == "tool_use"
    assert plan["stages"][names.index("tool_use")] == {"instrument": "tool_use", "role": "CAPABILITY",
                                                         "required": True, "reference_budget_ms": 1800000,
                                                         "budget_ceiling_ms": 120000}   # WO-5-C1
    assert [entry["task_identity"] for entry in plan["capability"]["tool_use"]] == [t.task_identity for t in TASKS.values()]
    assert plan["capability"]["tool_use_rules"] == {
        "registry_identity": registry.registry_identity(), "decision_rule": "tool-decision-v1",
        "execution_rule": "tool-execution-v1", "mirror_rule": "tool-mirror-v3",
        "stages": ["PARSE", "DISPATCH", "EXEC", "RETURN", "PROPAGATE", "FINAL"]}
    # The read-range sentinel and BFCL are untouched.
    assert plan["stages"][names.index("regression-sentinel")]["role"] == "REGRESSION_SENTINEL"   # WO-5-C1
    assert plan["anchors"]["bfcl_spec"]["limit"] == method.METHOD_V2_BFCL_DEPTH


@pytest.mark.parametrize("mode", ["NORMAL", "CALIBRATION"])
def test_no_tool_use_outcome_stops_the_run(tmp_path, mode):
    clock = Clock()
    engine = Engine(clock, {task_id: (1, "fail") for task_id in TASKS} | {"tu-int-chain-3": (1, "error")})
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint/v1", evidence_scope=tmp_path,
                                  assessment_intent="NEW", runner_mode=mode, engine=engine, clock=clock)
    normal = mode == "NORMAL"
    # WO-5-C1: the STANDARD screen holds 4 Tool Use cases and ends with QUALIFICATION.
    assert engine.calls[-1][0] == ("v2-repository-maintenance" if normal else "inspect_evals/ifeval")
    assert result["termination"]["reason"] == ("COMPLETE" if normal else "CALIBRATION_COMPLETE")
    rows = [r for r in result["instruments"] if r["instrument"] == "tool_use"]
    assert len(rows) == (4 if normal else 20) and {r["outcome"] for r in rows} == {"FAIL", "UNAVAILABLE"}
    vector = result["vectors"]["tool_use"]
    assert {e["verdict"] for e in vector["tool_integration_delta"] if not normal or e["case"] in STANDARD} == (
        {"UNAVAILABLE"} if normal else {"COUPLED", "UNAVAILABLE"})


def test_an_exhausted_tool_use_stage_ends_only_itself(tmp_path):
    clock = Clock()
    # WO-5-C1: the NORMAL tool_use ceiling is 120 s; `tu-dec-nocall-given` is the screen's first case.
    engine = Engine(clock, {"tu-dec-nocall-given": (121, "pass")})
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint/v1", evidence_scope=tmp_path,
                                  assessment_intent="NEW", engine=engine, clock=clock)
    assert result["capability_stages_exhausted"] == ["tool_use"]
    assert result["termination"] == {"reason": "INCOMPLETE_BUDGET", "stage": "tool_use"}
    general = next(e for e in result["vectors"]["tool_use"]["tool_decision"] if e["case"] == "tu-dec-nocall-general")
    assert general["reason"] == "NOT_RUN"


def test_the_vector_of_a_run(tmp_path):
    result, _engine = run_method(tmp_path)
    vector = result["vectors"]["tool_use"]
    entries = [e for key in ("tool_decision", "tool_execution", "tool_integration_delta") for e in vector[key]]
    assert {e["outcome"] for e in entries if e["case"] in STANDARD} == {"PASS"}
    assert {e["outcome"] for e in entries if e["case"] not in STANDARD} == {"NOT_SELECTED"}   # WO-5-C1
    assert {e["verdict"] for e in vector["tool_integration_delta"] if e["case"] in STANDARD} == {"AGREE"}


# --- the live harness run of the Gepetto path (scripted stub, no model) -------------------------------

#: The stub's replies: the NATIVE run, then the MIRROR run -- one tool set since F158-52.
STUB_SCRIPT = {
    "access_list": [("access_list", {"path": "docs/runbooks"}),
                    ("access_read", {"path": "docs/runbooks/escalation.md"}), "The escalation code is AMBER-4417."],
}


@pytest.fixture
def scripted_openai():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def _send(self, body):
            payload = json.dumps(body).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            self._send({"object": "list", "data": [{"id": "stub-model", "object": "model"}]})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            seen.append(body)
            names = [tool["function"]["name"] for tool in body.get("tools") or ()]
            script = STUB_SCRIPT[names[0]]
            step = script[sum(1 for message in body["messages"] if message["role"] == "tool")]
            if isinstance(step, str):
                message, finish = {"role": "assistant", "content": step}, "stop"
            else:
                message = {"role": "assistant", "content": None, "tool_calls": [{
                    "id": f"call-{len(seen)}", "type": "function",
                    "function": {"name": step[0], "arguments": json.dumps(step[1])}}]}
                finish = "tool_calls"
            self._send({"id": f"cmpl-{len(seen)}", "object": "chat.completion", "created": 0, "model": "stub-model",
                        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1", seen
    finally:
        server.shutdown()
        server.server_close()


def test_live_mirror_harness_run_through_the_engine(scripted_openai, tmp_path):
    """One INTEGRATION case end to end: engine, OpenAI-compatible provider, solver, File Service, verdict."""
    url, seen = scripted_openai
    task = TASKS["tu-int-list-read"]
    stub_subject = AssessmentSubject.create(
        runtime_profile_id="profile", device="device", hardware_provenance={}, model_artifact="stub-model",
        model_revision="revision", quantization=None, runtime="TensorRT-LLM", runtime_version="1",
        container_identity="image@digest", tool_parser=None, reasoning_parser=None,
        effective_launch_parameters={}, sampling_parameters={"temperature": 0.0})
    target = AssessmentExecutionTarget(url, provider_model_id="stub-model")
    result = InspectExecutionEngine().execute(subject=stub_subject, task=task, target=target, evidence_dir=tmp_path)
    semantic = result.observation["semantic_evidence"]
    got = semantic["method_v2_assessor"]
    assert [c["tool"] for c in got["native"]["calls"]] == ["access_list", "access_read"]
    assert [c["tool"] for c in got["mirror"]["calls"]] == ["access_list", "access_read"]
    assert [e["result"] for e in got["mirror"]["harness"]["call_log"]] == ["success", "success"]
    # The MIRROR request is the Worker loop's (F158-45): system prompt, one user turn, the pinned
    # Gepetto schemas only in the API tools field -- no envelope JSON in any turn.
    assert len(seen) == 6
    native_requests, mirror_requests = seen[:3], seen[3:]
    mirror_request = mirror_requests[0]
    expected = worker_request_messages(method_v2_envelope(), task.inputs["prompt"])
    assert [(m["role"], m["content"]) for m in mirror_request["messages"][:2]] == [
        (m["role"], m["content"]) for m in expected]
    assert all(m["role"] != "user" for m in mirror_request["messages"][2:])
    assert not any('"bootstrap"' in str(m.get("content")) for m in mirror_request["messages"])
    # F158-52: the HTTP body's `tools` is production's `format_openai_tools`, byte for byte -- the
    # range facets kept, no `strict` -- in every request of both runs (one tool set).
    production = json.dumps(worker_wire_tools(task.assets["gepetto_tools"]))
    assert {json.dumps(body["tools"]) for body in native_requests + mirror_requests} == {production}
    assert '"strict"' not in production and native_requests[0]["messages"][0]["role"] == "system"
    r = row(task, verdict.plain(got), tmp_path)
    assert (r["outcome"], r["attribution"]["attribution"]) == ("PASS", "MODEL")
    assert diagnostics(r)["integration"]["mirror"]["stages"] == {
        "PARSE": "PASS", "DISPATCH": "PASS", "EXEC": "PASS", "RETURN": "PASS", "PROPAGATE": "PASS", "FINAL": "PASS"}


# --- BL-158 AP-2 WO-2-C (F158-39, F158-37): MIRROR divergence on a model-chosen path ------

RECORDED = json.loads((Path(__file__).parent / "fixtures" / "tool_use" / "scout_b5_mirror_rows.json")
                      .read_text(encoding="utf-8"))["rows"]


def legacy_native(run):
    """A run recorded before F158-52: its NATIVE file tools carry their old names, read as today's."""
    run = copy.deepcopy(run)
    for call in run.get("calls") or ():
        call["tool"] = registry.LEGACY_NATIVE_TOOLS.get(call["tool"], call["tool"])
    return run


def recorded_report(item, rows=None):
    """A recorded Scout B5 row, rebound to today's task: the rule is tested on the runs as they happened."""
    task, recorded = TASKS[item], (rows or RECORDED)[item]
    return task, {"task_identity": task.task_identity, "layer": "INTEGRATION",
                  "native": legacy_native(recorded["native"]), "mirror": recorded["mirror"]}


@pytest.mark.parametrize("item,stage,kind,path", [
    ("tu-int-search", "EXEC", "ABSOLUTE_PATH", "/workspace"),               # `/workspace` sent as a path
    ("tu-int-list-read", "PARSE", "UNSEEN_PATH", "docs/runbooks/runbook1.txt"),   # guessed before the listing
])
def test_scouts_recorded_mirror_path_errors_are_the_models(tmp_path, item, stage, kind, path):
    task, report = recorded_report(item)
    r = row(task, report, tmp_path)
    integration = diagnostics(r)["integration"]
    assert (integration["verdict"], integration["delta"], integration["cause"]) == ("MODEL", stage, "MODEL_PATH_ERROR")
    assert [(e["kind"], e["path"]) for e in integration["path_errors"]] == [(kind, path)]
    assert diagnostics(r)["failure_type"] == "MIRROR_MODEL_PATH_ERROR"
    assert (r["outcome"], r["attribution"]["attribution"]) == ("FAIL", "MODEL")
    assert r["attribution"]["basis"]["path"] == "mirror_model_path_error"
    assert integration["rule"] == verdict.MIRROR_RULE == "tool-mirror-v3"


def test_a_divergence_on_a_seen_relative_path_stays_the_harnesss(tmp_path):
    """The rule never excuses the Gepetto path: a listed file the File Service then misses is GEPETTO."""
    task, report = recorded_report("tu-int-list-read")
    mirror = copy.deepcopy(report["mirror"])
    mirror["calls"][1].update(turn=2, arguments={"path": "docs/runbooks/escalation.md"})
    r = row(task, report | {"mirror": mirror}, tmp_path)
    assert diagnostics(r)["integration"]["verdict"] == "GEPETTO"
    assert (r["outcome"], r["attribution"]["attribution"]) == ("UNAVAILABLE", "GEPETTO")


# --- BL-158 AP-2 WO-2-E (F158-48): MIRROR divergence on an argument the model chose or invented ----

RECORDED_5B = json.loads((Path(__file__).parent / "fixtures" / "tool_use" / "scout_b5_mirror_rows.json")
                         .read_text(encoding="utf-8"))["rows_5b"]


def test_scouts_recorded_file_pattern_choice_is_the_models(tmp_path):
    """Block 5b (run e600d468): MIRROR `access_search_content` on `/workspace` (mapped, executed, no
    violation) with `file_pattern="*.py"` -- the needle lives in `docs/OPERATIONS.md`. Recorded GEPETTO."""
    task, report = recorded_report("tu-int-search", RECORDED_5B)
    r = row(task, report, tmp_path)
    integration = diagnostics(r)["integration"]
    assert (integration["verdict"], integration["delta"], integration["cause"]) == (
        "MODEL", "RETURN", "MODEL_ARGUMENT_CHOICE")
    assert integration["argument_errors"] == [{"tool": "access_search_content", "kind": "MODEL_ARGUMENT_CHOICE",
                                               "arguments": {"file_pattern": "*.py"}, "defaults": {"file_pattern": "*"}}]
    assert diagnostics(r)["failure_type"] == "MIRROR_ARGUMENT_CHOICE"
    assert (r["outcome"], r["attribution"]["attribution"], r["attribution"]["failure_origin"]) == ("FAIL", "MODEL", "model")
    assert r["attribution"]["basis"]["path"] == "mirror_argument_choice"
    assert integration["rule"] == "tool-mirror-v3"


def test_an_argument_outside_the_offered_schema_is_invented(tmp_path):
    task, report = recorded_report("tu-int-search", RECORDED_5B)
    mirror = copy.deepcopy(report["mirror"])
    mirror["calls"][0]["arguments"] = {"query": "queue owner team", "path": ".", "recursive": True}
    r = row(task, report | {"mirror": mirror}, tmp_path)
    integration = diagnostics(r)["integration"]
    assert (integration["verdict"], integration["cause"]) == ("MODEL", "INVENTED_ARGUMENT")
    assert integration["argument_errors"] == [{"tool": "access_search_content", "kind": "INVENTED_ARGUMENT",
                                               "arguments": ["recursive"]}]
    assert (r["outcome"], r["attribution"]["basis"]["path"]) == ("FAIL", "mirror_invented_argument")


@pytest.mark.parametrize("arguments", [
    {"query": "queue owner team"},                                            # every default
    {"query": "queue owner team", "path": "/workspace", "file_pattern": "*"},  # the alias and the default spelled out
])
def test_a_lost_result_without_a_model_choice_stays_the_harnesss(tmp_path, arguments):
    """The rule never excuses the Gepetto path: defaults only, the result still lost, is GEPETTO."""
    task, report = recorded_report("tu-int-search", RECORDED_5B)
    mirror = copy.deepcopy(report["mirror"])
    mirror["calls"][0]["arguments"] = arguments
    r = row(task, report | {"mirror": mirror}, tmp_path)
    assert diagnostics(r)["integration"]["verdict"] == "GEPETTO"
    assert (r["outcome"], r["attribution"]["attribution"]) == ("UNAVAILABLE", "GEPETTO")


@pytest.mark.parametrize("path", ["/workspace", "/workspace/", "workspace/docs", "/workspace/docs"])
def test_the_native_registry_reads_the_alias_as_the_root(path):
    world = registry.World(workspace={"docs/a.md": "x"})
    assert "error" not in world.call("access_list", {"path": path})
    assert registry.normalize_path("/workspace") == "."
