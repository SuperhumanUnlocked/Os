# ---
# Header_Standard: "V1.4"
# Title: "Policy Engine Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Policy.PolicyEngine.Tests"
# FilePath: "Gepetto/M2/policy/tests/test_policy_engine.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for PolicyEngine (BL-046 Slice 1 C-1). Covers MKStore-backed
#   client resolution, policy_role-keyed zone lookup, 3-way return values,
#   require_confirmation elevation, NULL guards, append→write collapse.
# Version: "2.0.0"
# DocID: "acc1100002e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Policy.PolicyEngine"
#   - "Gepetto.MK.Governance.Store"
#   - "Gepetto.MK.Governance.Models"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

"""Policy Engine Unit Tests (BL-046 Slice 1 C-1)

Test groups:
  - Zone matching: exact / prefix / longest / priority / default / case
  - Policy evaluation per policy_role: external / local_remote / admin
  - NULL guards: unknown client, unoccupied slot, NULL policy_role
  - require_confirmation elevation: flag True → allow, flag False → keep
  - Action mapping: granular actions → read|write, append collapse
  - 3-way return contract: only "allow" / "deny" / "require_confirmation"
  - Path normalization: backslashes + case
"""

from pathlib import Path
from typing import Iterable, Optional

import pytest

from Gepetto.M2.policy.policy_engine import PolicyEngine
from Gepetto.MK.governance.models import Client


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_client(
    client_id: str,
    *,
    display_name: Optional[str],
    policy_role: Optional[str],
    read_auto_approve: bool = False,
    write_auto_approve: bool = False,
    client_type: str = "external",
    workspace_root: Optional[str] = None,
) -> Client:
    """Build a Client snapshot with sensible C-1-test defaults."""
    return Client(
        client_id=client_id,
        display_name=display_name,
        client_type=client_type,
        policy_role=policy_role,
        visible_in_ui=True,
        active_profile_id=None,
        max_lines=0,
        max_bytes=0,
        allow_full_file=True,
        read_auto_approve=read_auto_approve,
        write_auto_approve=write_auto_approve,
        ollama_authorized=False,
        worker_authorized=False,
        governance_authorized=False,
        registry_authorized=False,
        description=None,
        workspace_root=workspace_root,
    )


class _FakeMKStore:
    """In-memory stand-in for MKStore — same get_client(client_id) contract."""

    def __init__(self, clients: Iterable[Client]):
        self._by_id = {c.client_id: c for c in clients}

    def get_client(self, client_id: str) -> Optional[Client]:
        return self._by_id.get(client_id)


@pytest.fixture
def test_zones():
    """Zone set covering allow / deny / require_confirmation per policy_role."""
    return [
        {
            "name": "status_file",
            "path_prefix": "workspace/Status.md",
            "priority": 100,
            "policies": {
                "external":     {"read": "allow", "write": "deny"},
                "local_remote": {"read": "allow", "write": "deny"},
                "admin":        {"read": "allow", "write": "allow"},
            },
        },
        {
            "name": "workspace_general",
            "path_prefix": "workspace/",
            "priority": 50,
            "policies": {
                "external":     {"read": "allow", "write": "require_confirmation"},
                "local_remote": {"read": "allow", "write": "require_confirmation"},
                "admin":        {"read": "allow", "write": "allow"},
            },
        },
        {
            "name": "code_protected",
            "path_prefix": "spark/router/app/",
            "priority": 100,
            "policies": {
                "external":     {"read": "allow", "write": "deny"},
                "local_remote": {"read": "allow", "write": "require_confirmation"},
                "admin":        {"read": "allow", "write": "allow"},
            },
        },
        {
            "name": "sensitive_read",
            "path_prefix": "workspace/secret/",
            "priority": 90,
            "policies": {
                "external":     {"read": "require_confirmation", "write": "deny"},
                "local_remote": {"read": "require_confirmation", "write": "deny"},
                "admin":        {"read": "allow", "write": "allow"},
            },
        },
        {
            "name": "default",
            "path_prefix": "",
            "priority": 0,
            "policies": {
                "external":     {"read": "require_confirmation", "write": "deny"},
                "local_remote": {"read": "allow", "write": "require_confirmation"},
                "admin":        {"read": "allow", "write": "allow"},
            },
        },
    ]


@pytest.fixture
def test_clients():
    """Client set covering: occupied per policy_role, flag combos, NULL slots."""
    return [
        # Occupied external slot — defaults: both flags False.
        _make_client(
            "external_1",
            display_name="Claude",
            policy_role="external",
            client_type="external",
        ),
        # Occupied external slot — both flags True (auto-approve).
        _make_client(
            "external_2",
            display_name="ChatGPT",
            policy_role="external",
            client_type="external",
            read_auto_approve=True,
            write_auto_approve=True,
        ),
        # Occupied local_remote — read auto only.
        _make_client(
            "internal_2",
            display_name="Spark",
            policy_role="local_remote",
            client_type="internal",
            read_auto_approve=True,
            write_auto_approve=False,
        ),
        # Occupied admin — both flags True (typical Gepetto_UI config).
        _make_client(
            "internal_0",
            display_name="Gepetto_UI",
            policy_role="admin",
            client_type="internal",
            read_auto_approve=True,
            write_auto_approve=True,
        ),
        # Unoccupied slot — display_name NULL (reserved slot, post-A-2 seed state).
        _make_client(
            "external_3",
            display_name=None,
            policy_role=None,
            client_type="external",
        ),
        # Occupied but unclassified — display_name set, policy_role NULL.
        # Synthetic case; shouldn't occur in live data but guarded by evaluate.
        _make_client(
            "internal_1",
            display_name="Placeholder",
            policy_role=None,
            client_type="internal",
        ),
    ]


@pytest.fixture
def mk_store(test_clients):
    return _FakeMKStore(test_clients)


@pytest.fixture
def policy_engine(test_zones, mk_store):
    return PolicyEngine(test_zones, mk_store, str(Path("D:/ai")))


# ---------------------------------------------------------------------------
# Zone matching (prefix / priority / case / default)
# ---------------------------------------------------------------------------


def test_zone_matching_exact(policy_engine):
    zone = policy_engine.get_zone_for_path("workspace/Status.md")
    assert zone is not None
    assert zone["name"] == "status_file"


def test_zone_matching_prefix(policy_engine):
    zone = policy_engine.get_zone_for_path("workspace/LOG.md")
    assert zone is not None
    assert zone["name"] == "workspace_general"


def test_zone_matching_longest_prefix(policy_engine):
    assert policy_engine.get_zone_for_path("workspace/Status.md")["name"] == "status_file"
    assert policy_engine.get_zone_for_path("workspace/other.md")["name"] == "workspace_general"


def test_zone_matching_priority(policy_engine):
    # Both status_file and code_protected carry priority 100.
    assert policy_engine.get_zone_for_path("workspace/Status.md")["priority"] == 100
    assert policy_engine.get_zone_for_path("spark/router/app/main.py")["priority"] == 100


def test_zone_matching_default(policy_engine):
    zone = policy_engine.get_zone_for_path("unknown/path/file.txt")
    assert zone is not None
    assert zone["name"] == "default"


def test_zone_matching_case_insensitive(policy_engine):
    assert policy_engine.get_zone_for_path("Workspace/master.md")["name"] == "workspace_general"
    assert policy_engine.get_zone_for_path("WORKSPACE/Status.md")["name"] == "status_file"
    # End-to-end case-mismatch behaves correctly.
    decision = policy_engine.evaluate("external_1", "write", "Workspace/master.md")
    # external write to workspace/ → zone require_confirmation, flag False → require_confirmation
    assert decision == "require_confirmation"


# ---------------------------------------------------------------------------
# Per-role policy evaluation
# ---------------------------------------------------------------------------


def test_external_read_allow(policy_engine):
    assert policy_engine.evaluate("external_1", "read", "workspace/Status.md") == "allow"


def test_external_write_deny(policy_engine):
    assert policy_engine.evaluate("external_1", "write", "workspace/Status.md") == "deny"


def test_external_write_require_confirmation_no_autoapprove(policy_engine):
    # Zone require_confirmation + write_auto_approve=False → propagate.
    assert policy_engine.evaluate("external_1", "write", "workspace/other.md") == "require_confirmation"


def test_external_write_elevates_when_autoapprove_set(policy_engine):
    # external_2 has write_auto_approve=True → require_confirmation → allow.
    assert policy_engine.evaluate("external_2", "write", "workspace/other.md") == "allow"


def test_local_read_allow(policy_engine):
    assert policy_engine.evaluate("internal_2", "read", "workspace/Status.md") == "allow"
    assert policy_engine.evaluate("internal_2", "read", "spark/router/app/main.py") == "allow"


def test_local_write_deny_status(policy_engine):
    assert policy_engine.evaluate("internal_2", "write", "workspace/Status.md") == "deny"


def test_local_write_require_confirmation_on_code(policy_engine):
    # internal_2: write_auto_approve=False → zone require_confirmation propagates.
    assert policy_engine.evaluate("internal_2", "write", "spark/router/app/main.py") == "require_confirmation"


def test_admin_full_access(policy_engine):
    assert policy_engine.evaluate("internal_0", "read", "workspace/Status.md") == "allow"
    assert policy_engine.evaluate("internal_0", "write", "workspace/Status.md") == "allow"
    assert policy_engine.evaluate("internal_0", "write", "workspace/any.md") == "allow"


# ---------------------------------------------------------------------------
# require_confirmation elevation — the Gemini-lock core
# ---------------------------------------------------------------------------


def test_read_rc_not_elevated_when_flag_false(policy_engine):
    # external_1.read_auto_approve=False, zone "sensitive_read" returns require_confirmation.
    assert policy_engine.evaluate("external_1", "read", "workspace/secret/doc.md") == "require_confirmation"


def test_read_rc_elevated_when_flag_true(policy_engine):
    # external_2.read_auto_approve=True → elevation triggers.
    assert policy_engine.evaluate("external_2", "read", "workspace/secret/doc.md") == "allow"


def test_write_rc_not_elevated_when_flag_false(policy_engine):
    # internal_2.write_auto_approve=False on require_confirmation zone → keep.
    assert policy_engine.evaluate("internal_2", "write", "spark/router/app/main.py") == "require_confirmation"


def test_write_rc_elevated_when_flag_true(policy_engine):
    # external_2.write_auto_approve=True → elevate on require_confirmation zone.
    assert policy_engine.evaluate("external_2", "write", "workspace/other.md") == "allow"


def test_elevation_does_not_upgrade_deny(policy_engine):
    # external_2 has both flags True, but zone deny is terminal.
    assert policy_engine.evaluate("external_2", "write", "workspace/Status.md") == "deny"


def test_elevation_does_not_downgrade_allow(policy_engine):
    # external_1 has both flags False; zone allow stays allow.
    assert policy_engine.evaluate("external_1", "read", "workspace/Status.md") == "allow"


# ---------------------------------------------------------------------------
# NULL guards — unoccupied / unclassified slots
# ---------------------------------------------------------------------------


def test_unknown_client_denied(policy_engine):
    assert policy_engine.evaluate("bogus_client", "read", "workspace/Status.md") == "deny"


def test_unoccupied_slot_denied(policy_engine):
    # external_3: display_name=None → reserved slot, no identity to evaluate.
    assert policy_engine.evaluate("external_3", "read", "workspace/Status.md") == "deny"
    assert policy_engine.evaluate("external_3", "write", "workspace/other.md") == "deny"


def test_null_policy_role_denied(policy_engine):
    # internal_1: display_name set but policy_role=None → no zone key → deny.
    assert policy_engine.evaluate("internal_1", "read", "workspace/Status.md") == "deny"


def test_no_matching_zone_denied(test_zones, mk_store):
    """If no zone matches (default removed), evaluate returns deny."""
    zones_no_default = [z for z in test_zones if z["name"] != "default"]
    engine = PolicyEngine(zones_no_default, mk_store, "D:/ai")
    assert engine.evaluate("external_1", "read", "completely/unrelated/path.txt") == "deny"


# ---------------------------------------------------------------------------
# Action mapping — including append→write collapse
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("action", [
    "read", "read_preview", "read_tail", "read_range",
    "list", "tree", "search_content",
])
def test_read_family_maps_to_read(policy_engine, action):
    # workspace/Status.md: external read = allow.
    assert policy_engine.evaluate("external_1", action, "workspace/Status.md") == "allow"


@pytest.mark.parametrize("action", ["write", "edit", "delete", "append"])
def test_write_family_maps_to_write(policy_engine, action):
    # workspace/Status.md: external write = deny for all write-family actions.
    assert policy_engine.evaluate("external_1", action, "workspace/Status.md") == "deny"


def test_append_collapses_into_write_on_require_confirmation_zone(policy_engine):
    # Design-lock: append uses the write-family zone cell (write, not append).
    # workspace/ external write = require_confirmation; append must match that.
    assert policy_engine.evaluate("external_1", "append", "workspace/LOG.md") == "require_confirmation"


def test_append_elevation_uses_write_auto_approve(policy_engine):
    # external_2.write_auto_approve=True — append elevates like write.
    assert policy_engine.evaluate("external_2", "append", "workspace/LOG.md") == "allow"


def test_unknown_action_denied(policy_engine):
    assert policy_engine.evaluate("external_1", "exfiltrate", "workspace/Status.md") == "deny"


# ---------------------------------------------------------------------------
# 3-way return contract
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "client_id,action,path",
    [
        ("external_1", "read",  "workspace/Status.md"),        # allow
        ("external_1", "write", "workspace/Status.md"),        # deny
        ("external_1", "write", "workspace/other.md"),         # require_confirmation
        ("external_2", "read",  "workspace/secret/doc.md"),    # elevated → allow
        ("bogus",      "read",  "workspace/Status.md"),        # deny
    ],
)
def test_return_value_in_allowed_set(policy_engine, client_id, action, path):
    decision = policy_engine.evaluate(client_id, action, path)
    assert decision in {"allow", "deny", "require_confirmation"}


# ---------------------------------------------------------------------------
# Path normalization
# ---------------------------------------------------------------------------


def test_path_normalization_backslashes(policy_engine):
    decision_bs = policy_engine.evaluate("external_1", "read", "workspace\\Status.md")
    decision_fs = policy_engine.evaluate("external_1", "read", "workspace/Status.md")
    assert decision_bs == decision_fs == "allow"


def test_default_zone_catches_unknown_paths(policy_engine):
    # external_1: default zone read = require_confirmation, flag False → propagate.
    assert policy_engine.evaluate("external_1", "read", "random/unknown/path.txt") == "require_confirmation"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
