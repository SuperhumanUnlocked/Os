# Caddy — Gepetto Local Edge

**Component:** Gepetto.Caddy
**Phase:** 2.10.4
**Last Updated:** 2026-03-03

---

## Overview

Caddy acts as a single-port reverse proxy for the Gepetto Workbench, routing API requests to backend services and serving the UI as static files. All configuration values come from environment variables — no hardcoded paths, ports, or IPs.

## Required Environment Variables

All variables **must** be set before starting Caddy. The Bootstrap campaign (`Gepetto.EC.bootstrap`) exports them from the typed configuration before spawning Caddy; `facts._CADDY_ENV` is the declared required set.

| Variable | Example | Description |
|----------|---------|-------------|
| `GEPETTO_CADDY_HOST` | `127.0.0.1` | Interface Caddy binds to (`bind` directive) |
| `GEPETTO_CADDY_PORT` | `8080` | Port Caddy listens on |
| `GEPETTO_UI_ROOT` | `C:\projects\Gepetto\System\ui` | **Absolute path** to UI static files |
| `GEPETTO_ACCESS_HOST` | `127.0.0.1` | Access Service host |
| `GEPETTO_ACCESS_PORT` | `8100` | Access Service port |
| `GEPETTO_ROUTER_HOST` | `127.0.0.1` | Router vNext host |
| `GEPETTO_ROUTER_PORT` | `8000` | Router vNext port |

**Rule:** `GEPETTO_UI_ROOT` must be an absolute path. Caddy does not resolve relative paths.

---

## Version Information

- **Caddy Version:** v2.11.4
- **Platform:** Windows amd64
- **Acquisition:** winget, package `CaddyServer.Caddy` (portable zip)
- **Upstream Artifact:** https://github.com/caddyserver/caddy/releases/download/v2.11.4/caddy_2.11.4_windows_amd64.zip
- **Install Date:** 2026-08-21

### Directory ownership

```
EC/caddy/
├─ Caddyfile      repo-owned  (tracked)
├─ README.md      repo-owned  (tracked)
└─ runtime/       winget-owned (gitignored in full)
   ├─ caddy.exe
   ├─ LICENSE
   └─ README.md   ← Caddy's own readme, not this one
```

The package payload is **not** repository content and lives entirely under `runtime/`.
A winget portable install extracts the *whole* archive into its target directory, so
sharing that directory with tracked files lets vendor members overwrite them — which
is why the two are separated. `runtime.json` `paths.caddy_bin` is the location
contract and the single source of truth; `setup.ps1` derives its paths from it.

### Install / Upgrade

```powershell
winget install --id CaddyServer.Caddy --exact --version 2.11.4 --location <BundleRoot>\EC\caddy\runtime
winget list    --id CaddyServer.Caddy --exact
```

`Gepetto/setup.ps1` runs the same install when the binary is missing, pinned to the
same version. Bumping the version means changing `$CaddyPinnedVersion` in `setup.ps1`,
this section, and the Epoptis `caddy` row together.

### SHA256

winget verifies the upstream archive hash on install:

```
1708333f79e274c7697285afe6d592ab39314e0b131e9ec6bea08ad27df62ebf  caddy_2.11.4_windows_amd64.zip
```

Extracted binary (local observation, not vendor-published):

```
5cb9ab71e5756ce72840b8234177a2f40c8b4ab47a806b8e841e2b784e9df62b  runtime\caddy.exe
```

```powershell
certutil -hashfile runtime\caddy.exe SHA256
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

**Note:** `handle_path` strips the prefix before forwarding (e.g., `/access/health` → `/health`).

---

## Manual Start

### 1. Set Environment Variables

```powershell
$env:GEPETTO_CADDY_HOST="127.0.0.1"
$env:GEPETTO_CADDY_PORT="8080"
$env:GEPETTO_UI_ROOT="<BundleRoot>\System\ui"
$env:GEPETTO_ACCESS_HOST="127.0.0.1"
$env:GEPETTO_ACCESS_PORT="8100"
$env:GEPETTO_ROUTER_HOST="127.0.0.1"
$env:GEPETTO_ROUTER_PORT="8000"
```

### 2. Validate Configuration

```powershell
cd <BundleRoot>\EC\caddy
.\runtime\caddy.exe validate --config .\Caddyfile
```

### 3. Run

```powershell
.\runtime\caddy.exe run --config .\Caddyfile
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
.\runtime\caddy.exe validate --config .\Caddyfile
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
