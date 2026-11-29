"""The local Host guard shared by every Gepetto HTTP service (BL-194 B0-2).

Access, Router, Workerbee and M2 listen on loopback only, and a web page in the
operator's browser can still reach them: it rebinds its own name to 127.0.0.1
(DNS rebinding) and sends that name as ``Host``. Each service therefore adds
``LocalHostGuard`` as its outermost ASGI layer, so a request whose ``Host`` is
not one of the local names is refused before any other layer runs.

One implementation, standard library only: the closed name set, the ``Host``
parser and the guard. No service keeps a copy, and nothing configurable widens
the set.
"""

import json
import re
from typing import Any

#: The only host names a Gepetto HTTP service answers, compared
#: case-insensitively with the host part of ``Host`` (any port). Closed: no
#: wildcard, no suffix or substring match, nothing configurable widens it.
ALLOWED_HOST_NAMES: tuple[str, ...] = ("127.0.0.1", "localhost", "[::1]")

#: FastAPI TestClient's Host. Admitted only by the Access in-process test
#: factory ``create_app`` (which is never served on a socket), never by a
#: served app.
TEST_CLIENT_HOST = "testserver"

# One host: a bracketed IPv6 literal or a name without ':' / brackets, then an
# optional port of 1..5 digits. Anything else (an empty port, two colons, a
# bare IPv6) is malformed.
_HOST_HEADER = re.compile(r"(?P<name>\[[^\[\]]*\]|[^:\[\]]+)(?::(?P<port>[0-9]{1,5}))?")
_SHOWN_HOST_MAX = 255


def host_name(raw: str) -> str | None:
    """The lower-cased host part of one ``Host`` value, or ``None`` when the
    value is malformed (empty, bad port, unbracketed IPv6)."""
    match = _HOST_HEADER.fullmatch(raw)
    if match is None:
        return None
    port = match.group("port")
    if port is not None and not 0 < int(port) <= 65535:
        return None
    return match.group("name").lower()


class LocalHostGuard:
    """Outermost ASGI layer of a Gepetto HTTP app: an HTTP request whose
    ``Host`` is not exactly one of ``ALLOWED_HOST_NAMES`` (host part,
    case-insensitive, any port) is refused before any other layer runs -- a
    web page that rebinds its own name to 127.0.0.1 never reaches the app. A
    missing, repeated or malformed ``Host`` -> 400; a foreign name -> 421
    (Misdirected Request). The body names the received host and
    ``ALLOWED_HOST_NAMES``.

    The names are fixed. ``test_host`` is the Access in-process test seam
    only (its ``create_app`` passes ``TEST_CLIENT_HOST``): admitted, never
    listed. A served app passes no ``test_host``."""

    def __init__(self, app: Any, *, test_host: str | None = None) -> None:
        self.app = app
        self._names = frozenset(
            name.lower() for name in (*ALLOWED_HOST_NAMES, *((test_host,) if test_host else ())))

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        values = [v.decode("latin-1") for k, v in scope.get("headers", ()) if k == b"host"]
        raw = values[0] if len(values) == 1 else None
        name = host_name(raw) if raw is not None else None
        if name is not None and name in self._names:
            await self.app(scope, receive, send)
            return
        await self._refuse(send, raw, status=400 if name is None else 421)

    async def _refuse(self, send: Any, raw: str | None, *, status: int) -> None:
        body = json.dumps({
            "status": "denied",
            "reason": "host_not_allowed" if status == 421 else "host_invalid",
            "host": raw[:_SHOWN_HOST_MAX] if raw is not None else None,
            "allowed_hosts": list(ALLOWED_HOST_NAMES),
        }).encode("utf-8")
        await send({"type": "http.response.start", "status": status, "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ]})
        await send({"type": "http.response.body", "body": body})
