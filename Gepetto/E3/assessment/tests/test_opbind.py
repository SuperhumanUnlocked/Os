"""BL-158 WO-3-B: the operating-point binding probe (`opbind`), against a scripted runtime.

No Subject is called: the transport is a fake OpenAI-compatible vLLM that streams
each item's answer and serves `/metrics` counters that move during the probe.
Tests marked `tier_b` protect shape/format only; the marker is inert until the gates declare it (then they run at integration only).
"""
import json
from pathlib import Path

import pytest

from Gepetto.E3.assessment import opbind
from Gepetto.E3.assessment.method_v2 import pretest_tasks

ENDPOINT = "http://spark:8000/v1"
SUBJECT = {
    "model_artifact": "nvidia/Qwen3.8-27B-NVFP4", "model_revision": "482ca0f3832238542f8f5295dde86b5f22711d80",
    "effective_launch_parameters": {"served_model_name": "nvidia/Qwen3.8-27B-NVFP4"},
    "sampling_parameters": {"temperature": 1.0, "top_p": 0.95, "top_k": 20, "max_tokens": 32768,
                            "extra_body": {"thinking_token_budget": 2048, "max_tokens": 1}},
}
STARTUP = """INFO 10-10 12:00:01 [cuda.py:493] Using FLASHINFER attention backend out of potential backends: ['FLASHINFER', 'FLASH_ATTN'].
INFO 10-10 12:01:10 [gpu_model_runner.py:5472] Model loading took 20.44 GiB memory and 95.123456 seconds
INFO 10-10 12:01:11 [speculative.py:300] Speculative decoding with method mtp, num_speculative_tokens 3
INFO 10-10 12:02:40 [kv_cache_utils.py:2033] GPU KV cache size: 1,234,567 tokens, Maximum concurrency for 262,144 tokens per request: 4.71x
"""


def sse(*deltas, finish="stop", usage=None):
    events = [{"choices": [{"index": 0, "delta": delta, "finish_reason": None}]} for delta in deltas]
    events.append({"choices": [{"index": 0, "delta": {}, "finish_reason": finish}]})
    events.append({"choices": [], "usage": usage or {"prompt_tokens": 50, "completion_tokens": 40,
                                                     "total_tokens": 90,
                                                     "completion_tokens_details": {"reasoning_tokens": 30}}})
    return [b"data: " + json.dumps(event).encode() + b"\n\n" for event in events] + [b"data: [DONE]\n\n"]


class Runtime:
    """A healthy vLLM with MTP: each chat request moves the spec-decode counters.
    `max_model_len` is served on `/models`; with it, `/tokenize` counts `tokens_per_line`
    per prompt line (None: no `/tokenize`) and a chat prompt over the limit draws vLLM's 400."""

    def __init__(self, max_model_len=None, tokens_per_line=16, **answers):
        self.answers = answers
        self.seen = []
        self.requests = 0
        self.max_model_len = max_model_len
        self.tokens_per_line = tokens_per_line

    def prompt_tokens(self, body):
        return sum((m.get("content") or "").count("\n") + 1 for m in body["messages"]) * self.tokens_per_line + 40

    def metrics(self):
        n = self.requests
        return (f"# HELP vllm:spec_decode_num_drafts_total Number of spec decoding drafts.\n"
                f'vllm:spec_decode_num_drafts_total{{engine="0",model_name="m"}} {100 * n}.0\n'
                f'vllm:spec_decode_num_draft_tokens_total{{engine="0",model_name="m"}} {300 * n}.0\n'
                f'vllm:spec_decode_num_accepted_tokens_total{{engine="0",model_name="m"}} {210 * n}.0\n'
                f'vllm:spec_decode_num_accepted_tokens_per_pos_total{{engine="0",position="0"}} {90 * n}.0\n'
                f'vllm:spec_decode_num_accepted_tokens_per_pos_total{{engine="0",position="1"}} {70 * n}.0\n'
                f'vllm:spec_decode_num_accepted_tokens_per_pos_total{{engine="0",position="2"}} {50 * n}.0\n')

    def item(self, body):
        if body.get("tools"):
            return "tool"
        text = body["messages"][-1]["content"]
        if "prime number" in text:
            return "turn_one"
        if "double the number" in text:
            return "turn_two"
        return "context" if opbind.CONTEXT_CODE in text else "reasoning" if "437 crates" in text else "decode"

    def __call__(self, method, url, *, headers, body, timeout, stream):
        assert timeout > 0
        self.seen.append((method, url, body))
        if url.endswith("/models"):
            entry = {"id": "nvidia/Qwen3.8-27B-NVFP4"}
            if self.max_model_len is not None:
                entry["max_model_len"] = self.max_model_len
            return 200, [json.dumps({"data": [entry]}).encode()]
        if url.endswith("/metrics"):
            return 200, [self.metrics().encode()]
        if url.endswith("/tokenize"):
            assert url == "http://spark:8000/tokenize" and body["add_generation_prompt"] is True
            if self.tokens_per_line is None:
                return 404, [b'{"detail": "Not Found"}']
            return 200, [json.dumps({"count": self.prompt_tokens(body),
                                     "max_model_len": self.max_model_len}).encode()]
        self.requests += 1
        item = self.item(body)
        if item in self.answers:
            return self.answers[item]
        if self.max_model_len is not None and (self.tokens_per_line is not None and self.prompt_tokens(body)
                                               + body["max_tokens"] > self.max_model_len):
            floor = self.max_model_len - body["max_tokens"] + 1
            return 400, [json.dumps({"error": {"message": (
                f"This model's maximum context length is {self.max_model_len} tokens. However, you requested "
                f"{body['max_tokens']} output tokens and your prompt contains at least {floor} input tokens")}}
            ).encode()]
        if item == "context" and self.tokens_per_line is not None:
            prompt = self.prompt_tokens(body)
            return 200, sse({"content": opbind.CONTEXT_CODE},
                            usage={"prompt_tokens": prompt, "completion_tokens": 10, "total_tokens": prompt + 10})
        return 200, {
            "decode": sse({"reasoning_content": "A short plan."}, {"content": "A lighthouse at night."}),
            "reasoning": sse({"reasoning_content": "437 * 29 = 12673"}, {"content": "12673"}),
            "tool": sse({"tool_calls": [{"index": 0, "id": "c1", "type": "function",
                                         "function": {"name": "access_read", "arguments": ""}}]},
                        {"tool_calls": [{"index": 0, "function": {"arguments": '{"path": '}}]},
                        {"tool_calls": [{"index": 0, "function": {"arguments": '"README.md"}'}}]},
                        finish="tool_calls"),
            "context": sse({"content": opbind.CONTEXT_CODE}),
            "turn_one": sse({"reasoning_content": "53 and 59 are prime."}, {"content": "53"}),
            "turn_two": sse({"content": "106"}),
        }[item]


class Clock:
    now = 0.0

    def __call__(self):
        self.now += 0.5
        return self.now


def probe(runtime=None, **changes):
    return opbind.run_probe(**({"subject": SUBJECT, "endpoint": ENDPOINT, "variant": "B1-mtp3",
                                "kwargs": {"reasoning_effort": "medium", "preserve_thinking": False},
                                "startup_log": STARTUP, "transport": runtime or Runtime(), "clock": Clock()}
                               | changes))


@pytest.mark.tier_b
def test_the_probe_runs_its_four_items_and_reads_every_fact():
    runtime = Runtime()
    record = probe(runtime)
    assert record["error"] is None and record["served_model"] == "nvidia/Qwen3.8-27B-NVFP4"
    items = {item["item"]: item for item in record["items"]}
    assert list(items) == ["decode", "reasoning", "tool", "context"]
    assert all(item["error"] is None and item["ttft_seconds"] is not None for item in items.values())
    assert (items["decode"]["tokens_reasoning"], items["decode"]["tokens_answer"]) == (30, 10)
    assert items["decode"]["decode_tokens_per_second"] is not None and not items["decode"]["content_empty"]
    assert items["reasoning"]["oracle_pass"] is True and items["context"]["oracle_pass"] is True
    assert items["tool"]["tool_calls_parsed"] is True and items["tool"]["expected_call"] is True
    assert items["tool"]["tool_calls"] == [{"name": "access_read", "arguments": {"path": "README.md"}}]
    # Four chat requests moved the counters by 4x one request's share.
    assert record["mtp"] == {"available": True, "drafts": 400, "draft_tokens": 1200, "accepted_tokens": 840,
                             "acceptance_rate": 0.7, "mean_acceptance_length": 3.1,
                             "per_position": [0.9, 0.7, 0.5]}
    assert record["startup"]["attention_backend"] == "FLASHINFER"
    assert (record["startup"]["kv_cache_tokens"], record["startup"]["weights_gib"]) == (1234567, 20.44)
    assert record["startup"]["max_concurrency"] == {"tokens": 262144, "factor": 4.71}
    assert len(record["startup"]["speculative_lines"]) == 1 and record["startup"]["failure_lines"] == []
    json.dumps(record)   # one JSON line

    # Every request carries the Subject's sampling and the flags' kwargs and budget.
    runtime = Runtime()
    probe(runtime, budget=1024)
    bodies = [body for method, _url, body in runtime.seen if method == "POST"]
    assert len(bodies) == 4
    for body in bodies:
        assert (body["temperature"], body["top_p"], body["top_k"]) == (1.0, 0.95, 20)
        assert body["chat_template_kwargs"] == {"reasoning_effort": "medium", "preserve_thinking": False}
        assert body["thinking_token_budget"] == 1024           # the flag overrides the Subject's extra_body
        assert body["stream"] is True and body["model"] == "nvidia/Qwen3.8-27B-NVFP4"
    assert [body["max_tokens"] for body in bodies] == [256, 8192, 8192, 8192]   # the extra_body's max_tokens never
    tool = bodies[2]
    p5b = next(task for task in pretest_tasks() if task.assets["check"] == "P5b")
    assert (tool["messages"], tool["tools"], tool["tool_choice"]) == (   # P5b's request, as plain JSON
        opbind._plain_json(p5b.inputs["messages"]), opbind._plain_json(p5b.inputs["tools"]), "auto")
    assert sum(len(json.dumps(m)) for m in bodies[3]["messages"]) > 150000   # ~32k tokens of context


@pytest.mark.tier_b
def test_every_built_body_encodes_as_json_without_a_transport():
    # Live bug (spark-509a:8001): P5b's frozen messages/tool schemas are mappingproxy and
    # `json.dumps` refused the body before it reached the wire. No transport here: the real body.
    from types import MappingProxyType

    items = opbind.probe_items(multi_turn=True)
    tool = next(item for item in items if item["item"] == "tool")
    assert any(isinstance(message, MappingProxyType) for message in tool["messages"])   # the frozen input
    for item in items:
        body = opbind.request_body(item, model="nvidia/Qwen3.8-27B-NVFP4", sampling=opbind.sampling_from(SUBJECT),
                                   kwargs={"reasoning_effort": "medium"}, budget=1024)
        assert json.loads(json.dumps(body)) == body, item["item"]
    assert body["thinking_token_budget"] == 1024 and body["chat_template_kwargs"] == {"reasoning_effort": "medium"}


#: The real `D:\Gepetto_State\assessment\inputs\bl158\qwen38-nvidia.subject.json`, byte for byte as of the
#: live bug (sha256 cf2cc60b…), with its two `TO_BIND` placeholders.
NVIDIA_SUBJECT = Path(__file__).with_name("fixtures") / "subjects" / "qwen38-nvidia.subject.json"


@pytest.mark.tier_b
def test_an_unbound_placeholder_is_dropped_from_every_request_and_reported():
    # Live bug: the Subject file's `extra_body.thinking_token_budget: "TO_BIND"` reached the
    # pinned image literally (HTTP 400). A placeholder is unbound, not a value.
    subject = opbind.load_subject(NVIDIA_SUBJECT)
    assert subject["sampling_parameters"]["extra_body"] == {"thinking_token_budget": opbind.UNBOUND}
    assert opbind.unbound_sampling_fields(subject) == ["sampling_parameters.extra_body.thinking_token_budget"]
    assert opbind.sampling_from(subject) == {"temperature": 1.0, "top_p": 0.95, "top_k": 20}
    runtime = Runtime()
    record = probe(runtime, subject=subject)
    assert record["error"] is None
    assert record["unbound_fields"] == ["sampling_parameters.extra_body.thinking_token_budget"]
    bodies = [body for method, _url, body in runtime.seen if method == "POST"]
    assert bodies and not any(opbind.UNBOUND in json.dumps(body) for body in bodies)
    assert all("thinking_token_budget" not in body for body in bodies)
    # The flag still sends a probe budget; -1 is vLLM's "unlimited".
    runtime = Runtime()
    probe(runtime, subject=subject, budget=-1)
    assert {body["thinking_token_budget"] for method, _url, body in runtime.seen if method == "POST"} == {-1}


@pytest.mark.parametrize("budget,code", [("-1", 0), ("0", 0), ("4096", 0), ("-2", 2)])
@pytest.mark.tier_b
def test_the_budget_flag_follows_the_servers_own_validation(tmp_path, monkeypatch, budget, code):
    monkeypatch.setattr(opbind, "urllib_transport", Runtime())
    assert opbind.main(["--subject", str(NVIDIA_SUBJECT), "--endpoint", ENDPOINT, "--variant", "B0",
                        "--thinking-token-budget", budget]) == code


@pytest.mark.tier_b
def test_a_capped_reasoning_item_and_a_call_as_text_are_reported_not_raised():
    runtime = Runtime(
        reasoning=(200, sse({"reasoning_content": "Let me multiply step by step"}, finish="length",
                            usage={"prompt_tokens": 50, "completion_tokens": 8192, "total_tokens": 8242,
                                   "completion_tokens_details": {"reasoning_tokens": 8192}})),
        tool=(200, sse({"content": '<tool_call>\n<function=access_read>\n<parameter=path>\nREADME.md'},
                       finish="stop")))
    items = {item["item"]: item for item in probe(runtime)["items"]}
    assert items["reasoning"]["content_empty"] is True and items["reasoning"]["oracle_pass"] is False
    assert (items["reasoning"]["cap_kind"], items["reasoning"]["tokens_answer"]) == ("reasoning_exhausted", 0)
    assert (items["tool"]["tool_calls_parsed"], items["tool"]["call_as_text"]) == (False, True)
    cells = [cell.strip() for cell in opbind.markdown_row(probe(runtime)).split("|")]
    assert (cells[8], cells[9]) == ("reasoning", "reasoning:reasoning_exhausted")   # empty content, cap


@pytest.mark.tier_b
def test_runtime_failures_and_a_missing_model_are_recorded_in_the_line():
    record = probe(Runtime(context=(400, [b'{"error": {"message": "maximum context length is 16384"}}'])))
    context = next(item for item in record["items"] if item["item"] == "context")
    assert context["error"].startswith("HTTP 400") and "maximum context length" in context["error"]
    assert opbind.markdown_row(record).rstrip(" |").endswith("context")

    class Other(Runtime):
        def __call__(self, method, url, **kwargs):
            if url.endswith("/models"):
                return 200, [json.dumps({"data": [{"id": "qwen38"}]}).encode()]
            return super().__call__(method, url, **kwargs)

    record = probe(Other())
    assert record["items"] == [] and "do not include" in record["error"]
    assert probe(Other(), model="qwen38")["error"] is None


@pytest.mark.tier_b
def test_the_multi_turn_canary_resends_the_reasoning_and_checks_the_follow_up():
    runtime = Runtime()
    record = probe(runtime, multi_turn=True, kwargs={"preserve_thinking": True})
    multi = record["items"][-1]
    assert multi["item"] == "multiturn" and multi["oracle_pass"] is True
    assert multi["turn_two"]["error"] is None and multi["turn_two"]["ttft_seconds"] is not None
    turn_two = [body for method, _url, body in runtime.seen
                if method == "POST" and body["messages"][-1]["content"].startswith("Now double")][0]
    assert turn_two["messages"][1] == {"role": "assistant", "content": "53",
                                       "reasoning_content": "53 and 59 are prime."}
    assert turn_two["chat_template_kwargs"] == {"preserve_thinking": True}
    assert "yes (50)" in opbind.markdown_row(record)
    assert [item["item"] for item in probe()["items"]] == ["decode", "reasoning", "tool", "context"]   # opt-in


@pytest.mark.tier_b
def test_the_context_item_is_staged_by_prompt_size():
    sizes = {}
    for tokens in (32_000, 64_000, 250_000):
        runtime = Runtime()
        record = probe(runtime, context_tokens=tokens)
        body = [body for method, _url, body in runtime.seen
                if method == "POST" and opbind.CONTEXT_CODE in body["messages"][-1]["content"]][0]
        sizes[tokens] = len(body["messages"][-1]["content"])
        assert record["context_tokens"] == tokens
    assert sizes[32_000] < sizes[64_000] < sizes[250_000]
    assert sizes[250_000] / sizes[32_000] == pytest.approx(250 / 32, rel=0.01)


@pytest.mark.parametrize(("requested", "clamped"), [(250_000, False), (245_000, False), (300_000, True)])
@pytest.mark.tier_b
def test_the_context_item_fits_the_served_model_limit_and_a_larger_request_is_clamped(requested, clamped):
    # The live bug: the filler estimate undercounts the real tokenizer, so 250k and 245k (both under
    # the budget) overshot 262,144 - 8,192 and drew the 400 ("at least 253,953 input tokens").
    runtime = Runtime(max_model_len=262_144)
    record = probe(runtime, context_tokens=requested)
    context = next(item for item in record["items"] if item["item"] == "context")
    budget = 262_144 - 8_192 - opbind.CONTEXT_MARGIN
    # WO-4-B: the fit rule is one function, which `qualify --max-tokens` reuses.
    assert opbind.prompt_budget(8_192, max_model_len=262_144) == budget
    assert context["error"] is None and context["oracle_pass"] is True
    assert context["prompt_tokens"] + 8_192 <= 262_144 - opbind.CONTEXT_MARGIN   # the runtime's own count
    fit = record["context_fit"]
    assert fit["requested_tokens"] == requested and fit["prompt_budget"] == budget and fit["clamped"] is clamped
    assert fit["measured_prompt_tokens"] == context["prompt_tokens"] > budget * 0.95
    assert "estimate overshot" in fit["note"]
    assert fit["note"].startswith(f"--context-tokens {requested} clamped to {budget}") is clamped
    assert ("(%d, clamped)" % context["prompt_tokens"] in opbind.markdown_row(record)) is clamped
    assert json.loads(json.dumps(record))["context_fit"]["note"] == fit["note"]   # in the output line


@pytest.mark.tier_b
def test_a_context_request_within_the_limit_is_kept_and_unmeasured_size_is_noted():
    record = probe(Runtime(max_model_len=262_144, tokens_per_line=14), context_tokens=100_000)
    assert record["context_fit"]["clamped"] is False and record["context_fit"]["note"] is None
    assert ", clamped" not in opbind.markdown_row(record)

    runtime = Runtime(max_model_len=65_536, tokens_per_line=None)   # no /tokenize: the estimate, clamped
    record = probe(runtime, context_tokens=250_000)
    fit = record["context_fit"]
    assert fit["clamped"] is True and fit["measured_prompt_tokens"] is None
    assert "prompt not measured (/tokenize unavailable)" in fit["note"]
    body = [body for method, url, body in runtime.seen
            if url.endswith("/chat/completions") and opbind.CONTEXT_CODE in body["messages"][-1]["content"]][0]
    lines = int(fit["prompt_budget"] * opbind._LINES_PER_TOKEN)
    assert body["messages"][-1]["content"].count("\n") == lines + 1   # + the vault-code line

    record = probe(Runtime(), context_tokens=250_000)   # no max_model_len served: unchanged, noted
    assert record["context_fit"]["note"] == "max_model_len not served by /models: prompt size unchecked"


@pytest.mark.tier_b
def test_no_spec_decode_counters_means_mtp_off():
    class Plain(Runtime):
        def metrics(self):
            return "# no speculative decoding\nvllm:num_requests_running 0.0\n"

    record = probe(Plain())
    assert record["mtp"] == {"available": False, "reason": "NO_SPEC_DECODE_COUNTERS"}
    assert "| off |" in opbind.markdown_row(record)


@pytest.mark.tier_b
def test_the_markdown_row_matches_the_header():
    columns = opbind.MARKDOWN_HEADER.splitlines()[0].count("|")
    assert opbind.markdown_row(probe()).count("|") == columns
    assert opbind.markdown_row(probe()).startswith("| B1-mtp3 |")


@pytest.mark.parametrize("endpoint", ["http://user:pw@spark:8000/v1", "spark:8000/v1"])
@pytest.mark.tier_b
def test_a_bad_endpoint_is_refused(endpoint):
    with pytest.raises(opbind.OpbindError):
        probe(endpoint=endpoint)


@pytest.mark.tier_b
def test_the_cli_writes_one_json_line_and_a_row(tmp_path, monkeypatch, capsys):
    subject_path = tmp_path / "subject.json"
    subject_path.write_text(json.dumps({"subject": SUBJECT}), encoding="utf-8")
    runtime = Runtime()
    monkeypatch.setattr(opbind, "urllib_transport", runtime)
    out = tmp_path / "variants.jsonl"
    code = opbind.main(["--subject", str(subject_path), "--endpoint", ENDPOINT, "--variant", "B0",
                        "--reasoning-effort", "medium", "--preserve-thinking", "false", "--out", str(out)])
    assert code == 0
    lines = capsys.readouterr().out.splitlines()
    assert json.loads(lines[0])["variant"] == "B0" and lines[-1].startswith("| B0 |")
    assert json.loads(out.read_text(encoding="utf-8"))["chat_template_kwargs"] == {
        "reasoning_effort": "medium", "preserve_thinking": False}
    assert opbind.main(["--subject", str(subject_path), "--endpoint", ENDPOINT, "--variant", "B0",
                        "--enable-thinking", "maybe"]) == 2


def test_a_marked_out_target_is_refused_before_any_probe(tmp_path, monkeypatch, capsys):
    from Gepetto.persistence.tests.test_state_root import mark_state_root

    mark_state_root(tmp_path / "prod-state")
    out = tmp_path / "prod-state" / "assessment" / "runs" / "opbind" / "B0.jsonl"

    def tripwire(*_args, **_kwargs):
        raise AssertionError("probe sent before the output was admitted")

    monkeypatch.setattr(opbind, "urllib_transport", tripwire)
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
    assert opbind.main(["--subject", str(NVIDIA_SUBJECT), "--endpoint", ENDPOINT, "--variant", "B0",
                        "--out", str(out)]) == 2
    assert capsys.readouterr().err.startswith(f"opbind | REFUSED | NOT_PRODUCTION_ROOT | {out} ")
    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == before


@pytest.mark.tier_b
def test_an_unmarked_out_target_is_still_written(tmp_path, monkeypatch):
    monkeypatch.setattr(opbind, "urllib_transport", Runtime())
    out = tmp_path / "B0.jsonl"
    opbind.main(["--subject", str(NVIDIA_SUBJECT), "--endpoint", ENDPOINT, "--variant", "B0",
                 "--out", str(out)])
    assert out.read_text(encoding="utf-8").count("\n") == 1
