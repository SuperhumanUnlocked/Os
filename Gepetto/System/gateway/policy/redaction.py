"""
---
Header_Standard: "V1.4"
Title: "Redaction Engine - Field-Selective with Soft-Cap"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Security.Gateway.Redaction"
FilePath: "Gepetto/System/gateway/policy/redaction.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: "Field-selective redaction with 64KB soft-cap. Applies regex patterns from redaction_patterns.json to specified fields only."
DocID: "wp4s2-redaction"
Visibility: "Visible"
Calls: ["Gepetto.Security.Gateway.Policy"]
DependsOn: []
---
"""

"""Field-selective redaction engine with soft-cap handling.

Provides:
- Regex-based pattern matching
- Field whitelist (only redact specified fields)
- 64KB soft-cap (partial redaction for large payloads)
- Metadata tracking (redaction status)

Example:
    from policy import load_policy, load_redaction_patterns
    from policy.redaction import load_patterns, redact_payload
    
    policy = load_policy()
    patterns_dict = load_redaction_patterns()
    
    patterns = load_patterns(patterns_dict)
    fields = ["prompt", "response"]
    
    redacted, meta = redact_payload(request, patterns, fields)
    # meta = {"status": "full", "redacted_fields": ["prompt"]}
"""

import json
import re
from typing import Dict, List, Any, Tuple

__version__ = "1.0.0"

__all__ = ["load_patterns", "redact_payload"]


def load_patterns(patterns_dict: Dict) -> List[Dict]:
    """Extract and compile regex patterns from patterns dict.
    
    Args:
        patterns_dict: Loaded redaction_patterns.json
        
    Returns:
        List of {name, regex_compiled, replacement} dicts
        
    Example:
        >>> patterns = load_patterns({"patterns": [{"regex": "SECRET=\\S+", "replacement": "[SECRET]"}]})
        >>> len(patterns)
        1
    """
    compiled = []
    
    for pattern in patterns_dict.get("patterns", []):
        try:
            compiled.append({
                "name": pattern.get("name", "unnamed"),
                "regex": re.compile(pattern["regex"], re.IGNORECASE),
                "replacement": pattern["replacement"]
            })
        except re.error as e:
            # Skip invalid patterns with warning (logged elsewhere)
            continue
    
    return compiled


def _truncate_utf8(text: str, max_bytes: int) -> str:
    """Truncate string to max_bytes on UTF-8 boundary.
    
    Args:
        text: Input string
        max_bytes: Maximum bytes allowed
        
    Returns:
        Truncated string (safe UTF-8)
    """
    encoded = text.encode('utf-8')
    if len(encoded) <= max_bytes:
        return text
    
    # Backtrack to avoid splitting UTF-8 code point
    cut = max_bytes
    while cut > 0 and (encoded[cut] & 0b11000000) == 0b10000000:
        cut -= 1
    
    return encoded[:cut].decode('utf-8', errors='ignore')


def redact_payload(
    payload: Dict,
    patterns: List[Dict],
    fields: List[str],
    soft_cap_bytes: int = 65536
) -> Tuple[Dict, Dict]:
    """Redact sensitive fields in payload.
    
    Only processes fields in the whitelist. Large payloads (>soft_cap)
    get partial redaction (critical fields only).
    
    Args:
        payload: Request/response dict
        patterns: Compiled pattern list from load_patterns()
        fields: Field whitelist (e.g., ["prompt", "response"])
        soft_cap_bytes: Size limit for full redaction (default: 64KB)
        
    Returns:
        (redacted_payload, metadata)
        metadata contains:
        - "status": "full" | "partial_due_to_size" | "none"
        - "redacted_fields": list of actually redacted fields
        
    Example:
        >>> payload = {"prompt": "SECRET=abc123", "other": "data"}
        >>> patterns = [{"regex": re.compile("SECRET=\\S+"), "replacement": "[SECRET]"}]
        >>> redacted, meta = redact_payload(payload, patterns, ["prompt"])
        >>> redacted["prompt"]
        '[SECRET]'
        >>> meta["redacted_fields"]
        ['prompt']
    """
    # Check payload size
    payload_str = json.dumps(payload, ensure_ascii=False)
    payload_size = len(payload_str.encode('utf-8'))
    
    # Critical fields always redacted (even in large payloads)
    critical_fields = {"prompt", "response"}
    
    result = payload.copy()
    redacted_fields = []
    truncated_fields = []
    truncated_bytes = {}
    
    # Determine redaction strategy
    if payload_size > soft_cap_bytes:
        # Partial: only critical fields
        active_fields = [f for f in fields if f in critical_fields]
        status = "partial_due_to_size"
    else:
        # Full: all whitelisted fields
        active_fields = fields
        status = "full"
    
    # Redact each field
    for field in active_fields:
        if field in result and isinstance(result[field], str):
            original = result[field]
            
            # Step 1: Apply regex patterns
            redacted = _apply_patterns(original, patterns)
            
            if redacted != original:
                redacted_fields.append(field)
            
            # Step 2: Per-field truncation
            field_bytes = len(redacted.encode('utf-8'))
            if field_bytes > soft_cap_bytes:
                truncated = _truncate_utf8(redacted, soft_cap_bytes)
                truncated_fields.append(field)
                truncated_bytes[field] = field_bytes - len(truncated.encode('utf-8'))
                result[field] = truncated
            else:
                result[field] = redacted
    
    # Handle nested fields (e.g., "sources" as list of dicts)
    if "sources" in active_fields and "sources" in result:
        if isinstance(result["sources"], list):
            for i, source in enumerate(result["sources"]):
                if isinstance(source, dict):
                    for key in ["excerpt", "full_text", "content"]:
                        if key in source and isinstance(source[key], str):
                            original = source[key]
                            redacted = _apply_patterns(original, patterns)
                            if redacted != original:
                                result["sources"][i][key] = redacted
                                if "sources" not in redacted_fields:
                                    redacted_fields.append("sources")
    
    metadata = {
        "status": status if redacted_fields or truncated_fields else "none",
        "redacted_fields": redacted_fields,
        "truncated_fields": truncated_fields,
        "truncated_bytes": truncated_bytes,
        "payload_size_bytes": payload_size
    }
    
    if status == "partial_due_to_size":
        metadata["soft_cap_bytes"] = soft_cap_bytes
    
    return result, metadata


def _apply_patterns(text: str, patterns: List[Dict]) -> str:
    """Apply all patterns to text string.
    
    Args:
        text: Input text
        patterns: List of compiled patterns
        
    Returns:
        Redacted text
        
    Example:
        >>> patterns = [{"regex": re.compile("SECRET=\\S+"), "replacement": "[SECRET]"}]
        >>> _apply_patterns("SECRET=abc123 TOKEN=xyz", patterns)
        '[SECRET] TOKEN=xyz'
    """
    result = text
    
    for pattern in patterns:
        try:
            result = pattern["regex"].sub(pattern["replacement"], result)
        except Exception:
            # Skip pattern on error
            continue
    
    return result
