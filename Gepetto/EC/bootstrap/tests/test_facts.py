from __future__ import annotations

import re
from pathlib import Path

import pytest

from Gepetto.EC.bootstrap.facts import (
    _CADDY_ENV,
    EPOPTIS_PORT_OFFSET,
    SERVICE_FACTS,
    WORKBENCH_UI,
    CwdAnchor,
    EvidenceKind,
    LaunchKind,
    LaunchSpec,
    LifecycleResourceKind,
    ServiceFact,
    StartupEvidence,
    fact_for,
    managed_identities,
    placeholder_paths,
    resolve_placeholders,
)
from Gepetto.EC.bootstrap.tests.support import make_context

MANAGED = {"access", "router", "workerbee", "m2", "caddy", "epoptis"}
CADDYFILE = Path(__file__).resolve().parents[2] / "caddy" / "Caddyfile"


class TestManagedSet:
    @pytest.mark.tier_b
    def test_managed_scope_is_the_five_workbench_services_and_the_observer(self):
        # D6: tunnel and MCP stdio adapters are explicitly out of scope (P7).
        # BL-192 AP-8 adds the Epoptis Observer as the sixth, optional member.
        assert {item.identity for item in SERVICE_FACTS} == MANAGED

    def test_required_set_is_access_router_caddy(self):
        required = {item.identity for item in SERVICE_FACTS if item.bootstrap_required}
        assert required == {"access", "router", "caddy"}

    @pytest.mark.tier_b
    def test_non_required_set_is_workerbee_m2_and_the_observer(self):
        optional = {item.identity for item in SERVICE_FACTS if not item.bootstrap_required}
        assert optional == {"workerbee", "m2", "epoptis"}

    @pytest.mark.tier_b
    def test_identities_are_unique(self):
        identities = [item.identity for item in SERVICE_FACTS]
        assert len(identities) == len(set(identities))

    @pytest.mark.tier_b
    def test_every_declared_reference_names_a_managed_service(self):
        for item in SERVICE_FACTS:
            for name in (*item.depends_on, *item.startup_evidence.evidence_requires):
                assert name in MANAGED


class TestDeclaredContract:
    @pytest.mark.tier_b
    @pytest.mark.parametrize(
        ("identity", "port_path", "evidence_suffix"),
        [
            ("access", "services.access.port", "/health"),
            ("router", "services.router.port", "/api/health"),
            ("workerbee", "services.workerbee.port", "/health"),
            ("m2", "services.m2.port", "/health"),
            ("caddy", "services.caddy.port", "/"),
            # Derived, not configured: Os port + 820 (BL-192 AP-8).
            ("epoptis", "_epoptis.port", "/health"),
        ],
    )
    def test_port_and_evidence_target(self, identity, port_path, evidence_suffix):
        fact = fact_for(identity)
        assert fact.port == port_path
        assert fact.startup_evidence.target.endswith(evidence_suffix)

    @pytest.mark.tier_b
    def test_only_caddy_and_the_observer_launch_an_executable(self):
        executables = [
            item.identity
            for item in SERVICE_FACTS
            if item.launch.kind is LaunchKind.EXECUTABLE
        ]
        assert executables == ["caddy", "epoptis"]

    @pytest.mark.tier_b
    def test_no_managed_service_uses_proxied_evidence(self):
        proxied = [
            item.identity
            for item in SERVICE_FACTS
            if item.startup_evidence.kind is EvidenceKind.PROXIED_URL
        ]
        assert proxied == []

    @pytest.mark.tier_b
    def test_caddy_evidence_is_the_workbench_root_with_no_backend_prerequisite(self):
        caddy = fact_for("caddy")
        assert caddy.depends_on == ()
        assert caddy.startup_evidence.kind is EvidenceKind.URL
        assert caddy.startup_evidence.target == WORKBENCH_UI
        assert caddy.startup_evidence.evidence_requires == ()

    def test_access_keeps_independent_health_evidence(self):
        access = fact_for("access")
        assert access.bootstrap_required is True
        assert access.startup_evidence.kind is EvidenceKind.URL
        assert access.startup_evidence.target.endswith("/health")
        assert access.startup_evidence.evidence_requires == ()

    @pytest.mark.tier_b
    def test_only_the_services_that_need_env_declare_it(self):
        # Caddy dereferences its keys in the Caddyfile. Router connectivity is
        # now carried by the typed static config snapshot, not process ENV.
        declaring = {item.identity for item in SERVICE_FACTS if item.env_requirements}
        assert declaring == {"caddy"}

    @pytest.mark.tier_b
    def test_router_declares_no_connectivity_env_transport(self):
        assert fact_for("router").env_requirements == ()

    def test_caddy_env_requirements_are_the_caddyfile_keys(self):
        assert set(fact_for("caddy").env_requirements) == {
            "GEPETTO_ACCESS_HOST",
            "GEPETTO_ACCESS_PORT",
            "GEPETTO_CADDY_HOST",
            "GEPETTO_CADDY_PORT",
            "GEPETTO_M2_HOST",
            "GEPETTO_M2_PORT",
            "GEPETTO_ROUTER_HOST",
            "GEPETTO_ROUTER_PORT",
            "GEPETTO_UI_ROOT",
        }

    def test_caddyfile_placeholders_are_exactly_the_exported_caddy_env(self):
        """BL-160 AP-3 (F160-03): the Caddyfile dereferences exactly the keys
        the campaign exports -- a placeholder nobody exports reaches Caddy as an
        empty string, an exported key nobody reads is a stale contract."""
        text = CADDYFILE.read_text(encoding="utf-8")
        # Comments are prose (the header names keys); only directives dereference.
        directives = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
        placeholders = set(re.findall(r"\{\$(GEPETTO_[A-Z0-9_]+)\}", directives))
        assert placeholders == set(_CADDY_ENV)
        assert len(_CADDY_ENV) == len(set(_CADDY_ENV))

    @pytest.mark.tier_b
    def test_caddy_runs_from_its_binary_directory_others_from_repo_root(self):
        assert fact_for("caddy").cwd is CwdAnchor.LAUNCH_TARGET_DIR
        for identity in MANAGED - {"caddy"}:
            assert fact_for(identity).cwd is CwdAnchor.REPO_ROOT

    @pytest.mark.tier_b
    def test_every_service_declares_an_owner_signature(self):
        for item in SERVICE_FACTS:
            assert item.launch.owner_signature

    @pytest.mark.tier_b
    def test_fact_for_rejects_an_unknown_identity(self):
        with pytest.raises(KeyError):
            fact_for("tunnel")

    @pytest.mark.tier_b
    def test_every_managed_service_declares_a_tcp_lifecycle_resource(self):
        for item in SERVICE_FACTS:
            assert item.lifecycle.resource_kind is LifecycleResourceKind.TCP_LISTENER

    @pytest.mark.tier_b
    def test_heavy_ollama_and_device_agent_are_not_in_service_facts(self):
        known = set(managed_identities())
        assert not known & {"heavy", "ollama", "device-agent", "spark"}


@pytest.mark.tier_b
class TestValidation:
    @pytest.mark.parametrize(("build", "refusal"), [
        pytest.param(lambda: LaunchSpec(kind=LaunchKind.PYTHON_MODULE, target="x"), "owner_signature",
                     id="launch-spec-without-owner-signature"),
        pytest.param(lambda: StartupEvidence(kind=EvidenceKind.URL, target="http://x/health",
                                             evidence_requires=("access",)), "proxied",
                     id="non-proxied-evidence-with-requirements"),
        pytest.param(lambda: _service_fact(depends_on=("s",)), "itself", id="depends-on-itself"),
        pytest.param(lambda: _service_fact(evidence=StartupEvidence(
            kind=EvidenceKind.PROXIED_URL, target="http://x", evidence_requires=("s",))), "itself",
                     id="evidence-requires-its-own-service"),
        pytest.param(lambda: _service_fact(depends_on=("a", "a")), "duplicates", id="duplicate-dependencies"),
    ])
    def test_a_malformed_fact_is_refused(self, build, refusal):
        with pytest.raises(ValueError, match=refusal):
            build()

    def test_facts_are_frozen(self):
        from dataclasses import FrozenInstanceError

        with pytest.raises(FrozenInstanceError):
            fact_for("access").bootstrap_required = False  # type: ignore[misc]


@pytest.mark.tier_b
class TestPlaceholders:
    def test_resolution_substitutes_every_reference(self):
        resolved = resolve_placeholders(
            "http://{services.m2.host}:{services.m2.port}/health", make_context()
        )
        assert resolved == "http://127.0.0.1:8200/health"

    def test_unknown_path_raises(self):
        with pytest.raises(KeyError):
            resolve_placeholders("{services.nope.port}", make_context())

    def test_text_without_placeholders_is_returned_unchanged(self):
        assert resolve_placeholders("run", make_context()) == "run"

    def test_placeholder_paths_lists_references_in_order(self):
        assert placeholder_paths("{a.b}/{c}") == ("a.b", "c")

    def test_derived_launch_anchors_are_resolvable(self):
        assert resolve_placeholders("{_repo_root}", make_context()) == r"D:\repo"


def _service_fact(*, depends_on=(), evidence=None) -> ServiceFact:
    return ServiceFact(
        identity="s",
        launch=LaunchSpec(kind=LaunchKind.PYTHON_MODULE, target="m", owner_signature="-m m"),
        cwd=CwdAnchor.REPO_ROOT,
        port="services.s.port",
        startup_evidence=evidence
        or StartupEvidence(kind=EvidenceKind.URL, target="http://x/health"),
        bootstrap_required=True,
        depends_on=depends_on,
    )


def test_the_observer_port_offset_is_the_observer_s_port_contract():
    """The Observer port MainHost derives (Caddy + offset) is the one the
    Observer listens on: `port_contract.rs` writes the offset once."""
    rust = (
        Path(__file__).resolve().parents[3] / "Epoptis" / "observer" / "src" / "port_contract.rs"
    ).read_text(encoding="utf-8")
    declared = re.findall(r"pub const OS_PORT_OFFSET: u16 = (\d+);", rust)
    assert declared == [str(EPOPTIS_PORT_OFFSET)]
