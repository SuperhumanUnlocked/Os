import pytest

from os_organism.EC.device_agents.app.loop_guard import assert_loop_safe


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
