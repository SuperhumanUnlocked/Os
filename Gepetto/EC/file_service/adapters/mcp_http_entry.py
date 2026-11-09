"""BL-184 AP-3b: the loopback MCP HTTP origin (``mcp_adapter --http``).

One process, one FastMCP instance, one uvicorn worker: the shared MCP
projection (``build_mcp_server``) behind ``CloudflareMcpGuard``, configured only
from ``mcp_http.local.json`` (``load_mcp_http_config``). Loaded only by the
lazy ``--http`` branch of ``mcp_adapter.main``; a stdio start never imports it.

Every refusal happens before the socket is bound and exits non-zero with one
named reason (``HttpStartRefusal``):

* ``argv`` -- an unknown argument, or a flag without its value;
* ``client_id`` -- ``ACCESS_CLIENT_ID`` is set to anything but ``external_3``;
* ``anchor`` -- no process anchor;
* ``config`` -- ``mcp_http.local.json`` missing or invalid;
* ``policy`` -- the configured Access policy is malformed;
* ``mode`` -- no flag outside the active production release, or
  ``--candidate-state-root`` outside a development checkout;
* ``candidate_root`` -- the candidate root is relative, absent, partial,
  escapes itself, or is productive state;
* ``fastmcp_settings`` -- ambient ``FASTMCP_*`` settings would weaken the app;
* ``adapter`` -- the adapter could not be built on the selected stores.

Stores: with no flag the canonical DbSpecs, and only from the active CURRENT
release; with ``--candidate-state-root <root>`` only ``<root>/governance`` and
``<root>/access``. Store authority stays with ``admit_state_path`` and
``_admit_startup_paths``; an invalid explicit root never falls back to a
DbSpec. The process logs to stderr only; the launcher owns the file.
"""

from __future__ import annotations

import logging
import logging.config
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import fastmcp
import uvicorn

from Gepetto.persistence.db_registry import access_payload_dir, db_file_name
from Gepetto.persistence.state_root import (
    admit_state_path,
    dev_checkout_refusal,
    is_production_root,
    resolve_state_root,
)

from ..access_service import _admit_startup_paths
from .mcp_adapter import MCPAdapter, build_mcp_server
from .mcp_http_auth import (
    MCP_PATH,
    CloudflareMcpGuard,
    CloudflarePolicy,
    build_assertion_verifier,
)
from .mcp_http_config import McpHttpConfigError, McpHttpEndpoint, load_mcp_http_config

if TYPE_CHECKING:
    import httpx2

#: The one slot this origin serves (P2: server-fixed, never request-supplied).
HTTP_CLIENT_ID = "external_3"
CANDIDATE_FLAG = "--candidate-state-root"
HTTP_FLAG = "--http"
#: Exit code of every pre-bind refusal (uvicorn's own bind failure exits 3).
REFUSAL_EXIT = 2
GRACEFUL_SHUTDOWN_SECONDS = 5
#: Its rejection lines carry ``sub``, ``iss`` and ``aud``; the guard's redacted
#: refusal line is the audit trail instead.
JWT_VERIFIER_LOGGER = "fastmcp.server.auth.providers.jwt"

_logger = logging.getLogger(__name__)


class HttpStartRefusal(Exception):
    """A named refusal of the HTTP start, raised before anything is bound."""

    def __init__(self, reason: str, detail: str) -> None:
        self.reason = reason
        self.detail = detail
        super().__init__(f"MCP_HTTP_START_REFUSED[{reason}]: {detail}")


@dataclass(frozen=True)
class CandidateStores:
    root: Path
    mk: Path
    access_dir: Path


# ---------------------------------------------------------------------------
# argv, identity inputs
# ---------------------------------------------------------------------------


def _parse_argv(argv: Sequence[str]) -> Path | None:
    """The candidate root, or None. Only ``--http`` and the one flag exist."""
    candidate: Path | None = None
    seen_http = False
    items = list(argv)
    index = 0
    while index < len(items):
        item = items[index]
        if item == HTTP_FLAG and not seen_http:
            seen_http = True
        elif item == CANDIDATE_FLAG and candidate is None:
            if index + 1 >= len(items) or not items[index + 1]:
                raise HttpStartRefusal("argv", f"{CANDIDATE_FLAG} needs a path")
            candidate = Path(items[index + 1])
            index += 1
        else:
            raise HttpStartRefusal("argv", f"unexpected argument {item!r}")
        index += 1
    if not seen_http:
        raise HttpStartRefusal("argv", f"{HTTP_FLAG} is required")
    return candidate


def _check_client_id(client_id: str | None) -> None:
    if client_id is not None and client_id != HTTP_CLIENT_ID:
        raise HttpStartRefusal(
            "client_id",
            f"ACCESS_CLIENT_ID is set to a slot other than {HTTP_CLIENT_ID!r}; "
            "the HTTP origin serves only that slot",
        )


def _check_anchor(anchor: str | None) -> str:
    if not isinstance(anchor, str) or not anchor.strip():
        raise HttpStartRefusal("anchor", "ACCESS_ADAPTER_ANCHOR is not set")
    return anchor


def _load_config() -> McpHttpEndpoint:
    try:
        return load_mcp_http_config()
    except McpHttpConfigError as exc:
        raise HttpStartRefusal("config", str(exc)) from None


def _policy(cfg: McpHttpEndpoint) -> CloudflarePolicy:
    try:
        return CloudflarePolicy(
            issuer=cfg.access_issuer,
            audience=cfg.access_audience,
            allowed_email=cfg.principal_email,
            client_id=HTTP_CLIENT_ID,
        )
    except ValueError as exc:
        raise HttpStartRefusal("policy", str(exc)) from None


def _check_fastmcp_settings() -> None:
    # ``http_app`` reads ``debug`` from settings with no keyword to override it;
    # Starlette debug would put tracebacks into responses.
    if fastmcp.settings.debug:
        raise HttpStartRefusal("fastmcp_settings", "FASTMCP_DEBUG is enabled")


# ---------------------------------------------------------------------------
# Store mode
# ---------------------------------------------------------------------------


def _contained(path: Path, root: Path) -> bool:
    try:
        return path.resolve(strict=True).is_relative_to(root)
    except OSError:
        return False


def _candidate_stores(given: Path) -> CandidateStores:
    if not given.is_absolute():
        raise HttpStartRefusal("candidate_root", "the candidate root must be absolute")
    try:
        root = given.resolve(strict=True)
    except OSError:
        raise HttpStartRefusal(
            "candidate_root", f"the candidate root does not exist: {given}"
        ) from None
    if not root.is_dir():
        raise HttpStartRefusal("candidate_root", f"not a directory: {root}")
    mk = root / "governance" / db_file_name("governance")
    access_dir = root / "access"
    access_db = access_dir / db_file_name("access")
    for store in (mk, access_db):
        if not store.is_file():
            raise HttpStartRefusal(
                "candidate_root", f"partial candidate root, missing {store}"
            )
    payload_dir = access_payload_dir(access_dir)
    for path in (mk.parent, mk, access_dir, access_db, payload_dir):
        if path.exists() and not _contained(path, root):
            raise HttpStartRefusal(
                "candidate_root", f"{path} resolves outside the candidate root"
            )
    try:
        # A marker is found on a path's ancestors, so the probes are store
        # paths below each root, never the root itself.
        for path in (mk, access_db, payload_dir):
            if admit_state_path(path) is not None:
                raise HttpStartRefusal(
                    "candidate_root", f"{path} is productive state, never a candidate"
                )
        _admit_startup_paths(access_db, mk, payload_dir)
        # The instance this process reads must not point at productive state
        # either: a candidate start never runs against a productive instance.
        state = resolve_state_root()
        for path in (state / "governance", state / "access"):
            if admit_state_path(path) is not None:
                raise HttpStartRefusal(
                    "candidate_root", "the configured instance is productive state"
                )
    except HttpStartRefusal:
        raise
    except Exception as exc:  # MarkedStateRefused, config failure, OSError
        raise HttpStartRefusal(
            "candidate_root", f"{type(exc).__name__}: {exc}"
        ) from None
    return CandidateStores(root=root, mk=mk, access_dir=access_dir)


def resolve_candidate_stores_or_refuse(
    candidate: Path | None,
) -> CandidateStores | None:
    """``None``: canonical DbSpecs (active CURRENT only). Else the scratch stores."""
    if candidate is None:
        if not is_production_root():
            raise HttpStartRefusal(
                "mode",
                "no flag outside the active production release; from a "
                f"development checkout pass {CANDIDATE_FLAG} <root>",
            )
        return None
    refusal = dev_checkout_refusal()
    if refusal is not None:
        raise HttpStartRefusal(
            "mode", f"{CANDIDATE_FLAG} only from a development checkout: {refusal}"
        )
    return _candidate_stores(candidate)


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------


def create_http_mcp_app(
    cfg: McpHttpEndpoint,
    *,
    anchor: str,
    mk_db_path: Path | None,
    data_dir: Path | None,
    jwks_http_client: "httpx2.AsyncClient | None" = None,
) -> CloudflareMcpGuard:
    """The guarded ASGI app. ``jwks_http_client`` only replaces the JWKS
    transport (tests serve a local key set through it)."""
    policy = _policy(cfg)
    try:
        adapter = MCPAdapter(
            HTTP_CLIENT_ID,
            mk_db_path=mk_db_path,
            access_adapter_anchor=anchor,
            data_dir=data_dir,
            run_startup_maintenance=False,
        )
    except Exception as exc:
        raise HttpStartRefusal("adapter", f"{type(exc).__name__}: {exc}") from None
    server = build_mcp_server(adapter)
    if server.auth is not None:
        raise HttpStartRefusal("fastmcp_settings", "the FastMCP server carries auth")
    inner = server.http_app(
        path=MCP_PATH,
        middleware=[],
        json_response=True,
        stateless_http=True,
        transport="http",
        event_store=None,
        retry_interval=None,
        host_origin_protection=False,
        allowed_hosts=[],
        allowed_origins=[],
        session_idle_timeout="auto",
    )
    verifier = build_assertion_verifier(policy, http_client=jwks_http_client)
    return CloudflareMcpGuard(
        inner,
        verify_assertion=verifier.verify_token,
        mk_store=adapter.access_service.mk_store,
        policy=policy,
        process_anchor=anchor,
    )


def log_config() -> dict[str, Any]:
    """stderr only; existing loggers (FastMCP, Gepetto) stay enabled."""
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "plain": {"format": "%(asctime)s %(levelname)s [%(name)s]: %(message)s"}
        },
        "handlers": {
            "stderr": {
                "class": "logging.StreamHandler",
                "formatter": "plain",
                "stream": "ext://sys.stderr",
            }
        },
        "loggers": {
            "uvicorn": {"handlers": ["stderr"], "level": "INFO", "propagate": False},
            "uvicorn.error": {"level": "INFO"},
            "uvicorn.access": {
                "handlers": ["stderr"],
                "level": "INFO",
                "propagate": False,
            },
            "Gepetto": {"handlers": ["stderr"], "level": "INFO", "propagate": False},
            JWT_VERIFIER_LOGGER: {"level": "ERROR"},
        },
    }


def serve(app: CloudflareMcpGuard, cfg: McpHttpEndpoint) -> None:
    """Bind and serve; every keyword explicit so no ambient setting applies."""
    uvicorn.run(
        app,
        host=cfg.host,
        port=cfg.port,
        workers=1,
        reload=False,
        lifespan="on",
        interface="asgi3",
        http="h11",
        ws="none",
        log_config=log_config(),
        log_level="info",
        access_log=True,
        proxy_headers=False,
        server_header=False,
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
    )


def main(
    argv: Sequence[str],
    *,
    anchor: str | None,
    client_id: str | None,
    jwks_http_client: "httpx2.AsyncClient | None" = None,
) -> int:
    """The ``--http`` start. ``anchor`` and ``client_id`` are read by the
    caller (``mcp_adapter``); returns the process exit code."""
    logging.config.dictConfig(log_config())
    try:
        candidate = _parse_argv(argv)
        _check_client_id(client_id)
        checked_anchor = _check_anchor(anchor)
        _check_fastmcp_settings()
        cfg = _load_config()
        _policy(cfg)
        stores = resolve_candidate_stores_or_refuse(candidate)
        app = create_http_mcp_app(
            cfg,
            anchor=checked_anchor,
            mk_db_path=stores.mk if stores else None,
            data_dir=stores.access_dir if stores else None,
            jwks_http_client=jwks_http_client,
        )
    except HttpStartRefusal as refusal:
        print(f"FATAL: {refusal}", file=sys.stderr, flush=True)
        return REFUSAL_EXIT
    _logger.info(
        "MCP HTTP origin for %s on %s:%d (%s stores)",
        HTTP_CLIENT_ID,
        cfg.host,
        cfg.port,
        "candidate" if stores else "canonical",
    )
    serve(app, cfg)
    return 0


__all__ = [
    "CANDIDATE_FLAG",
    "HTTP_CLIENT_ID",
    "REFUSAL_EXIT",
    "CandidateStores",
    "HttpStartRefusal",
    "create_http_mcp_app",
    "log_config",
    "main",
    "resolve_candidate_stores_or_refuse",
    "serve",
]
