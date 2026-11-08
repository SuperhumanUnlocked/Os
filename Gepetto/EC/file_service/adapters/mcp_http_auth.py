"""Cloudflare Access guard for the MCP-over-HTTP transport (BL-184 AP-2).

An ASGI wrapper around the FastMCP HTTP app. A request reaches the inner app
only after all four of these hold, checked in this order:

  1. Shape: an HTTP request on exactly ``/mcp`` with GET, POST or DELETE.
  2. Assertion: exactly one ``Cf-Access-Jwt-Assertion`` header of bounded size,
     and the injected verifier accepts it. In production that verifier is a
     ``JWTVerifier`` (RS256 only, exact issuer and audience, JWKS taken from
     the policy issuer).
  3. Claim gate: the checks the verifier does not make. ``exp`` is required
     and must lie in the future; ``nbf`` must not lie in the future; ``iat``
     must not lie further ahead than the skew; ``type`` must be ``app``;
     ``sub`` must be non-empty; the normalized ``email`` must equal the
     policy's. Issuer and audience are checked again here, so an empty
     verifier config cannot open the gate.
  4. Binding: ``resolve_identity`` on every request, with the fixed client id
     and this process's anchor. Only RESOLVED passes, so a deactivated client
     or binding is refused on its next request.

On success the inner app receives the original scope, receive and send,
unchanged. Lifespan events pass straight through.

Status codes: 404 for a wrong path, 405 for a wrong verb, 401 when no valid
assertion is presented (missing, malformed, unverifiable, or failing the claim
gate), 403 for a valid assertion that is not authorized (email mismatch, or a
binding that does not resolve, including an MK read error). Refusal bodies are
fixed strings that never echo request content.

The guard keeps no auth state between requests. It never logs the assertion,
the anchor or the body. The client id comes only from the policy, never from
the request. There is no Host or Origin allowlist: the assertion is the only
admission evidence.

Import seam: MK identity is reached only through ``identity_resolver``, EC's
existing seam onto it. This module adds no EC -> MK import edge (that
direction is forbidden and pinned).
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from fastmcp.server.auth.providers.jwt import JWTVerifier

from ..identity_resolver import ResolvedFrom, resolve_identity

if TYPE_CHECKING:
    import httpx2
    from fastmcp.server.auth import AccessToken

    from Gepetto.MK.governance.store import MKStore

_logger = logging.getLogger(__name__)

#: The only path the guard admits; anything else is 404 before any auth work.
MCP_PATH = "/mcp"
#: Streamable-HTTP verbs. Stateless JSON mode answers GET/DELETE itself.
ALLOWED_METHODS = frozenset({"GET", "POST", "DELETE"})
#: Lower-case ASGI header name of the Cloudflare Access assertion.
ASSERTION_HEADER = b"cf-access-jwt-assertion"
#: Upper bound on the assertion header value. Cloudflare app tokens are ~1 KiB.
MAX_ASSERTION_BYTES = 8192
#: Largest accepted lead of ``iat`` over the local clock, in seconds.
MAX_IAT_SKEW_SECONDS = 60
#: Cloudflare Access publishes its signing keys under the team domain.
JWKS_PATH = "/cdn-cgi/access/certs"
#: Cloudflare Access application tokens carry ``type == "app"``.
APP_TOKEN_TYPE = "app"

_COMPACT_JWS = re.compile(rb"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")

VerifyAssertion = Callable[[str], Awaitable["AccessToken | None"]]
ASGIApp = Callable[..., Awaitable[None]]


def _normalize_email(value: str) -> str:
    return value.strip().lower()


@dataclass(frozen=True)
class CloudflarePolicy:
    """The config-derived admission policy. Construction refuses an empty or
    malformed field, so a guard can never run with an open policy.

    ``issuer`` is the Access team domain exactly as the ``iss`` claim carries
    it: ``https://<team>.cloudflareaccess.com``, with no path, query, fragment
    or trailing slash.
    """

    issuer: str
    audience: str
    allowed_email: str
    client_id: str = "external_3"

    def __post_init__(self) -> None:
        for name in ("issuer", "audience", "allowed_email", "client_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"CloudflarePolicy.{name} must be a non-empty string")
            if value != value.strip():
                raise ValueError(f"CloudflarePolicy.{name} has surrounding whitespace")
        parts = urlsplit(self.issuer)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.path
            or parts.query
            or parts.fragment
            or parts.username is not None
            or parts.password is not None
        ):
            raise ValueError(
                "CloudflarePolicy.issuer must be a bare https origin "
                "(https://<team>.cloudflareaccess.com)"
            )
        local, at, domain = self.allowed_email.partition("@")
        if not at or not local or not domain:
            raise ValueError("CloudflarePolicy.allowed_email must be an email address")

    @property
    def jwks_url(self) -> str:
        """The JWKS endpoint, derived from the issuer only."""
        return self.issuer + JWKS_PATH


def build_assertion_verifier(
    policy: CloudflarePolicy, *, http_client: "httpx2.AsyncClient | None" = None
) -> JWTVerifier:
    """The production verifier for ``policy``: RS256 only, exact issuer and
    audience, keys from ``policy.jwks_url``. Pass ``verifier.verify_token`` to
    the guard as ``verify_assertion``. ``http_client`` only replaces the
    transport (tests serve a local JWKS through it)."""
    return JWTVerifier(
        jwks_uri=policy.jwks_url,
        issuer=policy.issuer,
        audience=policy.audience,
        algorithm="RS256",
        http_client=http_client,
    )


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _audience_matches(aud: Any, expected: str) -> bool:
    if isinstance(aud, str):
        return aud == expected
    if isinstance(aud, list):
        return expected in aud
    return False


def claims_admitted(
    claims: Mapping[str, Any], policy: CloudflarePolicy, now: float
) -> bool:
    """The EC claim gate over signature-verified claims (email excluded).

    True only if: ``exp`` is present, numeric and after ``now``; ``nbf``, if
    present, is numeric and not after ``now``; ``iat`` is present, numeric and
    not after ``now + MAX_IAT_SKEW_SECONDS``; ``type`` is ``app``; ``sub`` is a
    non-empty string; ``iss`` and ``aud`` match the policy.
    """
    exp = claims.get("exp")
    if not _is_number(exp) or not exp > now:
        return False
    if "nbf" in claims:
        nbf = claims["nbf"]
        if not _is_number(nbf) or nbf > now:
            return False
    iat = claims.get("iat")
    if not _is_number(iat) or iat > now + MAX_IAT_SKEW_SECONDS:
        return False
    if claims.get("type") != APP_TOKEN_TYPE:
        return False
    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        return False
    if claims.get("iss") != policy.issuer:
        return False
    return _audience_matches(claims.get("aud"), policy.audience)


def email_admitted(claims: Mapping[str, Any], policy: CloudflarePolicy) -> bool:
    """True iff the ``email`` claim, normalized, equals the policy email."""
    email = claims.get("email")
    return isinstance(email, str) and _normalize_email(email) == _normalize_email(
        policy.allowed_email
    )


_REFUSALS: dict[int, bytes] = {
    401: b'{"error":"unauthorized"}',
    403: b'{"error":"forbidden"}',
    404: b'{"error":"not_found"}',
    405: b'{"error":"method_not_allowed"}',
}


class CloudflareMcpGuard:
    """ASGI guard: see the module docstring for the admission order."""

    def __init__(
        self,
        inner: ASGIApp,
        *,
        verify_assertion: VerifyAssertion,
        mk_store: "MKStore",
        policy: CloudflarePolicy,
        process_anchor: str,
    ) -> None:
        if not callable(inner):
            raise TypeError("inner must be an ASGI callable")
        if not callable(verify_assertion):
            raise TypeError("verify_assertion must be callable")
        if mk_store is None:
            raise ValueError("mk_store is required")
        if not isinstance(policy, CloudflarePolicy):
            raise TypeError("policy must be a CloudflarePolicy")
        if not isinstance(process_anchor, str) or not process_anchor.strip():
            raise ValueError("process_anchor must be a non-empty string")
        self._inner = inner
        self._verify = verify_assertion
        self._mk_store = mk_store
        self._policy = policy
        self._anchor = process_anchor

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        kind = scope.get("type")
        if kind == "lifespan":
            await self._inner(scope, receive, send)
            return
        if kind == "websocket":
            _logger.info("MCP HTTP guard refused: websocket")
            await send({"type": "websocket.close", "code": 1008})
            return
        if kind != "http":
            _logger.info("MCP HTTP guard refused: scope type")
            return
        status = await self._admit(scope)
        if status is None:
            await self._inner(scope, receive, send)
            return
        await _refuse(send, status)

    async def _admit(self, scope: dict) -> int | None:
        """None when admitted, else the refusal status."""
        if scope.get("path") != MCP_PATH:
            return _refused(404, "path")
        if scope.get("method") not in ALLOWED_METHODS:
            return _refused(405, "method")

        values = [
            v for k, v in scope.get("headers", ()) if k.lower() == ASSERTION_HEADER
        ]
        if len(values) != 1:
            return _refused(401, "assertion header count")
        raw = values[0]
        if len(raw) > MAX_ASSERTION_BYTES or not _COMPACT_JWS.fullmatch(raw):
            return _refused(401, "assertion header shape")

        try:
            token = await self._verify(raw.decode("ascii"))
        except Exception as exc:  # fail closed on any verifier error
            return _refused(401, f"verifier error {type(exc).__name__}")
        if token is None:
            return _refused(401, "assertion not verified")

        claims = token.claims if isinstance(token.claims, Mapping) else {}
        if not claims_admitted(claims, self._policy, time.time()):
            return _refused(401, "claim gate")
        if not email_admitted(claims, self._policy):
            return _refused(403, "email")

        try:
            resolution = await asyncio.to_thread(self._resolve)
        except Exception as exc:  # MK IO error -> deny, never open
            return _refused(403, f"identity read error {type(exc).__name__}")
        if resolution.failure is not None or resolution.outcome != "resolved":
            failure = (
                resolution.failure.value if resolution.failure is not None else "?"
            )
            return _refused(403, f"identity {failure}")
        return None

    def _resolve(self) -> Any:
        return resolve_identity(
            self._mk_store,
            client_id=self._policy.client_id,
            presented_value=self._anchor,
            resolved_from=ResolvedFrom.PROCESS_ENV,
        )


def _refused(status: int, reason: str) -> int:
    _logger.info("MCP HTTP guard refused (%d): %s", status, reason)
    return status


async def _refuse(send: Callable, status: int) -> None:
    body = _REFUSALS[status]
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
        (b"cache-control", b"no-store"),
    ]
    if status == 405:
        headers.append((b"allow", b"GET, POST, DELETE"))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


__all__ = [
    "ALLOWED_METHODS",
    "ASSERTION_HEADER",
    "MAX_ASSERTION_BYTES",
    "MAX_IAT_SKEW_SECONDS",
    "MCP_PATH",
    "CloudflareMcpGuard",
    "CloudflarePolicy",
    "build_assertion_verifier",
    "claims_admitted",
    "email_admitted",
]
