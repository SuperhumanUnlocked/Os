"""
---
Header_Standard: "V1.4"
Title: "Policy Schema Validation v2.2 Backward-Compatible"
DocType: "Code"
System: "Gepetto"
Component: "Gepetto.Gateway.PolicySchema"
FilePath: "Gepetto/System/gateway/policy/schema.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: "Validates trust_policy.json v2.2 with backward compatibility for external_clients and trust_levels. Pre-compiles redaction patterns, enforces SemVer and type safety."
DocID: "7f6e0b3a-6d9b-4e9c-8c91-9c2b4ef3d7a1"
Visibility: "Visible"
Calls: []
DependsOn: []
---

Policy Schema Validation for Gateway v2.2

Backward-compatible with v2.1:
- Accepts both "clients" and "external_clients" (deprecated)
- Supports optional "trust_levels" field (levels 1-5)
- Pre-compiles redaction regex patterns with re.UNICODE
- Enforces SemVer version format
- Validates model_allowlist types (str: bool)
- Whitelists budget keys (daily, hourly)
- Empty redaction patterns list is allowed (no redaction)

Deprecation tracking:
- Policy.deprecated_keys contains list of deprecated fields used
- Metrics are incremented in hot_reload.py based on this list
"""

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


class PolicyValidationError(Exception):
    """Raised when policy validation fails"""
    def __init__(self, message: str, field: Optional[str] = None, 
                 value: Optional[str] = None, reason: Optional[str] = None):
        self.field = field
        self.value = value
        self.reason = reason
        super().__init__(message)


@dataclass(frozen=True)
class ClientConfig:
    """Per-client configuration (immutable)"""
    trust: int
    budget: Dict[str, int]
    
    def __post_init__(self):
        # Trust level validation
        if self.trust not in {1, 2, 3, 4, 5}:
            raise PolicyValidationError(
                f"Invalid trust level: {self.trust}",
                field="client.trust",
                value=str(self.trust),
                reason="Must be 1-5"
            )
        
        # Budget keys whitelist
        allowed_keys = {"daily", "hourly"}
        unknown_keys = set(self.budget.keys()) - allowed_keys
        if unknown_keys:
            raise PolicyValidationError(
                f"Unknown budget keys: {unknown_keys}",
                field="client.budget",
                value=",".join(sorted(unknown_keys)),
                reason="Allowed keys: daily, hourly"
            )
        
        # Budget values validation
        for key, val in self.budget.items():
            if not isinstance(val, int) or val <= 0:
                raise PolicyValidationError(
                    f"Invalid budget value: {val}",
                    field=f"client.budget.{key}",
                    value=str(val),
                    reason="Must be positive integer"
                )


@dataclass(frozen=True)
class BudgetConfig:
    """Global budget configuration (immutable)"""
    default_max_tokens: int
    
    def __post_init__(self):
        if self.default_max_tokens <= 0:
            raise PolicyValidationError(
                "Invalid default_max_tokens",
                field="budgets.default_max_tokens",
                value=str(self.default_max_tokens),
                reason="Must be positive"
            )


@dataclass(frozen=True)
class RedactionConfig:
    """Redaction configuration with compiled patterns (immutable)
    
    Note: Empty patterns list is allowed and means no redaction.
    """
    patterns: List[str]
    compiled: List[re.Pattern] = field(init=False, repr=False, compare=False)
    
    def __post_init__(self):
        """Pre-compile regex patterns at load time with re.UNICODE"""
        if not isinstance(self.patterns, list):
            raise PolicyValidationError(
                "patterns must be a list",
                field="redaction.patterns",
                value=str(type(self.patterns).__name__)
            )
        
        compiled_patterns = []
        for i, pattern in enumerate(self.patterns):
            try:
                compiled_patterns.append(re.compile(pattern, re.UNICODE))
            except re.error as e:
                raise PolicyValidationError(
                    f"Invalid regex pattern: {pattern}",
                    field=f"redaction.patterns[{i}]",
                    value=pattern,
                    reason=str(e)
                )
        
        # Bypass frozen dataclass for internal field
        object.__setattr__(self, 'compiled', compiled_patterns)


@dataclass(frozen=True)
class Policy:
    """Immutable policy snapshot"""
    version: str
    revision: int
    clients: Dict[str, ClientConfig]
    model_allowlist: Dict[str, bool]
    budgets: BudgetConfig
    redaction: RedactionConfig
    trust_levels: Dict[str, Dict] = field(default_factory=dict)
    external_providers: Dict[str, Dict] = field(default_factory=dict)
    deprecated_keys: List[str] = field(default_factory=list)
    unknown_keys: List[str] = field(default_factory=list)
    
    def is_model_allowed(self, model: str) -> bool:
        """Check if model is in allowlist"""
        return self.model_allowlist.get(model, False)
    
    def get_client_trust(self, client_id: str) -> int:
        """Get trust level for client"""
        client = self.clients.get(client_id)
        if not client:
            raise KeyError(f"Unknown client: {client_id}")
        return client.trust
    
    def get_level_defaults(self, level: int) -> Dict:
        """
        Get trust level defaults (optional feature for backward compatibility).
        Used by legacy redaction defaults when trust_levels present.
        """
        return self.trust_levels.get(str(level), {})


def validate_policy(data: dict) -> Policy:
    """
    Validate and construct Policy from JSON data.
    
    Backward compatibility:
    - Accepts "clients" or "external_clients" (deprecated)
    - Accepts optional "trust_levels" field (levels 1-5)
    - Tracks deprecation usage via deprecated_keys field
    
    Args:
        data: Raw JSON dict from trust_policy.json
        
    Returns:
        Validated Policy object with deprecated_keys list
        
    Raises:
        PolicyValidationError: On validation failure with structured error info
    """
    deprecated_keys = []
    
    # Version validation (SemVer)
    version = data.get("version")
    if not isinstance(version, str) or not re.match(r"^\d+\.\d+\.\d+$", version):
        raise PolicyValidationError(
            "Invalid 'version' (SemVer x.y.z required)",
            field="version",
            value=str(version),
            reason="Must match pattern: x.y.z (e.g., 2.2.0)"
        )
    
    # Revision validation
    if "revision" not in data:
        raise PolicyValidationError("Missing 'revision'", field="revision")
    
    revision = data["revision"]
    if not isinstance(revision, int) or revision <= 0:
        raise PolicyValidationError(
            f"Invalid revision: {revision}",
            field="revision",
            value=str(revision),
            reason="Must be positive integer"
        )
    
    # Backward-compatible client field
    clients_data = data.get("clients")
    if clients_data is None:
        clients_data = data.get("external_clients")
        if clients_data is None:
            raise PolicyValidationError(
                "Missing 'clients' or 'external_clients'",
                field="clients"
            )
        deprecated_keys.append("external_clients")
    
    if not isinstance(clients_data, dict) or not clients_data:
        raise PolicyValidationError(
            "Clients must be non-empty object",
            field="clients"
        )
    
    # Parse clients with input hardening
    clients = {}
    for client_id, config in clients_data.items():
        if not isinstance(config, dict):
            raise PolicyValidationError(
                "Client config must be object",
                field=f"clients.{client_id}"
            )
        if "trust" not in config:
            raise PolicyValidationError(
                "Missing client trust",
                field=f"clients.{client_id}.trust"
            )
        if "budget" not in config or not isinstance(config["budget"], dict):
            raise PolicyValidationError(
                "Missing/invalid budget",
                field=f"clients.{client_id}.budget"
            )
        if not config["budget"]:
            raise PolicyValidationError(
                "Empty budget not allowed",
                field=f"clients.{client_id}.budget",
                reason="At least one budget limit (daily/hourly) required"
            )
        
        clients[client_id] = ClientConfig(
            trust=config["trust"],
            budget=config["budget"]
        )
    
    # Model allowlist validation (type-safe, non-empty)
    model_allowlist = data.get("model_allowlist")
    if not isinstance(model_allowlist, dict) or not model_allowlist:
        raise PolicyValidationError(
            "model_allowlist cannot be empty",
            field="model_allowlist"
        )
    
    for model_name, enabled in model_allowlist.items():
        if not isinstance(model_name, str) or not isinstance(enabled, bool):
            raise PolicyValidationError(
                "model_allowlist must be {str: bool}",
                field="model_allowlist",
                value=f"{model_name}:{enabled}",
                reason="Keys must be strings, values must be booleans"
            )
        if not model_name or model_name.strip() != model_name:
            raise PolicyValidationError(
                "Model names must be non-empty, no leading/trailing spaces",
                field="model_allowlist",
                value=model_name
            )
    
    # At least one model must be enabled
    if not any(model_allowlist.values()):
        raise PolicyValidationError(
            "model_allowlist has no enabled models",
            field="model_allowlist",
            reason="At least one enabled model (value=true) required"
        )
    
    # Budgets
    budgets_data = data.get("budgets", {})
    budgets = BudgetConfig(
        default_max_tokens=budgets_data.get("default_max_tokens", 8192)
    )
    
    # Redaction (with pre-compiled patterns)
    redaction_data = data.get("redaction", {})
    redaction = RedactionConfig(
        patterns=redaction_data.get("patterns", [])
    )
    
    # Trust levels (optional, backward-compatible, strict validation)
    trust_levels = data.get("trust_levels", {})
    if not isinstance(trust_levels, dict):
        raise PolicyValidationError(
            "trust_levels must be an object",
            field="trust_levels"
        )
    for k, v in trust_levels.items():
        if k not in {"1", "2", "3", "4", "5"}:
            raise PolicyValidationError(
                "Unknown trust level key",
                field=f"trust_levels.{k}",
                value=k,
                reason="Must be '1', '2', '3', '4', or '5'"
            )
        if not isinstance(v, dict):
            raise PolicyValidationError(
                "trust_levels entries must be objects",
                field=f"trust_levels.{k}",
                value=type(v).__name__
            )
    
    # Unknown top-level keys tracking (for hot_reload.py warnings)
    known_keys = {
        "version", "revision", "clients", "external_clients",
        "trust_levels", "model_allowlist", "budgets", "redaction",
        "external_providers"
    }
    unknown_keys = sorted(set(data.keys()) - known_keys)
    
    # External providers (optional, for WP-5)
    external_providers = data.get("external_providers", {})
    if not isinstance(external_providers, dict):
        raise PolicyValidationError(
            "external_providers must be an object",
            field="external_providers"
        )
    
    return Policy(
        version=version,
        revision=revision,
        clients=clients,
        model_allowlist=model_allowlist,
        budgets=budgets,
        redaction=redaction,
        trust_levels=trust_levels,
        external_providers=external_providers,
        deprecated_keys=deprecated_keys,
        unknown_keys=unknown_keys
    )
