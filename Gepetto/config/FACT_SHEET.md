# ---
# Header_Standard: "V1.4"
# Title: "Config Layer — Fact Sheet"
# DocType: "Spec"
# System: "Gepetto"
# Component: "Gepetto.Config"
# FilePath: "Gepetto/config/FACT_SHEET.md"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "Config Layer — runtime.json + local overrides + ENV merge. Shared library, no service."
# Version: "1.0.0"
# DocID: "a1b2c3d4e5f6789001config0sheet001"
# Visibility: "Visible"
# ---

# Config Layer — Fact Sheet

**Component:** Gepetto.Config
**Fact Sheet Version:** v1.4.0
**Describes Code Version:** `c5764141`
**Last Updated:** 2026-09-19
**Maintainer:** Mirko Kubin
**Status:** Stable

---

## Interface

**Shared library — no HTTP service.** `load_config()` assembles canonical
sources, hydrates domain-scoped Pydantic projections, and returns immutable
`RuntimeConfig`. Raw merged dictionaries are internal to hydration.

```python
from Gepetto.config.loader import load_config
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
from Gepetto.config.yaml_strict import strict_safe_load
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

1. `runtime.json` — committed defaults (safe for all machines)
2. `runtime.local.json` — gitignored, machine-specific overrides
3. `GEPETTO_*` ENV variables — highest priority, set by the bootstrap campaign

Parse/object/path-assembly failures are `ConfigSourceError`; typed domain
failures are `ConfigValidationError`; a child whose deterministic normalized
fingerprint differs from `GEPETTO_CONFIG_FINGERPRINT` raises
`ConfigSnapshotMismatchError`. Invalid required values are never substituted
with defaults. Unknown top-level or domain fields are rejected as named,
sanitized `ConfigValidationError` failures rather than silently ignored.

### runtime.json Keys

| Key | Purpose | Default |
|-----|---------|---------|
| `paths.logs_dir` | Log directory | `var/log` |
| `paths.data_dir` | **Productive state root** — the one directory every live-state path derives from (see *State root* below) | `var/data` |
| `paths.caddy_bin` | Caddy executable | `EC/caddy/caddy.exe` |
| `paths.caddyfile` | Caddyfile path | `EC/caddy/Caddyfile` |
| `paths.ui_root` | UI files directory | `EC/ui` |
| `services.access.{host,port}` | S1 endpoint | `127.0.0.1:8100` |
| `services.router.{host,port}` | S2 endpoint | `127.0.0.1:8000` |
| `services.m2.{host,port}` | M² endpoint | `127.0.0.1:8200` |
| `services.workerbee.{host,port}` | S5 endpoint | `127.0.0.1:8300` |
| `services.caddy.{host,port}` | Caddy endpoint | `127.0.0.1:8080` |
| `spark.endpoint` | Transitional current supplier for the neutral runtime target | `http://127.0.0.1:8000` (safe default; provision via runtime.local.json / `GEPETTO_SPARK_ENDPOINT`) |
| `spark.health_defaults` | Runtime health backoff schedule + timeout | 900s timeout |
| `ollama.endpoint` | Ollama URL | `http://127.0.0.1:11434` |
| `ollama.health_url` | Ollama health probe | `http://127.0.0.1:11434/api/tags` |
| `ui.open_browser` | Auto-open browser on start | `true` |

### ENV Overrides

| ENV Variable | Overrides | Cast | Notes |
|---|---|------|-------|
| `GEPETTO_ACCESS_HOST` | `services.access.host` | str | |
| `GEPETTO_ACCESS_PORT` | `services.access.port` | int | |
| `GEPETTO_ROUTER_HOST` | `services.router.host` | str | |
| `GEPETTO_ROUTER_PORT` | `services.router.port` | int | |
| `GEPETTO_CADDY_HOST` | `services.caddy.host` | str | |
| `GEPETTO_CADDY_PORT` | `services.caddy.port` | int | |
| `GEPETTO_M2_HOST` | `services.m2.host` | str | |
| `GEPETTO_M2_PORT` | `services.m2.port` | int | |
| `GEPETTO_WORKERBEE_HOST` | `services.workerbee.host` | str | |
| `GEPETTO_WORKERBEE_PORT` | `services.workerbee.port` | int | |
| `GEPETTO_SPARK_ENDPOINT` | `spark.endpoint` | str | |
| `GEPETTO_UI_ROOT` | `paths.ui_root` | str | **Must be absolute** (`SourceOverride.absolute_only`) |
| `GEPETTO_ROOT` | BundleRoot resolution | path | Bypass marker-file walk; must point at a dir containing `config/runtime.json` — this is the **BundleRoot** (`<repo>\Gepetto`), **not** the repository root. Pointing it at the repo root makes `load_config()` raise. |

---

## State root — what `paths.data_dir` decides

`paths.data_dir` is not one directory among five. Since BL-050 AP-3 it is the
**productive state root**: the single value `Gepetto/persistence/state_root.py`
derives every live-state location from, replacing two independent
`__file__`-relative derivations that pinned live operator state inside the
source tree.

| Derived by | Path |
|---|---|
| `resolve_state_root()` | `paths.data_dir`, absolute (lazy, memoized per process) |
| `registry_db_path()` | `<root>/registry/registry.db` |
| `registry_backups_dir()` | `<root>/registry/backups` |
| `registry_snapshots_dir()` | `<root>/registry/snapshots` |
| `deployment_binding_path()` | `<root>/deployment_targets.yaml` |

Config is read on **first use, never at import**: `store.py` and
`db_registry.py` import `state_root` at module scope, so the import must stay
free of config machinery. `reset_state_root_cache()` is the test seam; nothing
in production calls it, because the state root does not move while a process
runs. Resolution failure is not defaultable — the only fallback would be the
code-relative location the module exists to remove.

### `is_external_state_root()` — the fail-closed gate

`is_external_state_root(*, bundle_root=None) -> bool` answers **True iff the
resolved root lies outside every worktree of this repository**. It is what
remote-mutating operations gate on: `EC/profiles` refuses to deploy to a real
device from a root inside a checkout (leg class `ROOT_NOT_EXTERNAL`, degrading
to exit 2), because there an operator's `git clean` or branch switch is a
data-loss event and a dev lane's test rows would reach production hardware.

The predicate is deliberately conservative — **every uncertainty answers
`False`** (not external, therefore refuse):

- repository identity is compared by `git rev-parse --git-common-dir`, not by
  toplevel, so a *linked worktree of this same repo* is correctly judged
  internal;
- a root that does not exist yet is judged by its nearest existing ancestor —
  the directory a first write would create it under is the honest subject of
  the question, and answering `True` for an absent path would let the gate open
  on a typo;
- a root outside version control entirely is the productive case → `True`.

| `paths.data_dir` | Resolves to | `is_external_state_root()` | Remote mutation |
|---|---|---|---|
| unset (runtime.json default `var/data`) | `<BundleRoot>/var/data`, inside the checkout | `False` | refused (`--allow-dev-root` overrides, explicitly) |
| relative, e.g. `var/data-alt` | under BundleRoot, still inside the checkout | `False` | refused |
| absolute inside another worktree of this repo | that worktree | `False` | refused |
| **absolute outside every worktree**, e.g. `D:/Gepetto_State` | as given | **`True`** | permitted |

Set it in `runtime.local.json` (gitignored) — never in `runtime.json`, which is
committed and shared by every machine. `runtime.local.template.json` carries the
key **disabled** as `paths._data_dir`: the merge skips `_`-prefixed keys at
every level, so `setup.ps1`'s copy-if-absent cannot silently hand a fresh
install a productive root; an operator enables it by dropping the underscore.

Fresh-host provisioning sequence (create the root, restore the baseline, place
the binding, generate, deploy): `Gepetto/EC/registry/FACT_SHEET.md`.

---

## Key Concepts

- **BundleRoot:** Auto-detected by walking up from `__file__` looking for `config/runtime.json` marker. Overridable via `GEPETTO_ROOT`.
- **Path normalization:** Keys under `paths.*` are resolved to OS-native absolute paths relative to BundleRoot (when `normalize_paths=True`, default).
- **Secret redaction:** `print_resolved_config()` redacts values whose key matches `secret`, `token`, `password`, `key`, or `credential`.
- **No machine-specific IPs in Git:** `runtime.local.json` is gitignored; safe default = `127.0.0.1`.

---

## Dependencies

**Requires:** Python stdlib + existing `pydantic` runtime dependency.
**Used By:**
- `Gepetto/EC/bootstrap/` (L3 ENV export to child services)
- `Gepetto/smoke_test.ps1` (ENV export for smoke runs)
- `Gepetto/EC/router/config/runtimes_loader.py` (Spark endpoint resolution)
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

- **`runtime.local.json` gitignored** — must be created per machine from `runtime.local.template.json`.
- **`paths.data_dir` is a gate, not just a location** — leaving it unset keeps live state inside the checkout, which makes `is_external_state_root()` `False` and every profile reconcile refuse the device. A productive host must point it at an absolute path outside every worktree.
- **Safe default `127.0.0.1`** — without Spark connectivity, services run in degraded mode.
- **ENV wins** — the bootstrap campaign exports ENV from config; ENV overrides everything.
- **`GEPETTO_UI_ROOT` must be absolute** — relative path raises `ValueError` at load time.
- **Neutral projection** — admitted consumers use `RuntimeTargetConfig.project()` with semantic target, capability, and `mainhost` network context. Agent uses the supplier endpoint directly; Ollama and Registry Heavy retain their authoritative scheme/port/path while only the routable address is projected.
- **Retired facts** — `spark.host`, `spark.agent_port`, `spark.timeout_ms`, and `GEPETTO_SPARK_HOST` are rejected/absent rather than reinterpreted or defaulted. `test_connectivity.py` guards both the production surface and tracked test artifacts (fixtures/mocks/examples), which is the reintroduction path a production-only scan misses.
- **No `{}` domains** — an absent top-level domain is a named failure. Path normalization does not default `paths` to an empty section.
- **A duplicate YAML key is refused, not resolved** — `strict_safe_load` is the reader for governance data precisely because `yaml.safe_load` drops the first of two occurrences without a word, and nothing downstream can then tell a value that was overridden from one that was never declared. It carries no error policy of its own, so each caller's existing `YAMLError` handling decides the consequence.

---

## Directory Structure

```
Gepetto/config/
├── loader.py                     # Config loader (merge, BundleRoot, ENV)
├── models.py                     # domain-scoped typed projections
├── errors.py                     # named source/validation/snapshot failures
├── env_registry.py               # governed source and direct-ENV registry
├── yaml_strict.py                # StrictSafeLoader / strict_safe_load — duplicate keys are an error
├── runtime.json                  # Committed defaults
├── runtime.local.json            # Machine-specific (gitignored)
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
cd D:\Gepetto_Os
uv run --locked python -m pytest Gepetto\config\tests -v
```
