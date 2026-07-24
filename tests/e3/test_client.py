import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from Gepetto.E3.llmac.client import (
    CARRIED_BY_BOTH,
    CARRIED_BY_CONTENT,
    CARRIED_BY_NEITHER,
    CARRIED_BY_REASONING,
    ClientContractError,
    LlmacClient,
    carried_by,
    require_loopback,
)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def client_with(responses, clock=None):
    clock = clock or FakeClock()
    calls = []

    def transport(method, url, body, timeout):
        calls.append({"method": method, "url": url, "body": body, "timeout": timeout, "t": clock.now})
        result = responses.pop(0) if responses else (503, "")
        if isinstance(result, Exception):
            raise result
        return result

    return LlmacClient(transport=transport, clock=clock, sleeper=clock.sleep), clock, calls


class TestLoopbackGuard:
    @pytest.mark.parametrize("url", ["http://127.0.0.1:8001/health", "http://localhost:8001/health"])
    def test_loopback_is_accepted(self, url):
        assert require_loopback(url) == url

    @pytest.mark.parametrize(
        "url", ["http://10.0.0.5:8001/health", "http://example.com/health", "ftp://127.0.0.1/x"]
    )
    def test_non_loopback_is_refused(self, url):
        with pytest.raises(ClientContractError):
            require_loopback(url)


class TestReadinessCadence:
    URL = "http://127.0.0.1:8001/health"

    def test_first_ok_returns_immediately(self):
        client, clock, calls = client_with([(200, "ok")])
        result = client.poll_readiness(self.URL, 600)
        assert result.ready is True
        assert result.polls == 1
        assert result.ready_time == clock.now

    def test_polls_every_two_seconds_inside_the_first_minute(self):
        client, clock, calls = client_with([(503, "")] * 5 + [(200, "ok")])
        result = client.poll_readiness(self.URL, 600)
        assert result.ready is True
        assert [round(c["t"]) for c in calls] == [0, 2, 4, 6, 8, 10]

    def test_cadence_switches_to_ten_seconds_after_sixty(self):
        client, clock, calls = client_with([(503, "")] * 40 + [(200, "ok")])
        client.poll_readiness(self.URL, 600)
        times = [c["t"] for c in calls]
        early = [b - a for a, b in zip(times, times[1:]) if b <= 60]
        late = [b - a for a, b in zip(times, times[1:]) if a >= 60]
        assert set(early) == {2.0}
        assert set(late) == {10.0}

    def test_budget_is_the_loop_deadline(self):
        client, clock, calls = client_with([(503, "")] * 100)
        result = client.poll_readiness(self.URL, 30)
        assert result.ready is False
        assert result.ready_time is None
        assert clock.now <= 30
        assert all(c["t"] < 30 for c in calls)

    def test_each_poll_uses_a_short_timeout_never_the_budget(self):
        client, clock, calls = client_with([(503, "")] * 5 + [(200, "ok")])
        client.poll_readiness(self.URL, 3600)
        assert all(c["timeout"] <= 10 for c in calls)

    def test_connection_errors_during_startup_are_tolerated(self):
        client, clock, calls = client_with([ConnectionRefusedError(), ConnectionRefusedError(), (200, "ok")])
        result = client.poll_readiness(self.URL, 600)
        assert result.ready is True
        assert result.polls == 3

    def test_a_non_2xx_status_is_not_ready(self):
        client, clock, calls = client_with([(500, ""), (404, ""), (200, "ok")])
        result = client.poll_readiness(self.URL, 600)
        assert result.ready is True
        assert result.polls == 3

    def test_zero_budget_polls_nothing(self):
        client, clock, calls = client_with([(200, "ok")])
        result = client.poll_readiness(self.URL, 0)
        assert result.ready is False
        assert calls == []


class TestReadinessProgress:
    URL = "http://127.0.0.1:8001/health"

    def test_progress_fires_once_per_poll(self):
        client, clock, calls = client_with([(503, "")] * 3 + [(200, "ok")])
        seen = []
        client.progress = seen.append
        client.poll_readiness(self.URL, 600)
        assert len(seen) == 4
        assert all("readiness poll #" in line for line in seen)

    def test_progress_defaults_to_a_noop(self):
        client, clock, calls = client_with([(200, "ok")])
        # No progress set — must not raise.
        assert client.poll_readiness(self.URL, 600).ready is True


class TestCarriedBy:
    @pytest.mark.parametrize(
        "content,reasoning,expected",
        [
            ("hello", "", CARRIED_BY_CONTENT),
            ("", "thinking", CARRIED_BY_REASONING),
            ("hello", "thinking", CARRIED_BY_BOTH),
            ("", "", CARRIED_BY_NEITHER),
            ("   ", "  ", CARRIED_BY_NEITHER),
        ],
    )
    def test_channel_attribution(self, content, reasoning, expected):
        assert carried_by(content, reasoning) == expected


class TestProbeExtraction:
    URL = "http://127.0.0.1:8001/v1/chat/completions"

    def probe(self, message, finish_reason="stop"):
        body = json.dumps(
            {"choices": [{"message": message, "finish_reason": finish_reason}]}
        )
        client, clock, calls = client_with([(200, body)])
        return client.probe(self.URL, {"model": "subject"})

    def test_content_carried(self):
        result = self.probe({"content": "ready"})
        assert result.content == "ready"
        assert result.carried_by == CARRIED_BY_CONTENT
        assert result.finish_reason == "stop"
        assert result.status == 200

    def test_reasoning_carried(self):
        result = self.probe({"content": "", "reasoning_content": "let me think"})
        assert result.reasoning == "let me think"
        assert result.carried_by == CARRIED_BY_REASONING

    def test_both_empty(self):
        result = self.probe({"content": "", "reasoning": ""})
        assert result.carried_by == CARRIED_BY_NEITHER

    def test_both_carried(self):
        result = self.probe({"content": "ready", "reasoning": "thinking"})
        assert result.carried_by == CARRIED_BY_BOTH

    def test_tool_calls_are_captured(self):
        result = self.probe({"content": "", "tool_calls": [{"id": "c1"}]}, finish_reason="tool_calls")
        assert result.tool_calls == ({"id": "c1"},)
        assert result.finish_reason == "tool_calls"

    def test_full_body_is_retained(self):
        result = self.probe({"content": "ready"})
        assert "choices" in result.body

    def test_latency_is_measured(self):
        result = self.probe({"content": "ready"})
        assert result.latency_s >= 0

    def test_non_json_body_is_reported_not_raised(self):
        client, clock, calls = client_with([(200, "<html>oops</html>")])
        result = client.probe(self.URL, {})
        assert result.error
        assert result.carried_by == CARRIED_BY_NEITHER

    def test_transport_failure_is_reported_not_raised(self):
        client, clock, calls = client_with([ConnectionResetError("boom")])
        result = client.probe(self.URL, {})
        assert result.status is None
        assert "ConnectionResetError" in result.error

    def test_content_parts_list_is_flattened(self):
        result = self.probe({"content": [{"type": "text", "text": "re"}, {"type": "text", "text": "ady"}]})
        assert result.content == "ready"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        payload = json.dumps(
            {"choices": [{"message": {"content": "ready"}, "finish_reason": "stop"}]}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


class TestLoopbackIntegration:
    def test_real_http_readiness_and_probe(self):
        # Ephemeral port: bind 0 and read back what the OS assigned.
        server = HTTPServer(("127.0.0.1", 0), _Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = LlmacClient()
            readiness = client.poll_readiness(f"http://127.0.0.1:{port}/health", 10)
            assert readiness.ready is True
            assert readiness.polls == 1

            probe = client.probe(f"http://127.0.0.1:{port}/v1/chat/completions", {"model": "x"})
            assert probe.status == 200
            assert probe.content == "ready"
            assert probe.carried_by == CARRIED_BY_CONTENT
            assert probe.finish_reason == "stop"
        finally:
            server.shutdown()
            server.server_close()
