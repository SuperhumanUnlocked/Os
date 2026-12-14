# Device Agent — Fact Sheet

**What:** identity-neutral FastAPI agent on internal device clients (TA §3a). Serves LLM-runtime lifecycle to S2 (Router) over HTTP: launch resolution, profile-script execution, workload observation, failure classification, Ollama service toggle. One codebase for all devices; per-device identity is provisioned data, never code. `deploy/` is the MainHost-side build/deploy/bootstrap CLI.

## Structure (three-level model)
| Level | Path | Content |
|---|---|---|
| 1 Code | `app/` | platform-neutral core; `app/platform/linux/` = seam (`service_manager`: systemctl; `container_inspector`: docker CLI; `host_facts`; injectable runners). The seam lives UNDER `app/`: the deployed launch `uvicorn app.main:app` makes every agent-root sibling a top-level package, and a sibling `platform/` would shadow the stdlib. Guarded by `tests/test_deployed_launch.py`. |
| 2 Target type | `targets/dgx_spark/manifest.yaml` | platform/arch/port/layout/prerequisites only — no hosts, no users. No checked-in Specs or scripts: they are GENERATED from Registry rows (`registry.cli generate --out`). Spec→script link = the Spec's `exec_template.script_name` (authoritative, not name-derived). |
| 3 Identity | `<state root>/deployment_targets.yaml` (`paths.data_dir`; operator state, never in a worktree) | deploy-time inputs per machine; template `deploy/deployment_targets.yaml.template`. Runtime identity truth = `identity.json` on the device (bootstrap-written, `/info`-reported, **never an authz input** — D-8 fence). |

`deploy/` = CLI (`__main__.py`), `build.py`, `ops.py`, `binding.py`, `single_flight.py`, `manifests.py`, `git_read.py`, `unit.py` + `templates/os-device-agent.service.template`, `remote/activate.sh` + `remote/bundle_verify.py` (stdlib-only, runs on the device). `deploy/` runs on the MainHost only; the device bundle carries `app/` alone.

## API
| Route | Contract |
|---|---|
| `GET /health` | liveness: `status`, `version` (= `app.__version__`), `specs_path`, `specs_count` |
| `GET /info` | inventory, 10 nullable fields, never 500: `agent_version`, `platform`, `target_type`, `release_id` (code-adjacent `release-manifest.json`; `agent_version` falls back to `__version__`), `profile_bundle_version`, `profile_bundle_id` (`profile-manifest.json` in the parent of `OS_ORGANISM_SCRIPTS_DIR`, i.e. through `profiles/current`, so a profiles flip moves them without restart), `client_id`, `agent_id`, `device_id`, `device_name` (`OS_ORGANISM_IDENTITY_FILE`). `profile_bundle_id: null` = release predates the field → the activation probe reads *cannot verify*, never mismatch |
| `POST /resolve` | qualified launch contract (below) |
| `GET /profiles` | installed-profile inventory (below), agent ≥ 1.0.10 |
| `POST /report-failure` | classification + Capability Store (below) |
| `POST /runtime/exec-script` | script execution seam (below) |
| `GET /runtime/workload/{name}/observation` | physical runtime observation (below) |
| `GET /runtime/container/{name}/running` | legacy bool; see docker-500 contract |
| `POST /runtime/ollama/start`, `/stop`; `GET /runtime/ollama/status`, `/models` | Ollama via systemctl (`OLLAMA_BASE_URL`, default `http://localhost:11434`) |

Start-up (`app/main.py` lifespan): `assert_loop_safe` (refuses uvloop + asyncio debug on 3.14, uvloop#715), Capability Store purge, `host_facts.start_reading()`.

## Physical runtime observation contract
`GET /runtime/workload/{name}/observation` → `RuntimeObservation`, the device-neutral observation a reconciler may act on. **Always HTTP 200** — inability to observe is reported inside the contract.

| Field | Meaning |
|---|---|
| `workload_name` | name requested |
| `presence` | `ALIVE` \| `ABSENT` \| `INDETERMINATE` |
| `instance_id` | opaque incarnation identity, present **iff** `ALIVE`; exact comparison only; differs after a recreate |
| `artifact_id` | content identity of what the incarnation was created from, present **iff** `ALIVE` (agent ≥ 1.0.9); exact comparison only; survives a recreate, changes on a rebuild. Docker: `{{.Image}}` (`sha256:…`), no repo-digest lookup |
| `readiness` | `READY` \| `NOT_READY` \| `INDETERMINATE` — independent axis, never derived from presence; no probe yet, always `INDETERMINATE` |
| `physical_evidence` | `{facts: {str: str}, diagnostic: str?}`; `diagnostic` always set when `INDETERMINATE` |
| `host_facts` | `{driver_version, kernel}`, each `{value, source, unavailable_reason}` (agent ≥ 1.0.12), reported whatever the presence verdict |
| `observed_at` | ISO-8601 UTC instant the probe returned |

**Host facts** (`app/platform/linux/host_facts.py`): read **once per agent process** in a background thread; the route reports that reading (`current_host_facts`) and never waits, so a slow `nvidia-smi` never sits inside the Router's observation timeout. Both change only with a reboot; a failed read stays failed until agent restart. `driver_version` ← `nvidia-smi --query-gpu=driver_version --format=csv,noheader` (5 s timeout; more than one distinct value = unavailable, never picked); `kernel` ← `os.uname().release`. Any failure, and the window before the first read finishes, yields `value: null` + `unavailable_reason`; the observation never fails for it. `HostFact` counts a value only when `value` and `source` were supplied non-blank without an unavailable reason; `RuntimeObservation` counts an identity only when supplied. The Router mirrors `HostFact`/`HostFacts` field for field (`EC/router/core/_observation.py`); a payload without `host_facts` parses as both unavailable. Consumer: `E3/assessment/subject_probe.py` (Subject facts `driver_version`, `kernel`).

No runtime-technology vocabulary in field names or enum values. The Docker adapter is `container_inspector.observe_container`: ONE `docker inspect --format '{{.State.Running}}|{{.Id}}|{{.Image}}'` call (liveness and both identities must come from the same observation).

| docker inspect outcome | presence | identities |
|---|---|---|
| exit 0, `true\|<id>\|<image>` | `ALIVE` | full 64-hex `.Id` / `.Image` |
| exit 0, `true\|\|<image>` or `true\|<id>\|` | `INDETERMINATE` | — |
| exit 0, `false\|…` | `ABSENT` | — |
| exit 0, unreadable running token, or field count ≠ 3 | `INDETERMINATE`, never `ABSENT` | — |
| exit ≠ 0, "no such object/container" | `ABSENT` | — |
| exit ≠ 0, any other error (daemon down, denied) | `INDETERMINATE` | — |
| timeout / runner raised (incl. docker missing) | `INDETERMINATE` | — |

Invariants: **absence is never inferred from failure** (only a successful inspect or docker's own non-existence proof yields `ABSENT`); **`ALIVE` without its identities is `INDETERMINATE`** (a name or port survives a recreate and is never an identity). Enforced in the model on both wire ends (demote, never raise), with one Router asymmetry: an `artifact_id` never sent = older agent → presence untouched; an `artifact_id` sent blank → demote.

## Script execution seam
`POST /runtime/exec-script` `{script, argv}` (`app/api/runtime.py`): `script` must be a bare name inside `OS_ORGANISM_SCRIPTS_DIR` (separator or escape → 400; missing → 404). Runs through module attribute `SCRIPT_RUNNER` (default `subprocess.run`; a module attribute because an extra handler argument would become a FastAPI request parameter — tests displace it and exercise the whole route on any platform) with argv `[<resolved path>, *argv]`, `capture_output=True`, `text=True`, no shell, `EXEC_SCRIPT_TIMEOUT_SEC = 120`, in a worker thread. Response `{returncode, stdout, stderr, timed_out}`; a non-zero exit is a normal 200. **Timeout:** script killed, HTTP 200 `{returncode: -1, stdout, stderr, timed_out: true}` (output decoded from `TimeoutExpired`); its Docker effect may already have happened, so the caller observes the workload rather than treating it as failure. A process that cannot be launched (`OSError`) is unhandled → HTTP 500, a different fact from "the script ran and failed".

## Failure report and Capability Store
`POST /report-failure` (`app/api/failure.py`): spec → `docker inspect` → logs head/tail → `classify_failure` → Capability Store upsert. Reads the run manifest `/tmp/gepetto_run_<container>.json` (name written by the generated start scripts; retained). It **never removes a container** (`container_removed` is always `false`); the profile's next start removes it — every generated start script runs `docker rm -f "$CONTAINER_NAME"` first. `UNKNOWN_CRASH` is classified but not stored; a container that does not exist → `ok: false`, nothing stored.

**Classifier** (`app/core/classifier.py`), priority `NO_ATTENTION_BACKEND` (HARD) → `INVALID_FLAG_OR_VALUE` (HARD) → `OOM_KILLED` (SOFT; docker OOMKilled flag or a log phrase) → `UNKNOWN_CRASH` (SOFT). Line by line, head then tail, ANSI escapes stripped. A line's level is read from `LEVEL MM-DD HH:MM:SS` after an optional `(… pid=N)` prefix; the two HARD searches skip INFO/DEBUG lines (vLLM logs its chosen attention backend at INFO on every healthy start); a line without a recognisable level is always considered. OOM and generic searches skip nothing. Needles are specific phrases ("no valid attention backend", the kv-cache phrases, "cuda out of memory", …); bare "attention backend" / "oom" are not needles. `matched_pattern` = the needle; evidence = that line, ANSI-free, ≤ 500 chars.

**Store** (`app/core/capability_store.py`): `~/.cache/os_organism/capabilities/capability_store.json`, atomic JSON writes. At start-up `purge_false_attention_entries()` removes entries with signature `NO_ATTENTION_BACKEND` matched on bare "attention backend", keeping the original bytes once as `capability_store.json.bak-bl174`. A missing, unreadable or unexpected-shape file is left untouched (never rewritten empty). Removed count logged at INFO.

## Qualified launch contract
Each Device Spec owns its model/runtime/image facts and a `qualified` block (fixed context, cache dtype or TRT batch size, container, dtype, quantization, parser, fixed runtime flags). Only `defaults.kv_cache_budget` is operator-defaulted and only `kv_cache_budget` is in `overridables`; any other override key → `UNSUPPORTED_OVERRIDE`. Its value is checked before any range comparison: non-number, `bool` or non-finite → `INVALID_NUMERIC_VALUE` on `kv_cache_budget` inside the normal response envelope; strings are refused, not coerced (`"0.8"` is malformed). A valid number then follows minimum/clamp/warning semantics.

Which launch fact sits at which argv position is read from `exec_template.argv` by one projection in `app/core/spec_loader.py` (`placeholder_key` / `argv_placeholder_positions`), shared by the resolver and failure reporting, so a post-mortem names the values the launch actually ran with. Literals occupy a slot but name no fact. No Spec stores an argv order; `/resolve`'s `exec.argv_order` is derived per call from the template's placeholders.

`/resolve` returns `exec` = `{abi_version: "argv_v1", argv_order, script_name, argv}` (three positional values; floats formatted `%.2f`) plus a human `preview`; no environment transport — a Spec declaring `exec_template.env` is refused. Generated start scripts are execution adapters: all three argv values are required (`${1:?…}`) and omission terminates before Docker. Model/image/container/port/flag spellings inside the adapters are independent execution copies guarded for conformance against the Specs; script-local secret and environment handling stays in the adapters.

## Installed-profile inventory (`GET /profiles`)
Answers: **which profiles could this agent launch from what it holds right now, and at which revision.** Read-only, **always HTTP 200**.

```json
{"profile_bundle_id": "sha256…|null", "inventory_complete": true,
 "profiles": [{"profile_id": "…", "profile_revision": "…|null"}],
 "issues":   [{"code": "…", "spec_file": "…", "profile_id": "…|null"}]}
```

- **Enumeration:** every `*.yaml` directly under `OS_ORGANISM_SPECS_DIR`, sorted, each classified exactly once (one entry or one issue), using the resolver's own `spec_loader.read_spec_file` and `_validate_spec` — a profile is listed only if `/resolve` would agree. Not built on `load_spec`'s alias scan, which skips what it cannot parse.
- **Identity:** `profile_id` = canonical `profile.id` inside the Spec (never file stem or alias); ordered by it. Generated Specs set `profile.id` = Registry `runtime_profile_id` verbatim (`EC/registry/generator/vllm.py` / `tensorrt.py` `build_spec`).
- **Issue codes (closed set; branch on these, never on log prose):** `SPEC_UNREADABLE` (I/O or YAML error) · `SPEC_INVALID` (fails `_validate_spec` or has no `profile.id`) · `DUPLICATE_PROFILE_ID` (two+ files yield one id: **none** is reported as a profile, **all** are named — no arbitrary winner) · `INVENTORY_UNAVAILABLE` (specs dir missing or unlistable; `profiles: []`).
- **Fail-closed rule:** any issue sets `inventory_complete: false`; while false, a missing `profile_id` is **not** proof of absence. Empty dir without issues = *none installed*; unreadable = *cannot tell*. No Spec is dropped without appearing in `issues`.
- **Revision:** `profile_revision` = `metadata.profile_revision` verbatim; `null` (absent or not a string) is not an issue.
- **Fence:** observation only — never an input to any permission, trust or admission decision (same D-8 fence as `identity.json`). No runtime-technology vocabulary.

## Env contract (bound by the systemd unit)
Unit template `deploy/templates/os-device-agent.service.template`: `OS_ORGANISM_SPECS_DIR=<profiles_root>/current/specs` · `OS_ORGANISM_SCRIPTS_DIR=<profiles_root>/current/scripts` · `OS_ORGANISM_IDENTITY_FILE=<agent_root>/config/identity.json` · `OS_ORGANISM_LOOP=auto`, overridable through `EnvironmentFile=-<agent_root>/config/agent.env` (ExecStart `<agent_root>/current/venv/bin/uvicorn app.main:app --host <bind_host> --port <port> --loop $OS_ORGANISM_LOOP`) · `UnsetEnvironment=PYTHONASYNCIODEBUG` · `Restart=always`. Dev default with the env unset: Specs from `os_organism/var/dev-release` (gitignored; fill with `python -m os_organism.EC.registry.cli generate --client <id> --out os_organism/var/dev-release`); `SCRIPTS_DIR` default `/opt/os_organism/profiles`.

## Versioning
Agent SemVer `__version__` in `app/__init__.py` (in tree: **1.0.13**) — **bump on any agent-code change**. What a device actually runs is read live from `/info` (`agent_version`, `release_id`, `profile_bundle_id`), never from this sheet.

Agent feature floors: 1.0.8 `/info.profile_bundle_id` · 1.0.9 `artifact_id` · 1.0.10 `GET /profiles` · 1.0.11 unusable `docker` as a result · 1.0.12 `host_facts` · 1.0.13 level-aware classifier, start-up store purge, no container removal on failure report, typed exec-script timeout.

**Split identity** — two independent content digests:

| Id | Over | Where |
|---|---|---|
| `profile_bundle_id` | full sha256 of the generated release: sorted relative paths + exact bytes | `profile-manifest.json`; `ReleaseResult.profile_bundle_id` |
| `agent_payload_id` | full sha256 of the agent part's hashed manifest entries | `release-manifest.json` |
| `release_id` | `agent-<version>-<agent_payload_id[:12]>` — names the AGENT alone | dir/display name only |

Framing: each element is preceded by an 8-byte big-endian length (a path/content boundary cannot be forged by renaming). Empty release → sha256 of empty input, never null. **Compare full digests from the manifests, never `release_id`'s prefix.** `bundle_version` (`YYYY.MM.DD.N`, default UTC `YYYY.MM.DD.1`) is metadata only. `min_agent_version` (profile manifest) is compared parsed (packaging on the MainHost, dotted-int tuples in `bundle_verify.py`): a profiles bundle defaults to `DEFAULT_MIN_AGENT_VERSION` = `1.0.8` (`deploy/manifests.py`), the first agent that reports the id its activation is verified by; a full bundle defaults to the agent it ships (`build.py` `build_bundle`). Override: `build --min-agent-version`.

**A version bump deploys nothing by itself.** An agent version reaches a device only through operator-invoked `build --kind full` + `deploy`: `app.__version__` is read on the MainHost only by `deploy/build.py` → `build_bundle`, whose single production caller is the CLI. The boot campaign (`EC/bootstrap/campaign.py` → `python -m os_organism.EC.profiles reconcile --all --json` → `ops.deploy_profiles` → `build_profiles_bundle`) ships **profiles only**.

## Deploy channel (production operator shell)
Device mutation (`deploy`, `deploy-profiles`, `bootstrap`) runs **only from the production operator shell** as `tools/release/README.md` "Golden Path entries" defines it (`$GP` = `<ProdRoot>\current\.venv\Scripts\python.exe`, `OS_ORGANISM_INSTANCE_DIR` = `<ProdRoot>\instance`, cwd outside every worktree). From any other root (dev lane, rehearsal, materialized but inactive release) the three refuse `NOT_PRODUCTION_ROOT`, exit 3, before the binding is read. `generate` and `build` touch no device: in the production shell they read the productive Registry (`<StateRoot>\registry`) and write `<StateRoot>\dist`; in a lane they use the lane's dev Registry and `<LaneRoot>\os_organism\var\data\dist`.

```powershell
# production operator shell (tools/release/README.md "Golden Path entries"): $GP, OS_ORGANISM_INSTANCE_DIR, cwd set there
& $GP -m os_organism.EC.registry.cli generate --client <client_id> --out <release-dir>
& $GP -m os_organism.EC.device_agents.deploy build --kind full --target-type dgx_spark --profiles-dir <release-dir> --client-id <client_id> [--output <path>] [--bundle-version YYYY.MM.DD.N] [--min-agent-version X.Y.Z]
& $GP -m os_organism.EC.device_agents.deploy build --kind profiles --profiles-dir <release-dir> --client-id <client_id> [--output <path>] [--bundle-version YYYY.MM.DD.N] [--min-agent-version X.Y.Z]
& $GP -m os_organism.EC.device_agents.deploy deploy --target <target> --bundle <path> [--timeout 900]
& $GP -m os_organism.EC.device_agents.deploy deploy-profiles --target <target> --release <release-dir> [--transfer-timeout 60] [--activate-timeout 180]
& $GP -m os_organism.EC.device_agents.deploy bootstrap --target <target> --bundle <path>
curl http://<device-host>:8000/info
```

- **Audit triad:** code origin = `<ProdRoot>\current` (`& $GP -c "import os_organism;print(os_organism.__file__)"` names the release, never a worktree) · mutation destination = the device named by the binding in `<StateRoot>\deployment_targets.yaml` · binding verified = `& $GP -m os_organism.persistence release-identity` ends `production=True`.
- **Host-side invocation:** the direct interpreter call above is canonical. `uv run` is not part of the host path — it reconciles the environment before the interpreter starts (`Epoptis/dependency_reporting/report.py` module docstring).
- **Production gate first.** `binding.production_refusal()` runs before any binding read: (1) `persistence.state_root.is_production_root` false → `refused: NOT_PRODUCTION_ROOT: …`; (2) `state_root.productive_root_problem` (state root absent, not a directory, unmarked, invalid marker, or the check raised) → `refused: UNMARKED_PRODUCTION_ROOT: <problem>; …`. Either: stderr, exit **3**, no binding read, no ssh/scp/Agent call. No flag, env var or dry run overrides it. The profile reconciler (`EC/profiles/reconcile.py` `production_refusal`) asks the same two questions. `build` is not gated.
- **Shared device, not isolation.** Only deploy and bootstrap are gated. Runtime start/stop/inventory against the shared device agent is not: a dev lane pointed at the same device can affect productive workloads. Lane ports (18xxx/28xxx) separate MainHost services, never the device.
- **Bundle kinds:** `--kind full` = `agent/` + `profiles/` + activation tooling; `--kind profiles` = `profiles/` + activation tooling (no agent payload, `release_id` `None`). Same release → same `profile_bundle_id` in both. `--profiles-dir`, `--client-id` required for both; `--target-type` required for `full` only. An unrecognised file in the release dir refuses the build. Flat release → `profiles/specs/` (`*.yaml` except `*.llmargs.yaml`) + `profiles/scripts/` (`*.sh` + `*.llmargs.yaml`); a TensorRT entry names its config in `ProfileEntry.config`.
- **Bundle output:** `--output` default `<state root>\dist\bundle-<release_id>.tar.gz` or `profiles-<client_id>-<profile_bundle_id[:12]>.tar.gz` (`persistence.state_root.dist_dir()`); never inside a sealed release.
- **Source provenance:** a bundle built from a git checkout records `source` in `release-manifest.json` (`branch`, full `commit`, `dirty`, `built_at` UTC). **Final deploys originate from verified `master`**; a feature-branch build is a TEST deploy, self-identifying through that block. A dirty worktree sets `dirty=true` + WARN. Not a checkout, or the 30 s git read timed out → block omitted with WARN (additive-optional field).
- **Binding** (`deploy/binding.py`): `deployment_targets.yaml` resolved on the configured state root via `state_root.deployment_binding_path()` (`_DEFAULT_BINDING_PATH` = test override slot). Keyed by target name; fields `target_type`, `host`, `ssh_user`, `service_user` (default ssh_user), `service_group` (default service_user), `client_id`, `agent_id`, `device_id` (provisioned, never the hostname), `device_name`, `uv_bin` (absolute). The device account is machine-local; host user `/home/gepetto` is retained. `list_bindings()` returns all bindings keyed by `client_id` (consumed by `EC/profiles`); a duplicate `client_id` raises `BindingError` naming both targets. **Strict YAML** on every deploy-side read (binding file, target `manifest.yaml`, build's manifest read): duplicate mapping keys are a parse error — a target name written twice would otherwise silently take one deployment's host, user and identity.

### Concurrency: one deploy per device
**Forbidden: two deploys to one device at the same moment** — whether from two lanes/worktrees or two processes of one root. The remote staging dir `~/.os_organism-deploy` (in the `ssh_user`'s home) is shared and wiped (`rm -rf …/bundle`) and re-unpacked by every deploy (`ops._activate_remote_cmd` / `_profiles_remote_cmd`) **before** `activate.sh` takes the device lock (`flock -n` on `<agent_root>/.deploy.lock`, busy → exit 12), so overlapping deploys would delete each other's staged bundle mid-flight.
- **MainHost single-flight** (`deploy/single_flight.py`): key `<ssh_user>@<host>` (the account owning the contended dir; `device_id` would let two bindings for one host race). Lock file `<state root>/deploy-locks/<sanitised key>.<sha256(key)[:12]>.lock` — on the state root so all worktrees of one repository contend on ONE file.
- **Scope:** `deploy_profiles` takes it before the bundle build; `deploy` and `bootstrap` before the transfer / first provisioning step. Held through transfer, unpack and activation; released on every path, and by the kernel if the holder dies. All three entries share the key, so a full deploy and a profiles reconcile exclude each other.
- **Non-blocking:** a second caller performs **no leg**: `ProfileDeployResult(status=DEPLOY_IN_PROGRESS, phase="lock")`, or exit **17** for `deploy`/`bootstrap`. 17 is outside `activate.sh`'s 10–16 on purpose (the device was never asked); distinct from `DEPLOYMENT_BUSY` (12, the device declined).
- **OS-released:** byte-range lock on an open handle (`msvcrt.locking` on Windows, `fcntl.flock` elsewhere); no PID record, no stale heuristic. On Windows the release after `TerminateProcess` can land milliseconds after `wait()` returns. `EC/bootstrap/lock.py` is a different mechanism (MainHost lifecycle holder record) and is not reused.
- **Bounded claim:** closes the race for **one MainHost** sharing one lock dir. Two MainHosts, or two spellings of one host (name vs IP, short name vs FQDN), are not excluded.

### Remote activation (`deploy/remote/activate.sh`)
Precondition: NOPASSWD sudo on the device for `systemctl stop|start os-device-agent` (`deploy` is non-interactive, ssh `BatchMode=yes`). Nothing in `deploy/` installs that rule; bootstrap's preflight only reports it. Exit codes (script header; `STATUS_MAP` in `deploy/ops.py` mirrors them): 0 OK/UNCHANGED (stdout token decides), 10 VALIDATION_FAILED, 11 INTEGRITY_CONFLICT, 12 DEPLOYMENT_BUSY, 13 FIRST_ACTIVATION_FAILED, 14 ACTIVATION_FAILED_ROLLED_BACK, 15 ROLLBACK_FAILED, 16 ACTIVATION_UNVERIFIED.
- **`--mode full`** (default; requires `--release-id`, `--bundle-id`, `--service`, `--port`, `--uv-bin`): flock; idempotent UNCHANGED short-circuit; hash + version validation (`bundle_verify.py`); uv floor gate (`check-uv-version` against the bundle's `agent/pyproject.toml`); stage each part (reuse if hashes match, `INTEGRITY_CONFLICT` if an id is reused with different content); `uv python install --project <staged>` + `UV_PROJECT_ENVIRONMENT=venv UV_CACHE_DIR=<agent_root>/cache/uv-deploy uv sync --project <staged> --locked --managed-python --no-build --no-dev` (interpreter from the bundle's `.python-version`; no version literal in the script); `systemctl stop`; atomic dual current flip; `systemctl start`; health gate (`wait-health` polls `http://127.0.0.1:<port>/info` for 200, `HEALTH_TIMEOUT` default 60 s, then `/info.release_id` must equal `--release-id`). Failure → dual rollback to the previous links (14) or 15 if that fails (service left stopped). First deploy failure → both current links removed, 13. Success → previous links updated, releases pruned to current + previous.
- **`--mode profiles`** (requires `--bundle-id`; **refuses `--release-id`**): same lock/stage/flip/previous/prune over the profiles part only; touches nothing under the agent's `current`, runs **no `uv sync` and no `systemctl`** — the unit points Specs/scripts at `<profiles_root>/current/...`, so the flip alone publishes them to the running agent. Gates read the **installed** agent: `<agent_root>/current/release-manifest.json` version vs the bundle's `min_agent_version`; the uv floor from the installed `pyproject.toml`, only when `--uv-bin` is supplied.
- **Post-flip verification (profiles) is tri-state through the live agent:** `wait-info-bundle` polls `/info.profile_bundle_id`, then `resolve-check` POSTs `/resolve` for every manifest entry. Pass → `ACTIVATED`. Real disagreement → relink previous, exit **14**. Could-not-ask (agent unreachable or older than 1.0.8) → relink previous, exit **16**. "I could not check" and "I checked and it is wrong" are different facts.
- **Exact membership:** `verify-part --exact` / `verify --profiles` also fail on any file under the part that the manifest does not list; used on the profiles idempotency short-circuit and stage reuse, so a staged release that gained a file is `INTEGRITY_CONFLICT`, not a silent reuse.
- **Rollback** = redeploy the previous bundle (bidirectional flip).

### Outcomes and exit codes
`deploy-profiles` (`ops.deploy_profiles`): three bounded legs — build (local), transfer (`RemoteBudget.transfer_s` 60 s), activate (`activate_s` 180 s) — always a `ProfileDeployResult`, never a traceback. **Phase decides the class:** a transfer failure/timeout → `UNREACHABLE` (activate.sh provably never ran); a lost activate leg → `ACTIVATION_UNVERIFIED` (it provably did). activate.sh 10/11/14 → `INVALID_RELEASE_ROLLED_BACK`, 12 → `DEPLOYMENT_BUSY`, 13/15 → `ROLLBACK_FAILED`, 16 or any **undeclared** code → `ACTIVATION_UNVERIFIED`. A refused bundle build → `INVALID_RELEASE_ROLLED_BACK`, `phase="build"`.

| Command | Exit codes |
|---|---|
| all | 2 usage · 3 binding error or `NOT_PRODUCTION_ROOT`/`UNMARKED_PRODUCTION_ROOT` (not `build`) · 1 unclassified fault (one line `deploy failed: <Type>: …`) · 130 interrupted |
| `build` | 0 ok · 1 build refused |
| `deploy-profiles` | 0 `ACTIVATED`/`UNCHANGED` · 5 `UNREACHABLE` · 12 busy · 14 `INVALID_RELEASE_ROLLED_BACK` (incl. build refusal) · 15 `ROLLBACK_FAILED` · 16 `ACTIVATION_UNVERIFIED` · 17 `DEPLOY_IN_PROGRESS` · 1 unmapped status |
| `deploy` | activate.sh's own code (0, 10–16) · scp's exit code on a failed transfer · 16 a leg exceeded its budget (state unknown — inspect before redeploying) · 1 a leg could not spawn · 17 lock held |
| `bootstrap` | step-5 activate.sh code (0, 10–16) · 4 a step failed (`bootstrap stopped: …`) · 17 lock held |

### Bootstrap (one-time, interactive)
`bootstrap --target <t> --bundle <full bundle>` over `ssh -t` (sudo prompts; **sudo over ssh needs `-t`**), lock held throughout, every step **fails closed** (`BootstrapStepFailed`, exit 4) because each later step assumes the earlier one's state: (1) preflight, report-only (python3, docker, `~/.config/os_organism/secrets.env`, staging-parent writability, passwordless sudo) — the step itself must run; (2) `sudo mkdir -p <agent_root>/{releases,config} <profiles_root>/releases` + `chown -R` both roots to `service_user:service_group`; (3) `config/identity.json` (the four identity fields); (3b) `config/agent.env` = `OS_ORGANISM_LOOP=auto` only if absent (never clobbers an operator's `asyncio` fallback); (4) unit to `/etc/systemd/system/os-device-agent.service` + `daemon-reload` + `enable`; (5) first deploy (900 s activate budget). File transfers use the 60 s transfer budget. The target's `agent.port` (8000) must be free; nothing checks it.

## Dependency lock (uv)
`pyproject.toml`: direct deps, `requires-python = ">=3.14,<3.15"`, `[tool.uv] required-version = ">=0.12.17"`, `package = false`. **`required-version` is a minimum, never an exact pin: winget keeps uv current on the machine, and reproducibility comes from `uv.lock`, not from the uv binary version.** `uv.lock` is universal (plain `uv lock`; carries linux-aarch64 cp314 wheels); `.python-version` = `3.14.10` (exact). On-device install = `uv sync --locked --managed-python --no-build --no-dev`. Regeneration: edit `pyproject.toml` → `uv lock` → validate with the agent tests → commit; the lock moves only then. **A floor raise ships with the device uv update in the same wave:** otherwise the next activation refuses before mutating anything — `bundle_verify.py check-uv-version` returns 1 (shortfall) or 2 (unreadable policy or uv), both → `activate.sh` exit 10. Raising uv on the device is an operator step (`uv self update`); nothing in the deploy path does it. The lock, not a live environment, is authoritative.

## Device platform contract
Unit `os-device-agent.service` on every device (`deploy/unit.py` `SERVICE_NAME`, C-12; the host selects the device, not the service name). Layout (roots from `targets/dgx_spark/manifest.yaml`): `/opt/os_organism/device-agent/{releases,current,previous,config,cache}`, `/opt/os_organism/profiles/{releases,current,previous}`; agent binds `0.0.0.0:8000`. Manifest prerequisites (checked, never created): `~/.config/os_organism/secrets.env`, `~/trtllm/hf-cache`, docker nvidia runtime (required), Ollama (optional, on demand). Device-side files: `~/.os_organism-deploy/` (staging), `~/.cache/os_organism/capabilities/` (Capability Store), `/tmp/gepetto_run_<container>.json` (ephemeral run manifests).

## An unusable `docker` is a result, not an exception
`DockerInspector._run` catches `subprocess.TimeoutExpired` **and** `(OSError, subprocess.SubprocessError)` and answers all with a non-zero `CompletedProcess` (`returncode=-1`), `stderr` = `not-executable: <ExceptionType>: <msg>`. `FileNotFoundError` (no docker on `PATH`, e.g. the MainHost) and `PermissionError` mean the same as a timeout: no observation. `inspect()` returning `exists=False` is the **absence of an observation**, never a claim the container is absent; the presence verdict comes from `observe_container` (total, `INDETERMINATE` for a binary it cannot execute).

| Caller with docker unusable | Behaviour |
|---|---|
| `api/failure.py` → `inspect()` | `exists=False` → "container not found" early return, HTTP 200 `ok=False`, no classification, no store write |
| `core/resolver.py` → `image_identity()` | `None` |

Neither reaches a decision: the Router consumes `/report-failure` fire-and-forget; the resolver's Step 9 preflight is guarded by `if _digest and _store:`, so `KNOWN_FAILURE_RUNTIME` cannot fire without a digest. **Limit of Step 8.5:** a broad `except Exception`, and the dropdown filter is skipped without a digest, so on a host without docker a dropdown may offer a value the store knows is bad; the handler logs `type(e).__name__`.

**The docker-500 contract.** `container_running` (backing `GET /runtime/container/{name}/running`, no Router client — the Router reads the observation endpoint) keeps its own runner and catches only `subprocess.TimeoutExpired` (→ `running: false`). An unusable docker raises and the route answers **HTTP 500**. That 500 is the contract: an HTTP error says "the probe failed", a different fact from "the container is gone". Do not give it `_run`'s answer — `running=False` would tell a caller the container is gone when only the probe failed. The route is not a legal reconciliation observer (no uncertainty, no incarnation identity).

## Tests
`os_organism/EC/device_agents/tests` (from `<LaneRoot>`, `.\.venv\Scripts\python.exe -m pytest os_organism\EC\device_agents\tests -q`). `tier_b` tests (shape/format only) run only in the T3 full run; T1/T2 plans deselect them. Device scripts run **on Linux under WSL** (`tests/device_sim/`, driven by `test_activate_profiles.py`): Git Bash has no `flock` and turns `ln -s` into a copy, so the current/previous mechanism would pass vacuously; the module skips without WSL. One win32 skip: `test_runtime.py::test_exec_script_executes_a_real_script_posix` (runs a real `#!` script); all other exec-script cases are platform-neutral through `SCRIPT_RUNNER`.

## Invariants
- IDs are formed at assignment, never derived afterwards (`device_id` ≠ hostname; no naming convention is defined).
- `identity.json` and `/profiles` are EC-owned advisory data, never authorization (D-8).
- Uniform unit name across all devices (C-12).
- A new tool for worker clients is not this component (see `MK/policies/worker_policy.yaml`).
