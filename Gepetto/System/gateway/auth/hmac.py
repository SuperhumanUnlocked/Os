"""
---
Header_Standard: "V1.4"
Title: "HMAC Signature Verification"
DocType: "Code"
System: "Gepetto"
Component: "Gepetto.Gateway.Auth.HMAC"
FilePath: "Gepetto/System/gateway/auth/hmac.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Timing-safe HMAC-SHA256 signature verification for Gateway authentication."
DocID: "gw-auth-hmac-001"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

"""
Purpose: Verify base64(HMAC-SHA256(secret, body)) with constant-time comparison
Run: Called from api/server.py for every authenticated request
Dependencies: hmac, hashlib, base64 (Python stdlib)
Error handling: Returns False on invalid signature, never raises
"""

import hmac
import hashlib
import base64


def verify_signature(secret: bytes, body: bytes, given_b64: str) -> bool:
    """
    Verify HMAC-SHA256 signature using constant-time comparison.
    
    Args:
        secret: Shared HMAC secret key
        body: Request body bytes to verify
        given_b64: Base64-encoded signature from request header
        
    Returns:
        True if signature is valid, False otherwise
    """
    mac = hmac.new(secret, body, hashlib.sha256).digest()
    expected = base64.b64encode(mac).decode("ascii")
    # Timing-safe comparison to prevent timing attacks
    return hmac.compare_digest(expected, given_b64 or "")
