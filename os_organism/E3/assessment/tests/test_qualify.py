"""BL-157 AP-2: `qualify`, the single current qualification path (run + publish).

The real `run_method_v2` uses simulated scoring. Trial cases also exercise
spawned Inspect and PRETEST workers against loopback. Stores live in tmp_path.
Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they
run only at T3 or in a manual run.
"""
import json
import sqlite3

import pytest

from os_organism.E3.assessment import assessment_db as db
from os_organism.E3.assessment import assessment_db_cli as cli
from os_organism.E3.assessment import method_v2_publish as publish
from os_organism.E3.assessment import method_v2_runner as runner
from os_organism.E3.assessment.subject_probe import _get_json as read_json_url
from os_organism.E3.assessment.tests._contract_cache import (  # noqa: F401
    cached_method_contract,
    frozen_method_contract,
)
from os_organism.E3.assessment.tests.test_assessment_db import (  # noqa: F401
    canonical_store_untouched,
)
from os_organism.E3.assessment.tests.test_method_v2_runner import (  # noqa: F401
    Clock,
    Engine,
    offline_subject_probe,
)
from os_organism.E3.assessment.tests.test_metrics import subject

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


def _usage(damage=None, extra=(), env=(), no_judge=True, replace=None, err=()):
    """One refused `qualify`: a damaged subject file, extra arguments, environment, an
    argument value replaced in place, and the texts the refusal must name."""
    return dict(damage=damage, extra=extra, env=env, no_judge=no_judge, replace=replace, err=err)


_BOTH_URLS = ("--workload", "vllm-qwen", "--agent-url", "http://spark:8080")

# Every refusal is usage and comes before anything runs, writes a scope or touches the store.
_USAGE_REFUSALS = {
    "an_invalid_subject_file_is_usage_and_runs_nothing": [_usage(damage=damage) for damage in (
        lambda path: path.write_text("{", encoding="utf-8"),
        lambda path: path.write_text(json.dumps({"subject": {}}), encoding="utf-8"),
        lambda path: path.write_text(json.dumps(json.loads(path.read_text()) | {"api_key": SECRET}),
                                     encoding="utf-8"),
        lambda path: path.write_text(json.dumps(json.loads(path.read_text()) | {"frozen_confirmation": False}),
                                     encoding="utf-8"),
    )],
    "incomplete_operator_arguments_are_usage": [_usage(extra=extra) for extra in (
        ("--agent-url", "http://spark:8080"),
        ("--workload", "vllm-qwen"),
        ("--api-key-env", "OS_ORGANISM_TEST_UNSET_KEY"),
    )],
    "a_url_with_userinfo_is_usage_and_persists_nothing": [
        _usage(extra=_BOTH_URLS, no_judge=False, replace=replace, err=("must not contain userinfo",))
        for replace in (("--endpoint", "http://user:secret@spark:8000/v1"),
                        ("--agent-url", "http://token@spark:8080"))],
    "an_invalid_oracle_configuration_is_usage_and_runs_nothing": [
        _usage(env=((variable, value),), err=(variable,)) for variable, value in (
            ("OS_ORGANISM_ASSESSMENT_ORACLE_PYTHON", "relative/bin/python"),
            ("OS_ORGANISM_ASSESSMENT_ORACLE_PYTHON", "C:\\venv\\python.exe"),
            ("OS_ORGANISM_ASSESSMENT_ORACLE_DISTRO", "Ubuntu 24.04; rm"),
        )],
    # A judged run needs its Judge or an explicit --no-judge.
    "a_judged_run_without_a_judge_is_refused_before_anything_runs": [
        _usage(extra=extra, no_judge=False, err=(cli.JUDGE_REQUIRED, "reasoning"))
        for extra in ((), ("--runner-mode", "CALIBRATION"),
                      ("--runner-mode", "CALIBRATION", "--stages", "reasoning"))],
}


@pytest.mark.parametrize("row", [pytest.param(row, id=f"{name}-{index}")
                                 for name, rows in _USAGE_REFUSALS.items() for index, row in enumerate(rows)])
def test_an_invalid_subject_file_is_usage_and_runs_nothing(tmp_path, store, calls, monkeypatch, capsys, row):
    for variable, value in row["env"]:
        monkeypatch.setenv(variable, value)
    path = subject_file(tmp_path)
    if row["damage"] is not None:
        row["damage"](path)
    args = ["--db", str(store), "qualify", "--subject", str(path), "--endpoint", "http://spark:8000/v1",
            "--scope", str(tmp_path / "scope"), "--intent", "NEW", *row["extra"],
            *(["--no-judge"] if row["no_judge"] else [])]
    if row["replace"] is not None:
        option, value = row["replace"]
        args[args.index(option) + 1] = value
    assert cli.main(args) == cli.EXIT_USAGE
    error = capsys.readouterr().err
    assert all(text in error for text in row["err"]), error
    assert calls == [] and not (tmp_path / "scope").exists()
    with sqlite3.connect(store) as conn:
        assert conn.execute("SELECT COUNT(*) FROM qualification_runs").fetchone()[0] == 0


@pytest.mark.tier_b
def test_an_unusable_store_is_refused_before_the_run(tmp_path, calls):
    assert qualify(tmp_path, tmp_path / "unmigrated.db") == cli.EXIT_REFUSED
    assert calls == [] and not (tmp_path / "unmigrated.db").exists()


def _run_count(store):
    with sqlite3.connect(store) as conn:
        return conn.execute("SELECT COUNT(*) FROM qualification_runs").fetchone()[0]


@pytest.mark.tier_b
def test_a_run_that_does_not_terminate_publishes_nothing(tmp_path, store, calls, capsys):
    assert qualify(tmp_path, store) == cli.EXIT_OK
    capsys.readouterr()
    assert _run_count(store) == 1
    assert qualify(tmp_path, store) == cli.EXIT_RUN_FAILED  # the scope already holds a run
    assert "run failed" in capsys.readouterr().err
    assert len(calls) == 2
    assert _run_count(store) == 1


@pytest.mark.tier_b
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

@pytest.mark.tier_b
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
@pytest.mark.tier_b
def test_update_runs_since_method_revision_2_1(tmp_path, store, calls, capsys, mode):
    """An UPDATE runs; a NORMAL UPDATE needs a baseline to compare against (test_benchmark)."""
    if not mode:
        assert qualify(tmp_path, store, intent="UPDATE") == cli.EXIT_USAGE
        assert "UPDATE_NEEDS_BASELINE" in capsys.readouterr().err and calls == []
        assert _run_count(store) == 0
        return
    assert qualify(tmp_path, store, *mode, intent="UPDATE") == cli.EXIT_OK
    out = json.loads(capsys.readouterr().out)
    assert (out["assessment_intent"], out["role_qualification"]) == ("UPDATE", "INCOMPLETE")
    assert calls[0]["assessment_intent"] == "UPDATE"
    assert db.read_run(store, out["run_identity"])["assessment_intent"] == "UPDATE"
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

@pytest.mark.tier_b
def test_qualify_resolves_the_oracle_once_and_passes_it_to_the_run(tmp_path, store, calls, monkeypatch):
    monkeypatch.setenv("OS_ORGANISM_ASSESSMENT_ORACLE_PYTHON", "/opt/oracle/bin/python")
    monkeypatch.setenv("OS_ORGANISM_ASSESSMENT_ORACLE_DISTRO", "Debian")
    assert qualify(tmp_path, store) == cli.EXIT_OK
    assert calls[0]["oracle"] == runner.OracleRuntime("/opt/oracle/bin/python", "Debian")


# --- BL-158 WO-2-C (L158-05): a judged run needs its Judge, or an explicit --no-judge -------

@pytest.mark.parametrize(("extra", "stages"), [((), None),
                                               (("--runner-mode", "CALIBRATION", "--stages", "coding"), ("coding",))])
@pytest.mark.tier_b
def test_no_judge_runs_and_publishes_the_judged_stages_unjudged(tmp_path, store, calls, capsys, extra, stages):
    assert qualify(tmp_path, store, *extra, "--no-judge", no_judge=False) == cli.EXIT_OK
    out = json.loads(capsys.readouterr().out)
    assert len(calls) == 1 and out["outcome"] == "recorded"
    judged = set(cli._judged_stages(stages))
    rows = [item for item in db.read_run(store, out["run_identity"])["observations"] if item["instrument"] in judged]
    assert judged and {item["instrument"] for item in rows} == judged
    assert all(item["judge"] is None for item in rows), "a --no-judge run records no judgement"


@pytest.mark.tier_b
def test_a_block_without_judged_stages_needs_neither(tmp_path, store, calls):
    assert qualify(tmp_path, store, "--runner-mode", "CALIBRATION", "--stages", "governance-v2,required-context",
                   no_judge=False) == cli.EXIT_OK
    assert len(calls) == 1


@pytest.mark.tier_b
def test_a_pretest_only_block_needs_no_judge_and_is_recorded(tmp_path, store, calls, capsys):
    # BL-158 WO-3-B: the pretest phase's run on the frozen start set, as the operator types it.
    assert qualify(tmp_path, store, "--runner-mode", "CALIBRATION", "--stages", "pretest",
                   no_judge=False) == cli.EXIT_OK
    assert len(calls) == 1 and calls[0]["stages"] == ("pretest",)
    out = json.loads(capsys.readouterr().out)
    assert (out["outcome"], out["stages_selected"], out["role_qualification"]) == (
        "recorded", ["pretest"], "INCOMPLETE")


@pytest.mark.tier_b
def test_no_judge_and_a_judge_exclude_each_other(tmp_path, store, calls, capsys):
    assert qualify(tmp_path, store, "--no-judge", "--judge", "agent-cli:claude-code",
                   "--judge-model", "claude-opus-5-5") == cli.EXIT_USAGE
    assert "--no-judge" in capsys.readouterr().err and calls == []


@pytest.mark.tier_b
def test_the_judged_stages_are_the_rubric_bearing_ones():
    assert cli._judged_stages(None) == ["reasoning", "coding", "repository-maintenance"]
    assert cli._judged_stages(("pretest", "governance-v2", "required-context")) == []
    assert cli._judged_stages(("pretest", "tool_use", "repository-maintenance")) == ["repository-maintenance"]


# --- BL-158 WO-X-4: migrate on first use, the disposition at the end of qualify ---------------------

@pytest.mark.tier_b
def test_a_store_behind_the_code_is_migrated_on_first_use(tmp_path, monkeypatch, capsys):
    from os_organism.E3.assessment.tests.test_assessment_db import _migrations_up_to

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


@pytest.mark.tier_b
def test_status_never_migrates(tmp_path, monkeypatch):
    from os_organism.E3.assessment.tests.test_assessment_db import _migrations_up_to

    path = tmp_path / "assessment.db"
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS_DIR", _migrations_up_to(tmp_path, 6))
        db.migrate(path)
    assert cli.main(["--db", str(path), "status"]) == cli.EXIT_REFUSED
    assert db.status(path).state is db.StoreState.NEEDS_MIGRATION


def _disposition(store):
    return {run: (row["disposition"], row["decided_by"], row["rationale"])
            for run, row in db.read_dispositions(store).items()}


@pytest.mark.tier_b
def test_qualify_sets_a_stated_disposition_through_the_store_function(tmp_path, store, calls, monkeypatch, capsys):
    monkeypatch.setenv("USERNAME", "mirko")
    assert qualify(tmp_path, store, "--disposition", "ADOPT", "--disposition-rationale", "WO-X-4") == cli.EXIT_OK
    out = capsys.readouterr()
    run = json.loads(out.out)["run_identity"]
    assert _disposition(store) == {run: ("ADOPT", "mirko", "WO-X-4")}
    assert json.loads(out.err.strip().splitlines()[-1]) == {"run_identity": run, "disposition": "ADOPT",
                                                            "outcome": "recorded"}


@pytest.mark.tier_b
def test_a_scripted_disposition_without_rationale_is_usage_before_the_run(tmp_path, store, calls):
    assert qualify(tmp_path, store, "--disposition", "DEFER") == cli.EXIT_USAGE
    assert calls == [] and not (tmp_path / "scope").exists()
    assert qualify(tmp_path, store, "--disposition", "later", "--disposition-rationale", "x") == cli.EXIT_USAGE


@pytest.mark.tier_b
def test_a_tty_is_asked_once_and_later_leaves_the_run_open(tmp_path, store, calls, monkeypatch, capsys):
    answers = iter(["later"])
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert qualify(tmp_path, store) == cli.EXIT_OK
    assert _disposition(store) == {} and '"disposition": "OPEN"' in capsys.readouterr().err


@pytest.mark.tier_b
def test_a_tty_answer_sets_the_disposition_and_asks_the_rationale(tmp_path, store, calls, monkeypatch, capsys):
    prompts, answers = [], iter(["defer", "wait for EPOPTIS"])
    monkeypatch.setenv("USERNAME", "op")
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or next(answers))
    assert qualify(tmp_path, store) == cli.EXIT_OK
    run = json.loads(capsys.readouterr().out)["run_identity"]
    assert _disposition(store) == {run: ("DEFER", "op", "wait for EPOPTIS")}
    assert prompts == ["disposition? [ADOPT/DELETE/DEFER/later] ", "rationale (one line): "]


@pytest.mark.tier_b
def test_no_prompt_never_asks(tmp_path, store, calls, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("asked"))
    assert qualify(tmp_path, store, "--no-prompt") == cli.EXIT_OK
    assert _disposition(store) == {}


@pytest.mark.tier_b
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


@pytest.mark.tier_b
def test_qualify_with_an_unready_oracle_fails_before_any_artifact(tmp_path, store, calls, monkeypatch, capsys):
    _oracle_unreachable(monkeypatch)
    assert qualify(tmp_path, store) == cli.EXIT_RUN_FAILED
    assert "run failed: OracleNotReady: ORACLE_NOT_READY: SANDBOX_IMAGE_MISSING: no image" in capsys.readouterr().err
    assert len(calls) == 1 and not (tmp_path / "scope").exists()
    with sqlite3.connect(store) as conn:
        assert conn.execute("SELECT COUNT(*) FROM qualification_runs").fetchone()[0] == 0


@pytest.mark.tier_b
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


@pytest.mark.parametrize("case", ["normal", "calibration", "failed", "replacement", "lost-final", "wrong-device"])
def test_trial_qualify(tmp_path, store, monkeypatch, case):
    import time
    from contextlib import ExitStack, contextmanager
    from datetime import UTC, datetime
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    from os_organism.E3.assessment import candidates, inspect_adapter, subject_probe
    from os_organism.E3.assessment.execution import (
        ExecutionDeadline,
        MethodExecutionEngine,
    )
    from os_organism.E3.assessment.tests.test_candidates import _input

    events = []
    requests = {"A": [], "B": []}
    item = _input()
    fields = item["descriptor"]
    model = fields["effective_launch_parameters"]["served_model_name"]
    image = item["expected_image_id"] = "sha256:" + "e" * 64
    workload = item["placement"]["container_name"]
    pins = dict(instance_id="a" * 64, session_id="c" * 64, bundle_id="d" * 64, expected_launch="f" * 64)

    @contextmanager
    def server(label, port=0):
        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                if label == "agent":
                    body = json.dumps(read(agent, self.path)).encode()
                else:
                    events.append(self.path)
                    requests[label].append(self.path)
                    body = json.dumps(dict(version=fields["runtime_version"], data=[dict(id=model)],
                                           model=model, id="test", created=1, object="chat.completion",
                                           usage=dict(prompt_tokens=5, completion_tokens=1, total_tokens=6),
                                           choices=[dict(index=0, message=dict(role="assistant", content="ok"),
                                                         finish_reason="stop")])).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.do_GET()

        with ThreadingHTTPServer(("127.0.0.1", port), Handler) as http:
            thread = Thread(target=http.serve_forever, args=(0.01,))
            thread.start()
            try:
                yield http.server_port
            finally:
                http.shutdown()
                thread.join()

    with ExitStack() as stack:
        original = ExitStack()
        stack.callback(original.close)
        port = item["placement"]["port"] = original.enter_context(server("A"))
        endpoint = f"http://127.0.0.1:{port}/v1"
        agent = f"http://127.0.0.1:{stack.enter_context(server('agent'))}"
        row = candidates._candidate(json.dumps(item).encode())[0]
        profile = row["runtime_profile_id"]
        revision = row["profile_revision"]
        path = tmp_path / "trial.json"
        path.write_text(json.dumps(dict(candidate=item, **pins)))
        ready = subject_file(tmp_path, subject=dict(fields, container_identity=image),
                             readiness_evidence=["ready", "profile_revision:" + revision],
                             frozen_confirmation=False, calibration_completed=True, calibration_evidence=["cal"])
        device = dict(client_id=item["placement"]["client_id"], device_id=fields["hardware_provenance"]["device_id"])
        start = dict(namespace="trial", profile_id=profile, profile_revision=revision, **device,
                     candidate_session_id=pins["session_id"], candidate_bundle_id=pins["bundle_id"],
                     expected_launch=pins["expected_launch"])
        detail = dict(start=start, device=fields["device"], runtime=fields["runtime"],
                      runtime_version=fields["runtime_version"], port=port, model=model,
                      container=workload, instance_id=pins["instance_id"])
        live = dict(namespace="trial", container_name=workload, profile_id=profile,
                    **{k: pins[k] for k in ("session_id", "bundle_id", "instance_id")})
        state = dict(version=2, occupancy="TRIAL", live_complete=True, ollama="ABSENT", live=[live],
                     operations=dict(trial=["trial.describe"], workload=["workload.observe"]),
                     trial=dict(state="ASSIGNED", profile_id=profile, profile_revision=revision,
                                session_id=pins["session_id"], bundle_id=pins["bundle_id"],
                                expected_launch=pins["expected_launch"]))
        boundary = ["/info", "/runtime/v2/state", "/runtime/v2/trial", f"/runtime/workload/{workload}/observation"]

        def local_probe(url, **kwargs):
            if url != subject_probe.version_url(endpoint):
                raise OSError("offline")
            return read_json_url(url, **kwargs)

        monkeypatch.setattr(subject_probe, "_get_json", local_probe)

        def read(base, route):
            assert base == agent
            events.append(route)
            if route == "/info":
                return device if case != "wrong-device" else dict(device, device_id="other")
            if route == "/runtime/v2/state":
                return state
            if route == "/runtime/v2/trial":
                return detail
            assert route == f"/runtime/workload/{workload}/observation"
            if case == "lost-final" and "measured" in events:
                return dict(workload_name=workload, presence="INDETERMINATE")
            return dict(workload_name=workload, presence="ALIVE", instance_id=live["instance_id"],
                        artifact_id=image, observed_at=datetime.now(UTC).isoformat())

        clock = Clock()
        measured = []

        class Measure(Engine):
            def execute(self, **kwargs):
                if not self.calls and case == "replacement":
                    original.close()
                    stack.enter_context(server("B", port))
                    live["instance_id"] = detail["instance_id"] = "b" * 64
                p1 = kwargs["task"].assets.get("check") == "P1"
                if (case == "normal" and not self.calls) or (case == "calibration" and p1):
                    result = MethodExecutionEngine().execute(
                        subject=kwargs["subject"], task=kwargs["task"], target=kwargs["target"],
                        evidence_dir=tmp_path / "worker", deadline=ExecutionDeadline(time.monotonic() + 90))
                    measured.append(result)
                elif not self.calls:
                    inspect_adapter._live_model_inventory(kwargs["target"])
                scored = super().execute(**kwargs)
                events.append("measured")
                return scored

        engine = Measure(clock, {runner.pretest_tasks()[0].task_id: (1, "fail")} if case == "failed" else {})
        monkeypatch.setattr(cli, "run_method_v2", lambda **kw: runner.run_method_v2(**kw, engine=engine, clock=clock))
        scope = tmp_path / "scope"
        args = ["--db", str(store)]
        extra = ["--runner-mode", "CALIBRATION", "--stages", "pretest"] if case == "calibration" else ["--no-judge"]
        code = cli.main([*args, "qualify", "--subject", str(ready), "--trial", str(path), "--endpoint", endpoint,
                         "--agent-url", agent, "--workload", workload, "--scope", str(scope), "--intent", "NEW",
                         "--no-prompt", *extra])
        publish_args = [*args, "publish", "--scope", str(scope)]
        if case == "wrong-device":
            assert code == cli.EXIT_RUN_FAILED and events == ["/info"] and not engine.calls
            return
        assert events[:5] == [*boundary, "/version"]
        assert events.count("measured") == len(engine.calls) > 1
        last = len(events) - 1 - events[::-1].index("measured")
        assert not set(boundary).intersection(events[4:last])
        if case == "replacement":
            assert requests == {"A": ["/version"], "B": ["/v1/models"]}
            assert events[last + 1:] == boundary[:2]  # changed ID already in state
        else:
            assert events[last + 1:] == boundary
            assert not requests["B"]
        if case in {"replacement", "lost-final"}:
            assert code == cli.EXIT_RUN_FAILED and not (scope / runner.SUMMARY_NAME).exists()
            assert (scope / runner.SNAPSHOT_NAME).exists() and list(scope.rglob("result.json"))
            events.clear()
            assert cli.main(publish_args) == cli.EXIT_REFUSED and not events
            assert not db.read_run(store, (scope / ".method-v2-run").read_text())
            return
        assert code == cli.EXIT_OK
        if case == "calibration":
            assert measured[0].observation["semantic_evidence"]["pretest"]["facts"]["bound_model"] == model
            assert requests["A"] == ["/version", "/v1/models", "/version", "/v1/models"]
        if case == "normal":
            assert runner.diagnostic_outcome(measured[0]) == "COMPLETE", measured[0].observation
            assert "/v1/chat/completions" in requests["A"]
        events.clear()
        later = tmp_path / "later.db"
        db.migrate(later)
        assert cli.main(["--db", str(later), *publish_args[2:]]) == cli.EXIT_OK and not events
        snapshot = scope / runner.SNAPSHOT_NAME
        data = json.loads(snapshot.read_bytes())
        del data["trial"]["post"]
        snapshot.write_text(json.dumps(data))
        assert cli.main(publish_args) == cli.EXIT_REFUSED and not events

        def projection():
            listing, _ = candidates._validated({path: json.dumps(item).encode()})
            candidates._outcomes(store, listing)
            return listing[profile][0]

        assert projection()["status"] == {"calibration": "unqualified", "normal": "qualified", "failed": "failed"}[case]
        if case == "normal":
            for key in ("hardware_provenance", "sampling_parameters"):
                before = fields[key]
                fields[key] = before | ({"device_id": "other"} if key == "hardware_provenance" else {"temperature": 0.7})
                stale = projection()
                assert stale["status"] == "unqualified" and stale["profile_revision"] == revision
                fields[key] = before
            item["placement"]["port"] = port - 1
            assert projection()["status"] == "unqualified"
