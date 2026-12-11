# S0 Service Registry — Fact Sheet

**Component:** `os_organism.EC.registry`
**Path:** `os_organism/EC/registry/`

---

## What it is

**Shared library, no HTTP service.** Single source of truth for runtime profile data: which model runs on which device with which container, network endpoint, KV-cache settings, worker-governance limits, and lifecycle state. Backed by SQLite (`<state root>/registry/registry.db`, WAL mode; the state root is `paths.data_dir`, resolved by `os_organism.persistence.state_root`, `var/data` in a worktree). All consumers import a store class directly — no IPC.

Two tables:

| Table | Class | Content |
|---|---|---|
| `runtime_instances` | durable, curated, seeded | the runtime profiles (one row per `runtime_profile_id`) |
| `runtime_desired_state` | transient runtime state, never seeded | the operator's desired Ollama lifecycle (`running`/`stopped`); an absent row or any read error resolves to `running` (`ollama_desired_state_store.py`) |

---

## Write surfaces and the read surface

Choosing the right class matters — using `RegistryStore` directly for writes bypasses Pydantic validation and cross-DB FK checks.

| Class | File | Purpose | Who uses it |
|-------|------|---------|-------------|
| `RegistryStore` | `store.py` | Low-level SQLite CRUD. No validation. Lifecycle SQL writers (`update_status`, `reconcile_dead_runtime_to_off`, `reconcile_alive_runtime_to_running`). | Reads everywhere; writes only via the wrappers below |
| `RegistryTooling` | `tooling.py` | Validated write surface: Pydantic invariants + cross-DB FK to *active* `governance.db.clients` + container-name collision refusal. JSON auto-backup before import, delete and runtime-bounds updates. Five writers return `WriteResult`. | `cli.py` and `manifest_ingest.py`. Other validated writers should also go through here |
| `RuntimeLifecycleStore` | `runtime_lifecycle_store.py` | Lifecycle write/read surface for S2 (single writer). **5 methods**: `update_runtime_lifecycle` and `mark_runtime_off` → `update_status`; `mark_dead_runtime_off` → `reconcile_dead_runtime_to_off`; `mark_alive_runtime_running` → `reconcile_alive_runtime_to_running`; `read_lifecycle_for_client` (read-only). | S2 Router, per the sanctioned-caller pins below |
| `OllamaDesiredStateStore` | `ollama_desired_state_store.py` | Thin facade over the shared `RegistryStore` connection for `runtime_desired_state` | S2 Router (`router/service.py`, `router/api/ollama.py`), sole writer |

Cross-DB import isolation enforced by `tests/test_import_guard.py`:
- `os_organism.MK.**` must NOT import `RuntimeLifecycleStore`
- `os_organism.EC.file_service.**` must NOT import `RuntimeLifecycleStore`

**Opening a store.** `RegistryStore(db_path=None, *, create=False)` (default
path: `state_root.registry_db_path()`) refuses with a `RegistryOpenRefused`
(`RuntimeError`) carrying `.code`; the message leads with the code:
`<CODE>: registry <path>: <detail>`. Nothing is opened or created on a refusal.

| Code | Class | When |
|------|-------|------|
| `NOT_PRODUCTION_ROOT` | `ProductiveRegistryRefused` | the DB lies under a productive-state-root marker (`state_root.productive_marker`, via any spelling incl. instance config, explicit path, junction alias) and the code is not `is_production_root()`. Checked **before** `sqlite3.connect`; marker first, so an unmarked path never reads a release manifest; not cached. `create=True` does not lift it |
| `REGISTRY_MISSING` | `RegistryMissingError` | the DB does not exist — default or explicit path, production or dev. The ordinary open is **one** SQLite connect with `mode=rw`, which never creates a file; when it fails and the path does not exist, the failure is `REGISTRY_MISSING`. No race between a check and the open can create a file. The detail names the next step: under a productive marker `recover it: python -m os_organism.persistence recover --db registry`; otherwise `provision it explicitly (persistence CLI: migrate up --db registry)` |

`create=True` is the explicit provisioning intent (`mode=rwc`: directory and
empty DB created when absent); it never bypasses the marker guard. No
production code passes it. The legitimate creators work outside
`RegistryStore`: `persistence migrate up` on an unmarked root only, and recovery (on a productive root only under a qualified-recovery authority; snapshot restore; the
seed fallback migrates and stamps the fresh file through the persistence runner
before the baseline import opens the store), `seed` and `adopt`. Tests create
through `test_support.apply_registry_migrations` or `create=True`.

How callers surface a refusal: the Router fails its startup (`FATAL: Registry
load failed: <CODE>: …`); M2 opens per request and gets no store, logging the
code; the registry CLI does not catch it (the command ends with the exception,
exit 1).

`store.RAW_WRITE_METHODS` is the machine-checkable list of raw writers
(`add_instance`, `update_instance`, `delete_instance`, `update_status`,
`reconcile_dead_runtime_to_off`, `reconcile_alive_runtime_to_running`,
`update_runtime_bounds`); `tests/test_registry_write_surface_guard.py` reads it
as SSOT and refuses any call outside the sanctioned origins.

### Trigger seam and `WriteResult`

Five writers are *generator-relevant*: `add_instance`, `update_instance`,
`delete_instance`, `import_instances`, and `update_runtime_bounds` (the raw
bounds writer is not callable outside its `RegistryTooling` facade). All five
return a `WriteResult`:

| Field | Meaning |
|-------|---------|
| `committed` | the EC write applied. `bool(result)` is this |
| `profile_ids` | the rows the write touched (the whole batch for an import) |
| `cleared` | rows removed before an import's insert; 0 elsewhere |
| `sync` | the reconciliation answer, or `None` when none was owed |

`sync` is a `ProfileSyncResult` from `os_organism/EC/profiles/contracts.py` —
`EC/profiles` is the profile-reconcile seam, and `registry` imports it, never
the reverse. Two vocabularies stay apart: the EC write is committed either way,
and a failed sync never rolls it back. A hook that *raises* is caught and
reported as `REGISTRY_COMMITTED_PROFILE_SYNC_FAILED`, because the row is
already written by the time it runs.

The hook fires **at most once per write** (one call for a whole
`import_instances` batch, not one per row) and only when the write actually
left something to converge — either a generator-relevant column changed
value, or the profile changed client. The second ground matters because
`client_id` is deliberately *not* in `GENERATOR_RELEVANT_PROFILE_FIELDS` (it
is a target dimension and must not move `profile_revision`), yet a move
changes two clients' desired releases. Membership is a **diff**, not the
patch's key set: the NULL→NULL rewrite an idempotent ingest performs on every
unevidenced fact moves no revision and owes no reconcile.

The reconciler is wired. `cli._write_tooling` composes `RegistryTooling` with
the hook `_reconcile_hook_for` selects (see *Reconcile authority*), so a
generator-relevant write converges the device before the command returns and
the CLI prints the `sync` block. The hook asks the production gate first
(`EC/profiles` `production_refusal`, before the binding file is read): off the
active production release, or on one whose state root is absent or unmarked
(`UNMARKED_PRODUCTION_ROOT`), every touched client reports `NOT_PRODUCTION_ROOT`
with that refusal as its detail and no device is contacted. `--no-reconcile` is the opt-out and is the only way
a write still returns `sync=None`.

`RegistryTooling`'s two hooks have deliberately opposite failure contracts:
`snapshot_hook` (`persistence.db_registry.make_auto_snapshot_hook`, a
best-effort `.db` curation snapshot after each sanctioned write) is swallowed;
`reconcile_hook` is surfaced. Neither can break the other.

---

## Data model — `runtime_instances` (54 columns)

PK = `runtime_profile_id` (e.g. `vllm-qwen32b-fp4`). Dataclass: `RuntimeInstance` in `models.py`, frozen + kw_only.

Field groups, condensed:

| Group | Notable fields | Notes |
|-------|----------------|-------|
| Identity | `runtime_profile_id`, `model_id`, `runtime`, `device`, `last_updated`, `registered_at` | `model_id` is a denormalized handle, no SQL FK |
| Provider binding | `client_id` (NOT NULL) | Cross-DB FK to `governance.db.clients`, validated in `RegistryTooling` only. The client must also be **active**: a profile on a retired client is a desired release with no target. The productive CLI composition (`cli._write_tooling`) wires `MKStore` from the `governance` DbSpec (`--governance-db` replaces it for one command), so the FK is live rather than merely available; `mk_store=None` still skips it for bootstrap and fixtures |
| Container | `container_image`, `container_name`, `runtime_version` | `RuntimeInstance.runtime_release` (property, `models.runtime_release`): the release the stored `container_image` states — the tag of `repo:tag` / `repo:tag@sha256:…` with a short family for `nvcr.io/nvidia/vllm` (vLLM), `nvcr.io/nvidia/tensorrt-llm/release` (TRT-LLM), `vllm/vllm-openai` (vLLM upstream), else the repository itself; a bare digest is `release unknown (…)`. Never a table of known digests, never a typed label. Not a column, not in the revision; the Router lists it. `container_image` may be `<repo>:<tag>@sha256:<64 hex>` (composed by the Assessment handoff from a digest-only Subject + verified tag): intake, the chat_template digest-pin rule and both emitters carry it verbatim, nothing in EC/agent parses it, docker resolves the digest. `container_name` is unique per Registry by the validated writers, not by the schema (*Container-name collisions*) |
| Network | `endpoint`, `health_url`, `port` | Endpoint required when `runtime_status = RUNNING` (invariant, see lifecycle below) |
| Lifecycle scripts | `start_script`, `stop_script` | Generated by `generator/`; there are no checked-in device-agent copies — the Registry rows are the only source |
| Capabilities | `worker_capable` | `worker_capable` is the ONE worker-eligibility fact; for a handoff-written row it is the ruled run's `role_qualification` (QUALIFIED → true), restated on every UPDATE (Assessment FACT_SHEET §8d). There is no `capabilities` column and no `max_seq_len` column; the name `max_seq_len` lives on DOWNSTREAM as a DTO field (`ProfileConfig.max_seq_len`, `UnifiedProfileDTO.max_seq_len`), fed from `context_ui_max` — a wire name, not this table's |
| Canonical launch | `model_revision`, `dtype`, `tool_parser`, `reasoning_parser`, `chat_template`, `served_model_name`, `kv_cache_budget_default` (+ `quantization`, stored in the sedcard block but classified launch truth) | NULL = UNRECORDED (no evidence); parser tokens additionally admit `none` = evidenced absence. Token sets in `launch_schema.py` |
| KV-cache + Profile-Start | `*_max_technical`, `*_ui_max`, `kv_cache_budget_default`; `kv_cache_dtype`, `kv_cache_dtype_allowed` (JSON array) | `kv_cache_budget_ui_max` is the Assessment-owned read-only RuntimeLaunch operator ceiling; `kv_cache_budget_default` is what the launch path reads |
| Worker Governance | `worker_status` (enum), `default_max_tokens`, `default_temperature`, `worker_context_limit`, `worker_context_ui_value` | `worker_context_ui_value` is worker-governance truth with live readers, and is NOT RuntimeLaunch authority or transport — its `_ui_value` suffix is not a semantics |
| Runtime extras | `cli_flags` (JSON object), `quirks` (JSON object) | Pydantic-validated in Tooling |
| Sedcard (denormalised) | `model_display_name`, `model_family`, `parameter_count`, `quantization`, `training_language`, `strengths`, `reasoning_depth`, `notes`, `work_quality`, `response_time_avg` | Descriptive, except `quantization`: it is stored here but reaches the vLLM command line, so it is classified launch truth and is revision-relevant (see above). `model_display_name` is required by the Router (`ProfileConfig.display`); an Assessment handoff writes it DERIVED (`<name> (<publisher>)`, Assessment FACT_SHEET §8d) on CREATE and re-derives it on UPDATE |
| Warmup | `warmup_prompt`, `warmup_max_tokens`, `warmup_timeout_sec` | |
| State | `runtime_status`, `runtime_status_since` | See lifecycle below |
| Provenance | `created_via` (enum), `created_by`, `created_at` | `created_via ∈ {assessment, admin_bootstrap, admin_hotfix, migration}` |

`RuntimeInstance` exposes parsed values via `cli_flags_dict`, `quirks_dict`,
and `kv_cache_dtype_allowed_list`.

### Profile authority boundary

- Registry owns the context ceiling (`context_ui_max`), the worker-eligibility
  flag, and warmup values.
- `profile_revision()` (`launch_schema.py`) digests the 25 generator-relevant
  fields (`GENERATOR_RELEVANT_PROFILE_FIELDS`) under tag
  `REVISION_SCHEMA_TAG = bl050.ap2.v3`. Membership follows a field's role, not
  its column block: `quantization` counts, `model_display_name` does not.
  `chat_template` is `OPTIONAL_GENERATOR_RELEVANT_FIELDS`: digested **only when
  the row states one**. A NULL template emits no flag and leaves the digest
  exactly as without the field; a stated template emits `--chat-template` and
  moves the digest. The template stays out of `RESOLUTION_REQUIRED` (NULL is
  the stock template, not a gap). Narrowing or widening the required set
  bumps the tag — two tags read the same row differently and must not agree
  on a digest.
- **`chat_template` rule** (`launch_schema.chat_template_violations`, one rule
  for intake/`intake-update` via `validate_launch_fields`, the vLLM emitter and
  the Assessment projection): a stated template must be an absolute POSIX path
  inside the container image (`CHAT_TEMPLATE_NOT_IN_IMAGE` otherwise:
  relative, host-shaped, `..`, or not one shell word), must not lie under a
  `cli_flags.container.mounts` target (`CHAT_TEMPLATE_MOUNTED`: a mounted
  template is a host file — open: BL-167), and `container_image` must be
  digest-pinned `<repo>@sha256:<64 hex>` (`CHAT_TEMPLATE_IMAGE_NOT_PINNED`):
  the template's identity is the image digest. The vLLM emitter renders
  `--chat-template <path>` (and the Spec `fixed_flags` entry) and refuses an
  ungoverned value (`EMITTER_REFUSED`), so a value the manifest ingest wrote
  past intake cannot reach a command line. The TensorRT emitter projects no
  template and refuses a row stating one, rather than digesting an inert value.
- Router validates and projects those facts without inventing a sequence
  length or warmup defaults. Worker eligibility is projected from
  `worker_capable`. Missing or invalid profile facts raise a sanitized
  `RegistryProfileProjectionError`. **That failure is row-local**: both
  producers of Heavy profiles — the boot loader and
  `RuntimeManager._get_live_profiles` — go through
  `runtimes_loader.project_heavy_profiles`, which catches exactly that
  exception per row, records a `ProfileProjectionIssue` and continues. One
  unprojectable row is omitted from that pass and no other profile is
  affected; it is not a boot failure and it does not empty the catalog.
  Containment is by TYPE, not by breadth: every other exception propagates
  untouched, because an unreadable database or a bug in the projection is not
  a statement about a single row, and swallowing it is how a Router comes up
  serving silence and calls it success. The issue list is the result of THIS
  pass and is never appended to, so a row repaired between two passes simply
  does not appear in the second one.
- Registry read-boundary warmup defaults remain `Hi`, `8`, and `30`;
  downstream projections carry the resulting values directly.
- `container_name`, start/stop scripts, effective launch, and runtime ceilings
  remain Device-Spec launch facts.

### RuntimeLaunch boundary

- `/api/profiles` is read-only and projects `kv_cache_budget_ui_max` as the
  sole Registry launch-bound fact needed by RuntimeLaunch. It projects no
  writable `*_ui_value`, profile preference, or Device-Spec launch fact.
- No productive Router/UI writer persists RuntimeLaunch preferences into the
  Registry (there is no `update_runtime_ui_values`).
- The sole editable Heavy value, `kv_cache_budget`, is browser-local preference
  plus optional process-start transport. Registry supplies its operator ceiling;
  Device Agent resolve owns final launch validation. The selection itself is
  not Registry profile authority.
- **Dropped columns stay dropped on import.** `import`/`import-baseline` refuse
  a JSON file carrying a column the schema no longer has, by name and with the
  migration that dropped it (`cli._RETIRED_COLUMNS`: `max_seq_len` 011, the
  five legacy UI columns `max_context_ui_value`, `max_context_ui_min`,
  `kv_cache_budget_ui_value`, `kv_cache_budget_ui_min`,
  `kv_cache_dtype_ui_value` 012, `capabilities` 013), rather than dropping the
  keys in silence. The way back to a pre-drop state is the whole-file
  `pre_migration` `.db` snapshot `migrate up` writes beside the database.

---

## Launch manifest ingest

`manifest_ingest.py` writes frozen launch truth onto the rows of the manifest's
`FROZEN` profiles. CLI: `ingest-manifest <manifest.yaml> [--addendum
<overlay.yaml>] [--profile KEY]` — the manifest path is a required positional,
never defaulted, so no run can ingest a manifest nobody named. Every write goes
through `RegistryTooling.update_instance`; the module holds no `RegistryStore`
reference. Exit 0 when nothing was refused (a non-empty worklist is not a
failure), 1 otherwise.

Both files are parsed strictly: a mapping that declares one key twice is
refused as `manifest unreadable` / `addendum unreadable` rather than resolved
last-wins. The merge rule below reasons about one value per key per side, so a
key written twice on either side would silently drop the losing value before
`OVERLAY_CONFLICT` could ever be raised over it.

**Two inputs.** The frozen base manifest is byte-stable by ruling and is never
edited. Facts recovered *after* the freeze live in an additive overlay (an operator-held YAML file passed as
`--addendum <overlay.yaml>`), whose
entries are `{value, source, base_line?, note?}` — a `source` is mandatory,
because a value without provenance is indistinguishable from a guess. Merge
rule per key: base evidenced wins; base `UNRECORDED` is filled by the overlay;
**both evidenced and different refuses the profile** (`OVERLAY_CONFLICT`)
rather than picking a winner. An overlay profile the base does not carry as
`FROZEN` is refused by name. The report states each filled key's origin as
`BASE` or `OVERLAY:<source>`.

Keys naming a *flag form* rather than a fact — `revision_flag_form`,
`parser_flag_forms`, `extra_llm_api_config` — are reported as
`PROJECTION_EVIDENCE` and never written: `--revision` vs `--hf_revision` is one
fact under two spellings, and which spelling a runtime wants is the emitter's
problem, not a Registry column. A key the base evidences and the overlay does
not is reported the same way; nothing in this ingest is dropped in silence.

**`UNRECORDED` = NO WRITE.** The ingest owns a column only when the manifest
states an authoritative value for it. "The freeze recorded nothing here" is not
a value, and writing NULL for it would make the ingest an authority on the
absence as well as on the fact — and would erase every operator value in a
column the freeze happens to be silent about on a re-ingest that is meant to be
idempotent.

Three manifest value kinds, deliberately never collapsed:

| Manifest | Meaning | Written as |
|---|---|---|
| a value | evidenced | the value (canonicalised via `launch_schema` where a token set exists) |
| `UNRECORDED` (or the key absent) | the freeze evidenced nothing | **nothing** — the column keeps whatever it held; reported `UNRECORDED_SKIPPED` |
| YAML `null` | evidenced ABSENCE | the explicit-absence token where the column has one (`none` for the parsers); a column without such a token is not written |

The report therefore carries three distinct classes, and collapsing any two of
them is what lets an evidence gap read as a schema decision:

| Class | Meaning |
|---|---|
| `written` | the manifest stated it and the Registry holds it |
| `UNRECORDED_SKIPPED` | the manifest was silent; nothing was written, and the column keeps whatever it held |
| `NOT_PERSISTED` | the manifest stated it and the Registry deliberately does not store it |

`nulled` is empty by construction — the ingest never clears a column on
silence. A column that is still NULL after the run appears in
`RESOLUTION_REQUIRED`.

**The ingest never writes `port`, `endpoint` or `health_url`.** The LLM port is
deployment convention the operator owns — one LLM per device, one port per
runtime family (vLLM 8001, TensorRT 8002) — not a launch fact; a re-ingest that
mapped `endpoint_port` would overwrite or NULL an operator-written port and
leave the row refusing generation on `REQUIRED_FIELD_NULL: port`. An evidenced
`endpoint_port` is `PROJECTION_EVIDENCE` on both the base and the overlay path:
the manifest still says what the freeze observed, it just is not authority over
what the row serves on now. Ports are written by `cli update-instance
--port/--endpoint/--health-url`. A NULL port is still named in the
`RESOLUTION_REQUIRED` worklist.

**Derived lifecycle script names.** The ingest writes `start_script =
<container_name>_start.sh` (only when the row has a `container_name`) and
`stop_script` = `vllm_stop.sh` / `trt_stop.sh` by runtime — the names the
emitters write.

**`cli_flags` contract.** Two namespaces, validated on the write path by
`launch_schema.validate_cli_flags` (not merely produced by the ingest — the
column is free-form JSON and the next writer must not be able to reintroduce a
flat key):

```json
{"runtime": {...},
 "container": {"env": {...}, "env_names": [...], "mounts": {...}}}
```

`runtime` carries evidenced `launch.*` scalars that reach the serve command
line, under manifest key names verbatim. `container` carries how the container
is built around it: `mounts` as `name -> "host:container[:ro]"`, plus two
environment shapes that differ by **secrecy**, not convenience:

| Key | Holds | Emitted as | Why |
|---|---|---|---|
| `env_names` | a NAME only | `--env NAME` | the variable's value is a credential; docker forwards whatever the device already holds, and the Registry never records it |
| `env` | `NAME -> value` (both `str`) | `--env NAME=value` (shell-quoted) | the value IS the launch fact — `TIKTOKEN_RS_CACHE_DIR=/tiktoken-cache` points at a bind mount; it is anatomy, not a credential |

A name matching a secret marker segment-wise (`TOKEN|SECRET|KEY|PASSWORD|PASS|
CREDENTIAL`, split on `_`, case-insensitive) is refused by the validator in
either shape. The two shapes must be **disjoint**: a name in both would emit
`--env NAME` and `--env NAME=value` for one variable, and which docker keeps is
an ordering accident. The ingest maps manifest `launch.environment` to `env`
and **refuses the profile** on a secret name there: this shape holds values, so
a secret name means the evidence file itself contains a credential. A non-`str`
value refuses too: the value is rendered verbatim into a shell command line and
there is no safe coercion to guess. Empty namespaces are omitted; a profile
with neither is `{}`. When no evidenced key contributes, `cli_flags` is not
written at all — an empty result is the absence of evidence, not evidence of
absence, and must not erase a hand-curated value.

A `mounts` mapping is normalised to its mount-string entries. The base
manifest also uses that mapping for a *negative* assertion
(`external_tiktoken_cache: false`); such non-string entries are dropped and
reported, never coerced — admitting them would make the map polymorphic to say
something it already says by not containing the entry.

**`target_common_frame`.** The addendum may carry a top-level block scoped by
`client_id`, whose `mounts` apply to every FROZEN profile of that client —
including profiles the overlay says nothing about at all. A mount such as the
HF cache bind is **target** anatomy (the common docker frame of the device),
not runtime-family anatomy and not per-profile evidence; recording it per
profile would make independently editable copies of one fact. Frame and
per-profile mounts are **unioned**: the same name with the same value is the
expected case, not a collision, and the same name with a different value raises
`MOUNT_CONFLICT` and refuses the profile — so the merge order is deliberately
not load-bearing. A frame without a `client_id`, or a frame mount without a
`source`, refuses the run.

**`historical_mounts`.** A per-profile overlay key listing mounts the freeze
observed and that are **not** carried forward. Never ingested, never
projected; reported per mount name as `NOT_PERSISTED ... (HISTORICAL_NOT_
PROJECTED)`. Example: `trt-qwen30b-moe-fp4`'s `/tmp/bl052-qwen3-30b-a3b.yaml`,
superseded by the generated `<container_name>.llmargs.yaml` — binding a host
file that is not there would mount an empty directory over it. It is a distinct
key rather than an omission because "no such mount was observed" and "this
mount was observed and is not carried forward" need different answers from a
future reader.

Rows are never created or deleted: a `FROZEN` key without a row is refused, and
a `model.artifact` or `runtime.family` that disagrees with the row refuses that
profile rather than rewriting either identity. `QUALIFICATION_CANDIDATE`
profiles are skipped and reported. The patch is diffed against the live row, so
a second run issues zero writes.

Never written by the ingest: sedcard fields other than `quantization`, worker
governance (incl. `worker_context_ui_value`), and `kv_cache_budget_default` — a
tested ceiling is not a default ruling. The default is a FROZEN launch value
written by the operator through `update-instance --kv-cache-budget-default`;
`*_ui_max` is a ceiling and is never a default source.

The report carries, per profile, `profile_revision` before/after, columns
written, `cli_flags` keys, `NOT_PERSISTED` (evidenced but deliberately
dropped), `UNRECORDED_SKIPPED`, `UNMAPPED` (evidenced with no rule — escalates
rather than being guessed into a column), and `RESOLUTION_REQUIRED`:
launch-relevant columns still NULL, derived from
`GENERATOR_RELEVANT_PROFILE_FIELDS` so the worklist cannot drift from what the
generator reads.

---

## Client release generator

`generator/` turns canonical rows into the artefacts a Device Agent runs.
CLI: `generate --client <id> --out <dir> [--dry-run]`. Exit 0 only when every
selected profile generated.

Output is FLAT: `<profile_id>.yaml` Specs, `<container>_start.sh`,
`<container>.llmargs.yaml` (TensorRT only), `<family>_stop.sh`. The deploy build
consumes exactly this directory and splits it into `profiles/specs` +
`profiles/scripts`.

`ReleaseResult.profile_bundle_id` is the full sha256 identity of the artefact
set — sorted relative paths + exact bytes, length-framed. Computed from
`files`, so a dry run reports the id the written release would carry and an
operator can see whether a release would change before anything touches disk.
It equals `manifests.compute_profile_bundle_id()` over the written directory,
which is what the bundle builder stamps into `profile-manifest.json`; the digest
contract lives in `deploy/manifests.py` and is imported lazily, as
`verify_specs` already does.

| Piece | Where | What |
|---|---|---|
| orchestration | `generator/core.py` | emitter dispatch, required-field refusal, collision guard, all-or-nothing write, `verify_specs` |
| vLLM emitter | `generator/vllm.py` | Spec + start script; `required_fields`; `lifecycle_scripts`; quantization flag lookup |
| TensorRT-LLM emitter | `generator/tensorrt.py` | Spec + start script + derived `LlmArgs` config; `lifecycle_scripts`; argv/config split |
| script frame | `generator/scripts.py` | docker anatomy, labels, run manifest, family stop script |
| serialisation | `spec_generator.py` | `_derive_filename` (PK + `.yaml`), `_spec_to_yaml`, reference-comparison helpers |

**Refusal over invention.** An emitter declares the fields it cannot produce a
correct artefact without; a NULL among them refuses that profile by name and
field. No legacy default, no runtime default, no plausible number — each would
yield a file that looks launchable and is not. vLLM requires
`kv_cache_budget_default, context_ui_max, kv_cache_budget_ui_max,
container_name, container_image, port, dtype, kv_cache_dtype, tool_parser,
reasoning_parser`. `quantization`, `model_revision` and `served_model_name` are
optional: their flags are simply omitted when NULL. A runtime with no
registered emitter refuses loudly rather than being skipped.

**A generatable row must also be a startable one.** Each emitter declares the
artefacts it names for a row — `Emitter.lifecycle_scripts(row)` returns
`{start_script: "<container>_start.sh", stop_script: "<family>_stop.sh"}` — and
`check_generatable` refuses the row when either Registry column disagrees,
under two codes that name the column and carry the expected filename in
`ProfileRefusal.expected`:

| Code | The column | Why it is its own code |
|---|---|---|
| `SCRIPT_NAME_NULL` | empty | the normal state of a Registry just restored from the public baseline, so it is a per-host provisioning gap; `EC.profiles.reconcile` may read it as `PROVISIONING_REQUIRED` |
| `SCRIPT_NAME_MISMATCH` | filled, names a file that will not exist | nothing about the host is missing, a value is wrong; stays `REFUSED` |

The reason is not tidiness: the Router aborts a start with
`AGENT_RESOLVE_INCOMPLETE` when the Agent-resolved `script_name` differs from
`start_script` (`router/core/runtime_manager.py`) and projects a NULL column as
`""`, so without this check a row generates, deploys, reports `DEPLOYED` and
then refuses to launch — at the one moment the operator has no move left. The
check lives beside the derivation, in the emitter, so there is no second
authority on what a generated file is called; the Router's start-time
comparison is unchanged. `container_name` stays a `REQUIRED_FIELD_NULL` (the
derived name cannot be computed without it), which keeps a fresh host's
provisioning classification intact.

**The PACKAGE owns emitter registration.** Registration happens as an import
side effect of an emitter module, and `generator/__init__.py` performs those
imports, so

```python
from os_organism.EC.registry.generator import check_generatable   # complete
```

is complete on its own and **no consumer names a concrete emitter** — not even
`cli.py cmd_generate`. Were a consumer to import emitters itself, "would this
row generate?" would depend on what the caller remembered to import: a missing
import reads `UNSUPPORTED_RUNTIME`, a refusal indistinguishable from a genuinely
unsupported runtime, on a perfectly generatable row — and the Router would name
runtime families it must not know about.

Still **explicit, never discovered**, for the reason `register_emitter` already
gives: a family whose module is missing must refuse loudly, not be silently
skipped by a scan that found no plugin. The price is a list that can be
forgotten, and `tests/test_generator_registration.py` is what makes forgetting
fail there — it derives the emitter set from the module-level
`register_emitter(...)` calls the package ships, proves a FRESH interpreter
importing only the package sees every one of them, and fails on any production
module outside `os_organism/EC/registry/` that names an emitter. The reviewed
cross-capability edges into the generator are exactly two, both at the package:
`router/core/runtime_manager.py` and `profiles/reconcile.py`, as reviewed in
DevInfra's consumer-containment check (a gate property, so it has no product
proof id).

**Determinism.** Same rows in, same bytes out: sorted emission, fixed key
order, no timestamp/hostname/run-id anywhere in the output. That is what makes
`metadata.profile_revision` an honest claim — a changed generator-relevant
field must change the bytes, and a test asserts it.

**All-or-nothing.** Files reach disk only after every selected profile emitted
and the collision check passed. Two profiles deriving the same filename fail
the **whole** set: a release where one script silently overwrote another is
not partially correct, and the operator cannot see which half survived.

**Verification uses the real contract.** `verify_specs(out_dir)` calls the
Device Agent's own `_validate_spec` and its `resolve` (pointing the loader's
`SPECS_DIR` at the release) rather than restating the rules. A local copy would
drift and would prove only that the generator agrees with itself. The resolver
dry-run runs on the Spec's own `defaults.kv_cache_budget`, which additionally
proves the default survives the constraints that same Spec declares.

**Docker on the generating host.** The resolver's Step 8.5 asks the local
docker CLI for each Spec image's digest (capability filter). On a host without
a docker CLI — the MainHost, where docker runs inside WSL — `verify_specs`
probes once (`shutil.which`), logs `DOCKER_CLI_UNAVAILABLE` once per run, and
hands the resolver an inspector answering "no digest" without shelling out.
With a CLI present nothing is swapped: an image docker does not hold is still
reported per image ("Cannot resolve digest … (not pulled?)"). Generated bytes
depend on neither.

**Emitter constants (no canonical column carries them).**
`constraints.kv_cache_budget.base_range.min = 0.5`, `step = 0.05` — the
precedent of the hand-written vLLM Specs. The *ceiling* is not a constant: it
is the row's `kv_cache_budget_ui_max`.

**Quantization is a lookup, not a transformation.** `modelopt_nvfp4` projects
to `--quantization modelopt` while `modelopt_fp4` projects to itself; `mxfp4`,
`fp8_checkpoint`, `compressed_tensors_nvfp4` and `modelopt_mixed` emit no flag
at all (self-describing checkpoints). No rule derives one from the other — the
table is evidenced per profile. `compressed_tensors_nvfp4`: vLLM resolves
`quantization=compressed-tensors` from the checkpoint itself, and a
`--quantization modelopt` start fails on a config/argument mismatch, so the
flag is omitted rather than invented. `modelopt_mixed`: ModelOpt
MIXED_PRECISION as vLLM resolves it from the checkpoint's
`hf_quant_config.json` (e.g. `nvidia/Qwen3.8-27B-NVFP4`); canonical and
informational only, no flag.

**`cli_flags.runtime` values are shell-quoted** (`scripts.runtime_flags`). A
true boolean stays a bare flag; every other value is rendered as ONE
POSIX-quoted word (`shlex.quote`), so a value with spaces, quotes, `$`,
backslashes or canonical JSON (an MTP `speculative_config`, or a
`default_chat_template_kwargs` object such as
`{"preserve_thinking":false,"reasoning_effort":"medium"}`, rendered after the
parsers as `--default-chat-template-kwargs '<json>'`) reaches the runtime as the
single argv element the row states. A plain token (`4`, `0.9`, `auto`) needs no
quotes. Proven by executing the serve line's argument expansion in bash
(`test_generator_vllm.py` `TestRuntimeFlagArgvRoundtrip`), not by string
comparison.

**One fact, one source.** `--trust-remote-code` and `--enable-auto-tool-choice`
are *not* hardcoded despite appearing in every evidenced launch: they are
evidenced facts living in `cli_flags.runtime`. Emitting them from a template as
well would be two spellings of one fact. Conversely `-e HF_TOKEN` *is* family
anatomy — present in every freeze container, and a credential the Registry
deliberately never stores.

**Secrets are sourced, never inlined.** Generated scripts `.`-source
`$HOME/.config/os_organism/secrets.env` (`generator/scripts.py` `SECRETS_ENV_PATH`) and forward secret-valued variables by
name (`--env NAME`, from `cli_flags.container.env_names` and the family
`HF_TOKEN`). No credential value ever reaches a generated file.

**Non-secret env values are emitted, because forwarding them forwards
nothing.** `cli_flags.container.env` renders as `--env NAME=value`, the value
passed through `shlex.quote` (POSIX rules on every host — the script is bash
wherever it was generated). A non-secret variable declared under `env_names`
would emit a bare `--env NAME` that forwards nothing when no device sets it —
the value belongs in `env`. Emission order is family names, then `env`, then
`env_names`, first writer wins, so a row naming a family variable cannot
shadow the mechanism a secret travels by.

**Mounts deduplicate on the bind spec, not the key.** A `target_common_frame`
and a profile's own evidence can name one bind under different keys
(`hf_cache` / `cache`); two identical `--volume` lines are not an error docker
reports, they just read like two different facts in the run record.

**Provenance that outlives the container.** Every launch carries
`--label gepetto.profile_id` / `--label gepetto.profile_revision` (retained label names) and writes
`/tmp/gepetto_run_<container>.json` including the revision. Facts recorded on
the container (`docker inspect`) survive; facts left only in files get lost. No
`--rm`, so the container survives its own exit and stays inspectable.

---

### TensorRT-LLM emitter

`generator/tensorrt.py`, registered for `runtime == "tensorrt"`. Emits three
artefacts per profile — Spec, `<container_name>.llmargs.yaml`,
`<container_name>_start.sh` — plus the family `trt_stop.sh`.

**One mechanism, not two.** **Every** profile gets a derived config and a
`--config`; `--revision` is the one canonical revision flag; quantization is
never projected (TensorRT-LLM reads it from the checkpoint — evidenced by its
absence from the frozen argv, including the NVFP4 profile).

**argv vs config is a contract, not a style.** The three positionals are the
Agent's runtime-overridable surface, so `free_gpu_memory_fraction`,
`max_seq_len` and `max_batch_size` stay on the command line where `$1 $2 $3`
reach them. Everything else the row carries goes in the config. **No fact is
written in both places** — a value present twice is a value that will
eventually disagree with itself, and the config silently wins, so the argv
would lie. A test asserts the two sets are disjoint for both fixtures.

| Fact | Projection |
|---|---|
| `kv_cache_budget_default` / operator override | `--free_gpu_memory_fraction $1` |
| `context_ui_max` | `--max_seq_len $2` |
| `cli_flags.runtime.max_batch_size` | `--max_batch_size $3`, and Spec `qualified.batch_size` |
| `cli_flags.runtime.trust_remote_code` | `--trust_remote_code`, iff true |
| other `cli_flags.runtime` scalars/bools | the derived config YAML |
| `model_revision` | `--revision`, omitted when NULL |
| `tool_parser` / `reasoning_parser` | `--tool_parser` / `--reasoning_parser` (underscores, unlike vLLM); `none` and `runtime_native_harmony` emit nothing |
| `quantization` | never projected |
| `dtype`, `kv_cache_dtype` | never written — absent means "let LlmArgs default"; emitting the `auto` the runtime resolved to would record a runtime default as evidence |

Spec differences from vLLM: `qualified.batch_size` replaces
`qualified.kv_cache_dtype` (the Agent's own rule for non-vLLM specs), and
`exec_template.argv` is `['{kv_cache_budget}','{max_context}','{batch_size}']`.

The config is mounted from the release directory the script ships in
(`$(dirname "$0")`) to a fixed container path, and the script aborts before
`docker run` if it is missing. `verify_specs` excludes `*.llmargs.yaml` by
name, so a genuinely broken Spec still fails loudly rather than being quietly
reclassified as not-a-Spec.

**Required fields** (NULL ⇒ refuse): `kv_cache_budget_default`,
`context_ui_max`, `kv_cache_budget_ui_max`, `container_name`,
`container_image`, `port`, `tool_parser`, `reasoning_parser`, and the nested
`cli_flags.runtime.max_batch_size`. Nested paths are resolved by
`core.resolve_field`, so a fact living inside a JSON column refuses by name
instead of crashing the emitter.

**Facts projected nowhere are reported, not dropped.**
`model_native_max_position_embeddings` is a property *of the model*, not a
launch argument, and writing it into the config would hand `trtllm-serve` a key
it does not define. The ingest classifies it **NOT_PERSISTED**
(`_LAUNCH_NOT_PERSISTED` in `manifest_ingest.py`): it is reported as
`launch.model_native_max_position_embeddings` and never written. The emitter's
`_NOT_A_LAUNCH_ARG` guard stays — a legacy row still holding the key must not
project it. The operational ceiling the manifest states beside it
(`max_seq_len` / `max_model_len`) lands in `context_max_technical`.

---

## Lifecycle state machine

Canonical states (uppercase only, lowercase rejected):

```
OFF → LOADING → RUNNING → OFF
              ↘ ERROR  → OFF
                RUNNING → ERROR
```

`RegistryStore.update_status()` enforces:
- Status set membership (`VALID_STATUSES = {OFF, LOADING, RUNNING, ERROR}`)
- Valid transitions (`VALID_TRANSITIONS`)
- Idempotency on same-status writes (no DB write, `since` preserved)
- Endpoint invariant for `RUNNING` (non-empty endpoint required, except for `ALWAYS_ON_RUNTIMES = {"ollama"}`)
- `runtime_status_since` written from caller-supplied `since` or store's UTC clock

Status writes target only the named instance; no cross-instance side-effects. Single-active per device is a UI-state-machine concern, not a DB invariant.

### Reconcile authority — only the state root's Registry

**A device is converged only by the Registry of the active state root**, from
**every** entry. The rule is one function, `store.is_state_root_registry`,
consulted in two places:

| Entry | Where the rule is applied |
|---|---|
| Registry write hook | `cli._write_tooling` → `_reconcile_hook_for`, at composition, before the hook is wired |
| `python -m os_organism.EC.profiles reconcile` (operator **and** boot campaign, incl. `--db`) | `profiles.reconcile.reconcile_all`, after the client universe is read and before the loop, so before any release is generated |

Both call the same function — defence in depth, not two rules that can drift.

Every sanctioned write composes through `cli._write_tooling`, which asks
`store.is_state_root_registry(store.db_path)` before wiring the post-commit
reconcile hook:

| The database the write went to | Reconcile |
|---|---|
| The Registry of the active state root (`persistence.state_root.registry_db_path()`), however spelled — case, `.`/`..` segments, relative or absolute all resolve to one answer | **Enabled** (`make_reconcile_hook`) |
| Anything else — a temp DB, a copy, a second state root | **Skipped**, reason `NOT_STATE_ROOT_REGISTRY`. The write still commits |

The skip is reported, never silent, and **typed**: the hook returns a
`ProfileSyncResult` whose `per_client` carries
`ClientSyncStatus.NOT_STATE_ROOT_REGISTRY` for every client the write touched,
aggregating to `DEGRADED`. A caller branches on a member of the status set, not
on a message prefix. `--no-reconcile` ("the operator asked to defer") and this
("these rows have no authority over any device") print different things.

`DEGRADED`, not a precondition failure, for the reason `NOT_PRODUCTION_ROOT` is:
the guard *held*, nothing was generated and nothing on any device moved — and
writing to a database that is not the state root's Registry is the ordinary
condition of every copy and every test. **The Registry write itself commits and
stays committed**; the hook runs after the commit and never reports on it.

Why it is not `NOT_PRODUCTION_ROOT`: the production gate
(`persistence.state_root.is_production_root()`, asked first by every public
entry and again per client leg in `reconcile_client`) asks where the **code**
runs from — the active sealed release — never where the **rows** came from. On
a productive host it is satisfied for every database the process opens, so it
cannot fire for a temp database; without this second rule a write to a temp or
copied Registry would converge the real device from rows that were never the
Registry's. The two guards are complementary and both remain.

`is_state_root_registry` is **fail-closed**: an unresolvable state root answers
`False`. A wrong `False` costs a convergence an operator can re-run; a wrong
`True` costs an unrelated database published to a device. It deliberately
ignores the `store._DEFAULT_DB_PATH` override slot, which is a test seam no
production code sets — honouring it would let a redirected default make a tmp
database authoritative, disarming the guard exactly inside a test suite.

The direct `python -m os_organism.EC.profiles reconcile --db <path>` entry with a
non-authoritative `--db` generates nothing, contacts no device, and reports
`NOT_STATE_ROOT_REGISTRY` per client with exit 2.

---

### Reconciliation contracts

Two symmetric contracts converge a row to physical reality. **Neither adds an
edge**: each names which existing `VALID_TRANSITIONS` edges a reconciliation
walks, so the walk cannot drift from the graph above, and
`test_store.py` walks both tables against `VALID_TRANSITIONS`.

| Contract | Table | Walk |
|---|---|---|
| **Dead → OFF** `reconcile_dead_runtime_to_off` | `DEAD_RUNTIME_RECONCILE_PATH` | `LOADING → (ERROR, OFF)` · `RUNNING → (OFF,)` · `ERROR → (OFF,)` · already OFF = no-op |
| **Alive → RUNNING** `reconcile_alive_runtime_to_running` | `ALIVE_ATTACH_RECONCILE_PATH` | `OFF → (LOADING, RUNNING)` · `LOADING → (RUNNING,)` · `RUNNING → ()` · `ERROR → (OFF, LOADING, RUNNING)` |

A stale `LOADING` walks `LOADING → ERROR → OFF`: a load that never reached
RUNNING did not stop cleanly, it failed. `ERROR` takes the long way to RUNNING
because it has no direct edge to either — a row reading ERROR while its runtime
is provably alive is a **stale projection** of a past failure, not a live fault.

Both share `RegistryStore._reconcile_along`, so **atomicity lives in one place**:
one `with self._conn:` transaction per walk, and `_apply_edge` deliberately opens
none. The row reaches its target or rolls back to exactly the status it had; it
never comes to rest in an intermediate state, and the intermediates are never
observable. The RUNNING endpoint invariant still applies — a non-Ollama row with
an empty `endpoint` cannot reach RUNNING and raises, leaving the row untouched.

**`runtime_status_since` moves only when an edge is actually walked.** Reaching
the target already is a no-op that preserves it: a runtime that never stopped was
*recognised*, not *re-acquired*. Same rule in `update_status` for same-status
writes.

**Sanctioned callers** — one writer per semantic operation, pinned by file path
in `tests/test_registry_write_surface_guard.py`:

| Facade method | Sole production caller |
|---|---|
| `mark_dead_runtime_off` | `EC/router/core/_reconciler.py` |
| `mark_alive_runtime_running` | `EC/router/core/runtime_manager.py` (the startup attach path) |
| `mark_runtime_off` | *none* — empty set is a deliberate tripwire; a first caller must be classified |

The Router never selects a facade method from a previously read status: it
states the physical fact, and the lifecycle layer owns which edges that requires.

**Guard tests:** `test_registry_write_surface_guard.py` (raw-writer allow-list,
facade-caller pins, guarded-method existence, caller-path existence) ·
`test_runtime_lifecycle_store.py` (delegation of status and `since`, public-method
allow-list) · `test_store.py`
(`test_since_marks_the_reacquisition_instant`, `test_already_running_is_a_noop_and_preserves_since`,
`test_off_is_a_noop_and_preserves_since`, atomicity and intermediate invisibility).

---

## CLI

**Productive Registry** (`<StateRoot>\registry\registry.db`): only from the production
operator shell (`tools/release/README.md`, Golden Path entries — release interpreter
`$GP` of `<ProdRoot>\current`, `OS_ORGANISM_INSTANCE_DIR=<ProdRoot>\instance`, cwd outside
every worktree):

```powershell
& $GP -m os_organism.EC.registry.cli <subcommand>
```

Audit triad: code origin = the release (`& $GP -c "import os_organism;print(os_organism.__file__)"`) ·
mutation destination = `<StateRoot>\registry\registry.db` · binding verified =
`& $GP -m os_organism.persistence release-identity` ends `production=True`. Any other code that
opens this DB — a dev lane, a rehearsal or a materialized but inactive release, via instance
config or an explicit path — is refused `NOT_PRODUCTION_ROOT` before the SQLite open
(*Opening a store*, §Write surfaces); the marker `<StateRoot>\gepetto-productive-state-root.json` is what makes
the root productive.

**Dev store** (a lane's own `<LaneRoot>\os_organism\var\data\registry\registry.db`, no
`data_dir` set): from the lane root, the lane's interpreter:

```powershell
cd <LaneRoot>; $env:PYTHONPATH = "<LaneRoot>"
.\.venv\Scripts\python.exe -m os_organism.EC.registry.cli <subcommand>
```

A lane's store exists only after `python -m os_organism.persistence migrate up --db registry` in that
lane; until then every open is `REGISTRY_MISSING` (nothing is created).

Top-level options (before the subcommand): `--db <path>` (default: the state root's Registry),
`--governance-db <path>` (the MK DB the client FK is checked against; default: the governance
DbSpec), `-v`.

Subcommands:

| Command | Purpose |
|---------|---------|
| `list` | List all runtime instances |
| `show <runtime_profile_id>` | Show full detail for one instance. **Renders every provisionable column** — a column a release can refuse over must be readable here |
| `add-instance <runtime_profile_id> <model_id> <runtime> ...` | Register new instance (Pydantic-validated, FK-checked, container-name checked). No generatability check and no `DUPLICATE_PROFILE_ID` code: an existing id fails as an ordinary error (exit 1) |
| `intake <file> --created-via {assessment\|admin_bootstrap}` | Register a **validated, generatable** instance from one launch-parameter file. See below |
| `intake-update <file>` | **Governed update** of an existing instance: the same checks as `intake` on the complete merged row, identity refused if changed. The path for qualified data (Assessment handoff). See below |
| `update-instance <runtime_profile_id> [fields]` | **Admin corrections only** — a raw partial patch (typed write-model validation, merged-row invariants, container-name check, but no unit/ordering/generatability check, cannot set an identity column or clear one; e.g. `--dtype`, `--model-revision`, `--port`, `--container-name`, `--start-script`, `--stop-script`, `--kv-cache-budget-default`); qualified data must go through `intake-update`. No field given → exit 1 |
| `delete-instance <runtime_profile_id>` | Delete instance (pre-delete auto-backup) |
| `export --output <path>` | JSON snapshot of all instances |
| `import --source <path>` | Restore from JSON: duplicate ids refused, fail-closed pre-import backup, clear + reinsert in one transaction (see *Bulk import*) |
| `import-baseline [--source <path>]` | Restore the curated public baseline (default: `seeds/registry_baseline.json`): identity gate, fail-closed pre-restore backup, validated import |
| `ingest-manifest <manifest.yaml> [--addendum …] [--profile KEY]` | Launch manifest ingest (above) |
| `generate --client <id> --out <dir> [--dry-run]` | Client release generator (above) |

Every writer (`add-instance`, `intake`, `intake-update`, `update-instance`, `delete-instance`,
`import`, `import-baseline`, `ingest-manifest`) accepts `--no-reconcile` and `--allow-dev-root`;
`--allow-dev-root` is accepted and has **no effect** — a device is mutated only from the active
production release, and nothing overrides that.

Exit codes: `0` success; `1` refusal or error; `2` the client FK failed (unknown or retired
client in MK governance — the one failure fixed in MK rather than in the command line:
`add-instance`, `update-instance`, `intake`, `intake-update`, `import`, `import-baseline`). A
store-open refusal (`REGISTRY_MISSING`, `NOT_PRODUCTION_ROOT`) is not caught by the CLI; the
command ends with the exception (exit 1).

### `intake` — validated profile intake

`python -m os_organism.EC.registry.cli intake <file> --created-via {assessment|admin_bootstrap} [--no-reconcile] [--allow-dev-root]`

One JSON or YAML file holding **one object** whose keys are `runtime_instances`
column names. Structural columns (`cli_flags`, `quirks`,
`kv_cache_dtype_allowed`, `strengths`) are written as objects/arrays, not as
embedded JSON strings; intake serializes them with sorted keys, so the same
facts in a different order produce the same `profile_revision`.

The difference from `add-instance` is what is guaranteed on exit 0: the row is
**generatable**. Four checks run, in this order, all of them before the
transaction opens (`intake.plan_intake`):

| # | Check | Refuses on |
|---|---|---|
| 1 | Key admissibility | a key that is not a column (`UNKNOWN_KEY`), or one closed to intake (`NOT_WRITABLE`, quoting `INTAKE_NOT_WRITABLE[column]`) |
| 2 | `launch_schema.validate_launch_fields` | `WRONG_TYPE`, `OUT_OF_RANGE`, `NOT_CANONICAL`, `MALFORMED_JSON`, `CLI_FLAGS_SHAPE`, `ORDER_VIOLATION` |
| 3 | Candidate built in memory | `MISSING_REQUIRED_KEY` for the identity columns |
| 4 | `generator.check_generatable` | `REQUIRED_FIELD_NULL`, `UNSUPPORTED_RUNTIME`, `EMITTER_REFUSED`, `SCRIPT_NAME_NULL` / `SCRIPT_NAME_MISMATCH` (a `start_script` / `stop_script` that does not name what the emitter writes — empty vs wrong; the refusal carries the expected filename) |

Then, still before the write, against the open store:
- create-only: an existing `runtime_profile_id` is `DUPLICATE_PROFILE_ID`. Intake never overwrites; use `intake-update`.
- a `container_name` another profile already uses is `CONTAINER_NAME_COLLISION` (see below).

Rules that are easy to get wrong:

* **Every offending field is named in one pass.** A file with four faults
  reports four refusals and exits 1. A typo'd column is reported twice over —
  once as `UNKNOWN_KEY`, once as the `REQUIRED_FIELD_NULL` it failed to supply.
  An unreadable file is `Refusing intake: …`, exit 1.
* **Nothing is written on any refusal**, and the reconcile hook does not fire.
  `check_generatable` runs on the UNPERSISTED candidate; there is no
  insert-then-check and so no compensating delete.
* **Intake never rewrites a value.** A manifest spelling such as
  `ModelOpt_NVFP4` is refused with the canonical set named, not mapped.
  `canonical_quantization` belongs to `ingest-manifest`, which is translating
  an external document; intake is recording an operator's claim.
* **`created_via` comes only from the flag.** Naming it in the file is a
  `NOT_WRITABLE` refusal, so the provenance marker stays falsifiable.
* On success the write goes through `tooling.add_instance` — the same
  sanctioned path as `add-instance`, so Pydantic, the MK client FK (exit 2),
  the auto-snapshot and the reconcile hook all apply unchanged. Whether that
  hook converges a device depends on the authority rule and the production
  gate: a temp or copied Registry commits and reports `NOT_STATE_ROOT_REGISTRY`;
  code that is not the active production release reports `NOT_PRODUCTION_ROOT`.
  Output: `Intake: <id> (<runtime>, created_via=…)` and `profile_revision: <digest>`.

### `intake-update` — governed update

`python -m os_organism.EC.registry.cli intake-update <file> [--no-reconcile] [--allow-dev-root]`

The file names `runtime_profile_id` and states the columns it changes: a value
replaces, an explicit `null` clears, an omitted key keeps. `intake.plan_update`
merges that onto the existing row into a COMPLETE candidate and runs the one
decision procedure `plan_intake` uses (`intake._decide`): key admissibility,
`validate_launch_fields`, `check_generatable`. There is no second validator.

| Rule | Behaviour |
|---|---|
| Identity | `IDENTITY_COLUMNS` = `runtime_profile_id`, `model_id`, `runtime`, `device`. A different value is `IDENTITY_CHANGE`: a different profile is a CREATE under a new id. `RegistryStore.update_instance` forbids the PK and `model_id`; the manifest ingest refuses an artefact/family mismatch rather than rewrite an identity; `device` is identity here because the same model on another device is another qualified deployment. The admin `update-instance --device` stays a correction tool, not a qualified-data path |
| Absent row | `PROFILE_NOT_FOUND` (exit 1); use `intake` |
| Collision | `CONTAINER_NAME_COLLISION` before the write |
| Write | only the changed columns, through `tooling.update_instance` (client FK exit 2, auto-snapshot, reconcile hook on a generator-relevant change). Nothing changed → `Unchanged:` and no write, exit 0 |
| Provenance | `created_via`, `created_by`, `created_at`, `registered_at`, lifecycle state: untouched. `last_updated` moves |
| Output | `Updated (intake): <id> (<columns>)` / `Unchanged: <id>`, and `profile_revision: <digest>` |

### Container-name collisions

One container per name: a `container_name` another profile already uses is
refused before the write by the rule `launch_schema.container_name_collisions`
(a NULL name collides with nothing; a row is never its own collision). Where it
is enforced:

| Path | Answer |
|---|---|
| `intake`, `intake-update` | refusal `CONTAINER_NAME_COLLISION` in the one-pass report, exit 1 |
| `RegistryTooling.add_instance` / `update_instance` (so `add-instance`, `update-instance`) | `ContainerNameCollisionError` (`code = CONTAINER_NAME_COLLISION`), exit 1 |
| `import`, `import-baseline` (`tooling.import_instances`) | the batch against itself, and against the surviving rows when the table is not cleared, **before** the pre-import backup, the clear or any insert |
| the schema, and raw `RegistryStore` writes | **not** enforced — `container_name` has no UNIQUE constraint; a raw writer outside the sanctioned surface would not be stopped |

`container_name` is `seedable-local`, so a baseline file never carries one.

### Bulk import — all or nothing

`RegistryTooling.import_instances(instances, *, clear_first=True)` is the one
path behind `import` and `import-baseline` (so also the persistence recovery
seed fallback). It either applies the whole batch or changes nothing:

| Step | Rule |
|---|---|
| 1. Batch check, before any write | a `runtime_profile_id` repeated inside the batch → `DuplicateProfileIdError` (`.duplicates`, sorted, each id once; the message names them); then `InstanceWriteModel` per row, the client FK, `container_name` collisions (above). A refusal writes no backup and no row |
| 2. `pre_import` backup | `clear_first=True` is **fail-closed**: a failed backup → `ImportBackupError`, nothing cleared. `clear_first=False` deletes nothing and keeps it best-effort (logged) |
| 3. Clear + inserts | **one** SQLite transaction: the `DELETE` and every `RegistryStore.add_instance(..., commit=False)` share it, one commit at the end. Any failure (e.g. a primary-key clash with a surviving row) rolls it all back and re-raises: the table is exactly as before, and neither the `.db` snapshot hook nor the reconcile hook fires |
| Success | unchanged: one snapshot-hook call (`import_instances`), one reconcile-hook call for the batch, `WriteResult.cleared` = rows removed |

`add_instance`'s `commit` keyword (default `True`) exists for step 3; it keeps
the call on the guarded raw-writer name, so the write-surface guard still sees
it. CLI answers: `import` exits 1 with `Error during import: <message>`;
`import-baseline` exits 1 with `Refusing import: Error during baseline import:
<message>` after its own `pre_restore_baseline` backup, which is a separate,
earlier gate.

### Generatability and writability authority

| Authority | Where | Answers |
|---|---|---|
| `generator.check_generatable(row)` | `generator/core.py` | "would this row generate?" — the same `ProfileRefusal` list `generate_client_release` acts on, from the same `_evaluate` call. Pure: no filesystem, network, device or Registry. One row; the derived-name collision guard stays with the release, where the set exists |
| `launch_schema.FIELD_UNITS` | `launch_schema.py` | the declared type, unit and range of every launch column. `kv_cache_budget_*` are GPU-memory **fractions** (`0 < x <= 1`), `context_*` are **token counts** (`int >= 1`) — the confusion the table exists to stop. Keyed by `GENERATOR_RELEVANT_PROFILE_FIELDS` plus dotted nested facts (`cli_flags.runtime.max_batch_size`) |
| `launch_schema.intake_writable(column)` | `launch_schema.py` | whether an intake path may set a column. A **positive allowlist** of 47, with 7 closed columns each carrying an operator-facing reason (47 + 7 = the 54 columns). Raises `LaunchVocabularyError` on an unclassified column — an unknown column is a schema change nobody ruled on, and defaulting it to read-only would let that land looking deliberate |

`validate_launch_fields` judges only values the row **states**; absence is
UNRECORDED and is `check_generatable`'s question, answered against a named
emitter. The two are deliberately separate, so a row can be told "this number
is on the wrong scale" without also being told which runtime it fails to launch.

The closed 7: `runtime_status`, `runtime_status_since`, `registered_at`,
`last_updated`, `created_via`, `created_by`, `created_at`. `chat_template` is
writable, admitted only through the `chat_template` rule above. A key naming a
dropped column is `UNKNOWN_KEY`.

A test asserts every `_INSTANCE_COLUMNS` entry is classified, and another that
every emitter-required field — nested paths included — is intake-writable and
has a `FIELD_UNITS` entry. A future required field with no writer fails the
suite rather than surfacing as a row nothing can provision.

### Auto-backup

Before each destructive operation `tooling._auto_export` writes a timestamped JSON snapshot of all `runtime_instances`: before an import (`pre_import`, incl. the baseline restore), before a delete (`pre_delete_<id>`) and before a runtime-bounds update (`pre_bounds_<id>`). `restore_baseline_into` additionally writes `pre_restore_baseline` before it clears anything. Insert and ordinary field updates write no JSON backup (the post-commit `.db` snapshot hook is separate, see *Trigger seam*).

| Property | Rule |
|---|---|
| Location | `store.db_path.parent / "backups"`, derived **per call** from the store in use — a `RegistryStore` on a non-default `db_path` backs itself up beside *that* database, not beside the default one. For the default store that is `state_root.registry_backups_dir()`. |
| Name | `registry_<YYYYmmdd>_<HHMMSS>_<operation>.json`, UTC. **Never overwritten:** the file is created exclusively (`O_CREAT \| O_EXCL`); when the name exists (a second backup of the same operation inside the same second, or a concurrent writer) the next free `registry_<ts>_<operation>.<n>.json`, n = 2, 3, … is used. Every destructive write keeps its own recovery point; rotation sees both shapes. A write that fails after the create removes the reserved file and returns `None`. A hard crash during the write (process killed, power loss) can leave an empty or partial backup file behind; it is not cleaned up and surfaces only when that file is restored |
| Retention | The newest `tooling.BACKUP_KEEP_LAST` = **20** survive, ordered by the timestamp in the name with mtime breaking ties. Rotation runs after a successful write and can never remove the snapshot just written. Files not matching the name pattern are never removed. |
| Failure | A failed *write* returns `None`. Two callers treat that as fail-closed and refuse to clear the registry: `cli.restore_baseline_into` (`pre_restore_baseline`, behind `import-baseline` and the persistence recovery seed fallback) and the clearing `import_instances` (`pre_import`, `ImportBackupError`; behind `import` and `import-baseline`). Elsewhere (delete, bounds update, non-clearing import) a failed backup is logged and does not block the operation. A failed *rotation* is logged and swallowed — housekeeping must not turn a successful backup into a refused restore. |

---

## Fresh-host provisioning

The sequence that takes a machine with no live state to a host that can
generate a release and converge it onto a device.

This section covers the Registry's part of a host's provisioning only; it does not describe a
complete first installation of a host.

Prerequisite: a materialized and activated release and the production operator shell
(`tools/release/README.md`, Golden Path entries — release interpreter `<ProdRoot>\current\.venv`,
`OS_ORGANISM_INSTANCE_DIR=<ProdRoot>\instance`, cwd outside every worktree).
From a dev checkout the same commands run against a scratch state root, but
every reconcile refuses (`NOT_PRODUCTION_ROOT`) before it reads a binding, and
nothing overrides that (`--allow-dev-root` is accepted and has **no effect**).

**1 — Name the state root.** `paths.data_dir` in the instance's
`runtime.local.json` (`<ProdRoot>\instance\`), an **absolute path outside
the release root**. Verify before going on:

```
resolve_state_root()   -> <StateRoot>
is_production_root()   -> True   (from the sealed, non-rehearsal release `current` names only)
```

Contract and the full truth table: `os_organism/config/FACT_SHEET.md` § *State root*.
A productive state root also carries the marker `gepetto-productive-state-root.json`
(`persistence.state_root.productive_marker`; operator-created, never by code). It classifies
the root as productive so that no code other than the active CURRENT can open its stores; it
grants no authority by itself, and under it no migration ever creates or migrates a store.

**2 — Which case.** A registry comes to exist in exactly one of two
ways; neither is `migrate up` on a productive root:

| Case | How |
|---|---|
| **A new production** (no productive state yet) | **INITIAL BOOTSTRAP**, once, on the **unmarked** state root: steps 3–5 below build and fill the store; the productive marker is created **last**, after every store exists |
| **A lost store in a running production** | only by **recovery** (`python -m os_organism.persistence recover --db registry`, the qualified recovery of the persistence FACT_SHEET) |

`python -m os_organism.persistence status` names the gap; there is no auto-create and no
auto-migrate at boot. On an unmarked root a missing store's recovery line is `migrate up --db
registry` (the bootstrap step below); under the marker it is the productive instruction:
`recover --db registry` for a missing store, `os.cmd release <tag>` for an outdated one.

**3 — Create the schema** (INITIAL BOOTSTRAP, unmarked root only).
`python -m os_organism.persistence migrate up --db registry` → `registry: applied 001, 002, …, 013`.
The parent directory is created; the state root does not have to exist beforehand.

**4 — Stamp identity** (INITIAL BOOTSTRAP, unmarked root only). `python -m os_organism.persistence stamp --db registry`.
Without it the next step refuses:

```
Refusing import: No identity stamp (...\registry.db). Expected role='registry' owner='EC'.
```

Pass `--db registry`. The bare form stamps every **boot-gated** DB (registry,
governance, access; `assessment` only when named) — idempotent for an identical
identity, but it is not this host's registry provisioning talking.

**5 — Restore the curated baseline.**
`python -m os_organism.EC.registry.cli import-baseline --no-reconcile` → `Baseline
restored: <n> instances` (the seed carries 6 rows), with a pre-restore
auto-backup written beside the new database. `--no-reconcile` because there is
no binding yet and nothing to converge onto.

**6 — Provision the per-host operator fields.** ⚠ **This is the step a fresh
host cannot skip.** The six `seedable-local` columns — `endpoint`,
`health_url`, `port`, `container_name`, `start_script`, `stop_script`
(`classification_manifest.yaml`) — are not in the baseline, so no restore
supplies them, and the release generator refuses a row without `port` or
`container_name` (`REQUIRED_FIELD_NULL`) or with an empty script column
(`SCRIPT_NAME_NULL`):

```
python -m os_organism.EC.registry.cli update-instance <profile_id> \
    --container-name <name> --port <port> \
    --start-script <name>_start.sh --stop-script <family>_stop.sh --no-reconcile
```

`--no-reconcile` on each write, then converge once at the end. Running
`reconcile --all` before this step reports **`PROVISIONING_REQUIRED`**, not a
hard refusal: `PROVISIONABLE_FIELDS` is `{port, kv_cache_budget_default,
container_name, start_script, stop_script}` (`profiles/contracts.py:306-312`),
and classification is all-or-nothing per client, so the set covers every column
a restore leaves NULL. `kv_cache_budget_default` *is* `seedable-public`, comes
back populated, and needs setting only where the ruled ceiling differs from the
seeded one. The expected script names are printed in the refusal
(`ProfileRefusal.expected`).

**7 — Ingest the frozen launch manifest**, if this host owns one:
`python -m os_organism.EC.registry.cli ingest-manifest <manifest.yaml> [--addendum <overlay.yaml>] --no-reconcile`.
This is what fills `cli_flags` (mounts, env, launch args); a baseline-only host
generates valid artefacts without it, but not the ones a real device was
observed running. The ingest deliberately does not refresh
`seeds/registry_baseline.json` — see *Open items*.

**8 — Place the deployment binding.** `deployment_targets.yaml` on the **state
root** (`deployment_binding_path()`), not beside the device-agent code — it is
operator state. Template:
`os_organism/EC/device_agents/deploy/deployment_targets.yaml.template`.
Mandatory keys: `target_type`, `host`, `ssh_user`, `client_id`, `agent_id`,
`device_id`, `device_name`, `uv_bin`. `device_id` is a provisioned value, never
derived from the hostname.

Until the file exists, `reconcile --all` reports `UNBOUND` **with** a
`profile_bundle_id` — generation runs before the binding is consulted, so an
operator sees what the device *would* receive before there is a device:

```
  internal_2  UNBOUND   6 profile(s)  2d3b18214325
                no deployment binding configured for this client
```

**9 — First deploy.** Generate, build, push:

```powershell
python -m os_organism.EC.registry.cli generate --client <client_id> --out <release_dir>
python -m os_organism.EC.device_agents.deploy build --kind full `
    --profiles-dir <release_dir> --client-id <client_id> --target-type <type>
python -m os_organism.EC.device_agents.deploy deploy --target <binding_name> --bundle <tar.gz>
```

`deploy bootstrap --target … --bundle …` replaces the last line for a device
that has never been provisioned (one-time, interactive: it writes
`identity.json` from the binding's identity inputs).

**10 — Prove convergence.** `python -m os_organism.EC.profiles reconcile --all --json`
must answer `UNCHANGED` for the client with the same `profile_bundle_id` the
build carried. Anything else after a successful deploy is bundle-id drift, not a
provisioning step that was missed.

---

## Consumers

External imports of registry classes:

| Consumer | Class / symbol | Use |
|----------|-------|-----|
| `EC/router/service.py` | `RegistryStore`, `RuntimeLifecycleStore`, `OllamaDesiredStateStore` | One startup store (FATAL on an open refusal), injected into `RuntimeManager` and the lifecycle / desired-state facades |
| `EC/router/bootstrap.py` | `ALWAYS_ON_RUNTIMES` (store and lifecycle facade passed in, type-only imports) | Startup reconciliation pass over the Heavy rows |
| `EC/router/core/runtime_manager.py` | `RegistryStore`, `RuntimeLifecycleStore`, `check_generatable` | Reads; `mark_alive_runtime_running` — sole attach writer; generatability gate |
| `EC/router/core/_reconciler.py` | `RuntimeLifecycleStore` | `mark_dead_runtime_off` — sole dead-runtime writer |
| `EC/router/api/clients.py` | `RegistryStore` | DTO composition |
| `EC/router/api/profiles.py` | `RegistryStore` | Read-only productive profile/status DTO composition |
| `EC/router/api/ollama.py` | `OllamaDesiredStateStore` | Desired Ollama state — sole writer |
| `EC/router/config/runtimes_loader.py` | `RegistryStore`, `RuntimeInstance` | Runtime config materialisation |
| `EC/router/core/deploy_state.py` | `launch_schema.profile_revision` | Deploy-state comparison |
| `EC/router/dtos/ui/factory.py` | `RuntimeInstance` | DTO construction |
| `M2/service.py` | `RegistryStore`, `RegistryOpenRefused`, `RUNNING_STATUS` | Per-request reads; an open refusal yields no store and logs the code |
| `M2/policy/governance_bundle.py` | `RuntimeInstance`, `RUNNING_STATUS` | Read-only semantic capability and worker-governance projection |
| `M2/flow/execution_router.py` | `RuntimeInstance` | Routing decision input |
| `EC/profiles/reconcile.py`, `EC/profiles/__main__.py` | `RegistryStore`, `is_state_root_registry`, `generator.generate_client_release` | Reconciliation (reads only) |
| `E3/assessment/method_v2_summary.py` | `launch_schema` (token sets, `chat_template_violations`, `GENERATOR_RELEVANT_PROFILE_FIELDS`, `profile_revision`), `tooling.InstanceWriteModel` | Assessment projection validated against the Registry's own rules |
| `persistence/cli.py` | `consistency_scan.CrossDbReferenceCheck`, `cli.restore_baseline_into` | Cross-DB semantic gate; recovery seed fallback (writes, through Tooling) |

`RegistryTooling` is used by `cli.py` and by `manifest_ingest.py`, which the CLI drives. `EC/profiles` is the trigger seam's consumer: it never writes to the Registry, it is *called* by the post-commit hook the CLI composition wires in. Direction stays one-way — `EC/registry` imports `EC/profiles`, never the reverse.

---

## Open items

| Item | What |
|------|------|
| `RegistryTooling` adoption | `cli.py` and `manifest_ingest.py` write through Tooling, and the write-surface guard resolves the RECEIVER rather than the method name, so a facade call is distinguishable from a raw one. Other write-needing consumers either don't exist or bypass validation (`RegistryStore` writes are raw; store privatisation is not done). Worth a watch. |
| Seed baseline vs ingested state | The manifest ingest deliberately does NOT refresh `seeds/registry_baseline.json` — a curated write never auto-refreshes the git baseline (pinned by the write-surface guard). After an ingest the seed is behind the DB until an operator runs `python -m os_organism.persistence export-baseline --db registry`. |
| `port` is not in the baseline | `port`/`endpoint`/`health_url` are `seedable-local`, so they are absent from `seeds/registry_baseline.json` and an `import-baseline` neither carries nor restores them; the ingest does not write them either. They are operator-local state, set once per host through `update-instance`. Moving `port` from per-row to client/binding level is an open design candidate. |
| Host / mounted chat templates | Refused (`CHAT_TEMPLATE_MOUNTED`, in-image path of a digest-pinned image only); open: BL-167. |

---

## Migrations

Test-prep helper: `test_support.apply_registry_migrations(db_path)` runs all migrations idempotently via `MigrationRunner`. Migrations live in `os_organism/EC/registry/migrations/` as numbered SQL files. Head is **013**; a live registry at 13 has 54 columns on `runtime_instances`.

Version drift is refused by the boot gate, not by the services:
- code ahead of the DB → `persistence status`/`preflight` classify `needs_migration` → `schema_drift`; `preflight` exits 1 and changes nothing, so the launcher refuses to start services. The recovery line names `migrate up --db registry` for an unmarked (lane) store and the release instruction for a productive one;
- code behind the DB → `code_too_old`, also refused by `preflight`;
- the services themselves do not check the version — one started outside the launcher runs against whatever schema it finds.

**Productive application happens only inside a release:** before the cut-over, the new
release's `release-build` migrates its own store generation, under one authorization for its
migrations and reference ADDs (persistence FACT_SHEET, *Release migration*); the outgoing
stores stay as they were frozen. `migrate up` refuses a pending migration of a productive store
(`RELEASE_MIGRATION_REQUIRED`), and from code other than the active CURRENT the persistence CLI
refuses every command on the marked state root (`NOT_PRODUCTION_ROOT`, exit 1).

In a dev lane `migrate up --db registry [--dry-run]` runs on the lane interpreter
(`.\.venv\Scripts\python.exe`) against the lane's dev store.

**Every new migration needs its owner declaration.** Beside the SQL files,
`migrations/rehearsal_declarations.py` defines `DECLARATIONS = {<version>: DeclaredChange |
(DeclaredChange, …)}` (persistence `store_compare.DeclaredChange`). An entry declares:
- the **objects** the migration may change: tables, and every index or trigger it creates, drops or alters;
- the **assertion** `(before, after) -> [problems]` that must hold over them;
- a **description**;
- `intentional_loss=True` when it drops data on purpose (the release then asks a PL approval of the measured loss).

A `DROP COLUMN` rebuilds the table's named indexes and renumbers their column ids, so each
named index on that table (e.g. the `idx_ri_*` of `runtime_instances`) must be among the
declared objects too. A migration without an entry may change nothing but `_schema_version`:
`release-preview` blocks every expected migration without an entry (`MIGRATION_UNDECLARED`), and
the final rehearsal blocks the comparison of an undeclared change. Today this directory holds
no `rehearsal_declarations.py`, so the next registry migration must bring one.

`--db` takes a LOGICAL name resolved through the db registry, so there is no
way to point it at a scratch file; that is the point. A verified
`pre_migration` snapshot is taken before the first apply and snapshot failure
aborts the migration, so the pre-migration state stays recoverable as a
whole-file `.db` beside the database.

A migration test pins what its own migration did, measured AT that migration
(`migrate_up(target=N)`), never at the head of the chain — otherwise every
later migration that touches the same table rewrites history in the earlier
test, and a column count stops meaning anything. `test_migration_013.py`
carries the claim about the current schema, including the release-tail
mechanics (pre-migration snapshot, idempotent re-run, preflight refusal of a
DB one version behind).

---

## Tests

Test path: `os_organism/EC/registry/tests/`. Run from the lane root:

```powershell
.\.venv\Scripts\python.exe -m pytest os_organism/EC/registry -v --basetemp=<scratch-dir>
```
`<scratch-dir>` is a basetemp private to the lane, so two lanes never share one.

Tests marked `tier_b` (shape or format only, no consequential fault) run only in the T3
full run; T1/T2 plans deselect them. A manual run like the one above includes them.

The source-scan guards (`test_generator_registration.py`, `test_registry_write_surface_guard.py`,
`test_import_guard.py`) read the working tree as it is on disk, including local untracked `.venv`
trees under `os_organism/`; their run time grows with those trees.
