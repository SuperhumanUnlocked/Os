# Config Layer — Fact Sheet

**Component:** `os_organism.config`
**Purpose:** Assembles the canonical runtime configuration (merge, overrides, path resolution) into an immutable typed `RuntimeConfig`. It places configuration and state; it never grants production authority.
**Fact Sheet Version:** v2.0.0
**Describes Code Version:** Lane 1 `cd92d8b776bd982b71314177501134c979fce5f9`
**Last Updated:** 2026-12-14
**Maintainer:** PM2 (BL-205 review stream)
**Status:** Production-Ready

---

## Interface

### Functions

Shared library, no service. Raw merged dictionaries stay internal.

| Entry | Module | Returns / effect |
|---|---|---|
| `load_config()` | `loader.py` | immutable `RuntimeConfig` of domain-scoped Pydantic projections (`models.py`) |
| `resolve_bundle_root()` | `loader.py` | BundleRoot (below) |
| `resolve_instance_dir()` / `instance_dir_override()` | `loader.py` | instance dir of the machine-local files (below) |
| `print_resolved_config()` | `loader.py` | rendered config, secrets redacted |
| `spark_endpoint_is_defaulted()` / `warn_if_spark_defaulted()` | `loader.py` | defaulted-Spark detection and warning |
| `RuntimeConfig.as_context()` | `models.py` | JSON projection (read by `os_organism/smoke_test.ps1`) |
| `RuntimeTargetConfig.project()` | `models.py` | neutral runtime-target projection (Key Concepts) |
| `strict_safe_load(stream)`, `StrictSafeLoader` | `yaml_strict.py` | `yaml.safe_load` that refuses a mapping key declared twice |
| `SOURCE_OVERRIDES`, `DIRECT_ENV_REGISTRY`, `EnvReason` | `env_registry.py` | ENV override table; registry of direct ENV reads |
| `ConfigSourceError`, `ConfigValidationError`, `ConfigSnapshotMismatchError` | `errors.py` | named failures (Refusals) |

### Quick Example

```python
from os_organism.config.loader import load_config
cfg = load_config()
agent_endpoint = cfg.runtime_target.agent.endpoint
port = cfg.services.router.port
```

```python
from os_organism.config.yaml_strict import strict_safe_load
strict_safe_load("a: 1\nb: 2\n")   # {'a': 1, 'b': 2}
strict_safe_load("a: 1\na: 2\n")   # raises yaml.constructor.ConstructorError (duplicate key)
```

### `yaml_strict`

Same stream forms (`str`, open text file) and values as `yaml.safe_load` wherever both agree. A duplicate explicit key raises plain `yaml.constructor.ConstructorError` (a `yaml.YAMLError`); each caller's existing `YAMLError` handling decides, the module has no error policy. Merge keys are not duplicates (`<<: *anchor` beside an explicit key: the explicit key wins).

### Refusals

| Failure | Raised when |
|---|---|
| `ConfigSourceError` | parse/object/path-assembly failure; a relative `OS_ORGANISM_UI_ROOT` / `OS_ORGANISM_INSTANCE_DIR` ("override must be an absolute path"); `OS_ORGANISM_ROOT` without `config/runtime.json`; an invalid `paths.machine_config_dir` |
| `ConfigValidationError` | typed domain failure; unknown top-level or domain field; Router/Caddy host other than `127.0.0.1` (named, sanitized) |
| `ConfigSnapshotMismatchError` | a child's normalized fingerprint differs from `OS_ORGANISM_CONFIG_FINGERPRINT` |

Invalid required values are never replaced by defaults; an absent top-level domain is a named failure (no `{}` domains).

---

## State

### Config Merge Order

```
runtime.json (defaults) → runtime.local.json (overrides) → OS_ORGANISM_* ENV (highest)
```

| Source | Location | Rule |
|---|---|---|
| `runtime.json` | always `<BundleRoot>/config/runtime.json` | committed defaults |
| `runtime.local.json` | instance dir: `OS_ORGANISM_INSTANCE_DIR` when set (absolute only), else `<BundleRoot>/config/` | gitignored machine overrides; the instance-dir path is part of the config fingerprint; keys prefixed `_` are skipped at every level |
| `OS_ORGANISM_*` ENV | `env_registry.SOURCE_OVERRIDES` | exported to children by the bootstrap campaign |

**BundleRoot** = the directory holding `config/runtime.json` (`<LaneRoot>\os_organism` in a lane, `<release root>\os_organism` in a v2 release): `OS_ORGANISM_ROOT` when set, else a walk up from `loader.py`.

**Instance dir.** Production keeps its machine-local files in `<ProdRoot>\instance` (a release root is sealed): the forwarder `<ProdRoot>\os.cmd` sets `OS_ORGANISM_INSTANCE_DIR` and `GEPETTO_INSTANCE_DIR` (read by v1-layout releases) to it, derived from its own location. Files there:

| File | Reader |
|---|---|
| `runtime.local.json` | `load_config()` (merged) |
| `client_topology.local.json` | `MK/governance/topology_local.resolve_topology_path()` (same override; without it `MK/governance/config/`) |
| `mcp_http.local.json` | EC file service MCP HTTP origin via `resolve_instance_dir()`; never merged. Dev lane: `<BundleRoot>/config/`, template `EC/file_service/config/mcp_http.local.json.template` |

The variable places configuration only; it never grants production authority (*The production gate is the release root, not the state root*).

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
| `spark.health_defaults` | Cold Heavy and Trial readiness, including warmup and final evidence. Override on load in runtime.local.json. | `timeout_sec` 1200 |
| `ollama.endpoint` | Ollama URL | `http://127.0.0.1:11434` |
| `ollama.health_url` | Ollama health probe | `http://127.0.0.1:11434/api/tags` |
| `ui.open_browser` | Auto-open browser on start | `true` |

**The 8xxx service ports are the production defaults.** `<ProdRoot>\instance\runtime.local.json` sets `paths.data_dir = <StateRoot>` and repeats access 8100 / router 8000 / caddy 8080; M2 and WorkerBee use these defaults. A dev lane **must** override all five in `<LaneRoot>\os_organism\config\runtime.local.json`; an omitted service falls back to its production port and collides with production's listeners:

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

The Device Agent resolver registers `*` as a `PROCESS_BOUNDARY` because the approved Trial container supplies its non-secret `env_names` at deployment. The private precheck reads only those names before and after the vacancy survey. Missing, empty or changed values refuse admission. The resolver never copies or forwards the host environment.

---

## State root — what `paths.data_dir` decides

`paths.data_dir` is the **productive state root**: the single value `os_organism/persistence/state_root.py` derives every live-state location from; no live state is derived from the code's own location. Set the productive value only in `runtime.local.json` (`<ProdRoot>\instance\runtime.local.json`), as an absolute path outside the release root; never in the committed `runtime.json`.

| Derived by (`persistence/state_root.py`) | Path |
|---|---|
| `resolve_state_root()` | `paths.data_dir`, absolute (lazy, memoized per process; no fallback when unresolvable) |
| `store_dir(role)` | `<root>/<role>` for `registry`, `governance`, `access`, `assessment`, `log`, `epoptis`, `dist`, `deploy-locks` (closed set; anything else raises). A capable release on a marked root puts the first four in `<root>/generations/<release id>/<role>` (persistence FACT_SHEET, *Store generations*) |
| `DEFAULT_DB_REGISTRY[name].db_path` | `store_dir(<role>)/<role>.db` |
| `logs_dir()` / `epoptis_dir()` / `dist_dir()` | `<root>/log`, `<root>/epoptis`, `<root>/dist` |
| `registry_db_path()` / `registry_backups_dir()` / `registry_snapshots_dir()` | `store_dir("registry")` + `/registry.db`, `/backups`, `/snapshots` |
| `deployment_binding_path()` | `<root>/deployment_targets.yaml` |

| Instance | State root | Marker |
|---|---|---|
| dev lane | `<LaneRoot>\os_organism\var\data` (same sub-layout, created by `os_organism/setup.ps1`) | none |
| productive | `<StateRoot>\…` | `gepetto-productive-state-root.json`, placed by the operator; no code creates it |

- Config is read on **first use, never at import** (`EC/registry/store.py`, `MK/governance/store.py` and `persistence/db_registry.py` import `state_root` at module scope); `reset_state_root_cache()` is a test seam only.
- `runtime.local.template.json` carries the key **disabled** as `paths._data_dir`, so `setup.ps1`'s copy-if-absent cannot hand a fresh install a productive root; the operator enables it by dropping the underscore and setting an absolute path outside the release root.
- Fresh-host provisioning sequence (create the root, restore the baseline, place the binding, generate, deploy): `os_organism/EC/registry/FACT_SHEET.md`, *Fresh-host provisioning*.

### The production gate is the release root, not the state root

Where the state lives never decides whether a host may mutate a device or productive state. That is `persistence.state_root.is_production_root()` (release identity of the **executing code**: definition and admission codes in `os_organism/persistence/FACT_SHEET.md`, *Configuration Boundary*); config only supplies the state root, and no ENV variable or config key takes part. Refusal `NOT_PRODUCTION_ROOT`, exit code per entry: `EC/profiles` reconcile DEGRADED, exit 2; `EC/device_agents` `deploy`/`deploy-profiles`/`bootstrap` exit 3; persistence CLI on a marked root exit 1. `--allow-dev-root` is accepted and has **no effect**.

- **Public device-mutating entries** — `EC/profiles` `reconcile` (CLI), `reconcile_client_bundle` (the Router's profile route), the Registry write hook, `EC/device_agents` `deploy`/`deploy-profiles`/`bootstrap` — ask it **first**, before any binding or Registry read.
- **The internal backstop** for a caller entering `EC/profiles` `reconcile_all()` directly is not first: it reads the client universe, and each client leg reads its rows and generates into a temporary directory before the per-client check refuses — still ahead of any deploy call (`NOT_STATE_ROOT_REGISTRY` refuses after the universe read; `EC/profiles` FACT_SHEET).

| Running from | `paths.data_dir` | `is_production_root()` | Production-identity gate |
|---|---|---|---|
| a dev checkout or worktree (any `.git` at or above) | anything | `False` | refused |
| a rehearsal release (`"rehearsal": true`) | anything | `False` | refused |
| a sealed release `<ProdRoot>\releases\<tag>` | inside the release | `False` | refused |
| a sealed release `current` does not name | anything | `False` | refused |
| **the sealed release `current` names** | **absolute, outside it** (`<StateRoot>`) | **`True`** | passed — not yet authorized |

`True` is necessary, never sufficient: every further gate stays binding. The active release is refused its own state root while that root is absent or has no valid marker of its own (`UNMARKED_PRODUCTION_ROOT`; the deploy gate `binding.production_refusal` and the MainHost boot check the same); every store open still passes state admission and the store-generation rules (persistence FACT_SHEET, *Configuration Boundary*, *Store generations*); each entry keeps its own operation gates (release lock, binding and Registry checks; `EC/profiles` and `EC/device_agents` FACT_SHEETs).


---

## Dependencies

**Requires:** Python stdlib, `pydantic`, PyYAML (`yaml_strict`).
**Used By:**

| Consumer | Uses |
|---|---|
| `EC/bootstrap` | ENV export to child services (`campaign.py`, `spawn.py` copy the environment) |
| every service, `persistence.state_root` | `load_config`, `resolve_instance_dir` |
| `MK/governance/topology_local` | `instance_dir_override` |
| `os_organism/smoke_test.ps1` | `load_config().as_context()` as JSON |
| `EC/router/config/runtimes_loader.py` | Spark endpoint |
| `EC/device_agents/deploy` (binding, target-type manifests), `EC/registry/manifest_ingest`, `EC/router/config/loader` (`router.yaml`), `M2/service` (worker policy, instructions), `persistence` (resilience policy, classification manifest) | `yaml_strict.strict_safe_load` |

`Epoptis/dependency_reporting` enforces the duplicate-key rule through a local copy (that package holds no cross-domain edges).

---

## Key Concepts

- **Path normalization:** `paths.*` values resolve to absolute OS paths relative to BundleRoot (`normalize_paths=True`, default); absolute values are taken as given. Exception: `paths.machine_config_dir`, checked raw at assembly and never resolved.
- **Secret redaction:** `print_resolved_config()` redacts values whose key contains `secret`, `token`, `password`, `key` or `credential`.
- **Neutral projection:** consumers use `RuntimeTargetConfig.project()` with semantic target, capability and `mainhost` network context. Agent uses the supplier endpoint directly; Ollama and Registry Heavy keep their scheme/port/path, only the routable address is projected.
- **Child hydration:** S1 Access, M2, S5 WorkerBee and Router hydrate this typed contract independently; the bootstrap exports Caddy/process transport values plus the fingerprint, and each child must match it.

---

## Gotchas

- **`runtime.local.json` is gitignored** — create it per machine from `runtime.local.template.json` (productive: in `<ProdRoot>\instance\`, never inside a release).
- **`paths.data_dir` places state; data_dir grants no production authority.** A dev lane with an external `data_dir` is still not production. Code that is not the active production release, pointed at a marked productive state root (by instance config or `OS_ORGANISM_INSTANCE_DIR`), is refused `NOT_PRODUCTION_ROOT` at every admitted store open (persistence framework and CLI, Registry, governance and Access stores; `persistence.state_root.admit_state_path`) — still, never run dev code with the production instance dir.
- **`logs_dir` follows `data_dir`** when only `data_dir` is set. When config itself cannot load, the bootstrap writes its crash log and lock under `%LOCALAPPDATA%\Gepetto\log` (never into the checkout or a sealed release).
- **Safe default `127.0.0.1`** — without Spark connectivity services run degraded.
- **ENV wins** over both files.
- **Every direct ENV read in production code is registered** — `os.getenv`, `os.environ.get`, `os.environ[...]` and a bare `os.environ` need a `(file, key)` row in `env_registry.DIRECT_ENV_REGISTRY` with its `EnvReason`. A whole-environment copy is key `"*"` (`EC/bootstrap/campaign.py`, `EC/bootstrap/spawn.py`, `Epoptis/dependency_reporting/probes.py`). `loader.py` reads only through its one read function `_read_env` (the only direct ENV access in the file), called directly with a literal, a module string constant or the unrebound key of the loop over `SOURCE_OVERRIDES`; its reads must equal its registry rows plus the `SOURCE_OVERRIDES` names, and the reads its location resolvers (`resolve_bundle_root`, `resolve_instance_dir`) reach must equal its registry rows of reason `SOURCE_OVERRIDE`. `tests/test_env_architecture.py::test_every_direct_production_env_read_is_registered` refuses an unregistered read, an orphaned row, any other access form or unresolved call in the loader and a location read set that differs from those rows; its Family `config.direct_env_registration` selects it on every `.py` change.
- **`paths.machine_config_dir` is unset, set or refused — never silently unset.** Absent = unset. Set = a fully qualified path (drive with root, or UNC) whose leaf is `machine-config` (ASCII case-insensitive; a non-ASCII look-alike is another leaf). Anything else (`null`, non-string, `""`, whitespace, relative, `D:x`, `\x`, another leaf) raises `CONFIG_SOURCE_ERROR[runtime.local.json] at paths.machine_config_dir: <reason>`; in `runtime.json` the key itself is refused. Rule: `models.machine_config_dir_refusal` (also the `RuntimePaths` validator); vectors: `tests/test_loader.py::MACHINE_CONFIG_DIR_VECTORS`.
- **Router and Caddy bind loopback only** — `services.router.host` and `services.caddy.host` must be exactly `127.0.0.1` (the Router control surface is unauthenticated); anything else, from file or ENV, is a `ConfigValidationError`. Access, M2 and WorkerBee hosts are not restricted.
- **Retired facts** — `spark.host`, `spark.agent_port`, `spark.timeout_ms` and `OS_ORGANISM_SPARK_HOST` are rejected/absent, never reinterpreted. `test_connectivity.py` guards the production surface only.
- **A duplicate YAML key is refused, not resolved** — `yaml.safe_load` drops the first occurrence silently; governance data uses `strict_safe_load`.

---

## Invariants

- `load_config()` MUST NOT replace an invalid required value with a default.
- A child MUST refuse a config whose fingerprint differs from `OS_ORGANISM_CONFIG_FINGERPRINT`.
- Router and Caddy hosts MUST be `127.0.0.1`.
- `OS_ORGANISM_UI_ROOT`, `OS_ORGANISM_INSTANCE_DIR` and a set `paths.machine_config_dir` MUST be absolute.
- A config value, ENV variable or instance dir MUST NOT grant production authority.
- Every direct production ENV read MUST have a `DIRECT_ENV_REGISTRY` row.

---

## Test/Smoke

```powershell
cd <LaneRoot>
.\.venv\Scripts\python.exe -m pytest os_organism\config\tests -v
```

| Test file (`os_organism/config/tests/`) | Covers |
|---|---|
| `test_loader.py` | source precedence, paths, redaction, `machine_config_dir` vectors |
| `test_contract.py` | hydration, failure, fingerprint contract |
| `test_connectivity.py` | neutral projection, retired-fact guards |
| `test_spark_defaulted.py` | defaulted-endpoint warning |
| `test_env_architecture.py` | direct-ENV architecture guard |
| `test_yaml_strict.py` | duplicate-key refusal, merge keys, stream forms |

Family evidence (DevInfra catalog): the whole folder is the oracle of `config.runtime_configuration_contract`; `test_loader.py::TestLoadConfig` and `::TestServiceEnvOverrides` of `cross.runtime_config_surface`; `test_env_architecture.py::test_every_direct_production_env_read_is_registered` of `config.direct_env_registration`. Tests marked `tier_b` run only in the T3 full run; T1/T2 plans deselect them.
