"""
Central config loader: runtime.json (defaults) -> runtime.local.json ->
ENV (highest priority). BundleRoot found by walking up to the config/runtime.json
marker. Python stdlib only.
"""

import copy
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, TypeVar
from urllib.parse import urlsplit

from pydantic import BaseModel, ValidationError

from .env_registry import CONFIG_FINGERPRINT_ENV, INSTANCE_DIR_ENV, SOURCE_OVERRIDES
from .errors import (
    ConfigIssue,
    ConfigSnapshotMismatchError,
    ConfigSourceError,
    ConfigValidationError,
    RuntimeConfigError,
)
from .models import (
    MACHINE_CONFIG_DIR_KEY,
    MainHostConfig,
    OllamaConfig,
    RuntimeConfig,
    RuntimeTargetConfig,
    UiConfig,
    machine_config_dir_refusal,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# ENV override mapping: ENV variable name -> dotted config path
# ---------------------------------------------------------------------------
# Bootstrap preflight reads this to prove every ENV key it exports maps to a
# config path. The per-override `absolute_only` / `empty_as_unset` flags are read
# straight off SOURCE_OVERRIDES in _assemble_config; they need no derived set.
ENV_OVERRIDES = {name: (entry.config_path, entry.cast) for name, entry in SOURCE_OVERRIDES.items()}

# Keys whose values should be redacted in print_resolved_config()
REDACT_PATTERNS = ("secret", "token", "password", "key", "credential")

MARKER_FILE = Path("config") / "runtime.json"
ADMITTED_TOP_LEVEL_KEYS = frozenset(
    {"paths", "services", "spark", "ollama", "ui", "_bundle_root", "_instance_dir"}
)
LOCAL_CONFIG_FILE = "runtime.local.json"
# The log store's role name under the state root -- the same name
# `persistence.state_root.STORE_ROLES` gives it (`logs_dir()`). Restated here
# because config sits below persistence and must not import it; a test pins
# the two to the same answer.
_LOG_ROLE = "log"


def _read_env(name: str) -> str | None:
    """The only process-ENV read in the canonical config implementation."""
    return os.environ.get(name)


# ---------------------------------------------------------------------------
# BundleRoot resolution
# ---------------------------------------------------------------------------
def resolve_bundle_root(start_path: Optional[Path] = None) -> Path:
    """Resolve BundleRoot by finding the config/runtime.json marker.

    Priority:
      1. OS_ORGANISM_ROOT env var (if set and marker exists there)
      2. Walk up from start_path (default: this file's directory)
    Raises FileNotFoundError if the marker is not found.
    """
    env_root = _read_env("OS_ORGANISM_ROOT")
    if env_root:
        candidate = Path(env_root)
        if (candidate / MARKER_FILE).is_file():
            return candidate.resolve()
        raise ConfigSourceError("OS_ORGANISM_ROOT", f"marker {MARKER_FILE} is absent", path=str(candidate))

    if start_path is None:
        start_path = Path(__file__).resolve().parent

    current = start_path.resolve()
    while True:
        if (current / MARKER_FILE).is_file():
            return current
        parent = current.parent
        if parent == current:
            break
        current = parent

    raise ConfigSourceError(
        "bundle_root",
        f"marker {MARKER_FILE} was not found while walking parent directories",
        path=str(start_path),
    )


def instance_dir_override() -> Optional[Path]:
    """``OS_ORGANISM_INSTANCE_DIR`` validated (absolute only), or ``None`` when unset.

    For a machine-local source whose in-bundle default is NOT ``config/``
    (``client_topology.local.json`` lives beside MK governance): it follows a
    named instance dir and otherwise keeps its own default.
    """
    env_value = _read_env(INSTANCE_DIR_ENV)
    if env_value is None:
        return None
    if not Path(env_value).is_absolute():
        raise ConfigSourceError(
            INSTANCE_DIR_ENV,
            "override must be an absolute path",
            path="instance_dir",
        )
    return Path(env_value)


def resolve_instance_dir(bundle_root: Optional[Path] = None) -> Path:
    """The directory holding the machine-local sources.

    ``OS_ORGANISM_INSTANCE_DIR`` when set -- absolute only, the same rule as the
    other absolute-only path overrides -- else ``<BundleRoot>/config``. Every
    ``runtime.local.json`` read resolves here, as does a
    ``client_topology.local.json`` that lives outside the bundle, so one
    instance can be pointed at from any checkout or release.
    """
    override = instance_dir_override()
    if override is not None:
        return override
    if bundle_root is None:
        bundle_root = resolve_bundle_root()
    return Path(bundle_root).resolve() / "config"


# ---------------------------------------------------------------------------
# Dict helpers
# ---------------------------------------------------------------------------
def _deep_merge(base: Dict, override: Dict) -> Dict:
    """Recursively merge override into base. Returns new dict."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if key.startswith("_"):
            continue  # skip meta keys like _comment
        if (
            key in result
            and isinstance(result[key], dict)
            and isinstance(value, dict)
        ):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _set_nested(d: Dict, dotted_path: str, value: Any) -> None:
    """Set a value in a nested dict using a dotted path like 'services.access.port'."""
    keys = dotted_path.split(".")
    current = d
    for key in keys[:-1]:
        if key not in current or not isinstance(current[key], dict):
            current[key] = {}
        current = current[key]
    current[keys[-1]] = value


# ---------------------------------------------------------------------------
# Path normalization
# ---------------------------------------------------------------------------
def _normalize_paths(config: Dict, bundle_root: Path) -> Dict:
    """Convert forward-slash relative paths in 'paths' section to absolute OS-native paths."""
    result = copy.deepcopy(config)
    # No `{}` default: an absent paths domain is a named source failure, never a
    # silently materialised empty section that reaches hydration as five
    # independent "field required" issues.
    paths_section = result.get("paths")
    if not isinstance(paths_section, dict):
        raise ConfigSourceError("assembled", "paths must be a JSON object", path="paths")
    for key, value in paths_section.items():
        # Machine-local and fully qualified by its own rule (checked at
        # assembly): never made absolute against the bundle root.
        if key == MACHINE_CONFIG_DIR_KEY:
            continue
        if isinstance(value, str) and value:
            # Normalize any slash style to OS-native, then make absolute
            normalized = value.replace("\\", "/").replace("/", os.sep)
            native = Path(normalized)
            if not native.is_absolute():
                native = bundle_root / native
            paths_section[key] = str(native)
    result["paths"] = paths_section
    return result


# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------
def _read_json_object(path: Path, source: str, *, required: bool) -> dict[str, Any]:
    if not path.is_file():
        if required:
            raise ConfigSourceError(source, "required file is missing", path=str(path))
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            value = json.load(handle)
    except json.JSONDecodeError as exc:
        raise ConfigSourceError(
            source,
            f"invalid JSON at line {exc.lineno}, column {exc.colno}",
            path=str(path),
        ) from None
    except OSError as exc:
        raise ConfigSourceError(
            source, f"{type(exc).__name__}: file is unreadable", path=str(path)
        ) from None
    if not isinstance(value, dict):
        raise ConfigSourceError(
            source, "top-level value must be a JSON object", path=str(path)
        )
    return value


def _assemble_config(
    bundle_root: Optional[Path] = None,
    apply_env: bool = True,
    normalize_paths: bool = True,
) -> dict[str, Any]:
    """Assemble canonical sources. Raw output is private to hydration."""
    if bundle_root is None:
        bundle_root = resolve_bundle_root()
    bundle_root = Path(bundle_root).resolve()
    config = _read_json_object(
        bundle_root / "config" / "runtime.json", "runtime.json", required=True
    )
    _check_machine_config_dir(config, "runtime.json", admitted=False)
    instance_dir = resolve_instance_dir(bundle_root)
    local_path = instance_dir / LOCAL_CONFIG_FILE
    if local_path.is_file():
        local = _read_json_object(local_path, LOCAL_CONFIG_FILE, required=False)
        _check_machine_config_dir(local, LOCAL_CONFIG_FILE, admitted=True)
        config = _deep_merge(config, local)
        _default_logs_dir_onto_data_dir(config, local)
    if apply_env:
        for env_var, override in SOURCE_OVERRIDES.items():
            env_value = _read_env(env_var)
            if env_value is None:
                continue
            if override.empty_as_unset and not env_value.strip():
                continue
            if override.absolute_only and not Path(env_value).is_absolute():
                raise ConfigSourceError(
                    env_var,
                    "override must be an absolute path",
                    path=override.config_path,
                )
            try:
                value = override.cast(env_value)
            except (ValueError, TypeError):
                raise ConfigSourceError(
                    env_var,
                    f"override must be {override.cast.__name__}",
                    path=override.config_path,
                ) from None
            _set_nested(config, override.config_path, value)
    config["_bundle_root"] = str(bundle_root)
    config["_instance_dir"] = str(instance_dir)
    if normalize_paths:
        config = _normalize_paths(config, bundle_root)
        config["_bundle_root"] = str(bundle_root)
    return config


def _check_machine_config_dir(
    source_doc: Mapping[str, Any], source: str, *, admitted: bool
) -> None:
    """Refuse ``paths.machine_config_dir`` where it must not be or is invalid.

    Only the instance ``runtime.local.json`` may carry the key (``admitted``);
    the committed bundle ``runtime.json`` is shared by every machine and is
    refused outright. There is no ENV mapping. An admitted value is checked
    here, raw, before merge and path normalization: an INVALID value refuses
    the load and never falls back to unset.
    """
    paths = source_doc.get("paths")
    if not isinstance(paths, dict) or MACHINE_CONFIG_DIR_KEY not in paths:
        return
    dotted = f"paths.{MACHINE_CONFIG_DIR_KEY}"
    if not admitted:
        raise ConfigSourceError(
            source,
            f"{dotted} is machine-local; only the instance {LOCAL_CONFIG_FILE} may set it",
            path=dotted,
        )
    reason = machine_config_dir_refusal(paths[MACHINE_CONFIG_DIR_KEY])
    if reason is not None:
        raise ConfigSourceError(source, reason, path=dotted)


def _default_logs_dir_onto_data_dir(config: Dict, local: Mapping[str, Any]) -> None:
    """Move the logs default onto the state root when the instance relocates it.

    An instance that sets ``paths.data_dir`` and not ``paths.logs_dir`` gets
    ``<data_dir>/log`` -- ``persistence.state_root.logs_dir()`` -- instead of the
    committed in-bundle ``var/log``. An explicit ``paths.logs_dir`` in the
    instance file wins; an instance that relocates nothing keeps ``var/log``.
    """
    local_paths = local.get("paths")
    if not isinstance(local_paths, dict) or "logs_dir" in local_paths:
        return
    data_dir = local_paths.get("data_dir")
    paths = config.get("paths")
    if isinstance(data_dir, str) and data_dir and isinstance(paths, dict):
        paths["logs_dir"] = data_dir.rstrip("/\\") + "/" + _LOG_ROLE


_Model = TypeVar("_Model", bound=BaseModel)


def _hydrate_domain(name: str, model: type[_Model], value: object) -> _Model:
    try:
        return model.model_validate(value)
    except ValidationError as exc:
        issues = tuple(
            ConfigIssue(
                path=".".join(str(part) for part in item["loc"]),
                kind=item["type"],
                message=item["msg"],
            )
            for item in exc.errors(
                include_url=False, include_context=False, include_input=False
            )
        )
        raise ConfigValidationError(name, issues) from None


def _fingerprint_payload(config: RuntimeConfig, instance_dir: str) -> dict[str, Any]:
    return {
        "mainhost": config.mainhost.model_dump(mode="json"),
        "spark": config.runtime_target.model_dump(mode="json"),
        "ollama": config.ollama.model_dump(mode="json"),
        "ui": config.ui.model_dump(mode="json"),
        "bundle_root": str(config.bundle_root),
        # Which instance's local sources were read: two processes that agree on
        # every value but read different instance dirs are not one snapshot.
        "instance_dir": instance_dir,
    }


def _fingerprint(config: RuntimeConfig, instance_dir: str) -> str:
    normalized = json.dumps(
        _fingerprint_payload(config, instance_dir),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(normalized).hexdigest()


def _hydrate_config(config: Mapping[str, Any]) -> RuntimeConfig:
    unknown_keys = sorted(set(config) - ADMITTED_TOP_LEVEL_KEYS)
    if unknown_keys:
        raise ConfigValidationError(
            "runtime",
            tuple(
                ConfigIssue(
                    path=str(key),
                    kind="extra_forbidden",
                    message="Extra inputs are not permitted",
                )
                for key in unknown_keys
            ),
        )
    bundle_root = config.get("_bundle_root")
    if not isinstance(bundle_root, str) or not bundle_root:
        raise ConfigSourceError(
            "assembled", "bundle root metadata is absent", path="_bundle_root"
        )
    mainhost = _hydrate_domain(
        "mainhost",
        MainHostConfig,
        {"paths": config.get("paths"), "services": config.get("services")},
    )
    runtime_target = _hydrate_domain(
        "runtime_target", RuntimeTargetConfig, config.get("spark")
    )
    ollama = _hydrate_domain("ollama", OllamaConfig, config.get("ollama"))
    ui = _hydrate_domain("ui", UiConfig, config.get("ui"))
    provisional = RuntimeConfig(
        mainhost=mainhost,
        runtime_target=runtime_target,
        ollama=ollama,
        ui=ui,
        bundle_root=Path(bundle_root),
        fingerprint="",
    )
    # Assembled configs carry `_instance_dir`; a hand-built mapping that omits
    # it read the default instance, `<BundleRoot>/config`.
    instance_dir = config.get("_instance_dir")
    if not isinstance(instance_dir, str) or not instance_dir:
        instance_dir = str(Path(bundle_root) / "config")
    fingerprint = _fingerprint(provisional, instance_dir)
    hydrated = RuntimeConfig(
        mainhost=mainhost,
        runtime_target=runtime_target,
        ollama=ollama,
        ui=ui,
        bundle_root=Path(bundle_root),
        fingerprint=fingerprint,
    )
    expected = _read_env(CONFIG_FINGERPRINT_ENV)
    if expected and expected != fingerprint:
        raise ConfigSnapshotMismatchError()
    return hydrated


def load_config(
    bundle_root: Optional[Path] = None,
    apply_env: bool = True,
    normalize_paths: bool = True,
) -> RuntimeConfig:
    """Assemble and hydrate the static runtime contract.

    Source order remains runtime.json -> runtime.local.json -> registered ENV.
    """
    return _hydrate_config(_assemble_config(bundle_root, apply_env, normalize_paths))


# ---------------------------------------------------------------------------
# Spark endpoint provisioning check
# ---------------------------------------------------------------------------
#
# AP-3.5d scrubbed the committed Spark IP to the 127.0.0.1 safe default; the
# real value comes from runtime.local.json / ENV. A clone that never provisions
# Spark would otherwise fail silently (worker LLM path unreachable) at runtime.
# These helpers detect the "still on the committed default" state so startup
# can warn the operator. Detection is by PROVENANCE, not value: a deployment
# that legitimately runs Spark on loopback via an override is NOT flagged --
# only the case where NO override supplied the endpoint at all.

SPARK_DEFAULTED_WARNING = (
    "SPARK_ENDPOINT_DEFAULTED: running on 127.0.0.1 default -- no "
    "runtime.local.json / ENV runtime target supplied; worker LLM path unavailable "
    "until provisioned. Set spark.endpoint in config/runtime.local.json or "
    "OS_ORGANISM_SPARK_ENDPOINT."
)

_SPARK_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def _spark_endpoint_host(endpoint: str) -> str:
    """Extract the lowercased host from an ``http://host:port`` endpoint.

    Uses ``urlsplit`` so bracketed IPv6 (``http://[::1]:8000``) and ports are
    handled correctly. Returns ``""`` on an unparseable value.
    """
    try:
        return (urlsplit(endpoint).hostname or "").lower()
    except ValueError:
        return ""


def spark_endpoint_is_defaulted(bundle_root: Optional[Path] = None) -> bool:
    """True iff ``spark.endpoint`` resolves from the committed base default
    (a loopback host) with NO runtime.local.json / ENV override supplying it.

    Distinguishes "defaulted / unprovisioned" from a legitimately loopback-local
    Spark by checking PROVENANCE, not the value:

      * An ENV override (OS_ORGANISM_SPARK_ENDPOINT)
        present -> provisioned -> ``False``.
      * runtime.local.json with a spark.endpoint ->
        provisioned -> ``False`` (even if it points at loopback -- that is a
        deliberate local-Spark choice, not the unprovisioned default).
      * Otherwise the effective endpoint IS the committed base default; return
        ``True`` only when that base host is loopback (so a future non-loopback
        committed default would not falsely warn).
    """
    if _read_env("OS_ORGANISM_SPARK_ENDPOINT"):
        return False

    if bundle_root is None:
        bundle_root = resolve_bundle_root()
    bundle_root = Path(bundle_root).resolve()

    # The same instance file load_config merges -- never a second derivation.
    local_path = resolve_instance_dir(bundle_root) / LOCAL_CONFIG_FILE
    if local_path.is_file():
        try:
            local = _read_json_object(
                local_path, LOCAL_CONFIG_FILE, required=False
            )
            spark = local.get("spark") or {}
            if spark.get("endpoint"):
                return False
        except (OSError, ValueError):
            # Unreadable local file -> treat as no override; fall through.
            pass

    base_path = bundle_root / "config" / "runtime.json"
    try:
        base = _read_json_object(base_path, "runtime.json", required=True)
    except ConfigSourceError:
        return False
    endpoint = (base.get("spark") or {}).get("endpoint", "")
    return _spark_endpoint_host(endpoint) in _SPARK_LOOPBACK_HOSTS


def spark_defaulted_warning(bundle_root: Optional[Path] = None) -> Optional[str]:
    """Return ``SPARK_DEFAULTED_WARNING`` if the endpoint is defaulted, else
    ``None``. Pure (no logging) -- safe to call from a subprocess whose stdout
    is being parsed (the launcher)."""
    return (
        SPARK_DEFAULTED_WARNING
        if spark_endpoint_is_defaulted(bundle_root)
        else None
    )


def warn_if_spark_defaulted(bundle_root: Optional[Path] = None) -> Optional[str]:
    """Log the warning (once, at WARNING) if defaulted; return it or ``None``.

    For in-process callers that want the log surface. The launcher uses the
    pure ``spark_defaulted_warning`` instead (its stdout is parsed as JSON).
    """
    msg = spark_defaulted_warning(bundle_root)
    if msg:
        logger.warning(msg)
    return msg


# ---------------------------------------------------------------------------
# Debug / Startup output
# ---------------------------------------------------------------------------
def _redact_value(key: str, value: Any) -> Any:
    """Redact values for keys matching sensitive patterns."""
    if isinstance(key, str) and any(p in key.lower() for p in REDACT_PATTERNS):
        return "***REDACTED***"
    return value


def _format_dict(d: Dict, indent: int = 0) -> str:
    """Format a dict for human-readable output with redaction."""
    lines = []
    prefix = "  " * indent
    for key, value in sorted(d.items()):
        if isinstance(value, dict):
            lines.append(f"{prefix}{key}:")
            lines.append(_format_dict(value, indent + 1))
        else:
            display_value = _redact_value(key, value)
            lines.append(f"{prefix}{key}: {display_value}")
    return "\n".join(lines)


def print_resolved_config(config: RuntimeConfig | Mapping[str, Any] | None = None) -> str:
    """Print resolved configuration (human-readable, secrets redacted); loads
    fresh config if none is passed. Returns the formatted string (also to stdout)."""
    if config is None:
        config = load_config()
    if isinstance(config, RuntimeConfig):
        config = config.as_context()

    header = (
        "=" * 60 + "\n"
        "Gepetto Workbench — Resolved Configuration\n"
        "=" * 60
    )
    body = _format_dict(config)
    footer = "=" * 60

    output = f"{header}\n{body}\n{footer}"
    print(output)
    return output


# ---------------------------------------------------------------------------
# Convenience: direct execution for debugging
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    try:
        cfg = load_config()
        print_resolved_config(cfg)
    except RuntimeConfigError as e:
        print(f"ERROR: {e}")
        raise SystemExit(1) from e
