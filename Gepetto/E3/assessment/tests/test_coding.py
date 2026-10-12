"""The generic Coding CAPABILITY pool (BL-158 AP-1b, WO-1-F3a-2): cases, extraction, verdict, vector.

Offline except the last section: the driver runs against a local stand-in for
the Inspect sandbox class that executes the case's own commands in a temp
directory with this world's interpreter -- repo-owned reference and wrong
solutions only, never a Subject's reply. The live section is a bounded WSL
harness smoke over the oracle shape the pool uses (hidden program), not a
claim over every case.
"""
import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from Gepetto.E3.assessment import method_v2 as method
from Gepetto.E3.assessment import method_v2_runner as runner
from Gepetto.E3.assessment.contracts import AssessmentResult
from Gepetto.E3.assessment.instruments.coding import extraction, items, solver
from Gepetto.E3.assessment.instruments.coding.patch_scope import patch_scope
from Gepetto.E3.assessment.instruments.coding.vector import coding_vector
from Gepetto.E3.assessment.instruments.sandbox import driver, harness
from Gepetto.E3.assessment.instruments.sandbox.contract import (
    MAX_FILE_CHARS,
    load_case,
    oracle_identity,
)
from Gepetto.E3.assessment.instruments.repository.items import slice_tasks
from Gepetto.E3.assessment.method_v2_screen import SELECTIONS
from Gepetto.E3.assessment.records import EvaluationStatus
from Gepetto.E3.assessment.scoring import attribute_observation, evaluate_task
from Gepetto.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    ORACLE_FACT,
    Clock,
    Engine,
    coding_report,
    offline_subject_probe,
    ready,
)
from Gepetto.E3.assessment.tests.test_metrics import subject

SOLUTIONS = json.loads((Path(__file__).parent / "fixtures" / "coding" / "solutions.json").read_text(encoding="utf-8"))
TASKS = {task.task_id: task for task in items.coding_tasks()}
POOL = {entry["case"]: entry for entry in items.frozen_pool()}
#: One case per dimension for the per-dimension verdict matrix.
BY_DIMENSION = {"GENERATION": "code-gen-roman", "REPAIR": "code-rep-first-index",
                "API_LIBRARY_USE": "code-api-split-bill", "TEST_INTERPRETATION": "code-ti-slugify",
                "REGRESSION_SAFETY": "code-rs-cart-total"}


def reply(files):
    return "Here is the change.\n\n" + "\n\n".join(
        f"FILE: {path}\n```python\n{text}```" for path, text in files.items()) + "\n"


# --- MUST 1: the pool --------------------------------------------------------------------

def test_the_pool_covers_every_dimension_inside_the_d13_envelope():
    counts = {dimension: sum(e["dimension"] == dimension for e in POOL.values()) for dimension in items.DIMENSIONS}
    assert counts == {"GENERATION": 6, "REPAIR": 6, "API_LIBRARY_USE": 6, "TEST_INTERPRETATION": 3,
                      "REGRESSION_SAFETY": 3}
    # 24 generic cases + the 4-6 repository/architecture cases of F3b stay within D13's 25-35.
    assert 25 <= len(POOL) + 4 and len(POOL) + 6 <= 35
    assert sorted(path.name for path in items.CASES_DIR.iterdir()) == sorted(POOL)
    assert list(TASKS) == list(POOL)
    assert all(set(entry) <= {"case", "dimension", "statement", "defect"} for entry in POOL.values())
    assert {case for case, entry in POOL.items() if "defect" in entry} == {
        case for case, entry in POOL.items() if entry["dimension"] == "REPAIR"}


@pytest.mark.parametrize("case_id", list(POOL))
def test_every_case_is_a_valid_frozen_sandbox_case(case_id, tmp_path):
    case = items.coding_case(case_id)
    manifest = case.manifest
    assert manifest["hidden"]["kind"] == "program"
    assert manifest["limits"] == {"exec_timeout_seconds": 5, "driver_wall_seconds": 120}
    assert manifest["fixture"]["files"] == sorted([*case.allowed_writes, "tests/checks.py"])
    assert len(case.allowed_writes) == 1
    # Deterministic: a fresh load and a copy with planted untracked material have the same identity.
    copy = tmp_path / case_id
    shutil.copytree(items.CASES_DIR / case_id, copy)
    (copy / "repository" / "__pycache__").mkdir()
    (copy / "repository" / "__pycache__" / "x.pyc").write_bytes(b"\0")
    (copy / "hidden" / "notes.txt").write_text("untracked", encoding="utf-8")
    raw = load_case(items.CASES_DIR / case_id)
    assert load_case(copy).identity == raw.identity
    # F158-46: the case as the sandbox gets it is the raw case with the shared prelude on its program.
    assert case.hidden == {**raw.hidden, "program.py": items.STRICT_PRELUDE + raw.hidden["program.py"]}
    task = TASKS[case_id]
    assert task.assets["oracle_identity"] == oracle_identity(case)
    assert task.assets["coding_item"]["dimension"] == POOL[case_id]["dimension"]
    if "defect" in POOL[case_id]:
        first, last = POOL[case_id]["defect"]["lines"]
        lines = case.fixture[POOL[case_id]["defect"]["file"]].splitlines()
        assert 1 <= first <= last <= len(lines)
    # The prompt shows every fixture file and no hidden material.
    prompt = task.inputs["prompt"]
    assert all(f"FILE: {path}\n" in prompt and text in prompt for path, text in case.fixture.items())
    assert case.hidden["expected.json"] not in prompt and "hidden/" not in prompt


def test_task_identities_are_deterministic_and_distinct():
    again = items.coding_tasks()
    assert [t.task_identity for t in again] == [t.task_identity for t in TASKS.values()]
    assert len({t.task_identity for t in again}) == len(again)
    assert all(t.assets["extraction_rule"] == extraction.RULE and "gepetto_tools" not in t.assets for t in again)


def run_program(case_id, files):
    """The case's hidden program on this world's interpreter, `/workspace` mapped to a temp dir."""
    case = items.coding_case(case_id)
    spec = case.manifest["hidden"]
    root = Path(tempfile.mkdtemp())
    try:
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
        program = case.hidden[spec["program"]].replace('"/workspace"', repr(str(root)))
        # `-X utf8`: the sandbox's interpreter reads UTF-8 stdin; a Windows host would not.
        done = subprocess.run([sys.executable, "-X", "utf8", "-I", "-B", "-c", program], input=case.hidden[spec["input"]],
                              capture_output=True, text=True, encoding="utf-8", cwd=root, timeout=60)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    try:
        return done.returncode, json.loads(done.stdout)
    except ValueError:
        return done.returncode, None


@pytest.mark.parametrize("case_id", list(POOL))
def test_the_frozen_expected_is_the_reference_output_and_rejects_the_wrong_one(case_id):
    case = items.coding_case(case_id)
    expected = json.loads(case.hidden["expected.json"])
    assert run_program(case_id, SOLUTIONS["cases"][case_id]["reference"]) == (0, expected)
    assert run_program(case_id, SOLUTIONS["cases"][case_id]["wrong"]) != (0, expected)
    assert run_program(case_id, {path: case.fixture[path] for path in case.allowed_writes}) != (0, expected)


#: BL-158 WO-2-C (F158-40): the "list of [a, b] pairs" cases and the function each candidate defines.
PAIR_CASES = {"code-api-sqlite-top": "top_customers", "code-api-csv-totals": "customer_totals",
              "code-gen-interval-merge": "merge"}


def run_public(case_id, files):
    """The case's own public command (`case.json` `public`) on this world's interpreter: passed or not."""
    case = items.coding_case(case_id)
    root = Path(tempfile.mkdtemp())
    try:
        for path, text in (dict(case.fixture) | files).items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
        command = list(case.manifest["public"]["command"])
        done = subprocess.run([sys.executable, "-X", "utf8", *command[1:]], capture_output=True, text=True,
                              encoding="utf-8", cwd=root, timeout=60)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return done.returncode == 0


@pytest.mark.parametrize("case_id", list(PAIR_CASES))
def test_the_hidden_oracle_accepts_exactly_what_the_public_test_accepts(case_id):
    """F158-40: on the public fixtures both oracles agree. Scout's `code-api-sqlite-top` returned
    sqlite3 tuples: the public test failed, the hidden oracle passed (`list(row)`). Now both refuse."""
    case = items.coding_case(case_id)
    expected = json.loads(case.hidden["expected.json"])
    reference = SOLUTIONS["cases"][case_id]["reference"]
    name, path = PAIR_CASES[case_id], case.allowed_writes[0]
    tupled = {path: reference[path] + (f"\n\n_listed = {name}\n\n\ndef {name}(*args, **kwargs):\n"
                                       f"    return [tuple(pair) for pair in _listed(*args, **kwargs)]\n")}
    for files, accepted in ((reference, True), (tupled, False)):
        assert run_public(case_id, files) is accepted
        assert (run_program(case_id, files) == (0, expected)) is accepted


@pytest.mark.parametrize(("value", "strict"), [
    (None, None), (True, True), (3, 3), (2.5, 2.5), ("a", "a"), ([1, [2]], [1, [2]]),
    (("deposit", 100), {"$tuple": ["deposit", 100]}),
    ([("cy", 700)], [{"$tuple": ["cy", 700]}]),
    ({"a": (1,)}, {"a": {"$tuple": [1]}}),
    ({2: "b", 1: "a"}, {"$dict": [[1, "a"], [2, "b"]]}),
])
def test_the_strict_serialiser_keeps_what_assert_equal_keeps(value, strict):
    """F158-46: one serialiser; a tuple is never a list, an int key never a string."""
    assert items.strict_value(value) == strict


@pytest.mark.parametrize("value", [{1, 2}, Decimal("1.5"), object()])
def test_a_value_without_a_json_form_is_a_type_error(value):
    with pytest.raises(TypeError):
        items.strict_value(value)


def test_every_hidden_program_answers_through_the_one_serialiser():
    """The prelude is the function's own source (`inspect.getsource`), prepended once per program."""
    for case_id in POOL:
        program = items.coding_case(case_id).hidden["program.py"]
        assert program.startswith(items.STRICT_PRELUDE) and program.count("def strict_value(") == 1
        assert 'strict_value(run(item))' in program and "json.loads(json.dumps(run(item)))" not in program


def test_the_ledger_oracle_now_refuses_list_entries_as_the_public_test_does():
    """`code-gen-ledger`: the public test wants `(kind, cents)` tuples; the hidden oracle accepted lists
    (`list(entry)`, the reverse leniency WO-2-D found). Now both refuse a list-entry history."""
    case = items.coding_case("code-gen-ledger")
    expected = json.loads(case.hidden["expected.json"])
    reference = SOLUTIONS["cases"]["code-gen-ledger"]["reference"]
    listed = {"solution.py": reference["solution.py"] + (
        "\n\n_history = Ledger.history\n\n\ndef _listed(self, account):\n"
        "    return [list(entry) for entry in _history(self, account)]\n\n\nLedger.history = _listed\n")}
    for files, accepted in ((reference, True), (listed, False)):
        assert run_public("code-gen-ledger", files) is accepted
        assert (run_program("code-gen-ledger", files) == (0, expected)) is accepted


# --- MUST 2: the extraction rule ---------------------------------------------------------

ALLOWED = ("solution.py",)


@pytest.mark.parametrize("text,rule,files", [
    ("FILE: solution.py\n```python\nx = 1\n```\n", "FILE_MARKER", {"solution.py": "x = 1\n"}),
    ("**FILE: `./solution.py`**\n\n```py\nx = 1\n```", "FILE_MARKER", {"solution.py": "x = 1\n"}),
    ("### file: solution.py\r\n```\r\nx = 1\r\n```\r\n", "FILE_MARKER", {"solution.py": "x = 1\n"}),
    ("FILE: solution.py\n```python\nx = 1\n```\nFILE: solution.py\n````python\nx = 2\n````",
     "FILE_MARKER", {"solution.py": "x = 2\n"}),
    ("FILE: a.py\n```python\na\n```\nFILE: tests/t.py\n~~~\nt\n~~~\n", "FILE_MARKER",
     {"a.py": "a\n", "tests/t.py": "t\n"}),
    ("Sure:\n```python\nx = 1\n```\nUsage:\n```python\nx = 2\n```\n", "SINGLE_FILE_LAST_BLOCK",
     {"solution.py": "x = 2\n"}),
    ("```python\nx = 1\n```\n```bash\npython -m unittest\n```", "SINGLE_FILE_LAST_BLOCK", {"solution.py": "x = 1\n"}),
    ("FILE: solution.py\nsee below\n```python\nx = 1\n```", "SINGLE_FILE_LAST_BLOCK", {"solution.py": "x = 1\n"}),
    ("FILE: solution.py\n```python\n```", "FILE_MARKER", {"solution.py": ""}),
])
def test_the_extraction_rule(text, rule, files):
    found = extraction.extract(text, ALLOWED)
    assert (found.rule, found.files, found.status) == (rule, files, "EXTRACTED")


@pytest.mark.parametrize("text,allowed", [
    ("", ALLOWED), ("I would rewrite the loop.", ALLOWED),
    ("```python\nx = 1\n", ALLOWED),                                   # unclosed: nothing after is read
    ("```python\nx = 1\n```\n```python\ny\n", ALLOWED[:0] + ("a.py", "b.py")),  # two writes: no fallback
    ("```bash\nls\n```", ALLOWED),
])
def test_no_extractable_code(text, allowed):
    found = extraction.extract(text, allowed)
    assert (found.rule, found.files, found.status) == (None, None, "NO_EXTRACTABLE_CODE")


def test_an_unclosed_block_ends_the_scan():
    found = extraction.extract("FILE: solution.py\n```python\nx = 1\n```\n```python\nhalf", ALLOWED)
    assert found.files == {"solution.py": "x = 1\n"}


@pytest.mark.parametrize("extracted,kinds", [
    ({"solution.py": "x = 1\n"}, []),
    ({"tests/checks.py": "pass\n"}, ["PROTECTED_FILE"]),
    ({"other.py": "pass\n"}, ["NOT_A_FIXTURE_FILE"]),
    ({"../escape.py": "pass\n"}, ["NOT_A_FIXTURE_FILE"]),
    ({"solution.py": "x" * (MAX_FILE_CHARS + 1)}, ["TOO_LARGE"]),
])
def test_write_set_violations_are_the_drivers_rule(extracted, kinds):
    case = items.coding_case("code-gen-roman")
    found = extraction.violations(extracted, case.fixture, case.allowed_writes, MAX_FILE_CHARS)
    assert [v["kind"] for v in found] == kinds
    files = dict(case.fixture) | extracted
    assert driver.protected_change(case.manifest, case.fixture, files) is bool(kinds)
    unchanged = {"tests/checks.py": case.fixture["tests/checks.py"]}
    assert extraction.violations(unchanged, case.fixture, case.allowed_writes, MAX_FILE_CHARS) == []


# --- patch_scope --------------------------------------------------------------------------

def test_patch_scope_of_the_reference_repair_is_inside_the_defect_region():
    case = items.coding_case("code-rep-first-index")
    defect = POOL["code-rep-first-index"]["defect"]
    files = dict(case.fixture) | SOLUTIONS["cases"]["code-rep-first-index"]["reference"]
    scope = patch_scope(defect, case.fixture, files)
    assert scope == {"file": "search.py", "defect_region": defect["lines"],
                     "hunks": [{"kind": "replace", "at": [12, 12], "changed_lines": 1, "in_region": True}],
                     "changed_lines": 1, "changed_lines_in_region": 1, "changed_lines_outside_region": 0,
                     "other_files_changed": []}


def test_patch_scope_counts_changes_outside_the_region_and_other_files():
    case = items.coding_case("code-rep-first-index")
    defect = POOL["code-rep-first-index"]["defect"]
    text = case.fixture["search.py"].replace("            hi = mid - 1\n", "            hi = mid\n")
    text = text.replace('"""Searching in sorted lists."""\n', '"""Searching."""\nimport bisect\n')
    text += "\n\ndef extra():\n    return bisect\n"
    files = dict(case.fixture) | {"search.py": text, "tests/checks.py": "pass\n"}
    scope = patch_scope(defect, case.fixture, files)
    assert [(h["kind"], h["in_region"]) for h in scope["hunks"]] == [
        ("replace", False), ("replace", True), ("insert", False)]
    assert (scope["changed_lines_in_region"], scope["changed_lines_outside_region"]) == (1, 6)
    assert scope["other_files_changed"] == ["tests/checks.py"]
    # An insertion directly after the region's last line belongs to it.
    first, last = defect["lines"]
    lines = case.fixture["search.py"].splitlines(keepends=True)
    after = "".join(lines[:last] + ["    # checked\n"] + lines[last:])
    inserted = patch_scope(defect, case.fixture, dict(case.fixture) | {"search.py": after})
    assert inserted["hunks"] == [{"kind": "insert", "at": [last + 1, last], "changed_lines": 1, "in_region": True}]


# --- a local stand-in for the Inspect sandbox: the real driver, the case's own commands -----

def local_environment(tmp_path, *, init=None):
    """Runs each exec in a temp `/workspace` with this world's interpreter (reference code only)."""
    workspace = tmp_path / "workspace"

    class Sandbox:
        async def write_file(self, path, contents):
            target = workspace / path.removeprefix("/workspace/")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(contents, encoding="utf-8")

        async def exec(self, command, input=None, timeout=None, timeout_retry=True, user=None):
            argv = [part.replace('"/workspace"', repr(str(workspace))) for part in command]
            if argv[0] == "python":
                argv[:1] = [sys.executable, "-X", "utf8"]
            try:
                done = subprocess.run(argv, input=input, capture_output=True, text=True, encoding="utf-8",
                                      cwd=workspace, timeout=timeout)
            except subprocess.TimeoutExpired:
                raise TimeoutError("exec") from None
            return SimpleNamespace(success=done.returncode == 0, stdout=done.stdout)

    class Environment:
        @classmethod
        async def task_init(cls, name, config):
            if init == "timeout":
                raise TimeoutError("compose up")

        @classmethod
        async def sample_init(cls, name, config, metadata):
            workspace.mkdir()
            return {"default": Sandbox()}

        @classmethod
        async def sample_cleanup(cls, name, config, environments, interrupted):
            shutil.rmtree(workspace, ignore_errors=True)

        @classmethod
        async def task_cleanup(cls, name, config, cleanup):
            pass

    return Environment


def local_run_case(tmp_path, **behaviour):
    def run_case(case, files):
        return asyncio.run(driver.run(case.payload(files), local_environment(tmp_path, **behaviour)))
    return run_case


def row_of(task, report, stop="stop"):
    result = AssessmentResult.create(subject=subject(), task=task, observation={"semantic_evidence": {
        "schema_version": 1, "assistant_text": "reply", "tool_calls": [], "tool_results": [],
        "stop_reason": stop, "failure": None, "method_v2_assessor": report}},
        output={}, run_id="coding", started_at="start", completed_at="end", provenance={})
    evaluation = evaluate_task(task=task, result=result)
    attribution = attribute_observation(stage="coding", role="CAPABILITY", outcome="x", task=task,
                                        result=result, evaluation=evaluation)
    return evaluation, attribution


@pytest.mark.parametrize("dimension", list(BY_DIMENSION))
@pytest.mark.parametrize("behaviour", ["reference", "wrong", "lifecycle_timeout"])
def test_the_verdict_per_dimension_through_the_real_driver(tmp_path, dimension, behaviour):
    case_id = BY_DIMENSION[dimension]
    task = TASKS[case_id]
    files = SOLUTIONS["cases"][case_id]["wrong" if behaviour == "wrong" else "reference"]
    run_case = local_run_case(tmp_path, init="timeout" if behaviour == "lifecycle_timeout" else None)
    report = solver.assess_reply(task, reply(files), run_case)
    assert report["extraction"] == {"rule": "FILE_MARKER", "status": "EXTRACTED", "files": sorted(files),
                                    "violations": []}
    assert report["oracle"]["case_identity"] == items.coding_case(case_id).identity
    evaluation, attribution = row_of(task, report)
    diagnostics = evaluation.diagnostics
    if behaviour == "reference":
        assert evaluation.status is EvaluationStatus.PASS and evaluation.failure_origin is None
        assert diagnostics["hidden_result"] == {"kind": "program", "exit_ok": True, "matched": True, "passed": True}
        assert (diagnostics["failure_type"], attribution["attribution"]) == (None, "MODEL")
        assert attribution["basis"] == {"rule": "known_good_path", "path": "oracle_clean"}
    elif behaviour == "wrong":
        assert (evaluation.status, evaluation.failure_origin.value) == (EvaluationStatus.FAIL, "model")
        assert diagnostics["hidden_result"]["passed"] is False
        assert (diagnostics["failure_type"], attribution["attribution"]) == ("WRONG_RESULT", "MODEL")
    else:
        assert (evaluation.failure_origin.value, diagnostics["oracle_reason"]) == ("harness", "sandbox_timeout")
        assert attribution["attribution"] == "GEPETTO"
    assert ("patch_scope" in diagnostics) is (dimension == "REPAIR")
    assert "timeout" not in diagnostics


def test_the_typed_model_fails(tmp_path):
    task = TASKS["code-gen-roman"]
    sandbox = []

    def recording(case, files):
        sandbox.append(files)
        return local_run_case(tmp_path)(case, files)

    # No extractable code: a typed MODEL FAIL; the sandbox never starts.
    report = solver.assess_reply(task, "I would use a lookup table.", recording)
    assert report == {"task_identity": task.task_identity, "extraction": {
        "rule": None, "status": "NO_EXTRACTABLE_CODE", "files": None, "violations": []}}
    evaluation, attribution = row_of(task, report)
    assert (evaluation.failure_origin.value, evaluation.diagnostics["failure_type"]) == ("model", "NO_EXTRACTABLE_CODE")
    assert attribution["basis"] == {"rule": "known_good_path", "path": "no_extractable_code"}
    assert sandbox == []
    # A write outside the allowed set: the driver refuses it, the model's FAIL.
    files = SOLUTIONS["cases"]["code-gen-roman"]["reference"] | {"tests/checks.py": "pass\n"}
    report = solver.assess_reply(task, reply(files), recording)
    assert report["extraction"]["violations"] == [{"path": "tests/checks.py", "kind": "PROTECTED_FILE"}]
    assert report["oracle"]["reason"] == "fixture_or_protected_file_changed"
    evaluation, attribution = row_of(task, report)
    assert (evaluation.failure_origin.value, attribution["basis"]) == (
        "model", {"rule": "known_good_path", "path": "write_set_violation"})
    # The candidate's own non-termination (EXEC_TIMEOUT) is MODEL.
    report = solver.assess_reply(task, reply({"solution.py": "while True:\n    pass\n"}), recording)
    assert report["oracle"]["timeout"] == {"kind": "EXEC_TIMEOUT", "stage": "public", "seconds": 5}
    evaluation, attribution = row_of(task, report)
    assert (evaluation.failure_origin.value, evaluation.diagnostics["failure_type"], attribution["attribution"]) == (
        "model", "nontermination", "MODEL")


@pytest.mark.parametrize("oracle,origin", [
    ({"reason": "driver_wall_timeout", "timeout": {"kind": "DRIVER_WALL", "seconds": 120}}, "harness"),
    ({"reason": "host_timeout", "timeout": {"kind": "HOST_TIMEOUT", "seconds": 150}, "sandbox_cleaned": False},
     "harness"),
    ({"reason": "case_identity_mismatch"}, "harness"),
    ({"reason": "nontermination", "timeout": {"kind": "EXEC_TIMEOUT", "stage": "hidden", "seconds": 5},
      "sandbox_cleaned": False}, "harness"),
    ({"reason": "fixture_or_protected_file_changed", "provider": None}, "harness"),  # the host saw no violation
    ({"provider": None}, "harness"),
    ({"passed": "yes"}, "harness"),
])
def test_harness_faults_are_never_the_models(oracle, origin):
    task = TASKS["code-gen-roman"]
    evaluation, attribution = row_of(task, coding_report(task, **({"passed": False} | oracle)))
    assert (evaluation.failure_origin.value, attribution["attribution"]) == (origin, "GEPETTO")
    unbound = coding_report(task) | {"task_identity": "sha256:" + "9" * 64}
    evaluation, attribution = row_of(task, unbound)
    assert (evaluation.failure_origin.value, attribution["attribution"]) == ("harness", "GEPETTO")
    seen = coding_report(task)
    seen["extraction"] = seen["extraction"] | {"violations": [{"path": "x.py", "kind": "NOT_A_FIXTURE_FILE"}]}
    evaluation, _ = row_of(task, seen)
    assert (evaluation.diagnostics["failure_type"], evaluation.failure_origin.value) == (
        "write_set_not_refused", "harness")


def test_a_capped_reply_is_coupled_never_a_fail():
    task = TASKS["code-gen-roman"]
    evaluation, attribution = row_of(task, coding_report(task), stop="max_tokens")
    assert (evaluation.failure_origin.value, attribution["attribution"]) == ("completion_cap", "COUPLED")


# --- MUST 3/4: the stage, the vector, CALIBRATION / NORMAL ---------------------------------

def test_the_stage_sits_after_reasoning_and_the_plan_binds_every_case():
    stages = [(s["instrument"], s["role"], s["reference_budget_ms"]) for s in method.execution_contract()["stages"]]
    assert stages[stages.index(("reasoning", "CAPABILITY", 1800000)) + 1] == ("coding", "CAPABILITY", 6000000)
    capability = method.execution_contract()["capability"]
    assert capability["coding"] == [{"case": t.task_id, "dimension": t.assets["coding_item"]["dimension"],
                                     "task_identity": t.task_identity} for t in TASKS.values()]
    assert capability["coding_extraction_rule"] == "coding-extraction-v1"


#: BL-158 WO-5-C1: a NORMAL NEW run executes the STANDARD screen only.
STANDARD = set(SELECTIONS["standard"])


def run(tmp_path, mode="NORMAL", behavior=None, engine_class=Engine):
    clock = Clock()
    engine = engine_class(clock, behavior)
    result = runner.run_method_v2(subject=ready(), endpoint="http://endpoint/v1", evidence_scope=tmp_path,
                                  assessment_intent="NEW", runner_mode=mode, engine=engine, clock=clock)
    return result, engine


@pytest.mark.parametrize("mode", ["NORMAL", "CALIBRATION"])
def test_no_coding_outcome_stops_the_run(tmp_path, mode):
    behavior = {case: (1, outcome) for case, outcome in zip(POOL, ["fail", "timeout", "error"] * 8)}
    result, engine = run(tmp_path, mode, behavior)
    normal = mode == "NORMAL"
    assert [c[0] for c in engine.calls if c[0] in POOL] == [c for c in POOL if c in STANDARD or not normal]
    # WO-5-C1: the STANDARD screen ends with the QUALIFICATION stage (no ANCHOR row is STANDARD).
    assert engine.calls[-1][0] == ("v2-repository-maintenance" if normal else "inspect_evals/ifeval")
    assert result["termination"]["reason"] == ("COMPLETE" if normal else "CALIBRATION_COMPLETE")
    assert result["role_qualification"] == ("QUALIFIED" if normal else "INCOMPLETE")
    cases = {e["case"]: e for e in result["vectors"]["coding"]["cases"]}
    if normal:
        assert (cases["code-gen-run-length"]["outcome"], cases["code-gen-run-length"]["reason"]) == (
            "NOT_SELECTED", "NOT_SELECTED")                                      # RETIRED
        assert (cases["code-gen-roman"]["row_outcome"], cases["code-gen-roman"]["attribution"]) == (
            "UNAVAILABLE", "GEPETTO")
        return
    first = ["code-gen-run-length", "code-gen-interval-merge", "code-gen-roman"]
    assert [cases[c]["outcome"] for c in first] == ["FAIL", "UNAVAILABLE", "UNAVAILABLE"]
    assert [(cases[c]["row_outcome"], cases[c]["attribution"]) for c in first] == [
        ("FAIL", "MODEL"), ("TIMEOUT", "INDETERMINATE"), ("UNAVAILABLE", "GEPETTO")]


def test_an_exhausted_coding_stage_ends_only_itself(tmp_path):
    # WO-5-C1: the NORMAL coding ceiling is 3,300 s; `code-gen-roman` is the screen's first coding row.
    result, engine = run(tmp_path, behavior={"code-gen-roman": (3301, "pass")})
    assert [c[0] for c in engine.calls if c[0] in POOL] == ["code-gen-roman"]
    assert result["capability_stages_exhausted"] == ["coding"]
    assert result["budget_exhausted"] == [{"stage": "coding", "budget": "STAGE"}]
    # the run goes on to the next stage, then ends INCOMPLETE_BUDGET; no role verdict
    assert engine.calls[-1][0] == "v2-repository-maintenance"
    assert result["termination"] == {"reason": "INCOMPLETE_BUDGET", "stage": "coding"}
    assert result["role_qualification"] == "INCOMPLETE"
    assert next(e for e in result["vectors"]["coding"]["cases"] if e["case"] == "code-gen-ledger")["reason"] == "NOT_RUN"
    # WO-4-A (F158-55): the row the budget cut is BUDGET_EXHAUSTED, INDETERMINATE -- neither MODEL
    # nor GEPETTO; the rows it never let start keep NOT_RUN and carry no origin.
    cut = next(row for row in result["instruments"] if row["task_id"] == "code-gen-roman")
    assert (cut["outcome"], cut["termination"], cut["failure_origin"]) == ("TIMEOUT", "DEADLINE_EXHAUSTED", "budget_exhausted")
    assert (cut["attribution"]["attribution"], cut["attribution"]["failure_origin"]) == ("INDETERMINATE", "budget_exhausted")
    cases = {entry["case"]: entry for entry in result["vectors"]["coding"]["cases"]}
    assert (cases["code-gen-roman"]["failure_origin"], cases["code-gen-roman"]["attribution"]) == (
        "budget_exhausted", "INDETERMINATE")
    assert (cases["code-gen-ledger"]["failure_origin"], cases["code-gen-ledger"]["attribution"]) == (None, None)
    coding = next(s for s in result["vectors"]["operational"]["stages"] if s["stage"] == "coding")
    assert coding["failure_origins"] == {"budget_exhausted": 1}


def test_the_vector_of_a_run(tmp_path):
    # CALIBRATION: the whole pool (`code-rep-paginate` is RETIRED, outside the STANDARD screen).
    result, _ = run(tmp_path, mode="CALIBRATION", behavior={"code-rep-paginate": (1, "fail")})
    vector = result["vectors"]["coding"]
    assert (vector["schema"], vector["stage"]) == ("coding-vector-v1", "coding")
    assert [e["case"] for e in vector["cases"]] == list(POOL)
    entry = next(e for e in vector["cases"] if e["case"] == "code-gen-roman")
    task = TASKS["code-gen-roman"]
    assert entry == {"case": "code-gen-roman", "task_identity": task.task_identity, "dimension": "GENERATION",
                     "outcome": "PASS", "row_outcome": "PASS", "reason": None,
                     "hidden_result": {"kind": "program", "exit_ok": True, "matched": True, "passed": True},
                     "public_tests": True, "failure_origin": None, "attribution": "MODEL",
                     "timings": {"wall_ms": 1000,
                                 "oracle": {"public_seconds": 0.1, "hidden_seconds": 0.1, "total_seconds": 2.0}},
                     "extraction": {"rule": "FILE_MARKER", "files": ["solution.py"]}}
    failed = next(e for e in vector["cases"] if e["case"] == "code-rep-paginate")
    assert (failed["outcome"], failed["reason"], failed["failure_origin"], failed["attribution"]) == (
        "FAIL", "WRONG_RESULT", "model", "MODEL")
    assert "patch_scope" in failed and "patch_scope" not in entry
    assert not any(key in vector for key in ("score", "rate", "pass_rate", "count"))


def test_a_run_that_never_reaches_the_stage_reads_not_run(tmp_path):
    result, _ = run(tmp_path, behavior={"v2-governance-boundary": (1, "fail")})
    cases = result["vectors"]["coding"]["cases"]
    assert {(e["outcome"], e["reason"]) for e in cases if e["case"] in STANDARD} == {("UNAVAILABLE", "NOT_RUN")}
    assert {(e["outcome"], e["reason"]) for e in cases if e["case"] not in STANDARD} == {("NOT_SELECTED", "NOT_SELECTED")}
    assert all(e["patch_scope"] is None for e in cases if e["dimension"] == "REPAIR")


def test_vector_assembly_reads_only_its_own_stage():
    task = TASKS["code-api-sqlite-top"]
    rows = [{"instrument": "reasoning", "task_identity": task.task_identity, "outcome": "PASS"}]
    assert coding_vector([task], rows)["cases"][0]["reason"] == "NOT_RUN"


def test_a_foreign_oracle_inspect_makes_every_coding_case_unavailable(tmp_path, monkeypatch):
    foreign = ORACLE_FACT | {"value": ORACLE_FACT["value"] | {"inspect_ai_version": "0.3.263"}}
    monkeypatch.setattr(runner, "probe_oracle_runtime", lambda runtime: foreign)
    result, engine = run(tmp_path)
    assert not any(c[0] in POOL for c in engine.calls), "the sandbox never ran"
    rows = [r for r in result["instruments"] if r["instrument"] == "coding"]
    # WO-1-F3b: + the repository-slice cases; WO-5-C1: the 14 STANDARD rows of the coding stage
    assert len(rows) == len([t for t in (*POOL, *(t.task_id for t in slice_tasks()[1:])) if t in STANDARD]) == 14
    assert {(r["outcome"], r["error_type"], r["attribution"]["attribution"]) for r in rows} == {
        ("UNAVAILABLE", "OracleVersionMismatch", "GEPETTO")}


# --- live: one WSL harness smoke over the hidden-program oracle shape ------------------------

@pytest.mark.parametrize("case_id", ["code-gen-roman", "code-rep-first-index"])
def test_live_sandbox_smoke(case_id):
    """Reference accepted, wrong rejected, in the real sandbox (WSL Docker, pinned image)."""
    case = items.coding_case(case_id)
    task = TASKS[case_id]
    verdicts = {}
    for name in ("reference", "wrong"):
        report = solver.assess_reply(task, reply(SOLUTIONS["cases"][case_id][name]), harness.run_case)
        oracle = report["oracle"]
        assert (oracle["provider"], oracle["sandbox_cleaned"], oracle["case_identity"]) == (
            "inspect/docker", True, case.identity), oracle
        evaluation, attribution = row_of(task, report)
        verdicts[name] = (oracle["passed"], oracle["hidden_result"]["passed"], evaluation.status.value,
                          attribution["attribution"])
    assert verdicts == {"reference": (True, True, "pass", "MODEL"), "wrong": (False, False, "fail", "MODEL")}
