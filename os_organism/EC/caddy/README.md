# Caddy — Os Local Edge

**Component:** `os_organism.EC.caddy` — single-port reverse proxy for the Os Workbench: serves the UI
as static files and forwards `/access/*`, `/router/*`, `/m2/*` to the backend services. Loopback only.

| File | Owner |
|---|---|
| `Caddyfile` | repository (tracked); every value from ENV, no hardcoded path, port or IP |
| `README.md` | repository (tracked), this document |
| `runtime/` (`caddy.exe`, vendor `LICENSE`, vendor `README.md`) | the winget package payload, gitignored in full |

The vendor payload is kept in `runtime/` because a winget portable install extracts the whole archive
into its target directory and would overwrite tracked files sharing it. `runtime.json`
`paths.caddy_bin` (`EC/caddy/runtime/caddy.exe`) and `paths.caddyfile` are the location contract;
`setup.ps1` and the bootstrap derive their paths from them.

---

## Version authority

This document is **not** a version source. The pinned Caddy version and digests are owned by:

| Source | Holds | Used by |
|---|---|---|
| `os_organism/setup.ps1` `$CaddyPinnedVersion` | the version a dev checkout installs | `setup.ps1` (winget install when the binary is missing) |
| `tools/release/caddy.lock` | `{version, url, zip_sha256, exe_sha256}` | `tools/release/materialize.ps1` step 6 (every release), `setup.ps1` byte check |

The Epoptis dependency reporter reads both (`os_organism/Epoptis/dependency_reporting/dependency_manifest.yaml`,
row `caddy`) and holds the vendor archive digest and signature provenance; it anchors no constraint
on this README.

Read the current pin:

```powershell
cd <LaneRoot>
Select-String -Path .\os_organism\setup.ps1 -Pattern '^\$CaddyPinnedVersion'
Get-Content .\tools\release\caddy.lock -Raw | ConvertFrom-Json
```

---

## Install / upgrade (dev checkout)

**Install a missing binary.** Run `setup.ps1`; when `caddy.exe` is absent it asks for approval and
runs the winget install pinned to `$CaddyPinnedVersion`. Whenever the binary is present, it compares
its SHA-256 with `caddy.lock` `exe_sha256` (and the lock's `version` with `$CaddyPinnedVersion`) and
only warns on a difference or an unusable lock — it repairs nothing.

```powershell
cd <LaneRoot>\os_organism
pwsh -ExecutionPolicy Bypass -File .\setup.ps1
```

Manual equivalent (the version read from the provisioning pin, never typed from documentation):

```powershell
cd <LaneRoot>
$v = ((Select-String -Path .\os_organism\setup.ps1 -Pattern '^\$CaddyPinnedVersion\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value)
winget install --id CaddyServer.Caddy --exact --version $v --location "<LaneRoot>\os_organism\EC\caddy\runtime"
winget list --id CaddyServer.Caddy --exact
```

Verify the installed bytes against the release lock:

```powershell
cd <LaneRoot>
$lock = Get-Content .\tools\release\caddy.lock -Raw | ConvertFrom-Json
$exe  = ".\os_organism\EC\caddy\runtime\caddy.exe"
& $exe version
(Get-FileHash $exe -Algorithm SHA256).Hash.ToLowerInvariant() -ceq $lock.exe_sha256   # True = matches the lock
```

**Upgrade (version bump)** — change together, in one change set:

1. `os_organism/setup.ps1` `$CaddyPinnedVersion`.
2. `tools/release/caddy.lock`: all four keys (`version`, `url`, `zip_sha256`, `exe_sha256`);
   `materialize.ps1` refuses any other key set.
3. The Epoptis `caddy` row in `dependency_manifest.yaml` (archive digest, artifact name, provenance,
   signature block).
4. The version the `Caddyfile` header comment cites (admin-API note).

Then reinstall in the lane with the commands above and verify the bytes. The byte check against
`caddy.lock` (`version` and `exe_sha256` of the file at `paths.caddy_bin`) decides whether the
upgrade took effect. `winget list` reports winget's package record, not the bytes at that path, so it
never justifies a deletion on its own. Whether `winget install` replaces an existing portable payload
in place is not established here.

Only when the byte check still fails after the reinstall, clear the vendor payload, in this order:

1. **Stop the affected dev instance** and confirm Caddy is stopped: `<LaneRoot>\bin\os.cmd stop`, then
   `<LaneRoot>\bin\os.cmd status --service caddy` must report it STOPPED. Also confirm that no
   hand-started Caddy runs from this payload (the path filter below; never select by image name,
   because production and other lanes run `caddy.exe` on the same host).
2. **Verify the exact payload directory:** it resolves to this lane's
   `<LaneRoot>\os_organism\EC\caddy\runtime`, not a release (`releases\<tag>\…`) or another lane;
   git ignores it; and it holds only the vendor payload (`caddy.exe`, `LICENSE`, `README.md`).
3. Remove that directory's contents only, reinstall, and repeat the byte check.

```powershell
cd <LaneRoot>
$payload = (Resolve-Path .\os_organism\EC\caddy\runtime).Path
$payload                                                            # must be <LaneRoot>\os_organism\EC\caddy\runtime
git check-ignore -v os_organism/EC/caddy/runtime/caddy.exe            # must name the .gitignore runtime/ rule
Get-ChildItem $payload -Force | Select-Object Name                   # only caddy.exe, LICENSE, README.md
Get-Process caddy -ErrorAction SilentlyContinue | Where-Object Path -eq (Join-Path $payload 'caddy.exe')   # must be empty
```

**Releases carry their own Caddy.** `tools/release/materialize.ps1` step 6 downloads (or reuses the
verified cache `<ProdRoot>\tools\cache\caddy-<version>.zip`) the archive pinned by `caddy.lock`,
verifies `zip_sha256` and `exe_sha256`, places `caddy.exe` at
`releases\<tag>\os_organism\EC\caddy\runtime\caddy.exe` and records `caddy {version, sha256}` in
`release.json`. Production runs that copy from the sealed release; neither `setup.ps1` nor winget
ever touches a release. See `tools/release/README.md` (*materialize*).

---

## Configuration (ENV)

The bootstrap campaign exports exactly `facts._CADDY_ENV` from the typed runtime configuration
(`runtime.json` → `runtime.local.json` → registered `OS_ORGANISM_*` ENV) before spawning
`paths.caddy_bin run --config paths.caddyfile`.

| Variable | Source | Note |
|---|---|---|
| `OS_ORGANISM_CADDY_HOST` | `services.caddy.host` | `bind` directive; must be exactly `127.0.0.1` |
| `OS_ORGANISM_CADDY_PORT` | `services.caddy.port` | listener port |
| `OS_ORGANISM_UI_ROOT` | `paths.ui_root` (`EC/ui`) | **absolute** path; Caddy does not resolve relative paths |
| `OS_ORGANISM_ACCESS_HOST` / `_PORT` | `services.access` | Access Service |
| `OS_ORGANISM_ROUTER_HOST` / `_PORT` | `services.router` | Router; host must be exactly `127.0.0.1` |
| `OS_ORGANISM_M2_HOST` / `_PORT` | `services.m2` | M2 Service |

**Ports per instance** (Caddy / Access / Router / M2; WorkerBee is not behind Caddy):

| Instance | Ports | Set in |
|---|---|---|
| production | 8080 / 8100 / 8000 / 8200 | `config/runtime.json` defaults (`<ProdRoot>\instance\runtime.local.json` may restate them) |
| dev lane | lane-specific, never the production ports | `<LaneRoot>\os_organism\config\runtime.local.json` |

The Caddyfile names no port. The Observer port of an instance is its Caddy port + 820.

The managed start points `XDG_CONFIG_HOME` / `XDG_DATA_HOME` at `<logs_dir>\caddy`, so Caddy's
`autosave.json`, `instance.uuid` and storage land there (a hand-started Caddy uses the operator's
`%AppData%` instead). The admin API is off (`admin off`); shutdown is by process, never `caddy stop`.

---

## Routing

| Browser URL | Target |
|---|---|
| `http://127.0.0.1:<CADDY_PORT>/` | UI static files (`OS_ORGANISM_UI_ROOT`), `Cache-Control: no-cache` |
| `/access/*` | `<ACCESS_HOST>:<ACCESS_PORT>` (Access Service) |
| `/router/*` | `<ROUTER_HOST>:<ROUTER_PORT>` (Router) |
| `/m2/*` | `<M2_HOST>:<M2_PORT>` (M2; the Worker is not exposed) |

`handle_path` strips the prefix: `/access/health` → Access `/health`, `/access/access_list` (POST) →
Access `/access_list`, `/router/api/models` → Router `/api/models`.

Design rules (Caddyfile):

1. The `@foreign_host` handler comes first, the API `handle_path` blocks before the `file_server`
   fallback — handler order matters.
2. Same origin for UI and APIs: no CORS.
3. ENV-only configuration.

---

## Start / stop

Caddy is started, stopped and supervised only as part of the MainHost lifecycle:

```powershell
<ProdRoot>\os.cmd start          # production; also status | stop | restart
<LaneRoot>\bin\os.cmd start      # a dev lane, on its own ports
```

Only this path carries the lifecycle guarantees (single owner, port checks, health probes, clean
stop). Lifecycle details and pane diagnosis: `os_organism/EC/bootstrap/FACT_SHEET.md`.

---

## Debug procedure

**Validate the Caddyfile** (no listener; needs the ENV set, see below):

```powershell
& <LaneRoot>\os_organism\EC\caddy\runtime\caddy.exe validate --config <LaneRoot>\os_organism\EC\caddy\Caddyfile
```

**Unmanaged debug run — not a start path.** Dev lane only, never production ports. A hand-started
Caddy is outside the lifecycle guarantee: the bootstrap neither owns, observes nor stops it, and it
collides with a managed Caddy on the same port (check `<LaneRoot>\bin\os.cmd status` first). The ENV
below is set by hand and **not** validated by the typed config — keep every host `127.0.0.1`. Take
the `<…_PORT>` values from your lane's `runtime.local.json`.

```powershell
$env:OS_ORGANISM_CADDY_HOST  = "127.0.0.1"
$env:OS_ORGANISM_CADDY_PORT  = "<CADDY_PORT>"
$env:OS_ORGANISM_UI_ROOT     = "<LaneRoot>\os_organism\EC\ui"
$env:OS_ORGANISM_ACCESS_HOST = "127.0.0.1"
$env:OS_ORGANISM_ACCESS_PORT = "<ACCESS_PORT>"
$env:OS_ORGANISM_ROUTER_HOST = "127.0.0.1"
$env:OS_ORGANISM_ROUTER_PORT = "<ROUTER_PORT>"
$env:OS_ORGANISM_M2_HOST     = "127.0.0.1"
$env:OS_ORGANISM_M2_PORT     = "<M2_PORT>"

cd <LaneRoot>\os_organism\EC\caddy
.\runtime\caddy.exe validate --config .\Caddyfile
.\runtime\caddy.exe run --config .\Caddyfile     # Ctrl+C to stop
```

**Troubleshooting**

| Symptom | Check |
|---|---|
| Caddy will not start | `caddy.exe validate` (above); a missing ENV variable is named in Caddy's error. Managed start: the bootstrap reports a missing `_CADDY_ENV` before spawning. |
| Port already in use | find the owner (below). A managed service → `os.cmd stop` / `restart` of its instance. Stop by PID only a debug Caddy you started yourself and have verified; never kill by image name (production and lanes run `caddy.exe` / `python.exe` on the same host). |
| 502 Bad Gateway | the backend is down or on another port (below; also through Caddy: `/access/health`, `/router/api/health`) |
| 421 `host … is not allowed` | the request's `Host` is not `127.0.0.1`, `localhost` or `[::1]` — use one of those names |

```powershell
# owner of a listening port
Get-NetTCPConnection -LocalPort <PORT> -State Listen | ForEach-Object { Get-Process -Id $_.OwningProcess }
# backend health (production ports shown; a lane uses its own Access/Router ports)
Invoke-RestMethod http://127.0.0.1:8100/health        # Access
Invoke-RestMethod http://127.0.0.1:8000/api/health    # Router
```

---

## Security

- **Loopback only, HTTP, no TLS.** `services.caddy.host` and `services.router.host` must be exactly
  `127.0.0.1`; the typed config (`os_organism/config/models.py`, `CaddyEndpoint` / `RouterEndpoint`)
  rejects any other value (`localhost`, `::1`, `0.0.0.0` included) from `runtime.local.json` or
  `OS_ORGANISM_CADDY_HOST` / `OS_ORGANISM_ROUTER_HOST` before anything starts. Reason: the Router
  control surface behind `/router/*` is unauthenticated, and the proxy adds no authentication.
- **Local host names only.** The first handler (`@foreign_host`) answers 421 to any `Host` other than
  `127.0.0.1`, `localhost` or `[::1]` (any port), before any `reverse_proxy` or `file_server` —
  closing DNS rebinding through the proxy. Access, Router, Workerbee and M2 check the same names on
  their own ports (`os_organism.EC.contracts.local_host.LocalHostGuard`).
- **Admin API off**: no config-reload endpoint on `localhost:2019`.
- Remote or authenticated exposure is not a configuration option; it is separate future design work
  (BL-107).
