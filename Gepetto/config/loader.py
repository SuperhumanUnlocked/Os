# ---
# Header_Standard: "V1.4"
# Title: "Gepetto Config Loader"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.Config.Loader"
# FilePath: "Gepetto/config/loader.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-03-02"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Central config loader for Gepetto Workbench. Loads runtime.json defaults,
#   merges runtime.local.json overrides, applies ENV variable overrides.
#   Resolves BundleRoot via marker file detection. Normalizes paths to OS-native format.
# Version: "0.1.0"
# DocID: "a1b2c3d4e5f6789001config0loader01"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Central config loader: runtime.json (defaults) -> runtime.local.json ->
ENV (highest priority). BundleRoot found by walking up to the config/runtime.json
marker. Python stdlib only.
"""

import copy
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# ENV override mapping: ENV variable name -> dotted config path
# ---------------------------------------------------------------------------
ENV_OVERRIDES = {
    "GEPETTO_ACCESS_HOST":     ("services.access.host",   str),
    "GEPETTO_ACCESS_PORT":     ("services.access.port",   int),
    "GEPETTO_ROUTER_HOST":     ("services.router.host",   str),
    "GEPETTO_ROUTER_PORT":     ("services.router.port",   int),
    "GEPETTO_CADDY_HOST":      ("services.caddy.host",    str),
    "GEPETTO_CADDY_PORT":      ("services.caddy.port",    int),
    "GEPETTO_M2_HOST":         ("services.m2.host",       str),
    "GEPETTO_M2_PORT":         ("services.m2.port",       int),
    "GEPETTO_WORKERBEE_HOST":  ("services.workerbee.host", str),
    "GEPETTO_WORKERBEE_PORT":  ("services.workerbee.port", int),
    "GEPETTO_SPARK_ENDPOINT":  ("spark.endpoint",         str),
    "GEPETTO_SPARK_HOST":      ("spark.host",             str),
    "GEPETTO_UI_ROOT":         ("paths.ui_root",          str),
}

# ENV overrides that must be absolute paths (fail-fast if relative)
ENV_ABSOLUTE_ONLY = {"GEPETTO_UI_ROOT"}

# ENV overrides where an empty value means "not set" rather than "set to empty".
# Opt-in per key: the loader's default remains apply-if-not-None.
# GEPETTO_SPARK_HOST: the launcher exports it unconditionally, so an unresolvable
# Spark endpoint would otherwise write "" over the configured host.
ENV_EMPTY_AS_UNSET: set[str] = {"GEPETTO_SPARK_HOST"}

# Keys whose values should be redacted in print_resolved_config()
REDACT_PATTERNS = ("secret", "token", "password", "key", "credential")

MARKER_FILE = Path("config") / "runtime.json"


# ---------------------------------------------------------------------------
# BundleRoot resolution
# ---------------------------------------------------------------------------
def resolve_bundle_root(start_path: Optional[Path] = None) -> Path:
    """Resolve BundleRoot by finding the config/runtime.json marker.

    Priority:
      1. GEPETTO_ROOT env var (if set and marker exists there)
      2. Walk up from start_path (default: this file's directory)
    Raises FileNotFoundError if the marker is not found.
    """
    env_root = os.environ.get("GEPETTO_ROOT")
    if env_root:
        candidate = Path(env_root)
        if (candidate / MARKER_FILE).is_file():
            return candidate.resolve()
        raise FileNotFoundError(
            f"GEPETTO_ROOT is set to '{env_root}' but marker file "
            f"'{MARKER_FILE}' not found there."
        )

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

    raise FileNotFoundError(
        f"BundleRoot not found. Searched upward from '{start_path}' for "
        f"marker file '{MARKER_FILE}'. Ensure you are running from within "
        f"the Gepetto directory tree."
    )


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


def _get_nested(d: Dict, dotted_path: str, default: Any = None) -> Any:
    """Get a value from a nested dict using a dotted path."""
    keys = dotted_path.split(".")
    current = d
    for key in keys:
        if not isinstance(current, dict) or key not in current:
            return default
        current = current[key]
    return current


# ---------------------------------------------------------------------------
# Path normalization
# ---------------------------------------------------------------------------
def _normalize_paths(config: Dict, bundle_root: Path) -> Dict:
    """Convert forward-slash relative paths in 'paths' section to absolute OS-native paths."""
    result = copy.deepcopy(config)
    paths_section = result.get("paths", {})
    for key, value in paths_section.items():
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
def load_config(
    bundle_root: Optional[Path] = None,
    apply_env: bool = True,
    normalize_paths: bool = True,
) -> Dict:
    """Load and merge Gepetto runtime configuration.

    Merge order:
      1. config/runtime.json (defaults, required)
      2. config/runtime.local.json (local overrides, optional)
      3. ENV variables (highest priority)
    Returns the merged dict with '_bundle_root' added; raises FileNotFoundError
    if runtime.json is missing.
    """
    if bundle_root is None:
        bundle_root = resolve_bundle_root()
    bundle_root = Path(bundle_root).resolve()

    base_path = bundle_root / "config" / "runtime.json"
    if not base_path.is_file():
        raise FileNotFoundError(
            f"Required config file not found: {base_path}\n"
            f"Ensure 'config/runtime.json' exists in BundleRoot: {bundle_root}"
        )
    with open(base_path, "r", encoding="utf-8") as f:
        config = json.load(f)

    local_path = bundle_root / "config" / "runtime.local.json"
    if local_path.is_file():
        with open(local_path, "r", encoding="utf-8") as f:
            local_config = json.load(f)
        config = _deep_merge(config, local_config)

    if apply_env:
        for env_var, (dotted_path, cast_type) in ENV_OVERRIDES.items():
            env_value = os.environ.get(env_var)
            if env_value is not None:
                if env_var in ENV_EMPTY_AS_UNSET and not env_value.strip():
                    continue
                if env_var in ENV_ABSOLUTE_ONLY and not Path(env_value).is_absolute():
                    raise ValueError(
                        f"ENV override '{env_var}' must be an absolute path, "
                        f"got relative: '{env_value}'"
                    )
                try:
                    _set_nested(config, dotted_path, cast_type(env_value))
                except (ValueError, TypeError):
                    raise ValueError(
                        f"ENV override '{env_var}' has invalid value '{env_value}' "
                        f"(expected {cast_type.__name__})."
                    ) from None

    config["_bundle_root"] = str(bundle_root)

    if normalize_paths:
        config = _normalize_paths(config, bundle_root)
        # Preserve _bundle_root after normalization
        config["_bundle_root"] = str(bundle_root)

    return config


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
    "runtime.local.json / ENV Spark host supplied; worker LLM path unavailable "
    "until provisioned. Set spark.endpoint in config/runtime.local.json or "
    "GEPETTO_SPARK_ENDPOINT / GEPETTO_SPARK_HOST."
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

      * An ENV override (``GEPETTO_SPARK_ENDPOINT`` or ``GEPETTO_SPARK_HOST``)
        present -> provisioned -> ``False``.
      * ``runtime.local.json`` with a ``spark.endpoint`` / ``spark.host`` ->
        provisioned -> ``False`` (even if it points at loopback -- that is a
        deliberate local-Spark choice, not the unprovisioned default).
      * Otherwise the effective endpoint IS the committed base default; return
        ``True`` only when that base host is loopback (so a future non-loopback
        committed default would not falsely warn).
    """
    if os.environ.get("GEPETTO_SPARK_ENDPOINT") or os.environ.get(
        "GEPETTO_SPARK_HOST"
    ):
        return False

    if bundle_root is None:
        bundle_root = resolve_bundle_root()
    bundle_root = Path(bundle_root).resolve()

    local_path = bundle_root / "config" / "runtime.local.json"
    if local_path.is_file():
        try:
            with open(local_path, "r", encoding="utf-8") as f:
                local = json.load(f)
            spark = local.get("spark") or {}
            if spark.get("endpoint") or spark.get("host"):
                return False
        except (OSError, ValueError):
            # Unreadable local file -> treat as no override; fall through.
            pass

    base_path = bundle_root / "config" / "runtime.json"
    try:
        with open(base_path, "r", encoding="utf-8") as f:
            base = json.load(f)
    except (OSError, ValueError):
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


def print_resolved_config(config: Optional[Dict] = None) -> str:
    """Print resolved configuration (human-readable, secrets redacted); loads
    fresh config if none is passed. Returns the formatted string (also to stdout)."""
    if config is None:
        config = load_config()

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
    except (FileNotFoundError, ValueError) as e:
        print(f"ERROR: {e}")
        raise SystemExit(1) from e
