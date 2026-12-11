"""The MCP HTTP config is isolated from the shared runtime config.

(a) ``load_config()`` is identical with no ``mcp_http.local.json`` and with each
    malformed one present; (b) ``load_mcp_http_config`` refuses each malformed
    file with its named reason; (c) a valid file loads into the frozen model.
Every case runs in a temporary bundle; no repository config is read or written.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from os_organism.config.env_registry import (
    CONFIG_FINGERPRINT_ENV,
    INSTANCE_DIR_ENV,
    SOURCE_OVERRIDES,
)
from os_organism.config.loader import load_config
from os_organism.config.models import RuntimeConfig
from os_organism.EC.file_service.adapters.mcp_http_config import (
    MCP_HTTP_CONFIG_FILE,
    McpHttpConfigError,
    McpHttpConfigReason,
    McpHttpEndpoint,
    load_mcp_http_config,
)

pytestmark = pytest.mark.os_organism_proof("s1.mcp_projection.oracle")

_RUNTIME_JSON = Path(__file__).resolve().parents[3] / "config" / "runtime.json"
_TEMPLATE = (
    Path(__file__).resolve().parents[1] / "config" / "mcp_http.local.json.template"
)
_EMAIL = "operator@example.invalid"
_VALID = {
    "host": "127.0.0.1",
    "port": 8443,
    "access_issuer": "https://team.cloudflareaccess.com",
    "access_audience": "aud-xxxxxxxxxxxxxxxx",
    "principal_email": _EMAIL,
}
_MANAGED = {
    "access": 8100,
    "router": 8000,
    "m2": 8200,
    "workerbee": 8300,
    "caddy": 8080,
}


def _with(**changes: object) -> dict[str, object]:
    return {**_VALID, **changes}


def _without(key: str) -> dict[str, object]:
    return {k: v for k, v in _VALID.items() if k != key}


def _json(value: object) -> bytes:
    return json.dumps(value).encode("utf-8")


R = McpHttpConfigReason

# (id, file bytes or None for "a directory stands at the path", reason, fields)
MALFORMED: list[tuple[str, bytes | None, McpHttpConfigReason, tuple[str, ...]]] = [
    ("bad_json", b'{"host": "127.0.0.1",', R.INVALID_JSON, ()),
    ("empty_file", b"", R.INVALID_JSON, ()),
    ("not_utf8", b'{"host": "\xff"}', R.UNREADABLE, ()),
    ("unreadable_directory", None, R.UNREADABLE, ()),
    ("top_level_array", _json([_VALID]), R.NOT_OBJECT, ()),
    ("unknown_key", _json(_with(extra=1)), R.INVALID_FIELDS, ("extra",)),
    ("host_localhost", _json(_with(host="localhost")), R.INVALID_FIELDS, ("host",)),
    ("host_any", _json(_with(host="0.0.0.0")), R.INVALID_FIELDS, ("host",)),
    ("host_ipv6_loopback", _json(_with(host="::1")), R.INVALID_FIELDS, ("host",)),
    ("missing_host", _json(_without("host")), R.INVALID_FIELDS, ("host",)),
    ("port_zero", _json(_with(port=0)), R.INVALID_FIELDS, ("port",)),
    ("port_too_high", _json(_with(port=65536)), R.INVALID_FIELDS, ("port",)),
    ("port_string", _json(_with(port="8443")), R.INVALID_FIELDS, ("port",)),
    ("port_bool", _json(_with(port=True)), R.INVALID_FIELDS, ("port",)),
    ("port_float", _json(_with(port=8443.0)), R.INVALID_FIELDS, ("port",)),
    ("missing_port", _json(_without("port")), R.INVALID_FIELDS, ("port",)),
    *[
        (f"empty_{field}", _json(_with(**{field: ""})), R.INVALID_FIELDS, (field,))
        for field in ("access_issuer", "access_audience", "principal_email")
    ],
    *[
        (f"blank_{field}", _json(_with(**{field: "  "})), R.INVALID_FIELDS, (field,))
        for field in ("access_issuer", "access_audience", "principal_email")
    ],
    *[
        (f"missing_{field}", _json(_without(field)), R.INVALID_FIELDS, (field,))
        for field in ("access_issuer", "access_audience", "principal_email")
    ],
    *[
        (f"port_collides_{name}", _json(_with(port=port)), R.PORT_COLLISION, ("port",))
        for name, port in _MANAGED.items()
    ],
]
_IDS = [case[0] for case in MALFORMED]


@pytest.fixture
def bundle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temp BundleRoot holding the committed runtime.json; no ambient ENV."""
    for name in (
        "OS_ORGANISM_ROOT",
        INSTANCE_DIR_ENV,
        CONFIG_FINGERPRINT_ENV,
        *SOURCE_OVERRIDES,
    ):
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / "bundle"
    (root / "config").mkdir(parents=True)
    shutil.copyfile(_RUNTIME_JSON, root / "config" / "runtime.json")
    return root


def _place(directory: Path, content: bytes | None) -> Path:
    path = directory / MCP_HTTP_CONFIG_FILE
    if content is None:
        path.mkdir()
    else:
        path.write_bytes(content)
    return path


def test_managed_port_table_matches_committed_runtime(bundle: Path) -> None:
    services = load_config(bundle).services
    assert {name: getattr(services, name).port for name in _MANAGED} == _MANAGED


@pytest.mark.parametrize(("case", "content", "reason", "fields"), MALFORMED, ids=_IDS)
def test_shared_config_unchanged_by_malformed_file(
    bundle: Path,
    case: str,
    content: bytes | None,
    reason: McpHttpConfigReason,
    fields: tuple[str, ...],
) -> None:
    before = load_config(bundle)
    _place(bundle / "config", content)
    after = load_config(bundle)
    assert isinstance(after, RuntimeConfig)
    assert after == before
    assert after.fingerprint == before.fingerprint


def test_shared_config_unchanged_by_valid_file(bundle: Path) -> None:
    before = load_config(bundle)
    _place(bundle / "config", _json(_VALID))
    assert load_config(bundle) == before


@pytest.mark.parametrize(("case", "content", "reason", "fields"), MALFORMED, ids=_IDS)
def test_malformed_file_refused_with_named_reason(
    bundle: Path,
    case: str,
    content: bytes | None,
    reason: McpHttpConfigReason,
    fields: tuple[str, ...],
) -> None:
    runtime = load_config(bundle)
    path = _place(bundle / "config", content)
    with pytest.raises(McpHttpConfigError) as caught:
        load_mcp_http_config(runtime=runtime)
    refusal = caught.value
    assert refusal.reason is reason
    assert refusal.path == path
    assert set(fields) <= set(refusal.fields)
    assert str(refusal).startswith(
        f"MCP_HTTP_CONFIG_REFUSED[{reason.value}] at {path}: "
    )
    assert _EMAIL not in str(refusal)
    assert refusal.__cause__ is None


def test_missing_file_refused(bundle: Path) -> None:
    with pytest.raises(McpHttpConfigError) as caught:
        load_mcp_http_config(runtime=load_config(bundle))
    assert caught.value.reason is R.MISSING
    assert caught.value.path == bundle / "config" / MCP_HTTP_CONFIG_FILE


def test_valid_file_loads_frozen_model(bundle: Path) -> None:
    _place(bundle / "config", _json(_VALID))
    endpoint = load_mcp_http_config(runtime=load_config(bundle))
    assert endpoint == McpHttpEndpoint(**_VALID)
    assert endpoint.model_dump() == _VALID
    with pytest.raises(ValidationError):
        endpoint.port = 9000  # type: ignore[misc]


def test_tracked_template_loads_into_the_endpoint_model(bundle: Path) -> None:
    """The operator copies the template verbatim: it must stay loadable."""
    template = _TEMPLATE.read_bytes()
    assert json.loads(template).keys() == McpHttpEndpoint.model_fields.keys()
    _place(bundle / "config", template)
    endpoint = load_mcp_http_config(runtime=load_config(bundle))
    assert endpoint.host == "127.0.0.1"


def test_file_follows_instance_dir_resolution(
    bundle: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file is read where runtime.local.json is read, not from the bundle."""
    instance = tmp_path / "instance"
    instance.mkdir()
    _place(bundle / "config", _json(_with(port=9001)))
    _place(instance, _json(_with(port=9002)))
    monkeypatch.setenv(INSTANCE_DIR_ENV, str(instance))
    runtime = load_config(bundle)
    assert load_mcp_http_config(runtime=runtime).port == 9002


def test_injected_instance_dir_wins(bundle: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    _place(other, _json(_VALID))
    endpoint = load_mcp_http_config(runtime=load_config(bundle), instance_dir=other)
    assert endpoint.port == _VALID["port"]


def test_values_have_no_env_override(
    bundle: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _place(bundle / "config", _json(_VALID))
    for name in ("OS_ORGANISM_MCP_HTTP_PORT", "OS_ORGANISM_MCP_HTTP_HOST", "MCP_HTTP_PORT"):
        monkeypatch.setenv(name, "9999")
    assert load_mcp_http_config(runtime=load_config(bundle)).port == _VALID["port"]


def test_shared_config_failure_is_a_named_refusal(
    bundle: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OS_ORGANISM_ROOT", str(bundle))
    monkeypatch.setenv(INSTANCE_DIR_ENV, "relative/instance")
    with pytest.raises(McpHttpConfigError) as caught:
        load_mcp_http_config(runtime=None)
    assert caught.value.reason is R.RUNTIME_CONFIG


def test_refusal_is_not_a_shared_config_error() -> None:
    from os_organism.config.errors import RuntimeConfigError

    assert not issubclass(McpHttpConfigError, RuntimeConfigError)
