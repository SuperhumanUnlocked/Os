# S0 Service Registry — Fact Sheet

**Component:** `os_organism.EC.registry`
**Path:** `os_organism/EC/registry/`

---

## What it is

**Shared library, no HTTP service.** Single source of truth for runtime profile data: which model
runs on which device with which container, endpoint, KV-cache settings, worker-governance limits
and lifecycle state. SQLite in WAL mode; consumers import a store class directly (no IPC).

Database path = `persistence.state_root.registry_db_path()`:

| Code / root | Path |
|---|---|
| dev lane (`paths.data_dir` unset) | `<LaneRoot>\os_organism\var\data\registry\registry.db` |
| any unmarked state root, pre-generation release, rehearsal | `<state root>\registry\registry.db` (base layout) |
| a release capable of store generations on a marked state root | `<state root>\generations\<release id>\registry\registry.db` |

Layout, generations and admission: `os_organism/persistence/FACT_SHEET.md`, "Store generations".

| Table | Class | Content |
|---|---|---|
| `runtime_instances` | durable, curated, seeded | runtime profiles, one row per `runtime_profile_id` |
| `runtime_desired_state` | transient, never seeded | the operator's desired Ollama lifecycle (`running`/`stopped`); an absent row, an unknown value or a read error resolves to `running` (`ollama_desired_state_store.py`) |

---

## Write surfaces and the read surface

`RegistryStore` writes are raw: no Pydantic validation, no client FK, no backup. Validated writes go
through `RegistryTooling`.

| Class | File | Purpose | Who uses it |
|---|---|---|---|
| `RegistryStore` | `store.py` | Low-level SQLite CRUD and the lifecycle SQL writers (`update_status`, `reconcile_dead_runtime_to_off`, `reconcile_alive_runtime_to_running`) | reads everywhere; writes only via the facades below |
| `RegistryTooling` | `tooling.py` | Validated writes: `InstanceWriteModel` (Pydantic) on the merged row, client FK to an **active** `governance.db` client, container-name collision refusal, JSON auto-backup before destructive writes, two post-commit hooks. Writers return `WriteResult` | `cli.py`, `manifest_ingest.py`; `persistence.lane_provision` (lane stores) and `persistence.reference_intake` (release-build ADDs) |
| `RuntimeLifecycleStore` | `runtime_lifecycle_store.py` | Lifecycle facade (S2 single writer): `update_runtime_lifecycle`, `mark_runtime_off` → `update_status`; `mark_dead_runtime_off` → `reconcile_dead_runtime_to_off`; `mark_alive_runtime_running` → `reconcile_alive_runtime_to_running`; `read_lifecycle_for_client` (read-only) | S2 Router (pins below) |
| `OllamaDesiredStateStore` | `ollama_desired_state_store.py` | facade over the shared connection for `runtime_desired_state` | S2 Router (`router/service.py`, `router/api/ollama.py`), sole writer |

Guards:
- `store.RAW_WRITE_METHODS` (`add_instance`, `update_instance`, `delete_instance`, `update_status`,
  `reconcile_dead_runtime_to_off`, `reconcile_alive_runtime_to_running`, `update_runtime_bounds`) is
  the SSOT `tests/test_registry_write_surface_guard.py` reads; it refuses any call outside the
  sanctioned origins (it resolves the receiver, so a facade call is distinguishable from a raw one).
- `tests/test_import_guard.py`: `os_organism.MK.**` and `os_organism.EC.file_service.**` must not
  import `RuntimeLifecycleStore`.

### Opening a store

`RegistryStore(db_path=None, *, create=False)` (default path: `registry_db_path()`) asks
`state_root.admit_state_path` **before** `sqlite3.connect` (not cached), then opens with
`mode=rw`, which never creates a file. Nothing is opened or created on a refusal.

| Code | Raised as | When |
|---|---|---|
| `NOT_PRODUCTION_ROOT` | `ProductiveRegistryRefused` (`RegistryOpenRefused`) | the DB lies under a productive marker (`<state root>\gepetto-productive-state-root.json`, any spelling: instance config, explicit path, junction alias) and the marker is invalid, or this code is not the active production release, or the marked root is not this release's configured state root. `create=True` does not lift it |
| `REGISTRY_MISSING` | `RegistryMissingError` (`RegistryOpenRefused`) | the file does not exist (default or explicit path). Detail: under a marker `recover it: python -m os_organism.persistence recover --db registry`; otherwise `provision it explicitly (persistence CLI: migrate up --db registry)` |
| `UNMARKED_PRODUCTION_ROOT` | `UnmarkedProductionRoot` (`MarkedStateError`, raised unchanged) | the active production release opens a path in its own configured state root while that root is absent, unmarked or invalidly marked |
| `GENERATION_FROZEN` / `GENERATION_INCOMPLETE` / `FOREIGN_GENERATION` | `GenerationRefused` (`MarkedStateError`, raised unchanged) | store-generation rules of a capable active release (persistence FACT_SHEET, "Store generations") |

`RegistryOpenRefused` messages read `<CODE>: registry <path>: <detail>`.
`store.OPEN_REFUSALS = (RegistryOpenRefused, MarkedStateError)`; every member carries `.code`.

How callers surface a refusal:
- registry CLI: catches `OPEN_REFUSALS`, prints `<command> | REFUSED | <CODE> | <path> <detail>` to
  stderr, exit 1, nothing written;
- Router: fails startup (`FATAL: Registry load failed: …`);
- M2: opens per request, gets no store, logs/returns the code.

`create=True` (`mode=rwc`, creates directory and file) is the explicit provisioning intent; no
production code passes it and it never bypasses admission. Legitimate creators work outside
`RegistryStore`: `persistence migrate up` (unmarked roots only), `persistence recover` (qualified
recovery), `release-build` (a new generation), `lane-provision`. Tests create through
`test_support.apply_registry_migrations(db_path)` or `create=True`.

### Trigger seam and `WriteResult`

Five generator-relevant writers return `WriteResult`: `add_instance`, `update_instance`,
`delete_instance`, `import_instances`, `update_runtime_bounds` (the raw bounds writer is only called
through its `RegistryTooling` facade).

| Field | Meaning |
|---|---|
| `committed` | the EC write applied; `bool(result)` is this |
| `profile_ids` | rows touched (the whole batch for an import; empty for a missing row) |
| `cleared` | rows removed before an import's insert; 0 elsewhere |
| `sync` | the reconcile answer (`ProfileSyncResult`, `EC/profiles/contracts.py`), or `None` when none was owed |

A failed sync never rolls back the committed write. The reconcile hook fires **at most once per
write** (one call per import batch) and only when `ProfileChange.owes_reconciliation`: a
generator-relevant column changed value (a diff, not the patch's key set — a NULL→NULL rewrite owes
nothing) **or** the profile changed client (`client_id` is deliberately not generator-relevant and
does not move `profile_revision`, but a move changes two clients' releases). A raising hook is
caught and reported as `REGISTRY_COMMITTED_PROFILE_SYNC_FAILED` (every touched client `FAILED`).

The two hooks have opposite failure contracts: `snapshot_hook`
(`persistence.db_registry.make_auto_snapshot_hook`, a best-effort `.db` curation snapshot after each
sanctioned write) is swallowed; `reconcile_hook` is surfaced in `sync`.

`cli._write_tooling` composes every CLI write: `RegistryTooling` + snapshot hook + `MKStore` of the
`governance` DbSpec (`--governance-db` replaces it for one command; `mk_store=None` skips the FK, for
fixtures) + the reconcile hook `_reconcile_hook_for` selects (*Reconcile authority*). The real hook
(`EC/profiles` `make_reconcile_hook`) asks the production gate first (`production_refusal`, before
the binding file is read): off the active production release, or with its state root absent or
unmarked (`UNMARKED_PRODUCTION_ROOT`), every touched client reports `NOT_PRODUCTION_ROOT` with the
refusal as detail and no device is contacted. `--no-reconcile` wires no hook (`sync=None`). The CLI
prints the `sync` block after every write (`sync: not run (…)` when `None`).

---

## Data model — `runtime_instances` (54 columns)

PK `runtime_profile_id` (e.g. `vllm-gptoss120b`). Dataclass `RuntimeInstance` (`models.py`, frozen,
kw_only); parsed accessors `cli_flags_dict`, `quirks_dict`, `kv_cache_dtype_allowed_list`.

| Group | Fields | Notes |
|---|---|---|
| Identity | `runtime_profile_id`, `model_id`, `runtime`, `device`, `last_updated`, `registered_at` | `model_id` is a denormalized handle, no SQL FK |
| Provider binding | `client_id` (NOT NULL) | FK to an **active** `governance.db.clients` row, checked in `RegistryTooling` only |
| Container | `container_image`, `container_name`, `runtime_version` | `container_image` may be `<repo>:<tag>@sha256:<64 hex>`; carried verbatim, docker resolves the digest. `RuntimeInstance.runtime_release` (property, not a column) names the release the image states (tag, with short family for `nvcr.io/nvidia/vllm`, `nvcr.io/nvidia/tensorrt-llm/release`, `vllm/vllm-openai`; bare digest → `release unknown (…)`); the Router UI DTO shows it. `container_name` uniqueness is enforced by the validated writers only (*Container-name collisions*) |
| Network | `endpoint`, `health_url`, `port` | endpoint required for `RUNNING` (lifecycle) |
| Lifecycle scripts | `start_script`, `stop_script` | must name what the generator writes (`SCRIPT_NAME_*`) |
| Capabilities | `worker_capable` | the one worker-eligibility fact; an Assessment handoff restates it from `role_qualification` on every UPDATE (`os_organism/E3/assessment/FACT_SHEET.md`, "8d. Handoff to EC"). No `capabilities` / `max_seq_len` column (`max_seq_len` is a downstream DTO name fed from `context_ui_max`) |
| Canonical launch | `model_revision`, `dtype`, `tool_parser`, `reasoning_parser`, `chat_template`, `served_model_name` | NULL = UNRECORDED; parser tokens also admit `none` (evidenced absence). Token sets in `launch_schema.py` |
| KV-cache + context | `context_max_technical`, `context_ui_max`, `kv_cache_budget_max_technical`, `kv_cache_budget_ui_max`, `kv_cache_budget_default`, `kv_cache_dtype`, `kv_cache_dtype_allowed` (JSON array) | `kv_cache_budget_*` are GPU-memory fractions `0 < x <= 1`; `context_*` are token counts. `kv_cache_budget_ui_max` = Assessment-owned operator ceiling; `kv_cache_budget_default` = what the launch reads |
| Worker governance | `worker_status` (enum), `default_max_tokens`, `default_temperature`, `worker_context_limit`, `worker_context_ui_value` | `worker_context_ui_value` is stored and validated but has no production reader outside this package; not RuntimeLaunch authority |
| Runtime extras | `cli_flags` (JSON object, *`cli_flags` contract*), `quirks` (JSON object) | |
| Sedcard | `model_display_name`, `model_family`, `parameter_count`, `quantization`, `training_language`, `strengths`, `reasoning_depth`, `notes`, `work_quality`, `response_time_avg` | descriptive, except `quantization` (reaches the vLLM command line, so launch truth and revision-relevant). `model_display_name` is required by the Router (`ProfileConfig.display`) |
| Warmup | `warmup_prompt`, `warmup_max_tokens`, `warmup_timeout_sec` | read-boundary defaults `Hi`, `8`, `30` (`store._row_to_instance`) |
| State | `runtime_status`, `runtime_status_since` | lifecycle below |
| Provenance | `created_via` ∈ {`assessment`, `admin_bootstrap`, `admin_hotfix`, `migration`}, `created_by`, `created_at` | |

### Profile authority boundary

- `profile_revision()` (`launch_schema.py`) digests the 25 `GENERATOR_RELEVANT_PROFILE_FIELDS` under
  `REVISION_SCHEMA_TAG = "bl050.ap2.v3"`. `chat_template` is `OPTIONAL_GENERATOR_RELEVANT_FIELDS`:
  digested only when stated (NULL = stock template, emits no flag, digest unchanged), and not in the
  ingest's `RESOLUTION_REQUIRED`. Changing the required field set must bump the tag.
- **`chat_template` rule** (`launch_schema.chat_template_violations`, one rule for intake via
  `validate_launch_fields`, the vLLM emitter and the Assessment projection): a stated template must
  be an absolute POSIX in-image path, one shell word, no `..` (`CHAT_TEMPLATE_NOT_IN_IMAGE`); not under
  a `cli_flags.container.mounts` target (`CHAT_TEMPLATE_MOUNTED`; host templates are an open item,
  BL-167); and `container_image` must end in `@sha256:<64 hex>` (`CHAT_TEMPLATE_IMAGE_NOT_PINNED`). The
  vLLM emitter renders `--chat-template <path>` and refuses an ungoverned value (`EMITTER_REFUSED`), so
  a value written past intake (e.g. by the manifest ingest) cannot reach a command line. The TensorRT
  emitter refuses any row stating a template.
- The Router projects Registry facts without inventing a sequence length or warmup defaults; worker
  eligibility comes from `worker_capable`. A row whose facts are missing or invalid raises
  `RegistryProfileProjectionError`, which is **row-local**: `runtimes_loader.project_heavy_profiles`
  (used by the boot loader and `RuntimeManager._get_live_profiles`) catches exactly that type per row,
  records a `ProfileProjectionIssue` and continues. Every other exception propagates (an unreadable DB
  or a projection bug is not a row fact).
- `container_name`, start/stop scripts, effective launch and runtime ceilings are Device-Spec launch
  facts.

### RuntimeLaunch boundary

- `/api/profiles` is read-only and projects `kv_cache_budget_ui_max` as the only Registry launch
  bound RuntimeLaunch needs; no writable `*_ui_value`, preference or Device-Spec fact.
- No Router/UI writer persists RuntimeLaunch preferences into the Registry. The editable Heavy value
  `kv_cache_budget` is browser-local preference plus optional process-start transport; Device Agent
  resolve owns final launch validation.
- **Dropped columns stay dropped on import.** `import` and `import-baseline` refuse a JSON file that
  carries a dropped column, naming it and its migration (`cli._RETIRED_COLUMNS`: `max_seq_len` 011;
  `max_context_ui_value`, `max_context_ui_min`, `kv_cache_budget_ui_value`, `kv_cache_budget_ui_min`,
  `kv_cache_dtype_ui_value` 012; `capabilities` 013). A pre-drop state comes back only from the
  whole-file `pre_migration` `.db` snapshot (`registry\snapshots\`). Other unknown keys in an `import`
  file are dropped.

---

## Launch manifest ingest

`manifest_ingest.py` writes frozen launch truth onto the rows of the manifest's `FROZEN` profiles,
only through `RegistryTooling.update_instance`.

CLI: `ingest-manifest <manifest.yaml> [--addendum <overlay.yaml>] [--profile KEY]…` (`--profile`
repeatable; the manifest is a required positional, never defaulted). Exit 0 when nothing was refused
(a non-empty worklist is not a failure), 1 otherwise; `Refusing ingest: …` for a run-level refusal.

Rules:
- **Strict parse.** A mapping declaring a key twice → `manifest unreadable` / `addendum unreadable`.
- **Two inputs.** The base manifest is byte-stable and never edited. Facts recovered later live in an
  operator-held overlay (`--addendum`) whose entries are `{value, source, base_line?, note?}`
  (`source` mandatory). Per key: base evidenced wins; base `UNRECORDED` is filled by the overlay; both
  evidenced and different → `OVERLAY_CONFLICT`, the profile is refused. An overlay profile the base
  does not carry as `FROZEN` is refused. The report names each filled key's origin (`BASE` /
  `OVERLAY:<source>`).
- **`UNRECORDED` = NO WRITE.** The ingest owns a column only when the manifest states a value:

  | Manifest | Written as | Report class |
  |---|---|---|
  | a value | the value (canonicalised via `launch_schema` where a token set exists) | `written` |
  | `UNRECORDED` or absent | nothing; the column keeps its value | `UNRECORDED_SKIPPED` |
  | YAML `null` | the explicit-absence token where one exists (`none` for parsers); otherwise not written | — |
  | stated, deliberately not stored (`_LAUNCH_NOT_PERSISTED`, e.g. `model_native_max_position_embeddings`) | nothing | `NOT_PERSISTED` |

  `nulled` is empty by construction. Evidenced keys with no rule are `UNMAPPED` (escalate).
- **`PROJECTION_EVIDENCE`, never written:** flag-form keys (`revision_flag_form`,
  `parser_flag_forms`, `extra_llm_api_config`) and `endpoint_port`. The ingest **never writes `port`,
  `endpoint` or `health_url`**: ports are operator-owned deployment convention (one LLM per device,
  vLLM 8001, TensorRT 8002), written by `update-instance --port/--endpoint/--health-url`.
- **Derived script names:** `start_script = <container_name>_start.sh` (only when the row has a
  `container_name`), `stop_script` = `vllm_stop.sh` / `trt_stop.sh`.
- **Never written:** sedcard fields other than `quantization`, worker governance, and
  `kv_cache_budget_default` (a FROZEN value set by `update-instance --kv-cache-budget-default`; a
  `*_ui_max` ceiling is never a default source).
- Rows are never created or deleted: a `FROZEN` key without a row, or a `model.artifact` /
  `runtime.family` that disagrees with the row, refuses that profile. `QUALIFICATION_CANDIDATE`
  profiles are skipped. The patch is diffed against the row, so a re-run writes nothing.
- **`target_common_frame`** (addendum top level, scoped by `client_id`): its `mounts` apply to every
  FROZEN profile of that client and are unioned with per-profile mounts; same name, different value →
  `MOUNT_CONFLICT` (profile refused). A frame without `client_id`, or a frame mount without `source`,
  refuses the run.
- **`historical_mounts`** (per-profile overlay key): mounts observed by the freeze and deliberately not
  carried forward; reported `NOT_PERSISTED … (HISTORICAL_NOT_PROJECTED)`, never ingested.
- **`cli_flags`:** an empty result is not written (absence of evidence must not erase a curated
  value). `launch.environment` maps to `container.env`; a secret-named variable there, or a non-`str`
  value, refuses the profile. A non-string `mounts` entry (e.g. `external_tiktoken_cache: false`) is
  dropped and reported.

Per-profile report: `profile_revision` before/after, columns written (`set`), sources, `cli_flags`
keys and before/after, `PROJECTION_EVIDENCE`, `UNRECORDED_SKIPPED`, `NOT_PERSISTED`, `UNMAPPED`, and
`RESOLUTION_REQUIRED` (launch columns still NULL, derived from `GENERATOR_RELEVANT_PROFILE_FIELDS`).

### `cli_flags` contract

Validated on every write path by `launch_schema.validate_cli_flags` (`CLI_FLAGS_SHAPE_ERROR`):

```json
{"runtime": {...},
 "container": {"env": {...}, "env_names": [...], "mounts": {...}}}
```

- `runtime`: evidenced launch scalars that reach the serve command line, under manifest key names.
- `container.mounts`: `name -> "host:container[:ro]"`.
- `container.env_names`: names only, emitted `--env NAME`; the value is a credential the device holds
  and the Registry never records.
- `container.env`: `NAME -> value` (both `str`), emitted `--env NAME=value` (shell-quoted); for
  non-secret values only (e.g. `TIKTOKEN_RS_CACHE_DIR`). A non-secret variable under `env_names`
  forwards nothing unless the device sets it.
- A name with a segment (split on `_`, case-insensitive) in `TOKEN|SECRET|KEY|PASSWORD|PASS|CREDENTIAL`
  is refused in either shape. `env` and `env_names` must be disjoint. Empty namespaces are omitted.

---

## Client release generator

`generator/` turns canonical rows into the artefacts a Device Agent runs.
CLI: `generate --client <id> --out <dir> [--dry-run]`. Exit 1 when the client has no rows, on a
`GenerationError` (`Refusing release: …`), on any refused profile, or when `verify_specs` fails a
written Spec; 0 only when every selected profile generated.

Output is FLAT: `<profile_id>.yaml` Specs, `<container>_start.sh`, `<container>.llmargs.yaml`
(TensorRT only), `<family>_stop.sh`. The deploy build consumes this directory and splits it into
`profiles/specs` + `profiles/scripts`.

`ReleaseResult.profile_bundle_id`: sha256 over sorted relative paths + exact bytes, computed from the
rendered files (a dry run reports the id the written release would carry). It equals
`device_agents/deploy/manifests.compute_profile_bundle_id()` over the written directory, which the
bundle builder stamps into `profile-manifest.json`.

| Piece | Where | What |
|---|---|---|
| orchestration | `generator/core.py` | emitter dispatch, `check_generatable`, collision guard, all-or-nothing write, `verify_specs` |
| vLLM emitter | `generator/vllm.py` (`runtime == "vllm"`) | Spec + start script, quantization lookup |
| TensorRT-LLM emitter | `generator/tensorrt.py` (`runtime == "tensorrt"`) | Spec + start script + derived `LlmArgs` config |
| script frame | `generator/scripts.py` | docker anatomy, labels, run manifest, family stop script |
| serialisation | `spec_generator.py` | filename (PK + `.yaml`), Spec YAML |

Rules:
- **Refusal over invention.** A NULL emitter-required field refuses that profile by name and field
  (`REQUIRED_FIELD_NULL`); no default is substituted. A runtime with no registered emitter is
  `UNSUPPORTED_RUNTIME`; an emitter's own refusal is `EMITTER_REFUSED`.
  - vLLM requires `kv_cache_budget_default, context_ui_max, kv_cache_budget_ui_max, container_name,
    container_image, port, dtype, kv_cache_dtype, tool_parser, reasoning_parser`; `quantization`,
    `model_revision`, `served_model_name` are optional (flag omitted when NULL).
  - TensorRT requires the same minus `dtype` / `kv_cache_dtype`, plus
    `cli_flags.runtime.max_batch_size` (nested paths resolved by `core.resolve_field`).
- **Generatable means startable.** `Emitter.lifecycle_scripts(row)` returns
  `{start_script: "<container>_start.sh", stop_script: "<family>_stop.sh"}`; `check_generatable`
  refuses a disagreeing column with the expected name in `ProfileRefusal.expected`:

  | Code | Column | Class |
  |---|---|---|
  | `SCRIPT_NAME_NULL` | empty (normal after a baseline restore) | provisioning gap; `EC.profiles` reads it as `PROVISIONING_REQUIRED` |
  | `SCRIPT_NAME_MISMATCH` | filled with a name that will not exist | defect; stays `REFUSED` |

  Reason: the Router aborts a start with `AGENT_RESOLVE_INCOMPLETE` when the Agent-resolved
  `script_name` differs from `start_script` (`router/core/runtime_manager.py`).
- **Emitter registration is the package's.** `generator/__init__.py` imports every emitter module
  (registration is an import side effect), so `from os_organism.EC.registry.generator import
  check_generatable` is complete and no consumer names a concrete emitter. Registration stays explicit,
  never discovered: a missing family must refuse loudly. `tests/test_generator_registration.py` proves
  a fresh interpreter importing only the package sees every `register_emitter(...)` call and that no
  production module outside `EC/registry/` names an emitter.
- **Deterministic:** sorted emission, fixed key order, no timestamp/hostname/run id in the output.
- **All-or-nothing:** files reach disk only after every selected profile emitted and the derived
  filename collision check passed; one collision fails the whole set.
- **`verify_specs(out_dir)`** (after a non-dry-run write) runs the Device Agent's own `_validate_spec`
  and `resolve` against the release, on each Spec's `defaults.kv_cache_budget`; `*.llmargs.yaml` is
  excluded by name. On a host without a docker CLI (the MainHost) it probes once, logs
  `DOCKER_CLI_UNAVAILABLE` and answers "no digest" without shelling out; with a CLI, an image docker
  does not hold is reported per image. Generated bytes depend on neither.
- **Emitter constants:** `constraints.kv_cache_budget.base_range.min = 0.5`, `step = 0.05`; the ceiling
  is the row's `kv_cache_budget_ui_max`.
- **vLLM quantization is a lookup:** `modelopt_nvfp4` → `--quantization modelopt`; `modelopt_fp4` →
  itself; `mxfp4`, `fp8_checkpoint`, `compressed_tensors_nvfp4`, `modelopt_mixed` → no flag
  (self-describing checkpoints).
- **`cli_flags.runtime` rendering** (`scripts.runtime_flags`): sorted; vLLM kebab-case, TensorRT
  underscores; a true boolean is a bare flag, a false boolean raises; every other value is one
  `shlex.quote`d word (JSON values such as `speculative_config` arrive as one argv element).
- **One fact, one source:** `--trust-remote-code` / `--enable-auto-tool-choice` come from
  `cli_flags.runtime`, never a template. `HF_TOKEN` is family anatomy, forwarded by name.
- **Secrets are sourced, never inlined:** scripts `.`-source `$HOME/.config/os_organism/secrets.env`
  (`scripts.SECRETS_ENV_PATH`) and forward secret variables by name. Env emission order: family names,
  then `env`, then `env_names`, first writer wins.
- **Mounts deduplicate on the bind spec**, not the key.
- **Provenance:** every container gets `--label gepetto.profile_id` / `--label
  gepetto.profile_revision` (persisted label names) and writes `/tmp/gepetto_run_<container>.json`
  with the revision; no `--rm`, so the container stays inspectable after exit.

### TensorRT-LLM emitter

Artefacts per profile: Spec, `<container_name>.llmargs.yaml`, `<container_name>_start.sh`, plus
family `trt_stop.sh`. Every profile gets a derived config and `--config`; `--revision` is the one
revision flag; quantization is never projected (read from the checkpoint).

The three positionals are the Agent's runtime-overridable surface; no fact is written both on argv
and in the config:

| Fact | Projection |
|---|---|
| `kv_cache_budget_default` / operator override | `--free_gpu_memory_fraction $1` |
| `context_ui_max` | `--max_seq_len $2` |
| `cli_flags.runtime.max_batch_size` | `--max_batch_size $3`, Spec `qualified.batch_size` |
| `cli_flags.runtime.trust_remote_code` | `--trust_remote_code`, iff true |
| other `cli_flags.runtime` keys | the derived config YAML (`model_native_max_position_embeddings` excluded, `_NOT_A_LAUNCH_ARG`) |
| `model_revision` | `--revision`, omitted when NULL |
| `tool_parser` / `reasoning_parser` | `--tool_parser` / `--reasoning_parser`; `none` and `runtime_native_harmony` emit nothing |
| `quantization`, `dtype`, `kv_cache_dtype` | never written |

Spec: `qualified.batch_size` replaces `qualified.kv_cache_dtype`; `exec_template.argv` =
`['{kv_cache_budget}','{max_context}','{batch_size}']`. The config is mounted from the script's own
directory (`$(dirname "$0")`) and the script aborts before `docker run` if it is missing.

---

## Lifecycle state machine

Canonical states, uppercase only: `VALID_STATUSES = {OFF, LOADING, RUNNING, ERROR}`.

```
VALID_TRANSITIONS: OFF → LOADING;  LOADING → RUNNING | ERROR;  RUNNING → OFF | ERROR;  ERROR → OFF
```

`RegistryStore.update_status()` enforces membership, transitions, idempotency (same status: no write,
`since` preserved), the endpoint invariant (`RUNNING` needs a non-empty endpoint except
`ALWAYS_ON_RUNTIMES = {"ollama"}`), and writes `runtime_status_since` from the caller's `since` or the
UTC clock. Writes touch only the named instance; single-active per device is not a DB invariant.

### Reconciliation contracts

Both walk only existing `VALID_TRANSITIONS` edges (`test_store.py` checks the tables against it):

| Contract | Table | Walk |
|---|---|---|
| Dead → OFF `reconcile_dead_runtime_to_off` | `DEAD_RUNTIME_RECONCILE_PATH` | `LOADING → ERROR → OFF` · `RUNNING → OFF` · `ERROR → OFF` · OFF no-op |
| Alive → RUNNING `reconcile_alive_runtime_to_running` | `ALIVE_ATTACH_RECONCILE_PATH` | `OFF → LOADING → RUNNING` · `LOADING → RUNNING` · RUNNING no-op · `ERROR → OFF → LOADING → RUNNING` |

One transaction per walk (`_reconcile_along`; `_apply_edge` opens none): the row reaches the target
or rolls back to its prior status; intermediates are never observable. The endpoint invariant still
applies (a non-Ollama row without endpoint cannot reach RUNNING; the walk rolls back and raises).
`runtime_status_since` moves only when an edge is walked.

Sanctioned callers, pinned by file in `tests/test_registry_write_surface_guard.py`:

| Facade method | Sole production caller |
|---|---|
| `mark_dead_runtime_off` | `EC/router/core/_reconciler.py` |
| `mark_alive_runtime_running` | `EC/router/core/runtime_manager.py` (startup attach) |
| `mark_runtime_off` | none — an empty set is a tripwire; a first caller must be classified |

### Reconcile authority — only the state root's Registry

A device is converged only from the Registry of the active state root. One rule,
`store.is_state_root_registry(db_path)`, compares the resolved, case-normalised path with
`registry_db_path()`; it is **fail-closed** (an unresolvable state root answers `False`) and ignores the
test-only `store._DEFAULT_DB_PATH` override. Applied at:

| Entry | Where |
|---|---|
| Registry write hook | `cli._write_tooling` → `_reconcile_hook_for`, before the hook is wired |
| `python -m os_organism.EC.profiles reconcile` (operator, boot campaign, `--db`) and `reconcile_client_bundle` | `profiles.reconcile.reconcile_all`, before any release is generated |

A write to any other database (temp, copy, second root) **commits** and reports
`ClientSyncStatus.NOT_STATE_ROOT_REGISTRY` for every touched client, aggregate `DEGRADED`. The direct
`EC.profiles --db <other>` entry generates nothing, contacts no device and exits 2. This is separate
from the production gate (`is_production_root()`, which asks where the **code** runs from); both apply.

---

## CLI

`python -m os_organism.EC.registry.cli [--db <path>] [--governance-db <path>] [-v] <subcommand> …`

Top-level options come before the subcommand: `--db` (default: the state root's Registry),
`--governance-db` (MK DB for the client FK; default: the governance DbSpec), `-v`.

**Productive Registry:** only from the production operator shell
(`tools/release/README.md`, "Golden Path entries"): `$GP = "<ProdRoot>\current\.venv\Scripts\python.exe"`,
`OS_ORGANISM_INSTANCE_DIR=<ProdRoot>\instance`, cwd outside every worktree.

```powershell
& $GP -m os_organism.EC.registry.cli <subcommand>
```

Audit triad: code origin `& $GP -c "import os_organism;print(os_organism.__file__)"` is under
`<ProdRoot>\current` · destination = `registry_db_path()` (*What it is*) · `& $GP -m
os_organism.persistence release-identity` ends `production=True`. Any other code (dev lane, rehearsal,
inactive release) is refused at the open (*Opening a store*).

**Dev store** (lane, `data_dir` unset), from the lane root with the lane interpreter:

```powershell
cd <LaneRoot>; $env:PYTHONPATH = "<LaneRoot>"
.\.venv\Scripts\python.exe -m os_organism.EC.registry.cli <subcommand>
```

A lane store exists only after it is provisioned (`python -m os_organism.persistence migrate up --db
registry`, or the lane procedure in `os_organism/persistence/FACT_SHEET.md`, "Lane state rebuild");
until then every open is `REGISTRY_MISSING`.

| Command | Purpose |
|---|---|
| `list` | all instances, grouped by `model_id` |
| `show <runtime_profile_id>` | full detail; renders every provisionable column |
| `add-instance <id> <model_id> <runtime> --client-id <c> [--device spark] [--image] [--container-name] [--runtime-version] [--endpoint] [--health-url] [--port] [--start-script] [--stop-script] [--worker-capable] [--tool-parser] [--reasoning-parser] [--display-name] [--family] [--params] [--quantization] [--created-via {assessment,admin_bootstrap,admin_hotfix,migration}] [--created-by]` | staged insert: Pydantic, FK, container-name check; no generatability check (a staged row is `PROFILE_COMPLETION_REQUIRED` until finished). An existing id fails as an ordinary error (exit 1) |
| `intake <file> --created-via {assessment,admin_bootstrap}` | validated, **generatable** create (below) |
| `intake-update <file>` | governed update with the same checks; the path for qualified data (below) |
| `update-instance <id> [--device] [--client-id] [--image] [--container-name] [--runtime-version] [--endpoint] [--health-url] [--port] [--start-script] [--stop-script] [--worker-capable 1\|0] [--dtype] [--model-revision] [--tool-parser] [--reasoning-parser] [--context-max-technical] [--context-ui-max] [--kv-cache-budget-max-technical] [--kv-cache-budget-ui-max] [--kv-cache-budget-default] [--kv-cache-dtype] [--kv-cache-dtype-allowed '<json array>'] [--worker-status {recommended,supported,experimental,paused}] [--default-max-tokens] [--default-temperature] [--worker-context-limit] [--cli-flags '<json>'] [--quirks '<json>'] [--display-name] [--family] [--params] [--quantization]` | **admin correction only**: raw partial patch with merged-row `InstanceWriteModel` validation, FK (on `--client-id`), container-name check; no unit/ordering/generatability check. Cannot change `runtime_profile_id`, `model_id`, `runtime`, status or provenance; cannot clear a column (unset flags are not sent). No field → exit 1. Missing row → `Instance not found`, exit 1 |
| `delete-instance <id>` | delete (pre-delete auto-backup) |
| `export [--output <path>]` | JSON snapshot of all instances (stdout without `--output`) |
| `import --source <path>` | restore from JSON: clear + reinsert, all or nothing (*Bulk import*) |
| `import-baseline [--source <path>]` | restore the curated public baseline (default `seeds/registry_baseline.json`, *Baseline restore*) |
| `ingest-manifest <manifest.yaml> [--addendum <overlay.yaml>] [--profile KEY]…` | *Launch manifest ingest* |
| `generate --client <id> --out <dir> [--dry-run]` | *Client release generator* |

Every writer (`add-instance`, `intake`, `intake-update`, `update-instance`, `delete-instance`,
`import`, `import-baseline`, `ingest-manifest`) accepts `--no-reconcile` and `--allow-dev-root`;
`--allow-dev-root` has **no effect** (a device is mutated only from the active production release).

Exit codes: `0` success; `1` refusal, error or store-open refusal; `2` client FK failed (unknown or
retired client in MK governance — fixed in MK, not in the command line) for `add-instance`,
`update-instance`, `intake`, `intake-update`, `import`, `import-baseline`.

### `intake` — validated profile intake

`intake <file> --created-via {assessment|admin_bootstrap} [--no-reconcile]`. One JSON or YAML file
holding **one object** keyed by column names; structural columns (`cli_flags`, `quirks`,
`kv_cache_dtype_allowed`, `strengths`) as objects/arrays (serialised with sorted keys, so key order
does not move `profile_revision`).

Checks, all before the write (`intake.plan_intake` → `intake._decide`), every offending field named
in one pass:

| # | Check | Refuses on |
|---|---|---|
| 1 | key admissibility | `UNKNOWN_KEY` (not a column, incl. dropped columns), `NOT_WRITABLE` (closed column, quoting `INTAKE_NOT_WRITABLE[column]`) |
| 2 | JSON shape + `launch_schema.validate_launch_fields` | `WRONG_TYPE`, `OUT_OF_RANGE`, `NOT_CANONICAL`, `MALFORMED_JSON`, `CLI_FLAGS_SHAPE`, `ORDER_VIOLATION`, `CHAT_TEMPLATE_*` |
| 3 | identity keys present | `MISSING_REQUIRED_KEY` (stops before step 4) |
| 4 | `generator.check_generatable` on the unpersisted candidate | `REQUIRED_FIELD_NULL`, `UNSUPPORTED_RUNTIME`, `EMITTER_REFUSED`, `SCRIPT_NAME_NULL` / `SCRIPT_NAME_MISMATCH` (with the expected name) |
| 5 | against the open store | `DUPLICATE_PROFILE_ID` (intake never overwrites; use `intake-update`), `CONTAINER_NAME_COLLISION` |

- Any refusal: `Refusing intake: <n> problem(s) in <file>`, each refusal, `Nothing was written.`,
  exit 1; no hook fires. An unreadable file: `Refusing intake: …`, exit 1.
- Intake never rewrites a value (`ModelOpt_NVFP4` is refused with the canonical set named;
  canonicalisation belongs to `ingest-manifest`).
- `created_via` comes only from the flag; naming it in the file is `NOT_WRITABLE`.
- Success writes through `tooling.add_instance` (Pydantic, FK exit 2, snapshot, reconcile hook) and
  prints `Intake: <id> (<runtime>, created_via=…)`, `profile_revision: <digest>`, the `sync` block.

Writability: `launch_schema.INTAKE_WRITABLE_COLUMNS` (47) + `INTAKE_NOT_WRITABLE` (7: `runtime_status`,
`runtime_status_since`, `registered_at`, `last_updated`, `created_via`, `created_by`, `created_at`) =
the 54 columns. `intake_writable()` raises `LaunchVocabularyError` on an unclassified column (a
traceback, by design). `launch_schema.FIELD_UNITS` declares type, unit and range per launch column
(incl. `cli_flags.runtime.max_batch_size`); `validate_launch_fields` judges only stated values,
`check_generatable` judges absence. Tests assert every column is classified and every emitter-required
field is intake-writable with a `FIELD_UNITS` entry.

### `intake-update` — governed update

`intake-update <file> [--no-reconcile]`. The file names `runtime_profile_id` and the columns it
changes: a value replaces, `null` clears, an omitted key keeps. `intake.plan_update` merges onto the
row and runs the same `_decide`.

| Rule | Behaviour |
|---|---|
| Identity | `IDENTITY_COLUMNS` = `runtime_profile_id`, `model_id`, `runtime`, `device`; a different value is `IDENTITY_CHANGE` (another profile = a CREATE under a new id) |
| Absent row | `PROFILE_NOT_FOUND`, exit 1 |
| Collision | `CONTAINER_NAME_COLLISION` before the write |
| Write | only changed columns, via `tooling.update_instance` (FK exit 2, snapshot, reconcile hook) → `Updated (intake): <id> (<columns>)`; nothing changed → `Unchanged: <id> (nothing written)`, exit 0. Both print `profile_revision` |
| Provenance | `created_via`, `created_by`, `created_at`, `registered_at`, lifecycle state untouched; `last_updated` moves |

### Container-name collisions

Rule `launch_schema.container_name_collisions` (NULL collides with nothing; a row is never its own
collision):

| Path | Answer |
|---|---|
| `intake`, `intake-update` | `CONTAINER_NAME_COLLISION` in the one-pass report, exit 1 |
| `RegistryTooling.add_instance` / `update_instance` (`add-instance`, `update-instance`) | `ContainerNameCollisionError` (`.code`), exit 1 |
| `import`, `import-baseline` | batch against itself (and against surviving rows when not clearing), before backup, clear or insert |
| schema / raw `RegistryStore` writes | not enforced (no UNIQUE constraint) |

### Bulk import — all or nothing

`RegistryTooling.import_instances(instances, *, clear_first=True)` is behind `import`,
`import-baseline` and the persistence recovery seed fallback:

| Step | Rule |
|---|---|
| 1. batch check | repeated id → `DuplicateProfileIdError` (sorted ids); then `InstanceWriteModel` per row, client FK, container-name collisions. A refusal writes no backup and no row |
| 2. `pre_import` backup | with `clear_first=True` **fail-closed** (`ImportBackupError`, nothing cleared); otherwise best-effort |
| 3. clear + inserts | one SQLite transaction (`add_instance(..., commit=False)`); any failure rolls back and re-raises, no hook fires |
| success | one snapshot-hook call, one reconcile-hook call for the batch, `WriteResult.cleared` |

CLI: `import` exits 1 with `Error during import: <message>` (FK: exit 2).

### Baseline restore

`cli.restore_baseline_into(db_path, source, *, reconcile=True)` (behind `import-baseline` and the
persistence recovery seed fallback). Guards, all before any write:
1. source exists and is JSON;
2. envelope: `db_role == "registry"`, `schema_owner == "EC"`, only table `runtime_instances`, only
   `seedable-public` columns (`classification_manifest.yaml`);
3. live L0 identity stamp (`role='registry'`, `owner='EC'`), else e.g. `No identity stamp (<db>).
   Expected role='registry' owner='EC'.`;
4. `_schema_version` present and equal to the baseline's `schema_version`;
5. no retired column;
6. **fail-closed** `pre_restore_baseline` backup, then the validated import (`clear_first=True`).

`last_updated` / `registered_at` are synthesised (one UTC timestamp per run). CLI output:
`Pre-restore backup: <path>` when written, then `Baseline restored: <n> instances (cleared=<k>) from
<source>` (exit 0), `Error: …` (FK, exit 2) or `Refusing import: <detail>` (exit 1). The shipped seed
carries 6 rows, all `client_id = internal_2`.

### Auto-backup

`tooling._auto_export` writes a JSON snapshot of all `runtime_instances` before `pre_import`,
`pre_delete_<id>`, `pre_bounds_<id>`, and (`restore_baseline_into`) `pre_restore_baseline`. Inserts
and ordinary updates write none (the post-commit `.db` snapshot hook is separate).

| Property | Rule |
|---|---|
| Location | `<store.db_path parent>\backups`, per call — a store on another path backs up beside that DB |
| Name | `registry_<YYYYmmdd>_<HHMMSS>_<operation>.json` (UTC), created exclusively; if taken, `registry_<ts>_<operation>.<n>.json` (n = 2, 3, …). Never overwritten. A failed write removes the reserved file and returns `None`; a hard crash mid-write can leave an empty or partial file |
| Retention | newest `BACKUP_KEEP_LAST = 20` by name timestamp (mtime breaks ties); the file just written is never removed; non-matching files are never touched |
| Failure | `None` from the write: fail-closed for the clearing import and `restore_baseline_into`; logged and ignored for delete, bounds update and non-clearing import. A failed rotation is logged and swallowed |

---

## Fresh-host provisioning

The Registry's part of bringing a host to "can generate a release and converge it onto a device".
It is not a complete host installation.

**1 — Name the state root.** `paths.data_dir` in `<instance dir>\runtime.local.json`, an absolute
path outside the release root. Contract and truth table: `os_organism/config/FACT_SHEET.md`, "State
root". A productive state root carries the operator-created marker
`<state root>\gepetto-productive-state-root.json` (`persistence.state_root.productive_marker`); code
never creates it. Verify from the production operator shell (*CLI*):
`& $GP -m os_organism.persistence release-identity` ends `production=True`.

**2 — Which case.** How the Registry store comes to exist:

| Case | How |
|---|---|
| unmarked root (dev lane, scratch, rehearsal of these steps) | steps 3–5 below |
| a productive root running a release | the store is the release's own generation, built by `release-build` from the outgoing `current` (`os_organism/persistence/FACT_SHEET.md`, "Release migration" and "Store generations"); a lost store comes back only through `python -m os_organism.persistence recover --db registry` |
| a new productive root without `current` | no supported path: there is no installer, and `release-build` needs an outgoing `current` (persistence FACT_SHEET, "Store generations", Limits). The active release refuses its own unmarked state root (`UNMARKED_PRODUCTION_ROOT`), so steps 3–5 cannot run from the production shell there |

`python -m os_organism.persistence status` names the gap; nothing is auto-created or auto-migrated at
boot. Under a marker the recovery line is `recover --db registry` (missing) or `os.cmd release <tag>`
(outdated), never `migrate up`.

**3 — Create the schema** (unmarked root only). `python -m os_organism.persistence migrate up --db
registry` → applies 001…013 and creates the parent directory.

**4 — Stamp identity** (unmarked root only). `python -m os_organism.persistence stamp --db registry`.
Without it step 5 refuses `Refusing import: No identity stamp (…registry.db). Expected
role='registry' owner='EC'.` The bare `stamp` stamps every boot-gated DB (registry, governance,
access); name `--db registry`.

**5 — Restore the curated baseline.** `python -m os_organism.EC.registry.cli import-baseline
--no-reconcile` → `Baseline restored: 6 instances …` with a pre-restore backup. The MK client the
rows name (`internal_2`) must exist and be active in governance, else exit 2.

**6 — Provision the per-host operator fields.** ⚠ **A fresh host cannot skip this step.** The six
`seedable-local` columns (`endpoint`, `health_url`, `port`, `container_name`, `start_script`,
`stop_script`; `classification_manifest.yaml`) are never in a baseline, and the generator refuses a
row without `port` / `container_name` (`REQUIRED_FIELD_NULL`) or with an empty script column
(`SCRIPT_NAME_NULL`). Per profile:

```powershell
& $GP -m os_organism.EC.registry.cli update-instance <profile_id> `
    --container-name <name> --port <port> `
    --start-script <name>_start.sh --stop-script <family>_stop.sh --no-reconcile
```

`<family>_stop.sh` is `vllm_stop.sh` or `trt_stop.sh`; the expected names are printed in the
refusal (`ProfileRefusal.expected`). `--no-reconcile` on each write, converge once at the end. Before
this step `reconcile --all` reports `PROVISIONING_REQUIRED` (exit 2), not a refusal:
`PROVISIONABLE_FIELDS` = `{port, kv_cache_budget_default, container_name, start_script, stop_script}`
(`EC/profiles/contracts.py`). `kv_cache_budget_default` is `seedable-public` and comes back populated;
set it (`--kv-cache-budget-default`) only where the ruling differs.

**7 — Ingest the frozen launch manifest**, if this host owns one:
`& $GP -m os_organism.EC.registry.cli ingest-manifest <manifest.yaml> [--addendum <overlay.yaml>]
--no-reconcile`. This fills `cli_flags` (mounts, env, launch args); without it a baseline-only host
generates valid artefacts, but not the ones the device was observed running. The ingest does not
refresh the seed (*Seed baseline vs ingested state*).

**8 — Place the deployment binding.** `deployment_targets.yaml` at the **state root**
(`state_root.deployment_binding_path()`), not beside the device-agent code. Template:
`os_organism/EC/device_agents/deploy/deployment_targets.yaml.template`. Mandatory keys per binding
(the binding name is the YAML key): `target_type`, `host`, `ssh_user`, `client_id`, `agent_id`,
`device_id`, `device_name`, `uv_bin`. `device_id` is a provisioned value, never the hostname.
Until the file exists `reconcile --all` reports `UNBOUND` with a `profile_bundle_id` (generation runs
before the binding is consulted):

```
  internal_2  UNBOUND   6 profile(s)  2d3b18214325
                no deployment binding configured for this client
```

**9 — First deploy.** Generate into a directory outside every worktree and the release, build, push:

```powershell
& $GP -m os_organism.EC.registry.cli generate --client <client_id> --out <release_dir>
& $GP -m os_organism.EC.device_agents.deploy build --kind full `
    --profiles-dir <release_dir> --client-id <client_id> --target-type <type>
& $GP -m os_organism.EC.device_agents.deploy deploy --target <binding_name> --bundle <bundle.tar.gz>
```

`build` writes `<state root>\dist\bundle-<release_id>.tar.gz` unless `--output` is given.
For a device never provisioned, `deploy bootstrap --target <binding_name> --bundle <bundle.tar.gz>`
replaces the last line (one-time, interactive; writes `identity.json` from the binding).

**10 — Prove convergence.** `& $GP -m os_organism.EC.profiles reconcile --all --json` must answer
`UNCHANGED` for the client with the `profile_bundle_id` the build carried. Anything else after a
successful deploy is bundle-id drift, not a missed provisioning step.

---

## Seed baseline vs ingested state

A curated write never refreshes `seeds/registry_baseline.json` (pinned by the write-surface guard),
so after an ingest or any curation the seed lags the DB until an operator exports it:
`python -m os_organism.persistence export-baseline --db registry` — **dev checkout only** (refused
`NOT_DEV_CHECKOUT` on a release root), so the export runs against a dev store that carries the
curated rows, and the result is committed. Only `seedable-public` columns are exported; `port`,
`endpoint`, `health_url`, `container_name` and the script columns are `seedable-local`, so no baseline
carries or restores them and every host sets them once (*Fresh-host provisioning*, step 6).

---

## Consumers

| Consumer | Symbol | Use |
|---|---|---|
| `EC/router/service.py` | `RegistryStore`, `RuntimeLifecycleStore`, `OllamaDesiredStateStore` | one startup store (FATAL on an open refusal) |
| `EC/router/bootstrap.py` | `RegistryStore`, `RuntimeLifecycleStore`, `ALWAYS_ON_RUNTIMES` | startup reconciliation over Heavy rows |
| `EC/router/core/runtime_manager.py` | `RegistryStore`, `RuntimeLifecycleStore`, `ALWAYS_ON_RUNTIMES`, `check_generatable` | reads; sole attach writer; generatability gate |
| `EC/router/core/_reconciler.py` | none imported; a `LifecycleWriter` protocol the `RuntimeLifecycleStore` satisfies | sole dead-runtime writer (`mark_dead_runtime_off`) |
| `EC/router/api/clients.py`, `api/profiles.py` | `RegistryStore` | read-only DTO composition; `api/profiles.py` also calls `EC.profiles.reconcile_client_bundle` |
| `EC/router/api/ollama.py` | `OllamaDesiredStateStore` | desired Ollama state, sole writer |
| `EC/router/config/runtimes_loader.py` | `RegistryStore`, `RuntimeInstance` | Heavy profile projection |
| `EC/router/core/deploy_state.py` | `launch_schema.profile_revision` | deploy-state comparison |
| `EC/router/dtos/ui/factory.py` | `RuntimeInstance` | DTO construction |
| `M2/service.py` | `RegistryStore`, `OPEN_REFUSALS`, `ProductiveRegistryRefused`, `RUNNING_STATUS` | per-request reads |
| `M2/policy/governance_bundle.py`, `M2/flow/execution_router.py` | `RuntimeInstance`, `RUNNING_STATUS` | read-only projections / routing input |
| `EC/profiles/reconcile.py`, `EC/profiles/__main__.py` | `RegistryStore`, `is_state_root_registry`, `generator.generate_client_release` | reconciliation (reads only) |
| `E3/assessment/method_v2_summary.py` | `launch_schema` rules, `tooling.InstanceWriteModel` | Assessment projection validated by the Registry's rules |
| `persistence/cli.py` | `consistency_scan.CrossDbReferenceCheck`, `cli.restore_baseline_into` | cross-DB gate; recovery seed fallback (writes via Tooling) |
| `persistence/lane_provision.py`, `lane_reference.py` | `RegistryStore`, `RegistryTooling`, `InstanceWriteModel`, `check_generatable`, `launch_schema` | lane store provisioning |
| `persistence/reference_intake.py` | `RegistryStore`, `RegistryTooling` | release-build reference ADDs (no reconcile hook) |

Direction is one-way: `EC/registry` imports `EC/profiles` (contracts, hook factory); `EC/profiles`
never writes the Registry.

---

## Migrations

`os_organism/EC/registry/migrations/NNN_*.sql` (frozen history). Head **013**: 54 columns on
`runtime_instances`. Test helper: `test_support.apply_registry_migrations(db_path)` (idempotent,
`MigrationRunner`).

- Version drift is refused by the boot gate (`persistence preflight`: `NEEDS_MIGRATION`,
  `CODE_TOO_OLD`; exit 1, nothing starts), not by the services: a service started outside the
  launcher runs against whatever schema it finds.
- Dev lane: `python -m os_organism.persistence migrate up --db registry [--target N] [--dry-run]` on the
  lane interpreter. `--db` takes a logical name (no scratch file). A real apply takes a verified
  `pre_migration` `.db` snapshot first; a snapshot failure aborts the migration.
- Productive store: `migrate up` never applies (`RELEASE_MIGRATION_REQUIRED`, exit 1); off the active
  CURRENT every guarded command is refused. Pending registry migrations are applied only by a
  release, in the new release's own store generation: `os_organism/persistence/FACT_SHEET.md`,
  "Release migration".
- **Every new migration needs an owner declaration.** `migrations/rehearsal_declarations.py` defines
  `DECLARATIONS = {<version>: DeclaredChange | (DeclaredChange, …)}`
  (`persistence.store_compare.DeclaredChange`: `objects` — every table, index and trigger it creates,
  drops or alters; `assertion(before, after) -> [problems]`; `reason`; `intentional_loss=True` when it
  drops data on purpose, which makes the release ask approval of the measured loss). A `DROP COLUMN`
  rebuilds the table's named indexes, so each named index on that table (e.g. `idx_ri_*`) must be
  declared too. Without an entry a migration may change nothing but `_schema_version`:
  `release-preview` blocks it (`MIGRATION_UNDECLARED`). This directory has no
  `rehearsal_declarations.py` yet, so the next registry migration must add it.
- A migration test pins its own migration measured at it (`migrate_up(target=N)`), never at the head.

---

## Tests

From the lane root:

```powershell
.\.venv\Scripts\python.exe -m pytest os_organism/EC/registry -v --basetemp=<scratch-dir>
```

`<scratch-dir>` is a basetemp private to the lane. `tier_b` tests (shape/format only) run only in the
T3 full run; T1/T2 plans deselect them; this manual run includes them. The source-scan guards
(`test_generator_registration.py`, `test_registry_write_surface_guard.py`, `test_import_guard.py`)
read the working tree on disk, including untracked `.venv` trees under `os_organism/`.
