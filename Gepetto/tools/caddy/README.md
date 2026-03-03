# Caddy — Gepetto Local Edge

**Component:** Gepetto.Caddy
**Phase:** 2.10.4
**Last Updated:** 2026-03-03

---

## Overview

Caddy acts as a single-port reverse proxy for the Gepetto Workbench, routing API requests to backend services and serving the UI as static files. All configuration values come from environment variables — no hardcoded paths, ports, or IPs.

## Required Environment Variables

All variables **must** be set before starting Caddy. In production use, `start.ps1` (WP 2.10.5) exports these from `config/runtime.json`.

| Variable | Example | Description |
|----------|---------|-------------|
| `GEPETTO_CADDY_PORT` | `8080` | Port Caddy listens on |
| `GEPETTO_UI_ROOT` | `C:\projects\Gepetto\System\ui` | **Absolute path** to UI static files |
| `GEPETTO_ACCESS_HOST` | `127.0.0.1` | Access Service host |
| `GEPETTO_ACCESS_PORT` | `8100` | Access Service port |
| `GEPETTO_ROUTER_HOST` | `127.0.0.1` | Router vNext host |
| `GEPETTO_ROUTER_PORT` | `8000` | Router vNext port |

**Rule:** `GEPETTO_UI_ROOT` must be an absolute path. Caddy does not resolve relative paths.

---

## Version Information

- **Caddy Version:** v2.10.2
- **Platform:** Windows amd64
- **Download Source:** https://caddyserver.com/download
- **Download Date:** 2026-01-24

### SHA256 Checksum

```
4465d5a6c5392f2a9fdce6d2e44cf70dccd7a4b2541c90ef4d6bf005ea29ed78
```

```powershell
certutil -hashfile caddy.exe SHA256
```

---

## URL Schema

| Browser URL | Backend Target | Description |
|-------------|----------------|-------------|
| `http://localhost:<CADDY_PORT>/` | Static Files | Gepetto Workbench UI |
| `http://localhost:<CADDY_PORT>/access/*` | `<ACCESS_HOST>:<ACCESS_PORT>` | Filesystem Governance (Access Service) |
| `http://localhost:<CADDY_PORT>/router/*` | `<ROUTER_HOST>:<ROUTER_PORT>` | LLM Routing (Router vNext) |

### Examples (default ports)

| Action | Browser Request | Backend Receives |
|--------|-----------------|------------------|
| Open UI | `/` | `index.html` from static files |
| List Files | `/access/fs/list` | `/fs/list` (Access:8100) |
| Health Check | `/access/health` | `/health` (Access:8100) |
| List Models | `/router/api/models` | `/api/models` (Router:8000) |
| Chat Request | `/router/api/chat` | `/api/chat` (Router:8000) |

**Note:** `handle_path` strips the prefix before forwarding (e.g., `/access/health` → `/health`).

---

## Manual Start

### 1. Set Environment Variables

```powershell
$env:GEPETTO_CADDY_PORT="8080"
$env:GEPETTO_UI_ROOT="<BundleRoot>\System\ui"
$env:GEPETTO_ACCESS_HOST="127.0.0.1"
$env:GEPETTO_ACCESS_PORT="8100"
$env:GEPETTO_ROUTER_HOST="127.0.0.1"
$env:GEPETTO_ROUTER_PORT="8000"
```

### 2. Validate Configuration

```powershell
cd <BundleRoot>\tools\caddy
.\caddy.exe validate --config .\Caddyfile
```

### 3. Run

```powershell
.\caddy.exe run --config .\Caddyfile
```

Press `Ctrl+C` to stop.

---

## Design Rules

1. **Handler order matters:** API handlers (`handle_path`) MUST be defined BEFORE `file_server`
2. **Same-origin architecture:** All services via single port = no CORS issues
3. **Path stripping:** `handle_path` automatically strips the prefix
4. **ENV-only config:** Zero hardcoded values in Caddyfile (Portability Contract rule 2)

---

## Troubleshooting

### Port Already in Use

```powershell
netstat -ano | findstr :<PORT>
taskkill /PID <PID> /F
```

### Caddy Won't Start

```powershell
.\caddy.exe validate --config .\Caddyfile
```

Common causes: missing ENV variable (Caddy error message names the variable), or backend service not running.

### 502 Bad Gateway

Backend service is not running or listening on a different port. Verify:

```powershell
curl http://127.0.0.1:8100/health   # Access Service
curl http://127.0.0.1:8000/api/health   # Router vNext
```

---

## Security Notes

- **Local development only** — HTTP, no TLS
- **No authentication** at proxy level (handled by backends)
- For production: add TLS, auth, rate limiting, IP allowlisting

---

**Maintainer:** Mirko Kubin
