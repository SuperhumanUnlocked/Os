# S0 Service Registry — Fact Sheet

**Component:** `os_organism.EC.registry` (`os_organism/EC/registry/`)
**Purpose:** Shared library (no HTTP service) holding the authoritative desired state of runtime profiles: which model runs on which device with which container, endpoint, KV-cache settings, worker-governance limits and lifecycle state, in SQLite (WAL) imported directly by consumers. It owns validated writes, launch-manifest ingest and client release generation.
**Fact Sheet Version:** v2.0.0
**Describes Code Version:** Lane 1 `ff7274f31d65095996ee3903ec31f2b5e6530b19`
**Last Updated:** 2026-12-14
**Maintainer:** PM2 (BL-205 review stream)
**Status:** Production-Ready

---

## Interface

### Write surfaces and the read surface

`RegistryStore` writes are raw (no Pydantic, no client FK, no backup); validated writes go through `RegistryTooling`.

| Class | File | Purpose | Used by |
|---|---|---|---|
| `RegistryStore` | `store.py` | SQLite CRUD and the lifecycle SQL writers (`update_status`, `reconcile_dead_runtime_to_off`, `reconcile_alive_runtime_to_running`) | reads everywhere; writes only via the facades |
| `RegistryTooling` | `tooling.py` | validated writes: `InstanceWriteModel` (Pydantic) on the merged row, client FK to an **active** `governance.db` client, container-name collision refusal, JSON auto-backup before destructive writes, two post-commit hooks; writers return `WriteResult` | `cli.py`, `manifest_ingest.py`, `persistence.lane_provision`, `persistence.reference_intake` |
| `RuntimeLifecycleStore` | `runtime_lifecycle_store.py` | lifecycle facade (S2 single writer): `update_runtime_lifecycle`, `mark_runtime_off` → `update_status`; `mark_dead_runtime_off` → `reconcile_dead_runtime_to_off`; `mark_alive_runtime_running` → `reconcile_alive_runtime_to_running`; `read_lifecycle_for_client` | S2 Router |
| `OllamaDesiredStateStore` | `ollama_desired_state_store.py` | `runtime_desired_state` over the shared connection | S2 Router (`router/service.py`, `router/api/ollama.py`), sole writer |

Guards: `store.RAW_WRITE_METHODS` (`add_instance`, `update_instance`, `delete_instance`, `update_status`, `reconcile_dead_runtime_to_off`, `reconcile_alive_runtime_to_running`, `update_runtime_bounds`) is the SSOT of `tests/test_registry_write_surface_guard.py`, which refuses any call outside the sanctioned origins (it resolves the receiver, so facade and raw calls differ). `tests/test_import_guard.py`: `os_organism.MK.**` and `os_organism.EC.file_service.**` must not import `RuntimeLifecycleStore`.

### Opening a store

`RegistryStore(db_path=None, *, create=False)` (default `registry_db_path()`) asks `state_root.admit_state_path` **before** `sqlite3.connect` (not cached), then opens `mode=rw`, which never creates a file. Nothing is opened or created on a refusal.

| Code | Raised as | When |
|---|---|---|
| `NOT_PRODUCTION_ROOT` | `ProductiveRegistryRefused` (`RegistryOpenRefused`) | the DB lies under a productive marker (`<state root>\gepetto-productive-state-root.json`, any spelling: instance config, explicit path, junction alias) and the marker is invalid, or this code is not the active production release (outside build admission, below), or the marked root is not this release's configured state root. `create=True` does not lift it |
| `REGISTRY_MISSING` | `RegistryMissingError` (`RegistryOpenRefused`) | the file does not exist. Detail: under a marker `recover it: python -m os_organism.persistence recover --db registry`; otherwise `provision it explicitly (persistence CLI: migrate up --db registry)` |
| `UNMARKED_PRODUCTION_ROOT` | `UnmarkedProductionRoot` (`MarkedStateError`, raised unchanged) | the active production release opens a path in its own configured state root while that root is absent, unmarked or invalidly marked |
| `GENERATION_FROZEN` / `GENERATION_INCOMPLETE` / `FOREIGN_GENERATION` | `GenerationRefused` (`MarkedStateError`, raised unchanged) | store-generation rules (`os_organism/persistence/FACT_SHEET.md`, "Store generations") |

**Build admission exception:** an inactive candidate release is admitted to a marked path only inside an open `generation_build.BuildContext` whose `recheck()` passes, for a path inside the context's target (its own BUILDING generation of this release id and commit, no freeze record), on the configured state root (`state_root._admit_build`; full check order: `os_organism/persistence/FACT_SHEET.md`, "Store generations", **Build admission**). A failed check refuses `NOT_PRODUCTION_ROOT` with `; build admission: …`. This is how `release-build` (e.g. `persistence.reference_intake`) opens the new generation's Registry.

`RegistryOpenRefused` messages read `<CODE>: registry <path>: <detail>`. `store.OPEN_REFUSALS = (RegistryOpenRefused, MarkedStateError)`; every member carries `.code`. Surfacing: registry CLI prints `<command> | REFUSED | <CODE> | <path> <detail>` to stderr, exit 1, nothing written; Router fails startup (`FATAL: Registry load failed: …`); M2 opens per request, gets no store, logs/returns the code.

`create=True` (`mode=rwc`) is the explicit provisioning intent; no production code passes it and it never bypasses admission. Creators work outside `RegistryStore`: `persistence migrate up` (unmarked roots only), `persistence recover`, `release-build` (a new generation), `lane-provision`. Tests create through `test_support.apply_registry_migrations(db_path)` or `create=True`.

### Trigger seam and `WriteResult`

`add_instance`, `update_instance`, `delete_instance`, `import_instances`, `update_runtime_bounds` (raw bounds writer only via its `RegistryTooling` facade) return `WriteResult`:

| Field | Meaning |
|---|---|
| `committed` | the EC write applied; `bool(result)` is this |
| `profile_ids` | rows touched (the whole batch for an import; empty for a missing row) |
| `cleared` | rows removed before an import's insert; 0 elsewhere |
| `sync` | the reconcile answer (`ProfileSyncResult`, `EC/profiles/contracts.py`), or `None` when none was owed |

- **Committed-write boundary:** a failed sync never rolls back the committed write. The reconcile hook fires **at most once per write** (one call per import batch) and only when `ProfileChange.owes_reconciliation`: a generator-relevant column changed value (a diff, not the patch's key set; NULL→NULL owes nothing) **or** the profile changed client (`client_id` does not move `profile_revision`, but a move changes two clients' releases). A raising hook is reported as `REGISTRY_COMMITTED_PROFILE_SYNC_FAILED` (`EC/profiles/FACT_SHEET.md`, *Post-commit hook*).
- **Two hooks, opposite failure contracts:** `snapshot_hook` (`persistence.db_registry.make_auto_snapshot_hook`, best-effort `.db` curation snapshot after each sanctioned write) is swallowed; `reconcile_hook` is surfaced in `sync`.
- `cli._write_tooling` composes every CLI write: `RegistryTooling` + snapshot hook + `MKStore` of the `governance` DbSpec (`--governance-db` replaces it for one command; `mk_store=None` skips the FK, for fixtures) + the hook `_reconcile_hook_for` selects (*Reconcile authority — only the state root's Registry*). The real hook asks the production gate before reading the binding file (`EC/profiles/FACT_SHEET.md`, *Production gate*). `--no-reconcile` wires no hook (`sync=None`). The CLI prints the `sync` block after every write (`sync: not run (…)` when `None`).

### CLI

`python -m os_organism.EC.registry.cli [--db <path>] [--governance-db <path>] [-v] <subcommand> …` — top-level options precede the subcommand: `--db` (default: the state root's Registry), `--governance-db` (MK DB for the client FK; default: the governance DbSpec), `-v`.

**Productive Registry:** only from the production operator shell (`tools/release/README.md`, "Golden Path entries"; audit triad: `EC/device_agents/FACT_SHEET.md`, *Deploy channel (production operator shell)*). Any other code (dev lane, rehearsal, an inactive release outside build admission) is refused at the open (*Opening a store*).

```powershell
& $GP -m os_organism.EC.registry.cli <subcommand>
```

**Dev store** (lane, `data_dir` unset), from the lane root with the lane interpreter. It exists only after provisioning (`python -m os_organism.persistence migrate up --db registry`, or `os_organism/persistence/FACT_SHEET.md`, "Lane state rebuild"); until then every open is `REGISTRY_MISSING`.

```powershell
cd <LaneRoot>; $env:PYTHONPATH = "<LaneRoot>"
.\.venv\Scripts\python.exe -m os_organism.EC.registry.cli <subcommand>
```

| Command | Purpose |
|---|---|
| `list` | all instances, grouped by `model_id` |
| `show <runtime_profile_id>` | full detail; renders every provisionable column |
| `add-instance <id> <model_id> <runtime> --client-id <c> [--device spark] [--image] [--container-name] [--runtime-version] [--endpoint] [--health-url] [--port] [--start-script] [--stop-script] [--worker-capable] [--tool-parser] [--reasoning-parser] [--display-name] [--family] [--params] [--quantization] [--created-via {assessment,admin_bootstrap,admin_hotfix,migration}] [--created-by]` | staged insert: Pydantic, FK, container-name check; no generatability check (`PROFILE_COMPLETION_REQUIRED` until finished). Existing id → exit 1 |
| `intake <file> --created-via {assessment,admin_bootstrap}` | validated, **generatable** create (*`intake`*) |
| `intake-update <file>` | governed update; the path for qualified data (*`intake-update`*) |
| `update-instance <id> [--device] [--client-id] [--image] [--container-name] [--runtime-version] [--endpoint] [--health-url] [--port] [--start-script] [--stop-script] [--worker-capable 1\|0] [--dtype] [--model-revision] [--tool-parser] [--reasoning-parser] [--context-max-technical] [--context-ui-max] [--kv-cache-budget-max-technical] [--kv-cache-budget-ui-max] [--kv-cache-budget-default] [--kv-cache-dtype] [--kv-cache-dtype-allowed '<json array>'] [--worker-status {recommended,supported,experimental,paused}] [--default-max-tokens] [--default-temperature] [--worker-context-limit] [--cli-flags '<json>'] [--quirks '<json>'] [--display-name] [--family] [--params] [--quantization]` | **admin correction only**: partial patch, merged-row `InstanceWriteModel`, FK (on `--client-id`), container-name check; no unit/ordering/generatability check. Cannot change `runtime_profile_id`, `model_id`, `runtime`, status or provenance; cannot clear a column. No field → exit 1; missing row → `Instance not found`, exit 1 |
| `delete-instance <id>` | delete (pre-delete auto-backup) |
| `export [--output <path>]` | JSON snapshot of all instances (stdout without `--output`) |
| `import --source <path>` | clear + reinsert, all or nothing (*Bulk import — all or nothing*) |
| `import-baseline [--source <path>]` | restore the curated baseline (default `seeds/registry_baseline.json`, *Baseline restore*) |
| `ingest-manifest <manifest.yaml> [--addendum <overlay.yaml>] [--profile KEY]…` | *Launch manifest ingest* |
| `generate --client <id> --out <dir> [--dry-run]` | *Client release generator* |

Every writer (`add-instance`, `intake`, `intake-update`, `update-instance`, `delete-instance`, `import`, `import-baseline`, `ingest-manifest`) accepts `--no-reconcile` and `--allow-dev-root`; `--allow-dev-root` has **no effect**. Exit: `0` success; `1` refusal, error or store-open refusal; `2` client FK failed (unknown or retired MK client — fixed in MK) for `add-instance`, `update-instance`, `intake`, `intake-update`, `import`, `import-baseline`.

### `intake`

`intake <file> --created-via {assessment|admin_bootstrap} [--no-reconcile]`: one JSON or YAML object keyed by column names; structural columns (`cli_flags`, `quirks`, `kv_cache_dtype_allowed`, `strengths`) as objects/arrays (serialised with sorted keys). Checks before the write (`intake.plan_intake` → `intake._decide`), every offending field named in one pass:

| # | Check | Refuses on |
|---|---|---|
| 1 | key admissibility | `UNKNOWN_KEY` (not a column, incl. dropped columns), `NOT_WRITABLE` (quoting `INTAKE_NOT_WRITABLE[column]`) |
| 2 | JSON shape + `launch_schema.validate_launch_fields` | `WRONG_TYPE`, `OUT_OF_RANGE`, `NOT_CANONICAL`, `MALFORMED_JSON`, `CLI_FLAGS_SHAPE`, `ORDER_VIOLATION`, `CHAT_TEMPLATE_*` |
| 3 | identity keys present | `MISSING_REQUIRED_KEY` (stops before step 4) |
| 4 | `generator.check_generatable` on the unpersisted candidate | `REQUIRED_FIELD_NULL`, `UNSUPPORTED_RUNTIME`, `EMITTER_REFUSED`, `SCRIPT_NAME_NULL` / `SCRIPT_NAME_MISMATCH` (with the expected name) |
| 5 | against the open store | `DUPLICATE_PROFILE_ID` (never overwrites; use `intake-update`), `CONTAINER_NAME_COLLISION` |

- Refusal: `Refusing intake: <n> problem(s) in <file>`, each refusal, `Nothing was written.`, exit 1, no hook; unreadable file: `Refusing intake: …`, exit 1.
- Intake never rewrites a value (`ModelOpt_NVFP4` is refused with the canonical set named; canonicalisation belongs to `ingest-manifest`). `created_via` comes only from the flag; in the file it is `NOT_WRITABLE`.
- Success writes through `tooling.add_instance` (FK exit 2, snapshot, reconcile hook) and prints `Intake: <id> (<runtime>, created_via=…)`, `profile_revision: <digest>`, the `sync` block.
- Writability: `launch_schema.INTAKE_WRITABLE_COLUMNS` (47) + `INTAKE_NOT_WRITABLE` (7: `runtime_status`, `runtime_status_since`, `registered_at`, `last_updated`, `created_via`, `created_by`, `created_at`) = 54 columns; `intake_writable()` raises `LaunchVocabularyError` on an unclassified column. `launch_schema.FIELD_UNITS` declares type, unit and range per launch column (incl. `cli_flags.runtime.max_batch_size`); `validate_launch_fields` judges stated values, `check_generatable` judges absence.

### `intake-update`

`intake-update <file> [--no-reconcile]`: the file names `runtime_profile_id` and the columns it changes (a value replaces, `null` clears, an omitted key keeps). `intake.plan_update` merges onto the row and runs the same `_decide`.

| Rule | Behaviour |
|---|---|
| identity | `IDENTITY_COLUMNS` = `runtime_profile_id`, `model_id`, `runtime`, `device`; a different value is `IDENTITY_CHANGE` |
| absent row | `PROFILE_NOT_FOUND`, exit 1 |
| collision | `CONTAINER_NAME_COLLISION` before the write |
| write | only changed columns via `tooling.update_instance` → `Updated (intake): <id> (<columns>)`; nothing changed → `Unchanged: <id> (nothing written)`, exit 0; both print `profile_revision` |
| provenance | `created_via`, `created_by`, `created_at`, `registered_at`, lifecycle state untouched; `last_updated` moves |

### Launch manifest ingest

`manifest_ingest.py` writes frozen launch truth onto the rows of the manifest's `FROZEN` profiles, only through `RegistryTooling.update_instance`. CLI `ingest-manifest <manifest.yaml> [--addendum <overlay.yaml>] [--profile KEY]…` (manifest required, never defaulted). Exit 0 when nothing was refused (a non-empty worklist is not a failure), 1 otherwise; `Refusing ingest: …` for a run-level refusal.

- **Strict parse:** a key declared twice → `manifest unreadable` / `addendum unreadable`.
- **Two inputs:** the base manifest is byte-stable and never edited; later-recovered facts live in an operator-held overlay (`--addendum`) with entries `{value, source, base_line?, note?}` (`source` mandatory). Base evidenced wins; base `UNRECORDED` is filled by the overlay; both evidenced and different → `OVERLAY_CONFLICT` (profile refused). An overlay profile the base does not carry as `FROZEN` is refused. The report names each key's origin (`BASE` / `OVERLAY:<source>`).
- **`UNRECORDED` = NO WRITE:**

  | Manifest | Written as | Report class |
  |---|---|---|
  | a value | the value (canonicalised via `launch_schema` where a token set exists) | `written` |
  | `UNRECORDED` or absent | nothing; the column keeps its value | `UNRECORDED_SKIPPED` |
  | YAML `null` | the explicit-absence token where one exists (`none` for parsers); otherwise not written | — |
  | stated, deliberately not stored (`_LAUNCH_NOT_PERSISTED`, e.g. `model_native_max_position_embeddings`) | nothing | `NOT_PERSISTED` |

  `nulled` is empty by construction. Evidenced keys with no rule are `UNMAPPED` (escalate).
- **`PROJECTION_EVIDENCE`, never written:** `revision_flag_form`, `parser_flag_forms`, `extra_llm_api_config`, `endpoint_port`. The ingest **never writes `port`, `endpoint` or `health_url`** (operator-owned: one LLM per device, vLLM 8001, TensorRT 8002; `update-instance --port/--endpoint/--health-url`).
- **Derived script names:** `start_script = <container_name>_start.sh` (only with a `container_name`), `stop_script` = `vllm_stop.sh` / `trt_stop.sh`.
- **Never written:** sedcard fields other than `quantization`, worker governance, `kv_cache_budget_default` (`update-instance --kv-cache-budget-default`; a `*_ui_max` ceiling is never a default source).
- **Rows never created or deleted:** a `FROZEN` key without a row, or a `model.artifact` / `runtime.family` disagreeing with the row, refuses that profile. `QUALIFICATION_CANDIDATE` profiles are skipped. The patch is diffed against the row, so a re-run writes nothing.
- **`target_common_frame`** (addendum top level, scoped by `client_id`): its `mounts` apply to every FROZEN profile of that client, unioned with per-profile mounts; same name, different value → `MOUNT_CONFLICT`. A frame without `client_id`, or a frame mount without `source`, refuses the run.
- **`historical_mounts`** (per-profile overlay key): reported `NOT_PERSISTED … (HISTORICAL_NOT_PROJECTED)`, never ingested.
- **`cli_flags`:** an empty result is not written. `launch.environment` maps to `container.env`; a secret-named variable there, or a non-`str` value, refuses the profile. A non-string `mounts` entry (e.g. `external_tiktoken_cache: false`) is dropped and reported.

Per-profile report: `profile_revision` before/after, columns written (`set`), sources, `cli_flags` keys and before/after, `PROJECTION_EVIDENCE`, `UNRECORDED_SKIPPED`, `NOT_PERSISTED`, `UNMAPPED`, `RESOLUTION_REQUIRED` (launch columns still NULL, from `GENERATOR_RELEVANT_PROFILE_FIELDS`).

### Client release generator

`generator/` turns canonical rows into the artefacts a Device Agent runs. CLI `generate --client <id> --out <dir> [--dry-run]`: exit 1 when the client has no rows, on `GenerationError` (`Refusing release: …`), on any refused profile, or when `verify_specs` fails a written Spec; 0 only when every selected profile generated. Output is FLAT: `<profile_id>.yaml` Specs, `<container>_start.sh`, `<container>.llmargs.yaml` (TensorRT only), `<family>_stop.sh`; the deploy build splits it. `ReleaseResult.profile_bundle_id` is computed from the rendered files (a dry run reports the id the written release would carry); definition: `EC/device_agents/FACT_SHEET.md`, *Versioning and compatibility*.

| Piece | Where | What |
|---|---|---|
| orchestration | `generator/core.py` | emitter dispatch, `check_generatable`, collision guard, all-or-nothing write, `verify_specs` |
| vLLM emitter | `generator/vllm.py` (`runtime == "vllm"`) | Spec + start script, quantization lookup |
| TensorRT-LLM emitter | `generator/tensorrt.py` (`runtime == "tensorrt"`) | Spec + start script + derived `LlmArgs` config |
| script frame | `generator/scripts.py` | docker anatomy, labels, run manifest, family stop script |
| serialisation | `spec_generator.py` | filename (PK + `.yaml`), Spec YAML |

- **Refusal over invention:** a NULL emitter-required field refuses that profile by name and field (`REQUIRED_FIELD_NULL`); no runtime emitter → `UNSUPPORTED_RUNTIME`; an emitter's own refusal → `EMITTER_REFUSED`. vLLM requires `kv_cache_budget_default, context_ui_max, kv_cache_budget_ui_max, container_name, container_image, port, dtype, kv_cache_dtype, tool_parser, reasoning_parser` (`quantization`, `model_revision`, `served_model_name` optional, flag omitted when NULL). TensorRT: the same minus `dtype` / `kv_cache_dtype`, plus `cli_flags.runtime.max_batch_size` (nested paths via `core.resolve_field`).
- **Generatable means startable:** `Emitter.lifecycle_scripts(row)` returns `{start_script: "<container>_start.sh", stop_script: "<family>_stop.sh"}`; `check_generatable` refuses an empty column `SCRIPT_NAME_NULL` (provisioning gap, normal after a baseline restore) and a disagreeing one `SCRIPT_NAME_MISMATCH` (defect), with the expected name in `ProfileRefusal.expected`. The Router aborts a start with `AGENT_RESOLVE_INCOMPLETE` when the Agent-resolved `script_name` differs from `start_script` (`router/core/runtime_manager.py`).
- **Emitter registration:** `generator/__init__.py` imports every emitter module (registration is an import side effect, explicit, never discovered), so `from os_organism.EC.registry.generator import check_generatable` is complete. `tests/test_generator_registration.py` proves it and that no production module outside `EC/registry/` names an emitter.
- **Deterministic and all-or-nothing:** sorted emission, fixed key order, no timestamp/hostname/run id; files reach disk only after every selected profile emitted and the derived-filename collision check passed.
- **`verify_specs(out_dir)`** (after a non-dry-run write) runs the Device Agent's `_validate_spec` and `resolve` on each Spec's `defaults.kv_cache_budget`; `*.llmargs.yaml` excluded. Without a docker CLI (the MainHost) it logs `DOCKER_CLI_UNAVAILABLE` once and answers "no digest"; with one, an image docker does not hold is reported per image. Generated bytes depend on neither.
- **Emitter constants:** `constraints.kv_cache_budget.base_range.min = 0.5`, `step = 0.05`; ceiling = the row's `kv_cache_budget_ui_max`.
- **vLLM quantization lookup:** `modelopt_nvfp4` → `--quantization modelopt`; `modelopt_fp4` → itself; `mxfp4`, `fp8_checkpoint`, `compressed_tensors_nvfp4`, `modelopt_mixed` → no flag.
- **`cli_flags.runtime` rendering** (`scripts.runtime_flags`): sorted; vLLM kebab-case, TensorRT underscores; true boolean = bare flag, false boolean raises; other values one `shlex.quote`d word (JSON values such as `speculative_config` arrive as one argv element). `--trust-remote-code` / `--enable-auto-tool-choice` come from `cli_flags.runtime`, never a template; `HF_TOKEN` is family anatomy, forwarded by name.
- **Secrets are sourced, never inlined:** legacy scripts `.`-source `$HOME/.config/os_organism/secrets.env` (`scripts.SECRETS_ENV_PATH`) and forward secret variables by name. Env order: family names, then `env`, then `env_names`, first writer wins. Legacy mounts deduplicate by bind spec. Composed mounts require unique, manifest-bound destinations.
- **Provenance:** every container gets `--label gepetto.profile_id` / `--label gepetto.profile_revision` and writes `/tmp/gepetto_run_<container>.json`; no `--rm`, so the container stays inspectable after exit.

**TensorRT-LLM emitter:** artefacts per profile = Spec, `<container_name>.llmargs.yaml`, `<container_name>_start.sh`, plus family `trt_stop.sh`. Every profile gets a derived config and `--config`; `--revision` is the one revision flag. The three positionals are the Agent's runtime-overridable surface; no fact is written both on argv and in the config. Spec: `qualified.batch_size` replaces `qualified.kv_cache_dtype`; `exec_template.argv` = `['{kv_cache_budget}','{max_context}','{batch_size}']`. The config is mounted from `$(dirname "$0")`; the script aborts before `docker run` if it is missing.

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

---

## Confirmed composed intake

The Assessment handoff calls the existing intake CLI in a bound child. Private `_handoff.run` rebuilds the complete proposed client from the Registry, checks active MK ownership and validates the original launch before asking the Device. One selected composed profile can share a generation with stock profiles. A change of client or a second composed selection refuses.

On apply, reserve the Registry write transaction and hold Device single-flight through the synchronous hook. Only EC can request productive approval. It must read back exact approval before writing through RegistryTooling. The row timestamp associates a retained write intent with a committed CREATE or UPDATE so a lost Assessment recording can be completed. An intent alone proves no commit. UNCHANGED never writes the row. A committed write with failed sync remains committed.

## State

**DB:** `persistence.state_root.registry_db_path()`; layout, generations and admission: `os_organism/persistence/FACT_SHEET.md`, "Store generations".

| Code / root | Path |
|---|---|
| dev lane (`paths.data_dir` unset) | `<LaneRoot>\os_organism\var\data\registry\registry.db` |
| unmarked state root, pre-generation release, rehearsal | `<state root>\registry\registry.db` |
| generation-capable release on a marked state root | `<state root>\generations\<release id>\registry\registry.db` |

| Table | Class | Content |
|---|---|---|
| `runtime_instances` | durable, curated, seeded | runtime profiles, one row per `runtime_profile_id` |
| `runtime_desired_state` | transient, never seeded | desired Ollama lifecycle (`running`/`stopped`); absent row, unknown value or read error → `running` |

### Data model — `runtime_instances` (54 columns)

PK `runtime_profile_id` (e.g. `vllm-gptoss120b`). Dataclass `RuntimeInstance` (`models.py`, frozen, kw_only); parsed accessors `cli_flags_dict`, `quirks_dict`, `kv_cache_dtype_allowed_list`.

| Group | Fields | Notes |
|---|---|---|
| Identity | `runtime_profile_id`, `model_id`, `runtime`, `device`, `last_updated`, `registered_at` | `model_id` is a denormalized handle, no SQL FK |
| Provider binding | `client_id` (NOT NULL) | FK to an **active** `governance.db.clients` row, checked in `RegistryTooling` only |
| Container | `container_image`, `container_name`, `runtime_version` | `container_image` may be `<repo>:<tag>@sha256:<64 hex>`, carried verbatim. `RuntimeInstance.runtime_release` (property) names the release the image states (bare digest → `release unknown (…)`); the Router UI DTO shows it |
| Network | `endpoint`, `health_url`, `port` | endpoint required for `RUNNING` |
| Lifecycle scripts | `start_script`, `stop_script` | must name what the generator writes (`SCRIPT_NAME_*`) |
| Capabilities | `worker_capable` | the one worker-eligibility fact; an Assessment handoff restates it from `role_qualification` on every UPDATE (`os_organism/E3/assessment/FACT_SHEET.md`, "8d. Handoff to EC"). No `capabilities` / `max_seq_len` column (`max_seq_len` is a downstream DTO name fed from `context_ui_max`) |
| Canonical launch | `model_revision`, `dtype`, `tool_parser`, `reasoning_parser`, `chat_template`, `served_model_name` | NULL = UNRECORDED; parser tokens also admit `none` (evidenced absence). Token sets in `launch_schema.py` |
| KV-cache + context | `context_max_technical`, `context_ui_max`, `kv_cache_budget_max_technical`, `kv_cache_budget_ui_max`, `kv_cache_budget_default`, `kv_cache_dtype`, `kv_cache_dtype_allowed` (JSON array) | `kv_cache_budget_*` are GPU-memory fractions `0 < x <= 1`; `context_*` are token counts. `kv_cache_budget_ui_max` = Assessment-owned ceiling; `kv_cache_budget_default` = what the launch reads |
| Worker governance | `worker_status` (enum), `default_max_tokens`, `default_temperature`, `worker_context_limit`, `worker_context_ui_value` | `worker_context_ui_value` has no production reader outside this package |
| Runtime extras | `cli_flags` (JSON object, *`cli_flags` contract*), `quirks` (JSON object) | |
| Sedcard | `model_display_name`, `model_family`, `parameter_count`, `quantization`, `training_language`, `strengths`, `reasoning_depth`, `notes`, `work_quality`, `response_time_avg` | descriptive, except `quantization` (launch truth, revision-relevant). `model_display_name` required by the Router (`ProfileConfig.display`) |
| Warmup | `warmup_prompt`, `warmup_max_tokens`, `warmup_timeout_sec` | read-boundary defaults `Hi`, `8`, `30` (`store._row_to_instance`) |
| State | `runtime_status`, `runtime_status_since` | *Lifecycle state machine* |
| Provenance | `created_via` ∈ {`assessment`, `admin_bootstrap`, `admin_hotfix`, `migration`}, `created_by`, `created_at` | |

### Profile authority boundary

- `profile_revision()` (`launch_schema.py`) digests the 25 `GENERATOR_RELEVANT_PROFILE_FIELDS` under `REVISION_SCHEMA_TAG = "bl050.ap2.v3"`; changing the required field set must bump the tag. `chat_template` is `OPTIONAL_GENERATOR_RELEVANT_FIELDS`: digested only when stated (NULL = stock template, no flag, digest unchanged) and not in the ingest's `RESOLUTION_REQUIRED`.
- **`chat_template` rule** (`launch_schema.chat_template_violations`, shared by `validate_launch_fields`, the vLLM emitter and the Assessment projection): absolute POSIX in-image path, one shell word, no `..` (`CHAT_TEMPLATE_NOT_IN_IMAGE`); not under a `cli_flags.container.mounts` target (`CHAT_TEMPLATE_MOUNTED`; host templates open, BL-167); `container_image` ends in `@sha256:<64 hex>` (`CHAT_TEMPLATE_IMAGE_NOT_PINNED`). The vLLM emitter renders `--chat-template <path>` and refuses an ungoverned value (`EMITTER_REFUSED`); the TensorRT emitter refuses any stated template.
- The Router projects Registry facts without inventing a sequence length or warmup defaults. `RegistryProfileProjectionError` is **row-local**: `runtimes_loader.project_heavy_profiles` (boot loader, `RuntimeManager._get_live_profiles`) catches exactly that type per row, records a `ProfileProjectionIssue` and continues; every other exception propagates.
- `container_name`, start/stop scripts, effective launch and runtime ceilings are Device-Spec launch facts. `/api/profiles` is read-only and projects `kv_cache_budget_ui_max` as the only Registry launch bound; no Router/UI writer persists RuntimeLaunch preferences (the editable `kv_cache_budget` is browser-local plus optional process-start transport; Device Agent resolve validates).
- **Dropped columns stay dropped:** `import` and `import-baseline` refuse a JSON file carrying a dropped column, naming it and its migration (`cli._RETIRED_COLUMNS`: `max_seq_len` 011; `max_context_ui_value`, `max_context_ui_min`, `kv_cache_budget_ui_value`, `kv_cache_budget_ui_min`, `kv_cache_dtype_ui_value` 012; `capabilities` 013). A pre-drop state comes back only from the `pre_migration` `.db` snapshot (`registry\snapshots\`). Other unknown keys in an `import` file are dropped.

### `cli_flags` contract

Validated on every write path by `launch_schema.validate_cli_flags` (`CLI_FLAGS_SHAPE_ERROR`):

```json
{"runtime": {...},
 "container": {"env": {...}, "env_names": [...], "mounts": {...}}}
```

| Key | Rule |
|---|---|
| `runtime` | evidenced launch scalars that reach the serve command line, under manifest key names |
| `container.mounts` | `name -> "host:container[:ro]"` |
| `container.env_names` | names only, emitted `--env NAME`; only non-secret names are accepted and the Registry does not own the forwarded value |
| `container.env` | `NAME -> value` (both `str`), emitted `--env NAME=value` (shell-quoted); non-secret values only (e.g. `TIKTOKEN_RS_CACHE_DIR`). A non-secret variable under `env_names` forwards nothing unless the device sets it |

A name with a segment (split on `_`, case-insensitive) in `TOKEN|SECRET|KEY|PASSWORD|PASS|CREDENTIAL` is refused in either shape. `env` and `env_names` must be disjoint. Empty namespaces are omitted.

Composition v1 is a closed optional namespace for vLLM. Invocation selects image-supplied serve or explicit serve, an optional local model locator, and revision applicability. A local locator must be the model-view mount target and omits the runtime revision flag. The row still carries the immutable upstream revision. Asset entries bind each read-only mount key to a kind and manifest SHA256. Env and mounts remain exclusively under container. Duplicate declarations and stale or lossy updates refuse. An omitted cli_flags column preserves the original bytes. An explicit null clears the full column. On composed profiles, launch manifest ingest may corroborate existing facts and cannot replace them.

Every composed vLLM launch requires complete resource policy v1, including a watchdog with integer zero grace and exact context and sequence limits. Other thresholds are bounded positive integers. Model and image pins establish identity only. Historical bytes remain readable without granting launch authority.

Automatic sizing retains 26 GiB. Explicit GMU above that budget warns. The KV floor, equal memory and swap caps within the configured host reserve (16–26 GiB), and available memory covering the cap plus the configured extra (at least 4 GiB) are independent requirements. The evaluator uses supplied facts. Only the Device admits a start.

The optional composed vLLM runtime.engram_config is one canonical JSON string. The only arguments are {"cpu_offload":false}, {"cpu_offload":true}, {"checkpoint_mapped":true} and {"disk_offload":true}. The Spec and inert preview emit one --engram-config followed by that single word. Omission emits neither. This flag participates in the existing stored cli_flags revision and launch approval. A selector change requires requalification. The sole legacy exception requires explicit VLLM_PLE_CPU_OFFLOAD=1 without a native selector, the three read-only overlay targets for worker.py, ple_layer.py and connector.py, and a single ple mount at the declared VLLM_PLE_QUANT_DIR. Forwarding the selector is forbidden.

Composed profiles cannot supply the Agent's writable `/os-runtime-cache` tree, its library environment overrides or compilation cache redirects. The installed Agent checks effective forwarded values and image settings. The generator preserves structured arguments. Registry acceptance does not establish writer compatibility. The Agent isolates unknown selectors in private scratch and refuses cache redirects even inside nested arguments. D5 mappings and manifests cover read-only inputs only.

For composed vLLM, explicit_serve emits one vllm serve prefix for an empty entrypoint or the verified NVIDIA wrapper. The Device checks the pinned image and actual command. Upstream serving requires a fixed HF_HOME at a read-only cache mount and the exact revision argument. A local locator selects the sole model_view and omits the CLI revision while retaining the upstream pin in approval.

The composed vLLM Spec and inert preview bind 0.0.0.0 and the placed port, matching productive host networking. Regenerate and independently approve the exact output for Trial use. MainHost connects to the provisioned Device address. Local composed generation requires the explicit local-composition option, in dry-run and write modes. Both render the same bytes. Pass --asset-manifest once per distinct (mount_key, kind, manifest_sha256) binding and use an empty destination. The preview includes canonical expected JSON files named asset-<hex>.json. The deployment classifier rejects the preview marker and preview script. Default generation refuses composed rows. For a mixed release call generate_client_release with productive_composition=True and the exact asset_manifests. This option excludes local_composition. It retains the qualified Spec and profile revision, includes canonical D4 bytes in the bundle ID and replaces each composed preview script with an unconditional refusal. Device approval is separate. A preview is not an Agent, asset or launch receipt.

### Lifecycle state machine

`VALID_STATUSES = {OFF, LOADING, RUNNING, ERROR}` (uppercase only). `VALID_TRANSITIONS`: `OFF → LOADING`; `LOADING → RUNNING | ERROR`; `RUNNING → OFF | ERROR`; `ERROR → OFF`. `RegistryStore.update_status()` enforces membership, transitions, idempotency (same status: no write, `since` preserved), the endpoint invariant (`RUNNING` needs a non-empty endpoint except `ALWAYS_ON_RUNTIMES = {"ollama"}`), and writes `runtime_status_since` from the caller's `since` or the UTC clock. Writes touch only the named instance; single-active per device is not a DB invariant.

| Contract | Table | Walk |
|---|---|---|
| Dead → OFF `reconcile_dead_runtime_to_off` | `DEAD_RUNTIME_RECONCILE_PATH` | `LOADING → ERROR → OFF` · `RUNNING → OFF` · `ERROR → OFF` · OFF no-op |
| Alive → RUNNING `reconcile_alive_runtime_to_running` | `ALIVE_ATTACH_RECONCILE_PATH` | `OFF → LOADING → RUNNING` · `LOADING → RUNNING` · RUNNING no-op · `ERROR → OFF → LOADING → RUNNING` |

Both walk only `VALID_TRANSITIONS` edges (`test_store.py`), in one transaction (`_reconcile_along`; `_apply_edge` opens none): the row reaches the target or rolls back; intermediates are never observable. A non-Ollama row without endpoint cannot reach RUNNING (rolls back and raises). `runtime_status_since` moves only when an edge is walked. Sanctioned callers, pinned by file in `tests/test_registry_write_surface_guard.py`: `mark_dead_runtime_off` ← `EC/router/core/_reconciler.py`; `mark_alive_runtime_running` ← `EC/router/core/runtime_manager.py` (startup attach); `mark_runtime_off` ← none (an empty set is a tripwire; a first caller must be classified).

### Reconcile authority — only the state root's Registry

A device is converged only from the Registry of the active state root. One rule, `store.is_state_root_registry(db_path)`, compares the resolved, case-normalised path with `registry_db_path()`; it is **fail-closed** (an unresolvable state root answers `False`) and ignores the test-only `store._DEFAULT_DB_PATH` override.

| Entry | Where applied |
|---|---|
| Registry write hook | `cli._write_tooling` → `_reconcile_hook_for`, before the hook is wired |
| `python -m os_organism.EC.profiles reconcile` (operator, boot campaign, `--db`) and `reconcile_client_bundle` | `profiles.reconcile.reconcile_all`, before any release is generated |

A write to any other database (temp, copy, second root) **commits** and reports `ClientSyncStatus.NOT_STATE_ROOT_REGISTRY` for every touched client, aggregate `DEGRADED`. The direct `EC.profiles --db <other>` entry generates nothing, contacts no device and exits 2. Separate from the production gate (`is_production_root()`, where the **code** runs from); both apply.

### Container-name collisions

Rule `launch_schema.container_name_collisions` (NULL collides with nothing; a row is never its own collision):

| Path | Answer |
|---|---|
| `intake`, `intake-update` | `CONTAINER_NAME_COLLISION` in the one-pass report, exit 1 |
| `RegistryTooling.add_instance` / `update_instance` (`add-instance`, `update-instance`) | `ContainerNameCollisionError` (`.code`), exit 1 |
| `import`, `import-baseline` | batch against itself (and surviving rows when not clearing), before backup, clear or insert |
| schema / raw `RegistryStore` writes | not enforced (no UNIQUE constraint) |

### Bulk import — all or nothing

`RegistryTooling.import_instances(instances, *, clear_first=True)` is behind `import`, `import-baseline` and the persistence recovery seed fallback:

| Step | Rule |
|---|---|
| 1. batch check | repeated id → `DuplicateProfileIdError` (sorted ids); then `InstanceWriteModel` per row, client FK, container-name collisions. A refusal writes no backup and no row |
| 2. `pre_import` backup | with `clear_first=True` **fail-closed** (`ImportBackupError`, nothing cleared); otherwise best-effort |
| 3. clear + inserts | one SQLite transaction (`add_instance(..., commit=False)`); any failure rolls back and re-raises, no hook fires |
| success | one snapshot-hook call, one reconcile-hook call for the batch, `WriteResult.cleared` |

CLI: `import` exits 1 with `Error during import: <message>` (FK: exit 2).

### Baseline restore

`cli.restore_baseline_into(db_path, source, *, reconcile=True)` (behind `import-baseline` and the recovery seed fallback). Guards before any write: (1) source exists and is JSON; (2) envelope `db_role == "registry"`, `schema_owner == "EC"`, only table `runtime_instances`, only `seedable-public` columns (`classification_manifest.yaml`); (3) live L0 identity stamp (`role='registry'`, `owner='EC'`), else e.g. `No identity stamp (<db>). Expected role='registry' owner='EC'.`; (4) `_schema_version` equal to the baseline's `schema_version`; (5) no retired column; (6) **fail-closed** `pre_restore_baseline` backup, then the validated import (`clear_first=True`). `last_updated` / `registered_at` are synthesised (one UTC timestamp per run). Output: `Pre-restore backup: <path>`, then `Baseline restored: <n> instances (cleared=<k>) from <source>` (exit 0), `Error: …` (FK, exit 2) or `Refusing import: <detail>` (exit 1). The shipped seed carries 6 rows, all `client_id = internal_2`.

### Auto-backup

`tooling._auto_export` writes a JSON snapshot of all `runtime_instances` before `pre_import`, `pre_delete_<id>`, `pre_bounds_<id>` and `pre_restore_baseline`. Inserts and ordinary updates write none.

| Property | Rule |
|---|---|
| location | `<store.db_path parent>\backups`, per call |
| name | `registry_<YYYYmmdd>_<HHMMSS>_<operation>.json` (UTC), created exclusively; if taken `registry_<ts>_<operation>.<n>.json` (n = 2, 3, …); never overwritten. A failed write removes the reserved file and returns `None`; a hard crash mid-write can leave an empty or partial file |
| retention | newest `BACKUP_KEEP_LAST = 20` by name timestamp (mtime breaks ties); the file just written is never removed; non-matching files never touched |
| failure | `None`: fail-closed for the clearing import and `restore_baseline_into`; logged and ignored for delete, bounds update and non-clearing import. A failed rotation is logged and swallowed |

### Migrations

`migrations/NNN_*.sql` (frozen history), head **013** (54 columns). Test helper `test_support.apply_registry_migrations(db_path)` (idempotent, `MigrationRunner`).

- Version drift is refused by the boot gate (`persistence preflight`: `NEEDS_MIGRATION`, `CODE_TOO_OLD`; exit 1), not by the services: a service started outside the launcher runs against whatever schema it finds.
- Dev lane: `python -m os_organism.persistence migrate up --db registry [--target N] [--dry-run]` (logical name, no scratch file); a real apply takes a verified `pre_migration` `.db` snapshot first, and a snapshot failure aborts it.
- Productive store: `migrate up` never applies (`RELEASE_MIGRATION_REQUIRED`, exit 1); off the active CURRENT every guarded command is refused. Pending migrations are applied only by a release in its own store generation (`os_organism/persistence/FACT_SHEET.md`, "Release migration").
- **Rehearsal declarations:** every new migration needs an entry in `migrations/rehearsal_declarations.py`, `DECLARATIONS = {<version>: DeclaredChange | (DeclaredChange, …)}` (`persistence.store_compare.DeclaredChange`: `objects` — every table, index and trigger it creates, drops or alters; `assertion(before, after) -> [problems]`; `reason`; `intentional_loss=True` when it drops data on purpose, so the release asks approval of the measured loss). A `DROP COLUMN` rebuilds the table's named indexes, so each named index on that table (e.g. `idx_ri_*`) must be declared too. Without an entry a migration may change nothing but `_schema_version`; `release-preview` blocks it (`MIGRATION_UNDECLARED`). The file does not exist yet: the next registry migration must add it.
- A migration test pins its own migration measured at it (`migrate_up(target=N)`), never at the head.

---

## Fresh-host provisioning

The Registry's part of bringing a host to "can generate a release and converge it onto a device"; not a complete host installation.

**1 — Name the state root.** `paths.data_dir` in `<instance dir>\runtime.local.json`, an absolute path outside the release root (`os_organism/config/FACT_SHEET.md`, "State root"). A productive state root carries the operator-created marker `<state root>\gepetto-productive-state-root.json` (`persistence.state_root.productive_marker`); code never creates it. Verify from the production operator shell: `& $GP -m os_organism.persistence release-identity` ends `production=True`.

**2 — Which case.**

| Case | How the store comes to exist |
|---|---|
| unmarked root (dev lane, scratch, rehearsal of these steps) | steps 3–5 |
| a productive root running a release | the release's own generation, built by `release-build` from the outgoing `current` (`os_organism/persistence/FACT_SHEET.md`, "Release migration" and "Store generations"); a lost store returns only through `python -m os_organism.persistence recover --db registry` |
| a new productive root without `current` | no supported path: no installer, and `release-build` needs an outgoing `current` (persistence FACT_SHEET, "Store generations", Limits). The active release refuses its own unmarked state root (`UNMARKED_PRODUCTION_ROOT`), so steps 3–5 cannot run from the production shell there |

`python -m os_organism.persistence status` names the gap; nothing is auto-created or auto-migrated at boot. Under a marker the recovery line is `recover --db registry` (missing) or `os.cmd release <tag>` (outdated), never `migrate up`.

**3 — Create the schema** (unmarked root only): `python -m os_organism.persistence migrate up --db registry` → applies 001…013 and creates the parent directory.

**4 — Stamp identity** (unmarked root only): `python -m os_organism.persistence stamp --db registry`. Without it step 5 refuses `Refusing import: No identity stamp (…registry.db). Expected role='registry' owner='EC'.` The bare `stamp` stamps every boot-gated DB (registry, governance, access); name `--db registry`.

**5 — Restore the curated baseline:** `python -m os_organism.EC.registry.cli import-baseline --no-reconcile` → `Baseline restored: 6 instances …` with a pre-restore backup. The MK client the rows name (`internal_2`) must exist and be active in governance, else exit 2.

**6 — Provision the per-host operator fields.** ⚠ **A fresh host cannot skip this step.** The six `seedable-local` columns (`endpoint`, `health_url`, `port`, `container_name`, `start_script`, `stop_script`; `classification_manifest.yaml`) are never in a baseline, and the generator refuses a row without `port` / `container_name` (`REQUIRED_FIELD_NULL`) or with an empty script column (`SCRIPT_NAME_NULL`). Per profile:

```powershell
& $GP -m os_organism.EC.registry.cli update-instance <profile_id> `
    --container-name <name> --port <port> `
    --start-script <name>_start.sh --stop-script <family>_stop.sh --no-reconcile
```

`<family>_stop.sh` is `vllm_stop.sh` or `trt_stop.sh`; the refusal prints the expected names (`ProfileRefusal.expected`). `--no-reconcile` on each write, converge once at the end. Before this step `reconcile --all` reports `PROVISIONING_REQUIRED` (exit 2), not a refusal (`EC/profiles/FACT_SHEET.md`, *Refusal classification*). That degrades reconciliation only: MainHost startup continues (exit 2 is a boot warning, Profiles exit-class contract), but the client's profiles are not generated or deployed until this step is done. `kv_cache_budget_default` is `seedable-public` and comes back populated; set it (`--kv-cache-budget-default`) only where the ruling differs.

**7 — Ingest the frozen launch manifest**, if this host owns one: `& $GP -m os_organism.EC.registry.cli ingest-manifest <manifest.yaml> [--addendum <overlay.yaml>] --no-reconcile`. This fills `cli_flags` (mounts, env, launch args); without it a baseline-only host generates valid artefacts, but not the ones the device was observed running. The ingest does not refresh the seed (*Seed baseline vs ingested state*).

**8 — Place the deployment binding:** `deployment_targets.yaml` at the **state root** (`state_root.deployment_binding_path()`), not beside the device-agent code; template `os_organism/EC/device_agents/deploy/deployment_targets.yaml.template`. Mandatory keys per binding (the binding name is the YAML key): `target_type`, `host`, `ssh_user`, `client_id`, `agent_id`, `device_id`, `device_name`, `uv_bin`; `device_id` is provisioned, never the hostname. Until the file exists `reconcile --all` reports `UNBOUND` with a `profile_bundle_id`:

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

`build` writes `<state root>\dist\bundle-<release_id>.tar.gz` unless `--output` is given. For a device never provisioned, `deploy bootstrap --target <binding_name> --bundle <bundle.tar.gz>` replaces the last line (one-time, interactive; writes `identity.json` from the binding).

**10 — Prove convergence:** `& $GP -m os_organism.EC.profiles reconcile --all --json` must answer `UNCHANGED` for the client with the `profile_bundle_id` the build carried. `UNCHANGED` or `ACTIVATED` with a different `profile_bundle_id` is bundle-id drift: the Registry generates a release other than the one built in step 9, and `ACTIVATED` means the reconcile has now shipped the Registry's release. Any other status is a classified reconcile outcome, not drift: act on its class (`EC/profiles/FACT_SHEET.md`, *Aggregation*; e.g. `UNREACHABLE`, `DEPLOYMENT_BUSY` retry; `PROVISIONING_REQUIRED` → step 6; `UNBOUND` → step 8; `REFUSED` → fix the row).

---

## Seed baseline vs ingested state

A curated write never refreshes `seeds/registry_baseline.json` (pinned by the write-surface guard), so after an ingest or any curation the seed lags the DB until an operator exports it: `python -m os_organism.persistence export-baseline --db registry` — **dev checkout only** (refused `NOT_DEV_CHECKOUT` on a release root), run against a dev store carrying the curated rows, and the result is committed. Only `seedable-public` columns are exported; `port`, `endpoint`, `health_url`, `container_name` and the script columns are `seedable-local`, so no baseline carries or restores them and every host sets them once (*Fresh-host provisioning*, step 6).

---

## Dependencies

**Requires:** `persistence.state_root` (`registry_db_path()`, `admit_state_path`), `persistence.db_registry` (snapshot hook), MK `governance.db` (client FK), `EC/profiles` (contracts, `make_reconcile_hook`; one-way: `EC/profiles` never writes the Registry), Device Agent `_validate_spec` / `resolve` (`verify_specs`).

| Used by | Symbols | Use |
|---|---|---|
| `EC/router/service.py`, `bootstrap.py` | `RegistryStore`, `RuntimeLifecycleStore`, `OllamaDesiredStateStore`, `ALWAYS_ON_RUNTIMES` | one startup store (FATAL on an open refusal); startup reconciliation over Heavy rows |
| `EC/router/core/runtime_manager.py`, `_reconciler.py` | `RegistryStore`, `RuntimeLifecycleStore`, `check_generatable`; `_reconciler` imports none (a `LifecycleWriter` protocol) | reads, generatability gate; sole attach / dead-runtime writers |
| `EC/router/api/clients.py`, `api/profiles.py`, `api/ollama.py` | `RegistryStore`, `OllamaDesiredStateStore` | read-only DTOs; `api/profiles.py` calls `EC.profiles.reconcile_client_bundle`; Ollama desired state |
| `EC/router/config/runtimes_loader.py`, `core/deploy_state.py`, `dtos/ui/factory.py` | `RegistryStore`, `RuntimeInstance`, `launch_schema.profile_revision` | Heavy profile projection, deploy-state comparison, DTOs |
| `M2/service.py`, `M2/policy/governance_bundle.py`, `M2/flow/execution_router.py` | `RegistryStore`, `OPEN_REFUSALS`, `ProductiveRegistryRefused`, `RuntimeInstance`, `RUNNING_STATUS` | per-request reads, routing input |
| `EC/profiles/reconcile.py`, `__main__.py` | `RegistryStore`, `is_state_root_registry`, `generator.generate_client_release` | reconciliation (reads only) |
| `E3/assessment/method_v2_summary.py` | `launch_schema` rules, `tooling.InstanceWriteModel` | Assessment projection |
| `persistence/cli.py`, `lane_provision.py`, `lane_reference.py`, `reference_intake.py` | `consistency_scan.CrossDbReferenceCheck`, `cli.restore_baseline_into`, `RegistryStore`, `RegistryTooling`, `InstanceWriteModel`, `check_generatable`, `launch_schema` | cross-DB gate, recovery seed fallback, lane provisioning, release-build ADDs (no reconcile hook) |

---

## Gotchas

- **Raw writes bypass everything:** `RegistryStore` writers skip validation, FK, collision check and backup; the write-surface guard fails any unsanctioned caller.
- **`update-instance` cannot clear:** unset flags are not sent; clear a column through `intake-update` with `null`.
- **Baseline restore leaves the profiles ungeneratable** (not the MainHost unstartable) until step 6 of *Fresh-host provisioning*: `SCRIPT_NAME_NULL` / missing `port` / `container_name` → `PROVISIONING_REQUIRED`, reconcile exit 2, startup continues.
- **A write to a copy commits** but converges nothing (`NOT_STATE_ROOT_REGISTRY`).

---

## Test/Smoke

```powershell
.\.venv\Scripts\python.exe -m pytest os_organism/EC/registry -v --basetemp=<scratch-dir>
```

From the lane root; `<scratch-dir>` private to the lane. `tier_b` tests run only in T3 (T1/T2 deselect them; this manual run includes them). The source-scan guards (`test_generator_registration.py`, `test_registry_write_surface_guard.py`, `test_import_guard.py`) read the working tree on disk, including untracked `.venv` trees under `os_organism/`.
