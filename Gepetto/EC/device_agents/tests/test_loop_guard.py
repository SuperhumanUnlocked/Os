# ---
# Header_Standard: "V1.4"
# Title: "Async Loop Guard Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/tests/test_loop_guard.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Review"
# Status: "Active"
# Summary: "Startup loop-guard: raises only for uvloop+debug (uvloop#715); silent for uvloop-no-debug and non-uvloop loops. uvloop is POSIX-only, so the loop is stubbed (never started) to run on Windows."
# DocID: "da-test-loop-guard-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.DeviceAgents"
# DependsOn:
#   - "pip:pytest"
# ---
import pytest

from Gepetto.EC.device_agents.app.loop_guard import assert_loop_safe


def _loop(module, debug):
    # Stub loop: the guard reads type(loop).__module__ + loop.get_debug(). uvloop
    # cannot run on Windows, so we forge the class module rather than start a loop.
    cls = type("Loop", (), {"get_debug": lambda self: debug})
    cls.__module__ = module
    return cls()


def test_guard_raises_on_uvloop_debug():
    with pytest.raises(RuntimeError, match="uvloop#715"):
        assert_loop_safe(_loop("uvloop", True))


def test_guard_silent_on_uvloop_no_debug():
    assert_loop_safe(_loop("uvloop", False))  # forbidden state is debug ON only


def test_guard_silent_on_asyncio_even_with_debug():
    assert_loop_safe(_loop("asyncio.unix_events", True))  # non-uvloop -> never gated
