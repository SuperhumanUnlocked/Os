import pytest
import yaml
from yaml.constructor import ConstructorError

from os_organism.EC.device_agents.deploy import binding as binding_mod
from os_organism.EC.device_agents.deploy.binding import (
    BindingError,
    list_bindings,
    load_binding,
    load_target_manifest,
)
from os_organism.EC.device_agents.deploy.unit import render_unit

_VALID = {
    "target_type": "dgx_spark", "host": "spark-1", "ssh_user": "gep",
    "client_id": "internal_2", "agent_id": "a_i2",
    "device_id": "dev-xyz", "device_name": "spark-1",
    "uv_bin": "/home/gepetto/.local/bin/uv",
}
_MANDATORY = ["target_type", "host", "ssh_user", "client_id", "agent_id", "device_id", "device_name", "uv_bin"]


def _write(tmp_path, targets):
    p = tmp_path / "deployment_targets.yaml"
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


# An enumeration must not yield a Binding a direct load would refuse, so both
# entry points meet every refusal.
_ENTRY_POINTS = {
    "load": lambda path: load_binding("spark", path=path),
    "list": lambda path: list_bindings(path=path),
}


@pytest.mark.parametrize("entry_point", sorted(_ENTRY_POINTS))
@pytest.mark.parametrize("field", _MANDATORY)
def test_binding_missing_mandatory_named(tmp_path, field, entry_point):
    entry = dict(_VALID)
    del entry[field]
    p = _write(tmp_path, {"spark": entry})
    with pytest.raises(BindingError) as ei:
        _ENTRY_POINTS[entry_point](p)
    assert field in str(ei.value)


def test_binding_unknown_target(tmp_path):
    p = _write(tmp_path, {"spark": dict(_VALID)})
    with pytest.raises(BindingError) as ei:
        load_binding("nope", path=p)
    assert "unknown target" in str(ei.value)


@pytest.mark.parametrize("entry_point", sorted(_ENTRY_POINTS))
def test_binding_missing_file(tmp_path, entry_point):
    with pytest.raises(BindingError) as ei:
        _ENTRY_POINTS[entry_point](tmp_path / "absent.yaml")
    assert "not found" in str(ei.value)


# === enumeration (BL-050 AP-3) ===

_SECOND = {
    "target_type": "dgx_spark", "host": "spark-2", "ssh_user": "gep",
    "client_id": "internal_3", "agent_id": "a_i3",
    "device_id": "dev-abc", "device_name": "spark-2",
    "uv_bin": "/home/gepetto/.local/bin/uv",
}


def test_list_bindings_keys_by_client_id(tmp_path):
    """Keyed by client_id, not by target name: the callers start from a client
    identity observed in the registry, and the target name is a local label."""
    p = _write(tmp_path, {"spark": dict(_VALID), "spark2": dict(_SECOND)})
    got = list_bindings(path=p)
    assert sorted(got) == ["internal_2", "internal_3"]
    assert got["internal_2"].name == "spark"      # target name survives on the value
    assert got["internal_3"].host == "spark-2"


def test_list_bindings_empty_file(tmp_path):
    p = _write(tmp_path, {})
    assert list_bindings(path=p) == {}


def test_list_bindings_rejects_duplicate_client_id(tmp_path):
    """Two deployments claiming one client is a provisioning fault the operator
    must see. Last-wins would silently drop one of them — and dropping the one
    a reconciler was about to act on is the failure that costs a device."""
    p = _write(tmp_path, {"spark": dict(_VALID), "clone": dict(_VALID)})
    with pytest.raises(BindingError) as ei:
        list_bindings(path=p)
    message = str(ei.value)
    assert "duplicate client_id" in message and "internal_2" in message
    assert "spark" in message and "clone" in message   # both claimants named


def test_list_bindings_applies_the_same_defaults_as_load(tmp_path):
    p = _write(tmp_path, {"spark": dict(_VALID)})
    enumerated = list_bindings(path=p)["internal_2"]
    assert enumerated == load_binding("spark", path=p)


@pytest.mark.os_organism_proof("persistence.managed_database_lifecycle.wiring.device_agents")
def test_both_entry_points_default_to_the_state_root(tmp_path, monkeypatch):
    """BL-050 AP-3: the binding file is operator state on paths.data_dir, not a
    source artifact beside the device-agent code. Both entry points resolve the
    same default, so an enumeration and a load can never read different files.
    """
    from os_organism.persistence import state_root

    assert binding_mod._DEFAULT_BINDING_PATH is None   # slot empty -> resolver
    assert (
        binding_mod._resolve_binding_path()
        == state_root.deployment_binding_path()
        == state_root.resolve_state_root() / "deployment_targets.yaml"
    )

    p = _write(tmp_path, {"spark": dict(_VALID)})
    monkeypatch.setattr(binding_mod, "_DEFAULT_BINDING_PATH", p)
    assert load_binding("spark").client_id == "internal_2"
    assert sorted(list_bindings()) == ["internal_2"]


# === unit template ===

def test_render_unit_full():
    out = render_unit({
        "service_user": "gep", "service_group": "gg",
        "agent_root": "/opt/os_organism/device-agent", "profiles_root": "/opt/os_organism/profiles",
        "bind_host": "0.0.0.0", "port": 8000,
    })
    assert "{" not in out and "}" not in out          # zero unrendered placeholders
    assert "User=gep" in out and "Group=gg" in out
    assert "WorkingDirectory=/opt/os_organism/device-agent/current" in out
    assert "Environment=OS_ORGANISM_SPECS_DIR=/opt/os_organism/profiles/current/specs" in out
    assert "Environment=OS_ORGANISM_SCRIPTS_DIR=/opt/os_organism/profiles/current/scripts" in out
    assert "Environment=OS_ORGANISM_IDENTITY_FILE=/opt/os_organism/device-agent/config/identity.json" in out
    assert "--host 0.0.0.0 --port 8000 --loop $OS_ORGANISM_LOOP" in out  # unbraced survives format_map
    assert "Environment=OS_ORGANISM_LOOP=auto" in out
    assert "EnvironmentFile=-/opt/os_organism/device-agent/config/agent.env" in out  # leading - = optional
    assert "UnsetEnvironment=PYTHONASYNCIODEBUG" in out
    assert "current/venv/bin/uvicorn" in out                          # venv path unchanged
    assert "WantedBy=multi-user.target" in out


def test_render_unit_missing_key_raises():
    with pytest.raises(KeyError):
        render_unit({"service_user": "x"})  # other placeholders absent


# === BL-149 AP-3: a duplicate key is refused, not resolved ===

def test_duplicate_target_name_no_longer_hides_a_client_id_collision(tmp_path):
    """Owner semantics: raise. This is the guard-bypass the strict loader closes.

    `list_bindings` refuses two targets claiming one `client_id`, but it
    iterates the parsed mapping — so two blocks sharing a target name collapsed
    to one before that guard could ever see the collision, and the surviving
    block silently won.
    """
    p = tmp_path / "deployment_targets.yaml"
    p.write_text(
        "spark:\n"
        "  target_type: dgx_spark\n"
        "  host: 10.0.0.1\n"
        "  ssh_user: gep\n"
        "  client_id: internal_2\n"
        "  agent_id: a_i2\n"
        "  device_id: dev-xyz\n"
        "  device_name: spark-1\n"
        "  uv_bin: /usr/bin/uv\n"
        "spark:\n"
        "  target_type: dgx_spark\n"
        "  host: 10.0.0.99\n"
        "  ssh_user: gep\n"
        "  client_id: internal_2\n"
        "  agent_id: a_i2\n"
        "  device_id: dev-xyz\n"
        "  device_name: spark-1\n"
        "  uv_bin: /usr/bin/uv\n",
        encoding="utf-8",
    )

    # The old behaviour: one target survives, the guard never fires, and the
    # deployment quietly points at the wrong host.
    silent = yaml.safe_load(p.read_text(encoding="utf-8"))
    assert list(silent) == ["spark"] and silent["spark"]["host"] == "10.0.0.99"

    with pytest.raises(ConstructorError, match="duplicate key 'spark'"):
        list_bindings(path=p)
    with pytest.raises(ConstructorError, match="duplicate key 'spark'"):
        load_binding("spark", path=p)


def test_duplicate_field_inside_one_target_is_refused(tmp_path):
    """A repeated `host` silently retargets a deployment. It must not parse."""
    entry = dict(_VALID)
    p = tmp_path / "deployment_targets.yaml"
    p.write_text(
        yaml.safe_dump({"spark": entry}).rstrip("\n") + "\n  host: 10.0.0.99\n",
        encoding="utf-8",
    )

    with pytest.raises(ConstructorError, match="duplicate key 'host'"):
        load_binding("spark", path=p)


def test_load_target_manifest_refuses_a_duplicate_key(tmp_path, monkeypatch):
    """The target-type manifest is read strictly too, with no wrapper."""
    tt = tmp_path / "targets" / "dgx_spark"
    tt.mkdir(parents=True)
    (tt / "manifest.yaml").write_text(
        "platform: linux\nplatform: windows\ntarget_type: dgx_spark\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(binding_mod, "_DA_ROOT", tmp_path)

    with pytest.raises(ConstructorError, match="duplicate key 'platform'"):
        load_target_manifest("dgx_spark")


# === production gate: the state root (BL-203 F203-08) ===

def _active_release(prod):
    """A scratch active release: ``prod/releases/r1/release.json`` (a
    structurally valid manifest v1) and the ``prod/current`` junction on it."""
    import _winapi
    import json

    root = prod / "releases" / "r1"
    root.mkdir(parents=True)
    digest = "sha256:" + "a" * 64
    (root / "release.json").write_text(json.dumps({
        "schema_version": 1, "tag": "v2026.12.04", "commit": "0" * 40,
        "source_digest": digest, "tree_digest": digest, "lock_digest": digest,
        "python": "3.12.7", "uv_version": "0.9.0", "materializer_version": "1",
        "caddy": {"version": "2.8.4", "sha256": "d" * 64}, "venv_digest": digest,
        "rehearsal": False, "materialized_at": "2026-12-04T00:00:00Z",
    }), encoding="utf-8")
    _winapi.CreateJunction(str(root), str(prod / "current"))


@pytest.mark.parametrize("shape, refusal", [
    ("absent", "does not exist"),
    ("unmarked", "of its own"),
    ("invalid", "is invalid"),
    ("valid", None),
])
def test_production_refusal_requires_an_admitted_state_root(tmp_path, monkeypatch, shape, refusal):
    """The active production release deploys only from a state root that
    exists and carries a valid marker of its own -- an invalid marker included,
    which the release predicate alone let through."""
    from os_organism.persistence import state_root

    state = tmp_path / "prod-state"
    monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: state)
    prod = tmp_path / "prod"
    _active_release(prod)
    monkeypatch.setattr(state_root, "_code_root", lambda: prod / "current")
    if shape != "absent":
        state.mkdir()
    marker = state / state_root.PRODUCTIVE_MARKER_NAME
    if shape == "invalid":
        marker.write_text("{not json", encoding="utf-8")
    elif shape == "valid":
        marker.write_text(
            '{"kind": "gepetto.productive-state-root", "schema_version": 1}', encoding="utf-8")
    assert state_root.is_production_root()
    got = binding_mod.production_refusal()
    if refusal is None:
        assert got is None
    else:
        assert got.startswith(f"{binding_mod.UNMARKED_PRODUCTION_ROOT}: ")
        assert refusal in got and str(state) in got
        assert binding_mod.UNMARKED_PRODUCTION_ROOT == state_root.UNMARKED_PRODUCTION_ROOT
    assert not (shape == "absent" and state.exists())
