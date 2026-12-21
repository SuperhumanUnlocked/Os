"""BL-207 AP-1b: the Oracle's package evidence never reaches a guest it may not reach.

`wsl.exe` is never started: `run` is faked and records every argv it is given.
Failure mechanisms guarded: a capture that starts a stopped guest without
express authorization (a guest write), and packages of another interpreter
attributed to the configured oracle (a false environment).
"""
import json
import os
from types import SimpleNamespace

import pytest

from os_organism.E3.assessment import dependency_evidence as de
from os_organism.E3.assessment.oracle_runtime import (
    DEFAULT_ORACLE_DISTRO,
    DEFAULT_ORACLE_PYTHON,
)

OVERRIDE = "/opt/oracle/bin/python"


def _answer(interpreter):
    return json.dumps({"interpreter": interpreter, "prefix": "/opt/oracle", "base_prefix": "/opt/py",
                       "python_version": "3.12.3", "marker_environment": {"sys_platform": "linux"},
                       "distributions": [{"name": "inspect_ai", "version": "0.3.297",
                                          "requires_dist": ["httpx"]}]})


class FakeRun:
    def __init__(self, running, capture_rc=0, interpreter=OVERRIDE):
        self.calls, self.running, self.capture_rc, self.interpreter = [], running, capture_rc, interpreter

    def __call__(self, argv, **_kwargs):
        self.calls.append(argv)
        if argv[:2] == ["wsl.exe", "--list"]:
            listed = "\r\n".join(self.running) + "\r\n" if self.running else ""
            return SimpleNamespace(returncode=0, stdout=listed.encode("utf-16-le"), stderr=b"")
        return SimpleNamespace(returncode=self.capture_rc, stdout=_answer(self.interpreter),
                               stderr="no such file" if self.capture_rc else "")


@pytest.mark.skipif(os.name != "nt", reason="the oracle is reached through wsl.exe on Windows only")
@pytest.mark.parametrize(
    ("profile", "running", "start", "capture_rc", "interpreter", "calls", "failure"),
    [
        (de.PROFILE_ORACLE_NOT_REQUIRED, [DEFAULT_ORACLE_DISTRO], False, 0, OVERRIDE, 0, None),
        (de.PROFILE_ORACLE_REQUIRED, [], False, 0, OVERRIDE, 1, "not running"),
        (de.PROFILE_ORACLE_REQUIRED, ["Other"], True, 0, OVERRIDE, 2, None),
        (de.PROFILE_ORACLE_REQUIRED, [DEFAULT_ORACLE_DISTRO], False, 1, OVERRIDE, 2, "unreachable"),
        (de.PROFILE_ORACLE_REQUIRED, [DEFAULT_ORACLE_DISTRO], False, 0, DEFAULT_ORACLE_PYTHON, 2, "wrong interpreter"),
        (de.PROFILE_ORACLE_REQUIRED, [DEFAULT_ORACLE_DISTRO], False, 0, OVERRIDE, 2, None),
    ],
    ids=["unselected", "stopped", "start-authorized", "unreachable", "wrong-interpreter", "observed"],
)
def test_a_guest_is_reached_only_when_running_or_authorized(profile, running, start, capture_rc, interpreter,
                                                            calls, failure):
    run = FakeRun(running, capture_rc, interpreter)
    answer = de.capture(profile, environ={"OS_ORGANISM_ASSESSMENT_ORACLE_PYTHON": OVERRIDE}, run=run,
                        start_guest=start)
    assert len(run.calls) == calls
    assert answer["guest"]["command_issued"] is (calls == 2)
    if calls == 2:
        # The exact configured interpreter, override respected, in the configured guest.
        assert run.calls[1][:5] == ["wsl.exe", "-d", DEFAULT_ORACLE_DISTRO, "--", OVERRIDE]
    if failure is None:
        assert answer["failures"] == []
        if profile == de.PROFILE_ORACLE_REQUIRED:
            assert [i["name"] for i in answer["items"]] == ["inspect_ai"]
            assert answer["binding"]["sources"]["python"].startswith("override")
        else:
            assert answer["applicability"].startswith("inapplicable") and answer["items"] == []
    else:
        assert failure in answer["failures"][0] and answer["items"] == []
