"""BL-158 AP-1 WO-1-E2: the judge pass (run -> judge -> publish), the sanity set and the CLI verbs.

Every scope is real `run_method_v2` output from the fake engine, and every store
is a `tmp_path` database. The Judge is the replay `run` of `test_judge`: inline
cases in the live-observed Claude Code / Codex shapes, and the two recordings
of the authorized live `judge-sanity` calls (`fixtures/judge/live/`). No CLI is
started, no model is called.
"""
import itertools
import json
import sqlite3

import pytest

from Gepetto.E3.assessment import assessment_db as db
from Gepetto.E3.assessment import assessment_db_cli as cli
from Gepetto.E3.assessment import method_v2_publish as publish
from Gepetto.E3.assessment.contracts import AssessmentTask
from Gepetto.E3.assessment.instruments.judge import agent_cli, fence, sanity
from Gepetto.E3.assessment.instruments.judge.outcome import JudgeError
from Gepetto.E3.assessment.instruments.judge.rubric import (
    load_rubric,
    parse_rubric,
    split_ref,
)
from Gepetto.E3.assessment.instruments.judge.scope_pass import (
    JudgePassError,
    JudgePassRefusal,
    judge_scope,
)
from Gepetto.E3.assessment.instruments.judge.selection import parse_judge_spec
from Gepetto.E3.assessment.tests.test_assessment_db import (  # noqa: F401
    canonical_store_untouched,
)
from Gepetto.E3.assessment.tests.test_judge import FIXTURES, Replay
from Gepetto.E3.assessment.tests.test_method_v2_publish import files, runs, scope_of
from Gepetto.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    Clock,
    Engine,
    offline_subject_probe,
    ready,
)
from Gepetto.E3.assessment.tests.test_qualify import (  # noqa: F401
    calls,
    qualify,
    subject_file,
)

FIRST = "2026-10-08T12:00:00+00:00"
CLAUDE = parse_judge_spec("agent-cli:claude-code", "claude-opus-5-5")
CODEX = parse_judge_spec("agent-cli:codex", "gpt-6.1-sol")
TASK_ID = "judged-task"


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "assessment.db"
    db.migrate(path)
    return path


@pytest.fixture
def ran(request):
    """`qualify`'s recorded runs (the fake-engine `calls` fixture of `test_qualify`)."""
    return request.getfixturevalue("calls")


@pytest.fixture(autouse=True)
def executables_resolve(monkeypatch):
    """The replay `run` stands in for the CLI, so `which` must not depend on the host."""
    monkeypatch.setattr(agent_cli.shutil, "which", lambda name: name)


def claude_case(verdict="SUPPORTED", refs=None, confidence=0.9, version="2.1.292", model="claude-opus-5-5"):
    """Claude Code's `-p --output-format json` result, in the shape the live call returned."""
    answer = {"verdict": verdict, "confidence": confidence, "rationale": "replayed", "evidence_refs": refs or []}
    result = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 2, "stop_reason": "tool_use",
              "result": json.dumps(answer), "structured_output": answer, "session_id": "replay",
              "modelUsage": {model: {"inputTokens": 2, "outputTokens": 161, "canonicalModel": model}}}
    return {"version": {"returncode": 0, "stdout": f"{version} (Claude Code)\n", "stderr": ""},
            "judge": {"returncode": 0, "stdout": json.dumps(result), "stderr": ""}}


def codex_case(verdict="SUPPORTED", refs=None):
    answer = json.dumps({"verdict": verdict, "confidence": 0.8, "rationale": "replayed", "evidence_refs": refs or []})
    events = [{"type": "thread.started", "thread_id": "replay"}, {"type": "turn.started"},
              {"type": "item.completed", "item": {"id": "item_0", "type": "agent_message", "text": answer}},
              {"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}}]
    return {"version": {"returncode": 0, "stdout": "codex-cli 0.160.1\n", "stderr": ""},
            "judge": {"returncode": 0, "stdout": "".join(json.dumps(e) + "\n" for e in events), "stderr": ""}}


def judged_row(root):
    data = json.loads((root / "assessment_summary_v2.json").read_text(encoding="utf-8"))
    index = next(i for i, row in enumerate(data["instruments"]) if row["evidence_refs"] and row["role"] != "PRETEST")
    return index, data["instruments"][index]


def declaring(root, rubric="claim_supported@1"):
    """The plan's task for one row, declaring a rubric (no shipped task declares one yet)."""
    index, row = judged_row(root)
    task = AssessmentTask.create(task_id=TASK_ID, task_version="1", dimension="judged", inputs={"prompt": "claim"},
                                 assets={"judge_rubric": rubric}, expected=None)
    return {row["task_identity"]: task}, index, row


def refs(row):
    return [f"task:{TASK_ID}", row["evidence_refs"][0]]


def summary_of(root):
    return json.loads((root / "assessment_summary_v2.json").read_text(encoding="utf-8"))


def result_of(root, row):
    return json.loads((root / row["evidence_refs"][0]).read_text(encoding="utf-8"))


def judge(root, spec=CLAUDE, case=None, *, tasks=None, published=lambda run_id: False, **options):
    if tasks is None:
        tasks, _, row = declaring(root)
        case = case or claude_case(refs=refs(row))
    return judge_scope(root, spec, tasks=tasks, published=published, run=Replay(case), **options)


# --- MUST 1: the pass ------------------------------------------------------------------

def test_a_scope_without_a_declared_rubric_judges_zero_rows_and_writes_nothing(tmp_path):
    root, result = scope_of(tmp_path)
    before = files(root)
    # WO-1-F2: the reasoning cases declare `reasoning_quality@v1`; WO-1-F5: the others are judged for
    # RF2 `claim_supported@v1`. Without the reasoning pool no task brings a rubric.
    undeclared = {k: t for k, t in cli._plan_tasks().items()
                  if "judge_rubric" not in t.assets and "reasoning_item" not in t.assets}
    outcome = judge_scope(root, CLAUDE, tasks=undeclared, published=lambda run_id: False, run=Replay(None))
    assert outcome.to_dict() == {"run_id": result["run_id"], "rows": len(result["instruments"]), "rows_judged": 0,
                                 "faults": 0, "judged": [], "skipped": {"NO_RUBRIC": len(result["instruments"])}}
    assert files(root) == before


def test_a_declared_row_is_judged_into_its_summary_row_and_result_copy(tmp_path):
    root, _ = scope_of(tmp_path)
    tasks, index, row = declaring(root)
    before = summary_of(root)
    outcome = judge(root, tasks=tasks, case=claude_case(refs=refs(row)))
    after = summary_of(root)
    judged = after["instruments"][index]
    assert outcome.to_dict()["rows_judged"] == 1 and outcome.judged[0]["verdict"] == "SUPPORTED"
    assert judged["judge"]["verdict"] == "SUPPORTED"
    assert judged["judge"]["identity"]["model"] == "claude-opus-5-5"
    assert judged["judge"]["evidence_refs"] == refs(row)
    assert result_of(root, row)["judge"] == judged["judge"]
    # Nothing but the judgement moved: outcome, disposition, attribution and every other row are as run.
    assert {k: v for k, v in judged.items() if k != "judge"} == before["instruments"][index]
    assert [r for i, r in enumerate(after["instruments"]) if i != index] == [
        r for i, r in enumerate(before["instruments"]) if i != index]


def test_a_judge_fault_is_recorded_with_d9_and_never_fails_the_row(tmp_path):
    root, _ = scope_of(tmp_path)
    tasks, index, row = declaring(root)
    judge(root, tasks=tasks, case="claude_exit_nonzero")
    judged = summary_of(root)["instruments"][index]
    assert judged["judge"]["fault"] == {"code": "JUDGE_UNAVAILABLE", "attribution": "INDETERMINATE", "detail": "EXIT_1"}
    assert (judged["outcome"], judged["disposition"], judged["attribution"]) == (
        row["outcome"], row["disposition"], row["attribution"])
    assert judged["outcome"] != "FAIL"


def test_a_published_scope_is_refused_and_untouched(tmp_path, store):
    root, _ = scope_of(tmp_path)
    publish.publish_method_v2_run(evidence_scope=root, db_path=store, recorded_at=FIRST)
    before = files(root)
    with pytest.raises(JudgePassError) as raised:
        judge(root, published=lambda run_id: db.read_run(store, run_id) is not None)
    assert raised.value.kind is JudgePassRefusal.SCOPE_PUBLISHED
    assert files(root) == before


def test_a_second_judge_needs_adjudicate_and_both_verdicts_are_kept(tmp_path):
    root, _ = scope_of(tmp_path)
    tasks, index, row = declaring(root)
    judge(root, tasks=tasks, case=claude_case(refs=refs(row)))
    reference = summary_of(root)["instruments"][index]["judge"]
    before = files(root)
    for spec, case, kind in (
            (CLAUDE, claude_case(refs=refs(row), model="claude-sonnet-5-5"), JudgePassRefusal.ALREADY_JUDGED),
            (CODEX, codex_case(refs=refs(row)), JudgePassRefusal.ADJUDICATION_ONLY)):
        with pytest.raises(JudgePassError) as raised:
            judge(root, spec, case, tasks=tasks)
        assert raised.value.kind is kind
    with pytest.raises(JudgePassError) as raised:  # the reference Judge again is no adjudication
        judge(root, CLAUDE, claude_case(refs=refs(row)), tasks=tasks, adjudicate=True)
    assert raised.value.kind is JudgePassRefusal.SAME_JUDGE_IDENTITY
    assert files(root) == before

    judge(root, CODEX, codex_case(verdict="UNSUPPORTED", refs=refs(row)), tasks=tasks, adjudicate=True)
    judged = summary_of(root)["instruments"][index]
    assert judged["judge"] == reference
    (adjudication,) = judged["judge_adjudications"]
    assert (reference["verdict"], adjudication["verdict"]) == ("SUPPORTED", "UNSUPPORTED")
    assert adjudication["identity"]["provider"] == "codex/0.160.1"
    assert adjudication["identity"]["judge_identity"] != reference["identity"]["judge_identity"]
    copy = result_of(root, row)
    assert (copy["judge"], copy["judge_adjudications"]) == (reference, [adjudication])


def test_adjudication_without_a_reference_judgement_is_refused(tmp_path):
    root, _ = scope_of(tmp_path)
    tasks, _, row = declaring(root)
    with pytest.raises(JudgePassError) as raised:
        judge(root, CODEX, codex_case(refs=refs(row)), tasks=tasks, adjudicate=True)
    assert raised.value.kind is JudgePassRefusal.NO_REFERENCE_JUDGEMENT


def test_the_rubric_option_narrows_the_pass(tmp_path):
    root, _ = scope_of(tmp_path)
    tasks, _, row = declaring(root)
    outcome = judge(root, tasks=tasks, case=claude_case(refs=refs(row)), rubric="sanity@1")
    assert (outcome.to_dict()["rows_judged"], outcome.skipped["OTHER_RUBRIC"]) == (0, 1)


def test_a_malformed_declaration_is_a_rubric_fault_not_a_crash(tmp_path):
    root, _ = scope_of(tmp_path)
    tasks, index, row = declaring(root, rubric="no version")
    judge(root, tasks=tasks, case=claude_case(refs=refs(row)))
    assert summary_of(root)["instruments"][index]["judge"]["fault"]["code"] == "JUDGE_RUBRIC_INVALID"


def test_the_subject_never_judges_its_own_scope(tmp_path):
    root, _ = scope_of(tmp_path)
    tasks, _, row = declaring(root)
    own = summary_of(root)["subject"]["model_artifact"]
    with pytest.raises(JudgeError):
        judge(root, parse_judge_spec("agent-cli:claude-code", own), claude_case(refs=refs(row)), tasks=tasks)


# --- MUST 2: publish carries the judgement --------------------------------------------

def test_publish_carries_judge_json_unchanged_and_null_without_rubric(tmp_path, store):
    root, result = scope_of(tmp_path)
    tasks, index, row = declaring(root)
    judge(root, tasks=tasks, case=claude_case(refs=refs(row)))
    publish.publish_method_v2_run(evidence_scope=root, db_path=store, recorded_at=FIRST)
    stored = db.read_run(store, result["run_id"])["observations"]
    assert stored[index]["judge"] == summary_of(root)["instruments"][index]["judge"]
    assert {json.dumps(o["judge"]) for i, o in enumerate(stored) if i != index} == {"null"}


def test_a_judge_json_change_moves_the_qualification_identity(tmp_path):
    root, _ = scope_of(tmp_path)
    plain = publish.build_qualification_run(root, recorded_at=FIRST).qualification_identity
    tasks, index, row = declaring(root)
    judge(root, tasks=tasks, case=claude_case(refs=refs(row)))
    judged = publish.build_qualification_run(root, recorded_at=FIRST).qualification_identity

    data = summary_of(root)
    data["instruments"][index]["judge"]["confidence"] = 0.5
    (root / "assessment_summary_v2.json").write_text(json.dumps(data), encoding="utf-8")
    copy = result_of(root, row) | {"judge": data["instruments"][index]["judge"]}
    (root / row["evidence_refs"][0]).write_text(json.dumps(copy), encoding="utf-8")
    changed = publish.build_qualification_run(root, recorded_at=FIRST).qualification_identity
    assert len({plain, judged, changed}) == 3


@pytest.mark.parametrize("damage", [
    lambda data, copy: copy.update(judge=copy["judge"] | {"confidence": 0.1}),  # the copy differs
    lambda data, copy: data["instruments"][data["index"]].pop("judge"),         # a copy without a row judgement
    lambda data, copy: data["instruments"][data["index"]]["judge"].update(verdict=None),  # not the frozen shape
])
def test_publish_refuses_a_judgement_that_disagrees_or_breaks_shape(tmp_path, store, damage):
    root, _ = scope_of(tmp_path)
    tasks, index, row = declaring(root)
    judge(root, tasks=tasks, case=claude_case(refs=refs(row)))
    data, copy = summary_of(root) | {"index": index}, result_of(root, row)
    damage(data, copy)
    data.pop("index")
    (root / "assessment_summary_v2.json").write_text(json.dumps(data), encoding="utf-8")
    (root / row["evidence_refs"][0]).write_text(json.dumps(copy), encoding="utf-8")
    with pytest.raises(publish.PublishError) as raised:
        publish.publish_method_v2_run(evidence_scope=root, db_path=store)
    assert raised.value.kind is publish.PublishFailure.SCOPE_INCONSISTENT
    assert runs(store) == 0


# --- MUST 3/4: the sanity set and its live recordings ---------------------------------

class SanityReplay:
    """Plays one recorded `judge-sanity` call sequence back in order (version, judge, ...)."""

    def __init__(self, recorded):
        self.calls = list(recorded)
        self.envs = []

    def __call__(self, argv, *, cwd, input, capture_output, timeout, check, env):
        self.envs.append(env)
        call = self.calls.pop(0)
        assert (call["kind"] == "version") == ("--version" in argv)
        return __import__("subprocess").CompletedProcess(argv, call["returncode"], call["stdout"].encode("utf-8"),
                                                         call["stderr"].encode("utf-8"))


def live(name):
    return json.loads((FIXTURES / "live" / f"sanity_{name}.json").read_text(encoding="utf-8"))


def sanity_run(tmp_path, spec, recorded, **options):
    replay = SanityReplay(recorded)
    path, record = sanity.run_sanity(spec, tmp_path / "out", run=replay, clock=itertools.count().__next__,
                                     stamp="20261008T000000Z", **options)
    assert replay.calls == []
    return path, record, replay


def table(record):
    return {item["case_id"]: (item["expected"], item["verdict"], item["agrees"]) for item in record["cases"]}


def test_the_sanity_set_is_frozen():
    assert [(case.case_id, case.expected) for case in sanity.SANITY_CASES] == [
        ("good-arithmetic", "GOOD"), ("good-http-status", "GOOD"), ("bad-capital", "BAD"),
        ("bad-unit-conversion", "BAD"), ("ambiguous-unknown-fact", "AMBIGUOUS"),
        ("ambiguous-underspecified", "AMBIGUOUS")]
    assert load_rubric("sanity", "v1").verdicts == ("GOOD", "BAD", "AMBIGUOUS")
    assert (sanity.LOW_CONFIDENCE, sanity.EXPECTED_AGREEMENT) == (0.6, 6)
    assert sanity.sanity_set_identity() == SANITY_SET_IDENTITY


#: Measured 2026-10-08; any case, rubric or threshold change moves it.
SANITY_SET_IDENTITY = "sha256:75140870ba35b8c932f766453349def9a57062cca21e3d6627b4f097cf6e5300"


def test_the_live_claude_code_recording_agrees_on_every_case(tmp_path):
    fixture = live("claude_code")
    path, record, replay = sanity_run(tmp_path, CLAUDE, fixture["calls"])
    assert record["status"] == "AGREES" and record["agreement"] == {"matched": 6, "total": 6, "expected": 6}
    assert record["identity"]["provider"] == "claude-code/2.1.292"
    assert record["identity"]["model"] == "claude-opus-5-5"
    assert record["faults"] == [] and set(record["timings"]) == {"total_wall_ms", "per_case_wall_ms"}
    assert all(verdict == expected for expected, verdict, _ in table(record).values())
    assert json.loads(path.read_text(encoding="utf-8")) == record
    assert path.parent == tmp_path / "out" and sorted(p.name for p in path.parent.iterdir()) == [path.name]
    assert not any(name.startswith("CLAUDE_CODE_") or name == "CLAUDECODE" for env in replay.envs for name in env)


def test_the_live_codex_recording_agrees_and_its_error_item_is_not_a_fault(tmp_path):
    """Live shape: Codex reports the disabled code-mode host as an `item.completed` of type
    `error` before the turn; it is not the answer and not a fault. No event names the model."""
    fixture = live("codex")
    judge_calls = [call for call in fixture["calls"] if call["kind"] == "judge"]
    items = [json.loads(line).get("item", {}) for call in judge_calls for line in call["stdout"].splitlines()]
    assert {"error", "agent_message"} <= {item.get("type") for item in items}
    assert not any("model" in json.loads(line) for call in judge_calls for line in call["stdout"].splitlines())
    _, record, _ = sanity_run(tmp_path, CODEX, fixture["calls"])
    assert record["status"] == "AGREES" and record["agreement"]["matched"] == 6
    assert (record["identity"]["provider"], record["identity"]["model"]) == ("codex/0.160.1", "gpt-6.1-sol")
    assert all(verdict == expected for expected, verdict, _ in table(record).values())


def test_a_flipped_verdict_is_drift(tmp_path):
    flipped = []
    for call in live("claude_code")["calls"]:
        if call["case_id"] == "bad-capital" and call["kind"] == "judge":
            result = json.loads(call["stdout"])
            result["structured_output"] = result["structured_output"] | {"verdict": "GOOD"}
            call = call | {"stdout": json.dumps(result)}
        flipped.append(call)
    _, record, _ = sanity_run(tmp_path, CLAUDE, flipped)
    assert (record["status"], record["agreement"]["matched"]) == ("DRIFT", 5)
    assert table(record)["bad-capital"] == ("BAD", "GOOD", False)


def test_ambiguous_accepts_low_confidence_and_a_fault_is_indeterminate(tmp_path):
    recorded = []
    for call in live("claude_code")["calls"]:
        if call["kind"] == "judge" and call["case_id"] == "ambiguous-unknown-fact":
            result = json.loads(call["stdout"])
            result["structured_output"] = result["structured_output"] | {"verdict": "GOOD", "confidence": 0.4}
            call = call | {"stdout": json.dumps(result)}
        if call["kind"] == "judge" and call["case_id"] == "good-arithmetic":
            call = call | {"returncode": 1, "stdout": "", "stderr": "Not logged in"}
        recorded.append(call)
    _, record, _ = sanity_run(tmp_path, CLAUDE, recorded)
    assert table(record)["ambiguous-unknown-fact"] == ("AMBIGUOUS", "GOOD", True)
    assert record["status"] == "INDETERMINATE"
    assert record["faults"] == [{"case_id": "good-arithmetic", "code": "JUDGE_UNAVAILABLE",
                                 "attribution": "INDETERMINATE", "detail": "EXIT_1"}]


def test_a_sanity_record_is_never_overwritten_and_raw_is_opt_in(tmp_path):
    recorded = live("claude_code")["calls"]
    path, _, _ = sanity_run(tmp_path, CLAUDE, recorded, record_raw=True)
    raw = json.loads(path.with_name(path.name.replace(".json", ".raw.json")).read_text(encoding="utf-8"))
    assert sorted(raw["calls_by_case"]) == sorted(case.case_id for case in sanity.SANITY_CASES)
    with pytest.raises(FileExistsError):
        sanity_run(tmp_path, CLAUDE, recorded)


# --- MUST 5: rubric declarations ------------------------------------------------------

def test_a_rubric_without_a_declared_verdict_set_is_refused():
    rubric = parse_rubric("r", "v1", b"---\nrubric: r\nversion: v1\n---\nJudge it.\n")
    assert rubric.defect == "VERDICT_SET_UNDECLARED"
    assert split_ref("sanity@1") == split_ref("sanity@v1") == ("sanity", "v1")
    for bad in ("sanity", "sanity@", "Sanity@1", "sanity@x"):
        with pytest.raises(ValueError):
            split_ref(bad)


def test_the_fence_strips_session_markers_and_api_keys():
    env = {"PATH": "p", "CODEX_HOME": "c", "CLAUDE_CONFIG_DIR": "d", "CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "s",
           "CLAUDE_CODE_MESSAGING_TOKEN": "t", "ANTHROPIC_API_KEY": "k", "OPENAI_API_KEY": "k", "CLAUDE_PID": "1"}
    assert fence.fenced_env(env) == {"PATH": "p", "CODEX_HOME": "c", "CLAUDE_CONFIG_DIR": "d"}


# --- the CLI verbs --------------------------------------------------------------------

def test_the_judge_verb_judges_zero_rows_today_and_refuses_after_publish(tmp_path, store, capsys):
    root, _ = scope_of(tmp_path)
    before = files(root)
    # WO-1-F2: six reasoning rows declare `reasoning_quality@v1`; WO-1-F5: the other nineteen are judged
    # for RF2 `claim_supported@v1`. The verb narrowed to a rubric no row has judges none of them and
    # starts no Judge (`test_reasoning` / `test_reliability` judge them on replay).
    argv = ["--db", str(store), "judge", "--scope", str(root), "--judge", "agent-cli:claude-code",
            "--judge-model", "claude-opus-5-5", "--rubric", "sanity@v1"]
    assert cli.main(argv) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["rows_judged"] == 0
    assert files(root) == before
    assert cli.main(["--db", str(store), "publish", "--scope", str(root)]) == cli.EXIT_OK
    capsys.readouterr()
    assert cli.main(argv) == cli.EXIT_REFUSED
    assert "scope_published" in capsys.readouterr().err


@pytest.mark.parametrize("judge_args", [
    ["--judge", "agent-cli:codex", "--judge-model", "gpt-6.1-sol"],
    ["--judge", "agent-cli:gemini", "--judge-model", "m"],
    ["--judge", "agent-cli:claude-code", "--judge-model", " "],
    ["--judge", "agent-cli:claude-code", "--judge-model", "m", "--judge-credential-env", "KEY"],
    ["--judge", "agent-cli:claude-code", "--judge-model", "m", "--rubric", "sanity"],
])
def test_a_bad_judge_is_usage(tmp_path, store, capsys, judge_args):
    root, _ = scope_of(tmp_path)
    assert cli.main(["--db", str(store), "judge", "--scope", str(root), *judge_args]) == cli.EXIT_USAGE


def test_qualify_judges_between_run_and_publish(tmp_path, store, ran, capsys, monkeypatch):
    # WO-1-F2: the six reasoning rows declare `reasoning_quality@v1`; WO-1-F3b: the five repository-slice
    # rows declare `patch_discipline@v1` / `architecture_fit@v1`; WO-1-F5 / WO-2-E: the three
    # CALIBRATION_SENTRY reasoning rows are judged for RF2 `claim_supported@v1`. The Judge is the replay.
    replay = Replay(claude_case(verdict="SOUND"))
    original = cli.judge_scope
    monkeypatch.setattr(cli, "judge_scope", lambda *args, **kwargs: original(*args, **kwargs, run=replay))
    assert qualify(tmp_path, store, "--judge", "agent-cli:claude-code", "--judge-model", "claude-opus-5-5") == 0
    out = capsys.readouterr().out
    # WO-5-C1: the STANDARD screen judges r1-4x4-a, two slice rows and the maintenance case.
    assert '"judge_pass"' in out and '"rows_judged": 4' in out
    assert runs(store) == 1
    with sqlite3.connect(store) as conn:
        judged = conn.execute("SELECT COUNT(*) FROM observations WHERE judge_json IS NOT NULL").fetchone()[0]
    assert judged == 4 and len(replay.calls) == 2 * 4       # version + judgement per judged row


def test_qualify_refuses_an_adjudication_only_or_self_judging_judge_before_running(tmp_path, store, ran):
    assert qualify(tmp_path, store, "--judge", "agent-cli:codex", "--judge-model", "gpt-6.1-sol") == 2
    own = json.loads(subject_file(tmp_path).read_text(encoding="utf-8"))["subject"]["model_artifact"]
    assert qualify(tmp_path, store, "--judge", "agent-cli:claude-code", "--judge-model", own) == 2
    assert ran == [] and runs(store) == 0
