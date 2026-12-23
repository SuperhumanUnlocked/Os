"""BL-158 AP-1 WO-1-E2: the judge pass (run -> judge -> publish), the sanity set and the CLI verbs.

Every scope is real `run_method_v2` output from the fake engine, and every store
is a `tmp_path` database. The Judge is the replay `run` of `test_judge`: inline
cases in the live-observed Claude Code / Codex shapes, and the two recordings
of the authorized live `judge-sanity` calls (`fixtures/judge/live/`). No CLI is
started, no model is called.

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""
import json
import sqlite3
from types import SimpleNamespace

import pytest

from os_organism.E3.assessment import assessment_db as db
from os_organism.E3.assessment import assessment_db_cli as cli
from os_organism.E3.assessment import method_v2_publish as publish
from os_organism.E3.assessment.contracts import AssessmentTask
from os_organism.E3.assessment.instruments.judge import (
    agent_cli,
    endpoint,
    fence,
    sanity,
)
from os_organism.E3.assessment.instruments.judge.outcome import JudgeError
from os_organism.E3.assessment.instruments.judge.rubric import (
    parse_rubric,
    split_ref,
)
from os_organism.E3.assessment.instruments.judge.scope_pass import (
    JudgePassError,
    JudgePassRefusal,
    judge_scope,
)
from os_organism.E3.assessment.instruments.judge.selection import parse_judge_spec
from os_organism.E3.assessment.tests._contract_cache import (  # noqa: F401
    cached_method_contract,
    frozen_method_contract,
)
from os_organism.E3.assessment.tests.test_assessment_db import (  # noqa: F401
    canonical_store_untouched,
)
from os_organism.E3.assessment.tests.test_judge import Replay, live, sanity_run, table
from os_organism.E3.assessment.tests.test_method_v2_publish import files, runs, scope_of
from os_organism.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    Clock,
    Engine,
    offline_subject_probe,
    ready,
)
from os_organism.E3.assessment.tests.test_qualify import (  # noqa: F401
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

@pytest.mark.tier_b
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


@pytest.mark.tier_b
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


LOCAL = parse_judge_spec("local-endpoint:http://127.0.0.1:1/v1", "judge-local")
CLOUD = parse_judge_spec("cloud-api:http://127.0.0.1:1/v1", "judge-local")


def replay_pass(monkeypatch, spec, verdict, evidence_refs):
    """Inject both transports so an erroneous provider choice stays offline."""
    case = codex_case if spec == CODEX else claude_case
    replay = Replay(case(verdict=verdict, refs=evidence_refs))

    async def generate(self, prompt, api_key):
        answer = {"verdict": verdict, "confidence": 0.9, "rationale": "replayed", "evidence_refs": evidence_refs}
        return SimpleNamespace(error=None, model="judge-local-7b", completion=json.dumps(answer))

    monkeypatch.setattr(endpoint.EndpointProvider, "_generate", generate)
    monkeypatch.setattr(cli, "judge_scope", lambda *args, **kw: judge_scope(*args, **kw, run=replay))
    return replay


def check_identity(payload, spec):
    identity = payload["identity"]
    if spec in (LOCAL, CLOUD):
        assert identity["provider_class"] == ("LOCAL_ENDPOINT" if spec == LOCAL else "CLOUD_API")
        assert identity["model"] == "judge-local-7b"
    else:
        assert identity["provider"].startswith(spec.tool + "/")
        assert identity["model"] == spec.model


@pytest.mark.tier_b
@pytest.mark.parametrize("first,second", [(CLAUDE, CODEX), (CODEX, CLAUDE), (LOCAL, CLOUD), (CLOUD, LOCAL)])
def test_a_second_judge_needs_adjudicate_and_both_verdicts_are_kept(tmp_path, store, monkeypatch, capsys, first, second):
    root, _ = scope_of(tmp_path)
    tasks, index, row = declaring(root)
    monkeypatch.setattr(cli, "_plan_tasks", lambda: tasks)

    def invoke(spec, *flags):
        verdict = "UNSUPPORTED" if flags else "SUPPORTED"
        replay_pass(monkeypatch, spec, verdict, refs(row))
        return cli.main(["--db", str(store), "judge", "--scope", str(root), "--judge", spec.spec,
                         "--judge-model", spec.model, *flags])

    assert invoke(first) == cli.EXIT_OK
    reference = summary_of(root)["instruments"][index]["judge"]
    check_identity(reference, first)
    before = files(root)
    with pytest.raises(JudgePassError) as raised:
        judge(root, CODEX, codex_case(refs=refs(row)), tasks=tasks)
    assert raised.value.kind is JudgePassRefusal.ALREADY_JUDGED
    assert invoke(first, "--adjudicate") == cli.EXIT_REFUSED
    assert JudgePassRefusal.SAME_JUDGE_IDENTITY.value in capsys.readouterr().err
    assert files(root) == before

    assert invoke(second, "--adjudicate") == cli.EXIT_OK
    judged = summary_of(root)["instruments"][index]
    assert judged["judge"] == reference
    (adjudication,) = judged["judge_adjudications"]
    assert (reference["verdict"], adjudication["verdict"]) == ("SUPPORTED", "UNSUPPORTED")
    check_identity(adjudication, second)
    assert adjudication["identity"]["judge_identity"] != reference["identity"]["judge_identity"]
    copy = result_of(root, row)
    assert (copy["judge"], copy["judge_adjudications"]) == (reference, [adjudication])
    before = files(root)
    assert invoke(second, "--adjudicate") == cli.EXIT_REFUSED
    assert JudgePassRefusal.SAME_JUDGE_IDENTITY.value in capsys.readouterr().err
    assert files(root) == before


@pytest.mark.tier_b
def test_adjudication_without_a_reference_judgement_is_refused(tmp_path):
    root, _ = scope_of(tmp_path)
    tasks, _, row = declaring(root)
    with pytest.raises(JudgePassError) as raised:
        judge(root, CODEX, codex_case(refs=refs(row)), tasks=tasks, adjudicate=True)
    assert raised.value.kind is JudgePassRefusal.NO_REFERENCE_JUDGEMENT


@pytest.mark.tier_b
def test_the_rubric_option_narrows_the_pass(tmp_path):
    root, _ = scope_of(tmp_path)
    tasks, _, row = declaring(root)
    outcome = judge(root, tasks=tasks, case=claude_case(refs=refs(row)), rubric="sanity@1")
    assert (outcome.to_dict()["rows_judged"], outcome.skipped["OTHER_RUBRIC"]) == (0, 1)


@pytest.mark.tier_b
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

@pytest.mark.tier_b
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

@pytest.mark.tier_b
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


@pytest.mark.tier_b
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


@pytest.mark.tier_b
def test_a_sanity_record_is_never_overwritten_and_raw_is_opt_in(tmp_path):
    recorded = live("claude_code")["calls"]
    path, _, _ = sanity_run(tmp_path, CLAUDE, recorded, record_raw=True)
    raw = json.loads(path.with_name(path.name.replace(".json", ".raw.json")).read_text(encoding="utf-8"))
    assert sorted(raw["calls_by_case"]) == sorted(case.case_id for case in sanity.SANITY_CASES)
    with pytest.raises(FileExistsError):
        sanity_run(tmp_path, CLAUDE, recorded)


# --- MUST 5: rubric declarations ------------------------------------------------------

@pytest.mark.tier_b
def test_a_rubric_without_a_declared_verdict_set_is_refused():
    rubric = parse_rubric("r", "v1", b"---\nrubric: r\nversion: v1\n---\nJudge it.\n")
    assert rubric.defect == "VERDICT_SET_UNDECLARED"
    assert split_ref("sanity@1") == split_ref("sanity@v1") == ("sanity", "v1")
    for bad in ("sanity", "sanity@", "Sanity@1", "sanity@x"):
        with pytest.raises(ValueError):
            split_ref(bad)


@pytest.mark.tier_b
def test_the_fence_strips_session_markers_and_api_keys():
    env = {"PATH": "p", "CODEX_HOME": "c", "CLAUDE_CONFIG_DIR": "d", "CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "s",
           "CLAUDE_CODE_MESSAGING_TOKEN": "t", "ANTHROPIC_API_KEY": "k", "OPENAI_API_KEY": "k", "CLAUDE_PID": "1"}
    assert fence.fenced_env(env) == {"PATH": "p", "CODEX_HOME": "c", "CLAUDE_CONFIG_DIR": "d"}


# --- the CLI verbs --------------------------------------------------------------------

@pytest.mark.tier_b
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


@pytest.mark.tier_b
@pytest.mark.parametrize("judge_args", [
    ["--judge", "agent-cli:gemini", "--judge-model", "m"],
    ["--judge", "agent-cli:claude-code", "--judge-model", " "],
    ["--judge", "agent-cli:claude-code", "--judge-model", "m", "--judge-credential-env", "KEY"],
    ["--judge", "agent-cli:claude-code", "--judge-model", "m", "--rubric", "sanity"],
])
def test_a_bad_judge_is_usage(tmp_path, store, capsys, judge_args, monkeypatch):
    replay = replay_pass(monkeypatch, CLAUDE, "SUPPORTED", [])
    root, _ = scope_of(tmp_path)
    assert cli.main(["--db", str(store), "judge", "--scope", str(root), *judge_args]) == cli.EXIT_USAGE
    assert replay.calls == []


@pytest.mark.tier_b
@pytest.mark.parametrize("spec", [CLAUDE, CODEX, LOCAL, CLOUD])
def test_qualify_judges_between_run_and_publish(tmp_path, store, ran, capsys, monkeypatch, spec):
    # WO-1-F2: the six reasoning rows declare `reasoning_quality@v1`; WO-1-F3b: the five repository-slice
    # rows declare `patch_discipline@v1` / `architecture_fit@v1`; WO-1-F5 / WO-2-E: the three
    # CALIBRATION_SENTRY reasoning rows are judged for RF2 `claim_supported@v1`. The Judge is the replay.
    replay = replay_pass(monkeypatch, spec, "SOUND", [])
    assert qualify(tmp_path, store, "--judge", spec.spec, "--judge-model", spec.model) == 0
    out = capsys.readouterr().out
    # WO-5-C1: the STANDARD screen judges r1-4x4-a, two slice rows and the maintenance case.
    assert '"judge_pass"' in out and '"rows_judged": 4' in out
    assert runs(store) == 1
    with sqlite3.connect(store) as conn:
        judged = conn.execute("SELECT judge_json FROM observations WHERE judge_json IS NOT NULL").fetchall()
    assert len(judged) == 4
    for (payload,) in judged:
        check_identity(json.loads(payload), spec)
    assert len(replay.calls) == (0 if spec in (LOCAL, CLOUD) else 2 * len(judged))


@pytest.mark.tier_b
def test_qualify_refuses_a_self_judging_judge_before_running(tmp_path, store, ran, monkeypatch):
    monkeypatch.setattr(cli, "judge_scope", lambda *a, **kw: pytest.fail("unexpected Judge dispatch"))
    own = json.loads(subject_file(tmp_path).read_text(encoding="utf-8"))["subject"]["model_artifact"]
    assert qualify(tmp_path, store, "--judge", "agent-cli:claude-code", "--judge-model", own) == 2
    assert ran == [] and runs(store) == 0
