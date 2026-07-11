# --- V1.4 ---
# DocType: Documentation
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/FACT_SHEET.md"
# Title: "Device Agent — Fact Sheet & Deploy Guide"
# Version: "1.0.1"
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
| 2 Target type | `targets/dgx_spark/` | product-class artifacts: `manifest.yaml` (platform/arch/port/layout/prereqs — NO hosts/users), `specs/` (16), `scripts/` (16 start + 2 family stops). Spec→script link = spec's `exec_template.script_name` (authoritative, NOT name-derived). |
| 3 Identity | `deployment_targets.local.yaml` (gitignored, at THIS package root) | deploy-time inputs per machine. Template: `deploy/deployment_targets.local.yaml.template`. Runtime identity truth = `identity.json` on device (bootstrap-written, `/info`-reported, **never authz input** — D-8). |

`deploy/` = CLI (build/deploy/bootstrap, ops, binding, unit template, `remote/activate.sh` + `remote/bundle_verify.py`). `tests/` in suite (win32 skip: `test_exec_script_success`, POSIX paths — runs for real on device).

## API
`/health` (liveness: status, version = `app.__version__`, specs_path, specs_count) · `/info` (inventory, 9 nullable fields from three sources: release-manifest code-adjacent, profile-manifest at parent of `GEPETTO_SCRIPTS_DIR`, identity at `GEPETTO_IDENTITY_FILE`) · resolve/failure/runtime routes (unchanged from origin).

## Env contract (bound by the systemd unit)
`GEPETTO_SPECS_DIR` → `<profiles_root>/current/specs` · `GEPETTO_SCRIPTS_DIR` → `<profiles_root>/current/scripts` · `GEPETTO_IDENTITY_FILE` → `<agent_root>/config/identity.json`. Dev default (env unset): repo-local `targets/dgx_spark/specs`.

## Versioning
Agent: SemVer `__version__` in `app/__init__.py` — **bump on any agent-code change**. Profile bundle: `YYYY.MM.DD.N` (build flag or default). `release_id = agent-<v>_profiles-<bv>`. `min_agent_version` (profile manifest) defaults to the paired agent version; compared PARSED (packaging on Windows, dotted-int tuples in the dependency-free on-device verifier).

## Deploy channel (Golden Path: master.md §3)
```powershell
cd D:\Lab; $env:PYTHONPATH="D:\Lab"
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.device_agents.deploy build --target-type dgx_spark --output bundle.tar.gz [--bundle-version YYYY.MM.DD.N]
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.device_agents.deploy deploy --target spark --bundle bundle.tar.gz
curl http://192.168.50.151:8000/info
```
- **Binding loader search path:** `deploy/binding.py` resolves `deployment_targets.local.yaml` at the **device_agents package root** (`parents[1]` of `deploy/`) — NOT inside `deploy/`, where only the template lives.
- `deploy` is non-interactive (ssh BatchMode); precondition on device: 3 NOPASSWD rules `systemctl stop|start|restart gepetto-device-agent` (set at bootstrap time via `sudoers.d/gepetto-device-agent`).
- `bootstrap --target <n> --bundle <b>`: one-time interactive provisioning (layout+chown, identity.json, unit install, first deploy). Port 8000 must be free first. **sudo over ssh needs `-t`.**
- On-target `activate.sh` (ships in every bundle, exit codes 0/10–15 in its header): flock, idempotent UNCHANGED short-circuit, hash+version validation (`bundle_verify.py`, stdlib-only), staged per-release venv from `requirements.lock.txt`, atomic dual current/previous flip, health gate (`HEALTH_TIMEOUT` env, default 60), dual rollback, first-deploy semantics, retention current+previous.
- Rollback = redeploy the previous bundle (bidirectional flip, proven live).

## Dependency lock
`requirements.lock.txt` = full pin set resolved on the TARGET CLASS (linux/aarch64/py3.12) in a clean venv — **never `pip freeze` of a live venv** (the old live venv carried 51 phantom packages / ~4.7G torch-CUDA bench contamination). Regeneration: clean venv → install `requirements.txt` directs → freeze → validate in a second clean venv via the agent tests → commit. Refresh cadence: BL-039 andock.

## Device state (spark-509a, 2026-07-11)
Unit `gepetto-device-agent.service` (enabled/active), agent 1.0.1 @ bundle 2026.07.11.5. Layout: `/opt/gepetto/device-agent/{releases,current,previous,config}`, `/opt/gepetto/profiles/{releases,current}`. Run manifests: `/tmp/gepetto_run_<container>.json` (ephemeral).

## Invariants
IDs formed at assignment, never derived after (device_id ≠ hostname mechanism; conventions owned by BL-106). identity.json = EC-owned advisory, never authorization. Uniform unit name across all devices (C-12); host selects the device, not the service name. New tool for worker clients ≠ this component (see worker_policy). σ-Pivot honored: every artifact here has a live consumer.
