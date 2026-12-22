"""Trial terminal command decisions around the separate 7B6 transaction."""

import json
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from os_organism.EC.device_agents.app.core.profile_inventory import TrialSummary
from os_organism.EC.device_agents.deploy import __main__ as deploy
from os_organism.EC.device_agents.deploy import _trial as client
from os_organism.EC.device_agents.deploy import _trial_cli as cli

_EMPTY = asdict(TrialSummary("local", "trial", "e" * 64, "EMPTY", None, None))
_ASSIGNED = asdict(TrialSummary("local", "trial", "a" * 64, "ASSIGNED", "b" * 64, "c" * 64,
                               "profile", "1" * 64, "2" * 64, "org/name@sha256:" + "3" * 64))
_ASSIGN = ["trial", "assign", "--target", "fixture", "--profile", "profile",
           "--approval", "approval.json", "--sha256", "0" * 64]
_CLEAR = ["trial", "clear", "--target", "fixture", "--generation", _ASSIGNED["generation"],
          "--session", _ASSIGNED["session"]]
_READ = ["trial", "readback", "--target", "fixture"]


@pytest.fixture
def machine(monkeypatch, tmp_path):
    auth = SimpleNamespace(machine=SimpleNamespace(name="fixture", host="host", ssh_user="account"), release="f" * 64,
                           target=dict(device_id="device", client_id="client"),
                           check=lambda: None, unresolved=lambda: False)
    monkeypatch.setattr(deploy, "production_refusal", lambda: None)
    monkeypatch.setattr(client, "_authority", lambda: auth)
    monkeypatch.setattr(client.single_flight, "_DEFAULT_LOCKS_DIR", tmp_path / "locks")
    monkeypatch.setattr(client, "readback", lambda: pytest.fail("unexpected recovery"))
    monkeypatch.setattr(client, "_readback", lambda _: pytest.fail("unexpected readback"))
    monkeypatch.setattr(client, "transition", lambda *_: pytest.fail("unexpected mutation"))
    monkeypatch.setattr(cli, "prepare", lambda *_: pytest.fail("unexpected input or child"))
    return auth


def test_trial_production_first(machine, monkeypatch, capsys):
    monkeypatch.setattr(deploy, "production_refusal", lambda: "secret diagnostic")
    monkeypatch.setattr(client, "_authority", lambda: pytest.fail("unexpected binding"))
    for command in (_ASSIGN + ["--initialize"], _CLEAR, _READ):
        assert deploy.main(command) == 3
    assert "secret" not in capsys.readouterr().err


def test_pending_requires_explicit_recovery(machine, monkeypatch, capsys):
    machine.unresolved = lambda: True
    assert deploy.main(_CLEAR) == 16
    assert deploy.main(_ASSIGN + ["--initialize"]) == 16
    monkeypatch.setattr(client, "readback", lambda: _ASSIGNED)
    assert deploy.main(_READ) == 0
    assert _ASSIGNED["session"] in capsys.readouterr().out


def test_pending_at_lock_and_ambiguous_arguments(machine, capsys):
    pending = iter([False, True])
    machine.unresolved = lambda: next(pending)
    assert deploy.main(_CLEAR) == 16
    assert deploy.main(_CLEAR + ["--target=another"]) == 2
    with pytest.raises(SystemExit) as error:
        deploy.main(_CLEAR + ["--bundle", "secret"])
    assert error.value.code == 2 and "secret" not in capsys.readouterr().err


def test_stale_clear_and_failed_reads_cannot_initialize(machine, monkeypatch):
    async def failed(_):
        raise OSError("lost")

    async def assigned(_):
        return _ASSIGNED

    monkeypatch.setattr(client, "_readback", failed)
    assert deploy.main(_CLEAR) == 1
    monkeypatch.setattr(client, "_readback", assigned)
    assert deploy.main(_CLEAR[:-1] + ["d" * 64]) == 1
    assert deploy.main(_CLEAR + ["--changed", "/data/../escape"]) == 1
    assert deploy.main(_READ[:-1] + ["other"]) == 1

    def clear(order, package):
        command = client._intent(machine, order, package)
        assert command["operation"] == "clear" and command["previous"] == _ASSIGNED
        assert command["changed"] == ["/data/a", "/data/b"]
        return _EMPTY

    monkeypatch.setattr(client, "transition", clear)
    assert deploy.main(_CLEAR + ["--changed", "/data/a", "--changed", "/data/b"]) == 0


@pytest.mark.parametrize("outcome,code", [("success", 0), ("lost", 16), ("refused", 18), ("drift", 18)])
def test_explicit_initial_assignment(machine, monkeypatch, capsys, outcome, code):
    effects = []

    def revalidate():
        if effects and outcome == "drift":
            raise ValueError("secret drift")

    monkeypatch.setattr(cli, "prepare", lambda *_: ({"profile": "profile"}, b"package", revalidate))

    def mutate(order, package=None):
        command = json.loads(order)
        effects.append(command["operation"])
        if len(effects) == 1:
            assert command["previous"] is None and not command["changed"] and package is None
            return _EMPTY
        assert command["previous"] == _EMPTY and package == b"package"
        if outcome == "lost":
            raise client.OutcomeUnknown("secret lost result")
        if outcome == "refused":
            raise ValueError("secret refusal")
        return _ASSIGNED

    monkeypatch.setattr(client, "transition", mutate)
    assert deploy.main(_ASSIGN + ["--initialize"]) == code
    assert effects == (["initialize"] if outcome == "drift" else ["initialize", "assign"])
    out, err = capsys.readouterr()
    assert "initialized EMPTY" in out and "secret" not in err
    assert ("verified ASSIGNED" in out) == (code == 0)
    if outcome == "lost":
        assert "Do not replay" in err
