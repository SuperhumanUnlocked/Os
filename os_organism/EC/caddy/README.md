# Caddy — Os Local Edge

**Component:** os_organism.EC.caddy
**Phase:** 2.10.4

---

## Overview

Caddy acts as a single-port reverse proxy for the Os Workbench, routing API requests to backend services and serving the UI as static files. All configuration values come from environment variables — no hardcoded paths, ports, or IPs.

## Required Environment Variables

All variables **must** be set before starting Caddy. The Bootstrap campaign (`os_organism.EC.bootstrap`) exports them from the typed configuration before spawning Caddy; `facts._CADDY_ENV` is the declared required set.

| Variable | Example | Description |
|----------|---------|-------------|
| `OS_ORGANISM_CADDY_HOST` | `127.0.0.1` | Interface Caddy binds to (`bind` directive); fixed to `127.0.0.1` by the typed config |
| `OS_ORGANISM_CADDY_PORT` | `8080` | Port Caddy listens on |
| `OS_ORGANISM_UI_ROOT` | `<BundleRoot>\EC\ui` | **Absolute path** to UI static files (`paths.ui_root`) |
| `OS_ORGANISM_ACCESS_HOST` | `127.0.0.1` | Access Service host |
| `OS_ORGANISM_ACCESS_PORT` | `8100` | Access Service port |
| `OS_ORGANISM_ROUTER_HOST` | `127.0.0.1` | Router vNext host; fixed to `127.0.0.1` by the typed config |
| `OS_ORGANISM_ROUTER_PORT` | `8000` | Router vNext port |
| `OS_ORGANISM_M2_HOST` | `127.0.0.1` | M2 Service host |
| `OS_ORGANISM_M2_PORT` | `8200` | M2 Service port |

**Rule:** `OS_ORGANISM_UI_ROOT` must be an absolute path. Caddy does not resolve relative paths.

**Ports per instance.** The examples are the defaults of `config/runtime.json`, which production
uses: Caddy 8080, Access 8100, Router 8000, M2 8200 (WorkerBee 8300, not behind Caddy) — set in
`<ProdRoot>\instance\runtime.local.json`. Dev lanes override all five in
`<LaneRoot>\os_organism\config\runtime.local.json`: Lane 1 18080/18100/18000/18200/18300, Lane 2
28080/28100/28000/28200/28300. The campaign exports the executing instance's values; nothing in the
Caddyfile names a port. Lane ports separate MainHost listeners only, never the shared model-host device.

---

## Version Information

- **Caddy Version:** v2.11.7
- **Platform:** Windows amd64
- **Acquisition:** winget, package `CaddyServer.Caddy` (portable zip)
- **Upstream Artifact:** https://github.com/caddyserver/caddy/releases/download/v2.11.7/caddy_2.11.7_windows_amd64.zip
- **Install Date:** 2026-10-30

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
winget install --id CaddyServer.Caddy --exact --version 2.11.7 --location <BundleRoot>\EC\caddy\runtime
winget list    --id CaddyServer.Caddy --exact
```

`os_organism/setup.ps1` runs the same install when the binary is missing, pinned to the
same version — **in a dev checkout** — and, whenever the binary is present, compares its SHA-256 with
`exe_sha256` in `tools/release/caddy.lock` (and the lock's `version` with `$CaddyPinnedVersion`),
warning on any difference or an unusable lock without repairing anything. Bumping the version means changing `$CaddyPinnedVersion` in `setup.ps1`,
this section, and the Epoptis `caddy` row together.

**A release carries its own Caddy.** `tools/release/materialize.ps1` (step 6) places the binary
pinned by `tools/release/caddy.lock` (`version`, `zip_sha256`, `exe_sha256`; download cached under
`<ProdRoot>\tools\cache\`) at `releases\<tag>\os_organism\EC\caddy\runtime\caddy.exe` (a release of the older layout: `Gepetto\` in place of
`os_organism\`), verified, and records it in `release.json` `caddy {version, sha256}`. Production
runs that copy from the sealed release (`<StateRoot>\log\bootstrap\panes\pane-caddy.ps1`:
`releases\<tag>\os_organism\EC\caddy\runtime\caddy.exe run --config releases\<tag>\os_organism\EC\caddy\Caddyfile`);
neither `setup.ps1` nor winget ever touches a release.

### SHA256

winget verifies the upstream archive hash on install:

```
0a1edc0b799512051c57071ce0e798d3f2cf67dc98171366f1d2b326072e3b06  caddy_2.11.7_windows_amd64.zip
```

Extracted binary (local observation, not vendor-published):

```
5f93a9bd555f3aac9d33af2756ba14b3519d8cca4ffd55256bdaeab444c9db2a  runtime\caddy.exe
```

```powershell
certutil -hashfile runtime\caddy.exe SHA256
```

---

## URL Schema

| Browser URL | Backend Target | Description |
|-------------|----------------|-------------|
| `http://127.0.0.1:<CADDY_PORT>/` | Static Files | Workbench UI |
| `http://127.0.0.1:<CADDY_PORT>/access/*` | `<ACCESS_HOST>:<ACCESS_PORT>` | Filesystem Governance (Access Service) |
| `http://127.0.0.1:<CADDY_PORT>/router/*` | `<ROUTER_HOST>:<ROUTER_PORT>` | LLM Routing (Router vNext) |
| `http://127.0.0.1:<CADDY_PORT>/m2/*` | `<M2_HOST>:<M2_PORT>` | Execution Routing + Governance (M2) |

### Examples (default ports)

| Action | Browser Request | Backend Receives |
|--------|-----------------|------------------|
| Open UI | `/` | `index.html` from static files |
| List Files | `/access/fs/list` | `/fs/list` (Access:8100) |
| Health Check | `/access/health` | `/health` (Access:8100) |
| List Models | `/router/api/models` | `/api/models` (Router:8000) |

**Note:** `handle_path` strips the prefix before forwarding (e.g., `/access/health` → `/health`).

---

## Starting Caddy

### Canonical: the managed Os lifecycle

Caddy is started, stopped and supervised as part of the MainHost lifecycle — never on its own:

```powershell
<ProdRoot>\os.cmd start           # production (forwarder -> current\bin\os.cmd); also: status | stop | restart
<LaneRoot>\bin\os.cmd start      # a dev lane, on its own ports
```

`os.cmd` forwards to `python -m os_organism.EC.bootstrap` (a release without `bin\os.cmd`: `<ProdRoot>\gepetto.cmd start`). The Bootstrap campaign loads the typed runtime configuration (`runtime.json` → `runtime.local.json` → registered `OS_ORGANISM_*` ENV), exports exactly the `facts._CADDY_ENV` set from it, and spawns `paths.caddy_bin` with `paths.caddyfile`. Only this path carries the lifecycle guarantees (single owner, port checks, health probes, clean stop).

### Loopback only — why

`services.router.host` and `services.caddy.host` must be exactly `127.0.0.1`; the typed config rejects any other value (including `localhost`, `::1` or `0.0.0.0`) before anything starts. The Router control surface is **unauthenticated**, so neither the Router nor the proxy in front of it may listen beyond loopback. A different host in `runtime.local.json` or via `OS_ORGANISM_ROUTER_HOST` / `OS_ORGANISM_CADDY_HOST` is refused, not honoured. Authenticated remote exposure is a separate, future design (BL-107) — not a configuration switch.

### Unmanaged debug run (not a start path)

For debugging the Caddyfile only, in a dev lane — never against production's ports. A hand-started Caddy is **outside the managed lifecycle guarantee**: Bootstrap does not own, observe or stop it, and it collides with a managed start on the same port. The ENV below is set by hand and is therefore **not** validated by the typed config — keep every host at `127.0.0.1`.

```powershell
$env:OS_ORGANISM_CADDY_HOST="127.0.0.1"
$env:OS_ORGANISM_CADDY_PORT="8080"
$env:OS_ORGANISM_UI_ROOT="<BundleRoot>\EC\ui"
$env:OS_ORGANISM_ACCESS_HOST="127.0.0.1"
$env:OS_ORGANISM_ACCESS_PORT="8100"
$env:OS_ORGANISM_ROUTER_HOST="127.0.0.1"
$env:OS_ORGANISM_ROUTER_PORT="8000"
$env:OS_ORGANISM_M2_HOST="127.0.0.1"
$env:OS_ORGANISM_M2_PORT="8200"

cd <BundleRoot>\EC\caddy
.\runtime\caddy.exe validate --config .\Caddyfile
.\runtime\caddy.exe run --config .\Caddyfile     # Ctrl+C to stop
```

Values mirror the committed `runtime.json` defaults; apply your `runtime.local.json` port overrides if you have any. `<BundleRoot>` is the `os_organism` directory of the repository.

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
# production ports shown; Lane 1 18100/18000, Lane 2 28100/28000
curl http://127.0.0.1:8100/health   # Access Service
curl http://127.0.0.1:8000/api/health   # Router vNext
```

---

## Security Notes

- **Loopback only** — HTTP, no TLS; Caddy and the Router bind `127.0.0.1`, enforced by the typed config
- **Local host names only** (BL-194 B0-2b): a request whose `Host` is not `127.0.0.1`, `localhost` or `[::1]` (any port) is refused with 421 by the first handler (`@foreign_host`), before any `reverse_proxy` or `file_server`. This closes DNS rebinding through the proxy. Access, Router, Workerbee and M2 check the same names on their own ports (`os_organism.EC.contracts.local_host.LocalHostGuard`, BL-194 B0-2)
- **No authentication** at proxy level, and the Router control surface behind `/router/*` is itself unauthenticated — this is why nothing may listen beyond loopback
- Remote or authenticated exposure is not a configuration option; it is future design work (BL-107)

---

