"""BL-158 AP-1 WO-1-E1: the Judge seam (D11), its identity, providers, fence and judge_json.

Replay only: recorded stdout/stderr/exit drive the agent CLIs through a fake
`run`, and a loopback HTTP server answers the endpoint provider with canned
bodies. No CLI is started and no model is called.

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""
import hashlib
import itertools
import json
import socket
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from os_organism.E3.assessment.assessment_db import Observation
from os_organism.E3.assessment.contracts import ContractError
from os_organism.E3.assessment.instruments.judge import (
    agent_cli,
    endpoint,
    fence,
    sanity,
)
from os_organism.E3.assessment.instruments.judge.identity import (
    UNSPECIFIED,
    JudgeSubject,
    judgement_ref,
)
from os_organism.E3.assessment.instruments.judge.outcome import (
    JUDGE_OUTPUT_INVALID,
    JUDGE_RUBRIC_INVALID,
    JUDGE_UNAVAILABLE,
    AssessedSubject,
    JudgeError,
    JudgeEvidence,
    JudgeFault,
    JudgeResponse,
    SelfJudgingRefused,
)
from os_organism.E3.assessment.instruments.judge.record import (
    JUDGE_JSON_KEYS,
    judge_json,
    validate_judge_json,
)
from os_organism.E3.assessment.instruments.judge.rubric import (
    load_rubric,
    parse_rubric,
)
from os_organism.E3.assessment.instruments.judge.selection import parse_judge_spec

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "judge"
RUBRIC = load_rubric("claim_supported", "v1")
EVIDENCE = (JudgeEvidence("claim", "The repair run exits 0."), JudgeEvidence("log", "exit code: 0"))
ASSESSED = AssessedSubject(("qwen3-coder-30b",), "http://127.0.0.1:8000/v1")
#: Measured 2026-10-08 for `_subject()`; any identity-payload change moves it.
PINNED_IDENTITY = "sha256:4a678b72b3dc93838877e4560a3bc37b7d1941a7e2443ef27ae4f9777d7b55d3"


def _subject(**changes):
    fields = dict(provider_class="AGENT_CLI", provider="claude-code/2.1.292", model="claude-opus-5-5",
                  revision=UNSPECIFIED, rubric_digest="sha256:" + "a" * 64,
                  sampling={"temperature": UNSPECIFIED}, judgement_ref="judge-prompt-v1:claim_supported/v1")
    return JudgeSubject(**(fields | changes))


class Replay:
    """The fake `subprocess.run`: one recorded case, every call's fence observed."""

    def __init__(self, case, *, timeout=False, missing=False):
        self.case = case if isinstance(case, dict) or case is None else json.loads(
            (FIXTURES / f"{case}.json").read_text(encoding="utf-8"))
        self.timeout = timeout
        self.missing = missing
        self.calls = []

    def __call__(self, argv, *, cwd, input, capture_output, timeout, check, env):
        workdir = Path(cwd)
        self.calls.append({
            "argv": argv, "cwd": workdir, "stdin": input, "capture_output": capture_output, "env": env,
            "files": sorted(p.relative_to(workdir).as_posix() for p in workdir.rglob("*") if p.is_file()),
        })
        if self.missing:
            raise FileNotFoundError(argv[0])
        version = "--version" in argv
        if self.timeout and not version:
            raise subprocess.TimeoutExpired(argv, timeout, output=b"partial")
        record = self.case["version" if version else "judge"]
        return subprocess.CompletedProcess(argv, record["returncode"], record["stdout"].encode("utf-8"),
                                           record["stderr"].encode("utf-8"))


def claude(case, **options):
    run = Replay(case, **options)
    return agent_cli.ClaudeCodeProvider("opus", assessed=ASSESSED, executable="claude", run=run), run


def codex(case, **options):
    run = Replay(case, **options)
    return agent_cli.CodexProvider("gpt-5.5-codex", assessed=ASSESSED, executable="codex", run=run), run


class SanityReplay:
    """Plays one recorded `judge-sanity` call sequence back in order (version, judge, ...)."""

    def __init__(self, recorded):
        self.calls = list(recorded)
        self.envs = []

    def __call__(self, argv, *, cwd, input, capture_output, timeout, check, env):
        self.envs.append(env)
        call = self.calls.pop(0)
        assert (call["kind"] == "version") == ("--version" in argv)
        return subprocess.CompletedProcess(argv, call["returncode"], call["stdout"].encode("utf-8"),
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


# --- identity -------------------------------------------------------------------------

@pytest.mark.tier_b
def test_the_judge_identity_is_deterministic_and_pinned():
    assert _subject().judge_identity == _subject().judge_identity
    assert _subject().judge_identity.startswith("sha256:")
    measured = _subject().judge_identity
    assert measured == PINNED_IDENTITY


@pytest.mark.tier_b
@pytest.mark.parametrize("change", [
    {"provider_class": "LOCAL_ENDPOINT"}, {"provider": "claude-code/2.1.293"}, {"model": "claude-sonnet-5-5"},
    {"revision": "r2"}, {"rubric_digest": "sha256:" + "b" * 64}, {"sampling": {"temperature": 0}},
    {"judgement_ref": "judge-prompt-v1:claim_supported/v2"},
])
def test_every_identity_field_moves_the_identity(change):
    assert _subject(**change).judge_identity != _subject().judge_identity


@pytest.mark.tier_b
def test_the_identity_round_trips_losslessly_and_refuses_tampering():
    subject = _subject()
    assert JudgeSubject.from_dict(subject.to_dict()) == subject
    with pytest.raises(ContractError, match="recompute"):
        JudgeSubject.from_dict(subject.to_dict() | {"model": "claude-sonnet-5-5"})
    with pytest.raises(ContractError):
        JudgeSubject.from_dict({k: v for k, v in subject.to_dict().items() if k != "revision"})


@pytest.mark.tier_b
@pytest.mark.parametrize("change", [
    {"provider_class": "SUBSCRIPTION"}, {"provider": "claude-code"}, {"model": " "},
    {"rubric_digest": "abc"}, {"sampling": {}},
])
def test_an_incomplete_identity_is_refused(change):
    with pytest.raises(ContractError):
        _subject(**change)


# --- rubrics --------------------------------------------------------------------------

GOOD =b"---\nrubric: r\nversion: v1\nverdicts: [PASS, FAIL]\n---\nJudge it.\n"


@pytest.mark.tier_b
@pytest.mark.parametrize("content, defect", [
    (b"Judge it.\n", "FRONT_MATTER_MISSING"),
    (GOOD.replace(b"\n", b"\r\n"), "RUBRIC_NOT_LF"),
    (b"---\nrubric: r\nversion: v1\nverdicts: [PASS, FAIL]\nJudge it.\n", "FRONT_MATTER_UNTERMINATED"),
    (b"---\nrubric: [\n---\nJudge it.\n", "FRONT_MATTER_NOT_YAML"),
    (GOOD.replace(b"rubric: r", b"rubric: other"), "FRONT_MATTER_REF_MISMATCH"),
    (GOOD.replace(b"[PASS, FAIL]", b"[PASS]"), "VERDICT_SET_INVALID"),
    (GOOD.replace(b"[PASS, FAIL]", b"[PASS, PASS]"), "VERDICT_SET_INVALID"),
    (GOOD.replace(b"[PASS, FAIL]", b"[pass, fail]"), "VERDICT_SET_INVALID"),
    (GOOD.replace(b"version: v1\n", b"version: v1\nthreshold: 3\n"), "FRONT_MATTER_KEYS"),
    (GOOD.replace(b"Judge it.\n", b"\n"), "BODY_EMPTY"),
    (b"\xff\xfe", "RUBRIC_NOT_UTF8"),
])
def test_a_defective_rubric_carries_its_defect(content, defect):
    rubric = parse_rubric("r", "v1", content)
    assert rubric.defect == defect
    assert rubric.digest == "sha256:" + hashlib.sha256(content).hexdigest()


@pytest.mark.tier_b
def test_a_missing_or_traversing_rubric_is_a_defect(tmp_path):
    assert parse_rubric("r", "v1", GOOD).defect is None
    assert load_rubric("absent", "v1", tmp_path).defect == "RUBRIC_FILE_MISSING"
    assert load_rubric("../claim_supported", "v1").defect == "RUBRIC_REF_INVALID"
    assert load_rubric("claim_supported", "1").defect == "RUBRIC_REF_INVALID"


# --- Claude Code (reference judge) ----------------------------------------------------

def test_claude_code_judges_through_the_fence(tmp_path, monkeypatch):
    provider, run = claude("claude_supported")
    outcome = provider.judge(RUBRIC, EVIDENCE)
    assert isinstance(outcome, JudgeResponse)
    assert (outcome.verdict, outcome.confidence, outcome.evidence_refs) == ("SUPPORTED", 0.9, ("claim", "log"))
    stdout = json.loads((FIXTURES / "claude_supported.json").read_text(encoding="utf-8"))["judge"]["stdout"]
    assert outcome.raw == stdout.encode("utf-8")
    assert outcome.raw_ref == "sha256:" + hashlib.sha256(stdout.encode("utf-8")).hexdigest()
    assert outcome.subject == JudgeSubject(
        "AGENT_CLI", "claude-code/2.1.292", "claude-opus-5-5", UNSPECIFIED, RUBRIC.digest,
        {"temperature": UNSPECIFIED}, judgement_ref("claim_supported", "v1"))

    version_call, judge_call = run.calls
    assert version_call["argv"] == ["claude", "--version"]
    argv = judge_call["argv"]
    assert argv[:7] == ["claude", "-p", "--output-format", "json", "--model", "opus", "--json-schema"]
    assert json.loads(argv[7])["properties"]["verdict"]["enum"] == list(RUBRIC.verdicts)
    assert argv[8:] == list(agent_cli.CLAUDE_FENCE_FLAGS)
    assert argv[argv.index("--tools") + 1] == ""
    assert json.loads(argv[argv.index("--mcp-config") + 1]) == {"mcpServers": {}}
    assert {"--strict-mcp-config", "--safe-mode", "--no-session-persistence"} <= set(argv)
    assert not {"--dangerously-skip-permissions", "--bare", "--add-dir", "--allowedTools"} & set(argv)
    for call in run.calls:
        workdir = call["cwd"]
        assert call["capture_output"] is True
        assert workdir.is_relative_to(Path(tempfile.gettempdir()).resolve())
        assert not workdir.is_relative_to(fence.REPOSITORY_ROOT)
        assert call["files"] == ["evidence/000.txt", "evidence/001.txt", "rubric.md"]
        assert not workdir.exists()
    prompt = judge_call["stdin"].decode("utf-8")
    assert RUBRIC.body.strip() in prompt and "exit code: 0" in prompt

    # The recorded live sanity calls are the response fixture of the same contract: they
    # parse to full agreement, write exactly one record and reach the CLI fenced.
    monkeypatch.setattr(agent_cli.shutil, "which", lambda name: name)
    path, record, replay = sanity_run(tmp_path, parse_judge_spec("agent-cli:claude-code", "claude-opus-5-5"),
                                      live("claude_code")["calls"])
    assert record["status"] == "AGREES" and record["agreement"] == {"matched": 6, "total": 6, "expected": 6}
    assert record["identity"]["provider"] == "claude-code/2.1.292"
    assert record["identity"]["model"] == "claude-opus-5-5"
    assert record["faults"] == [] and set(record["timings"]) == {"total_wall_ms", "per_case_wall_ms"}
    assert all(verdict == expected for expected, verdict, _ in table(record).values())
    assert json.loads(path.read_text(encoding="utf-8")) == record
    assert path.parent == tmp_path / "out" and sorted(p.name for p in path.parent.iterdir()) == [path.name]
    assert not any(name.startswith("CLAUDE_CODE_") or name == "CLAUDECODE" for env in replay.envs for name in env)


@pytest.mark.tier_b
def test_claude_code_reads_the_result_text_when_no_structured_output():
    outcome = claude("claude_result_text_only")[0].judge(RUBRIC, EVIDENCE)
    assert isinstance(outcome, JudgeResponse) and outcome.verdict == "SUPPORTED"


@pytest.mark.tier_b
@pytest.mark.parametrize("case, code, detail", [
    ("claude_not_json", JUDGE_OUTPUT_INVALID, "NOT_JSON_RESULT"),
    ("claude_verdict_outside_set", JUDGE_OUTPUT_INVALID, "VERDICT_OUTSIDE_SET"),
    ("claude_unknown_evidence_ref", JUDGE_OUTPUT_INVALID, "EVIDENCE_REFS"),
    ("claude_stderr_only_verdict", JUDGE_OUTPUT_INVALID, "NOT_JSON_RESULT"),
    ("claude_model_ambiguous", JUDGE_OUTPUT_INVALID, "MODEL_NOT_EXPOSED"),
    ("claude_exit_nonzero", JUDGE_UNAVAILABLE, "EXIT_1"),
    ("claude_is_error", JUDGE_UNAVAILABLE, "CLI_ERROR_RESULT"),
    ("claude_version_missing", JUDGE_UNAVAILABLE, "VERSION_UNAVAILABLE"),
])
def test_claude_code_faults_are_typed_and_never_the_subjects(case, code, detail):
    outcome = claude(case)[0].judge(RUBRIC, EVIDENCE)
    assert isinstance(outcome, JudgeFault)
    assert (outcome.code, outcome.detail) == (code, detail)
    assert outcome.attribution == {"JUDGE_OUTPUT_INVALID": "GEPETTO", "JUDGE_UNAVAILABLE": "INDETERMINATE"}[code]
    assert (outcome.raw_ref is None) == (outcome.raw == b"")  # null when nothing was produced
    assert "Invalid API key" not in json.dumps(judge_json(outcome))


@pytest.mark.tier_b
def test_a_timeout_is_unavailable_and_the_workdir_is_removed():
    provider, run = claude("claude_supported", timeout=True)
    outcome = provider.judge(RUBRIC, EVIDENCE)
    assert (outcome.code, outcome.detail, outcome.attribution) == (JUDGE_UNAVAILABLE, "TIMEOUT", "INDETERMINATE")
    assert outcome.subject.provider == "claude-code/2.1.292"
    assert not run.calls[-1]["cwd"].exists()


@pytest.mark.tier_b
def test_a_missing_executable_is_unavailable(monkeypatch):
    outcome = claude(None, missing=True)[0].judge(RUBRIC, EVIDENCE)
    assert (outcome.code, outcome.detail) == (JUDGE_UNAVAILABLE, "EXECUTABLE_MISSING")
    monkeypatch.setattr(agent_cli.shutil, "which", lambda name: None)
    run = Replay(None)
    outcome = agent_cli.ClaudeCodeProvider("opus", assessed=ASSESSED, run=run).judge(RUBRIC, EVIDENCE)
    assert (outcome.code, outcome.detail, run.calls) == (JUDGE_UNAVAILABLE, "EXECUTABLE_MISSING", [])


@pytest.mark.tier_b
def test_a_defective_rubric_never_reaches_the_judge():
    provider, run = claude("claude_supported")
    outcome = provider.judge(parse_rubric("r", "v1", b"no front matter"), EVIDENCE)
    assert (outcome.code, outcome.detail, outcome.attribution) == (
        JUDGE_RUBRIC_INVALID, "FRONT_MATTER_MISSING", "GEPETTO")
    assert run.calls == []


def test_the_assessed_subject_never_judges_itself():
    run = Replay("claude_supported")
    with pytest.raises(SelfJudgingRefused):
        agent_cli.ClaudeCodeProvider("Qwen3-Coder-30B", assessed=ASSESSED, executable="claude",
                                     run=run).judge(RUBRIC, EVIDENCE)
    assert run.calls == []
    with pytest.raises(SelfJudgingRefused):  # the model the CLI reports it used
        claude("claude_self_model")[0].judge(RUBRIC, EVIDENCE)
    with pytest.raises(SelfJudgingRefused):
        endpoint.EndpointProvider("http://127.0.0.1:8000/v1/", "judge-local-7b",
                                  assessed=ASSESSED).judge(RUBRIC, EVIDENCE)


# --- Codex (ADJUDICATION) -------------------------------------------------------------

def test_codex_judges_through_the_same_interface_and_fence(tmp_path, monkeypatch):
    provider, run = codex("codex_supported")
    outcome = provider.judge(RUBRIC, EVIDENCE)
    assert isinstance(outcome, JudgeResponse) and outcome.verdict == "SUPPORTED"
    assert (outcome.subject.provider, outcome.subject.model) == ("codex/0.160.1", "gpt-5.5-codex")
    argv = run.calls[1]["argv"]
    assert argv[:2] == ["codex", "exec"] and argv[-1] == "-"
    assert argv[argv.index("--model") + 1] == "gpt-5.5-codex"
    assert argv[argv.index("--sandbox") + 1] == "read-only"
    assert argv[argv.index("--output-schema") + 1] == agent_cli.CODEX_SCHEMA_FILE
    disabled = {argv[i + 1] for i, flag in enumerate(argv) if flag == "--disable"}
    assert {"shell_tool", "unified_exec", "browser_use", "computer_use", "apps", "plugins"} <= disabled
    assert {"mcp_servers={}", 'web_search="disabled"', "--ignore-user-config", "--ephemeral"} <= set(argv)
    assert "--dangerously-bypass-approvals-and-sandbox" not in argv
    assert run.calls[1]["files"] == ["evidence/000.txt", "evidence/001.txt", "rubric.md",
                                     agent_cli.CODEX_SCHEMA_FILE]
    assert not run.calls[1]["cwd"].exists()

    # The recorded live sanity stream is the response fixture of the same contract. Codex
    # reports the disabled code-mode host as an `item.completed` of type `error` before the
    # answer: it is neither the answer nor a fault. No event names the model, so the
    # requested model is the identity.
    monkeypatch.setattr(agent_cli.shutil, "which", lambda name: name)
    fixture = live("codex")
    judge_calls = [call for call in fixture["calls"] if call["kind"] == "judge"]
    items = [json.loads(line).get("item", {}) for call in judge_calls for line in call["stdout"].splitlines()]
    assert {"error", "agent_message"} <= {item.get("type") for item in items}
    assert not any("model" in json.loads(line) for call in judge_calls for line in call["stdout"].splitlines())
    _, record, _ = sanity_run(tmp_path, parse_judge_spec("agent-cli:codex", "gpt-6.1-sol"), fixture["calls"])
    assert record["status"] == "AGREES" and record["agreement"]["matched"] == 6
    assert (record["identity"]["provider"], record["identity"]["model"]) == ("codex/0.160.1", "gpt-6.1-sol")
    assert all(verdict == expected for expected, verdict, _ in table(record).values())


@pytest.mark.tier_b
@pytest.mark.parametrize("case, code, detail", [
    ("codex_no_message", JUDGE_OUTPUT_INVALID, "NO_AGENT_MESSAGE"),
    ("codex_turn_failed", JUDGE_UNAVAILABLE, "CLI_ERROR_RESULT"),
])
def test_codex_faults_are_typed(case, code, detail):
    outcome = codex(case)[0].judge(RUBRIC, EVIDENCE)
    assert (outcome.code, outcome.detail) == (code, detail)


# --- endpoint (Inspect OpenAI-compatible) ---------------------------------------------

@pytest.fixture
def canned_http():
    bodies = json.loads((FIXTURES / "endpoint_http.json").read_text(encoding="utf-8"))
    seen = []

    class Handler(BaseHTTPRequestHandler):
        answer = "supported"

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            seen.append({"path": self.path, "auth": self.headers.get("Authorization"),
                         "body": json.loads(self.rfile.read(length) or b"{}")})
            canned = bodies[Handler.answer]
            payload = json.dumps(canned["body"]).encode("utf-8")
            self.send_response(canned["status"])
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1", Handler, seen
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.tier_b
def test_the_endpoint_judges_at_temperature_zero_with_the_answered_model(canned_http, monkeypatch):
    url, _, seen = canned_http
    monkeypatch.setenv("BL158_TEST_JUDGE_TOKEN", "replay-token")
    provider = endpoint.EndpointProvider(url, "judge-local", assessed=ASSESSED,
                                         credential_env="BL158_TEST_JUDGE_TOKEN", revision="sha256:" + "c" * 64)
    outcome = provider.judge(RUBRIC, EVIDENCE)
    assert isinstance(outcome, JudgeResponse) and outcome.verdict == "SUPPORTED"
    assert outcome.subject.model == "judge-local-7b"
    assert (outcome.subject.provider_class, outcome.subject.sampling) == ("LOCAL_ENDPOINT", {"temperature": 0})
    assert outcome.subject.provider.startswith("inspect-openai-api/")
    assert outcome.subject.revision == "sha256:" + "c" * 64
    (request,) = seen
    assert request["path"] == "/v1/chat/completions"
    assert request["auth"] == "Bearer replay-token"
    assert (request["body"]["model"], request["body"]["temperature"]) == ("judge-local", 0)


@pytest.mark.tier_b
def test_the_endpoint_has_no_default_credential(canned_http, monkeypatch):
    url, _, seen = canned_http
    assert endpoint.EndpointProvider(url, "judge-local", assessed=ASSESSED).judge(RUBRIC, EVIDENCE).verdict
    assert seen[-1]["auth"] == "Bearer not-required"
    monkeypatch.delenv("BL158_TEST_JUDGE_TOKEN", raising=False)
    outcome = endpoint.EndpointProvider(url, "judge-local", assessed=ASSESSED,
                                        credential_env="BL158_TEST_JUDGE_TOKEN").judge(RUBRIC, EVIDENCE)
    assert (outcome.code, outcome.detail, len(seen)) == (JUDGE_UNAVAILABLE, "CREDENTIAL_UNSET", 1)
    with pytest.raises(JudgeError, match="credential_env"):
        endpoint.EndpointProvider(url, "judge-local", assessed=ASSESSED, credential_env="NOT A NAME")


@pytest.mark.tier_b
@pytest.mark.parametrize("answer, code", [("not_json", JUDGE_OUTPUT_INVALID), ("server_error", JUDGE_UNAVAILABLE)])
def test_endpoint_faults_are_typed(canned_http, answer, code):
    url, handler, seen = canned_http
    handler.answer = answer
    outcome = endpoint.EndpointProvider(url, "judge-local", assessed=ASSESSED, timeout=10).judge(RUBRIC, EVIDENCE)
    assert isinstance(outcome, JudgeFault) and outcome.code == code
    assert len(seen) == 1  # one attempt: neither Inspect nor the SDK client retries


@pytest.mark.tier_b
def test_an_unreachable_endpoint_is_unavailable():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    outcome = endpoint.EndpointProvider(f"http://127.0.0.1:{port}/v1", "judge-local", assessed=ASSESSED,
                                        timeout=5).judge(RUBRIC, EVIDENCE)
    assert (outcome.code, outcome.attribution) == (JUDGE_UNAVAILABLE, "INDETERMINATE")


# --- judge_json -----------------------------------------------------------------------

@pytest.mark.tier_b
def test_judge_json_is_the_frozen_shape_and_rides_the_observation():
    response = judge_json(claude("claude_supported")[0].judge(RUBRIC, EVIDENCE))
    assert tuple(response) == JUDGE_JSON_KEYS
    assert JudgeSubject.from_dict(response["identity"]).model == "claude-opus-5-5"
    fault = judge_json(claude("claude_not_json")[0].judge(RUBRIC, EVIDENCE))
    assert set(fault) == {*JUDGE_JSON_KEYS, "fault"}
    assert fault["fault"] == {"code": JUDGE_OUTPUT_INVALID, "attribution": "GEPETTO", "detail": "NOT_JSON_RESULT"}
    assert (fault["verdict"], fault["confidence"], fault["rationale"], fault["evidence_refs"]) == (None, None, None, [])
    for payload in (response, fault):
        row = Observation("judge", "t", "sha256:" + "d" * 64, "DIAGNOSTIC", "PASS", "PASS", judge=payload)
        assert row.identity_payload()["judge"] == payload


@pytest.mark.tier_b
@pytest.mark.parametrize("mutate", [
    lambda p: p | {"extra": 1},
    lambda p: p | {"identity": p["identity"] | {"model": "other"}},
    lambda p: p | {"confidence": 1.5},
    lambda p: p | {"fault": {"code": JUDGE_UNAVAILABLE, "attribution": "GEPETTO", "detail": "X"}},
    lambda p: {k: v for k, v in p.items() if k != "raw_ref"},
])
def test_judge_json_refuses_any_other_shape(mutate):
    payload = judge_json(claude("claude_supported")[0].judge(RUBRIC, EVIDENCE))
    with pytest.raises(ContractError):
        validate_judge_json(mutate(payload))
