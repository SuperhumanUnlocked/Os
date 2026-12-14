# Config Layer — Fact Sheet

**Component:** os_organism.config
**Fact Sheet Version:** v1.8.0
**Status:** Stable

---

## Interface

**Shared library, no service.** `load_config()` assembles the canonical sources, hydrates domain-scoped Pydantic projections and returns an immutable `RuntimeConfig`; raw merged dictionaries stay internal.

```python
from os_organism.config.loader import load_config
cfg = load_config()
agent_endpoint = cfg.runtime_target.agent.endpoint
port = cfg.services.router.port
```

Other public entries: `resolve_bundle_root()`, `resolve_instance_dir()` / `instance_dir_override()`, `print_resolved_config()` (secrets redacted), `spark_endpoint_is_defaulted()` / `warn_if_spark_defaulted()`, `RuntimeConfig.as_context()` (JSON projection, read by `os_organism/smoke_test.ps1`), `RuntimeTargetConfig.project()`.

### `yaml_strict` — strict YAML for governance data

`strict_safe_load(stream)` is `yaml.safe_load` except that a mapping declaring one key twice is an error instead of last-wins. Same stream forms (`str`, open text file), same value wherever both agree. The failure is a plain `yaml.constructor.ConstructorError` (a `yaml.YAMLError`); the module has no error policy of its own — each caller's existing `YAMLError` handling decides. Merge keys are not duplicates (`<<: *anchor` beside an explicit key: the explicit key wins); only two explicit occurrences are refused. `StrictSafeLoader` is exported for callers that need the class.

```python
from os_organism.config.yaml_strict import strict_safe_load
policy = strict_safe_load(path.read_text(encoding="utf-8"))
```

---

## Config Merge Order

```
runtime.json (defaults) → runtime.local.json (overrides) → OS_ORGANISM_* ENV (highest)
```

1. `runtime.json` — committed defaults, always `<BundleRoot>/config/runtime.json`.
2. `runtime.local.json` — gitignored machine overrides, read from the **instance dir** (`resolve_instance_dir()`): `OS_ORGANISM_INSTANCE_DIR` when set (absolute only), else `<BundleRoot>/config/`. The instance-dir path is part of the config fingerprint. Keys prefixed `_` are skipped by the merge at every level.
3. `OS_ORGANISM_*` ENV (`env_registry.SOURCE_OVERRIDES`) — exported to children by the bootstrap campaign.

**BundleRoot** = the directory holding `config/runtime.json` (`<LaneRoot>\os_organism` in a lane, `<release root>\os_organism` in a v2 release): `OS_ORGANISM_ROOT` when set, else a walk up from `loader.py`.

**Instance dir.** A release root is sealed and carries no machine state, so production keeps its machine-local files in `<ProdRoot>\instance`: the production forwarder `<ProdRoot>\os.cmd` sets `OS_ORGANISM_INSTANCE_DIR` and `GEPETTO_INSTANCE_DIR` (the name v1-layout releases read) to `<ProdRoot>\instance`, derived from its own location. Files there: `runtime.local.json`; `client_topology.local.json` (`MK/governance/topology_local.resolve_topology_path()` follows the same override; without it the file stays in `MK/governance/config/`); `mcp_http.local.json` (read only by the EC file service's MCP HTTP origin via `resolve_instance_dir()`, never merged by the loader). The variable places configuration only; it never grants production authority (`persistence.state_root.is_production_root()`, below).

Failures: parse/object/path-assembly → `ConfigSourceError`; typed domain failures and unknown top-level or domain fields → `ConfigValidationError` (named, sanitized); a child whose normalized fingerprint differs from `OS_ORGANISM_CONFIG_FINGERPRINT` → `ConfigSnapshotMismatchError`. Invalid required values are never replaced by defaults; an absent top-level domain is a named failure (no `{}` domains).

### runtime.json Keys

| Key | Purpose | Default |
|-----|---------|---------|
| `paths.logs_dir` | Log directory (bootstrap transition logs, campaign record, panes, lock) | `var/log`; **`<data_dir>/log` when `runtime.local.json` sets `paths.data_dir` and not `paths.logs_dir`** |
| `paths.data_dir` | **Productive state root**: every live-state path derives from it (*State root*) | `var/data` |
| `paths.caddy_bin` | Caddy executable | `EC/caddy/runtime/caddy.exe` |
| `paths.caddyfile` | Caddyfile | `EC/caddy/Caddyfile` |
| `paths.ui_root` | UI files | `EC/ui` |
| `paths.machine_config_dir` | Optional: machine-local directory of the Epoptis Observer's machine file; MainHost passes `<dir>\observer.local.json` to the Observer's lane command (`os_organism/EC/bootstrap/FACT_SHEET.md` §3). **Instance `runtime.local.json` only** — refused in `runtime.json`, no ENV mapping, never normalized against BundleRoot | absent = unset: no default machine file, so MainHost's Observer start check refuses (the optional Observer is skipped) and the release fence refuses every cut-over |
| `services.access.{host,port}` | S1 Access | `127.0.0.1:8100` |
| `services.router.{host,port}` | S2 Router | `127.0.0.1:8000` |
| `services.m2.{host,port}` | M2 | `127.0.0.1:8200` |
| `services.workerbee.{host,port}` | S5 WorkerBee | `127.0.0.1:8300` |
| `services.caddy.{host,port}` | Caddy | `127.0.0.1:8080` |
| `spark.endpoint` | Transitional supplier for the neutral runtime target | `http://127.0.0.1:8000` (safe default; provision via `runtime.local.json` / `OS_ORGANISM_SPARK_ENDPOINT`) |
| `spark.health_defaults` | Runtime health backoff schedule + timeout | `timeout_sec` 900 |
| `ollama.endpoint` | Ollama URL | `http://127.0.0.1:11434` |
| `ollama.health_url` | Ollama health probe | `http://127.0.0.1:11434/api/tags` |
| `ui.open_browser` | Auto-open browser on start | `true` |

**The 8xxx service ports are the production defaults.** `<ProdRoot>\instance\runtime.local.json` sets `paths.data_dir = <StateRoot>` and repeats access 8100 / router 8000 / caddy 8080; M2 and WorkerBee use these defaults. A dev lane therefore **must** override all five in `<LaneRoot>\os_organism\config\runtime.local.json`; a service it omits falls back to its production port and collides with production's listeners:

| Instance | access | router | m2 | workerbee | caddy |
|---|---|---|---|---|---|
| production | 8100 | 8000 | 8200 | 8300 | 8080 |
| Lane 1 | 18100 | 18000 | 18200 | 18300 | 18080 |
| Lane 2 | 28100 | 28000 | 28200 | 28300 | 28080 |

A dev lane leaves `data_dir` unset (stores in `<LaneRoot>\os_organism\var\data`). Separate ports are not isolation: they do not keep lane code away from the productive instance or the shared model host.

### ENV Overrides

| ENV Variable | Overrides | Cast | Notes |
|---|---|------|-------|
| `OS_ORGANISM_ACCESS_HOST` / `_PORT` | `services.access.host` / `.port` | str / int | |
| `OS_ORGANISM_ROUTER_HOST` / `_PORT` | `services.router.host` / `.port` | str / int | host must be `127.0.0.1` |
| `OS_ORGANISM_CADDY_HOST` / `_PORT` | `services.caddy.host` / `.port` | str / int | host must be `127.0.0.1` |
| `OS_ORGANISM_M2_HOST` / `_PORT` | `services.m2.host` / `.port` | str / int | |
| `OS_ORGANISM_WORKERBEE_HOST` / `_PORT` | `services.workerbee.host` / `.port` | str / int | |
| `OS_ORGANISM_SPARK_ENDPOINT` | `spark.endpoint` | str | |
| `OS_ORGANISM_UI_ROOT` | `paths.ui_root` | str | **Must be absolute** (`SourceOverride.absolute_only`) |
| `OS_ORGANISM_ROOT` | BundleRoot resolution | path | Bypass marker-file walk; must point at a dir containing `config/runtime.json` — this is the **BundleRoot** (`<repo>\os_organism`), **not** the repository root. Pointing it at the repo root makes `load_config()` raise (`ConfigSourceError`, no fallback to the walk). Selects config only; never production identity. |
| `OS_ORGANISM_INSTANCE_DIR` | instance dir of `runtime.local.json` / `client_topology.local.json` / `mcp_http.local.json` | path | **Must be absolute.** Set by the production forwarder; unset on dev lanes. Configuration placement only. |

`OS_ORGANISM_CONFIG_FINGERPRINT` is snapshot transport (parent → child), not an override.

---

## State root — what `paths.data_dir` decides

`paths.data_dir` is the **productive state root**: the single value `os_organism/persistence/state_root.py` derives every live-state location from, so no live state is derived from the code's own location. Set it only in `runtime.local.json` (productive: `<ProdRoot>\instance\runtime.local.json`), never in the committed `runtime.json`.

| Derived by | Path |
|---|---|
| `resolve_state_root()` | `paths.data_dir`, absolute (lazy, memoized per process; no fallback when unresolvable) |
| `store_dir(role)` | `<root>/<role>` for `registry`, `governance`, `access`, `assessment`, `log`, `epoptis`, `dist`, `deploy-locks` (closed set; anything else raises). A capable release on a marked root puts the first four in `<root>/generations/<release id>/<role>` (persistence FACT_SHEET, *Store generations*) |
| `DEFAULT_DB_REGISTRY[name].db_path` | `store_dir(<role>)/<role>.db` |
| `logs_dir()` / `epoptis_dir()` / `dist_dir()` | `<root>/log`, `<root>/epoptis`, `<root>/dist` |
| `registry_db_path()` / `registry_backups_dir()` / `registry_snapshots_dir()` | `store_dir("registry")` + `/registry.db`, `/backups`, `/snapshots` |
| `deployment_binding_path()` | `<root>/deployment_targets.yaml` |

Dev lane: `<LaneRoot>\os_organism\var\data\<role>` (same sub-layout, created by `os_organism/setup.ps1`). Productive: `<StateRoot>\…`, marked productive by `gepetto-productive-state-root.json`, which the operator places; no code creates it.

Config is read on **first use, never at import** (`store.py` and `db_registry.py` import `state_root` at module scope). `reset_state_root_cache()` is a test seam only.

`runtime.local.template.json` carries the key **disabled** as `paths._data_dir` (the merge skips `_`-prefixed keys), so `setup.ps1`'s copy-if-absent cannot hand a fresh install a productive root; an operator enables it by dropping the underscore and putting an absolute path outside the release root.

### The production gate is the release root, not the state root

Where the state lives does not decide whether a host may mutate a device. That is `persistence.state_root.is_production_root()`: a valid, non-rehearsal `release.json` beside the **executing code**, no `.git` entry at or above that root, that root the release its ProdRoot's `current` junction names (`<root>\..\..\current` resolves to it), and the state root outside it. Filesystem only; no git, environment variable or config key takes part (config only supplies the state root); every uncertainty answers "not production". Refusal `NOT_PRODUCTION_ROOT`, exit code per entry (`EC/profiles` reconcile: DEGRADED, exit 2; `EC/device_agents` `deploy`/`deploy-profiles`/`bootstrap`: exit 3; persistence CLI on a marked root: exit 1). `--allow-dev-root` is accepted and has **no effect**.

- **Public device-mutating entries** — `EC/profiles` `reconcile` (CLI), `reconcile_client_bundle` (the Router's profile route), the Registry write hook, `EC/device_agents` `deploy`/`deploy-profiles`/`bootstrap` — ask it **first**, before any binding or Registry read.
- **The internal backstop** for a caller entering `EC/profiles` `reconcile_all()` directly is not first: it reads the client universe, and each client leg reads its rows and generates into a temporary directory before the per-client check refuses — still ahead of any deploy call (its Registry-authority gate `NOT_STATE_ROOT_REGISTRY` refuses after the universe read; `EC/profiles` FACT_SHEET).

| Running from | `paths.data_dir` | `is_production_root()` | Remote mutation |
|---|---|---|---|
| a dev checkout or worktree (any `.git` at or above) | anything | `False` | refused |
| a rehearsal release (`"rehearsal": true`) | anything | `False` | refused |
| a sealed release `<ProdRoot>\releases\<tag>` | inside the release | `False` | refused |
| a sealed release `current` does not name | anything | `False` | refused |
| **the sealed release `current` names** | **absolute, outside it** (`<StateRoot>`) | **`True`** | permitted |

The active release is additionally refused its own state root while that root is absent or has no valid marker of its own (`UNMARKED_PRODUCTION_ROOT`; persistence FACT_SHEET, *Configuration Boundary*).

Fresh-host provisioning sequence (create the root, restore the baseline, place the binding, generate, deploy): `os_organism/EC/registry/FACT_SHEET.md`, *Fresh-host provisioning*.

---

## Key Concepts

- **Path normalization:** `paths.*` values resolve to absolute OS paths relative to BundleRoot (`normalize_paths=True`, default); absolute values are taken as given. Exception: `paths.machine_config_dir`, checked raw at assembly and never resolved.
- **Secret redaction:** `print_resolved_config()` redacts values whose key contains `secret`, `token`, `password`, `key` or `credential`.
- **Neutral projection:** consumers use `RuntimeTargetConfig.project()` with semantic target, capability and `mainhost` network context. Agent uses the supplier endpoint directly; Ollama and Registry Heavy keep their scheme/port/path, only the routable address is projected.
- **Child hydration:** S1 Access, M2, S5 WorkerBee and Router hydrate this typed contract independently; the bootstrap exports Caddy/process transport values plus the fingerprint, and each child must match it.

---

## Dependencies

**Requires:** Python stdlib, `pydantic`, PyYAML (`yaml_strict`).
**Used by:**
- `EC/bootstrap` (ENV export to child services; `campaign.py` and `spawn.py` copy the environment);
- every service and `persistence.state_root` (`load_config`, `resolve_instance_dir`); `MK/governance/topology_local` (`instance_dir_override`);
- `os_organism/smoke_test.ps1` (`load_config().as_context()` as JSON);
- `EC/router/config/runtimes_loader.py` (Spark endpoint);
- `yaml_strict.strict_safe_load`: `EC/device_agents/deploy` (binding, target-type manifests), `EC/registry/manifest_ingest`, `EC/router/config/loader` (`router.yaml`), `M2/service` (worker policy and instructions), `persistence` (resilience policy, classification manifest). `Epoptis/dependency_reporting` enforces the same rule through a local copy (that package holds no cross-domain edges).

---

## Gotchas

- **`runtime.local.json` is gitignored** — create it per machine from `runtime.local.template.json` (productive: in `<ProdRoot>\instance\`, never inside a release).
- **`paths.data_dir` places state; it does not grant production.** A dev lane with an external `data_dir` is still not production. Code that is not the active production release, pointed at a marked productive state root (by instance config or `OS_ORGANISM_INSTANCE_DIR`), is refused `NOT_PRODUCTION_ROOT` at every admitted store open (persistence framework opens and CLI, Registry, governance and Access stores; `persistence.state_root.admit_state_path`) — still, never run dev code with the production instance dir.
- **`logs_dir` follows `data_dir`** when only `data_dir` is set. When config itself cannot load, the bootstrap writes its crash log and lock under `%LOCALAPPDATA%\Gepetto\log` (never into the checkout or a sealed release).
- **Safe default `127.0.0.1`** — without Spark connectivity services run degraded.
- **ENV wins** over both files.
- **Every direct ENV read in production code is registered** — `os.getenv`, `os.environ.get`, `os.environ[...]` and a bare `os.environ` outside `loader.py` need a `(file, key)` row in `env_registry.DIRECT_ENV_REGISTRY` with its `EnvReason`. A whole-environment copy is key `"*"` (`EC/bootstrap/campaign.py`, `EC/bootstrap/spawn.py`, `Epoptis/dependency_reporting/probes.py`). `tests/test_env_architecture.py::test_every_direct_production_env_read_is_registered` refuses an unregistered read; its Family `config.direct_env_registration` selects it on every `.py` change.
- **`OS_ORGANISM_UI_ROOT` and `OS_ORGANISM_INSTANCE_DIR` must be absolute** — a relative value raises `ConfigSourceError` ("override must be an absolute path").
- **`paths.machine_config_dir` is unset, set or refused — never silently unset.** Absent = unset. Set = a fully qualified path (drive with root, or UNC) whose leaf is `machine-config` (ASCII case-insensitive; a non-ASCII look-alike is another leaf). Anything else (`null`, non-string, `""`, whitespace, relative, `D:x`, `\x`, another leaf) raises `CONFIG_SOURCE_ERROR[runtime.local.json] at paths.machine_config_dir: <reason>`; in `runtime.json` the key itself is refused. Rule: `models.machine_config_dir_refusal` (also the `RuntimePaths` validator); vectors: `tests/test_loader.py::MACHINE_CONFIG_DIR_VECTORS`.
- **Router and Caddy bind loopback only** — `services.router.host` and `services.caddy.host` must be exactly `127.0.0.1` (the Router control surface is unauthenticated); anything else, from file or ENV, is a `ConfigValidationError`. Access, M2 and WorkerBee hosts are not restricted.
- **Retired facts** — `spark.host`, `spark.agent_port`, `spark.timeout_ms` and `OS_ORGANISM_SPARK_HOST` are rejected/absent, never reinterpreted. `test_connectivity.py` guards the production surface only.
- **A duplicate YAML key is refused, not resolved** — `yaml.safe_load` drops the first occurrence silently, which is why governance data uses `strict_safe_load`.

---

## Directory Structure

```
os_organism/config/
├── loader.py                     # merge, BundleRoot, instance dir, ENV, fingerprint
├── models.py                     # domain-scoped typed projections
├── errors.py                     # named source/validation/snapshot failures
├── env_registry.py               # source overrides and the direct-ENV registry
├── yaml_strict.py                # StrictSafeLoader / strict_safe_load
├── runtime.json                  # committed defaults
├── runtime.local.template.json   # template for runtime.local.json
├── runtime.local.json            # machine-specific (gitignored; dev lane only)
└── tests/
    ├── test_loader.py            # source precedence, paths, redaction, machine_config_dir vectors
    ├── test_contract.py          # hydration, failure, fingerprint contract
    ├── test_connectivity.py      # neutral projection, retired-fact guards
    ├── test_spark_defaulted.py   # defaulted-endpoint warning
    ├── test_env_architecture.py  # direct-ENV architecture guard
    └── test_yaml_strict.py       # duplicate-key refusal, merge keys, stream forms
```

`mcp_http.local.json` (MCP HTTP origin endpoint, gitignored) may also sit in this directory on a dev lane; its template is `EC/file_service/config/mcp_http.local.json.template`.

---

## Test

```powershell
cd <LaneRoot>
.\.venv\Scripts\python.exe -m pytest os_organism\config\tests -v
```

Family evidence (DevInfra catalog): the whole folder is the oracle of `config.runtime_configuration_contract`; `test_loader.py::TestLoadConfig` and `::TestServiceEnvOverrides` of `cross.runtime_config_surface`; `test_env_architecture.py::test_every_direct_production_env_read_is_registered` of `config.direct_env_registration`. Tests marked `tier_b` run only in the T3 full run; T1/T2 plans deselect them.
