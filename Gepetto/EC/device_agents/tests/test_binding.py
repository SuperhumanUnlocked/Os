# ---
# Header_Standard: "V1.4"
# Title: "Binding + Unit Template Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/tests/test_binding.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Review"
# Status: "Active"
# Summary: "Tests for the deployment binding loader (happy, defaults applied, each mandatory-missing named error, unknown target, missing file) and systemd unit rendering (full render, no brace residue, exact env lines)."
# DocID: "da-test-binding-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.DeviceAgents"
# DependsOn:
#   - "pip:pytest"
#   - "pip:pyyaml"
# ---
import pytest
import yaml

from Gepetto.EC.device_agents.deploy.binding import BindingError, load_binding
from Gepetto.EC.device_agents.deploy.unit import SERVICE_NAME, render_unit

_VALID = {
    "target_type": "dgx_spark", "host": "spark-1", "ssh_user": "gep",
    "client_id": "internal_2", "agent_id": "a_i2",
    "device_id": "dev-xyz", "device_name": "spark-1",
    "uv_bin": "/home/gepetto/.local/bin/uv",
}
_MANDATORY = ["target_type", "host", "ssh_user", "client_id", "agent_id", "device_id", "device_name", "uv_bin"]


def _write(tmp_path, targets):
    p = tmp_path / "deployment_targets.local.yaml"
    p.write_text(yaml.safe_dump(targets), encoding="utf-8")
    return p


# === binding ===

def test_binding_happy(tmp_path):
    p = _write(tmp_path, {"spark": {**_VALID, "service_user": "svc", "service_group": "grp"}})
    b = load_binding("spark", path=p)
    assert b.host == "spark-1" and b.ssh_user == "gep"
    assert b.service_user == "svc" and b.service_group == "grp"
    assert b.client_id == "internal_2" and b.device_id == "dev-xyz"
    assert b.uv_bin == "/home/gepetto/.local/bin/uv"
    assert b.defaults_applied == []


def test_binding_defaults_applied(tmp_path):
    p = _write(tmp_path, {"spark": dict(_VALID)})  # no service_user/group
    b = load_binding("spark", path=p)
    assert b.service_user == "gep"   # <- ssh_user
    assert b.service_group == "gep"  # <- service_user
    assert len(b.defaults_applied) == 2


@pytest.mark.parametrize("field", _MANDATORY)
def test_binding_missing_mandatory_named(tmp_path, field):
    entry = dict(_VALID)
    del entry[field]
    p = _write(tmp_path, {"spark": entry})
    with pytest.raises(BindingError) as ei:
        load_binding("spark", path=p)
    assert field in str(ei.value)


def test_binding_unknown_target(tmp_path):
    p = _write(tmp_path, {"spark": dict(_VALID)})
    with pytest.raises(BindingError) as ei:
        load_binding("nope", path=p)
    assert "unknown target" in str(ei.value)


def test_binding_missing_file(tmp_path):
    with pytest.raises(BindingError) as ei:
        load_binding("spark", path=tmp_path / "absent.yaml")
    assert "not found" in str(ei.value)


# === unit template ===

def test_render_unit_full():
    out = render_unit({
        "service_user": "gep", "service_group": "gg",
        "agent_root": "/opt/gepetto/device-agent", "profiles_root": "/opt/gepetto/profiles",
        "bind_host": "0.0.0.0", "port": 8000,
    })
    assert "{" not in out and "}" not in out          # zero unrendered placeholders
    assert "User=gep" in out and "Group=gg" in out
    assert "WorkingDirectory=/opt/gepetto/device-agent/current" in out
    assert "Environment=GEPETTO_SPECS_DIR=/opt/gepetto/profiles/current/specs" in out
    assert "Environment=GEPETTO_SCRIPTS_DIR=/opt/gepetto/profiles/current/scripts" in out
    assert "Environment=GEPETTO_IDENTITY_FILE=/opt/gepetto/device-agent/config/identity.json" in out
    assert "--host 0.0.0.0 --port 8000 --loop $GEPETTO_LOOP" in out  # unbraced survives format_map
    assert "Environment=GEPETTO_LOOP=auto" in out
    assert "EnvironmentFile=-/opt/gepetto/device-agent/config/agent.env" in out  # leading - = optional
    assert "UnsetEnvironment=PYTHONASYNCIODEBUG" in out
    assert "current/venv/bin/uvicorn" in out                          # venv path unchanged
    assert "WantedBy=multi-user.target" in out


def test_render_unit_missing_key_raises():
    with pytest.raises(KeyError):
        render_unit({"service_user": "x"})  # other placeholders absent


def test_service_name_fixed():
    assert SERVICE_NAME == "gepetto-device-agent"  # C-12
