"""Failure classification against real vLLM log lines.

F* lines are what a healthy start prints; G* lines are genuine failures. Both
sets are verbatim from the Spark, colour escapes included, because the colour
prefix is what hides the log level from a naive match.
"""

import pytest

from os_organism.EC.device_agents.app.core.classifier import (
    SEV_HARD,
    SEV_SOFT,
    SIG_INVALID_FLAG_OR_VALUE,
    SIG_NO_ATTENTION_BACKEND,
    SIG_OOM_KILLED,
    SIG_UNKNOWN_CRASH,
    _log_level,
    classify_failure,
)
from os_organism.EC.device_agents.app.platform.linux.container_inspector import (
    DockerInspectResult,
)

ESC = "\x1b"

F1 = (
    f"{ESC}[0;36m(EngineCore_DP0 pid=188){ESC}[0;0m INFO 03-15 15:54:29 [cuda.py:364] "
    "Using TRITON_ATTN attention backend out of potential backends: ('TRITON_ATTN',)"
)
F2 = (
    f"{ESC}[0;36m(EngineCore_DP0 pid=183){ESC}[0;0m INFO 04-08 22:06:30 [cuda.py:364] "
    "Using FLASHINFER attention backend out of potential backends: ('FLASHINFER', 'TRITON_ATTN')"
)
F3 = (
    "(EngineCore pid=344) INFO 09-16 15:33:19 [cuda.py:480] Using FLASHINFER attention "
    "backend out of potential backends: ['FLASHINFER', 'TRITON_ATTN']."
)
F4 = (
    "(EngineCore pid=381) INFO 10-02 00:05:55 [cuda.py:492] Using FLASHINFER attention "
    "backend out of potential backends: ['FLASHINFER', 'TRITON_ATTN']."
)
G1 = (
    f"{ESC}[0;36m(EngineCore_DP0 pid=165){ESC}[0;0m ValueError: No valid attention backend "
    "found for cuda with head_size: 128, dtype: torch.bfloat16, kv_cache_dtype: bfloat16, "
    "block_size: 16, use_mla: False, has_sink: False, use_sparse: False. Reasons: "
    "{FLASH_ATTN: [kv_cache_dtype not supported], FLASHINFER: [kv_cache_dtype not supported], "
    "TRITON_ATTN: [kv_cache_dtype not supported], FLEX_ATTENTION: [kv_cache_dtype not supported]}."
)
G2 = (
    f"{ESC}[0;36m(EngineCore_DP0 pid=181){ESC}[0;0m ERROR 03-03 21:34:57 [core.py:866] "
    "ValueError: No valid attention backend found for cuda with "
    "AttentionSelectorConfig(head_size=64, …)"
)
G3 = (
    f"{ESC}[0;36m(EngineCore_DP0 pid=165){ESC}[0;0m ERROR 02-04 22:19:11 [core.py:843]     "
    'raise ValueError("fp8_e5m2 kv-cache is not supported with fp8 checkpoints.")'
)


def _exited(exit_code=1, oom_killed=None):
    return DockerInspectResult(
        container_name="vllm_test", exists=True, running=False,
        exit_code=exit_code, oom_killed=oom_killed,
    )


@pytest.mark.parametrize(
    "inspect,head,expected",
    [
        pytest.param(_exited(), F1, (SIG_UNKNOWN_CRASH, SEV_SOFT), id="F1-info-backend-choice"),
        pytest.param(_exited(), F2, (SIG_UNKNOWN_CRASH, SEV_SOFT), id="F2-info-backend-choice"),
        pytest.param(_exited(), F3, (SIG_UNKNOWN_CRASH, SEV_SOFT), id="F3-info-backend-choice"),
        pytest.param(_exited(), F4, (SIG_UNKNOWN_CRASH, SEV_SOFT), id="F4-info-backend-choice"),
        pytest.param(_exited(), G1, (SIG_NO_ATTENTION_BACKEND, SEV_HARD), id="G1-bare-valueerror"),
        pytest.param(_exited(), G2, (SIG_NO_ATTENTION_BACKEND, SEV_HARD), id="G2-error-level"),
        pytest.param(_exited(), G3, (SIG_NO_ATTENTION_BACKEND, SEV_HARD), id="G3-fp8-kv-cache"),
        pytest.param(
            _exited(2),
            "api_server.py: error: unrecognized arguments: --kv-cache-dtype-x fp8",
            (SIG_INVALID_FLAG_OR_VALUE, SEV_HARD), id="unrecognized-arguments",
        ),
        pytest.param(
            _exited(),
            "INFO 10-02 00:05:55 [arg_utils.py:120] unknown argument names are ignored",
            (SIG_UNKNOWN_CRASH, SEV_SOFT), id="info-line-never-invalid-flag",
        ),
        pytest.param(
            _exited(),
            "[rank0]: RuntimeError: No valid attention backend for this configuration",
            (SIG_NO_ATTENTION_BACKEND, SEV_HARD), id="unknown-format-is-considered",
        ),
        pytest.param(
            _exited(),
            "(EngineCore pid=344) INFO 09-16 15:33:19 [model.py:12] "
            "Loading weights from /models/bigscience/bloom-7b1",
            (SIG_UNKNOWN_CRASH, SEV_SOFT), id="bloom-path-is-not-oom",
        ),
        pytest.param(
            _exited(),
            "torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 2.00 GiB",
            (SIG_OOM_KILLED, SEV_SOFT), id="cuda-out-of-memory",
        ),
        pytest.param(
            _exited(),
            "(EngineCore pid=344) INFO 09-16 15:33:19 [gpu.py:9] CUDA out of memory, retrying",
            (SIG_OOM_KILLED, SEV_SOFT), id="oom-skips-no-level",
        ),
        pytest.param(
            _exited(137, oom_killed=True), "Killed",
            (SIG_OOM_KILLED, SEV_SOFT), id="oomkilled-flag",
        ),
        pytest.param(
            _exited(137, oom_killed=False), "Killed",
            (SIG_UNKNOWN_CRASH, SEV_SOFT), id="exit-137-without-flag",
        ),
        pytest.param(
            DockerInspectResult(container_name="vllm_test", exists=True, running=True),
            G1, (SIG_UNKNOWN_CRASH, SEV_SOFT), id="still-running-is-never-hard",
        ),
    ],
)
def test_classification(inspect, head, expected):
    result = classify_failure(inspect, head, "")
    assert (result.signature, result.severity) == expected


@pytest.mark.parametrize(
    "line,needle",
    [
        pytest.param(G1, "no valid attention backend", id="G1"),
        pytest.param(G2, "no valid attention backend", id="G2"),
        pytest.param(G3, "not supported with fp8 checkpoints", id="G3"),
    ],
)
def test_evidence_is_the_matched_line_without_colour(line, needle):
    """matched_pattern names the needle on the evidence line, and the evidence
    is that line with its escapes removed, capped at 500 chars."""
    result = classify_failure(_exited(), f"{F2}\n{line}", "")

    assert result.matched_pattern == needle
    assert result.classified_from == "head"
    assert ESC not in result.message
    assert needle in result.message.lower()
    assert len(result.message) <= 500


def test_a_failure_in_the_tail_is_found_past_info_lines_in_the_head():
    result = classify_failure(_exited(), f"{F1}\n{F3}", f"{F4}\n{G2}")

    assert result.signature == SIG_NO_ATTENTION_BACKEND
    assert result.classified_from == "tail"


@pytest.mark.parametrize(
    "line,level",
    [
        pytest.param(F1, "INFO", id="coloured-prefix"),
        pytest.param(F3, "INFO", id="plain-prefix"),
        pytest.param(G2, "ERROR", id="error"),
        pytest.param("WARNING 10-31 09:00:00 [x.py:1] no prefix", "WARNING", id="no-prefix"),
        pytest.param("DEBUG 01-01 00:00:00 trace", "DEBUG", id="debug"),
        pytest.param("CRITICAL 12-31 23:59:59 down", "CRITICAL", id="critical"),
        pytest.param(G1, None, id="bare-exception"),
        pytest.param("INFO without a timestamp", None, id="level-word-without-timestamp"),
        pytest.param("info 03-15 15:54:29 lower case", None, id="lower-case-level"),
        pytest.param("", None, id="empty"),
    ],
)
def test_log_level(line, level):
    assert _log_level(line) == level
