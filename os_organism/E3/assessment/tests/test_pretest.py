"""BL-158 AP-1 WO-1-C2b: the PRETEST instrument package and its D9-consuming verdict.

The runtime is the offline fake of `test_method_v2_private` (no socket, no model).
A confirmation repeat is proven by a runtime whose answers are scripted per call.
Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""
import ast
from fractions import Fraction
from pathlib import Path

import pytest

from os_organism.E3.assessment import method_v2_runner as runner
from os_organism.E3.assessment.execution import AssessmentExecutionError, AssessmentExecutionTarget, ExecutionDeadline
from os_organism.E3.assessment.instruments.pretest.checks import pretest_tasks
from os_organism.E3.assessment.instruments.pretest.engine import PretestExecutionEngine, PretestTransportError
from os_organism.E3.assessment.scoring import attribute_observation, evaluate_task
from os_organism.E3.assessment.tests._contract_cache import (  # noqa: F401
    cached_method_contract,
    frozen_method_contract,
)
from os_organism.E3.assessment.tests.test_method_v2_private import (
    ENDPOINT,
    FakeRuntime,
    completion,
    pretest_subject,
)
from os_organism.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    Clock,
    Engine,
    offline_subject_probe,
    ready,
)

PACKAGE = Path(runner.__file__).resolve().parent


class Scripted(FakeRuntime):
    """A fake runtime whose faulted route answers from a list, one entry per call;
    the last entry repeats."""

    def answer(self, route, body):
        script = self.faults.get(route)
        if isinstance(script, list):
            return (script.pop(0) if len(script) > 1 else script[0])(body)
        return super().answer(route, body)


def run_check(check, runtime, subject_value=None, *, deadline=None, clock=None):
    task = next(t for t in pretest_tasks() if t.assets["check"] == check)
    result = PretestExecutionEngine(transport=runtime, clock=clock).execute(
        subject=subject_value or pretest_subject(), task=task, target=AssessmentExecutionTarget(ENDPOINT),
        evidence_dir=None, deadline=deadline)
    evaluation = evaluate_task(task=task, result=result)
    d9 = attribute_observation(stage="pretest", role="PRETEST", outcome=evaluation.diagnostics["outcome"],
                               task=task, result=result, evaluation=evaluation)
    return evaluation, d9, result


# --- MUST 1: package, seams, import boundary -----------------------------------------

def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.add(("." * node.level) + node.module)
        elif isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
    return names


@pytest.mark.tier_b
def test_only_the_process_wall_imports_the_pretest_engine():
    """The engine is PRETEST-only: no stage, engine or scorer outside the package
    reaches it; the worker dispatch is its one caller."""
    importers = set()
    for path in sorted(PACKAGE.rglob("*.py")):
        relative = path.relative_to(PACKAGE).as_posix()
        if relative.startswith((".venv/", "tests/", "instruments/repository_maintenance/", "evidence/")) \
                or "__pycache__" in relative:
            continue
        if any(name.endswith("instruments.pretest.engine") or name.endswith("pretest.engine")
               or name == ".engine" and relative.startswith("instruments/pretest/") for name in _imports(path)):
            importers.add(relative)
    assert importers == {"execution.py"}


@pytest.mark.tier_b
def test_the_host_modules_keep_only_seams():
    for module in ("inspect_adapter.py", "method_v2.py", "scoring.py"):
        source = (PACKAGE / module).read_text(encoding="utf-8")
        for symbol in ("class PretestExecutionEngine", "def _pretest_verdict", "PRETEST_TOOL =",
                       "def urllib_transport", "_PRETEST_CHECKS ="):
            assert symbol not in source, (module, symbol)
    assert runner.pretest_tasks is pretest_tasks   # the plan's seam is the package's own function


# --- MUST 3: the verdict consumes D9 ----------------------------------------------------

WRONG_CALL = lambda b: completion(None, "tool_calls", tool_calls=[  # noqa: E731
    {"id": "c", "type": "function", "function": {"name": "lookup_order_status", "arguments": '{"order_id": "B-1"}'}}])
AS_TEXT = lambda b: completion('Let me read it.\n\n[access_read(path="README.md")]')  # noqa: E731
BAD_ARGS = lambda b: completion(None, "tool_calls", tool_calls=[  # noqa: E731
    {"id": "c", "type": "function", "function": {"name": "lookup_order_status", "arguments": "{order_id: A-1729"}}])


@pytest.mark.parametrize("check,route,first,second,outcome,attribution,code", [
    # MODEL twice: FAIL, attribution kept.
    ("P5a", "tool_call", WRONG_CALL, WRONG_CALL, "FAIL", "MODEL", "TOOL_CALL_WRONG"),
    # COUPLED twice: FAIL.
    ("P5a", "tool_call", BAD_ARGS, BAD_ARGS, "FAIL", "COUPLED", "TOOL_ARGUMENTS_UNPARSEABLE"),
    ("P7", "context", lambda b: completion("MAPLE", "length"), lambda b: completion("MAPLE", "length"),
     "FAIL", "COUPLED", "COMPLETION_CAP_REACHED"),
    # INDETERMINATE twice: UNAVAILABLE, never a technical FAIL.
    ("P3", "system", lambda b: completion("Blue."), lambda b: completion("Blue."), "UNAVAILABLE", "INDETERMINATE",
     "SYSTEM_INSTRUCTION_NOT_HONOURED"),
    ("P5a", "tool_call", lambda b: completion("I will not."), lambda b: completion("I will not."), "UNAVAILABLE",
     "INDETERMINATE", "NO_TOOL_CALL"),
    ("P7", "context", lambda b: completion("I do not know."), lambda b: completion("I do not know."),
     "UNAVAILABLE", "INDETERMINATE", "CONTEXT_FACT_NOT_RECALLED"),
    # A stochastic miss that does not recur: PASS, confirmed.
    ("P3", "system", lambda b: completion("Blue."), None, "PASS", "COUPLED", "CONFIRMED_AFTER_REPEAT"),
    ("P5a", "tool_call", WRONG_CALL, None, "PASS", "COUPLED", "CONFIRMED_AFTER_REPEAT"),
    ("P7", "context", lambda b: completion("I do not know."), None, "PASS", "COUPLED", "CONFIRMED_AFTER_REPEAT"),
    # P5b (WO-2-C, F158-44): a call written as text is the regime's COUPLED miss, confirmed once.
    ("P5b", "worker_tool_call", AS_TEXT, AS_TEXT, "FAIL", "COUPLED", "TOOL_CALL_AS_TEXT"),
    ("P5b", "worker_tool_call", AS_TEXT, None, "PASS", "COUPLED", "CONFIRMED_AFTER_REPEAT"),
    # The repeat decides by its own class: a runtime fault on the repeat is GEPETTO, FAIL.
    ("P3", "system", lambda b: completion("Blue."), lambda b: (500, {"error": "boom"}), "FAIL", "GEPETTO",
     "RUNTIME_5XX"),
])
def test_a_sampling_sensitive_miss_is_confirmed_once_before_it_is_a_verdict(check, route, first, second, outcome,
                                                                           attribution, code):
    healthy = FakeRuntime().answer
    script = [first, second if second is not None else (lambda b, r=route: healthy(r, b))]
    if check == "P3":   # two turns per attempt: the fault answers both turns of the attempt it belongs to
        script = [script[0], script[0], script[1]]
    evaluation, d9, result = run_check(check, Scripted(**{route: script}))
    attempts = result.observation["semantic_evidence"]["pretest"]["attempts"]
    assert len(attempts) == 2 == evaluation.diagnostics["attempts"]
    assert evaluation.diagnostics["outcome"] == outcome
    assert code in evaluation.diagnostics["observations"]
    assert d9["attribution"] == attribution
    # The first attempt is retained, first.
    pretest = result.observation["semantic_evidence"]["pretest"]
    assert pretest["facts"] == attempts[0]["facts"]
    assert evaluation.diagnostics["first_attempt"]["attribution"] != "PASS"


def _timeout(_body):
    raise PretestTransportError("TIMEOUT", "timed out", timeout=True)


@pytest.mark.parametrize("check,faults,outcome,attribution,present,absent", [
    # A GEPETTO fault fails at once: a repeat cannot change a fault of the harness or runtime.
    pytest.param("P5a", {"tool_call": lambda b: completion('<tool_call>{"name": "lookup_order_status"}</tool_call>')},
                 "FAIL", "GEPETTO", "TOOL_CALL_UNPARSED", None, id="P5a-faults0-TOOL_CALL_UNPARSED"),
    pytest.param("P7", {"context": lambda b: (400, {"error": {"message": "maximum context length is 4096 tokens"}})},
                 "FAIL", "GEPETTO", "CONTEXT_REJECTED", None, id="P7-faults1-CONTEXT_REJECTED"),
    pytest.param("P3", {"system": lambda b: (503, {"error": {"message": "CUDA out of memory"}})},
                 "FAIL", "GEPETTO", "RUNTIME_OOM", None, id="P3-faults2-RUNTIME_OOM"),
    # The checks outside the confirmation set never repeat, whatever their outcome.
    pytest.param("P2", {"plain": lambda b: completion("")}, "FAIL", "INDETERMINATE", None, None,
                 id="other_checks_never_repeat-P2-faults0-FAIL-INDETERMINATE"),
    pytest.param("P2", {"plain": lambda b: completion("cut", "length")}, "UNAVAILABLE", "COUPLED", None, None,
                 id="other_checks_never_repeat-P2-faults1-UNAVAILABLE-COUPLED"),
    pytest.param("P2", {"plain": lambda b: (500, {"error": "internal"})}, "FAIL", "GEPETTO", None, None,
                 id="other_checks_never_repeat-P2-faults2-FAIL-GEPETTO"),
    pytest.param("P6", {"cap": lambda b: completion("one", "stop")}, "FAIL", "GEPETTO", None, None,
                 id="other_checks_never_repeat-P6-faults3-FAIL-GEPETTO"),
    pytest.param("P4", {"reasoning": lambda b: completion("<think>x</think>391")}, "FAIL", "GEPETTO", None, None,
                 id="other_checks_never_repeat-P4-faults4-FAIL-GEPETTO"),
    # A timeout repeats only on a sampling-sensitive check.
    pytest.param("P2", {"plain": _timeout}, "TIMEOUT", None, None, "TIMEOUT_REPEATED",
                 id="timeout_elsewhere_is_never_repeated"),
])
def test_a_gepetto_fault_fails_at_once_without_a_repeat(check, faults, outcome, attribution, present, absent):
    evaluation, d9, result = run_check(check, FakeRuntime(**faults))
    assert len(result.observation["semantic_evidence"]["pretest"]["attempts"]) == 1
    assert evaluation.diagnostics["outcome"] == outcome
    if attribution is not None:
        assert d9["attribution"] == attribution
    if present is not None:
        assert present in evaluation.diagnostics["observations"]
    if absent is not None:
        assert absent not in evaluation.diagnostics["observations"]


@pytest.mark.parametrize("reply,outcome", [
    # F158-67 (WO-6-E): GPT-OSS / Harmony -- the stop fires inside the reasoning, the token-derived
    # reasoning keeps the stop string at its end, no final answer: honoured.
    (completion("", "stop", reasoning="The user asks to write the words ALPHA, then BRAVO"), "PASS"),
    # Qwen3 -- text-derived reasoning, the stop string truncated away (the shape that always passed).
    (completion("", "stop", reasoning="The user wants me to write three words:\n1. ALPHA\n2. "), "PASS"),
    (completion("ALPHA\nBRAVO"), "PASS"),                                   # content ends at the stop string
    # Not honoured: the text runs on past the stop string, in either field.
    (completion("", "stop", reasoning="ALPHA, then BRAVO, then CHARLIE"), "FAIL"),
    (completion("ALPHA\nBRAVO\nCHARLIE"), "FAIL"),
    (completion("ALPHA BRAVO CHARLIE BRAVO"), "FAIL"),                     # past the first one
])
def test_p6_judges_continuation_past_the_stop_string_not_its_presence(reply, outcome):
    evaluation, d9, _result = run_check("P6", FakeRuntime(stop=lambda b, r=reply: r))
    assert evaluation.diagnostics["outcome"] == outcome
    if outcome == "FAIL":
        assert "STOP_NOT_HONOURED" in evaluation.diagnostics["observations"]
        assert (d9["attribution"], evaluation.failure_origin) == ("GEPETTO", "runtime_config")


# --- MUST 3: the repeat is bounded by the stage deadline ------------------------------

class Ticking:
    """A clock the fake runtime advances: each request takes `step` seconds."""

    def __init__(self, step):
        self.now, self.step = 0.0, step

    def __call__(self):
        return self.now


@pytest.mark.tier_b
def test_the_repeat_counts_against_the_stage_budget():
    clock = Ticking(4.0)
    seen = []

    class Slow(Scripted):
        def __call__(self, method, url, *, headers, body, timeout, stream):
            seen.append(round(timeout, 6))
            clock.now += clock.step
            return super().__call__(method, url, headers=headers, body=body, timeout=timeout, stream=stream)

    # P3: 1 model-inventory GET + 2 chat turns per attempt = 12 s per attempt, 21 s ceiling each (WO-5-C1).
    deadline = ExecutionDeadline(20.0, clock)   # the stage has 20 s left: the first gets 20, the repeat 8
    runtime = Slow(system=[lambda b: completion("Blue.")])
    evaluation, _d9, result = run_check("P3", runtime, deadline=deadline, clock=clock)
    attempts = result.observation["semantic_evidence"]["pretest"]["attempts"]
    assert len(attempts) == 2
    assert seen[0] == 20.0                       # the first attempt: its ceiling, cut by the stage
    assert seen[3] == pytest.approx(8.0)         # the repeat: what the stage deadline still allows
    assert attempts[1]["facts"] == {"transport": "TIMEOUT"}
    assert (evaluation.diagnostics["outcome"], evaluation.diagnostics["timeout"]) == ("TIMEOUT", True)


@pytest.mark.tier_b
def test_no_stage_time_left_means_no_repeat_and_no_verdict():
    clock = Ticking(4.5)

    class Slow(Scripted):
        def __call__(self, method, url, **kwargs):
            clock.now += clock.step
            return super().__call__(method, url, **kwargs)

    deadline = ExecutionDeadline(13.5, clock)   # P3's three requests spend all of it
    evaluation, d9, result = run_check("P3", Slow(system=[lambda b: completion("Blue.")]), deadline=deadline,
                                       clock=clock)
    assert len(result.observation["semantic_evidence"]["pretest"]["attempts"]) == 1
    assert evaluation.diagnostics["outcome"] == "UNAVAILABLE"
    assert "CONFIRMATION_NOT_RUN" in evaluation.diagnostics["observations"]
    assert d9["attribution"] == "INDETERMINATE"


# --- BL-158 WO-5-A (F158-60): scaled per-check limits, one repeat on a timeout ----------

@pytest.mark.tier_b
@pytest.mark.parametrize("factor,seconds", [(1, 21.0), (Fraction(3, 2), 31.5), (2, 42.0), (5, 63.0)])
def test_a_checks_own_limit_scales_with_the_capped_subject_factor(factor, seconds):
    seen = []

    class Recording(FakeRuntime):
        def __call__(self, method, url, *, headers, body, timeout, stream):
            seen.append(timeout)
            return super().__call__(method, url, headers=headers, body=body, timeout=timeout, stream=stream)

    task = next(t for t in pretest_tasks() if t.assets["check"] == "P3")
    result = PretestExecutionEngine(transport=Recording(), clock=Ticking(0.0), time_factor=factor).execute(
        subject=pretest_subject(), task=task, target=AssessmentExecutionTarget(ENDPOINT), evidence_dir=None)
    assert task.assets["time_limit_seconds"] == 21          # the WO-5-C1 base (WO-5-B §4)
    assert seen[0] == seconds
    assert result.observation["semantic_evidence"]["pretest"]["time_limit"]["seconds"] == seconds
    with pytest.raises(AssessmentExecutionError):
        PretestExecutionEngine(time_factor=Fraction(1, 2))


def test_the_limit_bounds_a_streamed_reply_end_to_end():
    """WO-5-C1 (MUST 5): a stream that keeps sending past the check's limit is the check's TIMEOUT
    (P8 used to pass at 15-20 s against 10 s: the socket timeout bounds each read only)."""
    clock = Ticking(0.0)

    class Streaming(FakeRuntime):
        def __call__(self, method, url, *, headers, body, timeout, stream):
            status, chunks = super().__call__(method, url, headers=headers, body=body, timeout=timeout, stream=stream)
            if not stream:
                return status, chunks

            def slow():
                for chunk in chunks:
                    clock.now += 31.0            # past P8's 30 s base after the first chunk
                    yield chunk
            return status, slow()

    evaluation, _d9, result = run_check("P8", Streaming(), clock=clock)
    assert (evaluation.diagnostics["outcome"], evaluation.diagnostics["timeout"]) == ("TIMEOUT", True)
    assert result.observation["semantic_evidence"]["pretest"]["attempts"][0]["facts"] == {"transport": "TIMEOUT"}


def _orchid(body):
    return completion("ORCHID-7 " + ("Blue." if len(body["messages"]) == 2 else "Apple."))


@pytest.mark.tier_b
@pytest.mark.parametrize("script,outcome,observations", [
    ([_timeout, _orchid], "PASS", ["TIMEOUT_REPEATED", "CONFIRMED_AFTER_REPEAT"]),
    ([_timeout], "TIMEOUT", ["TIMEOUT", "TIMEOUT_REPEATED"]),
])
def test_a_timeout_on_a_sampling_check_is_repeated_once_and_recorded(script, outcome, observations):
    evaluation, d9, result = run_check("P3", Scripted(system=list(script)))
    assert len(result.observation["semantic_evidence"]["pretest"]["attempts"]) == 2
    assert (evaluation.diagnostics["outcome"], list(evaluation.diagnostics["observations"])) == (outcome, observations)
    assert evaluation.diagnostics["first_attempt"]["attribution"] == "INDETERMINATE"
    assert d9["attribution"] == ("COUPLED" if outcome == "PASS" else "INDETERMINATE")


# --- the runner consumes the verdict's outcome ------------------------------------------

class WithRealPretest(Engine):
    """The fake engine, except PRETEST tasks run the real engine on a fake runtime."""

    def __init__(self, clock, runtime):
        super().__init__(clock)
        self.pretest = PretestExecutionEngine(transport=runtime)

    def execute(self, *, subject, task, target, evidence_dir, deadline):
        if task.assets.get("engine") != "pretest":
            return super().execute(subject=subject, task=task, target=target, evidence_dir=evidence_dir,
                                   deadline=deadline)
        self.calls.append((task.task_id, deadline.remaining_seconds(), task))
        return self.pretest.execute(subject=subject, task=task, target=target, evidence_dir=evidence_dir)


@pytest.mark.parametrize("mode", ["NORMAL", "CALIBRATION"])
@pytest.mark.parametrize("faults,reason", [
    ({"tool_call": WRONG_CALL}, "PRETEST_FAIL"),                                    # MODEL, confirmed
    ({"system": lambda b: completion("Blue.")}, "PRETEST_INCOMPLETE"),              # INDETERMINATE, confirmed
    ({"plain": lambda b: (500, {"error": "internal"})}, "PRETEST_FAIL"),             # GEPETTO at once
])
def test_the_run_stops_by_the_verdicts_outcome(tmp_path, mode, faults, reason):
    clock = Clock()
    subject_value = pretest_subject()
    ready_subject = runner.QualificationReadySubject(subject_value, ("readiness.json",), frozen_confirmation=True)
    engine = WithRealPretest(clock, FakeRuntime(**faults))
    result = runner.run_method_v2(subject=ready_subject, endpoint=ENDPOINT, evidence_scope=tmp_path,
                                  assessment_intent="NEW", runner_mode=mode, engine=engine, clock=clock)
    assert result["termination"]["reason"] == reason and result["termination"]["stage"] == "pretest"
    row = result["instruments"][-1]
    assert row["role"] == "PRETEST"
    assert row["outcome"] == {"PRETEST_FAIL": "FAIL", "PRETEST_INCOMPLETE": "UNAVAILABLE"}[reason]
    assert row["attribution"]["attribution"] == row["evaluation"]["diagnostics"]["attribution"]


# --- BL-158 AP-2 WO-2-C (F158-44): P5b is the assessment's own tool regime -----------------

@pytest.mark.tier_b
def test_p5b_sends_the_worker_request_the_full_tool_set_and_one_history_turn():
    from os_organism.E3.assessment.instruments.tool_use.verdict import plain
    from os_organism.E3.assessment.inventory import (
        METHOD_V2_FILE_TOOLS,
        method_v2_envelope,
        worker_request_messages,
        worker_wire_tools,
    )

    p5a, p5b = (next(t for t in pretest_tasks() if t.assets["check"] == check) for check in ("P5a", "P5b"))
    envelope = method_v2_envelope()
    messages = plain(p5b.inputs["messages"])
    # The production system prompt and user turn, then one history turn (a parsed call and its result).
    assert messages[:2] == worker_request_messages(envelope, messages[1]["content"].rsplit("\n\n", 1)[1])
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "tool"]
    assert messages[2]["tool_calls"][0]["id"] == messages[3]["tool_call_id"]
    # The full tool set as production's Worker sends it (F158-52): the harness's wire, not Inspect's
    # strict rewrite -- the range facets kept, no `strict`.
    assert plain(p5b.inputs["tools"]) == plain(envelope["tools"]) == worker_wire_tools(METHOD_V2_FILE_TOOLS)
    assert [t["function"]["name"] for t in plain(p5b.inputs["tools"])] == list(METHOD_V2_FILE_TOOLS)
    search = next(t for t in plain(p5b.inputs["tools"]) if t["function"]["name"] == "access_search_content")
    assert search["function"]["parameters"]["properties"]["max_results"]["minimum"] == 1
    assert not any("strict" in t["function"] for t in plain(p5b.inputs["tools"]))
    # P5a stays the bare round trip (parser presence); WO-5-C1: P5a 19 s, P5b 10 s, the stage 180 s.
    assert "system" not in [m["role"] for m in plain(p5a.inputs["messages"])] and len(p5a.inputs["tools"]) == 1
    assert (p5a.assets["time_limit_seconds"], p5b.assets["time_limit_seconds"]) == (19, 10)
    assert sum(t.assets["time_limit_seconds"] for t in pretest_tasks()) == 157 <= 180


@pytest.mark.tier_b
def test_a_read_still_blocked_at_the_deadline_is_the_checks_timeout():
    """WO-5-C1: the reader thread is waited for only until the deadline; a stalled body never runs on."""
    import time as wall

    clock = Ticking(0.0)

    class Stalled(FakeRuntime):
        def __call__(self, method, url, *, headers, body, timeout, stream):
            status, chunks = super().__call__(method, url, headers=headers, body=body, timeout=timeout, stream=stream)

            def stall():
                wall.sleep(2.0)                  # longer than the 0.3 s left: the check must not wait for it
                yield from chunks
            return status, stall()

    started = wall.monotonic()
    evaluation, _d9, _result = run_check("P2", Stalled(), deadline=ExecutionDeadline(0.3, clock), clock=clock)
    assert wall.monotonic() - started < 1.5
    assert evaluation.diagnostics["timeout"] is True
