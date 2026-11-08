"""BL-184 AP-2: the Cloudflare Access guard in front of the MCP HTTP app.

Everything runs in-process: an ASGI spy stands in for the FastMCP app, the
verifier is the production ``build_assertion_verifier`` reading a local JWKS
through an injected ``httpx2`` mock transport, and MK is a temp governance DB.
Tokens are signed here with stdlib RSA (PKCS#1 v1.5), so the matrix controls
every header and claim byte, including absent ones.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import httpx2
import pytest
from fastmcp.server.auth.providers.jwt import RSAKeyPair

from Gepetto.EC.file_service.adapters import mcp_http_auth
from Gepetto.EC.file_service.adapters.mcp_http_auth import (
    MAX_ASSERTION_BYTES,
    CloudflareMcpGuard,
    CloudflarePolicy,
    build_assertion_verifier,
)
from Gepetto.EC.file_service.test_support import seed_anchor_binding
from Gepetto.MK.governance.identity import BindingKind, BindingSpec
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.testing import (
    provision_test_governance_db,
    seed_unbound_client_for_resolver_test,
)
from Gepetto.MK.governance.tooling import GovernanceTooling

ISSUER = "https://gepetto-test.cloudflareaccess.com"
AUDIENCE = "aud-0123456789abcdef"
EMAIL = "Owner@Example.com"
CLIENT_ID = "external_3"
ANCHOR = "anchor-bl184-ap2-0001"
KID = "kid-current"


# ---------------------------------------------------------------------------
# Stdlib RSA signing (no direct joserfc / cryptography use)
# ---------------------------------------------------------------------------


def _tlv(buf: bytes, i: int) -> tuple[int, bytes, int]:
    tag, length = buf[i], buf[i + 1]
    i += 2
    if length & 0x80:
        n = length & 0x7F
        length = int.from_bytes(buf[i : i + n], "big")
        i += n
    return tag, buf[i : i + length], i + length


def _children(body: bytes) -> list[bytes]:
    out, i = [], 0
    while i < len(body):
        _tag, value, i = _tlv(body, i)
        out.append(value)
    return out


@dataclass(frozen=True)
class _Key:
    n: int
    e: int
    d: int
    public_pem: str


def _load_key(pair: RSAKeyPair) -> _Key:
    pem = pair.private_key.get_secret_value()
    der = base64.b64decode("".join(ln for ln in pem.splitlines() if "-----" not in ln))
    _version, _alg, octets = _children(_tlv(der, 0)[1])
    ints = _children(_tlv(octets, 0)[1])
    n, e, d = (int.from_bytes(v, "big") for v in ints[1:4])
    return _Key(n=n, e=e, d=d, public_pem=pair.public_key)


_DIGEST_INFO = {
    "RS256": (hashlib.sha256, bytes.fromhex("3031300d060960864801650304020105000420")),
    "RS384": (hashlib.sha384, bytes.fromhex("3041300d060960864801650304020205000430")),
}


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _rsa_sign(key: _Key, alg: str, message: bytes) -> bytes:
    digest, prefix = _DIGEST_INFO[alg]
    t = prefix + digest(message).digest()
    k = (key.n.bit_length() + 7) // 8
    em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return pow(int.from_bytes(em, "big"), key.d, key.n).to_bytes(k, "big")


def _jwt(header: dict, payload: dict, key: _Key) -> str:
    signing_input = (
        _b64(json.dumps(header, separators=(",", ":")).encode())
        + "."
        + _b64(json.dumps(payload, separators=(",", ":")).encode())
    ).encode("ascii")
    alg = header.get("alg")
    if alg in _DIGEST_INFO:
        sig = _rsa_sign(key, alg, signing_input)
    elif alg == "HS256":  # key confusion: the public PEM as HMAC secret
        sig = hmac.new(key.public_pem.encode(), signing_input, hashlib.sha256).digest()
    else:
        sig = b""
    return signing_input.decode("ascii") + "." + _b64(sig)


_KEY = _load_key(RSAKeyPair.generate())
_OTHER_KEY = _load_key(RSAKeyPair.generate())


def _jwks() -> dict:
    def enc(v: int) -> str:
        return _b64(v.to_bytes((v.bit_length() + 7) // 8, "big"))

    return {
        "keys": [
            {
                "kty": "RSA",
                "kid": KID,
                "use": "sig",
                "alg": "RS256",
                "n": enc(_KEY.n),
                "e": enc(_KEY.e),
            }
        ]
    }


_DROP = object()


def _token(*, header: dict | None = None, key: _Key = _KEY, **overrides: Any) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "aud": [AUDIENCE],
        "email": "owner@example.com",
        "exp": now + 300,
        "iat": now,
        "nbf": now,
        "iss": ISSUER,
        "sub": "7335d417-61da-459d-899c-0a01c76a2f94",
        "type": "app",
    }
    for name, value in overrides.items():
        if value is _DROP:
            claims.pop(name, None)
        else:
            claims[name] = value
    return _jwt(header or {"alg": "RS256", "kid": KID, "typ": "JWT"}, claims, key)


# ---------------------------------------------------------------------------
# ASGI harness
# ---------------------------------------------------------------------------


class _SpyApp:
    """Stands in for the FastMCP app; records every call it receives."""

    def __init__(self) -> None:
        self.calls: list[tuple[dict, bytes]] = []

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "lifespan":
            message = await receive()
            self.calls.append((scope, message["type"].encode()))
            await send({"type": "lifespan.startup.complete"})
            return
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if not message.get("more_body"):
                break
        self.calls.append((scope, body))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"inner"})


def _scope(
    *,
    method="POST",
    path="/mcp",
    assertion: list[str] | None = None,
    extra: tuple[tuple[bytes, bytes], ...] = (),
) -> dict:
    headers = [(b"host", b"mcp.example.com"), (b"content-type", b"application/json")]
    headers += [
        (b"cf-access-jwt-assertion", a.encode("ascii")) for a in assertion or ()
    ]
    headers += list(extra)
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8000),
    }


def _drive(app, scope: dict, body: bytes = b"") -> list[dict]:
    async def run() -> list[dict]:
        inbox = [{"type": "http.request", "body": body, "more_body": False}]
        sent: list[dict] = []

        async def receive():
            return inbox.pop(0) if inbox else {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        await app(scope, receive, send)
        return sent

    return asyncio.run(run())


def _status(sent: list[dict]) -> int | None:
    starts = [m for m in sent if m["type"] == "http.response.start"]
    return starts[0]["status"] if starts else None


def _body(sent: list[dict]) -> bytes:
    return b"".join(
        m.get("body", b"") for m in sent if m["type"] == "http.response.body"
    )


class _BrokenStore:
    """An MK store whose every read fails as a locked/corrupt DB would."""

    def get_client(self, client_id):
        raise sqlite3.OperationalError("disk I/O error")

    def list_bindings(self, client_id, *, active_only=False):
        raise sqlite3.OperationalError("disk I/O error")


@dataclass
class _World:
    db: Path
    policy: CloudflarePolicy
    jwks_requests: list[str]

    def guard(
        self,
        inner,
        *,
        store=None,
        anchor: str = ANCHOR,
        policy: CloudflarePolicy | None = None,
    ) -> CloudflareMcpGuard:
        policy = policy or self.policy

        def handler(request: httpx2.Request) -> httpx2.Response:
            self.jwks_requests.append(str(request.url))
            if str(request.url) != policy.jwks_url:
                return httpx2.Response(404)
            return httpx2.Response(200, json=_jwks())

        client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
        verifier = build_assertion_verifier(policy, http_client=client)
        return CloudflareMcpGuard(
            inner,
            verify_assertion=verifier.verify_token,
            mk_store=store if store is not None else MKStore(self.db),
            policy=policy,
            process_anchor=anchor,
        )


@pytest.fixture
def world(tmp_path: Path) -> _World:
    db = provision_test_governance_db(tmp_path, clients=[CLIENT_ID])
    seed_anchor_binding(db, CLIENT_ID, ANCHOR)
    policy = CloudflarePolicy(issuer=ISSUER, audience=AUDIENCE, allowed_email=EMAIL)
    return _World(db=db, policy=policy, jwks_requests=[])


# ---------------------------------------------------------------------------
# Negative matrix: every row is refused before the inner app runs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Case:
    """One refused request. ``build`` returns (scope, guard kwargs); ``mk``
    puts the temp MK DB into the row's state first."""

    expect: int
    build: Callable[[], tuple[dict, dict]]
    mk: Callable[[Path], None] | None = None


def _req(**scope_kw) -> Callable[[], tuple[dict, dict]]:
    return lambda: (_scope(**scope_kw), {})


def _valid(**scope_kw) -> Callable[[], tuple[dict, dict]]:
    return lambda: (_scope(assertion=[_token()], **scope_kw), {})


def _claims(**overrides) -> Callable[[], tuple[dict, dict]]:
    return lambda: (_scope(assertion=[_token(**overrides)]), {})


def _with(**guard_kw) -> Callable[[], tuple[dict, dict]]:
    return lambda: (_scope(assertion=[_token()]), guard_kw)


def _deactivate(db: Path) -> None:
    GovernanceTooling(db).deactivate_client(CLIENT_ID, actor="test")


def _unbind(db: Path) -> None:
    seed_unbound_client_for_resolver_test(db, CLIENT_ID)


_PAD = "x" * MAX_ASSERTION_BYTES

MATRIX: dict[str, _Case] = {
    # -- header ------------------------------------------------------------
    "missing_header": _Case(401, _req()),
    "duplicate_header": _Case(
        401, lambda: (_scope(assertion=[_token(), _token()]), {})
    ),
    "oversize_header": _Case(401, _claims(pad=_PAD)),
    "bearer_only_no_cf_header": _Case(
        401,
        lambda: (
            _scope(extra=((b"authorization", b"Bearer " + _token().encode()),)),
            {},
        ),
    ),
    "not_compact_jws": _Case(401, lambda: (_scope(assertion=["not a jwt"]), {})),
    # -- signature / key ---------------------------------------------------
    "bad_signature": _Case(
        401, lambda: (_scope(assertion=[_token(key=_OTHER_KEY)]), {})
    ),
    "wrong_alg_rs384": _Case(
        401,
        lambda: (_scope(assertion=[_token(header={"alg": "RS384", "kid": KID})]), {}),
    ),
    "wrong_alg_hs256": _Case(
        401,
        lambda: (_scope(assertion=[_token(header={"alg": "HS256", "kid": KID})]), {}),
    ),
    "alg_none": _Case(
        401,
        lambda: (_scope(assertion=[_token(header={"alg": "none", "kid": KID})]), {}),
    ),
    "unknown_kid": _Case(
        401,
        lambda: (
            _scope(assertion=[_token(header={"alg": "RS256", "kid": "kid-rotated"})]),
            {},
        ),
    ),
    # -- claim gate --------------------------------------------------------
    "expired": _Case(401, _claims(exp=int(time.time()) - 10)),
    "no_exp": _Case(401, _claims(exp=_DROP)),
    "non_numeric_exp": _Case(401, _claims(exp="9999999999")),
    "future_nbf": _Case(401, _claims(nbf=int(time.time()) + 120)),
    "future_iat": _Case(401, _claims(iat=int(time.time()) + 3600)),
    "no_iat": _Case(401, _claims(iat=_DROP)),
    "wrong_iss": _Case(401, _claims(iss="https://evil.cloudflareaccess.com")),
    "wrong_aud": _Case(401, _claims(aud=["aud-someone-else"])),
    "wrong_type": _Case(401, _claims(type="org")),
    "no_type": _Case(401, _claims(type=_DROP)),
    "empty_sub": _Case(401, _claims(sub="")),
    "blank_sub": _Case(401, _claims(sub="   ")),
    "wrong_email": _Case(403, _claims(email="intruder@example.com")),
    "no_email": _Case(403, _claims(email=_DROP)),
    # -- MK binding --------------------------------------------------------
    "mk_unbound": _Case(403, _valid(), mk=_unbind),
    "mk_inactive": _Case(403, _valid(), mk=_deactivate),
    "mk_wrong_anchor": _Case(403, _with(anchor="anchor-of-another-process")),
    "mk_unknown_client": _Case(
        403,
        _with(
            policy=CloudflarePolicy(
                issuer=ISSUER,
                audience=AUDIENCE,
                allowed_email=EMAIL,
                client_id="external_2",
            )
        ),
    ),
    "mk_io_failure": _Case(403, _with(store=_BrokenStore())),
    # -- request shape (valid assertion, still refused) ----------------------
    "path_root": _Case(404, _valid(path="/")),
    "path_trailing_slash": _Case(404, _valid(path="/mcp/")),
    "path_child": _Case(404, _valid(path="/mcp/x")),
    "path_case": _Case(404, _valid(path="/MCP")),
    "verb_put": _Case(405, _valid(method="PUT")),
    "verb_patch": _Case(405, _valid(method="PATCH")),
    "verb_options": _Case(405, _valid(method="OPTIONS")),
    "verb_head": _Case(405, _valid(method="HEAD")),
    # -- forged forwarding headers without a valid token --------------------
    "forged_host_origin_no_token": _Case(
        401,
        _req(
            extra=(
                (b"host", b"localhost"),
                (b"origin", b"https://mcp.example.com"),
                (b"x-forwarded-for", b"127.0.0.1"),
                (b"cf-access-authenticated-user-email", EMAIL.encode()),
            )
        ),
    ),
    "forged_host_origin_bad_token": _Case(
        401,
        lambda: (
            _scope(
                assertion=[_token(key=_OTHER_KEY)],
                extra=(
                    (b"host", b"localhost"),
                    (b"origin", b"https://mcp.example.com"),
                ),
            ),
            {},
        ),
    ),
}


@pytest.mark.parametrize("case_id", list(MATRIX))
def test_refused_before_inner(world: _World, case_id: str, caplog) -> None:
    case = MATRIX[case_id]
    if case.mk is not None:
        case.mk(world.db)
    scope, guard_kw = case.build()
    spy = _SpyApp()
    caplog.set_level(logging.DEBUG)

    sent = _drive(world.guard(spy, **guard_kw), scope, body=b'{"jsonrpc":"2.0"}')

    assert spy.calls == []
    assert _status(sent) == case.expect
    assert _body(sent) == mcp_http_auth._REFUSALS[case.expect]
    for _name, value in scope["headers"]:
        if len(value) > 40:  # never logged: the assertion or bearer text
            assert value.decode("latin-1") not in caplog.text
    assert ANCHOR not in caplog.text


def test_websocket_scope_is_closed_without_inner(world: _World) -> None:
    spy = _SpyApp()
    scope = dict(_scope(assertion=[_token()]), type="websocket")
    sent = _drive(world.guard(spy), scope)
    assert spy.calls == []
    assert sent == [{"type": "websocket.close", "code": 1008}]


# ---------------------------------------------------------------------------
# Admission
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("method", ["POST", "GET", "DELETE"])
def test_valid_request_reaches_inner_unmodified(world: _World, method: str) -> None:
    spy = _SpyApp()
    body = b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
    scope = _scope(method=method, assertion=[_token()])
    before = json.dumps(scope, default=repr)

    sent = _drive(world.guard(spy), scope, body=body)

    assert _status(sent) == 200 and _body(sent) == b"inner"
    assert len(spy.calls) == 1
    seen_scope, seen_body = spy.calls[0]
    assert seen_scope is scope and json.dumps(seen_scope, default=repr) == before
    assert seen_body == body
    assert world.jwks_requests == [ISSUER + "/cdn-cgi/access/certs"]


def test_lifespan_passes_through(world: _World) -> None:
    spy = _SpyApp()
    scope = {"type": "lifespan", "asgi": {"version": "3.0"}}
    sent: list[dict] = []

    async def run() -> None:
        async def receive():
            return {"type": "lifespan.startup"}

        async def send(message):
            sent.append(message)

        await world.guard(spy)(scope, receive, send)

    asyncio.run(run())
    assert spy.calls == [(scope, b"lifespan.startup")]
    assert sent == [{"type": "lifespan.startup.complete"}]
    assert world.jwks_requests == []


def _rotate_anchor(db: Path) -> None:
    GovernanceTooling(db).replace_active_client_bindings(
        CLIENT_ID,
        [BindingSpec(BindingKind.PROCESS_ANCHOR, "anchor-rotated")],
        actor="test",
    )


@pytest.mark.parametrize(
    "revoke", [_deactivate, _rotate_anchor], ids=["deactivate_client", "rotate_binding"]
)
def test_mk_revocation_denies_the_next_request(world: _World, revoke) -> None:
    spy = _SpyApp()
    guard = world.guard(spy)

    assert _status(_drive(guard, _scope(assertion=[_token()]))) == 200
    revoke(world.db)
    assert _status(_drive(guard, _scope(assertion=[_token()]))) == 403
    assert len(spy.calls) == 1


# ---------------------------------------------------------------------------
# Construction refusals
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"issuer": ""},
        {"issuer": "http://gepetto-test.cloudflareaccess.com"},
        {"issuer": ISSUER + "/"},
        {"issuer": ISSUER + "/cdn-cgi"},
        {"issuer": ISSUER + "?x=1"},
        {"issuer": "https://user@gepetto-test.cloudflareaccess.com"},
        {"audience": ""},
        {"audience": "  "},
        {"allowed_email": ""},
        {"allowed_email": "not-an-email"},
        {"allowed_email": " owner@example.com"},
        {"client_id": ""},
    ],
    ids=lambda kw: "-".join(f"{k}={v!r}" for k, v in kw.items()),
)
def test_policy_refuses_empty_or_malformed(kwargs: dict) -> None:
    fields = {"issuer": ISSUER, "audience": AUDIENCE, "allowed_email": EMAIL, **kwargs}
    with pytest.raises(ValueError):
        CloudflarePolicy(**fields)


@pytest.mark.parametrize("anchor", ["", "   "])
def test_guard_refuses_empty_anchor(world: _World, anchor: str) -> None:
    with pytest.raises(ValueError):
        world.guard(_SpyApp(), anchor=anchor)


def test_policy_derives_jwks_url_from_issuer_only() -> None:
    policy = CloudflarePolicy(issuer=ISSUER, audience=AUDIENCE, allowed_email=EMAIL)
    assert policy.client_id == "external_3"
    assert (
        policy.jwks_url
        == "https://gepetto-test.cloudflareaccess.com/cdn-cgi/access/certs"
    )
    verifier = build_assertion_verifier(policy)
    assert (
        verifier.jwks_uri,
        verifier.issuer,
        verifier.audience,
        verifier.algorithm,
    ) == (policy.jwks_url, ISSUER, AUDIENCE, "RS256")
