from __future__ import annotations

import json
from pathlib import Path

import pytest

from os_organism.MK.governance.topology_local import (
    DEFAULT_TOPOLOGY_PATH,
    TEMPLATE_TOPOLOGY_PATH,
    ClientTopology,
    TopologyFileError,
    load_client_topology,
    resolve_topology_path,
)

_VALID = {
    "version": 1,
    "clients": [
        {
            "client_id": "internal_2",
            "client_kind": "internal",
            "workspace_root": "D:\\Lab",
            "bindings": [
                {
                    "binding_kind": "ip_allowlist",
                    "binding_value": "192.168.50.197",
                    "status": "active",
                }
            ],
        }
    ],
}


def _write(path: Path, obj) -> Path:
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


@pytest.mark.tier_b
class TestShippedTemplate:
    def test_template_exists_and_tracked_path(self):
        assert TEMPLATE_TOPOLOGY_PATH.name == "client_topology.local.template.json"
        assert TEMPLATE_TOPOLOGY_PATH.exists()

    def test_template_is_bootstrap_only(self):
        """internal_0 loopback only -- no internal_2, no LAN IP, no anchors."""
        raw = json.loads(TEMPLATE_TOPOLOGY_PATH.read_text(encoding="utf-8"))
        assert raw["version"] == 1
        assert len(raw["clients"]) == 1
        c = raw["clients"][0]
        assert c["client_id"] == "internal_0"
        assert c["client_kind"] == "internal"
        assert c["workspace_root"] is None
        assert c["bindings"] == [
            {
                "binding_kind": "ip_allowlist",
                "binding_value": "127.0.0.1",
                "status": "active",
            }
        ]

    def test_template_parses_via_loader(self, tmp_path):
        """Missing live path + real template -> template_only bootstrap."""
        topo = load_client_topology(tmp_path / "absent.json")
        assert isinstance(topo, ClientTopology)
        assert topo.template_only is True
        assert topo.source_path == TEMPLATE_TOPOLOGY_PATH
        assert [c.client_id for c in topo.clients] == ["internal_0"]


@pytest.mark.tier_b
class TestLoadSemantics:
    def test_missing_live_is_non_fatal(self, tmp_path):
        topo = load_client_topology(tmp_path / "nope.json")
        assert topo.template_only is True  # did not raise

    def test_valid_live_file_parsed(self, tmp_path):
        live = _write(tmp_path / "client_topology.local.json", _VALID)
        topo = load_client_topology(live)
        assert topo.template_only is False
        assert topo.source_path == live
        assert topo.version == 1
        (c,) = topo.clients
        assert c.client_id == "internal_2"
        assert c.client_kind == "internal"
        assert c.workspace_root == "D:\\Lab"
        (b,) = c.bindings
        assert (b.binding_kind, b.binding_value, b.status) == (
            "ip_allowlist", "192.168.50.197", "active",
        )

    def test_null_workspace_root_allowed(self, tmp_path):
        obj = json.loads(json.dumps(_VALID))
        obj["clients"][0]["workspace_root"] = None
        live = _write(tmp_path / "t.json", obj)
        assert load_client_topology(live).clients[0].workspace_root is None

    def test_malformed_json_raises(self, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text("{ not json", encoding="utf-8")
        with pytest.raises(TopologyFileError, match="malformed JSON"):
            load_client_topology(bad)

    def test_missing_template_and_live_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            load_client_topology(
                tmp_path / "live.json", template_path=tmp_path / "tmpl.json"
            )


# Structural validation: shape + types only


@pytest.mark.tier_b
class TestStructuralValidation:
    def test_non_object_root_raises(self, tmp_path):
        with pytest.raises(TopologyFileError, match="root must be"):
            load_client_topology(_write(tmp_path / "t.json", [1, 2]))

    def test_bad_version_raises(self, tmp_path):
        with pytest.raises(TopologyFileError, match="version"):
            load_client_topology(
                _write(tmp_path / "t.json", {"version": "1", "clients": []})
            )

    def test_bool_version_rejected(self, tmp_path):
        """True is an int subclass -- must not pass as version."""
        with pytest.raises(TopologyFileError, match="version"):
            load_client_topology(
                _write(tmp_path / "t.json", {"version": True, "clients": []})
            )

    def test_clients_not_list_raises(self, tmp_path):
        with pytest.raises(TopologyFileError, match="'clients' must be a list"):
            load_client_topology(
                _write(tmp_path / "t.json", {"version": 1, "clients": {}})
            )

    def test_client_missing_id_raises(self, tmp_path):
        obj = {"version": 1, "clients": [
            {"client_kind": "internal", "bindings": []}]}
        with pytest.raises(TopologyFileError, match="client_id"):
            load_client_topology(_write(tmp_path / "t.json", obj))

    def test_binding_missing_field_raises(self, tmp_path):
        obj = {"version": 1, "clients": [{
            "client_id": "internal_2", "client_kind": "internal",
            "bindings": [{"binding_kind": "ip_allowlist", "status": "active"}],
        }]}
        with pytest.raises(TopologyFileError, match="binding_value"):
            load_client_topology(_write(tmp_path / "t.json", obj))

    def test_empty_clients_list_ok(self, tmp_path):
        """Active-only: zero declared clients is a valid (if bare) file."""
        live = _write(tmp_path / "t.json", {"version": 1, "clients": []})
        assert load_client_topology(live).clients == ()

    def test_does_not_validate_binding_values(self, tmp_path):
        """Loader is a parser, not a gate -- a bogus IP still parses."""
        obj = {"version": 1, "clients": [{
            "client_id": "internal_2", "client_kind": "internal",
            "workspace_root": None,
            "bindings": [{
                "binding_kind": "ip_allowlist",
                "binding_value": "not-an-ip",
                "status": "active",
            }],
        }]}
        topo = load_client_topology(_write(tmp_path / "t.json", obj))
        assert topo.clients[0].bindings[0].binding_value == "not-an-ip"

    def test_default_path_points_into_config_dir(self):
        assert DEFAULT_TOPOLOGY_PATH.name == "client_topology.local.json"
        assert DEFAULT_TOPOLOGY_PATH.parent.name == "config"


class TestInstanceDir:
    """BL-162 WO-1b: the live file follows OS_ORGANISM_INSTANCE_DIR; unset keeps it
    beside MK governance (the template never moves)."""

    def test_unset_keeps_the_mk_governance_config_dir(self, monkeypatch):
        monkeypatch.delenv("OS_ORGANISM_INSTANCE_DIR", raising=False)
        path = resolve_topology_path()
        assert path == TEMPLATE_TOPOLOGY_PATH.parent / "client_topology.local.json"
        assert path.parent.parent.name == "governance"

    def test_a_named_instance_dir_holds_the_live_file(self, monkeypatch, tmp_path):
        monkeypatch.setenv("OS_ORGANISM_INSTANCE_DIR", str(tmp_path))
        assert resolve_topology_path() == tmp_path / "client_topology.local.json"
        assert TEMPLATE_TOPOLOGY_PATH.parent.parent.name == "governance"

    def test_the_default_is_static_and_config_free(self):
        """Consumers bind it at their import: it must not depend on the env."""
        assert DEFAULT_TOPOLOGY_PATH == TEMPLATE_TOPOLOGY_PATH.parent / "client_topology.local.json"

    def test_loading_the_default_follows_the_instance_dir_at_call_time(
        self, monkeypatch, tmp_path
    ):
        _write(tmp_path / "client_topology.local.json", _VALID)
        monkeypatch.setenv("OS_ORGANISM_INSTANCE_DIR", str(tmp_path))
        topo = load_client_topology()                    # the default argument
        assert topo.source_path == tmp_path / "client_topology.local.json"
        assert topo.template_only is False

    def test_an_explicit_path_is_never_redirected(self, monkeypatch, tmp_path):
        explicit = _write(tmp_path / "mine.json", _VALID)
        monkeypatch.setenv("OS_ORGANISM_INSTANCE_DIR", str(tmp_path / "elsewhere"))
        assert load_client_topology(explicit).source_path == explicit

    def test_a_relative_instance_dir_is_refused(self, monkeypatch):
        from os_organism.config.errors import ConfigSourceError

        monkeypatch.setenv("OS_ORGANISM_INSTANCE_DIR", "relative/instance")
        with pytest.raises(ConfigSourceError, match="OS_ORGANISM_INSTANCE_DIR"):
            resolve_topology_path()


@pytest.mark.tier_b
class TestVisibilityField:
    """visible_in_ui parsing (BL-079 AP-2)."""

    def _one(self, tmp_path, **overrides):
        client = {"client_id": "internal_2", "client_kind": "internal",
                  "workspace_root": None,
                  "bindings": [{"binding_kind": "ip_allowlist",
                                "binding_value": "127.0.0.1", "status": "active"}]}
        client.update(overrides)
        topo = load_client_topology(
            _write(tmp_path / "t.json", {"version": 1, "clients": [client]})
        )
        return topo.clients[0]

    def test_absent_defaults_to_true(self, tmp_path):
        assert self._one(tmp_path).visible_in_ui is True

    def test_declared_false_preserved(self, tmp_path):
        assert self._one(tmp_path, visible_in_ui=False).visible_in_ui is False

    def test_declared_true_preserved(self, tmp_path):
        assert self._one(tmp_path, visible_in_ui=True).visible_in_ui is True

    def test_non_boolean_rejected(self, tmp_path):
        with pytest.raises(TopologyFileError, match="visible_in_ui must be a boolean"):
            self._one(tmp_path, visible_in_ui=1)   # int, not bool

    def test_shipped_template_declares_internal_0_hidden(self):
        """The bootstrap admin must be explicit-false in the tracked template."""
        topo = load_client_topology(TEMPLATE_TOPOLOGY_PATH.parent / "nonexistent.json")
        assert topo.template_only is True
        i0 = next(c for c in topo.clients if c.client_id == "internal_0")
        assert i0.visible_in_ui is False


@pytest.mark.tier_b
class TestDisplayNameField:
    """display_name parsing (BL-079 AP-3)."""

    def _one(self, tmp_path, **overrides):
        client = {"client_id": "internal_2", "client_kind": "internal",
                  "workspace_root": None,
                  "bindings": [{"binding_kind": "ip_allowlist",
                                "binding_value": "127.0.0.1", "status": "active"}]}
        client.update(overrides)
        topo = load_client_topology(
            _write(tmp_path / "t.json", {"version": 1, "clients": [client]})
        )
        return topo.clients[0]

    def test_absent_defaults_to_none(self, tmp_path):
        assert self._one(tmp_path).display_name is None

    def test_explicit_null_is_none(self, tmp_path):
        assert self._one(tmp_path, display_name=None).display_name is None

    def test_declared_string_preserved(self, tmp_path):
        assert self._one(tmp_path, display_name="Spark").display_name == "Spark"

    def test_empty_string_rejected(self, tmp_path):
        with pytest.raises(TopologyFileError, match="display_name must be"):
            self._one(tmp_path, display_name="")

    def test_non_string_rejected(self, tmp_path):
        with pytest.raises(TopologyFileError, match="display_name must be"):
            self._one(tmp_path, display_name=123)


@pytest.mark.tier_b
class TestDescriptionField:
    """description parsing (BL-079 AP-5x)."""

    def _one(self, tmp_path, **overrides):
        client = {"client_id": "internal_2", "client_kind": "internal",
                  "workspace_root": None,
                  "bindings": [{"binding_kind": "ip_allowlist",
                                "binding_value": "127.0.0.1", "status": "active"}]}
        client.update(overrides)
        topo = load_client_topology(
            _write(tmp_path / "t.json", {"version": 1, "clients": [client]})
        )
        return topo.clients[0]

    def test_absent_defaults_to_none(self, tmp_path):
        assert self._one(tmp_path).description is None

    def test_declared_string_preserved(self, tmp_path):
        assert self._one(tmp_path, description="Local LLMs").description == "Local LLMs"

    def test_empty_string_rejected(self, tmp_path):
        with pytest.raises(TopologyFileError, match="description must be"):
            self._one(tmp_path, description="")

    def test_non_string_rejected(self, tmp_path):
        with pytest.raises(TopologyFileError, match="description must be"):
            self._one(tmp_path, description=7)
