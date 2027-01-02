# Device Agent — Fact Sheet

**Component:** `os_organism.EC.device_agents` (`os_organism/EC/device_agents/`)
**Purpose:** Identity-neutral FastAPI agent on every device client: serves LLM-runtime lifecycle to the Router (launch resolution, productive Heavy mutations, physical observation, failure classification, Ollama toggle). `deploy/` is the MainHost-side CLI that builds, deploys, bootstraps and activates it.
**Fact Sheet Version:** v2.0.0
**Describes Code Version:** Lane 1 `ff7274f31d65095996ee3903ec31f2b5e6530b19`
**Last Updated:** 2026-12-14
**Maintainer:** PM2 (BL-205 review stream)
**Status:** Production-Ready

---

## Interface

### Agent API

| Route | Contract |
|---|---|
| `GET /health` | liveness: `status`, `version` (= `app.__version__`), `specs_path`, `specs_count` |
| `GET /info` | 10 nullable fields, never 500: `agent_version`, `platform`, `target_type`, `release_id` (code-adjacent `release-manifest.json`; `agent_version` falls back to `__version__`), `profile_bundle_version`, `profile_bundle_id` (`profile-manifest.json` in the parent of `OS_ORGANISM_SCRIPTS_DIR`, so a profiles flip moves them without restart), `client_id`, `agent_id`, `device_id`, `device_name` (`OS_ORGANISM_IDENTITY_FILE`). `profile_bundle_id: null` = release predates the field → activation reads *cannot verify*, never mismatch |
| `POST /resolve` | *Qualified launch contract* |
| `GET /profiles` | *Installed-profile inventory* (agent ≥ 1.0.10) |
| `POST /report-failure` | *Failure report and Capability Store* |
| `GET /runtime/v2/state` | *Runtime compatibility and current state* |
| `POST /runtime/v2/heavy/start`, `POST /runtime/v2/heavy/stop` | *Heavy mutations* |
| `GET /runtime/workload/{name}/observation` | *Physical runtime observation* |
| `GET /runtime/container/{name}/running` | legacy bool; *Gotchas*, docker-500 contract |
| `POST /runtime/v2/ollama/start`, `POST /runtime/ollama/stop`; `GET /runtime/ollama/status`, `/models` | Ollama via systemctl (`OLLAMA_BASE_URL`, default `http://localhost:11434`) |

Start-up (`app/main.py` lifespan): `assert_loop_safe` (refuses uvloop + asyncio debug on 3.14, uvloop#715), Capability Store purge, `host_facts.start_reading()`.

### Runtime compatibility and current state

**Private startup observation (1.0.45).** Production and mixed Development advertise X-Os-Startup on state. A Router GET to /runtime/v2/startup names one receipted vLLM start. The request digest covers a fresh nonce, attempt, Device/client, namespace, profile and revision, Trial pins where applicable and full ID. A local reader checks those labels and the original Docker StartedAt (first observation within 180 s). It follows at most 2048 initial lines plus live output within 2 MiB total, retaining up to 32 worker/phase counters and returning eight. The in-process reader uses only Engine v1.45 GETs for inspect (256 KiB ceiling) and non-TTY logs (64 KiB per frame) over /var/run/docker.sock. No service child or worker exemption is needed. Only output captured before a successful subsequent same-launch check reaches the snapshot. Transport gaps discard pending output. Owner, restart, name or timestamp drift retires the feed. Independent lifecycle checks continue if logs end. Lease expiry after eight seconds without reads releases the reader and snapshot, including after cancellation or Router loss. Lifetime is capped at one hour. A resumed read cannot recreate expired state. No launch lock, log text, failure reporting or durable state participates.

`GET /runtime/v2/state` returns HTTP 200 with `Cache-Control: no-store`. From 1.0.43 the private `X-Os-Live-Revision` header binds a single productive observation to the running Docker label. It is the lowercase SHA-256 of the compact ASCII JSON array of Device ID, client ID, namespace, profile ID, container name, full instance ID and inspected profile revision. This is a consistency check within the bound connection. It grants no authority. The installed profile can change independently. Missing proof prevents READY while the public JSON and exact-stop identity remain available. This is the sole versioned operation list. Use `/info` for Device and release identity. For Router integration, 404 on the v2 state route means unsupported. Missing, inconsistent or malformed evidence and transport failure mean unknown. Never fall back to script execution or infer availability from a version number.

| Response field | Contract |
|---|---|
| `version` | Integer 2 |
| `operations.productive` | `heavy.start.bound`, `heavy.stop.expected_instance` as defined below |
| `operations.trial` | `heavy.stop.expected_instance`, `heavy.start.bound`, `trial.describe` |
| `operations.service` | `ollama.start.exclusive`, `ollama.stop`, `ollama.status`, `ollama.models` on the existing service routes |
| `operations.workload` | `workload.observe` on the BL-143 named observation route |
| `occupancy` | `FREE`, `OLLAMA`, `PRODUCTIVE`, `TRIAL`, `CONFLICT`, `PENDING` or `UNKNOWN` |
| `ollama` | `ACTIVE` even when idle, `INACTIVE`, `ABSENT`, `PENDING` or `UNKNOWN`. No process attribution required for an active unit |
| `trial` | Object with `state` = `EMPTY`, `ASSIGNED` or `UNKNOWN`. Only ASSIGNED populates `session_id`, `bundle_id`, `profile_id`, `profile_revision`, `expected_launch`. Otherwise these five fields are null |
| `live` | Array of proven Heavy identities. Each has `namespace` (productive or trial), `container_name`, `profile_id`, full `instance_id`, `session_id` and `bundle_id`. The last two are null for productive. Trial requires both physical labels as full lowercase hex IDs |
| `live_complete` | False means additional identities may be unresolved. Never derive vacancy from this flag, a list, a named absence or an assignment |

Operation support is independent of availability. FREE requires a stable read under exclusion and the complete local vacancy evidence used for admission. Competing workloads or unclassified device access can give CONFLICT. Jobs, transitions and restart risk can give PENDING. Unknown clients or incomplete evidence cannot give FREE. Every mutation still checks its own current preconditions. The read grants no launch authority, resource guarantee or readiness.

The worker thread opens the installed activation lock and any existing guard read-only and without waiting. It never initializes the slot. A proven pristine slot under the trusted config directory counts as EMPTY. Otherwise compare verified summaries across the survey. Contention, missing exclusion, partial state, a stranded writer or a changed pointer cannot prove vacancy. Only bounded assignment records and the committed package are read. There is no model scan or approval call.

The physical survey shares the eight-second CLI budget, fixed daemon, lifecycle checks and GPU rules below. It binds name and selected labels to the inspected full ID and checks BL-143 ALIVE with that same ID by name. Partial Trial labels never become productive. Physical identity can survive unavailable assignment or incomplete survey evidence. Compare the two axes explicitly for reconnect. No raw diagnostics, label maps or unrelated inventory are returned.

### Physical runtime observation

`GET /runtime/workload/{name}/observation` → `RuntimeObservation`. **Always HTTP 200**; inability to observe is reported inside the contract. No runtime-technology vocabulary in field names or enum values.

| Field | Meaning |
|---|---|
| `workload_name` | name requested |
| `presence` | `ALIVE` \| `ABSENT` \| `INDETERMINATE` |
| `instance_id` | opaque incarnation identity, present **iff** `ALIVE`; exact comparison only; differs after a recreate |
| `artifact_id` | content identity the incarnation was created from, present **iff** `ALIVE` (agent ≥ 1.0.9); survives a recreate, changes on a rebuild. Docker: `{{.Image}}` (`sha256:…`), no repo-digest lookup |
| `readiness` | `READY` \| `NOT_READY` \| `INDETERMINATE`, independent of presence; no probe yet, always `INDETERMINATE` |
| `physical_evidence` | `{facts: {str: str}, diagnostic: str?}`; `diagnostic` always set when `INDETERMINATE` |
| `host_facts` | `{driver_version, kernel}`, each `{value, source, unavailable_reason}` (agent ≥ 1.0.12), whatever the presence verdict |
| `observed_at` | ISO-8601 UTC instant the probe returned |

Docker adapter `container_inspector.observe_container`: ONE `docker inspect --format '{{.State.Running}}|{{.Id}}|{{.Image}}'` call, so liveness and both identities come from one observation.

| docker inspect outcome | presence |
|---|---|
| exit 0, `true\|<id>\|<image>` | `ALIVE`, full 64-hex `.Id` / `.Image` |
| exit 0, `true\|\|<image>` or `true\|<id>\|` | `INDETERMINATE` |
| exit 0, `false\|…` | `ABSENT` |
| exit 0, unreadable running token, or field count ≠ 3 | `INDETERMINATE`, never `ABSENT` |
| exit ≠ 0, "no such object/container" | `ABSENT` |
| exit ≠ 0, any other error (daemon down, denied); timeout; runner raised (incl. docker missing) | `INDETERMINATE` |

**Absence is never inferred from failure**: only a successful inspect or docker's own non-existence proof yields `ABSENT`. **`ALIVE` without its identities is `INDETERMINATE`** (a name or port survives a recreate and is never an identity). Enforced in the model on both wire ends (demote, never raise); Router asymmetry: an `artifact_id` never sent = older agent → presence untouched; sent blank → demote.

**Host facts** (`app/platform/linux/host_facts.py`): read **once per agent process** in a background thread; the route reports that reading (`current_host_facts`) and never waits. A failed read stays failed until agent restart. `driver_version` ← `nvidia-smi --query-gpu=driver_version --format=csv,noheader` (5 s timeout; more than one distinct value = unavailable); `kernel` ← `os.uname().release`. Failure, or the window before the first read, yields `value: null` + `unavailable_reason`; the observation never fails for it. `HostFact` counts a value only when `value` and `source` are non-blank without an unavailable reason. The Router mirrors `HostFact`/`HostFacts` field for field (`EC/router/core/_observation.py`); a payload without `host_facts` parses as both unavailable. Consumer: `E3/assessment/subject_probe.py`.

### Heavy mutations

Use JSON objects with only the fields below. Productive start and stop require `namespace: "productive"` and reject Trial fields. Neither route accepts caller paths, scripts, preview flags or argv. The former `POST /runtime/exec-script` is removed.

- Productive `POST /runtime/v2/heavy/start` requires `namespace`, `profile_id`, `profile_revision`, `profile_bundle_id` and `effective` (the complete `/resolve` value at `effective_launch.preview.effective`). Send the same `overrides` used for resolution, default `{}`. Only a finite numeric `kv_cache_budget` is allowed. The Agent resolves again from the installed Spec and compares the effective JSON before using its own positional arguments.
- Productive `POST /runtime/v2/heavy/stop` requires exactly `namespace`, `profile_id` and `expected_instance_id`. Send the full ID returned at start or independently observed for the intended incarnation. Never substitute a later namesake. Revision, bundle and instance IDs each use 64 lowercase hexadecimal digits.
- Trial `GET /runtime/v2/trial` supplies installed placement, runtime and version, container, port, serving model and the exact start reference. From 1.0.42 the private header `X-Os-Trial-Protection` reports `d10` or `plain` from the installed Spec under the same lock. Missing classification cannot authorize cold readiness. A live ID requires independent ownership, image, revision and applicable watchdog and cap checks. Use state for physical stop even when this read fails.
- `GET /runtime/v2/trial/guard` returns the latest local D10 diagnostic without taking either launch lock. Missing or unreadable evidence returns 424. Match the namespace and full instance ID before using `fresh`. The two key fields identify the Trial session and bundle or the productive local image hex and profile revision. This flag describes guard progress only. It grants no readiness, ownership, admission or stop authority.
- Trial `POST /runtime/v2/heavy/start` requires exactly `namespace` set to `trial`, `device_id`, `client_id`, `profile_id`, `profile_revision`, `candidate_session_id`, `candidate_bundle_id` and `expected_launch`. All come from the verified assignment. Dispatch takes no overrides.
- Trial `POST /runtime/v2/heavy/stop` requires exactly `namespace: "trial"`, `profile_id`, `expected_instance_id`, `candidate_session_id` and `candidate_bundle_id`. Freeze the intended live container's `instance_id`, `session_id` and `bundle_id` respectively. Each is 64 lowercase hexadecimal digits. Assignment data cannot authorize or veto stop. OFF proves only that this ID is absent, including when already absent. A successor requires independent observation and a new explicit stop. OFF says nothing about Device vacancy.

| HTTP | Meaning |
|---|---|
| 200 | `{"outcome":"STARTED","instance_id":"<id>"}` after proving a running launch, or `{"outcome":"OFF","instance_id":"<expected id>"}` after proving absence. STARTED does not establish model readiness. |
| 422 | Invalid request shape. |
| 409 | Binding, ownership, admission or lock conflict. No authority to retarget. |
| 424 | Incomplete evidence or uncertain effect, including the 120-second dispatch timeout, nonzero exit, missing or ambiguous ID and unverified removal. |

Errors use `detail`. Process output stays local. No automatic retry or inference of OFF from an error. Reconcile uncertain effects by observation.

### Failure report and Capability Store

`POST /report-failure` (`app/api/failure.py`): spec → `docker inspect` → logs head/tail → `classify_failure` → Capability Store upsert. Reads the run manifest `/tmp/gepetto_run_<container>.json`. **Never removes a container** (`container_removed` always `false`); productive admission suppresses generated name cleanup and can reclaim an owned, inactive ID without a prior stop. `UNKNOWN_CRASH` is classified but not stored; a missing container → `ok: false`, nothing stored.

- **Classifier** (`app/core/classifier.py`), priority `NO_ATTENTION_BACKEND` (HARD) → `INVALID_FLAG_OR_VALUE` (HARD) → `OOM_KILLED` (SOFT; docker OOMKilled flag or a log phrase) → `UNKNOWN_CRASH` (SOFT). Line by line, head then tail, ANSI stripped. Level read from `LEVEL MM-DD HH:MM:SS` after an optional `(… pid=N)` prefix; the HARD searches skip INFO/DEBUG lines; a line without a recognisable level is always considered; OOM and generic searches skip nothing. Needles are specific phrases ("no valid attention backend", kv-cache phrases, "cuda out of memory"); bare "attention backend" / "oom" are not needles. `matched_pattern` = the needle; evidence = that line, ANSI-free, ≤ 500 chars.
- **Store** (`app/core/capability_store.py`): `~/.cache/os_organism/capabilities/capability_store.json`, atomic JSON writes. Start-up `purge_false_attention_entries()` removes `NO_ATTENTION_BACKEND` entries matched on bare "attention backend", keeping the original bytes once as `capability_store.json.bak-bl174`; a missing, unreadable or unexpected-shape file is left untouched. Removed count logged at INFO.

### Qualified launch contract

Each Device Spec owns its model/runtime/image facts and a `qualified` block (fixed context, cache dtype or TRT batch size, container, dtype, quantization, parser, fixed runtime flags).

- Only `defaults.kv_cache_budget` is operator-defaulted and only `kv_cache_budget` is in `overridables`; any other override key → `UNSUPPORTED_OVERRIDE`.
- Value check before any range comparison: non-number, `bool` or non-finite → `INVALID_NUMERIC_VALUE` on `kv_cache_budget` inside the normal response envelope; strings are refused, not coerced (`"0.8"` is malformed). A valid number then follows minimum/clamp/warning semantics.
- Argv positions come from `exec_template.argv` through one projection in `app/core/spec_loader.py` (`placeholder_key` / `argv_placeholder_positions`), shared by resolver and failure reporting. Literals occupy a slot but name no fact; no Spec stores an argv order (`exec.argv_order` is derived per call).
- `/resolve` returns `exec` = `{abi_version: "argv_v1", argv_order, script_name, argv}` (three positional values; floats `%.2f`) plus a human `preview`. No environment transport: a Spec declaring `exec_template.env` is refused.
- Generated start scripts require all three argv values (`${1:?…}`); omission terminates before Docker. Spellings inside the scripts are execution copies guarded for conformance against the Specs; secret and environment handling stays in the scripts.

### Installed-profile inventory

`GET /profiles`: which profiles this agent could launch from what it holds now, at which revision. Read-only, **always HTTP 200**.

```json
{"profile_bundle_id": "sha256…|null", "inventory_complete": true,
 "profiles": [{"profile_id": "…", "profile_revision": "…|null"}],
 "issues":   [{"code": "…", "spec_file": "…", "profile_id": "…|null"}]}
```

- **Enumeration:** every `*.yaml` directly under `OS_ORGANISM_SPECS_DIR`, sorted, each classified exactly once (entry or issue) with the resolver's own `spec_loader.read_spec_file` and `_validate_spec`; not built on `load_spec`'s alias scan.
- **Identity:** `profile_id` = `profile.id` inside the Spec (never file stem or alias), ordered by it; generated Specs set it to the Registry `runtime_profile_id` (`EC/registry/generator/vllm.py` / `tensorrt.py` `build_spec`). `profile_revision` = `metadata.profile_revision` verbatim; `null` is not an issue.
- **Issue codes (closed set):** `SPEC_UNREADABLE` (I/O or YAML error) · `SPEC_INVALID` (fails `_validate_spec` or no `profile.id`) · `DUPLICATE_PROFILE_ID` (none of the files is listed, all are named) · `INVENTORY_UNAVAILABLE` (specs dir missing or unlistable; `profiles: []`).
- **Completeness:** any issue sets `inventory_complete: false`; while false, a missing `profile_id` is **not** proof of absence. Empty dir without issues = none installed.

---

## Deploy channel (production operator shell)

Device mutation (`deploy`, `deploy-profiles`, `bootstrap`, `trial`) runs **only from the production operator shell** (`tools/release/README.md` "Golden Path entries": `$GP` = `<ProdRoot>\current\.venv\Scripts\python.exe`, `OS_ORGANISM_INSTANCE_DIR` = `<ProdRoot>\instance`, cwd outside every worktree). The interpreter call is canonical; `uv run` is not part of the host path (it reconciles the environment first; `Epoptis/dependency_reporting/report.py` docstring). `generate` and `build` touch no device: `generate` reads the Registry through its generation-aware resolver (`registry_db_path()`; paths: `EC/registry/FACT_SHEET.md`, *State*) and writes the flat release to `--out`; `build` reads only that generated release directory (never the Registry) and writes its bundle to `state_root.dist_dir()` unless `--output` is given.

```powershell
& $GP -m os_organism.EC.registry.cli generate --client <client_id> --out <release-dir>
& $GP -m os_organism.EC.device_agents.deploy build --kind full --target-type dgx_spark --profiles-dir <release-dir> --client-id <client_id> [--output <path>] [--bundle-version YYYY.MM.DD.N] [--min-agent-version X.Y.Z]
& $GP -m os_organism.EC.device_agents.deploy build --kind profiles --profiles-dir <release-dir> --client-id <client_id> [--output <path>] [--bundle-version YYYY.MM.DD.N] [--min-agent-version X.Y.Z]
& $GP -m os_organism.EC.device_agents.deploy deploy --target <target> --bundle <path> [--timeout 900]
& $GP -m os_organism.EC.device_agents.deploy deploy-profiles --target <target> --release <release-dir> [--transfer-timeout 60] [--activate-timeout 180]
& $GP -m os_organism.EC.device_agents.deploy bootstrap --target <target> --bundle <path>
curl http://<device-host>:8000/info
```

- **Audit triad:** code origin `& $GP -c "import os_organism;print(os_organism.__file__)"` names `<ProdRoot>\current`, never a worktree · destination = the device the binding in `<StateRoot>\deployment_targets.yaml` names · `& $GP -m os_organism.persistence release-identity` ends `production=True`.
- **Production gate** — `binding.production_refusal()`, before any binding read, in order: (1) `persistence.state_root.is_production_root` false (definition: `os_organism/persistence/FACT_SHEET.md`) → `refused: NOT_PRODUCTION_ROOT: …`; (2) `state_root.productive_root_problem` (state root absent, not a directory, unmarked, invalid marker, or the check raised) → `refused: UNMARKED_PRODUCTION_ROOT: <problem>; …`. Either: stderr, exit **3**, no binding read, no ssh/scp/Agent call. No flag, env var or dry run overrides it. `build` is not gated. The profile reconciler asks the same two questions (`EC/profiles/FACT_SHEET.md`).
- **Bundle kinds:** `--kind full` = `agent/` + `profiles/` + activation tooling; `--kind profiles` = `profiles/` + activation tooling (`release_id` `None`). Same release → same `profile_bundle_id` in both. `--profiles-dir`, `--client-id` required; `--target-type` for `full` only. An unrecognised file in the release dir refuses the build. Flat release → `profiles/specs/` (`*.yaml` except `*.llmargs.yaml`) + `profiles/scripts/` (`*.sh` + `*.llmargs.yaml`); a TensorRT entry names its config in `ProfileEntry.config`.
- **Bundle output:** `--output` default `<state root>\dist\bundle-<release_id>.tar.gz` or `profiles-<client_id>-<profile_bundle_id[:12]>.tar.gz` (`persistence.state_root.dist_dir()`); never inside a sealed release.
- **Source provenance:** a bundle built from a git checkout records `source` in `release-manifest.json` (`branch`, full `commit`, `dirty`, `built_at` UTC). Final deploys originate from verified `master`; a feature-branch build is a TEST deploy. Dirty worktree → `dirty=true` + WARN; not a checkout or the 30 s git read timed out → block omitted with WARN.
- **Binding** (`deploy/binding.py`): `deployment_targets.yaml` at `state_root.deployment_binding_path()` (`_DEFAULT_BINDING_PATH` = test override slot); template `deploy/deployment_targets.yaml.template`. Keyed by target name; fields `target_type`, `host`, `ssh_user`, `service_user` (default ssh_user), `service_group` (default service_user), `client_id`, `agent_id`, `device_id` (provisioned, never the hostname), `device_name`, `uv_bin` (absolute). The device account is machine-local; host user `/home/gepetto` is retained. `list_bindings()` keys all bindings by `client_id` (consumed by `EC/profiles`); a duplicate `client_id` raises `BindingError` naming both targets. **Strict YAML** on every deploy-side read (binding, target `manifest.yaml`, build's manifest read): a duplicate mapping key is a parse error.

### Concurrency: one deploy per device

**Forbidden: two deploys to one device at the same moment**, from two lanes/worktrees or two processes of one root. Every deploy wipes and re-unpacks the shared remote staging dir `~/.os_organism-deploy` (`ssh_user`'s home; `ops._activate_remote_cmd` / `_profiles_remote_cmd`) **before** `activate.sh` takes the device lock (`flock -n` on `<agent_root>/.deploy.lock`, busy → exit 12).

| Aspect | Rule (`deploy/single_flight.py`) |
|---|---|
| key | `<ssh_user>@<host>` (the account owning the contended dir), not `device_id` |
| lock file | `locks_dir()` = `resolve_state_root()/deploy-locks` (`_DEFAULT_LOCKS_DIR` = test override), file `<sanitised key>.<sha256(key)[:12]>.lock`; callers contend only when they resolve the same state root |
| scope | `deploy_profiles` before the bundle build; `deploy`, `bootstrap` before the transfer / first provisioning step; held through transfer, unpack, activation; one key for all three entries |
| busy | non-blocking; the second caller performs **no leg**: `ProfileDeployResult(status=DEPLOY_IN_PROGRESS, phase="lock")` or exit **17** (`deploy`/`bootstrap`); 17 = device never asked, distinct from `DEPLOYMENT_BUSY` 12 (device declined) |
| release | OS byte-range lock on an open handle (`msvcrt.locking` / `fcntl.flock`); released on every path and by the kernel if the holder dies; no PID record, no stale heuristic. On Windows the release after `TerminateProcess` can land milliseconds after `wait()` returns. Not `EC/bootstrap/lock.py` |
| limit | mutual exclusion holds only between callers that resolve the same lock directory **and** the same device key. Not excluded: callers resolving different state roots (e.g. dev lanes with their own `paths.data_dir`, whatever their repository or worktree), two MainHosts, or two spellings of one host (name vs IP, short vs FQDN) |

### Supervised Spark window (Lane 2)

Only PL operates this path. Use the clean published `Lane2_Feature_BL167_Runtime_Overlay_and_Artifact_Provisioning_R4` checkout at `D:\Os\Dev_Lane2`, with its own Python. No R4 release required. This admission is private to window operations. Ordinary deployment, bootstrap and Trial retain Production admission. PL verifies the assignment, independently records original evidence and the OS return card outside the candidate, and withdraws writers across accounts and lanes. Include Router, deploy, bootstrap, Trial, retries, queued jobs, transfers, tunnels and every child capable of late dispatch. Keep them withdrawn through verified return. The locks cannot enforce this against other users.

Before contact PL provides `D:\Os\Local\BL167-R4\reservation.json`, one UTF-8 JSON object with exactly these keys. Freeze it and the source through return. No runtime paths or shell commands are accepted from it.

| Keys | Independent PL evidence |
|---|---|
| lane, attempt, source | Integer 2, fresh 32 lowercase hex attempt, full 40 lowercase hex commit matching HEAD and branch upstream |
| device_id, endpoint, machine | Provisioned internal_2 Device ID, exact http://HOST:8000 from the binding checked against the operating endpoint, Spark /etc/machine-id |
| binding, trust | Lowercase SHA256 of marked D:\Os\Prod_State\deployment_targets.yaml and operator ~/.ssh/known_hosts after verifying the SSH key |
| payload, bundle | Full installed Production agent_payload_id and profile_bundle_id, 64 lowercase hex each. Never substitute the candidate app hash |
| code, profiles, unit, environment | Lowercase SHA256 of the original current release-manifest.json, current profile-manifest.json, /etc/systemd/system/os-device-agent.service and /opt/os_organism/device-agent/config/agent.env |

Require the existing account deploy lock and no trial.pending. Production remains enabled with Restart=always, 1.0.29 on 8000. PL separately provides the unprivileged account's empty /opt/os_organism-dev (empty device-agent and profiles directories also accepted) and installs the LF bytes of `deploy/templates/os-device-agent-dev.service.template` with service_user and service_group rendered from that binding. Both units must be loaded under /etc/systemd/system without drop-ins, with readable system.slice cgroup v2 and single uvicorn processes. Development must be disabled with Restart=no. Its sole listener is 127.0.0.1:8001. Conflicts refuse. PL controls the SSH trust and transport. No public listener, service fallback, grants or automatic provisioning.

Run `python -m os_organism.EC.device_agents.deploy window status --attempt ID`. Review the state, blockers and separate Production inventory fields. ASSIGNED can coexist with FREE. Missing evidence is unknown. Status performs no repair. Before each action obtain fresh status and run `python -m os_organism.EC.device_agents.deploy window ACTION --attempt ID --predecessor TOKEN --drained`. The 120-second token binds owner, journal and observed facts. Only PL can attest complete drain.

| Action | Required outcome |
|---|---|
| open | READY → OPEN. Stop only original Production. Both down, Production EMPTY, Ollama INACTIVE, complete FREE. No implicit clear. |
| stage (default) | OPEN → STAGED. Full bundle from published source, including tooling, lock, pin and the empty or V2 mixed inventory. Transfer in the locked SSH exchange. The shared verifier and native install use the managed pinned Python and locked uv environment. No switch or start. |
| activate | Explicit only. Reverify staged bytes or reuse a verified inactive selection from this source. Verify the selected process, listener, health, /info and the exact operations for this inventory even on reuse. DEVELOPMENT denotes a bound running process. |
| drain | Stop only that exact Development invocation, or confirm an already idle window. Prove both down and no remaining work. One explicit stopped re-entry per attempt is possible from DRAINED with the same selection. |
| close | DRAINED → CLOSED. Start and verify only original Production. PL resumes writers after independent endpoint and binding verification. |
| recover | Reconcile only eligible interrupted handovers with two matching observations. Never dispatch a service operation, adopt an unknown process, replay a lost action or remove evidence. |

The journal and alias lock live beside the reservation. Existing account single-flight remains held through SSH completion. The Device flocks /opt/os_organism across aliases through readback, passing the descriptor to capable children. Release the nested .deploy.lock before inventory reads. PL maintains continuous exclusion between commands and against nonparticipants.

Development uses private transfers, releases, links, identity, HOME, logs, caches, temp and interpreter under /opt/os_organism-dev. Both layouts mount the same routers. Empty bootstrap advertises operations but cannot supply an installed launch. Before lifespan writes the service verifies roots, installed manifests and identity. Development requires a current window for effects. Legacy scripts with unbound host mounts or absolute paths remain refused.

**F3 · Private PL adapter (1.0.41).** Without a V2 input the window stages an empty inventory. For mixed stage, PL supplies `v2-<attempt>.json` beside the reservation. Use a new verified generation for a changed bundle. The four fields are `reservation` (SHA256 of the sorted compact JSON reservation), `manifest` (D4 JSON strings), `expected` (independent R4c request, expected_profiles revision map, binding as the complete _productive.Binding and assets), and `trial` (served port, package SHA256 and launch SHA256 over sorted compact JSON). Keys within trial are port, package and launch. Use the isolated lane Registry and independently reviewed build_trial_bundle bytes, exact launch inputs and local image evidence. These inputs cannot switch an installation or grant a start.

Inside the verified DEVELOPMENT phase, construct `deploy._window_trial.Window(attempt)`. The following async operations require separate PL scope.

1. Use `v2(approve=True)` only for explicit Development intake. Use `v2()` separately to verify the installed generation without change. Verification requires existing locks. The start path repeats verification before Trial admission.
2. Use `assignment("initialize")` only on a pristine slot. Use `assignment("read")` for the exact predecessor and `assignment("assign", previous, launch=launch, package=package)` for the bound proposal. Only explicit `assignment("recover")` can reconcile a pending commit. Preserve the original predecessor and proposal.
3. Use window.runtime(slot, instance=expected_id) for a verified assignment, or an explicitly authorized EMPTY slot for non-Trial operations. The PL window for G2 permits only Trial. The Agent owns the Device flock and D6 exclusion. Each write uses a fresh HTTP socket and a request-scoped abstract Unix socket. The bridge verifies the service PID and both SSH peers, relays the service challenge and rechecks the responder before returning the answer. The Host records possible dispatch before answering. Keep channel.pending after lost replies. Re-enter explicitly with the same binding and independently known exact instance or verified stop. Never repeat an uncertain operation. A stranded effect that cannot be verified keeps the reservation in recovery.

After CLOSED, use a fresh reservation for the new published commit. Stage rebuilds locally and compares all shipped content, including full payload, pins, tooling, unit and profiles. Only the commit and build time may differ in the release manifest. An equivalent audited installation is selected without transfer or rewrite. The reported generation source stays the original build commit. Activate independently checks equivalence against the admitted checkout. A known generation conflict returns exit 16 with the unchanged phase. Obtain fresh status, then drain and close if verified. A distinct compatible release can be staged normally.

Exit 17 means contention. On exit 16, timeout, reboot, disconnect or drift keep writers withdrawn. Only an acknowledged start with a fresh, exact systemd invocation and terminal nonzero exit can trigger rollback before HTTP. The failed PID, cgroup, jobs, listeners, workers and inventory must prove exit and vacancy under continuous exclusion. Only a distinct verified Development predecessor may be restored. ROLLED_BACK (exit 16) requires live verification. Confirm DEVELOPMENT by fresh status, then drain and close. No first-install rollback, reset-failed, automatic Production return or replay. A failed unit found later, wrong responder, missing invocation evidence or uncertain effects stay RECOVERY. Preserve journal, original evidence and failed generations for PL reconciliation.

### Service and image evidence (1.0.53)

Under G3 writer exclusion, batch Job, canonical identity, aliases and stable state for both Agents, Docker service and socket, containerd and Ollama. Verify manager and shutdown continuity. A starting manager may qualify. Never inspect unrelated jobs. Check Docker prerequisites before state reads including the Development HTTP observation, then verify the discovered instance, workers and listeners. Recheck before effects. Keep both Docker units and containerd active. Only pre-install or standalone checks may admit a missing Development unit. Unknown evidence blocks. Keep the reservation and reconcile independently.

Use deploy._window_device.standalone for SSH, archive tooling and return. It incorporates app/platform/linux/_services.py, also installed with the Agent. Bind the assembled bytes in the candidate. Never substitute the raw supervisor.

For composed launches verify the repository digest and use the resolved local ID. Read JSON Id and complete Config together within the 32 KiB local evidence limit. Never log Config or Env. The NVIDIA wrapper accepts omitted or null Cmd only. Recheck the same invocation and cache paths against the pinned ID before starting the supervisor. Keep the original archive and manifests. Refresh the standalone verifier and window tooling together with the Host source when preparing return.

Pinned images may supply the exact native TIKTOKEN_CACHE_DIR and TIKTOKEN_RS_CACHE_DIR defaults. Validate canonical absolute container paths and check effective destinations against runtime cache, system paths, wrapper hooks, read-only inputs and image volumes. Only the existing explicit RS caller override can replace a default. Never add mounts, relocate these caches or log their values. Metadata checks cannot prove physical image symlink targets or actual write behavior.

### Remote activation

The Product launcher sends the binding, Agent payload and version with the distribution. The Device uses the shared R4f unit, process, cgroup and vacancy checks without requiring a Development installation. Keep access closed and drain writers, queued requests, Ollama and Heavy jobs first. Keep the original target under exclusion through readback. An HTTP timeout does not cancel service work. Check systemd jobs, workers, listeners and actual occupancy before deciding what happened. Never replay an uncertain request.

| Operation | Required evidence |
|---|---|
| Both modes, including UNCHANGED | Verify incoming and retained manifests, content, floor, service identity, socket owner, /health, /info, required v2 operations and per-profile resolution. Release .deploy.lock for /runtime/v2/state while retaining the Production directory flock. Require complete FREE inventory and an inactive or absent Ollama. |
| Full | Verify EMPTY Trial, stage the Agent and run locked managed uv sync. Stop and verify exit before switching. For identical generated files a different Agent can replace the manifest under exclusion with the old service down. Restore the original bytes on recovery. Verify candidate exit before restoring pointers. Start the predecessor once and verify it live before reporting rollback. |
| Profiles | Verify the installed Agent. An existing assignment must survive unchanged. Switch or restore only the profiles link, without service control. Verify the same invocation and Trial after the flip. |
| Recovery | 13 means no predecessor on first full install. 14 requires a verified predecessor. 15 means failed recovery. 16 leaves the outcome unverified. Keep writers parked on any uncertainty. |

For each eligible Host retain the matching full distribution in dist using tools/release/verify-device-return.ps1 with the independently approved archive SHA256, full payload and profile ID. Run from verified E7 tooling under PL exclusion. Use current with -Live -Retain before cutover, previous for static verification and current with -Live after return. For an active legacy target -PrepareLegacy creates a full distribution with the same Agent and profiles and the reviewed supervisor. Use only the active Host deploy command. Retain the original archive. Recheck the original pins after deployment. Device previous links rotate independently.

Preserve the returned dependency inventory, actual model revisions, image digests, local assets, generation-scoped handoff receipt and original approval inputs for AC13. Do not retire a referenced dependency. The existing failed-tag, journal, integrity, generation and data-loss rules still apply. No transfer of Registry rows, results or rulings between generations.

### Outcomes and exit codes

The profiles port bounds transfer to 60 s and activation to 180 s by default. Build refusal and Device exits 10/11 are ACTIVATION_REFUSED. Exit 14 alone means INVALID_RELEASE_ROLLED_BACK. A transfer failure before activation is UNREACHABLE. Lost activation contact or an unknown exit is ACTIVATION_UNVERIFIED. Read back before any new decision.

| Command | Exit codes |
|---|---|
| all | 2 usage · 3 binding error or `NOT_PRODUCTION_ROOT`/`UNMARKED_PRODUCTION_ROOT` (not `build`) · 1 unclassified fault (`deploy failed: <Type>: …`) · 130 interrupted |
| `build` | 0 ok · 1 build refused |
| `deploy-profiles` | 0 `ACTIVATED`/`UNCHANGED` · 5 `UNREACHABLE` · 10 `ACTIVATION_REFUSED` · 12 busy · 14 `INVALID_RELEASE_ROLLED_BACK` · 15 `ROLLBACK_FAILED` · 16 `ACTIVATION_UNVERIFIED` · 17 `DEPLOY_IN_PROGRESS` · 1 unmapped status |
| `deploy` | activate.sh's code (0, 10–16) · scp's exit code on a failed transfer · 16 a leg exceeded its budget (state unknown — inspect before redeploying) · 1 a leg could not spawn · 17 lock held |
| `bootstrap` | step-5 activate.sh code (0, 10–16) · 4 a step failed (`bootstrap stopped: …`) · 17 lock held |

### Bootstrap (one-time, interactive)

`bootstrap --target <t> --bundle <full bundle>` over `ssh -t` (sudo over ssh needs `-t`), lock held throughout; every step **fails closed** (`BootstrapStepFailed`, exit 4):

| Step | Action |
|---|---|
| 1 | preflight, report-only: python3, docker, `~/.config/os_organism/secrets.env`, staging-parent writability, passwordless sudo (the step itself must run) |
| 2 | `sudo mkdir -p <agent_root>/{releases,config} <profiles_root>/releases` + `chown -R` both roots to `service_user:service_group` |
| 3 | `config/identity.json` (the four identity fields) |
| 3b | `config/agent.env` = `OS_ORGANISM_LOOP=auto` only if absent (never clobbers an operator's `asyncio` fallback) |
| 4 | unit to `/etc/systemd/system/os-device-agent.service` + `daemon-reload` + `enable` |
| 5 | first deploy (900 s activate budget) |

File transfers use the 60 s transfer budget. The target's `agent.port` (8000) must be free; nothing checks it.

---

## State

| Level | Path | Content |
|---|---|---|
| 1 Code | `app/` | platform-neutral core; seam `app/platform/linux/` (`service_manager`: systemctl; `container_inspector`: docker CLI; `host_facts`; injectable runners). The seam stays UNDER `app/`: the deployed `uvicorn app.main:app` makes every agent-root sibling a top-level package and a sibling `platform/` would shadow the stdlib (`tests/test_deployed_launch.py`) |
| 2 Target type | `targets/dgx_spark/manifest.yaml` | platform/arch/port/layout/prerequisites only. Specs and scripts are GENERATED from Registry rows (`registry.cli generate --out`); Spec→script link = `exec_template.script_name` |
| 3 Identity | `<state root>/deployment_targets.yaml` (operator state, never in a worktree) | deploy-time inputs per machine. Runtime identity = `identity.json` on the device (bootstrap-written, `/info`-reported) |

`deploy/` (MainHost only): `__main__.py`, `build.py`, `ops.py`, `binding.py`, `single_flight.py`, `manifests.py`, `git_read.py`, `unit.py`, `templates/os-device-agent.service.template`, `remote/`. The device bundle carries `app/` alone.

**Production Device platform:** unit `os-device-agent.service` on every device (`deploy/unit.py` `SERVICE_NAME`, C-12). Layout (`targets/dgx_spark/manifest.yaml`): `/opt/os_organism/device-agent/{releases,current,previous,config,cache}`, `/opt/os_organism/profiles/{releases,current,previous}`; binds `0.0.0.0:8000`. Prerequisites (checked, never created): `~/.config/os_organism/secrets.env`, `~/trtllm/hf-cache`, docker nvidia runtime (required), Ollama (optional). Device-side files: `~/.os_organism-deploy/` (staging), `~/.cache/os_organism/capabilities/` (Capability Store), `/tmp/gepetto_run_<container>.json` (run manifests).

**Env contract** (unit template): `OS_ORGANISM_SPECS_DIR=<profiles_root>/current/specs` · `OS_ORGANISM_SCRIPTS_DIR=<profiles_root>/current/scripts` · `OS_ORGANISM_IDENTITY_FILE=<agent_root>/config/identity.json` · `OS_ORGANISM_LOOP=auto`, overridable through `EnvironmentFile=-<agent_root>/config/agent.env` (ExecStart `<agent_root>/current/venv/bin/uvicorn app.main:app --host <bind_host> --port <port> --loop $OS_ORGANISM_LOOP`) · `UnsetEnvironment=PYTHONASYNCIODEBUG` · `Restart=always`. Dev default with the env unset: Specs from `os_organism/var/dev-release` (gitignored; fill with `python -m os_organism.EC.registry.cli generate --client <id> --out os_organism/var/dev-release`). Installed Heavy mutations require the verified deployment environment.

---

## Versioning and compatibility

Agent SemVer `__version__` in `app/__init__.py`; **bump on any agent-code change**. What a device runs is read live from `/info` (`agent_version`, `release_id`, `profile_bundle_id`). Feature floors: 1.0.8 `/info.profile_bundle_id` · 1.0.9 `artifact_id` · 1.0.10 `GET /profiles` · 1.0.11 unusable `docker` as a result · 1.0.12 `host_facts` · 1.0.13 level-aware classifier, start-up store purge, no container removal on failure report, typed exec-script timeout · 1.0.14 internal Trial slot · 1.0.15 internal Heavy start admission · 1.0.16 internal composed Trial binding check · 1.0.17 durable local Trial asset evidence · 1.0.18 local Heavy occupancy survey · 1.0.19 productive admission and exact stop · 1.0.20 observed Heavy lifecycle and inherited dispatch locks · 1.0.21 productive ownership across profile updates · 1.0.22 exclusive Heavy and Ollama starts, inactive container reuse · 1.0.23 productive Heavy v2 with exact incarnation binding · 1.0.24 read-only runtime v2 state · 1.0.25 installed atomic Trial transitions · 1.0.26 EC predecessor proof and Agent-only vacancy · 1.0.27 exact Trial stop · 1.0.28 private installed Trial precheck · 1.0.29 installed Trial start and description · 1.0.30 isolated Development role · 1.0.31 protected composed Trial admission · 1.0.32 mandatory protection for every composed vLLM start · 1.0.33 independent sampling and Trial guard evidence.

| Id | Over | Where |
|---|---|---|
| `profile_bundle_id` | full sha256 of the generated release: sorted relative paths + exact bytes | `profile-manifest.json`; `ReleaseResult.profile_bundle_id` (`deploy/manifests.compute_profile_bundle_id()`) |
| `agent_payload_id` | full sha256 of the agent part's hashed manifest entries | `release-manifest.json` |
| `release_id` | `agent-<version>-<agent_payload_id[:12]>`, names the AGENT alone | dir/display name only |

- Framing: each element is preceded by an 8-byte big-endian length. Empty release → sha256 of empty input, never null. **Compare full digests from the manifests, never `release_id`'s prefix.** `bundle_version` (`YYYY.MM.DD.N`, default UTC `YYYY.MM.DD.1`) is metadata only.
- Both builders use the shipped version for min_agent_version. A weaker override fails. The floor covers D10 guard observation, live revision and G5 startup support. It is independent of generated bytes and profile_bundle_id. Full activation checks the incoming payload. Profiles-only, automatic reconcile and handoff require the corresponding installed Agent.
- **A version bump deploys nothing by itself.** An agent reaches a device only through operator `build --kind full` + `deploy` (`deploy/build.py` → `build_bundle`, single production caller the CLI). The boot campaign (`EC/bootstrap/campaign.py` → `python -m os_organism.EC.profiles reconcile --all --json` → `ops.deploy_profiles` → `build_profiles_bundle`) ships **profiles only**.

**Dependency lock (uv):** `pyproject.toml` direct deps, `requires-python = ">=3.14,<3.15"`, `[tool.uv] required-version = ">=0.12.17"`, `package = false`. **`required-version` is a minimum, never an exact pin: winget keeps uv current on the machine, and reproducibility comes from `uv.lock`, not from the uv binary version.** `uv.lock` is universal (plain `uv lock`; carries linux-aarch64 cp314 wheels); `.python-version` = `3.14.10`. Regeneration: edit `pyproject.toml` → `uv lock` → agent tests → commit. **A floor raise ships with the device uv update in the same wave**: otherwise `bundle_verify.py check-uv-version` returns 1 (shortfall) or 2 (unreadable policy or uv), both → `activate.sh` exit 10 before any mutation. Raising uv on the device is an operator step (`uv self update`).

---

## Dependencies

**Requires:** `EC/registry` generator output (Specs, scripts; `profile.id` = `runtime_profile_id`) · `persistence.state_root` (production gate, `deployment_binding_path()`, `dist_dir()`, deploy-lock dir) · ssh/scp, NOPASSWD sudo and systemd on the device · `tools/release/README.md` production shell.
**Used By:** Router (`EC/router/core/_observation.py`, resolve, Heavy v2 migration pending, Ollama) · `EC/profiles` (`ops.deploy_profiles`, `list_bindings()`) · `EC/registry` `generator.verify_specs` (`_validate_spec`, `resolve`) · `E3/assessment/subject_probe.py` (`host_facts`).

---

## Key Concepts

- **Device Spec:** generated per-profile launch document; `qualified` block + `exec_template`.
- **Profiles bundle / full bundle:** profiles part only / agent + profiles parts, each with activation tooling.
- **Binding:** one `deployment_targets.yaml` entry naming a device and its identity.
- **Capability Store:** device-local record of classified launch failures, keyed by (profile, image digest, model).

---

## Gotchas

- **Shared device, not isolation:** deploy, bootstrap, Trial deployment and window commands require admitted Production. Runtime start/stop/inventory against the shared agent can still affect productive workloads. Lane ports (18xxx/28xxx) separate MainHost services, never the device.
- **An unusable `docker` is a result:** `DockerInspector._run` catches `subprocess.TimeoutExpired` and `(OSError, subprocess.SubprocessError)` and returns `CompletedProcess(returncode=-1)`, `stderr` = `not-executable: <ExceptionType>: <msg>`; `FileNotFoundError` (no docker on `PATH`, e.g. the MainHost) and `PermissionError` mean the same as a timeout. `inspect()` `exists=False` is the absence of an observation, never a claim the container is absent; the presence verdict comes from `observe_container` (total, `INDETERMINATE` for a binary it cannot execute). `api/failure.py` then returns 200 `ok=False` (no classification, no store write); `core/resolver.py` `image_identity()` returns `None`, so Step 9's `KNOWN_FAILURE_RUNTIME` cannot fire (`if _digest and _store:`). Step 8.5 limit: broad `except Exception` and no dropdown filter without a digest, so on a host without docker a dropdown may offer a value the store knows is bad.
- **docker-500 contract:** `container_running` (backing `GET /runtime/container/{name}/running`, no Router client) keeps its own runner and catches only `subprocess.TimeoutExpired` (→ `running: false`); an unusable docker raises → **HTTP 500**, meaning "the probe failed", not "the container is gone". Never give it `_run`'s answer. Not a legal reconciliation observer (no uncertainty, no incarnation identity).
- **Heavy timeout** leaves the physical effect uncertain. Observe before deciding on any new operation.
- **Activation uncertainty:** `deploy` exit 16 / `ACTIVATION_UNVERIFIED` means state unknown; inspect `/info` before redeploying.

---

## Invariants

- IDs MUST be formed at assignment, never derived (`device_id` ≠ hostname).
- `identity.json` and `/profiles` MUST NOT be inputs to any permission, trust or admission decision (D-8).
- C-12 fixes os-device-agent.service for Production and permits only os-device-agent-dev.service for supervised Spark Development.
- A new tool for worker clients MUST NOT be added here (`MK/policies/worker_policy.yaml`).

---

## Test/Smoke

```powershell
.\.venv\Scripts\python.exe -m pytest os_organism\EC\device_agents\tests -q
```

From `<LaneRoot>`. `tier_b` tests run only in T3. Device scripts run **on Linux under WSL** (`tests/device_sim/`, driven by `test_activate_profiles.py`; Git Bash has no `flock` and copies `ln -s`); the module skips without WSL. The generated launch ID proof uses real Bash and a scratch Docker executable. Missing Bash fails that proof. Smoke: `curl http://<device-host>:8000/info`.

### Local Trial slot

`deploy.build.build_trial_bundle` packages one approved flat candidate. Supply the full `content_id` of independently approved filename and byte pairs as expected_launch. Up to 128 portable files and 4 MiB of UTF-8 material are admitted. The canonical JSON envelope carries the exact Spec, lifecycle scripts, TensorRT config when applicable, AP-4 manifests and preview guard when composed, image digest, revision and Agent floor. Its SHA256 is the immutable bundle identity. External model bytes remain outside. Preview scripts stay guarded.

`app.core.profile_inventory.TrialSlot` uses one dedicated trusted local directory per device, separate from both release roots. Only explicit initialization of a pristine directory establishes EMPTY. A writer reserves .writer exclusively and compares the full previous summary, including generation. Independent approval must bind the transition and approved deploy digest. The isolated local hooks require stopped and detached evidence for replacement and clear and refuse by default. Installed transitions use the separate exchange below. Only atomic replacement of candidate_current commits a verified record. Every transition has a fresh generation and each assignment has a fresh session. No pruning. A stranded .writer after hard termination blocks changes and starts pending recovery.

### Mixed productive bundles (D9/E1, Agent 1.0.40)

Full and profiles-only builds include canonical D4 documents under specs alongside the YAML. The flat bundle identity covers both directories. The composed start script exits 126 even if activation sets its execute bit. Never use a preview or a script to launch a composed profile.

Trusted Device administration calls app.core._productive.approve under the installed locks. Supply the independent channel binding and Agent payload ID, an exact HeavyStart for the staged profiles/releases generation, expected target, served name, pinned image and qualified D4 asset inputs. The active Agent and client must match. D12 intake shares local coverage and withdrawal with Trial. No model bytes enter the bundle. A private .productive file retains approvals by bundle and profile under the state root. It pairs old and proposed snapshots with the .installed file identity until atomic publication. A missing pair gives no authority. The record binds the target, Agent, profile revision, Spec, image and local ID, effective settings, invocation, mount roots and approved manifests. A changed generation requires independent approval. Retain working generations for rollback. Neither activation nor a Trial assignment issues this approval. A previously approved productive generation needs no current Trial. Trial initialization accepts an otherwise empty slot with valid productive-only evidence for the same target.

The internal verify function requires existing locks and compares the complete expected inventory and resolved settings. It shares productive image, approval, collision, vacancy and D10 checks. It never repairs capability state, grants approval, consumes recovery, reclaims or dispatches. Development additionally requires a bound service request and an independently authorized window. There is no approval or verification endpoint.

Composed /resolve refuses every override and offers no choices. Start repeats binding checks under exclusion and uses the same supervised argv, limits and ownership probes as Trial, without candidate labels. The private guard uses local image hex and revision in the two correlation fields for productive operations. The full instance ID remains mandatory. Exact stop requires no start approval.

### Local Heavy start admission

`app.core.resolver.mutate_productive` owns productive Heavy mutations. `stop_trial` owns installed Trial stop. `start_heavy` is restricted to the isolated internal seam. `start_ollama` shares the final admission decision and installed locks. Service stop and status stay independent. The Agent trusts only the service installation under `/opt/os_organism`. MainHost deployment owns activation and assignments. The local scope token `local` makes no external Device-ID claim. Requests, hostname, reporting identity and inventory confer no authority.

1. Hold `device-agent/.deploy.lock` and the shared persistent `device-agent/config/heavy/.guard` through dispatch. Keep this private state outside both release trees. Never replace lock files. The first start may create the state directory but never a Trial assignment. Pristine state and a verified EMPTY need no candidate. A stranded writer or inconsistent state refuses.
2. Bind the running Agent to the active release and check its payload, version and target. Verify the active profiles manifest, hashes, flat bundle identity (128 launch files, 4 MiB), Spec pairings, scripts, TensorRT config and version floor. Recheck under exclusion. Stock vLLM and TensorRT retain their scripts. Composed vLLM requires the private approval below. Preview files refuse. The resolver must reproduce all three arguments, including the effective budget. Check known hard failures against local image identity.
3. Require fresh Device freedom. A productive tag must resolve locally to the same full image ID across the survey. A pinned digest must also match local repository evidence. Trial still requires its pin. An invocation-private Bash function mediates unmodified scripts. Generated name cleanup is inert. Docker create arbitrates name collisions and runs the ID with `--pull=never`. A fatal mediation error exits the script even under `|| true`. No raw execution fallback.
4. Pass both Linux flock descriptors to Bash and its Docker child and to direct removal. Installed Trial mutations, like installed runtime operations, take `.deploy.lock` before `.guard`. Both activation modes take `.deploy.lock` alone. For Ollama, noninteractive sudo in a new session passes the locked `.deploy.lock` as nonterminal standard input to systemctl. After Agent loss the surviving client may be the only holder. Even if `.guard` is free, all three installed paths must still refuse without waiting. Deployment must preserve that open file description through the last capable client. Sudo policies that replace standard input are unsupported. Closing the Agent copies on timeout, cancellation or process loss leaves exclusion with surviving dispatch clients. A submitted daemon request can still complete after every client has died. No persisted occupancy or recovery protocol. On retry survey again, including after a missing-secrets failure. BL-143 owns reattachment and OFF.
5. Bash reserves a separate descriptor for detached Docker stdout and suppresses normal script stdout. Require one complete ID line from Docker, then inspect that ID for running state, installed name, profile, revision, pinned image and restart policy `no`. Confirm the name still maps to the same ID. Both locks remain held.
6. Productive stop compares the installed name with the expected ID before inspection and again before dispatch. Only the expected ID reaches Docker stop and non-forced removal. Confirm both ID and name absent, including for an already absent target. Stop and inactive reclaim require exact installed name, profile label, consistent lifecycle and restart policy `no`. Reject either Trial label key (`gepetto.candidate_session_id` or `gepetto.candidate_bundle_id`) even with an empty value on launch, stop and reclaim. Stop and reclaim preserve ownership across image and revision changes. Stop requires the installed release but neither a readable Trial pointer nor a current local image. Reclaim only an inactive collision, verify absence and repeat admission. Never stop to make room.

7. Trial stop uses both locks and the same installed release verification. On the fixed local daemon, locate the full ID and bind its valid Heavy name. Inspect that ID for the same name, exact `gepetto.profile_id`, `gepetto.candidate_session_id` and `gepetto.candidate_bundle_id`, consistent lifecycle and restart policy `no`. Recheck the name mapping before each action. Stop an active target and remove only an inactive target, by ID with both lock descriptors inherited. Verify ID absence from a complete list. No productive profile match, candidate pointer, approval, image or asset lookup is required.

8. An exited Trial can retain its name after natural exit or a watchdog stop. Replacement and clear bind the prior assignment and its exact inactive ID before the commit challenge. After authorization, while that assignment still owns the slot, recheck vacancy, generation, ID, name, profile, revision, session, bundle, lifecycle and restart policy. Remove only that verified ID without force, passing both lock descriptors. Verify ID and name absence and survey again before publishing. Failure can leave the previous assignment current with its inactive container already removed. Read back before another operation. A same-session restart uses the same ownership checks and repeats admission. No later assignment can reclaim by name alone.

These checks assume trusted installed trees, service environment, single local daemon and cooperating writers. They cannot fence administrators or authenticate external payloads.

### Installed Trial start (1.0.29)

`app.core.resolver._precheck_trial(profile=..., revision=..., session=..., bundle=...)` performs this installed check. It holds both deployment locks and takes the active Agent payload, profile client, target, current generation and exact launch approval from verified installed state. A plain Trial requires a present approval with null assets. Installed deployment accepts only the resolved default argv, including when a numeric budget is supplied. A new Agent payload requires fresh deployment approval.

The Agent verifies the pinned local image ID and repository digest and consults the capability store. Composed invocation supports a direct vLLM serve entrypoint with model-first arguments or an empty entrypoint with explicit vllm serve. Both require empty CMD. Explicit serve also accepts exactly ["/opt/nvidia/nvidia_entrypoint.sh"] with null CMD on a verified pin. The Agent inspects by resolved image ID, preserves the wrapper and hooks, injects all GPUs and passes one vllm serve prefix. It refuses conflicting GPU selectors, wrapper shadowing and image cache redirects for upstream access. Profile mappings stay read-only. The Agent adds the D14 frame described below. It rechecks launch material and mount roots after fresh shared admission, including an idle but active Ollama service as a blocker.

**E4 · Agent 1.0.48.** EC uses the fixed installed SSH interpreter and checks the account, binding, installed payload and current profiles against service process, socket, health, info and runtime state. The outer exclusion spans state reads with the inner deployment lock released. A preview checks the archive in memory. Missing coverage requires separate intake. On suspected drift suspend reuse and use D5 withdrawal and verified intake before proceeding.

EC retains the Host generation, inputs and original target under the deployment lock directory in a checksummed `handoff-<digest>.json`. It contains manifests and any evidenced write intent, never weights. Only the Device's paired productive evidence grants execution. A confirmed apply may stage the immutable generation and bind it independently of Trial. Profiles-only activation retains the previous generation. After lost communication, read back on the same target under exclusion before deciding what is still missing. Verify the complete installed inventory and composed resolution before reporting convergence.

**D14 · composed vLLM only · Agent 1.0.47.** Both installed paths use the same protected launcher. After approval, the Agent reserves `/os-runtime-cache` and injects separate children for VLLM_CACHE_ROOT, TORCH_HOME, TORCHINDUCTOR_CACHE_DIR, TORCH_EXTENSIONS_DIR, TRITON_CACHE_DIR, FLASHINFER_WORKSPACE_BASE, XDG_CACHE_HOME and CUDA_CACHE_PATH. D5 mounts stay read-only. No path belongs in the launch manifest. Conflicting profile, image, argument and mount selectors refuse. Verify actual library paths per pinned build during authorized starts.

The persistent bind comes from `<agent_root>/cache/runtime/<namespace>-<image digest>-<writer hash>/entries`. The hash covers the installation root, approved Device ID and sorted single-file overlay destinations and manifest digests. The pinned image and approved executable bindings define the writer group. Model, revision and tuning do not partition it. Unrecognized extensions, config assets, directory overlays or unproved code selectors use a private container tmpfs. Its size ceiling is the admitted memory cap minus the full estimated budget (fixed plus KV), accounting for cap rounding. Scratch consumes the same cap on use without a reservation or extra admission charge. Exact HF_HUB_OFFLINE=1 and TRANSFORMERS_OFFLINE=1 preserve writer eligibility independently or together. The Agent adds neither flag. For compilation, speculative decoding and template kwargs, sharing requires known settings and value types throughout the object. Examples include integer compilation levels, built-in inductor, graph sizes and MTP with a token count. An explicit MTP model must match the approved MTP mount. A custom backend or an unknown nested selector uses private scratch even if the pinned build would reject it. Cache redirects refuse. Libraries own entry validity. Never infer speedup or readiness from files.

Each installation uses only its own `config/agent.env`. Optional literal positive integer lines `OS_CACHE_WARN_GIB=100` and `OS_CACHE_MIN_GIB=50` show the defaults. Warning must exceed minimum. Malformed or duplicate settings refuse. The supervisor checks available bytes on the bind immediately before dispatch, warns throughout the inclusive interval and refuses unknown or lower space. Growth remains unbounded. An absent cache starts cold. Check diagnostics for failed writes or suspected corruption and reconcile uncertain starts by exact identity before any operator action.

Read the latest disk decision locally as the service account with `cat "$base/device-agent/cache/last-admission.json"`. Production uses `/opt/os_organism` and Development uses `/opt/os_organism-dev` as base. The Agent replaces one private snapshot of at most 512 bytes before dispatch. Check its timestamp and installation. It records effective limits in GiB, available bytes and status including `warning-low-space`, `refused-low-space` and `refused-unknown-space`. Private scratch skips the disk probe. Unavailable values are null. This is a disk decision only. No cache diagnostic crosses the SSH reply channel. Publication failure prevents dispatch. A missing or stale snapshot or stranded `last-admission.pending` requires local inspection under exclusion. Never infer launch from this file or replay a request on its account.

Run locally as the service account in the selected installation. Set `base` to `/opt/os_organism` for Production or `/opt/os_organism-dev` for Development under the applicable window authority. Use that installation's HOME and temporary directory. Example commands for a selected base follow.

```sh
cd "$base/device-agent/current" || exit 1
export OS_ORGANISM_SPECS_DIR="$base/profiles/current/specs"
export OS_ORGANISM_SCRIPTS_DIR="$base/profiles/current/scripts"
venv/bin/python -B -m app.cache list
venv/bin/python -B -m app.cache reset "$key"
venv/bin/python -B -m app.cache reset "$key" --apply "$token"
```

Use a key from candidates and the exact preview token. Listing scans metadata for logical bytes under deployment and Heavy exclusion. Current, previous, retained and assigned profiles protect every possible overlay of the same namespace and image, including after approval loss. Busy, stopped with retained binds, pending or uncertain use prevents retirement. Apply repeats inventory and vacancy checks and atomically moves one inactive unreferenced root to `reset-<key>.<token>`. This invalidates reuse without freeing disk space. Re-list after interruption. No automatic cleanup. Deletion needs separate AC13 authority.

Trial packaging and installed vLLM admission independently check the generated PLE flag. Only composed launches may carry --engram-config. It must occur once with exactly one canonical JSON word from {"cpu_offload":false}, {"cpu_offload":true}, {"checkpoint_mapped":true} or {"disk_offload":true}. Empty, aliased, repeated or competing settings refuse. The sole legacy exception requires explicit VLLM_PLE_CPU_OFFLOAD=1 without a native selector, the three read-only overlay targets for worker.py, ple_layer.py and connector.py, and a single ple mount at the declared VLLM_PLE_QUANT_DIR. Forwarding the selector is forbidden. Installed admission verifies single-file overlay bindings and a PLE directory against approved evidence. The Agent adds no selector on omission. A validated command proves the requested selection only. Physical placement requires separate evidence.

Every composed vLLM start requires complete memory protection with integer zero grace. The Spec model must match approved upstream evidence. Context and sequence limits must match the invocation. Fixed flags cannot override GMU, KV bytes or GPU block count. Only plain launches return `None` from a successful precheck. Historical assignments remain identifiable and stoppable. Restart requires current admission.

Precheck estimates with Linux MemTotal and MemAvailable in MiB and the approved GMU. Explicit GMU above total minus 26 GiB warns. The KV minimum, configured host reserve of 16–26 GiB above the cap and available memory covering the cap plus at least 4 GiB of configured headroom are hard constraints. Start reads fresh facts under both locks before reclaiming an inactive container and again at final admission. Plain scripts run under the same Bash mediation as productive starts. Composed launches build the local daemon command from approved material, never execute the preview and require 0.0.0.0 on the placed port. Both inject the verified session and bundle labels. Start verifies the detached full ID, name, lifecycle, profile, revision, image and labels before returning STARTED.

Composed dispatch checks the complete plan before spawning the independent supervisor. It binds an operation-specific abstract Unix socket and publishes a valid first MemAvailable and MemFree reading before starting Docker with equal memory and swap caps. The supervisor and launch client inherit both D6 descriptors through client completion, including after caller loss. The caller reports an unresolved outcome at 120 seconds independently of model readiness. No replay. A late receipt still requires a strict full ID. A failed client or unusable receipt leaves dispatch unresolved. Sampling continues without inferring an ID, even after pressure returns to normal. Only proven non-dispatch permits an abort.

The sampler runs from zero grace on the policy clock. Separate workers handle Docker receipt, inspection and intervention. Independent consecutive counters track low available memory and low free memory combined with limited available memory. A missed full interval of progress (two periods since the last sample), failed reading, sustained pressure or verification failure latches a fault. STARTED requires a second sample, verified live ownership including image, revision and Trial labels, actual caps and fresh instance-bound progress. Reattachment repeats the ownership, cap and progress checks. A fault or lost proof prevents certification.

On a fault with a known ID, the supervisor reacquires both locks and checks ownership and conflicting names immediately before one stop by full ID, bounded to 120 seconds. Lock contention defers verification. A timeout before stop issuance allows fresh verification under both locks after at least one second, up to three verification timeouts. An ownership conflict or possible stop issuance ends retries. Neither an acknowledgement nor a timeout proves exit. Uncertain ownership never licenses a name-based stop. Exact operator stop remains independent of guard evidence.

The Agent atomically replaces one bounded `config/.trial-guard.json` snapshot per installation. It records monotonic milliseconds, latest sample and count, trigger readings, intervention and outcome. Fresh progress requires a live operation socket, a separate health socket, matching identity and a fault-free sample younger than two policy periods. A trip closes the health socket even if the snapshot cannot be replaced. The operation socket remains live for exclusion. The diagnostic survives Agent restart and never establishes vacancy. All installed starts require a fresh complete Device survey under both locks. After supervision, require the previous operation to end and fresh memory outside both pressure conditions. Trial estimates leave recovery evidence unchanged. Final admission checks recovery again before dispatch. Missing receipt or corrupt evidence can require manual recovery. Host starvation, supervisor loss and a blocked daemon can prevent intervention. D6 retains the risk of a late invisible daemon effect after all capable clients die. No automatic restart.

For a composed Trial, deploy must independently bind the current Device, slot root and complete assignment (including generation, session, bundle, expected launch, profile ID and revision) to the approved argv, model pin, original container map and installed launch ID and evidence. Use the exact generated Spec bytes as the intake configuration. The Spec carries the model, image and composition. The upstream revision and original mappings come from the trusted deployment for that exact bundle. No script parsing or request-supplied evidence. Under Device exclusion the Agent resolves the requested command, compares these bindings and the assigned manifest documents, and shares the installed mount checks with deploy. Only mount roots or single-file mounts are probed. Deploy owns coverage and invalidation, including aliases. Only the private deployment exchange accepts EC approval. Missing evidence refuses. The isolated preview path always refuses execution. Selection never assigns a Trial or qualifies a launch.

**Local survey** (`app.platform.linux.container_inspector.observe_heavy`). Under the existing Device exclusion, both namespaces use fresh readings for the approved local slot. The result binds the Device, trusted root and one-use survey challenge. The Docker endpoint is fixed to `unix:///var/run/docker.sock`. No caller context, hostname inference or reporting identity authorizes that binding.

- Two full-ID `docker ps --all --no-trunc` readings must agree on membership and state. Between them one formatted container inspect covers every ID exactly once when nonempty. Only lifecycle, restart policy, runtime, privilege, exposure and presence of generated profile or Trial labels matter for admission. Names never prove vacancy. Missing, duplicate, inconsistent, transient or unsupported evidence refuses.
- Profile labels, GPU exposure, privilege and nonstandard runtimes flag potential Heavy work. A mount alone does not. Running, paused, restarting or restartable conflicts refuse. Created, dead and exited containers require PID zero, matching dead status, no running, paused or restarting flag and no potential Heavy restart. Bind a collision before the survey and verify its identity and state again immediately before removal.
- Require an inactive/dead or absent Ollama unit with explicit empty systemd Job. Active service occupies the Device even without models. Never displace it or inspect its executable. Only independently identified unrelated GPU clients (trusted host `/usr/bin/ffmpeg`) can coexist. Other clients, inaccessible process evidence, probe failures, malformed or excessive output refuse. One eight-second survey budget, 128 containers and compute rows, 32 KiB per command. No raw evidence in refusal details or logs.
- Coverage is limited to this Linux Agent's local daemon, local Ollama service and NVIDIA-visible compute clients. The trusted local Device binding, a single daemon and visibility of all applicable workloads are deployment preconditions. Additional daemons, hidden or unmanaged launchers and changes outside exclusion are unproven. Do not use this survey to authorize such a deployment. A survey alone cannot settle a dispatch.

Use summary() for the internal snapshot and lookup() with exact session, bundle, canonical profile ID and optional lifecycle script name for verified bytes. Missing or corrupt state raises. Neither operation scans production or resolves aliases. ASSIGNED is unobserved and grants no execution, READY or qualification. Expected launch identity is distinct from a measured AssessmentSubject. Live Device and release qualification remain pending.

## External asset expectations v1

deploy/manifests.py owns the closed JSON format. The SHA256 covers compact key-sorted UTF-8 JSON without trailing newline or self digest. Use version 1, mount_key, kind, sources (source identifier to full lowercase Git commit), recipe_sha256 (null only for direct single-source material, otherwise a pinned derivation including parameters), and members sorted strictly by relative path. Each member has path, length in bytes and sha256. Digests include the sha256: prefix. Portable paths use ASCII letters, digits, dot, underscore, hyphen and slash separators. These declarations cannot prove lineage or physical bytes. Both builders exclude local compositions independently of the preview marker.

### Local byte verification

Pass the same validated `composition` and `container` from the launch flags to `deploy.build.provision_local_assets`, plus an independent upstream pair (model ID, immutable revision). A local locator with revision omitted must match the sole model_view target. An upstream invocation with revision included requires no model_view and an explicit HF_HOME matching a read-only cache target. Inherited or competing cache selectors refuse. Only the serving mount can satisfy the model pin. Conflicting revisions for that model refuse before publication.

Use the returned mounts only inside the provisioning context. Supply one LocalAsset per key with canonical manifest bytes, absolute source path, independent source pins, exact recipe bytes including parameters (None only for direct material) and expected directory boolean. A single overlay or config file must match its sole member name. Directory inputs must be closed trees of independent regular files. Resolve cache links separately. Matching pins and recipe hashes cannot establish lineage or prove recipe execution.

Supply existing absolute agent_root and profiles_root and a separate trusted local store. The publisher controls the store and its ancestors, excludes other writers and treats published objects as immutable. Use stable file identities and atomic no-replace directory rename (Windows or Linux renameat2). Each object binds file or directory shape and the full manifest digest, independent of sibling mounts and runtime parameters. Ordinary hits verify stored membership and bytes without reading unused sources. Misses copy and hash once, then verify staged bytes. Concurrent losers verify the winner. Only the complete tuple yielded inside the context admits local use. Completed objects may survive a refused set. Private .stage- trees are never selected.

Direct references and skipping stored payload reads require an independent deploy authority that binds the canonical expectations and provenance to the exact root, ancestry, paths, shape and verified bytes and prevents mutation or substitution until context exit. Stale evidence refuses the set. No provider is enabled. Paths, metadata, revisions and read-only binds convey no trust. No migration, pruning, crash-durability guarantee, permission enforcement, Device readiness, activation or launch admission.

### Installed assets on a trusted administered host

Choose `deploy.build.intake_installed_assets` explicitly for in-place reuse. Strict publication above remains separate. Supply the validated v1 composition and container, independent upstream pair, digest-pinned image, exact nonempty runtime configuration bytes and LocalAsset inputs. Approve source pins, derivation evidence, recipe and canonical manifest independently of installed content. A local digest alone cannot establish origin or recipe execution. Supply approved absolute directory roots per key, including any shared blob roots. The original source must match the read-only mapping (local drive D: represented as /D for Windows checks). At intake and approval match the declared inventory to the sole serving view or to HF_HOME/hub/models--<owner>--<model>/snapshots/<revision>. Ignore unrelated HF entries. Recheck nested member visibility and lengths even when reusing payload coverage. Hardlinks are allowed. Model links must reach regular files within approved roots as mounted. Relative links stay inside the bind. Absolute paths require the same visible mapping. Snapshot links must reach that repository's blobs. A host-only blob root cannot supply container access. No copy, generated view or publication fallback.

For in-memory use keep the complete returned launch under trusted caller control. Supply still-valid InstalledEvidence by mount key on later intake. Never accept coverage from the asset itself. A different manifest, location, shape or root approval invalidates that component. For a declared local change withdraw the affected coverage before intake, including aliases. Missing coverage costs one length and SHA-256 pass per uncovered member. An image or configuration change requires qualification of the new launch ID even when all asset evidence is reusable.

Pass the independently qualified result and current bindings to `check_installed_start`. It compares settings and checks the complete original mount set, root availability, containment and type only. No member scan, payload hashing, ongoing monitoring or exit check. Undeclared changes can go undetected. The caller owns invalidation, provenance and qualification. This local check neither observes a running container nor authorizes Device execution.

### Saved Trial operator command

Use the active marked Production operator shell with its root Python, configured instance and installed matching Agent. These are alternative operations. Stop the current workload in Workbench before switching. Use the provisioned binding name in place of `spark`.

```powershell
python -m os_organism.EC.device_agents.deploy trial readback --target spark
python -m os_organism.EC.device_agents.deploy trial assign --target spark --profile $profileId --approval $file --sha256 $pin --generation $generation
python -m os_organism.EC.device_agents.deploy trial assign --target spark --profile $profileId --approval $file --sha256 $pin --initialize
python -m os_organism.EC.device_agents.deploy trial clear --target spark --generation $generation --session $session
```

Readback prints state, generation, session and revision. Use the exact generation for EMPTY. For replacement add `--session $session` to assign. Clear requires both identifiers. Only for a known pristine Device use `--initialize` instead of generation and session. This checks inputs before initialization, reports the EMPTY result separately and then attempts assignment once. Failed reads never select this option. Add `--changed /absolute/device/path` for each known change on assign or clear. No automatic repair, launch, stop or refresh. After verified assignment refresh Workbench and start explicitly.

**Approval input.** Supply a trusted regular, unlinked MainHost file outside the candidate folder, up to 8 MiB of UTF-8 JSON, and the independently approved lowercase SHA256 of its exact bytes. Keep it stable through the operation. The operator verifies these inputs independently of the candidate and display. A hash obtained from an unreviewed file grants no approval. The file has exactly these fields.

| Field | Approved value |
|---|---|
| `target`, `device`, `device_id`, `client_id` | Deployment name, descriptor device, provisioned hardware ID and placement client |
| `runtime`, `profile`, `revision` | Runtime, exact saved runtime_profile_id and full EC profile_revision binding generator inputs including port, container and lifecycle scripts |
| `image`, `upstream`, `budget` | Exact projected repository image including digest and any placement tag, array of model ID and pinned model revision, numeric default KV budget without overrides |
| `expected_launch` | Required for composed approvals only. Independently review the generated files at the placed port and pin their complete filename and byte content ID (single-row local composition dry-run profile_bundle_id). Earlier approval files cannot authorize the changed listener. |
| `inputs` | Empty object for plain launches. Otherwise one entry per composition mount_key, with exactly the six fields below |

Each entry has `manifest` (the complete v1 JSON object), `sources` (independent pinned source map), `recipe_hex` (recipe bytes in hex or null when absent), `directory` (boolean), `source` (exact Device POSIX source) and `roots` (nonempty list of approved absolute Device roots). Match the serving model pin on the model view or explicit HF_HOME cache. The host verifies these small inputs and read-only placement without opening Device assets. The installed Agent verifies coverage and physical containment. Never put credentials, raw commands, orders or packages in the file.

The release's isolated Assessment interpreter reads the canonical set and returns only the selected projection and binding evidence. EC runs unpersisted intake, dry-runs and stages one row, checks the exact generated files, resolves the default command offline and packages the Trial with composition barriers intact. It rechecks the full input set and approval before mutation. Neither the Registry nor the Assessment DB or display is updated.

**Outcomes.** 0 verified, 1 unconfirmed or invalid input, 2 usage, 3 Production refusal, 16 unknown outcome, 17 deployment busy, 18 initialized but assignment unconfirmed, 130 interrupted. On 16 or interruption use explicit readback on the original target before new intent. An initialization line proves only EMPTY at that point. After any partial result read back before deciding again. Never delete the pending marker or automatically replay.

### Installed Trial deployment (1.0.26)

The private synchronous MainHost functions are `deploy._trial.readback()` and `deploy._trial.transition(order, package=None)`. Both return the exact verified summary as a dictionary. Only the EC operator command above drives deployment. No HTTP entry point exists. Only explicit initialize skips prior readback. For assign (including replacement) or clear, supply the independently approved predecessor. EC reads it again on the authenticated target under `single_flight` and requires exact equality. Every assignment changes the session even if the package is identical.

EC checks active Production and marked state before binding or contact and revalidates through commit. Exactly one provisioned binding must match the configured Agent HTTP host on port 8000 (case-insensitive hostname or equal IP literal, no DNS equivalence). Use the same SSH and service account. Preprovision the trusted host key in the Windows operator's `~/.ssh/known_hosts` and noninteractive login. System OpenSSH ignores host configuration, disables prompts and requires strict verification. The authenticated account, provisioned Device/client and installed profile client must agree. Reporting identity can expose a contradiction but grants no authority. EC derives the full Agent payload from the local release inputs to `build_bundle`. The receiver verifies the active manifest and actual installed bytes. No candidate, display list, `local` token or caller flag can supply deployment authority.

The SSH command is fixed. The active Agent interpreter runs a private bridge to `app.core._trial_deploy._receive(binding, order, raw)` or `_readback(binding, release)`. Frames have a four-byte big-endian length. Send binding, full payload ID, account and order (zero length selects readback), then package for a transition (zero length if absent). No data is interpolated into shell text. The bridge monitors disconnect, limits intake to one hour and closes the generator on failure. EC bounds output frames to 64 KiB and rejects trailing bytes or unsuccessful SSH termination.

Use compact sorted ASCII JSON bytes with no duplicate keys or nonfinite numbers. The binding (4 KiB) has `device_id` and `client_id`. The order (32 MiB) has `target` equal to that binding, `release` equal to the full Agent payload ID, `operation` (initialize, assign or clear), `previous` (exact returned summary including generation and session, null only on pristine initialization), `changed` (absolute paths), `bundle` and `launch`. Only assign takes a separately supplied package of up to 32 MiB, approved bundle SHA256 and launch. Otherwise all three are absent (null). Initialize requires an empty change list.

Independently approve launch fields `device, profile, revision, expected_launch, image, argv, budget, assets`. The operator CLI requires the numeric default KV budget and forwards that number. The private launch order also accepts `null` to select the default budget. Use `null` for inapplicable assets. For composition supply `inputs, container, upstream, qualified_launch` as in durable intake below. Each mount input has canonical manifest text, absolute source, sources, recipe_hex (nullable), directory flag and roots list. The order digest binds all these inputs. Never construct approval by echoing a candidate.

Drive under `contextlib.closing` with bounded transport waits. Use next then send for prepare and commit. Each challenge binds a fresh nonce, phase, deployment (target, release and SHA256 of order bytes), previous and proposed summaries. After independent validation return exactly `{"authorize":<challenge>,"former":null}` for a pristine or empty predecessor. For an assigned predecessor replace null with exactly `{"generation":<prior generation>,"session":<prior session>}` from independent readback. Reject legacy runtime or Router assertions. Each reply is bounded to 64 KiB and 30 seconds. Intake lies between windows. Only the Agent proves physical vacancy. Assignment neither contacts the Router nor establishes attachment state.

Both locks span staging, intake, fresh surveys and commit. The bounded snapshot may hold the current approval and one staged successor. Only the committed generation selects an approval. Failure may leave unreachable objects or verified coverage. Withdrawal is permanent until reverification. Before sending commit EC flushes `deploy-locks/trial.pending` on the state root. On an uncertain reply it attempts one authenticated readback under the same host exclusion. Only exact proposal equality establishes success. Exact prior means no pointer change, even though withdrawals can persist. Otherwise `OutcomeUnknown` leaves the marker blocking further transitions. Use explicit `readback()` with the original binding, endpoint, Agent payload and unchanged SSH trust file to resolve it. A damaged marker or failed pristine read requires administrative review. Never replay automatically or infer pristine state from failure. Resolve a stranded writer or partial initialization administratively under exclusion. Assignment remains unobserved. Neither productive pointer moves.

### Durable Trial reuse on the same trusted host

Only isolated local deploy fixtures call `deploy.build.approve_trial_assets` under the existing TrialSlot Device exclusion with independent stopped/free observation. Supply a fresh independently approved complete assignment, argv, qualified launch ID and all intake expectations above. The generated Spec must match the approved configuration bytes. Neither the request, preview, payload nor a digest supplies approval. Changing runtime settings requires new qualification. Clear or reassignment changes the generation and invalidates approval even for identical bytes.

### Device weight provisioning (D12 B, Agent 1.0.39)

After slot initialization, trusted Device deployment code calls app.core._trial_deploy.provision_weights with authenticated binding bytes and the active release under both locks and a fresh vacancy survey. An EMPTY slot suffices. No Trial order or candidate grants inventory authority. Productive packaging and handoff remain separate.

Supply independent origin, upstream pair, source pins, applicable recipe bytes, mount_key, kind (model_view, cache, ple or mtp), source Path, approved roots, a single read-only container mapping and sorted inventory. Each app.core._asset_intake.InventoryMember declares the relative path, length, approved resolved target Path, data_only_weight Boolean and independent SHA-256 or None. Only administratively identified data-only weights may have gaps. Never infer eligibility or provenance from a filename, size, HF blob name or manifest. Include configuration with independent hashes. The pinned snapshot and its links must work as mounted.

The required review callback receives missing names, planned paths and total bytes before payload reads. Only literal True continues. Provisioning hashes gaps once before returning the D4 v1 digest and canonical JSON. Use that manifest in a separately qualified assignment. Same-size damage can escape detection. On suspicion or explicit request use verify=True to withdraw affected reuse and approval and read all weights in this inventory against available expectations. Declare replacements via changed before reuse.

The private .weights v1 index distinguishes trusted source digests, local baselines and verified matches against independent digests. A baseline proves no upstream authenticity. Reuse binds exact member, origin, pins, recipe, roots, location and actual target. Runtime changes require fresh qualification. Code, overlays, scripts and configuration retain content checks. The local in-memory helper can consult an isolated slot instead of caller-held coverage. Only local content checks earn legacy coverage.

For PLE and MTP, supply the component's own pinned sources and applicable recipe. The model need not be a source. Provisioning with the component pin or the launch upstream uses the same component evidence. A contradictory revision for a named source refuses. Model views and HF snapshots still require the exact serving pin. A runtime change requires fresh generation approval even when every shard is covered.

Under Device exclusion, provisioning and intake compare touched paths with prior targets and approved member lengths. Confirmed drift retires both snapshots before alias resolution and republication. Revoke affected launch approvals and retain independently valid coverage when the affected set is known. A rejected proposal against intact assets alone does not invalidate them. Restart reads the current generation approval and mount roots without scanning members.

Publish .weights against the staged .installed file identity before committing .installed. Withdraw legacy authority first and invalidate aliases across both formats. A missing alias without a saved identity forfeits all reuse. Interrupted publication or a legacy rewrite can lose reuse. An unmatched pair grants no weight shortcut. Legacy readers and startup ignore .weights. Neither format converts the other.

Keep the trusted private slot separate from assets. Deploy atomically replaces the bounded 32 MiB `.installed` snapshot. Its checksum detects damage. The private layout and sole trusted writer establish authority. The Agent reads only the compact approval and checks snapshot integrity without decoding the deploy member index. The index retains coverage across assignments by exact manifest, location, shape and approved roots within one Device and slot. No historical fallback.

Declare affected absolute local paths in `changed` under administrative exclusion before reuse. Deploy withdraws matching names, resolved targets and saved file identities across all components before rehashing uncovered members. Interruption can lose reuse. Retry incomplete declarations before allowing any start. Undeclared changes, external rollback of trusted state and power-loss durability are outside this contract. There is no watcher, payload publication or execution path.
