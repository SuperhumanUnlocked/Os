"""Exit classes, because at boot they are the whole interface.

The startup campaign runs this command and branches on its exit code alone
(R17): 2 must let a MainHost start with a device offline, 3 must stop it
because the desired state cannot currently be produced. Getting those two
backwards is a failure nobody sees until a boot, so the mapping is asserted in
full — including that it is total, so a status added later cannot silently fall
through to a crash instead of a classification.
"""
from __future__ import annotations

import json

import pytest

from Gepetto.EC.profiles import __main__ as cli
from Gepetto.EC.profiles.contracts import (
    ClientSyncResult,
    ClientSyncStatus,
    ProfileSyncResult,
    ProfileSyncStatus,
)


class TestExitClasses:
    @pytest.mark.parametrize(
        "status, code",
        [
            (ProfileSyncStatus.SYNCED, 0),
            (ProfileSyncStatus.UNCHANGED, 0),
            (ProfileSyncStatus.DEGRADED, 2),
            (ProfileSyncStatus.FAILED, 3),
            (ProfileSyncStatus.REGISTRY_COMMITTED_PROFILE_SYNC_FAILED, 3),
        ],
    )
    def test_each_aggregate_maps_to_its_operator_action(self, status, code):
        assert cli.exit_code_for(status) == code

    def test_the_mapping_is_total_over_the_aggregate_vocabulary(self):
        """A status with no entry would fall to the default. That is safe --
        it defaults to 3, the loudest class -- but it would be an unnoticed
        default, so the table is required to name every member outright."""
        missing = [s for s in ProfileSyncStatus if s not in cli._EXIT_FOR_STATUS]
        assert missing == []

    def test_an_unknown_status_still_classifies_rather_than_crashing(self):
        """A report with a surprising status is still a report. Crashing here
        would turn a classified outcome into a traceback at boot."""
        assert cli.exit_code_for("not-a-status") == cli.EXIT_PRECONDITION


def _result(status, legs=()):
    return ProfileSyncResult(
        status=status,
        per_client={leg.client_id: leg.status for leg in legs},
        message=f"{status.value}: test",
        clients=tuple(legs),
    )


class TestReport:
    def test_the_table_names_each_client_its_status_and_its_bundle(self):
        text = cli._render(
            _result(ProfileSyncStatus.DEGRADED, (
                ClientSyncResult(
                    client_id="internal_2",
                    status=ClientSyncStatus.UNREACHABLE,
                    profile_bundle_id="abc123def4567890",
                    profile_ids=("vllm-a", "vllm-b"),
                    detail="scp failed (exit 255)",
                ),
            )),
            as_json=False,
        )
        assert "internal_2" in text
        assert "UNREACHABLE" in text
        assert "2 profile(s)" in text
        assert "abc123def456" in text        # truncated, but comparable
        assert "scp failed (exit 255)" in text

    def test_a_refusal_is_listed_line_by_line(self):
        text = cli._render(
            _result(ProfileSyncStatus.FAILED, (
                ClientSyncResult(
                    client_id="internal_2",
                    status=ClientSyncStatus.REFUSED,
                    refusals=("vllm-a: REQUIRED_FIELD_NULL (port)",),
                ),
            )),
            as_json=False,
        )
        assert "refused: vllm-a: REQUIRED_FIELD_NULL (port)" in text

    def test_the_aggregate_is_stated_once_not_twice(self):
        """`message` already opens with the status; printing it again reads as
        two verdicts on one run."""
        text = cli._render(_result(ProfileSyncStatus.FAILED), as_json=False)
        assert text.count("FAILED") == 1

    def test_an_empty_universe_says_so_rather_than_printing_nothing(self):
        text = cli._render(_result(ProfileSyncStatus.UNCHANGED), as_json=False)
        assert "No clients in the universe" in text

    def test_json_carries_the_exit_code_and_every_leg_field(self):
        payload = json.loads(cli._render(
            _result(ProfileSyncStatus.DEGRADED, (
                ClientSyncResult(
                    client_id="internal_2",
                    status=ClientSyncStatus.ACTIVATION_UNVERIFIED,
                    profile_bundle_id="abc",
                    profile_ids=("vllm-a",),
                    phase="activate",
                    detail="ssh timed out",
                ),
            )),
            as_json=True,
        ))
        assert payload["status"] == "DEGRADED"
        # The exit code is IN the payload: a JSON consumer should not have to
        # re-derive the operator action from the status string.
        assert payload["exit_code"] == 2
        leg = payload["clients"][0]
        assert leg == {
            "client_id": "internal_2",
            "status": "ACTIVATION_UNVERIFIED",
            "profile_bundle_id": "abc",
            "profile_ids": ["vllm-a"],
            "refusals": [],
            "phase": "activate",
            "detail": "ssh timed out",
        }


class TestParser:
    def test_a_scope_is_required(self):
        """Neither default is safe to guess: `--all` touches every device and
        `--client` touches none of the others."""
        with pytest.raises(SystemExit):
            cli.build_parser().parse_args(["reconcile"])

    def test_all_and_client_are_mutually_exclusive(self):
        with pytest.raises(SystemExit):
            cli.build_parser().parse_args(
                ["reconcile", "--all", "--client", "internal_2"]
            )

    def test_the_dev_root_override_must_be_asked_for(self, capsys):
        """BL-168 D1: still ACCEPTED (an old script keeps parsing), and its help
        says it does nothing -- the refusal below proves it."""
        args = cli.build_parser().parse_args(["reconcile", "--all"])
        assert args.allow_dev_root is False
        args = cli.build_parser().parse_args(
            ["reconcile", "--all", "--allow-dev-root"]
        )
        assert args.allow_dev_root is True
        with pytest.raises(SystemExit):
            cli.build_parser().parse_args(["reconcile", "--help"])
        assert "has NO effect" in " ".join(capsys.readouterr().out.split())

    def test_no_subcommand_prints_help_and_fails_loudly(self, capsys):
        assert cli.main([]) == cli.EXIT_PRECONDITION
        assert "reconcile" in capsys.readouterr().out


class TestEndToEnd:
    """Through `main`, with the reconciler stubbed: the wiring, not the rule."""

    def _run(self, monkeypatch, result, argv):
        monkeypatch.setattr(cli, "production_refusal", lambda *_: None)
        monkeypatch.setattr(cli, "load_bindings_or_empty", dict)
        monkeypatch.setattr(cli, "reconcile_all", lambda **_: result)

        class _Store:
            def __enter__(self): return self
            def __exit__(self, *_): return False

        monkeypatch.setattr(
            "Gepetto.EC.registry.store.RegistryStore", lambda *_a, **_k: _Store()
        )
        return cli.main(argv)

    def test_a_converged_run_exits_zero(self, monkeypatch, capsys):
        code = self._run(
            monkeypatch,
            _result(ProfileSyncStatus.UNCHANGED, (
                ClientSyncResult("internal_2", ClientSyncStatus.UNBOUND),
            )),
            ["reconcile", "--all"],
        )
        assert code == 0
        assert "UNBOUND" in capsys.readouterr().out

    def test_a_degraded_run_exits_two(self, monkeypatch, capsys):
        code = self._run(
            monkeypatch,
            _result(ProfileSyncStatus.DEGRADED, (
                ClientSyncResult("internal_2", ClientSyncStatus.UNREACHABLE),
            )),
            ["reconcile", "--all"],
        )
        assert code == 2

    def test_a_precondition_failure_exits_three(self, monkeypatch, capsys):
        code = self._run(
            monkeypatch,
            _result(ProfileSyncStatus.FAILED, (
                ClientSyncResult("internal_2", ClientSyncStatus.REFUSED),
            )),
            ["reconcile", "--client", "internal_2"],
        )
        assert code == 3

    def test_a_held_root_guard_exits_two_not_three(self, monkeypatch, capsys):
        """WO-3-B3: the campaign step treats 2 as "continue, degraded". A dev
        host whose state root is its own checkout must not fail to boot."""
        code = self._run(
            monkeypatch,
            _result(ProfileSyncStatus.DEGRADED, (
                ClientSyncResult("internal_2", ClientSyncStatus.NOT_PRODUCTION_ROOT),
            )),
            ["reconcile", "--all"],
        )
        assert code == 2

    def test_a_binding_fault_is_a_precondition_failure_not_a_traceback(
        self, monkeypatch, capsys
    ):
        """The operator asked for a reconciliation and is owed a classified
        answer. An unhandled traceback out of a boot step is indistinguishable
        from a crash."""
        from Gepetto.EC.device_agents.deploy.binding import BindingError

        def boom():
            raise BindingError("duplicate client_id 'internal_2'")

        monkeypatch.setattr(cli, "production_refusal", lambda *_: None)
        monkeypatch.setattr(cli, "load_bindings_or_empty", boom)
        assert cli.main(["reconcile", "--all"]) == cli.EXIT_PRECONDITION
        assert "duplicate client_id" in capsys.readouterr().err

    # -- BL-168 AC2: D1 first, before the binding file or the Registry -----

    @pytest.mark.parametrize("argv", [
        ["reconcile", "--all", "--json"],
        ["reconcile", "--client", "internal_2", "--json"],
        ["--db", "elsewhere.db", "reconcile", "--all", "--allow-dev-root", "--json"],
    ], ids=["all", "client", "db-and-override"])
    def test_off_production_nothing_is_read_and_the_run_degrades(
        self, monkeypatch, capsys, argv
    ):
        """Call order: the real predicate answers for this checkout (a dev lane
        is never production), and every later step is a tripwire. The override
        flag is accepted and changes nothing."""
        touched: list[str] = []

        def tripwire(name):
            def _hit(*_a, **_k):
                touched.append(name)
                raise AssertionError(f"{name} reached before the D1 gate")
            return _hit

        monkeypatch.setattr(cli, "load_bindings_or_empty", tripwire("binding read"))
        monkeypatch.setattr(cli, "reconcile_all", tripwire("reconcile_all"))
        monkeypatch.setattr("Gepetto.EC.registry.store.RegistryStore", tripwire("RegistryStore"))

        assert cli.main(argv) == cli.EXIT_DEGRADED
        assert touched == []
        payload = json.loads(capsys.readouterr().out)
        assert payload["status"] == "DEGRADED" and payload["exit_code"] == 2
        assert "NOT_PRODUCTION_ROOT" in payload["message"]
        assert payload["clients"] == []
