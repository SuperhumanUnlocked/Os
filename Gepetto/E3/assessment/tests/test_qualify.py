"""BL-157 AP-2: `qualify`, the single current qualification path (run + publish).

The real `run_method_v2` runs with the fake engine of `test_method_v2_runner`.
The Subject server probe is offline, and every store is a `tmp_path` database.
"""
import json
import sqlite3

import pytest

from Gepetto.E3.assessment import assessment_db as db
from Gepetto.E3.assessment import assessment_db_cli as cli
from Gepetto.E3.assessment import method_v2_publish as publish
from Gepetto.E3.assessment import method_v2_runner as runner
from Gepetto.E3.assessment.tests.test_assessment_db import (  # noqa: F401
    canonical_store_untouched,
)
from Gepetto.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    Clock,
    Engine,
    offline_subject_probe,
)
from Gepetto.E3.assessment.tests.test_metrics import subject

SECRET = "sk-test-not-a-real-key"


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "assessment.db"
    db.migrate(path)
    return path


@pytest.fixture
def calls(monkeypatch):
    """`run_method_v2` with the fake engine, recording what qualify passed."""
    seen = []

    def run(**kwargs):
        seen.append(kwargs)
        clock = Clock()
        return runner.run_method_v2(**kwargs, engine=Engine(clock), clock=clock)

    monkeypatch.setattr(cli, "run_method_v2", run)
    return seen


def subject_file(tmp_path, *, form="create", **extra):
    values = subject().to_dict()
    if form == "create":
        values = {k: v for k, v in values.items() if k not in {"schema_version", "subject_identity"}}
    data = {"subject": values, "readiness_evidence": ["readiness.json"], "frozen_confirmation": True} | extra
    path = tmp_path / "subject.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def qualify(tmp_path, store, *extra, subject_path=None, scope="scope", intent="NEW", no_judge=True):
    """`qualify` as an operator types it. A run without `--judge` says `--no-judge` (WO-2-C, L158-05)
    unless `no_judge=False` leaves the preflight to refuse it."""
    unjudged = ["--no-judge"] if no_judge and "--judge" not in extra and "--no-judge" not in extra else []
    return cli.main(["--db", str(store), "qualify", "--subject", str(subject_path or subject_file(tmp_path)),
                     "--endpoint", "http://spark:8000/v1", "--scope", str(tmp_path / scope), "--intent", intent,
                     *extra, *unjudged])


@pytest.mark.parametrize("form", ["create", "from_dict"])
def test_qualify_runs_method_v2_and_publishes_the_run(tmp_path, store, calls, capsys, form):
    assert qualify(tmp_path, store, subject_path=subject_file(tmp_path, form=form)) == cli.EXIT_OK
    out = json.loads(capsys.readouterr().out)
    assert (out["outcome"], out["role_qualification"], out["workload_suitability"]) == (
        "recorded", "QUALIFIED", "PASS")
    stored = db.read_run(store, out["run_identity"])
    assert stored["qualification_identity"] == out["qualification_identity"]
    assert calls[0]["subject"].subject.subject_identity == subject().subject_identity
    assert calls[0]["device_agent"] is None and calls[0]["api_key"] is None
    assert cli.main(["--db", str(store), "publish", "--scope", str(tmp_path / "scope")]) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["outcome"] == "already_recorded"


def test_qualify_passes_the_device_agent_and_reads_the_key_only_from_the_environment(
        tmp_path, store, calls, monkeypatch):
    monkeypatch.setenv("SPARK_KEY", SECRET)
    assert qualify(tmp_path, store, "--agent-url", "http://spark:8080", "--workload", "vllm-qwen",
                   "--api-key-env", "SPARK_KEY") == cli.EXIT_OK
    assert calls[0]["device_agent"] == runner.DeviceAgentTarget("http://spark:8080", "vllm-qwen")
    assert calls[0]["api_key"] == SECRET
    written = [p.read_bytes() for p in (tmp_path / "scope").rglob("*") if p.is_file()]
    assert written and all(SECRET.encode() not in data for data in written)


@pytest.mark.parametrize("damage", [
    lambda path: path.write_text("{", encoding="utf-8"),
    lambda path: path.write_text(json.dumps({"subject": {}}), encoding="utf-8"),
    lambda path: path.write_text(json.dumps(json.loads(path.read_text()) | {"api_key": SECRET}),
                                 encoding="utf-8"),
    lambda path: path.write_text(json.dumps(json.loads(path.read_text()) | {"frozen_confirmation": False}),
                                 encoding="utf-8"),
])
def test_an_invalid_subject_file_is_usage_and_runs_nothing(tmp_path, store, calls, damage):
    path = subject_file(tmp_path)
    damage(path)
    assert qualify(tmp_path, store, subject_path=path) == cli.EXIT_USAGE
    assert calls == [] and not (tmp_path / "scope").exists()


@pytest.mark.parametrize("extra", [
    ("--agent-url", "http://spark:8080"),
    ("--workload", "vllm-qwen"),
    ("--api-key-env", "GEPETTO_TEST_UNSET_KEY"),
])
def test_incomplete_operator_arguments_are_usage(tmp_path, store, calls, extra):
    assert qualify(tmp_path, store, *extra) == cli.EXIT_USAGE
    assert calls == []


def test_an_unusable_store_is_refused_before_the_run(tmp_path, calls):
    assert qualify(tmp_path, tmp_path / "unmigrated.db") == cli.EXIT_REFUSED
    assert calls == [] and not (tmp_path / "unmigrated.db").exists()


def test_a_run_that_does_not_terminate_publishes_nothing(tmp_path, store, calls, capsys):
    assert qualify(tmp_path, store) == cli.EXIT_OK
    capsys.readouterr()
    assert qualify(tmp_path, store) == cli.EXIT_RUN_FAILED  # the scope already holds a run
    assert "run failed" in capsys.readouterr().err
    assert len(calls) == 2


def test_a_publish_refusal_keeps_the_scope_for_a_retry(tmp_path, store, calls, monkeypatch, capsys):
    def refuse(**kwargs):
        raise publish.PublishError(publish.PublishFailure.STORE_REFUSED, "locked")

    monkeypatch.setattr(cli, "publish_method_v2_run", refuse)
    assert qualify(tmp_path, store) == cli.EXIT_REFUSED
    assert "store_refused" in capsys.readouterr().err
    monkeypatch.undo()
    assert cli.main(["--db", str(store), "publish", "--scope", str(tmp_path / "scope")]) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["outcome"] == "recorded"


# --- BL-158 AP-1 (WO-1-C1a): --intent and --runner-mode ------------------------------

def test_the_intent_is_required_and_new_is_recorded(tmp_path, store, calls, capsys):
    args = ["--db", str(store), "qualify", "--subject", str(subject_file(tmp_path)),
            "--endpoint", "http://spark:8000/v1", "--scope", str(tmp_path / "scope")]
    with pytest.raises(SystemExit) as missing:
        cli.main(args)
    assert missing.value.code == cli.EXIT_USAGE and calls == []
    with pytest.raises(SystemExit):
        cli.main([*args, "--intent", "CREATE"])
    assert cli.main([*args, "--intent", "NEW", "--no-judge"]) == cli.EXIT_OK
    out = json.loads(capsys.readouterr().out)
    assert (out["assessment_intent"], out["runner_mode"]) == ("NEW", "NORMAL")
    assert (calls[0]["assessment_intent"], calls[0]["runner_mode"]) == ("NEW", runner.RunnerMode.NORMAL)
    assert db.read_run(store, out["run_identity"])["assessment_intent"] == "NEW"


@pytest.mark.parametrize("mode", [[], ["--runner-mode", "CALIBRATION"]])
def test_update_runs_since_method_revision_2_1(tmp_path, store, calls, capsys, mode):
    """WO-5-C1: UPDATE runs; WO-5-C2: a NORMAL UPDATE compares against --baseline (test_benchmark)."""
    if not mode:
        assert qualify(tmp_path, store, intent="UPDATE") == cli.EXIT_USAGE
        assert "UPDATE_NEEDS_BASELINE" in capsys.readouterr().err and calls == []
        return
    assert qualify(tmp_path, store, *mode, intent="UPDATE") == cli.EXIT_OK
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    assert (out["assessment_intent"], out["role_qualification"]) == ("UPDATE", "INCOMPLETE")
    assert calls[0]["assessment_intent"] == "UPDATE"
    if not mode:
        # the projection is announced before stage 1, beside the ceiling, marked ESTIMATE
        assert "ESTIMATE: projected expected wall" in captured.err and "update-pack-v1" in captured.err
    with sqlite3.connect(store) as conn:
        assert conn.execute("SELECT COUNT(*) FROM qualification_runs").fetchone()[0] == 1


def test_a_calibration_run_is_published_and_never_rulable(tmp_path, store, calls, capsys):
    """MUST 3: the existing INCOMPLETE / QUALIFYING_OUTCOME path refuses it; no
    second mechanism. Even a run whose every stage passed is not rulable."""
    assert qualify(tmp_path, store, "--runner-mode", "CALIBRATION") == cli.EXIT_OK
    out = json.loads(capsys.readouterr().out)
    assert (out["runner_mode"], out["role_qualification"], out["workload_suitability"], out["termination"]) == (
        "CALIBRATION", "INCOMPLETE", "PASS", {"reason": "CALIBRATION_COMPLETE", "stage": None})
    stored = db.read_run(store, out["run_identity"])
    with sqlite3.connect(store) as conn:
        payload = json.loads(conn.execute("SELECT payload_json FROM instrument_snapshots WHERE snapshot_id = ?",
                                          (stored["snapshot_id"],)).fetchone()[0])
    assert payload["run_conditions"]["runner_mode"] == "CALIBRATION"
    assert cli.main(["--db", str(store), "rule", "--run", out["run_identity"], "--by", "operator",
                     "--rationale", "calibration"]) == cli.EXIT_REFUSED
    assert "does not qualify" in capsys.readouterr().err
    with pytest.raises(db.AssessmentStoreError, match="does not qualify"):
        db.rule_on_run(store, out["run_identity"], ruled_by="operator", rationale="calibration",
                       ruled_on="2026-10-08T12:00:00+00:00", method_plan_identity=stored["method_plan_identity"])
    with sqlite3.connect(store) as conn:
        assert conn.execute("SELECT COUNT(*) FROM adoption_rulings").fetchone()[0] == 0


# --- WO-1-D2: userinfo and the oracle configuration are usage, before anything runs ---

@pytest.mark.parametrize("option,value", [
    ("--endpoint", "http://user:secret@spark:8000/v1"),
    ("--agent-url", "http://token@spark:8080"),
])
def test_a_url_with_userinfo_is_usage_and_persists_nothing(tmp_path, store, calls, capsys, option, value):
    args = ["--db", str(store), "qualify", "--subject", str(subject_file(tmp_path)),
            "--endpoint", "http://spark:8000/v1", "--scope", str(tmp_path / "scope"), "--intent", "NEW",
            "--workload", "vllm-qwen", "--agent-url", "http://spark:8080"]
    args[args.index(option) + 1] = value
    assert cli.main(args) == cli.EXIT_USAGE
    assert "must not contain userinfo" in capsys.readouterr().err
    assert calls == [] and not (tmp_path / "scope").exists()
    with sqlite3.connect(store) as conn:
        assert conn.execute("SELECT COUNT(*) FROM qualification_runs").fetchone()[0] == 0


@pytest.mark.parametrize("variable,value", [
    ("GEPETTO_ASSESSMENT_ORACLE_PYTHON", "relative/bin/python"),
    ("GEPETTO_ASSESSMENT_ORACLE_PYTHON", "C:\\venv\\python.exe"),
    ("GEPETTO_ASSESSMENT_ORACLE_DISTRO", "Ubuntu 24.04; rm"),
])
def test_an_invalid_oracle_configuration_is_usage_and_runs_nothing(tmp_path, store, calls, monkeypatch, capsys,
                                                                   variable, value):
    monkeypatch.setenv(variable, value)
    assert qualify(tmp_path, store) == cli.EXIT_USAGE
    assert variable in capsys.readouterr().err
    assert calls == [] and not (tmp_path / "scope").exists()


def test_qualify_resolves_the_oracle_once_and_passes_it_to_the_run(tmp_path, store, calls, monkeypatch):
    monkeypatch.setenv("GEPETTO_ASSESSMENT_ORACLE_PYTHON", "/opt/oracle/bin/python")
    monkeypatch.setenv("GEPETTO_ASSESSMENT_ORACLE_DISTRO", "Debian")
    assert qualify(tmp_path, store) == cli.EXIT_OK
    assert calls[0]["oracle"] == runner.OracleRuntime("/opt/oracle/bin/python", "Debian")


# --- BL-158 WO-2-C (L158-05): a judged run needs its Judge, or an explicit --no-judge -------

@pytest.mark.parametrize("extra", [(), ("--runner-mode", "CALIBRATION"),
                                   ("--runner-mode", "CALIBRATION", "--stages", "reasoning")])
def test_a_judged_run_without_a_judge_is_refused_before_anything_runs(tmp_path, store, calls, capsys, extra):
    assert qualify(tmp_path, store, *extra, no_judge=False) == cli.EXIT_USAGE
    error = capsys.readouterr().err
    assert cli.JUDGE_REQUIRED in error and "reasoning" in error
    assert calls == [] and not (tmp_path / "scope").exists()


@pytest.mark.parametrize("extra", [(), ("--runner-mode", "CALIBRATION", "--stages", "coding")])
def test_no_judge_runs_and_publishes_the_judged_stages_unjudged(tmp_path, store, calls, capsys, extra):
    assert qualify(tmp_path, store, *extra, "--no-judge", no_judge=False) == cli.EXIT_OK
    assert len(calls) == 1 and json.loads(capsys.readouterr().out)["outcome"] == "recorded"


def test_a_block_without_judged_stages_needs_neither(tmp_path, store, calls):
    assert qualify(tmp_path, store, "--runner-mode", "CALIBRATION", "--stages", "governance-v2,required-context",
                   no_judge=False) == cli.EXIT_OK
    assert len(calls) == 1


def test_a_pretest_only_block_needs_no_judge_and_is_recorded(tmp_path, store, calls, capsys):
    # BL-158 WO-3-B: the pretest phase's run on the frozen start set, as the operator types it.
    assert qualify(tmp_path, store, "--runner-mode", "CALIBRATION", "--stages", "pretest",
                   no_judge=False) == cli.EXIT_OK
    assert len(calls) == 1 and calls[0]["stages"] == ("pretest",)
    out = json.loads(capsys.readouterr().out)
    assert (out["outcome"], out["stages_selected"], out["role_qualification"]) == (
        "recorded", ["pretest"], "INCOMPLETE")


def test_no_judge_and_a_judge_exclude_each_other(tmp_path, store, calls, capsys):
    assert qualify(tmp_path, store, "--no-judge", "--judge", "agent-cli:claude-code",
                   "--judge-model", "claude-opus-5-5") == cli.EXIT_USAGE
    assert "--no-judge" in capsys.readouterr().err and calls == []


def test_the_judged_stages_are_the_rubric_bearing_ones():
    assert cli._judged_stages(None) == ["reasoning", "coding", "repository-maintenance"]
    assert cli._judged_stages(("pretest", "governance-v2", "required-context")) == []
    assert cli._judged_stages(("pretest", "tool_use", "repository-maintenance")) == ["repository-maintenance"]


# --- BL-158 WO-X-4: migrate on first use, the disposition at the end of qualify ---------------------

def test_a_store_behind_the_code_is_migrated_on_first_use(tmp_path, monkeypatch, capsys):
    from Gepetto.E3.assessment.tests.test_assessment_db import _migrations_up_to

    path = tmp_path / "behind" / "assessment.db"
    path.parent.mkdir()
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS_DIR", _migrations_up_to(tmp_path, 6))
        assert db.migrate(path) == [1, 2, 3, 4, 5, 6]
    assert db.status(path).state is db.StoreState.NEEDS_MIGRATION
    assert cli.main(["--db", str(path), "benchmark", "--list"]) == cli.EXIT_OK
    err = capsys.readouterr().err
    assert "schema 6 -> 7, applied migrations [7]" in err and db.status(path).ok
    assert list((path.parent / "snapshots").glob("*.pre_migration.snapshot.db"))
    assert cli.main(["--db", str(path), "benchmark", "--list"]) == cli.EXIT_OK      # up to date: silent
    assert capsys.readouterr().err == ""


def test_status_never_migrates(tmp_path, monkeypatch):
    from Gepetto.E3.assessment.tests.test_assessment_db import _migrations_up_to

    path = tmp_path / "assessment.db"
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS_DIR", _migrations_up_to(tmp_path, 6))
        db.migrate(path)
    assert cli.main(["--db", str(path), "status"]) == cli.EXIT_REFUSED
    assert db.status(path).state is db.StoreState.NEEDS_MIGRATION


def _disposition(store):
    return {run: (row["disposition"], row["decided_by"], row["rationale"])
            for run, row in db.read_dispositions(store).items()}


def test_qualify_sets_a_stated_disposition_through_the_store_function(tmp_path, store, calls, monkeypatch, capsys):
    monkeypatch.setenv("USERNAME", "mirko")
    assert qualify(tmp_path, store, "--disposition", "ADOPT", "--disposition-rationale", "WO-X-4") == cli.EXIT_OK
    out = capsys.readouterr()
    run = json.loads(out.out)["run_identity"]
    assert _disposition(store) == {run: ("ADOPT", "mirko", "WO-X-4")}
    assert json.loads(out.err.strip().splitlines()[-1]) == {"run_identity": run, "disposition": "ADOPT",
                                                            "outcome": "recorded"}


def test_a_scripted_disposition_without_rationale_is_usage_before_the_run(tmp_path, store, calls):
    assert qualify(tmp_path, store, "--disposition", "DEFER") == cli.EXIT_USAGE
    assert calls == [] and not (tmp_path / "scope").exists()
    assert qualify(tmp_path, store, "--disposition", "later", "--disposition-rationale", "x") == cli.EXIT_USAGE


def test_a_tty_is_asked_once_and_later_leaves_the_run_open(tmp_path, store, calls, monkeypatch, capsys):
    answers = iter(["later"])
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert qualify(tmp_path, store) == cli.EXIT_OK
    assert _disposition(store) == {} and '"disposition": "OPEN"' in capsys.readouterr().err


def test_a_tty_answer_sets_the_disposition_and_asks_the_rationale(tmp_path, store, calls, monkeypatch, capsys):
    prompts, answers = [], iter(["defer", "wait for EPOPTIS"])
    monkeypatch.setenv("USERNAME", "op")
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or next(answers))
    assert qualify(tmp_path, store) == cli.EXIT_OK
    run = json.loads(capsys.readouterr().out)["run_identity"]
    assert _disposition(store) == {run: ("DEFER", "op", "wait for EPOPTIS")}
    assert prompts == ["disposition? [ADOPT/DELETE/DEFER/later] ", "rationale (one line): "]


def test_no_prompt_never_asks(tmp_path, store, calls, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("asked"))
    assert qualify(tmp_path, store, "--no-prompt") == cli.EXIT_OK
    assert _disposition(store) == {}


def test_a_refused_disposition_warns_and_keeps_the_exit_code(tmp_path, store, calls, monkeypatch, capsys):
    answers = iter(["ADOPT", ""])                          # an empty rationale is refused by the store
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert qualify(tmp_path, store) == cli.EXIT_OK
    assert _disposition(store) == {} and "disposition not set" in capsys.readouterr().err


# --- BL-168 WO-4-B: an unready oracle refuses the run; nothing else asks -----------------

def _oracle_unreachable(monkeypatch):
    """The oracle refuses readiness: any command that asked would fail."""
    def refuse(runtime):
        raise runner.OracleNotReady(((runner.OracleCheck.SANDBOX_IMAGE_MISSING, "no image"),))

    monkeypatch.setattr(runner, "check_oracle_readiness", refuse)


def test_qualify_with_an_unready_oracle_fails_before_any_artifact(tmp_path, store, calls, monkeypatch, capsys):
    _oracle_unreachable(monkeypatch)
    assert qualify(tmp_path, store) == cli.EXIT_RUN_FAILED
    assert "run failed: OracleNotReady: ORACLE_NOT_READY: SANDBOX_IMAGE_MISSING: no image" in capsys.readouterr().err
    assert len(calls) == 1 and not (tmp_path / "scope").exists()
    with sqlite3.connect(store) as conn:
        assert conn.execute("SELECT COUNT(*) FROM qualification_runs").fetchone()[0] == 0


def test_an_unready_oracle_never_blocks_the_other_commands(tmp_path, store, calls, monkeypatch, capsys):
    assert qualify(tmp_path, store) == cli.EXIT_OK
    capsys.readouterr()
    run_id = (tmp_path / "scope" / ".method-v2-run").read_text(encoding="utf-8")
    _oracle_unreachable(monkeypatch)
    for argv in (["status"], ["migrate"], ["publish", "--scope", str(tmp_path / "scope")],
                 ["ledger", "--run", run_id], ["ledger", "--subject", subject().subject_identity]):
        assert cli.main(["--db", str(store), *argv]) == cli.EXIT_OK, argv
    # A CALIBRATION block without an oracle-judged item runs and publishes.
    assert qualify(tmp_path, store, "--runner-mode", "CALIBRATION", "--stages", "reasoning",
                   scope="block") == cli.EXIT_OK
    assert (tmp_path / "block").is_dir()
