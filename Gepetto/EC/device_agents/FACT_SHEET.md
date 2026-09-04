# --- V1.4 ---
# DocType: Documentation
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/FACT_SHEET.md"
# Title: "Device Agent — Fact Sheet & Deploy Guide"
# Version: "1.0.7"
# Status: "Production (live on spark-509a)"
# Summary: >
#   Authoritative component doc for the device agent: structure, API, deploy
#   channel (build/deploy/bootstrap), versioning, lock procedure, invariants.
# DocID: "da-factsheet-001"
# --- End Header ---

# Device Agent — Fact Sheet

**What:** Identity-neutral FastAPI agent living on internal device-clients (TA §3a). Serves LLM-runtime lifecycle (profile exec, container inspect, Ollama service toggle) to S2 over HTTP. One codebase for all devices; per-device identity is provisioned data, never code. Origin: BL-029 (2026-07-11) folded the former `gepetto-spark` repo into this tree (archive: GitHub `gepetto-spark` archived, freeze tag `bl-029-fold-in-source` @ `7d3e366`).

## Structure (three-level model)
| Level | Path | Content |
|---|---|---|
| 1 Code | `app/` | platform-neutral core; `app/platform/linux/` = seam (service_manager: systemctl; container_inspector: docker CLI; injectable runners). Seam lives UNDER `app/` — deployed launch `uvicorn app.main:app` makes every agent-root sibling a top-level package (F3: sibling `platform/` shadowed stdlib). Guards: bundle-root-purity + launch-sim tests. |
| 2 Target type | `targets/dgx_spark/` | product-class artifacts: `manifest.yaml` (platform/arch/port/layout/prereqs — NO hosts/users), `specs/` (6), `scripts/` (6 start + 2 family stops). Spec→script link = spec's `exec_template.script_name` (authoritative, NOT name-derived). |
| 3 Identity | `deployment_targets.local.yaml` (gitignored, at THIS package root) | deploy-time inputs per machine. Template: `deploy/deployment_targets.local.yaml.template`. Runtime identity truth = `identity.json` on device (bootstrap-written, `/info`-reported, **never authz input** — D-8). |

`deploy/` = CLI (build/deploy/bootstrap, ops, binding, unit template, `remote/activate.sh` + `remote/bundle_verify.py`). `tests/` in suite (win32 skip: `test_exec_script_success`, POSIX paths — runs for real on device).

## API
`/health` (liveness: status, version = `app.__version__`, specs_path, specs_count) · `/info` (inventory, 9 nullable fields from three sources: release-manifest code-adjacent, profile-manifest at parent of `GEPETTO_SCRIPTS_DIR`, identity at `GEPETTO_IDENTITY_FILE`) · `/resolve` (qualified launch contract below) · `/report-failure` (classification + Capability Store) · `/runtime/*` (script execution, container status, workload observation, Ollama lifecycle).

## Physical runtime observation contract (BL-143)
`GET /runtime/workload/{name}/observation` → `RuntimeObservation`: the device-neutral, typed observation a reconciler is allowed to act on. Always HTTP 200 — an inability to observe is reported *inside* the contract, never as a transport error.

| Field | Meaning |
|---|---|
| `workload_name` | name the observation was requested for |
| `presence` | `ALIVE` \| `ABSENT` \| `INDETERMINATE` |
| `instance_id` | opaque incarnation identity, present **iff** `ALIVE`; exact-comparison only, differs after a recreate |
| `readiness` | `READY` \| `NOT_READY` \| `INDETERMINATE` — **independent axis, never derived from presence** |
| `physical_evidence` | `{facts: {str: str}, diagnostic: str?}`; `diagnostic` is always set when `INDETERMINATE` |
| `observed_at` | ISO-8601 UTC instant the probe returned |

Field names and enum values carry **no** runtime-technology vocabulary; the Docker adapter stops at `app/platform/linux/container_inspector.observe_container`, which probes `{{.State.Running}}|{{.Id}}` in one call (liveness and identity must come from the same observation). Docker outcome → presence:

| docker inspect outcome | presence | `instance_id` |
|---|---|---|
| exit 0, `true\|<id>` | `ALIVE` | full 64-hex `.Id` |
| exit 0, `true\|` (no id) | `INDETERMINATE` | — |
| exit 0, `false\|…` | `ABSENT` | — |
| exit 0, unreadable running token | `INDETERMINATE` | — |
| exit 0, field count ≠ 2 | `INDETERMINATE` | — |
| exit ≠ 0, "no such object/container" | `ABSENT` | — |
| exit ≠ 0, any other error (daemon down, denied) | `INDETERMINATE` | — |
| timeout / runner raised | `INDETERMINATE` | — |

Two invariants carry the contract: **absence is never inferred from failure** (only a successful inspect, or docker's own proof of non-existence, yields `ABSENT`), and **`ALIVE` without an incarnation identity is `INDETERMINATE`** — a name or a port survives a recreate and is therefore never an identity. The latter is enforced structurally in the model on both ends of the wire (demote, never raise). Readiness has no probe yet and is always `INDETERMINATE`.

`GET /runtime/container/{name}/running` (bool) remains for the existing S2 alive-guard and bootstrap callers and is **not** a legal reconciliation observer: it cannot express uncertainty and carries no identity.

## Qualified launch contract
Each of the six shipped Device Specs owns its model/runtime/image facts and a
`qualified` block containing fixed context, cache dtype or TRT batch size,
container, dtype, quantization, parser, and fixed runtime flags. Only
`defaults.kv_cache_budget` is operator-defaulted and only `kv_cache_budget` is
listed in `overridables`; every other override key returns
`UNSUPPORTED_OVERRIDE`. Its **value** is checked before any range comparison: a
non-number, a `bool`, or a non-finite number returns
`INVALID_NUMERIC_VALUE` on `kv_cache_budget` inside the normal response
envelope, never a transport error. Strings are refused rather than coerced, so
`"0.8"` is a malformed request and not a budget. A valid number then follows the
existing minimum/clamp/warning semantics unchanged.
Which launch fact sits at which argv position is read from
`exec_template.argv` by one projection in `app/core/spec_loader.py`
(`placeholder_key` / `argv_placeholder_positions`), shared by the resolver and by
failure reporting — so a post-mortem names the values the launch actually ran
with. Literals occupy an argv slot but name no fact, so positions are indexed,
never enumerated. No `argv_order` is stored in a Spec or on the wire.

`/resolve` returns the complete three-value argv contract; its execution block
contains ABI/order metadata plus script name and argv, with no environment
transport. Device Specs cannot declare `exec_template.env`. Start scripts are
execution adapters: all three argv values are required and omission terminates
before Docker. Retained model/image/container/port/flag spellings in adapters
are independent execution copies guarded for conformance against the Specs.
Tracked target count: six Registry Heavy profiles ↔ six Specs ↔ six start
adapters; tracked model/image/context facts conform. Script-local secret and
environment handling remains owned by the execution adapters.

## Env contract (bound by the systemd unit)
`GEPETTO_SPECS_DIR` → `<profiles_root>/current/specs` · `GEPETTO_SCRIPTS_DIR` → `<profiles_root>/current/scripts` · `GEPETTO_IDENTITY_FILE` → `<agent_root>/config/identity.json`. Loop: `GEPETTO_LOOP` (unit default `auto`; `EnvironmentFile=-<agent_root>/config/agent.env` override; ExecStart `--loop $GEPETTO_LOOP`); `UnsetEnvironment=PYTHONASYNCIODEBUG`. Dev default (env unset): repo-local `targets/dgx_spark/specs`.

## Versioning
Agent: SemVer `__version__` in `app/__init__.py` — **bump on any agent-code change**. Profile bundle: `YYYY.MM.DD.N` (build flag or default). `release_id = agent-<v>_profiles-<bv>`. `min_agent_version` (profile manifest) defaults to the paired agent version; compared PARSED (packaging on Windows, dotted-int tuples in the dependency-free on-device verifier).

## Deploy channel (Golden Path: master.md §3)
```powershell
cd D:\Gepetto_Os; $env:PYTHONPATH="D:\Gepetto_Os"
uv run --locked python -m Gepetto.EC.device_agents.deploy build --target-type dgx_spark [--output <path>] [--bundle-version YYYY.MM.DD.N]
uv run --locked python -m Gepetto.EC.device_agents.deploy deploy --target spark --bundle <path>
curl http://192.168.50.151:8000/info
```
- **Bundle output:** `--output` defaults to `Gepetto/var/dist/bundle-<release_id>.tar.gz`. `Gepetto/var/` is gitignored, so a build never dirties the worktree; `*.tar.gz` is ignored too for explicit outputs elsewhere.
- **Source provenance (AP-6):** every bundle records `source` in `release-manifest.json` — `branch`, full `commit`, `dirty`, `built_at` (UTC ISO). **Final deploys originate from verified `master`.** A build from a feature branch is a TEST deploy and is self-identifying through that block; a dirty worktree is allowed but sets `dirty=true` and prints a WARN. The field is additive-optional — bundles built before AP-6 carry no `source` and stay valid.
- **`~/.gepetto-deploy` is a machine-wide singleton** on the device: one deploy at a time, `SERIAL_GLOBAL`. Two lanes must not deploy concurrently — the staging directory is shared and would be overwritten mid-flight (registry entry lands in AP-9c).
- **Binding loader search path:** `deploy/binding.py` resolves `deployment_targets.local.yaml` at the **device_agents package root** (`parents[1]` of `deploy/`) — NOT inside `deploy/`, where only the template lives.
- `deploy` is non-interactive (ssh BatchMode); precondition on device: 3 NOPASSWD rules `systemctl stop|start|restart gepetto-device-agent` (set at bootstrap time via `sudoers.d/gepetto-device-agent`).
- `bootstrap --target <n> --bundle <b>`: one-time interactive provisioning (layout+chown, identity.json, unit install, first deploy). Port 8000 must be free first. **sudo over ssh needs `-t`.**
- On-target `activate.sh` (ships in every bundle, exit codes 0/10–15 in its header): flock, idempotent UNCHANGED short-circuit, hash+version validation (`bundle_verify.py`, stdlib-only), staged per-release venv via `uv python install --project` + `uv sync --locked --managed-python --no-build` (the interpreter comes from the staged bundle's own `.python-version`; activate.sh carries no version literal, BL-132 AP-4), `UV_BIN` passed via `--uv-bin`, `UV_PROJECT_ENVIRONMENT=venv`, device-scoped `UV_CACHE_DIR`), atomic dual current/previous flip, health gate (`HEALTH_TIMEOUT` env, default 60), dual rollback, first-deploy semantics, retention current+previous.
- Rollback = redeploy the previous bundle (bidirectional flip, proven live).

## Dependency lock (uv)
`pyproject.toml` (direct deps + `requires-python=">=3.14,<3.15"` + `[tool.uv] required-version=">=0.12.2"` — a minimum, never an exact pin, because winget keeps uv current on the machine and reproducibility comes from `uv.lock`, not from the uv binary version (D28), `package=false`) + `uv.lock` (universal — plain `uv lock`, carries linux-aarch64 cp314 wheels) + `.python-version=3.14.7` (exact pin). On-device install = `uv sync --locked --no-build` (BL-111). Regeneration: edit `pyproject.toml` → `uv lock` → validate via the agent tests → commit. Lesson retained: the lock is authoritative precisely because a live `pip freeze` once carried 51 phantom packages / ~4.7G torch-CUDA contamination. Refresh cadence: BL-039 andock.

## Device state (spark-509a, 2026-07-14)
Unit `gepetto-device-agent.service` (enabled/active), agent 1.0.2 @ bundle 2026.07.14.1, **Python 3.14.6 under uv** (BL-111). Loop = uvloop 0.22.1 interim, `GEPETTO_LOOP=auto` (one-line asyncio fallback via `config/agent.env`); `PYTHONASYNCIODEBUG` unset by the unit (uvloop#715 debug-path barred). Layout: `/opt/gepetto/device-agent/{releases,current,previous,config,cache}`, `/opt/gepetto/profiles/{releases,current}`. Run manifests: `/tmp/gepetto_run_<container>.json` (ephemeral).

### Delta since that snapshot (2026-08-21, BL-132 AP-4)
The interpreter moved: a **TEST**-provenance deployment took the productive Agent from uv-managed **3.14.6 to 3.14.7**, discovered through uv's own project semantics from the bundled `.python-version` rather than a duplicated patch literal, with device uv upgraded `0.12.1 → 0.12.5` to supply it. The prior 3.14.6 release and its interpreter remain on the device as the rollback target, so both are present under `releases/`. Only this delta is evidenced — the snapshot above keeps its own date because agent/bundle identity and the rest of the device state were not re-observed; refreshing those needs a live device observation, not an edit here.

## Invariants
IDs formed at assignment, never derived after (device_id ≠ hostname mechanism; conventions owned by BL-106). identity.json = EC-owned advisory, never authorization. Uniform unit name across all devices (C-12); host selects the device, not the service name. New tool for worker clients ≠ this component (see worker_policy). σ-Pivot honored: every artifact here has a live consumer.
