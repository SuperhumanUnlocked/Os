"""Router configuration: router.yaml plus Registry-based runtime loading and
validation; MainHost topology comes from the typed Gepetto config.
"""

from .loader import load_config
from .runtimes_loader import (
    ConfigurationError,
    ProfileProjectionErrorCode,
    ProfileProjectionIssue,
    load_from_registry,
)
from .runtimes_schema import (
    HeavyConfig,
    HeavyState,
    OllamaConfig,
    ProfileConfig,
    RuntimesConfig,
)
from .schema import RouterConfig

__all__ = [
    # Router-owned YAML (backends, engines, health)
    "RouterConfig",
    "load_config",
    # Registry-sourced runtime profiles
    "RuntimesConfig",
    "HeavyState",
    "OllamaConfig",
    "HeavyConfig",
    "ProfileConfig",
    "load_from_registry",
    "ConfigurationError",
    # Contained per-row projection failures (consumed by deploy-state readers)
    "ProfileProjectionIssue",
    "ProfileProjectionErrorCode",
]
