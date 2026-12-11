# Config Layer — Fact Sheet

**Component:** os_organism.config
**Fact Sheet Version:** v1.7.0
**Status:** Stable

---

## Interface

**Shared library — no HTTP service.** `load_config()` assembles canonical
sources, hydrates domain-scoped Pydantic projections, and returns immutable
`RuntimeConfig`. Raw merged dictionaries are internal to hydration.

```python
from os_organism.config.loader import load_config
cfg = load_config()
agent_endpoint = cfg.runtime_target.agent.endpoint
port = cfg.services.router.port
```

### `yaml_strict` — strict YAML loading for governance data

A second, independent entry point of this layer. `strict_safe_load(stream)` is
`yaml.safe_load` with one difference: a mapping that declares the same key
twice is an error instead of a silent last-wins resolution. It accepts the same
stream forms — a `str` and an open text file both work — and returns the same
value for every document the two agree on.

```python
from os_organism.config.yaml_strict import strict_safe_load
policy = strict_safe_load(path.read_text(encoding="utf-8"))
```

The failure is a plain `yaml.constructor.ConstructorError`, an ordinary member
of the `yaml.YAMLError` family. The module defines no duplicate-specific error
type and no error policy: the parser decides whether the file is valid, the
owning domain decides what an invalid file means. A caller that already
translates `YAMLError` keeps its own translation; a caller that lets malformed
YAML fail hard keeps failing hard. Neither needs a new `except`.

Merge keys are not duplicates — `<<: *anchor` beside an explicit key of the
same name is valid YAML in which the explicit key wins, and it loads without
complaint. Only two *explicit* occurrences of one key are refused.
`StrictSafeLoader` is exported for a caller that needs the loader class rather
than the function.

---

## Config Merge Order

```
runtime.json (defaults) → runtime.local.json (overrides) → ENV (highest priority)
```

1. `runtime.json` — committed defaults (safe for all machines), always `<BundleRoot>/config/runtime.json`
2. `runtime.local.json` — gitignored, machine-specific overrides, read from the **instance dir**: `OS_ORGANISM_INSTANCE_DIR` when set (absolute only), else `<BundleRoot>/config/` (dev lane). Both reads — the merge and the Spark-endpoint provisioning check — use `resolve_instance_dir()`, and the instance dir path is part of the config fingerprint.
3. `OS_ORGANISM_*` ENV variables (`config/env_registry.py`) — highest priority, set by the bootstrap campaign

**Instance dir.** A release root is sealed and carries no machine state, so the machine-local files live beside it: the production forwarder `<ProdRoot>\os.cmd` sets `OS_ORGANISM_INSTANCE_DIR=<ProdRoot>\instance` and also `GEPETTO_INSTANCE_DIR` (`<ProdRoot>\gepetto.cmd`, the way back to a release without `bin\os.cmd`, sets only `GEPETTO_INSTANCE_DIR`, which such a release reads); the value is derived from the forwarder's own location, where `runtime.local.json`, `client_topology.local.json` and `mcp_http.local.json` live (`MK/governance/topology_local.resolve_topology_path()` follows the same override; without it the topology stays beside MK governance; `mcp_http.local.json` is read only by the EC file service's MCP HTTP origin through `resolve_instance_dir()`, never merged by the loader). The variable places configuration only — it never grants production authority (that is the release manifest's, `persistence.state_root.is_production_root()`).

Parse/object/path-assembly failures are `ConfigSourceError`; typed domain
failures are `ConfigValidationError`; a child whose deterministic normalized
fingerprint differs from `OS_ORGANISM_CONFIG_FINGERPRINT` raises
`ConfigSnapshotMismatchError`. Invalid required values are never substituted
with defaults. Unknown top-level or domain fields are rejected as named,
sanitized `ConfigValidationError` failures rather than silently ignored.

### runtime.json Keys

| Key | Purpose | Default |
|-----|---------|---------|
| `paths.logs_dir` | Log directory (bootstrap transition logs, campaign record, panes, lock) | `var/log`; **`<data_dir>/log` when `runtime.local.json` sets `paths.data_dir` and not `paths.logs_dir`** |
| `paths.data_dir` | **Productive state root** — the one directory every live-state path derives from (see *State root* below) | `var/data` |
| `paths.caddy_bin` | Caddy executable | `EC/caddy/runtime/caddy.exe` |
| `paths.caddyfile` | Caddyfile path | `EC/caddy/Caddyfile` |
| `paths.ui_root` | UI files directory | `EC/ui` |
| `paths.machine_config_dir` | Optional (BL-203): the machine-local directory of the Epoptis Observer's machine file; MainHost passes `<dir>\observer.local.json` to the Observer's lane command (`_epoptis.machine_file`, `os_organism/EC/bootstrap/FACT_SHEET.md` §3). **Instance `runtime.local.json` only** — refused in `runtime.json`, no ENV mapping, never normalized against BundleRoot | absent = unset: the lane command has no default machine file (F203-02), so MainHost's Observer start check refuses (the optional Observer is skipped) and the release fence refuses every cut-over |
| `services.access.{host,port}` | S1 endpoint | `127.0.0.1:8100` |
| `services.router.{host,port}` | S2 endpoint | `127.0.0.1:8000` |
| `services.m2.{host,port}` | M² endpoint | `127.0.0.1:8200` |
| `services.workerbee.{host,port}` | S5 endpoint | `127.0.0.1:8300` |
| `services.caddy.{host,port}` | Caddy endpoint | `127.0.0.1:8080` |
| `spark.endpoint` | Transitional current supplier for the neutral runtime target | `http://127.0.0.1:8000` (safe default; provision via runtime.local.json / `OS_ORGANISM_SPARK_ENDPOINT`) |
| `spark.health_defaults` | Runtime health backoff schedule + timeout | 900s timeout |
| `ollama.endpoint` | Ollama URL | `http://127.0.0.1:11434` |
| `ollama.health_url` | Ollama health probe | `http://127.0.0.1:11434/api/tags` |
| `ui.open_browser` | Auto-open browser on start | `true` |

**The 8xxx service ports are the production defaults.** Production runs on them:
`<ProdRoot>\instance\runtime.local.json` sets `paths.data_dir = <StateRoot>` and repeats
access 8100 / router 8000 / caddy 8080; M2 8200 and WorkerBee 8300 come from these defaults. A dev lane
therefore **must** override all five in `<LaneRoot>\os_organism\config\runtime.local.json` — a service it
omits falls back to its production port:

| Instance | access | router | m2 | workerbee | caddy |
|---|---|---|---|---|---|
| production | 8100 | 8000 | 8200 | 8300 | 8080 |
| Lane 1 | 18100 | 18000 | 18200 | 18300 | 18080 |
| Lane 2 | 28100 | 28000 | 28200 | 28300 | 28080 |

A dev lane leaves `data_dir` unset (its stores stay in `<LaneRoot>\os_organism\var\data`); a lane left on
the defaults collides with production's listeners. Separate ports are not isolation — they do not keep
lane code away from the productive instance or the shared model host. The `var/data` default of `paths.data_dir` is
a dev lane's own state root; production's is `<StateRoot>`, marked productive by
`gepetto-productive-state-root.json`.

### ENV Overrides

| ENV Variable | Overrides | Cast | Notes |
|---|---|------|-------|
| `OS_ORGANISM_ACCESS_HOST` | `services.access.host` | str | |
| `OS_ORGANISM_ACCESS_PORT` | `services.access.port` | int | |
| `OS_ORGANISM_ROUTER_HOST` | `services.router.host` | str | |
| `OS_ORGANISM_ROUTER_PORT` | `services.router.port` | int | |
| `OS_ORGANISM_CADDY_HOST` | `services.caddy.host` | str | |
| `OS_ORGANISM_CADDY_PORT` | `services.caddy.port` | int | |
| `OS_ORGANISM_M2_HOST` | `services.m2.host` | str | |
| `OS_ORGANISM_M2_PORT` | `services.m2.port` | int | |
| `OS_ORGANISM_WORKERBEE_HOST` | `services.workerbee.host` | str | |
| `OS_ORGANISM_WORKERBEE_PORT` | `services.workerbee.port` | int | |
| `OS_ORGANISM_SPARK_ENDPOINT` | `spark.endpoint` | str | |
| `OS_ORGANISM_UI_ROOT` | `paths.ui_root` | str | **Must be absolute** (`SourceOverride.absolute_only`) |
| `OS_ORGANISM_ROOT` | BundleRoot resolution | path | Bypass marker-file walk; must point at a dir containing `config/runtime.json` — this is the **BundleRoot** (`<repo>\os_organism`), **not** the repository root. Pointing it at the repo root makes `load_config()` raise. Selects config only; never production identity. |
| `OS_ORGANISM_INSTANCE_DIR` | instance dir of `runtime.local.json` / `client_topology.local.json` / `mcp_http.local.json` | path | **Must be absolute.** Set by the production forwarder; unset on dev lanes. Configuration placement only. |

---

## State root — what `paths.data_dir` decides

`paths.data_dir` is not one directory among five. It is the **productive state
root**: the single value `os_organism/persistence/state_root.py` derives every
live-state location from, so no live operator state is derived from the code's
own (`__file__`-relative) location inside the source tree.

| Derived by | Path |
|---|---|
| `resolve_state_root()` | `paths.data_dir`, absolute (lazy, memoized per process) |
| `store_dir(role)` | `<root>/<role>` for `registry`, `governance`, `access`, `assessment`, `log`, `epoptis`, `dist`, `deploy-locks` (closed set; anything else raises) |
| `DEFAULT_DB_REGISTRY[name].db_path` | `<root>/<role>/<role>.db` for `governance`, `access`, `assessment`; `registry_db_path()` for `registry` |
| `logs_dir()` / `epoptis_dir()` / `dist_dir()` | `<root>/log`, `<root>/epoptis`, `<root>/dist` |
| `registry_db_path()` | `<root>/registry/registry.db` |
| `registry_backups_dir()` | `<root>/registry/backups` |
| `registry_snapshots_dir()` | `<root>/registry/snapshots` |
| `deployment_binding_path()` | `<root>/deployment_targets.yaml` |

Productive: `<StateRoot>\<role>`. Dev lane (`data_dir` unset): `<BundleRoot>/var/data/<role>` — the same sub-layout, created by `setup.ps1`.

Config is read on **first use, never at import**: `store.py` and
`db_registry.py` import `state_root` at module scope, so the import must stay
free of config machinery. `reset_state_root_cache()` is the test seam; nothing
in production calls it, because the state root does not move while a process
runs. Resolution failure is not defaultable — the only fallback would be the
code-relative location the module exists to remove.

### The production gate is the release root, not the state root

Where the state lives does not decide whether a host may mutate a device.
That answer is `persistence.state_root.is_production_root()`: a valid,
non-rehearsal `release.json` beside the **executing code**, no `.git` entry at
or above that root, that root the release its ProdRoot's `current` junction
names (`<root>\..\..\current` resolves to it), and the resolved state root
(`paths.data_dir`) outside it. Filesystem only — no git subprocess, no
environment variable, no config key takes part (config only supplies the state
root); every uncertainty answers "not production". Remote-mutating operations
refuse otherwise with `NOT_PRODUCTION_ROOT`; the exit code is the entry's own
(`EC/profiles` reconcile: DEGRADED, exit 2; `EC/device_agents`
`deploy`/`deploy-profiles`/`bootstrap`: precondition, exit 3; persistence CLI
on a marked root: exit 1). Nothing bypasses it (`--allow-dev-root` is accepted
and has **no effect**). Where the check sits differs by entry:

- **Public device-mutating entries** — `EC/profiles` `reconcile` (CLI),
  `reconcile_client_bundle` (the Router's profile route) and the Registry
  write hook, `EC/device_agents` `deploy`/`deploy-profiles`/`bootstrap` — ask
  it **first**, before any binding or Registry read.
- **The internal backstop** for a caller that enters `EC/profiles`
  `reconcile_all()` directly is not first: `reconcile_all()` reads the client
  universe (`store.list_instances()`), and each client leg reads its rows and
  generates its release into a temporary directory before the per-client check
  refuses `NOT_PRODUCTION_ROOT` — ahead of any deploy call, so there is no
  remote mutation. (Its separate Registry-authority gate,
  `NOT_STATE_ROOT_REGISTRY`, refuses after the universe read and before any
  generation; `EC/profiles` FACT_SHEET.)

| Running from | `paths.data_dir` | `is_production_root()` | Remote mutation |
|---|---|---|---|
| a dev checkout or worktree (any `.git` at or above) | anything | `False` | refused (no override) |
| a rehearsal release (`"rehearsal": true`) | anything | `False` | refused |
| a sealed release `<ProdRoot>\releases\<tag>` | inside the release | `False` | refused |
| a sealed release `current` does not name (materialized, switched away from) | anything | `False` | refused |
| **the sealed release `current` names** | **absolute outside it**, e.g. `<StateRoot>` | **`True`** | permitted |

Set it in `runtime.local.json` (gitignored; productive: `<ProdRoot>\instance\runtime.local.json`) — never in `runtime.json`, which is
committed and shared by every machine. `runtime.local.template.json` carries the
key **disabled** as `paths._data_dir`: the merge skips `_`-prefixed keys at
every level, so `setup.ps1`'s copy-if-absent cannot silently hand a fresh
install a productive root; an operator enables it by dropping the underscore.

Fresh-host provisioning sequence (create the root, restore the baseline, place
the binding, generate, deploy): `os_organism/EC/registry/FACT_SHEET.md`.

---

## Key Concepts

- **BundleRoot:** Auto-detected by walking up from `__file__` looking for `config/runtime.json` marker. Overridable via `OS_ORGANISM_ROOT`.
- **Path normalization:** Keys under `paths.*` are resolved to OS-native absolute paths relative to BundleRoot (when `normalize_paths=True`, default) — except `paths.machine_config_dir`, which is checked raw at assembly and never resolved against BundleRoot.
- **Secret redaction:** `print_resolved_config()` redacts values whose key matches `secret`, `token`, `password`, `key`, or `credential`.
- **No machine-specific IPs in Git:** `runtime.local.json` is gitignored; safe default = `127.0.0.1`.

---

## Dependencies

**Requires:** Python stdlib + existing `pydantic` runtime dependency.
**Used By:**
- `os_organism/EC/bootstrap/` (L3 ENV export to child services)
- `os_organism/smoke_test.ps1` (reads the resolved config as JSON via `load_config().as_context()`)
- `os_organism/EC/router/config/runtimes_loader.py` (Spark endpoint resolution)
- `yaml_strict.strict_safe_load` is the governance-data YAML reader for five
  domains: `EC/device_agents/deploy` (deployment binding, target-type
  manifests), `EC/registry/manifest_ingest` (launch manifest + addendum),
  `EC/router/config/loader` (`router.yaml`), `M2/service` (MK worker policy and
  worker instructions), and `persistence` (resilience policy, classification
  manifest). `Epoptis/dependency_reporting` enforces the same rule through a
  deliberate local copy rather than an import, because that package holds no
  cross-domain edges at all.

S1 Access, M², S5 Worker, and Router independently hydrate this typed contract.
Bootstrap exports Caddy/process transport values plus the static fingerprint;
independent child hydration must agree with that fingerprint before use.

---

## Gotchas

- **`runtime.local.json` gitignored** — must be created per machine from `runtime.local.template.json` (productive: in `<ProdRoot>\instance\`, never inside a release).
- **`paths.data_dir` places state; it does not grant production** — a productive host points it at an absolute path outside the release root (`<StateRoot>`), but the device gate is the release manifest beside the code **and** `<release>\..\..\current` resolving to that same release (`is_production_root()` — a materialized but inactive release is not production). A dev lane with an external `data_dir` is still not production. Pointed at a marked productive state root (instance config or `GEPETTO_INSTANCE_DIR`), non-production code is refused by the Registry store and the persistence CLI (`NOT_PRODUCTION_ROOT`) and by the Assessment CLI's source-origin check; the governance and access adapters carry no such guard yet (open: BL-170) — never run dev code with the production instance dir.
- **`logs_dir` follows `data_dir`** — an instance that sets `data_dir` and not `logs_dir` logs to `<data_dir>/log`. When config itself cannot load, the bootstrap writes its crash log and lock under `%LOCALAPPDATA%\Gepetto\log` (never into the checkout or a sealed release).
- **Safe default `127.0.0.1`** — without Spark connectivity, services run in degraded mode.
- **ENV wins** — the bootstrap campaign exports ENV from config; ENV overrides everything.
- **Every direct ENV read in production code is registered** — `os.getenv`, `os.environ.get`, `os.environ[...]` and a bare `os.environ` outside `loader.py` each need a `(file, key)` row in `env_registry.DIRECT_ENV_REGISTRY` with its reason. A whole-environment copy is key `"*"`: `EC/bootstrap/spawn.py` (the child service environment) and `Epoptis/dependency_reporting/probes.py` (the observed-environment child envelope, the parent environment minus the removed Python/uv variables), both `PROCESS_BOUNDARY`. `test_env_architecture.py::test_every_direct_production_env_read_is_registered` refuses an unregistered read. Its Family `config.direct_env_registration` (E3 catalog) selects it on every `.py` change, not only on changes under `os_organism/config/`.
- **`OS_ORGANISM_UI_ROOT` and `OS_ORGANISM_INSTANCE_DIR` must be absolute** — a relative value raises `ConfigSourceError` ("override must be an absolute path") at load time.
- **`paths.machine_config_dir` is unset, set or refused — never silently unset** — absent key = unset. Set = a fully qualified path (drive with root, or UNC share) whose leaf directory is `machine-config` (case-insensitive in ASCII only, as the release reader compares it: a non-ASCII look-alike such as the `ﬁ` ligature is another leaf). Anything else — `null`, a non-string, `""`, whitespace-only, relative, drive-relative (`D:x`), root-relative (`\x`), another leaf — raises `CONFIG_SOURCE_ERROR[runtime.local.json] at paths.machine_config_dir: <reason>`; in `runtime.json` the key itself is `CONFIG_SOURCE_ERROR[runtime.json] at paths.machine_config_dir`. The rule is `models.machine_config_dir_refusal`, also the `RuntimePaths` validator for mappings no loader assembled. The shared vector list is `tests/test_loader.py::MACHINE_CONFIG_DIR_VECTORS`.
- **Router and Caddy bind loopback only** — `services.router.host` and `services.caddy.host` must be exactly `127.0.0.1` (the Router control surface is unauthenticated); any other value, from `runtime.local.json` or `OS_ORGANISM_ROUTER_HOST`/`OS_ORGANISM_CADDY_HOST`, is a `ConfigValidationError`. Access, M2 and WorkerBee hosts are not restricted by config.
- **Neutral projection** — admitted consumers use `RuntimeTargetConfig.project()` with semantic target, capability, and `mainhost` network context. Agent uses the supplier endpoint directly; Ollama and Registry Heavy retain their authoritative scheme/port/path while only the routable address is projected.
- **Retired facts** — `spark.host`, `spark.agent_port`, `spark.timeout_ms`, and `OS_ORGANISM_SPARK_HOST` are rejected/absent rather than reinterpreted or defaulted. `test_connectivity.py` guards the production surface only; it no longer scans test files.
- **No `{}` domains** — an absent top-level domain is a named failure. Path normalization does not default `paths` to an empty section.
- **A duplicate YAML key is refused, not resolved** — `strict_safe_load` is the reader for governance data precisely because `yaml.safe_load` drops the first of two occurrences without a word, and nothing downstream can then tell a value that was overridden from one that was never declared. It carries no error policy of its own, so each caller's existing `YAMLError` handling decides the consequence.

---

## Directory Structure

```
os_organism/config/
├── loader.py                     # Config loader (merge, BundleRoot, ENV)
├── models.py                     # domain-scoped typed projections
├── errors.py                     # named source/validation/snapshot failures
├── env_registry.py               # governed source and direct-ENV registry
├── yaml_strict.py                # StrictSafeLoader / strict_safe_load — duplicate keys are an error
├── runtime.json                  # Committed defaults
├── runtime.local.json            # Machine-specific (gitignored)
├── mcp_http.local.json           # MCP HTTP origin endpoint (gitignored; EC file service, not the loader)
├── runtime.local.template.json   # Template for new installs
└── tests/
    ├── test_loader.py            # source precedence/path/redaction
    ├── test_contract.py          # hydration/failure/fingerprint contract
    ├── test_connectivity.py      # neutral projection + retired-fact guards
    ├── test_spark_defaulted.py   # provenance-based defaulted-endpoint warning
    ├── test_env_architecture.py  # direct-ENV architecture guard
    └── test_yaml_strict.py       # duplicate-key refusal, merge-key acceptance, stream forms
```

---

## Test

```powershell
cd <LaneRoot>
.\.venv\Scripts\python.exe -m pytest os_organism\config\tests -v
```

The tests are Family evidence in the DevInfra catalog: the whole folder is the
oracle of `config.runtime_configuration_contract`; `test_loader.py::TestLoadConfig`
and `::TestServiceEnvOverrides` are oracles of `cross.runtime_config_surface`;
`test_env_architecture.py::test_every_direct_production_env_read_is_registered`
is the oracle of `config.direct_env_registration`.

Tests marked `tier_b` (shape or format only, no consequential fault) run only in the T3
full run; T1/T2 plans deselect them.
