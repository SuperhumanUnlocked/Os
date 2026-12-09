from __future__ import annotations

import pytest

from os_organism.EC.bootstrap.facts import SERVICE_FACTS, fact_for
from os_organism.EC.bootstrap.observations import PortObservation, ProcessObservation
from os_organism.EC.bootstrap.ports import (
    PortClass,
    classify_port,
    expected_port,
    launch_argv,
    owner_signature,
    signature_needles,
)
from os_organism.EC.bootstrap.tests.support import (
    ACCESS_CMD,
    ACCESS_PORT,
    CADDY_CMD,
    CADDY_PORT,
    M2_CMD,
    M2_PORT,
    ROUTER_CMD,
    ROUTER_PORT,
    WORKERBEE_CMD,
    WORKERBEE_PORT,
    free,
    listening,
    make_context,
    proof,
    time_wait,
)

SIGNATURE = "-m os_organism.M2.service"


# ---------------------------------------------------------------------------
# The four final classes, plus the non-final candidate (AC4)
# ---------------------------------------------------------------------------


class TestPortClasses:
    def test_no_listener_no_timewait_is_free(self):
        result = classify_port(free(M2_PORT), SIGNATURE)
        assert result.port_class is PortClass.FREE
        assert result.is_final
        assert not result.proof_taken

    def test_listen_by_expected_owner(self):
        result = classify_port(listening(M2_PORT, M2_CMD, pid=77), SIGNATURE)
        assert result.port_class is PortClass.OWNED_BY_EXPECTED
        assert result.owner_pid == 77

    def test_listen_by_unmatched_owner_is_foreign_conflict(self):
        observation = listening(M2_PORT, r'"C:\other\python.exe" -m some.other.service', pid=9)
        result = classify_port(observation, SIGNATURE)
        assert result.port_class is PortClass.FOREIGN_CONFLICT
        assert result.owner_pid == 9

    def test_timewait_without_listener_is_only_a_candidate(self):
        result = classify_port(time_wait(M2_PORT, count=5), SIGNATURE)
        assert result.port_class is PortClass.TRANSIENT_CANDIDATE
        # The whole point of AC4: a candidate is explicitly not a decision.
        assert not result.is_final
        assert not result.proof_taken
        assert "5 TIME_WAIT" in result.detail

    def test_timewait_candidate_proven_usable_becomes_free(self):
        result = classify_port(time_wait(M2_PORT), SIGNATURE, proof(M2_PORT, usable=True))
        assert result.port_class is PortClass.FREE
        assert result.is_final
        assert result.proof_taken

    def test_timewait_candidate_proven_unusable_is_temporarily_unavailable(self):
        result = classify_port(
            time_wait(M2_PORT), SIGNATURE, proof(M2_PORT, usable=False, attempts=3)
        )
        assert result.port_class is PortClass.TEMPORARILY_UNAVAILABLE
        assert result.is_final
        assert "3 attempt(s)" in result.detail

    def test_a_measured_refusal_outranks_an_absent_listener(self):
        # No listener and no TIME_WAIT would read as FREE, but a proof that
        # actually failed is the stronger evidence -- trusting the absence of a
        # listener is the exact blind spot F5 was made of.
        result = classify_port(free(M2_PORT), SIGNATURE, proof(M2_PORT, usable=False))
        assert result.port_class is PortClass.TEMPORARILY_UNAVAILABLE

    def test_unobserved_port_is_never_implicitly_free(self):
        result = classify_port(None, SIGNATURE)
        assert result.port_class is PortClass.TEMPORARILY_UNAVAILABLE
        assert "could not be observed" in result.detail

    def test_listeners_outrank_timewait(self):
        observation = PortObservation(
            port=M2_PORT,
            listeners=(ProcessObservation(pid=5, command_line=M2_CMD),),
            time_wait=4,
        )
        assert classify_port(observation, SIGNATURE).port_class is PortClass.OWNED_BY_EXPECTED

    def test_every_class_carries_a_reportable_detail(self):
        # AC4 eliminates the silent exit path: no classification may be mute.
        cases = [
            classify_port(free(M2_PORT), SIGNATURE),
            classify_port(listening(M2_PORT, M2_CMD), SIGNATURE),
            classify_port(listening(M2_PORT, "foreign"), SIGNATURE),
            classify_port(time_wait(M2_PORT), SIGNATURE),
            classify_port(time_wait(M2_PORT), SIGNATURE, proof(M2_PORT, usable=False)),
            classify_port(None, SIGNATURE),
        ]
        assert all(item.detail.strip() for item in cases)
        assert {item.port_class for item in cases} == {
            PortClass.FREE,
            PortClass.OWNED_BY_EXPECTED,
            PortClass.FOREIGN_CONFLICT,
            PortClass.TRANSIENT_CANDIDATE,
            PortClass.TEMPORARILY_UNAVAILABLE,
        }


# ---------------------------------------------------------------------------
# L2 owner identity, tree-aware (F4 trampoline)
# ---------------------------------------------------------------------------


class TestOwnerMatching:
    def test_signature_found_on_an_ancestor_still_matches(self):
        # The socket owner is the trampoline's child; the declared signature may
        # only be visible on the parent's command line.
        observation = listening(
            M2_PORT, r"C:\uv\python\cpython-3.14.7\python.exe", pid=6316, ancestors=(M2_CMD,)
        )
        assert classify_port(observation, SIGNATURE).port_class is PortClass.OWNED_BY_EXPECTED

    def test_signature_on_neither_self_nor_ancestor_is_foreign(self):
        observation = listening(
            M2_PORT, r"C:\uv\python.exe", pid=1, ancestors=(r"C:\some\shell.exe",)
        )
        assert classify_port(observation, SIGNATURE).port_class is PortClass.FOREIGN_CONFLICT

    def test_matching_ignores_slash_direction_and_case(self):
        signature = r"D:\repo\os_organism\EC\caddy\runtime\caddy.exe"
        observation = listening(
            CADDY_PORT, r'"d:/REPO/Os_Organism/ec/caddy/runtime/caddy.exe" run --config x'
        )
        assert classify_port(observation, signature).port_class is PortClass.OWNED_BY_EXPECTED

    @pytest.mark.parametrize("package", ["os_organism", "Gepetto"])
    @pytest.mark.parametrize(("identity", "port", "command"), [
        ("access", ACCESS_PORT, ACCESS_CMD),
        ("router", ROUTER_PORT, ROUTER_CMD),
        ("workerbee", WORKERBEE_PORT, WORKERBEE_CMD),
        ("m2", M2_PORT, M2_CMD),
    ])
    def test_a_module_signature_owns_a_service_of_either_package_layout(self, identity, port, command, package):
        """D-24 (BL-205): `-m Gepetto.<module>` and `-m os_organism.<module>` are the same service."""
        signature = owner_signature(fact_for(identity), make_context())
        observation = listening(port, command.replace("os_organism.", f"{package}."))
        assert classify_port(observation, signature).port_class is PortClass.OWNED_BY_EXPECTED

    @pytest.mark.parametrize("module", [
        "other.M2.service", "notgepetto.M2.service", "Gepetto.M2.other", "os_organism_M2.service",
    ])
    def test_only_the_package_token_of_a_module_signature_has_two_spellings(self, module):
        signature = owner_signature(fact_for("m2"), make_context())
        observation = listening(M2_PORT, rf'"D:\repo\.venv\Scripts\python.exe" -m {module}')
        assert classify_port(observation, signature).port_class is PortClass.FOREIGN_CONFLICT

    def test_signature_needles_add_the_other_layout_for_module_names_only(self):
        assert signature_needles("-m os_organism.M2.service") == ("-m os_organism.m2.service", "-m gepetto.m2.service")
        assert signature_needles("-m uvicorn Gepetto.EC.router.service:app") == (
            "-m uvicorn gepetto.ec.router.service:app", "-m uvicorn os_organism.ec.router.service:app")
        assert signature_needles(r"D:\repo\os_organism\EC\caddy.exe") == ("d:/repo/os_organism/ec/caddy.exe",)
        assert signature_needles("caddy.exe") == ("caddy.exe",)
        assert signature_needles("") == ()

    def test_router_is_not_matched_by_an_unrelated_uvicorn(self):
        # S2's declared signature names the app, not uvicorn: `-m uvicorn` alone
        # would claim any uvicorn process on the port as ours.
        signature = owner_signature(fact_for("router"), make_context())
        foreign = listening(ROUTER_PORT, python_uvicorn("some.other.app:app"))
        assert classify_port(foreign, signature).port_class is PortClass.FOREIGN_CONFLICT
        ours = listening(ROUTER_PORT, ROUTER_CMD)
        assert classify_port(ours, signature).port_class is PortClass.OWNED_BY_EXPECTED

    def test_first_matching_listener_wins_over_a_foreign_one(self):
        observation = PortObservation(
            port=M2_PORT,
            listeners=(
                ProcessObservation(pid=1, command_line="foreign"),
                ProcessObservation(pid=2, command_line=M2_CMD),
            ),
        )
        result = classify_port(observation, SIGNATURE)
        assert result.port_class is PortClass.OWNED_BY_EXPECTED
        assert result.owner_pid == 2


def python_uvicorn(app: str) -> str:
    return rf'"D:\repo\.venv\Scripts\python.exe" -m uvicorn {app} --host 127.0.0.1 --port 8000'


# ---------------------------------------------------------------------------
# Resolution of declarative facts against config
# ---------------------------------------------------------------------------


@pytest.mark.tier_b
class TestFactResolution:
    def test_every_managed_service_resolves_port_and_signature(self):
        context = make_context()
        for fact in SERVICE_FACTS:
            assert isinstance(expected_port(fact, context), int)
            assert owner_signature(fact, context)

    def test_caddy_signature_is_worktree_neutral(self):
        """Image identity, not an absolute worktree path, so STOP can re-acquire
        the live Workbench Caddy the same way Python services match `-m` argv."""
        signature = owner_signature(fact_for("caddy"), make_context())
        assert signature == "caddy.exe"
        assert "{" not in signature

    def test_python_module_argv_uses_the_interpreter_and_dash_m(self):
        argv = launch_argv(fact_for("access"), make_context(), r"D:\repo\.venv\Scripts\python.exe")
        assert argv[0].endswith("python.exe")
        assert argv[1] == "-m"
        assert argv[2] == "os_organism.EC.file_service.adapters.http_adapter"

    def test_executable_argv_does_not_prepend_the_interpreter(self):
        argv = launch_argv(fact_for("caddy"), make_context(), r"D:\repo\.venv\Scripts\python.exe")
        assert argv[0].endswith("caddy.exe")
        assert "-m" not in argv
        assert argv[1:3] == ("run", "--config")

    def test_router_argv_carries_resolved_host_and_port(self):
        argv = launch_argv(fact_for("router"), make_context(), "py")
        assert "--host" in argv and "127.0.0.1" in argv
        assert "--port" in argv and str(ROUTER_PORT) in argv

    def test_unresolvable_placeholder_raises_rather_than_substituting_empty(self):
        # A silently empty argument is how the legacy launcher produced
        # misleading downstream failures; resolution must fail loudly instead.
        with pytest.raises(KeyError):
            expected_port(fact_for("access"), {"services": {}})

    def test_access_evidence_url_resolves_completely(self):
        from os_organism.EC.bootstrap.facts import resolve_placeholders

        url = resolve_placeholders(fact_for("access").startup_evidence.target, make_context())
        assert url == f"http://127.0.0.1:{ACCESS_PORT}/health"

    def test_caddy_evidence_targets_the_workbench_root(self):
        from os_organism.EC.bootstrap.facts import WORKBENCH_UI, resolve_placeholders

        fact = fact_for("caddy")
        url = resolve_placeholders(fact.startup_evidence.target, make_context())
        assert fact.startup_evidence.target == WORKBENCH_UI
        assert url == f"http://127.0.0.1:{CADDY_PORT}/"
        assert CADDY_CMD  # the live shape this signature was taken from
