"""Functional own-code identity projection through the actual /api router.

Only isolated temporary manifests are read. No Router lifespan or live service
is started; the existing persistence _code_root seam supplies executing roots.
The classification itself is `persistence.state_root.own_release` (F205-48); the
Router's OpenAPI `info.version` and root `version` report its label.
"""

import json
import sys
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from os_organism.EC.router.api import routes
from os_organism.persistence import state_root


def manifest(*, tag="v1.8.0", rehearsal=False):
    return {
        "schema_version": 1, "tag": tag, "commit": "a" * 40,
        "source_digest": "sha256:" + "b" * 64,
        "tree_digest": "sha256:" + "c" * 64,
        "lock_digest": "sha256:" + "d" * 64,
        "python": "3.14.0", "uv_version": "0.9.0",
        "materializer_version": "1",
        "caddy": {"version": "2.8.4", "sha256": "e" * 64},
        "venv_digest": "sha256:" + "f" * 64,
        "rehearsal": rehearsal, "materialized_at": "2026-11-29T00:00:00Z",
    }


@pytest.fixture
def own_root(tmp_path, monkeypatch):
    root = tmp_path / "own"
    root.mkdir()
    # Existing helper seam: route must pass no root/configuration override.
    monkeypatch.setattr(state_root, "_code_root", lambda: root)
    assert not state_root._inside_vcs_tree(root)
    return root


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app) as value:
        yield value


def project(client, kind, tag=None, rehearsal=None):
    response = client.get("/api/release")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    # Exact equality also proves no paths, commits, digests or error details leak.
    assert response.json() == {"kind": kind, "tag": tag, "rehearsal": rehearsal}


@pytest.mark.parametrize("rehearsal", [False, True])
def test_release_is_own_code_despite_foreign_configuration(own_root, tmp_path, monkeypatch, client, rehearsal):
    from os_organism.config import loader

    foreign = tmp_path / "foreign"
    (foreign / "config").mkdir(parents=True)
    (foreign / "config" / "runtime.json").write_text("{}", encoding="utf-8")
    (foreign / "release.json").write_text(json.dumps(manifest(tag="foreign")), encoding="utf-8")
    monkeypatch.setenv("OS_ORGANISM_ROOT", str(foreign))
    assert loader.resolve_bundle_root() == foreign.resolve()
    tag = " custom-release+exact "
    path = own_root / "release.json"
    path.write_text(json.dumps(manifest(tag=tag, rehearsal=rehearsal)), encoding="utf-8")

    def forbidden(*args, **kwargs):
        raise AssertionError("identity must not consult manager/config/state/admission")

    monkeypatch.setitem(sys.modules, "os_organism.EC.router.service", SimpleNamespace(**{
        name: forbidden for name in ["get_config", "get_runtimes_config", "get_runtime_manager", "get_health_prober", "get_ollama_desired_state_store"]
    }))
    monkeypatch.setattr(state_root, "resolve_state_root", forbidden)
    monkeypatch.setattr(state_root, "production_identity", forbidden)
    monkeypatch.setattr(loader, "load_config", forbidden)
    project(client, "release", tag, rehearsal)
    # No route cache: a second isolated manifest is projected on the next call.
    path.write_text(json.dumps(manifest(tag="changed", rehearsal=not rehearsal)), encoding="utf-8")
    project(client, "release", "changed", not rehearsal)


@pytest.mark.parametrize("checkout", [False, True])
def test_missing_manifest_requires_positive_checkout(own_root, client, checkout):
    if checkout:
        (own_root / ".git").write_text("gitdir: isolated-test", encoding="utf-8")
    project(client, "development" if checkout else "unknown")


@pytest.mark.parametrize("damage", ["json", "schema", "unreadable", "encoding"])
def test_damaged_manifest_is_unknown_even_in_checkout(own_root, client, damage):
    (own_root / ".git").mkdir()
    path = own_root / "release.json"
    if damage == "unreadable":
        path.mkdir()  # Real OS read failure, without platform-dependent ACLs.
    elif damage == "encoding":
        path.write_bytes(b"\xff")
    else:
        path.write_text("{" if damage == "json" else json.dumps({"tag": "incomplete"}), encoding="utf-8")
    project(client, "unknown")


@pytest.mark.parametrize("tag", ["", "  ", "a" * 129, "bad\nline", "bad\x00tag", "bad\x7f", "bad\x85", "bad\u202etag"])
def test_display_unsafe_tag_is_unknown(own_root, client, tag):
    (own_root / "release.json").write_text(json.dumps(manifest(tag=tag)), encoding="utf-8")
    project(client, "unknown")


def test_maximum_tag_and_no_semver_inference(own_root, client):
    tag = "x" * 128
    (own_root / "release.json").write_text(json.dumps(manifest(tag=tag)), encoding="utf-8")
    project(client, "release", tag, False)
    schema = client.get("/openapi.json").json()["components"]["schemas"]["OsReleaseResponse"]
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {"kind", "tag", "rehearsal"}


@pytest.mark.parametrize("helper", ["release_identity", "dev_checkout_refusal"])
def test_expected_filesystem_failure_is_unknown(own_root, client, monkeypatch, helper):
    def unreadable(**kwargs):
        raise PermissionError("private path must not escape")
    monkeypatch.setattr(state_root, helper, unreadable)
    project(client, "unknown")


def test_programming_errors_are_not_disguised(own_root, client, monkeypatch):
    def broken(**kwargs):
        raise RuntimeError("programming defect")
    monkeypatch.setattr(state_root, "release_identity", broken)
    with pytest.raises(RuntimeError, match="programming defect"):
        client.get("/api/release")


@pytest.mark.parametrize("case, kind, label", [
    ("release", "release", " exact-tag+1 "),
    ("checkout", "development", "development"),
    ("plain", "unknown", "unknown"),
    ("damaged", "unknown", "unknown"),
    ("unsafe", "unknown", "unknown"),
])
def test_served_router_version_is_the_release_label(own_root, tmp_path, monkeypatch, case, kind, label):
    """OpenAPI `info.version`, the root body and /api/release agree, on the real app."""
    from os_organism.EC.router import service

    if case == "release":
        (own_root / "release.json").write_text(json.dumps(manifest(tag=label)), encoding="utf-8")
    elif case == "checkout":
        (own_root / ".git").mkdir()
    elif case == "damaged":
        (own_root / ".git").mkdir()
        (own_root / "release.json").write_text("{", encoding="utf-8")
    elif case == "unsafe":
        (own_root / "release.json").write_text(json.dumps(manifest(tag="bad\nline")), encoding="utf-8")
    # A foreign configured bundle carrying its own manifest must not be what is reported.
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "release.json").write_text(json.dumps(manifest(tag="foreign")), encoding="utf-8")
    monkeypatch.setenv("OS_ORGANISM_ROOT", str(foreign))
    empty = SimpleNamespace(runtimes=SimpleNamespace(
        ollama=SimpleNamespace(models=[]), heavy=SimpleNamespace(profiles=[])))
    monkeypatch.setattr(service, "get_runtimes_config", lambda: empty)
    monkeypatch.setattr(service, "get_runtime_manager", lambda: None)
    app = service.create_app()
    served = TestClient(app, base_url="http://127.0.0.1")  # no lifespan: no Registry, no device
    assert served.get("/openapi.json").json()["info"]["version"] == label
    root = served.get("/").json()
    assert root["version"] == label and isinstance(root["version"], str)
    assert served.get("/api/release").json()["kind"] == kind
