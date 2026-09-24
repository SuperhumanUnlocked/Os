# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Service Facts Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Tests.Facts"
# FilePath: "Gepetto/EC/bootstrap/tests/test_facts.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for the D3 facts slice: the managed set matches D6, the declared
#   per-service contract (ports, evidence kinds, required flags, depends_on vs
#   evidence_requires) holds, the dataclasses reject malformed facts, and the
#   placeholder resolver never substitutes silently.
# DocID: "ec-bootstrap-test-facts-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Bootstrap.Facts"
# DependsOn:
#   - "pip:pytest"
# ---

from __future__ import annotations

import re
from pathlib import Path

import pytest

from Gepetto.EC.bootstrap.facts import (
    _CADDY_ENV,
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

MANAGED = {"access", "router", "workerbee", "m2", "caddy"}
CADDYFILE = Path(__file__).resolve().parents[2] / "caddy" / "Caddyfile"


class TestManagedSet:
    def test_managed_scope_is_exactly_the_five_launcher_started_services(self):
        # D6: tunnel and MCP stdio adapters are explicitly out of scope (P7).
        assert {item.identity for item in SERVICE_FACTS} == MANAGED

    def test_required_set_is_access_router_caddy(self):
        required = {item.identity for item in SERVICE_FACTS if item.bootstrap_required}
        assert required == {"access", "router", "caddy"}

    def test_non_required_set_is_workerbee_and_m2(self):
        optional = {item.identity for item in SERVICE_FACTS if not item.bootstrap_required}
        assert optional == {"workerbee", "m2"}

    def test_identities_are_unique(self):
        identities = [item.identity for item in SERVICE_FACTS]
        assert len(identities) == len(set(identities))

    def test_every_declared_reference_names_a_managed_service(self):
        for item in SERVICE_FACTS:
            for name in (*item.depends_on, *item.startup_evidence.evidence_requires):
                assert name in MANAGED


class TestDeclaredContract:
    @pytest.mark.parametrize(
        ("identity", "port_path", "evidence_suffix"),
        [
            ("access", "services.access.port", "/health"),
            ("router", "services.router.port", "/api/health"),
            ("workerbee", "services.workerbee.port", "/health"),
            ("m2", "services.m2.port", "/health"),
            ("caddy", "services.caddy.port", "/"),
        ],
    )
    def test_port_and_evidence_target(self, identity, port_path, evidence_suffix):
        fact = fact_for(identity)
        assert fact.port == port_path
        assert fact.startup_evidence.target.endswith(evidence_suffix)

    def test_only_caddy_launches_an_executable(self):
        executables = [
            item.identity
            for item in SERVICE_FACTS
            if item.launch.kind is LaunchKind.EXECUTABLE
        ]
        assert executables == ["caddy"]

    def test_no_managed_service_uses_proxied_evidence(self):
        proxied = [
            item.identity
            for item in SERVICE_FACTS
            if item.startup_evidence.kind is EvidenceKind.PROXIED_URL
        ]
        assert proxied == []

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

    def test_only_the_services_that_need_env_declare_it(self):
        # Caddy dereferences its keys in the Caddyfile. Router connectivity is
        # now carried by the typed static config snapshot, not process ENV.
        declaring = {item.identity for item in SERVICE_FACTS if item.env_requirements}
        assert declaring == {"caddy"}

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

    def test_caddy_runs_from_its_binary_directory_others_from_repo_root(self):
        assert fact_for("caddy").cwd is CwdAnchor.LAUNCH_TARGET_DIR
        for identity in MANAGED - {"caddy"}:
            assert fact_for(identity).cwd is CwdAnchor.REPO_ROOT

    def test_every_service_declares_an_owner_signature(self):
        for item in SERVICE_FACTS:
            assert item.launch.owner_signature

    def test_fact_for_rejects_an_unknown_identity(self):
        with pytest.raises(KeyError):
            fact_for("tunnel")

    def test_managed_identities_are_the_five_workbench_services(self):
        assert managed_identities() == (
            "access",
            "router",
            "workerbee",
            "m2",
            "caddy",
        )

    def test_every_managed_service_declares_a_tcp_lifecycle_resource(self):
        for item in SERVICE_FACTS:
            assert item.lifecycle.resource_kind is LifecycleResourceKind.TCP_LISTENER

    def test_heavy_ollama_and_device_agent_are_not_in_service_facts(self):
        known = set(managed_identities())
        assert not known & {"heavy", "ollama", "device-agent", "spark"}


class TestValidation:
    def test_launch_spec_requires_an_owner_signature(self):
        with pytest.raises(ValueError, match="owner_signature"):
            LaunchSpec(kind=LaunchKind.PYTHON_MODULE, target="x")

    def test_non_proxied_evidence_may_not_declare_requirements(self):
        with pytest.raises(ValueError, match="proxied"):
            StartupEvidence(
                kind=EvidenceKind.URL, target="http://x/health", evidence_requires=("access",)
            )

    def test_service_may_not_depend_on_itself(self):
        with pytest.raises(ValueError, match="itself"):
            _service_fact(depends_on=("s",))

    def test_evidence_may_not_require_its_own_service(self):
        with pytest.raises(ValueError, match="itself"):
            _service_fact(
                evidence=StartupEvidence(
                    kind=EvidenceKind.PROXIED_URL, target="http://x", evidence_requires=("s",)
                )
            )

    def test_duplicate_dependencies_are_rejected(self):
        with pytest.raises(ValueError, match="duplicates"):
            _service_fact(depends_on=("a", "a"))

    def test_facts_are_frozen(self):
        from dataclasses import FrozenInstanceError

        with pytest.raises(FrozenInstanceError):
            fact_for("access").bootstrap_required = False  # type: ignore[misc]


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
