# ---
# Header_Standard: "V1.4"
# Title: "Bench Instrument ASGI App (server-neutral control)"
# DocType: "Code"
# CodeType: "Tool"
# System: "Gepetto"
# Component: "Scripts.BenchApp"
# FilePath: "scripts/_bench_app.py"
# Layer: "Tooling"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Tiny pure-ASGI app (no FastAPI) used only as the BL-114 A/B control: /health
#   (tiny 200 for readiness), /sleep (50ms asyncio.sleep -> I/O-wait regime that
#   surfaces loop differences), /big (~256KB body -> HTTP/serialization regime).
#   Identical under uvicorn|granian; it is an instrument, not product code.
# Version: "1.0.0"
# Visibility: "Visible"
# ---
"""Server-neutral ASGI instrument for the BL-114 bench.

Pure ASGI callable so the app layer adds no framework variance across servers:
/health (readiness), /sleep (deterministic 50ms await -> concurrency/loop
regime), /big (~256KB -> serialization regime). No routing framework, no state.
"""

import asyncio

_BIG = b"x" * (256 * 1024)  # ~256 KB serialization payload
_SLEEP_S = 0.050            # deterministic I/O-wait


async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                await send({"type": "lifespan.shutdown.complete"})
                return
    if scope["type"] != "http":
        return

    path = scope.get("path", "/")
    if path == "/sleep":
        await asyncio.sleep(_SLEEP_S)
        body = b"ok"
    elif path == "/big":
        body = _BIG
    else:  # /health and anything else -> tiny 200
        body = b"ok"

    await send({
        "type": "http.response.start",
        "status": 200,
        "headers": [
            (b"content-type", b"text/plain"),
            (b"content-length", str(len(body)).encode()),
        ],
    })
    await send({"type": "http.response.body", "body": body})
