# Device Agent — Fact Sheet

**What:** Identity-neutral FastAPI agent living on internal device-clients (TA §3a). Serves LLM-runtime lifecycle (profile exec, container inspect, Ollama service toggle) to S2 over HTTP. One codebase for all devices; per-device identity is provisioned data, never code.

## Structure (three-level model)
| Level | Path | Content |
|---|---|---|
| 1 Code | `app/` | platform-neutral core; `app/platform/linux/` = seam (service_manager: systemctl; container_inspector: docker CLI; injectable runners). Seam lives UNDER `app/` — deployed launch `uvicorn app.main:app` makes every agent-root sibling a top-level package (a sibling `platform/` would shadow stdlib). Guards: bundle-root-purity + launch-sim tests. |
| 2 Target type | `targets/dgx_spark/` | `manifest.yaml` only (platform/arch/port/layout/prereqs — NO hosts/users). There are no checked-in `specs/` or `scripts/`: Specs and lifecycle scripts are GENERATED from Registry rows, so a hand-maintained copy could only drift from its own source of truth. The dev fallback for `OS_ORGANISM_SPECS_DIR` is `os_organism/var/dev-release`, which a developer fills with `registry.cli generate --out`. Spec→script link = spec's `exec_template.script_name` (authoritative, NOT name-derived). |
| 3 Identity | `deployment_targets.yaml` on the state root (`paths.data_dir`; operator state outside the worktree, never on this package root) | deploy-time inputs per machine. Template: `deploy/deployment_targets.yaml.template`. Runtime identity truth = `identity.json` on device (bootstrap-written, `/info`-reported, **never authz input** — D-8 fence). |

`deploy/` = CLI (build/deploy/bootstrap, ops, binding, unit template, `remote/activate.sh` + `remote/bundle_verify.py`). `tests/` in suite; tests marked `tier_b` (shape or format only, no consequential fault) run only in the T3 full run, T1/T2 plans deselect them. Device scripts are tested by **running them on Linux under WSL** (`tests/device_sim/`, driven by `test_activate_profiles.py`): Git Bash has no `flock` and turns `ln -s` into a copy, so `[[ -L ]]` is false there and the whole current/previous mechanism would pass vacuously. The module skips when WSL is absent rather than pretending. Exactly one win32 skip remains — `test_exec_script_executes_a_real_script_posix`, which runs an actual `#!` script; every other exec-script case is platform-neutral through the runner seam.

## API
`/health` (liveness: status, version = `app.__version__`, specs_path, specs_count) · `/info` (inventory, **10** nullable fields from three sources: release-manifest code-adjacent, profile-manifest at parent of `OS_ORGANISM_SCRIPTS_DIR`, identity at `OS_ORGANISM_IDENTITY_FILE`). `profile_bundle_id` (agent ≥ 1.0.8) is the profile release's content identity and is what a profiles-only activation is verified against; `null` means the release predates the field, which the probe reads as *cannot verify*, never as a mismatch · `/resolve` (qualified launch contract below) · `/profiles` (installed-profile inventory below, agent ≥ 1.0.10) · `/report-failure` (classification + Capability Store) · `/runtime/*` (script execution, container status, workload observation, Ollama lifecycle).

## Physical runtime observation contract
`GET /runtime/workload/{name}/observation` → `RuntimeObservation`: the device-neutral, typed observation a reconciler is allowed to act on. Always HTTP 200 — an inability to observe is reported *inside* the contract, never as a transport error.

| Field | Meaning |
|---|---|
| `workload_name` | name the observation was requested for |
| `presence` | `ALIVE` \| `ABSENT` \| `INDETERMINATE` |
| `instance_id` | opaque incarnation identity, present **iff** `ALIVE`; exact-comparison only, differs after a recreate |
| `artifact_id` | content-addressed identity of what the incarnation was created from, present **iff** `ALIVE` (agent ≥ **1.0.9**); exact-comparison only, survives a recreate and changes on a rebuild. Docker adapter supplies `{{.Image}}` (`sha256:…`); no repo-digest lookup |
| `readiness` | `READY` \| `NOT_READY` \| `INDETERMINATE` — **independent axis, never derived from presence** |
| `physical_evidence` | `{facts: {str: str}, diagnostic: str?}`; `diagnostic` is always set when `INDETERMINATE` |
| `host_facts` | `{driver_version, kernel}`, each `{value, source, unavailable_reason}` (agent ≥ **1.0.12**): GPU driver and running kernel of the **host**, reported whatever the presence verdict |
| `observed_at` | ISO-8601 UTC instant the probe returned |

**Host facts.** `app/platform/linux/host_facts.py` reads both **once per agent process**, in a background thread started by the app lifespan (`start_reading`); the route only reports that reading (`current_host_facts`) and never waits for it, so a multi-second `nvidia-smi` can never sit between the Router's reconciler and its observation timeout. Both change only with a reboot, so a failed read stays failed until the agent restarts. Sources: `driver_version` ← `nvidia-smi --query-gpu=driver_version --format=csv,noheader` (5 s timeout; one value across all GPU lines, more than one distinct value is unavailable, never picked); `kernel` ← `os.uname().release` (`uname -r`). Every failure (timeout, not executable, non-zero exit, empty output, no `uname`) and the window before the start-up read finishes yield `value: null` plus an `unavailable_reason`; the observation call itself never fails for it. **Guard:** `HostFact` counts a value only when `value` and `source` were **supplied** (`model_fields_set`, non-blank) without an unavailable reason — a defaulted or source-less value is unavailable — and `RuntimeObservation` counts an identity only when it was supplied. The Router mirrors `HostFact`/`HostFacts` field for field (`router/core/_observation.py`); an older agent's payload without `host_facts` parses with both unavailable and leaves presence and identities untouched. Consumer: Assessment `subject_probe` (Subject facts `driver_version`, `kernel`).

Field names and enum values carry **no** runtime-technology vocabulary; the Docker adapter stops at `app/platform/linux/container_inspector.observe_container`, which probes `{{.State.Running}}|{{.Id}}|{{.Image}}` in **one** call (liveness and both identities must come from the same observation; a second inspect could describe a different incarnation). Docker outcome → presence:

| docker inspect outcome | presence | `instance_id` / `artifact_id` |
|---|---|---|
| exit 0, `true\|<id>\|<image>` | `ALIVE` | full 64-hex `.Id` / `.Image` |
| exit 0, `true\|\|<image>` (no id) | `INDETERMINATE` | — |
| exit 0, `true\|<id>\|` (no image) | `INDETERMINATE` | — |
| exit 0, `false\|…` | `ABSENT` | — |
| exit 0, unreadable running token | `INDETERMINATE` | — |
| exit 0, field count ≠ 3 (incl. a two-field `true\|<id>` line) | `INDETERMINATE`, never `ABSENT` | — |
| exit ≠ 0, "no such object/container" | `ABSENT` | — |
| exit ≠ 0, any other error (daemon down, denied) | `INDETERMINATE` | — |
| timeout / runner raised | `INDETERMINATE` | — |

Two invariants carry the contract: **absence is never inferred from failure** (only a successful inspect, or docker's own proof of non-existence, yields `ABSENT`), and **`ALIVE` without its identities is `INDETERMINATE`** — a name or a port survives a recreate and is therefore never an identity. The latter is enforced structurally in the model on both ends of the wire (demote, never raise), with one deliberate asymmetry on the Router: an `artifact_id` the agent never sent is an older agent, not a broken observation, so it leaves presence untouched, while an `artifact_id` sent blank still demotes. Readiness has no probe yet and is always `INDETERMINATE`.

`GET /runtime/container/{name}/running` (bool) has **no** Router client: the Router's health-poll alive-guard and its startup reconciliation both read the observation endpoint above. The route is kept unchanged. It is **not** a legal reconciliation observer: it cannot express uncertainty and carries no incarnation identity.

## Script execution seam
`POST /runtime/exec-script` runs a bundle script through the module-level `SCRIPT_RUNNER` (`app/api/runtime.py`), defaulting to `subprocess.run`, with `EXEC_SCRIPT_TIMEOUT_SEC = 120`; argv is `[<path resolved inside SCRIPTS_DIR>, *request.argv]`, `capture_output=True`, `text=True`, `shell=False` (IC-4). The seam is the module attribute rather than a handler default, because an extra handler argument would be parsed by FastAPI as a request parameter. Production behaviour is unchanged by its presence; a test displaces the attribute and exercises the whole route — script resolution, argv, response mapping — on any platform. Response: `{returncode, stdout, stderr, timed_out}`; a non-zero exit is a normal 200 body with `timed_out: false`. **Timeout:** the script is killed after `EXEC_SCRIPT_TIMEOUT_SEC` and the route answers HTTP 200 `{returncode: -1, stdout, stderr, timed_out: true}`, the captured output decoded from the bytes `TimeoutExpired` carries. The script's Docker effect may already have happened, so the caller observes the workload instead of treating the timeout as a failure. A process that cannot be launched at all (`OSError`) has **no** handler: the exception propagates and the caller receives 500, which is a different fact from "the script ran and failed".

## Failure report and Capability Store
`POST /report-failure` (`app/api/failure.py`): spec → `docker inspect` → logs head/tail → `classify_failure` → Capability Store upsert. It **never removes a container**; `container_removed` stays in the response and is always `false`. An exited container is left for inspection, and the profile's next start removes it: every generated start script begins with `docker rm -f "$CONTAINER_NAME"`. `UNKNOWN_CRASH` is classified but not stored; a container that does not exist → `ok: false`, nothing stored.

**Classifier** (`app/core/classifier.py`), priority `NO_ATTENTION_BACKEND` (HARD) → `INVALID_FLAG_OR_VALUE` (HARD) → `OOM_KILLED` (SOFT; docker OOMKilled flag or a log phrase) → `UNKNOWN_CRASH` (SOFT). Matching is line by line, head then tail, after ANSI escapes are stripped. A line's level is read from `LEVEL MM-DD HH:MM:SS` after an optional `(… pid=N)` prefix. The two HARD searches skip INFO and DEBUG lines, because vLLM logs its chosen attention backend at INFO on every healthy start; a line with no recognisable level is always considered, since a bare `ValueError: …` is how the genuine failure appears. OOM and generic evidence skip no line. Needles are specific phrases ("no valid attention backend", the kv-cache phrases, "cuda out of memory", …); bare "attention backend" and "oom" are not needles. `matched_pattern` is the needle found on the evidence line, and the evidence is that line, ANSI-free, capped at 500 chars.

**Store** (`app/core/capability_store.py`): `~/.cache/os_organism/capabilities/capability_store.json`, atomic JSON writes. At Agent start `lifespan` runs `purge_false_attention_entries()` once: entries with signature `NO_ATTENTION_BACKEND` and `matched_pattern` "attention backend" are removed, and the file's original bytes are kept once as `capability_store.json.bak-bl174` beside it. A missing, unreadable or unexpected file is left untouched — never rewritten as an empty store. The removed count is logged at INFO.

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
minimum/clamp/warning semantics.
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

## Installed-profile inventory (`GET /profiles`)

Answers one question: **which profiles could this agent launch from what it holds right now, and at which revision.** Read-only, no side effects, **always HTTP 200** — an agent that holds nothing, or cannot tell what it holds, is answering the question rather than failing to, and those answers belong in the body where a caller can read them.

```json
{"profile_bundle_id": "sha256…|null", "inventory_complete": true,
 "profiles": [{"profile_id": "…", "profile_revision": "…|null"}],
 "issues":   [{"code": "…", "spec_file": "…", "profile_id": "…|null"}]}
```

**Enumeration.** Every `*.yaml` under `OS_ORGANISM_SPECS_DIR` is listed directly and in sorted order, and each file is classified exactly once — one entry, or one issue. It uses the resolver's own reading (`spec_loader.read_spec_file`) and the resolver's own launch-contract check (`_validate_spec`): no second parser, no weaker validation, so a profile is reported as launchable only if `/resolve` would agree. It is emphatically **not** built on `load_spec`'s alias scan, which exists to find one named profile and walks past whatever it cannot parse — an enumerator that skipped would report a short list as a complete one.

**Identity.** `profile_id` is the canonical `profile.id` from inside the Spec, never the file stem and never an alias. Profiles are ordered by it, so renaming files cannot move the answer. For generated Specs `profile.id` **is** the Registry `runtime_profile_id` verbatim (`generator/vllm.py:157`, `generator/tensorrt.py:175`), so the two systems share one vocabulary with nothing to map.

**Issue codes — closed set.** A caller branches on these values, never on log prose.

| Code | Means |
|---|---|
| `SPEC_UNREADABLE` | I/O or YAML error; the file could not be read or parsed |
| `SPEC_INVALID` | Fails `_validate_spec`, or carries no canonical `profile.id` |
| `DUPLICATE_PROFILE_ID` | Two or more files yield the same `profile.id`. **None** of them is reported as a profile and **all** of them are named — there is no arbitrary winner, because picking one would claim "installed" about content the agent cannot determine, by an order the filesystem happens to give |
| `INVENTORY_UNAVAILABLE` | The specs directory is missing or unlistable; `profiles` is `[]` |

**Fail-closed rule.** Any issue at all sets `inventory_complete: false`, and while it is false **a missing `profile_id` is NOT proof of absence** — only that this pass could not account for everything the device holds. A caller may read absence as absence only while `inventory_complete` is `true`. An empty directory with no issues is therefore a different answer from an unreadable one: the first says *none installed*, the second says *cannot tell*. No Spec is ever dropped without appearing in `issues`.

**Revision.** `profile_revision` is `metadata.profile_revision` reported verbatim. `null` means the agent cannot name the version it holds — the Spec states none, or states one that is not a string — and is **not** an issue: the profile is installed either way. Inventory integrity and revision verifiability are separate facts.

**Fence.** Observation only. Nothing in this response is an input to any permission, trust or admission decision, here or in any caller — the same D-8 fence `identity.json` carries. The response carries no runtime-technology vocabulary; it names profiles and revisions, not engines or containers.

## Env contract (bound by the systemd unit)
`OS_ORGANISM_SPECS_DIR` → `<profiles_root>/current/specs` · `OS_ORGANISM_SCRIPTS_DIR` → `<profiles_root>/current/scripts` · `OS_ORGANISM_IDENTITY_FILE` → `<agent_root>/config/identity.json`. Loop: `OS_ORGANISM_LOOP` (unit default `auto`; `EnvironmentFile=-<agent_root>/config/agent.env` override; ExecStart `--loop $OS_ORGANISM_LOOP`); `UnsetEnvironment=PYTHONASYNCIODEBUG`. Unit template: `deploy/templates/os-device-agent.service.template`. Dev default (env unset): `os_organism/var/dev-release` (gitignored; fill it with `registry.cli generate --out`) — there are no checked-in Specs.

## Versioning
Agent: SemVer `__version__` in `app/__init__.py` — **bump on any agent-code change**.

**Split identity.** Two independent content digests, so a profile change and an agent change move different values:

| Id | Over | Where |
|---|---|---|
| `profile_bundle_id` | full sha256 of the generated release: sorted relative paths + exact bytes | `profile-manifest.json`; also `ReleaseResult.profile_bundle_id` |
| `agent_payload_id` | full sha256 of the agent part's hashed manifest entries | `release-manifest.json` |
| `release_id` | `agent-<version>-<agent_payload_id[:12]>` — names the AGENT alone | dir/display name only |

Framing: each element contributes an 8-byte big-endian length before its bytes, so a path/content boundary cannot be forged by renaming a file. Empty release → sha256 of empty input, a real digest, never null. **Compare on the full digest from the manifest, never on `release_id`'s prefix.** `bundle_version` (`YYYY.MM.DD.N`) is metadata: a rebuild on another day moves it and leaves both identities where they were. `min_agent_version` (profile manifest) defaults to `1.0.8`; compared PARSED (packaging on Windows, dotted-int tuples in the dependency-free on-device verifier).

**In-tree version:** `app/__init__.py` `__version__ = "1.0.13"`. The profiles floor `DEFAULT_MIN_AGENT_VERSION` (`deploy/manifests.py:36`) is `1.0.8`, the first agent that reports `/info.profile_bundle_id`: a generated profile bundle needs an agent that can report the id its activation is verified by. Later agent versions (1.0.9 `artifact_id`, 1.0.10 `GET /profiles`, 1.0.11 unusable `docker` as a result, 1.0.12 `host_facts`, 1.0.13 level-aware classifier, start-up store purge, no container removal on a failure report, typed exec-script timeout) change nothing a profile bundle must contain, so a profiles-only bundle still runs on a 1.0.8 agent. A full bundle's floor is the agent it ships (`deploy/build.py:301`). `release_id = agent-<version>-<agent_payload_id[:12]>` (`deploy/build.py`).

**A version bump deploys nothing by itself.** An agent version reaches a device exclusively through the operator-invoked `deploy build --kind full` + `deploy deploy` path below: on the MainHost side `app.__version__` is read only by `deploy/build.py:15` → `build_bundle`, whose single production caller is the CLI (`deploy/__main__.py:34`). The automatic boot-campaign path (`bootstrap/campaign.py` → `python -m os_organism.EC.profiles reconcile --all --json` → `ops.deploy_profiles` → `build_profiles_bundle`) ships **profiles only** and never reads the agent version.

## Deploy channel (production operator shell)
Device mutation (`deploy`, `deploy-profiles`, `bootstrap`) runs **only from the production operator
shell** — the release interpreter of the active CURRENT with the instance dir, as
`tools/release/README.md` (Golden Path entries) defines it (`$GP` = `<ProdRoot>\current\.venv\Scripts\python.exe`,
`OS_ORGANISM_INSTANCE_DIR` = `<ProdRoot>\instance`, cwd outside every worktree). From any other root (a dev lane, a rehearsal or a materialized but
inactive release) these three refuse `NOT_PRODUCTION_ROOT`, exit 3, before the binding is read
(below). `generate` and `build` touch no device: in the production shell they read the productive
Registry (`<StateRoot>\registry`) and write to `<StateRoot>\dist`; in a lane they read
the lane's dev Registry and write to `<LaneRoot>\os_organism\var\data\dist`.
```powershell
# production operator shell (tools/release/README.md) -- $GP, OS_ORGANISM_INSTANCE_DIR, cwd set there
& $GP -m os_organism.EC.registry.cli generate --client <id> --out <release-dir>
& $GP -m os_organism.EC.device_agents.deploy build --kind full --target-type dgx_spark --profiles-dir <release-dir> --client-id <id> [--output <path>] [--bundle-version YYYY.MM.DD.N]
& $GP -m os_organism.EC.device_agents.deploy build --kind profiles --profiles-dir <release-dir> --client-id <id> [--output <path>]
& $GP -m os_organism.EC.device_agents.deploy deploy --target <target> --bundle <path>
curl http://<device-ip>:8000/info
```
- **Audit triad (productive deploy):** code origin = `<ProdRoot>\current` (`& $GP -c "import os_organism;print(os_organism.__file__)"`
  names the release, never a worktree) · mutation destination = the device named by the binding in
  `<StateRoot>\deployment_targets.yaml` · binding verified = `& $GP -m os_organism.persistence release-identity`
  ends `production=True`; anything else and the deploy refuses by itself.
- **Host-side invocation:** the canonical form is the direct interpreter call above.
  `uv run` is not part of the host path — `--locked` silently resyncs the `.venv`,
  and the `--frozen --no-sync` form is not canonical
  (`Epoptis/dependency_reporting/report.py:19`). Golden Path entries: `tools/release/README.md`.
- **Shared device, not isolation.** Only deploy and bootstrap are gated. Runtime
  start/stop/inventory against the shared device agent is not: a dev lane pointed at the same
  device can still affect productive workloads. Lane ports (18xxx/28xxx) separate MainHost
  services, never the device.
- **Bundle kinds:** `--kind full` = `agent/` + `profiles/` + activation tooling. `--kind profiles` = `profiles/` + activation tooling only — no agent payload, no agent version, `release_id` is `None`. Both carry the same `profile_bundle_id` for the same release. `--profiles-dir` and `--client-id` are required for both; `--target-type` only for `full`. An unrecognised file in the release dir refuses the build rather than being dropped. Flat release → `profiles/specs/` (`*.yaml` except `*.llmargs.yaml`) + `profiles/scripts/` (`*.sh` + `*.llmargs.yaml`); a TensorRT entry names its config in `ProfileEntry.config`.
- **Bundle output:** `--output` defaults to `<data_dir>\dist\bundle-<release_id>.tar.gz`, or `profiles-<client_id>-<profile_bundle_id[:12]>.tar.gz` for a profiles bundle (`build.py::_dist_dir` → `persistence.state_root.dist_dir()`): production `<StateRoot>\dist`, a dev lane `<LaneRoot>\os_organism\var\data\dist` (gitignored). Never inside a sealed release; `*.tar.gz` is ignored too for explicit outputs elsewhere.
- **Source provenance:** every bundle built from a git checkout records `source` in `release-manifest.json` — `branch`, full `commit`, `dirty`, `built_at` (UTC ISO). **Final deploys originate from verified `master`.** A build from a feature branch is a TEST deploy and is self-identifying through that block; a dirty worktree is allowed but sets `dirty=true` and prints a WARN. The field is additive-optional: a bundle without `source` stays valid, and a build where git provenance cannot be read (not a checkout, or the 30 s git read timed out) omits the block with a WARN rather than failing.
- **`~/.os_organism-deploy` is a machine-wide singleton** on the device: one deploy at a time, `SERIAL_GLOBAL`. The staging directory is shared and is wiped and re-unpacked by every deploy, so two overlapping deploys would delete each other's staged bundle mid-flight.
- **MainHost single-flight per target device.** `deploy/single_flight.py` serialises the whole dangerous sequence. Key = `<ssh_user>@<host>` — the account whose home holds the staging directory, because that account and nothing else determines which directory is contended; `device_id` would let two bindings for one host take two locks and still race. Lock file: `<active state root>/deploy-locks/<key>.<sha256[:12]>.lock`, on the state root so two worktrees of one repository contend on ONE file.
  - **Scope**: acquired **before the bundle build**, held through transfer, remote unpack and activation, released on success and on every failure path — and by the kernel if the holder dies. Not merely around activation: `ops._activate_remote_cmd` / `_profiles_remote_cmd` wipe `~/.os_organism-deploy/bundle` **before** `activate.sh` takes the device's own `flock`, so the destructive step sits outside the device lock and has to be covered here.
  - **All three staging entries take it**: `deploy_profiles` (profiles), `deploy` (full bundle) and `bootstrap` (provisioning + first deploy). They share one key, so a full deploy and a profiles reconcile on one device exclude each other.
  - **Non-blocking.** A second caller is refused and performs **no leg**: `ProfileDeployResult(status=DEPLOY_IN_PROGRESS, phase="lock")`, or process exit **17** for the two int-returning entries. 17 is outside `activate.sh`'s declared 10–16 range on purpose — those are the DEVICE's answers, and this one says the device was never asked. Distinct from `DEPLOYMENT_BUSY` (exit 12), which is the device declining after being asked.
  - **OS-released**: a byte-range lock on an open handle (`msvcrt.locking` on Windows, `fcntl.flock` elsewhere). No PID record, no timestamp, no stale-file heuristic — a crashed holder's lock is freed by the kernel. On Windows the release after a `TerminateProcess` can land milliseconds after `wait()` returns, because Windows closes a terminated process's handles asynchronously. `bootstrap/lock.py` is NOT reused: it is a holder record classified LIVE/STALE/UNKNOWN by psutil, and it carries one fixed meaning (the MainHost lifecycle mutation scope).
  - **Bounded claim.** This closes the staging race **for one MainHost**. Two different MainHosts, or a lock directory that is not shared, still race — nothing on the device enforces it. Two spellings of one host (a name and its IP, a short name and an FQDN) are two keys and do not exclude each other.
- **Binding loader search path:** `deploy/binding.py` resolves `deployment_targets.yaml` on the **configured state root** via `state_root.deployment_binding_path()` — it is operator state, not a source artifact. `_DEFAULT_BINDING_PATH` survives as a test override slot (`None` = ask the resolver). The template stays in `deploy/` as `deployment_targets.yaml.template`, named for what it becomes rather than for where it sits. `deploy/` runs on the MainHost only — the device bundle carries `app/` alone — so the state-root import never has to resolve on a device.
- **Enumeration:** `list_bindings(path=None)` returns every binding keyed by `client_id` (consumed by the `EC/profiles` reconciler/CLI). A duplicate `client_id` raises `BindingError` naming both targets rather than last-wins; entries are validated through the same path as `load_binding`.
- **Strict YAML on every deploy-side read.** `deployment_targets.yaml` and the target-type `manifest.yaml` (both in `binding.py`, plus the build's own manifest read in `build.py`) are parsed with duplicate mapping keys as an error. The binding file is keyed by TARGET NAME, and the `client_id` collision check above runs over the already-parsed mapping, so it cannot see a collision the parser resolved first: a target name written twice would take one whole deployment's host, user and identity with it. Two targets claiming one `client_id` is the `BindingError`; one target name written twice is a parse failure.
- **Production gate first.** `deploy`, `deploy-profiles` and `bootstrap` ask `binding.production_refusal()` before reading a binding (`deploy/__main__.py` `cmd_deploy`/`cmd_deploy_profiles`/`cmd_bootstrap`). Two questions, in order: `persistence.state_root.is_production_root` — off the active production release they print `refused: NOT_PRODUCTION_ROOT: …` — and `state_root.productive_root_problem` — production whose configured state root is absent, not a directory, without a marker of its own or with an invalid one (a check that raises included) prints `refused: UNMARKED_PRODUCTION_ROOT: <problem>; …` (BL-203 F203-08). Either way stderr, exit **3**, no binding read, no ssh, scp or Agent call. The profile reconciler's gate (`EC/profiles` `reconcile.production_refusal`) asks the same two questions. Nothing overrides it — no flag, no environment variable, no dry run. `build` touches no device and is not gated.
- `deploy` is non-interactive (ssh BatchMode); precondition on device: NOPASSWD sudo for `systemctl stop|start os-device-agent`, the only two verbs `activate.sh` runs. Nothing in `deploy/` installs that rule: bootstrap's preflight only reports whether passwordless sudo is present.
- `bootstrap --target <n> --bundle <b>`: one-time interactive provisioning, fail-closed steps — preflight (report-only), `<agent_root>/{releases,config}` + chown, `config/identity.json`, `config/agent.env` seeded `OS_ORGANISM_LOOP=auto` only if absent, unit install + `daemon-reload` + `enable`, first deploy. The target's `agent.port` (8000, `targets/dgx_spark/manifest.yaml`) must be free first; nothing checks it. **sudo over ssh needs `-t`.**
- On-target `activate.sh` **`--mode full`** (default; ships in every bundle, exit codes 0/10–16 in its header): flock, idempotent UNCHANGED short-circuit, hash+version validation (`bundle_verify.py`, stdlib-only), staged per-release venv via `uv python install --project` + `uv sync --locked --managed-python --no-build --no-dev` (the interpreter comes from the staged bundle's own `.python-version`; activate.sh carries no version literal), `UV_BIN` passed via `--uv-bin`, `UV_PROJECT_ENVIRONMENT=venv`, device-scoped `UV_CACHE_DIR`), atomic dual current/previous flip, `sudo systemctl start` then a health gate (`bundle_verify.py wait-health` polls `http://127.0.0.1:<port>/info` for HTTP 200; `HEALTH_TIMEOUT` env, default 60), dual rollback, first-deploy semantics, retention current+previous.
- On-target `activate.sh` **`--mode profiles`**: the same lock, stage,
  flip, previous and prune machinery over the profiles part alone. Requires
  `--bundle-id <profile_bundle_id>` and **refuses `--release-id`**. It touches nothing
  under `agent_current`, runs **no `uv sync`** and **no `systemctl`** — the unit points
  `OS_ORGANISM_SPECS_DIR`/`OS_ORGANISM_SCRIPTS_DIR` at `<profiles_root>/current/...`, so the
  symlink flip alone publishes new Specs to a running agent, without a restart. Gates read the **installed**
  agent (`$AGENT_ROOT/current/release-manifest.json` version vs the bundle's
  `min_agent_version`; the uv floor from the installed `pyproject.toml`, checked only when
  a `--uv-bin` is supplied), because the bundle carries no agent part.
- **Post-flip verification is through the live agent, and is tri-state.**
  `wait-info-bundle` polls `/info.profile_bundle_id` and `resolve-check` POSTs `/resolve`
  for every entry in the manifest. Pass → `ACTIVATED bundle=<id>`. A real disagreement
  (wrong id, or a profile the agent will not validate) → relink the previous release and
  exit **14 `ACTIVATION_FAILED_ROLLED_BACK`**. Could-not-ask (agent unreachable, or too old
  to report `profile_bundle_id` — the field arrives with Agent 1.0.8) → relink and exit
  **16 `ACTIVATION_UNVERIFIED`**. The split exists because "I could not check" and "I
  checked and it is wrong" are different facts; conflating them either rolls back a good
  release or keeps a bad one. `STATUS_MAP` in `deploy/ops.py` mirrors all seven codes.
- **Exact membership.** `verify-part --exact` (and `verify --profiles`) additionally fail
  on any file under the part that the manifest does not list, naming each offender. The
  listed-only walk cannot see an extra file, so without it a profile set that gained a
  stray artefact verifies clean. Used on the profiles idempotency short-circuit and on the
  stage-reuse path, so a staged release that gained a file is an `INTEGRITY_CONFLICT`
  rather than a silent reuse.
- **`deploy-profiles --target <t> --release <dir>`** (`ops.deploy_profiles`): builds a
  profiles-only bundle from a generated release and activates it. Three bounded legs —
  build (local), transfer, activate — and the outcome is always a `ProfileDeployResult`,
  never a traceback. `RemoteBudget` defaults: **transfer 60 s** (a profiles bundle is tens
  of KB, so a minute means a network fault, not slowness) and **activate 180 s** (no
  `uv sync` in this mode, so it sits far below the full deploy's 900 s).
- **Phase decides the class, not the symptom.** The same timeout means different things per
  leg: during transfer `activate.sh` provably never ran, so the device is untouched →
  `UNREACHABLE`; one leg later it provably did, so the outcome is genuinely unknown →
  `ACTIVATION_UNVERIFIED`. Exit codes map 10/11/14 → `INVALID_RELEASE_ROLLED_BACK`,
  12 → `DEPLOYMENT_BUSY`, 13/15 → `ROLLBACK_FAILED`, 16 → `ACTIVATION_UNVERIFIED`; an
  **undeclared** code is reported as `ACTIVATION_UNVERIFIED` naming itself rather than
  guessed into the nearest class. CLI exit codes: 0 ok/unchanged, 1 build refusal or unclassified fault, 2 usage, 3 binding or NOT_PRODUCTION_ROOT, 4 bootstrap
  step, 5 unreachable, 12 busy, 14 rolled back, 15 rollback failed, 16 unverified, 17 deploy in progress (MainHost lock).
- **Every remote leg is finite and checked.** The `scp` legs (deploy and bootstrap
  provisioning) are bounded by the transfer budget; `git` provenance reads are bounded at 30 s
  and a timeout drops the block rather than failing the build. Every bootstrap step
  **fails closed** (`BootstrapStepFailed`, exit 4; step 1's preflight findings are
  report-only, but the step itself must run),
  because every later step assumes the state an earlier one was supposed to establish.
- Rollback = redeploy the previous bundle (bidirectional flip).

## Dependency lock (uv)
`pyproject.toml` (direct deps + `requires-python=">=3.14,<3.15"` + `[tool.uv] required-version=">=0.12.17"` — a minimum, never an exact pin, because winget keeps uv current on the machine and reproducibility comes from `uv.lock`, not from the uv binary version, `package=false`) + `uv.lock` (universal — plain `uv lock`, carries linux-aarch64 cp314 wheels) + `.python-version=3.14.10` (exact pin). On-device install = `uv sync --locked --managed-python --no-build --no-dev`. Regeneration: edit `pyproject.toml` → `uv lock` → validate via the agent tests → commit. **A floor raise ships with the device update in the same wave.** The floor is the lock-writer ↔ installer coupling: raise `required-version` without raising uv on the device and the next activation refuses before it mutates anything — `bundle_verify.py check-uv-version` returns **1** for a real shortfall and **2** for an unreadable policy or unreadable uv, and `activate.sh` maps both to **`E_VALIDATION` (10)**. Raising uv on the device is an operator step (`uv self update`); nothing in the deploy path does it. The lock, not a live environment, is authoritative: an environment installed outside the lock accumulates packages nobody declared. No refresh cadence is defined: the lock moves only when `pyproject.toml` is edited and re-locked.

## Device platform contract
Unit `os-device-agent.service` (uniform name on every device; `deploy/unit.py` `SERVICE_NAME`). Python comes from the bundle's `.python-version` under uv; the previous release stays on the device as the rollback target. Loop = `OS_ORGANISM_LOOP=auto` set by the unit, overridable via `config/agent.env` (bootstrap seeds it `auto`); `PYTHONASYNCIODEBUG` unset by the unit. Layout (roots from `targets/dgx_spark/manifest.yaml`; subdirectories from bootstrap and `activate.sh`): `/opt/os_organism/device-agent/{releases,current,previous,config,cache}`, `/opt/os_organism/profiles/{releases,current,previous}`. The device account (`ssh_user`/`service_user` of the binding) is machine-local. Run manifests: `/tmp/gepetto_run_<container>.json` (ephemeral; retained name). What is actually deployed on a device is read live (`/info`: `agent_version`, `release_id`, `profile_bundle_id`), never from this sheet.

## An unusable `docker` is a result, not an exception

`DockerInspector._run` catches `subprocess.TimeoutExpired` **and**
`(OSError, subprocess.SubprocessError)`, and answers all of them the same way:
the non-zero `CompletedProcess` (`returncode=-1`) that every method built on
`_run` already reads. `stderr` carries `not-executable: <ExceptionType>: <msg>`
so a log still names which fault occurred.

**Why.** `subprocess.run` raises `FileNotFoundError` when `docker_bin` is not
on `PATH` (the MainHost has no docker) and `PermissionError` when the account
may not exec it. Both mean the same thing as a timeout — the probe produced no
observation — so they get the timeout's answer rather than a second vocabulary.

**What this does NOT mean, and the distinction is the point.**
`inspect()` returning `exists=False` is the **absence of an observation**, never
a claim that the container is absent. The presence verdict the Router turns into
ALIVE / ABSENT comes from `observe_container`, a module-level function with its
own runner that is total and answers `INDETERMINATE` for a binary it cannot
execute.

Per caller, with docker unusable:

| Caller | Behaviour |
|---|---|
| `api/failure.py` → `inspect()` | `exists=False` → the "container not found" early return, HTTP 200 `ok=False` |
| `core/resolver.py:372` → `image_identity()` | returns `None` |

Neither reaches a decision: the failure endpoint reaches no classification and
writes no Capability Store entry (it returns before `classify_failure`), the
Router consumes `/report-failure` fire-and-forget and never reads its body, and
the resolver's Step 9 launch preflight is guarded by `if _digest and _store:`,
so `KNOWN_FAILURE_RUNTIME` cannot fire without a digest.

**Limit of Step 8.5:** it is a broad `except Exception` and the dropdown filter
is skipped when no digest can be resolved, so a dropdown may still offer a
value the Capability Store knows is bad on a host without docker: the filter
needs an image digest, and there is none. It logs `type(e).__name__` alongside
the message, so anything reaching that handler is a fault nobody has
classified yet and the reader gets its name.

**`container_running` is deliberately different.** It backs
`GET /runtime/container/{name}/running` (no Router client; see the
observation section). It keeps its own runner and catches only
`subprocess.TimeoutExpired`, so an unusable docker raises and the route
answers HTTP 500. That 500 is the contract, not a defect: an HTTP error says
"the probe failed", a different fact from "the container is gone". Do not give
it `_run`'s answer — `running=False` would tell any caller the container is
gone when only the probe failed.

## Invariants
IDs formed at assignment, never derived after (device_id ≠ hostname mechanism; no naming convention for the IDs is defined). identity.json = EC-owned advisory, never authorization. Uniform unit name across all devices (C-12); host selects the device, not the service name. New tool for worker clients ≠ this component (see worker_policy). σ-Pivot honored: every artifact here has a live consumer.
