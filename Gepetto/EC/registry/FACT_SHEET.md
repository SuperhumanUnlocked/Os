# S0 Service Registry — Fact Sheet

**Component:** `Gepetto.EC.Registry`
**Path:** `Gepetto/EC/registry/`
**Last refreshed:** 2026-10-16 · **Verified against:** `573a79f7` (BL-162: store paths via `db_registry`, release-root production gate; BL-168: active-CURRENT gate D1, fail-closed open, productive-state-root guard, production-shell CLI forms)

---

## What it is

**Shared library, no HTTP service.** Single source of truth for runtime profile data: which model runs on which device with which container, network endpoint, KV-cache settings, worker-governance limits, and lifecycle state. Backed by SQLite (`<state root>/registry/registry.db`, WAL mode; the state root is `paths.data_dir` — BL-050 AP-3, resolved by `Gepetto.persistence.state_root`, `var/data` in a worktree). All consumers import a store class directly — no IPC.

`runtime_instances` is the only productive table.

---

## Three write surfaces, one read surface

Choosing the right class matters — using `RegistryStore` directly for writes bypasses Pydantic validation and cross-DB FK checks.

| Class | File | Purpose | Who uses it |
|-------|------|---------|-------------|
| `RegistryStore` | `store.py` | Low-level SQLite CRUD. No validation. Lifecycle SQL writers (`update_status`, `reconcile_dead_runtime_to_off`, `reconcile_alive_runtime_to_running`). | Reads everywhere; writes only via the wrappers below |
| `RegistryTooling` | `tooling.py` | Validated write surface: Pydantic invariants + cross-DB FK to *active* `governance.db.clients`. Reduced auto-backup (pre-import + pre-delete + pre-bounds). Five writers return `WriteResult`. | `cli.py` and `manifest_ingest.py`. Other validated writers should also go through here |
| `RuntimeLifecycleStore` | `runtime_lifecycle_store.py` | Lifecycle write/read surface for S2 (Single-Writer). **5 methods**: `update_runtime_lifecycle` and `mark_runtime_off` → `update_status`; `mark_dead_runtime_off` → `reconcile_dead_runtime_to_off`; `mark_alive_runtime_running` → `reconcile_alive_runtime_to_running`; `read_lifecycle_for_client` (read-only). | S2 Router, per the sanctioned-caller pins below |

Cross-DB import isolation enforced by `tests/test_import_guard.py`:
- `Gepetto.MK.**` must NOT import `RuntimeLifecycleStore`
- `Gepetto.EC.file_service.**` must NOT import `RuntimeLifecycleStore`

**Opening a store (BL-168 D3/X2).** `RegistryStore(db_path=None, *,
create=False)` refuses before any SQLite connection, with a
`RegistryOpenRefused` (`RuntimeError`) carrying `.code`:

| Code | Class | When |
|------|-------|------|
| `NOT_PRODUCTION_ROOT` | `ProductiveRegistryRefused` | the DB lies under a productive-state-root marker (`state_root.productive_marker`, via any spelling incl. instance config, explicit path, junction alias) and the code is not `is_production_root()`; `create=True` does not lift it |
| `REGISTRY_MISSING` | `RegistryMissingError` | the DB does not exist — default or explicit path, production or dev. The ordinary open is SQLite `mode=rw`, so no race creates a file (F162-44 closed) |

`create=True` is the explicit provisioning intent (directory + empty DB). No
production path passes it: `persistence migrate up`, recovery restore, `seed`
and `adopt` create or fill the DB through the persistence runner, and the
recovery seed fallback opens the store only after the runner migrated it.
Tests create through `test_support.apply_registry_migrations` or `create=True`.

`store.RAW_WRITE_METHODS` is the machine-checkable list of raw writers
(`add_instance`, `update_instance`, `delete_instance`, `update_status`,
`reconcile_dead_runtime_to_off`, `reconcile_alive_runtime_to_running`,
`update_runtime_bounds`); `tests/test_registry_write_surface_guard.py` reads it
as SSOT and refuses any call outside the sanctioned origins.

### Trigger seam and `WriteResult` (BL-050 AP-3 WO-3-B1b)

Five writers are *generator-relevant*: `add_instance`, `update_instance`,
`delete_instance`, `import_instances`, and `update_runtime_bounds` — which
gained a `RegistryTooling` facade in this WO, so the raw bounds writer is no
longer callable outside it. All five return a `WriteResult`:

| Field | Meaning |
|-------|---------|
| `committed` | the EC write applied. `bool(result)` is this, so the old boolean return still reads the same |
| `profile_ids` | the rows the write touched (the whole batch for an import) |
| `cleared` | rows removed before an import's insert; 0 elsewhere |
| `sync` | the reconciliation answer, or `None` when none was owed |

`sync` is a `ProfileSyncResult` from `Gepetto/EC/profiles/contracts.py` —
`EC/profiles` is the profile-reconcile seam, and `registry` imports it, never
the reverse. Two vocabularies stay apart (concept D10): the EC write is
committed either way, and a failed sync never rolls it back. A hook that
*raises* is caught and reported as
`REGISTRY_COMMITTED_PROFILE_SYNC_FAILED`, because the row is already written
by the time it runs.

The hook fires **at most once per write** (one call for a whole
`import_instances` batch, not one per row) and only when the write actually
left something to converge — either a generator-relevant column changed
value, or the profile changed client. The second ground matters because
`client_id` is deliberately *not* in `GENERATOR_RELEVANT_PROFILE_FIELDS` (it
is a target dimension and must not move `profile_revision`, R21), yet a move
changes two clients' desired releases. Membership is a **diff**, not the
patch's key set: the NULL→NULL rewrite an idempotent ingest performs on every
unevidenced fact moves no revision and owes no reconcile.

The reconciler is wired. `cli._write_tooling` composes `RegistryTooling` with
`make_reconcile_hook(...)`, so a generator-relevant write converges the device
before the command returns and the CLI prints the `sync` block. Proven live in
BL-050 AP-5 WO-5-B2: five hook-driven profiles-only deploys onto the Spark —
update, revert, delete, restore and offline recovery — each flipping
`profiles/current` with the Agent process untouched. `--no-reconcile` is the
opt-out and is the only way a write still returns `sync=None`.

`RegistryTooling`'s two hooks have deliberately opposite failure contracts:
`snapshot_hook` is best-effort and swallowed; `reconcile_hook` is surfaced.
Neither can break the other.

---

## Data model — `runtime_instances` (54 columns)

PK = `runtime_profile_id` (e.g. `vllm-qwen32b-fp4`). Dataclass: `RuntimeInstance` in `models.py`, frozen + kw_only.

Field groups, condensed:

| Group | Notable fields | Notes |
|-------|----------------|-------|
| Identity | `runtime_profile_id`, `model_id`, `runtime`, `device`, `last_updated`, `registered_at` | `model_id` is a denormalized handle, no SQL FK |
| Provider binding | `client_id` (NOT NULL) | Cross-DB FK to `governance.db.clients`, validated in `RegistryTooling` only. Since BL-050 AP-3 the client must also be **active**: a profile on a retired client is a desired release with no target. The productive CLI composition (`cli._write_tooling`) wires `MKStore` from the `governance` DbSpec, so the FK is live rather than merely available; `mk_store=None` still skips it for bootstrap and fixtures (R20) |
| Container | `container_image`, `container_name`, `runtime_version` | `RuntimeInstance.runtime_release` (property, `models.runtime_release`, BL-157 AP-4-pre): the release the stored `container_image` states — the tag of `repo:tag` / `repo:tag@sha256:…` with a short family for `nvcr.io/nvidia/vllm` (vLLM), `nvcr.io/nvidia/tensorrt-llm/release` (TRT-LLM), `vllm/vllm-openai` (vLLM upstream), else the repository itself; a bare digest is `release unknown (…)`. Never a table of known digests, never a typed label. Not a column, not in the revision; the Router lists it. `container_image` may be `<repo>:<tag>@sha256:<64 hex>` (BL-157 AP-4-pre R1, composed by the Assessment handoff from a digest-only Subject + verified tag): intake, the chat_template digest-pin rule and both emitters carry it verbatim, nothing in EC/agent parses it, docker resolves the digest |
| Network | `endpoint`, `health_url`, `port` | Endpoint required when `runtime_status = RUNNING` (invariant, see lifecycle below) |
| Lifecycle scripts | `start_script`, `stop_script` | Generated by `generator/` (BL-050 AP-2); the checked-in device-agent copies were **deleted** in AP-4 WO-4-B2 — the Registry rows are the only source |
| Capabilities | `worker_capable` | `worker_capable` is the ONE worker-eligibility fact (BL-157 AP-3B, F152-15); for a handoff-written row it is the ruled run's `role_qualification` (QUALIFIED → true), restated on every UPDATE (PL 2026-10-06, Assessment FACT_SHEET §8d). The `capabilities` JSON column (four retired flags `openai_chat`, `openai_models`, `json_mode`, `tools`) was **dropped in migration 013** (BL-157 AP-5, F157-05) once nothing read it; the 2026-10-06 census found `tools` equal to `worker_capable` on all 7 productive rows, `openai_*` constant, and `json_mode` (true on two rows) dropped without export. `max_seq_len` was here until migration 011 dropped it. The name survives DOWNSTREAM as a DTO field (`ProfileConfig.max_seq_len`, `UnifiedProfileDTO.max_seq_len`), fed from `context_ui_max` — a wire name, not this table's |
| Canonical launch (BL-050 AP-2) | `model_revision`, `dtype`, `tool_parser`, `reasoning_parser`, `chat_template`, `served_model_name`, `kv_cache_budget_default` (+ `quantization`, stored in the sedcard block but classified launch truth) | NULL = UNRECORDED (no BL-052 evidence); parser tokens additionally admit `none` = evidenced absence. Token sets in `launch_schema.py`. `tool_parser`/`reasoning_parser` replace the dropped single-slot `fc_parser` |
| KV-cache + Profile-Start | `*_max_technical`, `*_ui_max`, `kv_cache_budget_default`; `kv_cache_dtype`, `kv_cache_dtype_allowed` (JSON array) | `kv_cache_budget_ui_max` is the Assessment-owned read-only RuntimeLaunch operator ceiling; `kv_cache_budget_default` is what the launch path reads. The five retained legacy UI columns (`max_context_ui_value`, `max_context_ui_min`, `kv_cache_budget_ui_value`, `kv_cache_budget_ui_min`, `kv_cache_dtype_ui_value`) were **dropped in migration 012** (BL-152 AP-6) once neither the panel nor any emitter touched them |
| Worker Governance | `worker_status` (enum), `default_max_tokens`, `default_temperature`, `worker_context_limit`, `worker_context_ui_value` | `worker_context_ui_value` is worker-governance truth with live readers, and is NOT RuntimeLaunch authority or transport. Migration 012 left it alone deliberately: it shares the `_ui_value` suffix with three of the five dropped columns and nothing else, and a suffix is not a semantics |
| Runtime extras | `cli_flags` (JSON object), `quirks` (JSON object) | Pydantic-validated in Tooling |
| Sedcard (denormalised) | `model_display_name`, `model_family`, `parameter_count`, `quantization`, `training_language`, `strengths`, `reasoning_depth`, `notes`, `work_quality`, `response_time_avg` | Descriptive, except `quantization`: it is stored here but reaches the vLLM command line, so it is classified launch truth and is revision-relevant (see above). `model_display_name` is required by the Router (`ProfileConfig.display`); an Assessment handoff writes it DERIVED (`<name> (<publisher>)`, Assessment FACT_SHEET §8d) on CREATE and re-derives it on UPDATE (F157-12, PL 2026-10-06) |
| Warmup | `warmup_prompt`, `warmup_max_tokens`, `warmup_timeout_sec` | |
| State | `runtime_status`, `runtime_status_since` | See lifecycle below |
| Provenance | `created_via` (enum), `created_by`, `created_at` | `created_via ∈ {assessment, admin_bootstrap, admin_hotfix, migration}` |

`RuntimeInstance` exposes parsed values via `cli_flags_dict`, `quirks_dict`,
and `kv_cache_dtype_allowed_list`. `capabilities_dict` and its
`RegistrySemanticError` left with the column in migration 013 (they validated
flags nothing read).

### AP-4 profile authority boundary

- Registry owns the context ceiling (`context_ui_max`), capability flags, and warmup values.
- `profile_revision()` (`launch_schema.py`) digests the 25 generator-relevant
  fields under tag `bl050.ap2.v3`. Membership follows a field's role, not its
  column block: `quantization` counts, `model_display_name` does not.
  `chat_template` left the set at AP-5 WO-5-B0 while no emitter projected it.
  Since BL-157 AP-4-pre (F152-11 opened for its first qualified consumer) it
  is digested again, as `OPTIONAL_GENERATOR_RELEVANT_FIELDS`: **only when the
  row states one**. A NULL template emits no flag, so such a row generates
  the same bytes as under v3 and keeps its v3 digest (all productive rows:
  regenerated byte-identical, 18 files); a stated template emits
  `--chat-template` and moves the digest. The tag therefore stays
  `bl050.ap2.v3`, and the template stays out of `RESOLUTION_REQUIRED` (NULL is
  the stock template, not a gap). Narrowing or widening the required set
  still bumps the tag — v2 and v3 read the same row differently and must not
  agree on a digest.
- **`chat_template` rule** (`launch_schema.chat_template_violations`, one rule
  for intake/`intake-update` via `validate_launch_fields`, the vLLM emitter and
  the Assessment projection): a stated template must be an absolute POSIX path
  inside the container image (`CHAT_TEMPLATE_NOT_IN_IMAGE` otherwise:
  relative, host-shaped, `..`, or not one shell word), must not lie under a
  `cli_flags.container.mounts` target (`CHAT_TEMPLATE_MOUNTED`: a mounted
  template is a host file, BL-167 scope), and `container_image` must be
  digest-pinned `<repo>@sha256:<64 hex>` (`CHAT_TEMPLATE_IMAGE_NOT_PINNED`):
  the template's identity is the image digest. The vLLM emitter renders
  `--chat-template <path>` (and the Spec `fixed_flags` entry) and refuses an
  ungoverned value (`EMITTER_REFUSED`), so a value the manifest ingest wrote
  past intake cannot reach a command line. The TensorRT emitter projects no
  template and refuses a row stating one, rather than digesting an inert value.
- Router validates and projects those facts without inventing a sequence
  length or warmup defaults. Worker eligibility is projected from
  `worker_capable`; the retired `capabilities` flags were never projected
  after BL-157 AP-3B (F152-15), and migration 013 dropped the column. Missing or invalid profile facts raise a sanitized
  `RegistryProfileProjectionError`. **That
  failure is row-local** (F152-04). Since BL-152 AP-2 both producers of Heavy
  profiles — the boot loader and `RuntimeManager._get_live_profiles` — go
  through `runtimes_loader.project_heavy_profiles`, which catches exactly that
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

### AP-6 RuntimeLaunch boundary

- `/api/profiles` is read-only and projects `kv_cache_budget_ui_max` as the
  sole Registry launch-bound fact needed by RuntimeLaunch. It projects no
  writable `*_ui_value`, profile preference, or Device-Spec launch fact.
- `RegistryStore.update_runtime_ui_values()` is retired; no productive Router/UI
  writer persists RuntimeLaunch preferences into Registry.
- The sole editable Heavy value, `kv_cache_budget`, is browser-local preference
  plus optional process-start transport. Registry supplies its operator ceiling;
  Device Agent resolve owns final launch validation. The selection itself is
  not Registry profile authority.
- The legacy schema columns and baseline values were intentionally retained
  by BL-050 AP-6, which performed no migration or drop-column work, so that
  complete backup/import round-trips remained possible. **Superseded by
  BL-152 AP-6:** with no reader and no writer left anywhere, round-trip was
  the only thing the columns were still for, and a column kept solely so a
  backup can carry it is a contract about nothing. Migration 012 dropped all
  five. A JSON export taken before it is therefore not importable — that is
  the accepted cost (PL disposition, precedent BL-050), and `import` refuses
  such a file by name rather than dropping the keys in silence. A pre-drop
  whole-file `.db` snapshot is written by `migrate up` and remains the way
  back.

---

## Launch manifest ingest (BL-050 AP-2)

`manifest_ingest.py` writes BL-052 frozen launch truth onto the six canonical
rows. CLI: `ingest-manifest <manifest.yaml> [--addendum <overlay.yaml>]
[--profile KEY]` — the manifest path is a required positional, never defaulted,
so no run can ingest a manifest nobody named. Every write goes through
`RegistryTooling.update_instance`; the module holds no `RegistryStore`
reference.

Both files are parsed strictly: a mapping that declares one key twice is
refused as `manifest unreadable` / `addendum unreadable` rather than resolved
last-wins. The merge rule below reasons about one value per key per side, so a
key written twice on either side would silently drop the losing value before
`OVERLAY_CONFLICT` could ever be raised over it.

**Two inputs (BL-050 AP-2 WO-2-B2b).** The frozen base manifest is byte-stable
by ruling and is never edited. Facts recovered *after* the freeze live in an
additive overlay (`D:\Gepetto_PM\BL-050_Evidence\bl052_freeze_launch_addendum.yaml`),
whose entries are `{value, source, base_line?, note?}` — a `source` is
mandatory, because a value without provenance is indistinguishable from a
guess. Merge rule per key: base evidenced wins; base `UNRECORDED` is filled by
the overlay; **both evidenced and different refuses the profile**
(`OVERLAY_CONFLICT`) rather than picking a winner. An overlay profile the base
does not carry as `FROZEN` is refused by name. The report states each filled
key's origin as `BASE` or `OVERLAY:<source>`.

Keys naming a *flag form* rather than a fact — `revision_flag_form`,
`parser_flag_forms`, `extra_llm_api_config` — are reported as
`PROJECTION_EVIDENCE` and never written: `--revision` vs `--hf_revision` is one
fact under two spellings, and which spelling a runtime wants is the emitter's
problem (WO-2-B3), not a Registry column. A key the base evidences and the
overlay does not is reported the same way; nothing in this ingest is dropped in
silence.

**`UNRECORDED` = NO WRITE** (BL-050 AP-3 WO-3-B2b, concept D7). The ingest owns
a column only when the manifest states an authoritative value for it. "BL-052
recorded nothing here" is not a value, and writing NULL for it made the ingest
an authority on the absence as well as on the fact.

The earlier rule — `UNRECORDED` clears the column, because "a wrong value is
worse than an absent one" — was right for its one job: the 26.03 purge in
WO-2-B2, which cleared the stale legacy defaults **once**. That purge stands and
does not need repeating on every run. What the rule cost afterwards was every
operator value in a column the freeze happens to be silent about, erased by a
re-ingest that was supposed to be idempotent; WO-3-B1b M7 removed `port` from
the ingest for exactly this reason, and this generalises the fix instead of
naming one more column.

YAML `null` is unchanged: an evidenced absence **is** evidence, and where the
column has an explicit-absence token (the parsers' `none`) that token is
written.

The report therefore carries three distinct classes, and collapsing any two of
them is what let an evidence gap read as a schema decision:

| Class | Meaning |
|---|---|
| `written` | the manifest stated it and the Registry holds it |
| `UNRECORDED_SKIPPED` | the manifest was silent; nothing was written, and the column keeps whatever it held |
| `NOT_PERSISTED` | the manifest stated it and the Registry deliberately does not store it |

`nulled` is now empty by construction — the ingest no longer clears a column on
silence, so it has nothing to report. A column that is still NULL after the run
appears in `RESOLUTION_REQUIRED`, which is where it always belonged.

**The ingest never writes `port`, `endpoint` or `health_url`** (BL-050 AP-3
WO-3-B1b M7, PM1 + PL 2026-09-07). The LLM port is deployment convention the
operator owns — one LLM per device, one port per runtime family (vLLM 8001,
TensorRT 8002) — not a launch fact, and WO-2-B2's `endpoint_port -> port`
mapping over-reached. The cost was measured, not argued: a dev re-ingest
overwrote an operator-written 8001 with the manifest's 8101 on two rows and
**NULLed it entirely** on two more, because those profiles' `endpoint_port` is
`UNRECORDED` in the freeze — which left them refusing generation on
`REQUIRED_FIELD_NULL: port`. An evidenced `endpoint_port` is now
`PROJECTION_EVIDENCE` on both the base and the overlay path: the manifest still
says what the freeze observed, it just is not authority over what the row
serves on now. Ports are written by `cli update-instance --port/--endpoint/
--health-url`. A NULL port is still named in the `RESOLUTION_REQUIRED`
worklist — M7 stopped the ingest *writing* the column, not *asking* about it.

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
environment shapes that differ by **secrecy**, not convenience (AP-5 WO-5-B0):

| Key | Holds | Emitted as | Why |
|---|---|---|---|
| `env_names` | a NAME only | `--env NAME` | the variable's value is a credential; docker forwards whatever the device already holds, and the Registry never records it |
| `env` | `NAME -> value` (both `str`) | `--env NAME=value` (shell-quoted) | the value IS the launch fact — `TIKTOKEN_RS_CACHE_DIR=/tiktoken-cache` points at a bind mount; it is anatomy, not a credential |

A name matching a secret marker segment-wise (`TOKEN|SECRET|KEY|PASSWORD|PASS|
CREDENTIAL`, split on `_`, case-insensitive) is refused by the validator in
either shape. The two shapes must be **disjoint**: a name in both would emit
`--env NAME` and `--env NAME=value` for one variable, and which docker keeps is
an ordering accident. The ingest maps manifest `launch.environment` to `env`
and **refuses the profile** on a secret name there — under the old names-only
rule dropping it was safe because no value existed to leak; this shape holds
values, so a secret name means the evidence file itself contains a credential.
A non-`str` value refuses too: the value is rendered verbatim into a shell
command line and there is no safe coercion to guess. Empty namespaces are
omitted; a profile with neither is `{}`.

A `mounts` mapping is normalised to its mount-string entries. The base
manifest also uses that mapping for a *negative* assertion
(`external_tiktoken_cache: false`, L57-58); such non-string entries are
dropped and reported, never coerced — admitting them would make the map
polymorphic to say something it already says by not containing the entry.

**`target_common_frame` (AP-5 WO-5-B0, PL/PM2 ruling 2026-09-07).** The
addendum may carry a top-level block scoped by `client_id`, whose `mounts`
apply to every FROZEN profile of that client — including profiles the overlay
says nothing about at all, which is the case that matters: the three rows that
reached AP-5 with no HF-cache mount are exactly the three whose freeze recorded
no mounts. The HF cache bind is Spark **target** anatomy (PRP §1 common docker
frame, identical on all three surviving freeze containers), not runtime-family
anatomy and not per-profile evidence; recording it six times would make six
independently-editable copies of one fact. Frame and per-profile mounts are
**unioned**: the same name with the same value is the expected case, not a
collision, and the same name with a different value raises `MOUNT_CONFLICT` and
refuses the profile — so the merge order is deliberately not load-bearing. A
frame without a `client_id`, or a frame mount without a `source`, refuses the
run.

**`historical_mounts`.** A per-profile overlay key listing mounts the freeze
observed and BL-050 does **not** carry forward. Never ingested, never
projected; reported per mount name as `NOT_PERSISTED ... (HISTORICAL_NOT_
PROJECTED)`. The live case is `trt-qwen30b-moe-fp4`'s
`/tmp/bl052-qwen3-30b-a3b.yaml`, superseded by the generated
`<container_name>.llmargs.yaml` and whose host file no longer exists — docker
would bind an empty directory over it. It is a distinct key rather than an
omission because "no such mount was observed" and "this mount was observed and
is not carried forward" need different answers from a future reader.

Three manifest value kinds, deliberately never collapsed:

| Manifest | Meaning | Written as |
|---|---|---|
| a value | evidenced | the value (canonicalised via `launch_schema` where a token set exists) |
| `UNRECORDED` | BL-052 evidenced nothing | SQL `NULL` — including over a stale legacy value, because a wrong value is worse than an absent one |
| YAML `null` | evidenced ABSENCE | the explicit-absence token where the column has one (`none` for the parsers), else `NULL` |

Rows are never created or deleted: a `FROZEN` key without a row is refused, and
a `model.artifact` or `runtime.family` that disagrees with the row refuses that
profile rather than rewriting either identity. `QUALIFICATION_CANDIDATE`
profiles are skipped and reported. The patch is diffed against the live row, so
a second run issues zero writes.

Never written by the ingest: sedcard fields other than `quantization`,
worker governance, and `kv_cache_budget_default` — a tested ceiling is not a
default ruling (manifest L16/L63). **Ruled in AP-4 (D7):** the default is a
FROZEN launch value written by the operator through
`update-instance --kv-cache-budget-default`; `*_ui_max` is a ceiling and is
never a default source. `max_seq_len` and the five legacy `*_ui_value`/`*_ui_min` columns were on
this list until they stopped being columns — migrations 011 and 012
respectively. `worker_context_ui_value` is still a column and is still never
written by the ingest.

The report carries, per profile, `profile_revision` before/after, columns
written/NULLed, `cli_flags` keys, `NOT_PERSISTED` (evidenced but deliberately
dropped), `UNMAPPED` (evidenced with no rule — escalates rather than being
guessed into a column), and `RESOLUTION_REQUIRED`: launch-relevant columns still
NULL, derived from `GENERATOR_RELEVANT_PROFILE_FIELDS` so the worklist cannot
drift from what the generator reads. A non-empty worklist is not a failure.

---

## Client release generator (BL-050 AP-2 WO-2-B3)

`generator/` turns canonical rows into the artefacts a Device Agent runs.
CLI: `generate --client <id> --out <dir> [--dry-run]`. Exit 0 only when every
selected profile generated.

Output is FLAT: `<profile_id>.yaml` Specs, `<container>_start.sh`,
`<container>.llmargs.yaml` (TensorRT only), `<family>_stop.sh`. The deploy build
consumes exactly this directory and splits it into `profiles/specs` +
`profiles/scripts`.

`ReleaseResult.profile_bundle_id` (BL-050 AP-4) is the full sha256 identity of
the artefact set — sorted relative paths + exact bytes, length-framed. Computed
from `files`, so a dry run reports the id the written release would carry and an
operator can see whether a release would change before anything touches disk. It
equals `manifests.compute_profile_bundle_id()` over the written directory, which
is what the bundle builder stamps into `profile-manifest.json`; the digest
contract lives in `deploy/manifests.py` and is imported lazily, as `verify_specs`
already does.

| Piece | Where | What |
|---|---|---|
| orchestration | `generator/core.py` | emitter dispatch, required-field refusal, collision guard, all-or-nothing write, `verify_specs` |
| vLLM emitter | `generator/vllm.py` | Spec + start script; `required_fields`; `lifecycle_scripts`; quantization flag lookup |
| TensorRT-LLM emitter | `generator/tensorrt.py` | Spec + start script + derived `LlmArgs` config; `lifecycle_scripts`; argv/config split |
| script frame | `generator/scripts.py` | docker anatomy, labels, run manifest, family stop script |
| serialisation | `spec_generator.py` | `_derive_filename` (PK + `.yaml`), `_spec_to_yaml` |

**Refusal over invention.** An emitter declares the fields it cannot produce a
correct artefact without; a NULL among them refuses that profile by name and
field. No legacy default, no runtime default, no plausible number — each would
yield a file that looks launchable and is not. vLLM requires
`kv_cache_budget_default, context_ui_max, kv_cache_budget_ui_max,
container_name, container_image, port, dtype, kv_cache_dtype, tool_parser,
reasoning_parser`. `quantization`, `model_revision` and `served_model_name` are
optional: their flags are simply omitted when NULL. A runtime with no
registered emitter refuses loudly rather than being skipped.

**A generatable row must also be a startable one** (BL-152 F152-14). Each
emitter declares the artefacts it names for a row —
`Emitter.lifecycle_scripts(row)` returns `{start_script: "<container>_start.sh",
stop_script: "<family>_stop.sh"}` — and `check_generatable` refuses the row
when either Registry column disagrees, under two codes that name the column and
carry the expected filename in `ProfileRefusal.expected`:

| Code | The column | Why it is its own code |
|---|---|---|
| `SCRIPT_NAME_NULL` | empty | the normal state of a Registry just restored from the public baseline, so it is a per-host provisioning gap; `EC.profiles.reconcile` may read it as `PROVISIONING_REQUIRED` |
| `SCRIPT_NAME_MISMATCH` | filled, names a file that will not exist | nothing about the host is missing, a value is wrong; stays `REFUSED` |

The reason
is not tidiness: the Router aborts a start with `AGENT_RESOLVE_INCOMPLETE` when
the Agent-resolved `script_name` differs from `start_script`
(`router/core/runtime_manager.py`) and projects a NULL column as `""`, so
without this check a row generates, deploys, reports `DEPLOYED` and then
refuses to launch — at the one moment the operator has no move left. The check
lives beside the derivation, in the emitter, so there is no second authority on
what a generated file is called; the Router's start-time comparison is
unchanged. `container_name` stays a `REQUIRED_FIELD_NULL` (the derived name
cannot be computed without it), which keeps a fresh host's provisioning
classification intact.

**The PACKAGE owns emitter registration** (BL-152 AP-4, F152-09). Registration
happens as an import side effect of an emitter module, and
`generator/__init__.py` performs those imports, so

```python
from Gepetto.EC.registry.generator import check_generatable   # complete
```

is complete on its own and **no consumer names a concrete emitter**. Before
this, every consumer imported `generator.vllm` and `generator.tensorrt`
itself, which made the answer to "would this row generate?" a function of what
the caller remembered to import: a third emitter would have been registered
only where someone added the line, and everywhere else the row would have read
`UNSUPPORTED_RUNTIME` — a refusal indistinguishable from a genuinely
unsupported runtime, on a perfectly generatable row. It also made the Router
name runtime families it must not know about (CI-4/CI-9), which is the edge PL
declined to certify.

Still **explicit, never discovered**, for the reason `register_emitter` already
gives: a family whose module is missing must refuse loudly, not be silently
skipped by a scan that found no plugin. The price is a list that can be
forgotten, and `tests/test_generator_registration.py` is what makes forgetting
fail there — it derives the emitter set from the module-level
`register_emitter(...)` calls the package ships, proves a FRESH interpreter
importing only the package sees every one of them, and fails on any production
module outside `Gepetto/EC/registry/` that names an emitter.

**Inside the Registry too.** `cli.py cmd_generate` carried the same two imports
and no longer does — intra-capability, so no ledger edge ever recorded it, but a
second place that has to remember a third family exists is a second place that
can forget. The reviewed cross-capability edges into the generator are now
exactly two, both at the package: `router/core/runtime_manager.py` and
`profiles/reconcile.py` (`test_consumer_containment.BL152_RELATIONS`).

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

**Docker on the generating host (F157-07).** The resolver's Step 8.5 asks the
local docker CLI for each Spec image's digest (capability filter). On a host
without a docker CLI — the MainHost, where docker runs inside WSL —
`verify_specs` probes once (`shutil.which`), logs `DOCKER_CLI_UNAVAILABLE`
once per run, and hands the resolver an inspector answering "no digest"
without shelling out. With a CLI present nothing is swapped: an image docker
does not hold is still reported per image ("Cannot resolve digest … (not
pulled?)"). Generated bytes depend on neither.

**Emitter constants (no canonical column carries them).**
`constraints.kv_cache_budget.base_range.min = 0.5`, `step = 0.05` — the
unanimous precedent of the four hand-written vLLM Specs. The *ceiling* is not a
constant: it is the row's `kv_cache_budget_ui_max`.

**Quantization is a lookup, not a transformation.** `modelopt_nvfp4` projects
to `--quantization modelopt` while `modelopt_fp4` projects to itself; `mxfp4`,
`fp8_checkpoint` and `compressed_tensors_nvfp4` emit no flag at all
(self-describing checkpoints). No rule derives one from the other — the table is
evidenced per profile (WO-2-C). `compressed_tensors_nvfp4` (BL-157 AP-3B): vLLM
resolves `quantization=compressed-tensors` from the checkpoint itself, and a
`--quantization modelopt` start exited 1 on a config/argument mismatch (BL-134
CR2), so the flag is omitted rather than invented. `modelopt_mixed` (BL-158
WO-7-B, DP59): ModelOpt MIXED_PRECISION as vLLM resolves it from the
checkpoint's `hf_quant_config.json` (e.g. `nvidia/Qwen3.8-27B-NVFP4`); canonical
and informational only, no flag (the Build Card §6.1.1 launches pass none).

**`cli_flags.runtime` values are shell-quoted** (BL-157 AP-3B,
`scripts.runtime_flags`). A true boolean stays a bare flag; every other value is
rendered as ONE POSIX-quoted word (`shlex.quote`), so a value with spaces,
quotes, `$`, backslashes or canonical JSON (an MTP `speculative_config`, or
since BL-158 WO-7-B a `default_chat_template_kwargs` object such as
`{"preserve_thinking":false,"reasoning_effort":"medium"}`, rendered after the
parsers as `--default-chat-template-kwargs '<json>'`) reaches the runtime as the
single argv element the row states. A plain token
(`4`, `0.9`, `auto`) needs no quotes and renders exactly as before: regenerating
the six baseline profiles produced byte-identical artefacts. Proven by executing
the serve line's argument expansion in bash (`test_generator_vllm.py`
`TestRuntimeFlagArgvRoundtrip`), not by string comparison.

**One fact, one source.** `--trust-remote-code` and `--enable-auto-tool-choice`
are *not* hardcoded despite appearing in every evidenced launch: they are
evidenced facts living in `cli_flags.runtime`. Emitting them from a template as
well would be two spellings of one fact. Conversely `-e HF_TOKEN` *is* family
anatomy — present in all three freeze containers, and a credential the Registry
deliberately never stores.

**Secrets are sourced, never inlined.** Generated scripts `.`-source
`$HOME/.config/gepetto/secrets.env` and forward secret-valued variables by
name (`--env NAME`, from `cli_flags.container.env_names` and the family
`HF_TOKEN`). No credential value ever reaches a generated file.

**Non-secret env values are emitted, because forwarding them forwards
nothing.** `cli_flags.container.env` renders as `--env NAME=value`, the value
passed through `shlex.quote` (POSIX rules on every host — the script is bash
wherever it was generated). WO-5-A E3 is the case: `trt-gptoss120b` declared
`TIKTOKEN_RS_CACHE_DIR` under `env_names`, so the script emitted a bare
`--env TIKTOKEN_RS_CACHE_DIR` that forwarded nothing, because no device sets
that variable — while the cache it names *was* bind-mounted at
`/tiktoken-cache`. Emission order is family names, then `env`, then
`env_names`, first writer wins, so a row naming a family variable cannot
shadow the mechanism a secret travels by.

**Mounts deduplicate on the bind spec, not the key.** A `target_common_frame`
and a profile's own evidence can name one bind under different keys
(`hf_cache` / `cache`); two identical `--volume` lines are not an error docker
reports, they just read like two different facts in the run record.

**Provenance that outlives the container.** Every launch carries
`--label gepetto.profile_id` / `--label gepetto.profile_revision` and writes
`/tmp/gepetto_run_<container>.json` including the revision. WO-2-C's lesson:
every fact recoverable two weeks after the BL-052 freeze came from
`docker inspect`; every fact lost came from a file. No `--rm`, so the container
survives its own exit and stays inspectable.

---

### TensorRT-LLM emitter (WO-2-B4)

`generator/tensorrt.py`, registered for `runtime == "tensorrt"`. Emits three
artefacts per profile — Spec, `<container_name>.llmargs.yaml`,
`<container_name>_start.sh` — plus the family `trt_stop.sh`.

**One mechanism, not two.** The frozen BL-052 launches disagreed with each
other: `trt-gptoss120b` put every LlmArgs value on argv; `trt-qwen30b-moe-fp4`
split four into a mounted `--config` YAML and pinned the revision under
`--hf_revision`. Ruling D7 R8-R12 collapses that, and the emitter implements
it: **every** profile gets a derived config and a `--config`; `--revision` is
the one canonical revision flag; quantization is never projected (TensorRT-LLM
reads it from the checkpoint — evidenced by its absence from both frozen argv,
including the NVFP4 profile).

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
launch argument: it appears in neither frozen argv nor the evidenced config
`carried_keys`, and writing it into the config would hand `trtllm-serve` a key
it does not define.

WO-2-B4 filed it under `cli_flags.runtime` and excluded it again at emit time,
so it surfaced through `ReleaseResult.notes` on every run. BL-050 AP-3
WO-3-B1b reclassified it **NOT_PERSISTED** at ingest (`_LAUNCH_NOT_PERSISTED`
in `manifest_ingest.py`): it is reported as
`launch.model_native_max_position_embeddings` and never written, so the column
carries no second spelling of a fact and the notes channel is silent. The
emitter's `_NOT_A_LAUNCH_ARG` guard stays — a legacy row still holding the key
must not project it. The operational ceiling the manifest states beside it
(`max_seq_len` / `max_model_len`) is unaffected and still lands in
`context_max_technical`.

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

### Reconcile authority — only the state root's Registry (BL-152 AP-1 F152-01A, AP-3B F152-01B)

**A device is converged only by the Registry of the active state root**, from
**every** entry. The rule is one function, `store.is_state_root_registry`,
consulted in two places that are now both closed:

| Entry | Where the rule is applied |
|---|---|
| Registry write hook | `cli._write_tooling` → `_reconcile_hook_for`, before the hook is wired |
| `python -m Gepetto.EC.profiles reconcile` (operator **and** boot campaign, incl. `--db`) | `profiles.reconcile.reconcile_all`, before the loop and before any release is generated |

The composition check below is the first layer; the second lives in
`EC/profiles` and covers the doors this package never sees. Both call the same
function — defence in depth, not two rules that can drift.

Every sanctioned write composes through `cli._write_tooling`, which asks
`store.is_state_root_registry(store.db_path)` before wiring the post-commit
reconcile hook:

| The database the write went to | Reconcile |
|---|---|
| The Registry of the active state root (`persistence.state_root.registry_db_path()`), however spelled — case, `.`/`..` segments, relative or absolute all resolve to one answer | **Enabled.** Existing behaviour, unchanged |
| Anything else — a temp DB, a copy, a second state root | **Skipped**, reason `NOT_STATE_ROOT_REGISTRY`. The write still commits |

The skip is reported, never silent, and since AP-3B it is **typed**: the hook
returns a `ProfileSyncResult` whose `per_client` carries
`ClientSyncStatus.NOT_STATE_ROOT_REGISTRY` for every client the write touched,
aggregating to `DEGRADED`. A caller branches on a member of the status set; the
message-prefix convention that stood in for the missing member is gone.
`--no-reconcile` ("the operator asked to defer") and this ("these rows have no
authority over any device") therefore still do not print the same thing, and
they no longer have to be told apart by reading prose.

`DEGRADED`, not a precondition failure, for the reason `NOT_PRODUCTION_ROOT` is:
the guard *held*, nothing was generated and nothing on any device moved — and
writing to a database that is not the state root's Registry is the ordinary
condition of every copy and every test. **The Registry write itself commits and
stays committed**; the hook runs after the commit and never reports on it.

Why it is not `NOT_PRODUCTION_ROOT`: that guard (`profiles/reconcile.py`
`reconcile_client` → `persistence.state_root.is_production_root()`) asks where
the **code** runs from — a sealed release beside its manifest — never where the
**rows** came from. On a productive host it is satisfied for every database the
process opens, so it cannot fire for a temp database; during BL-152 AP-1 a
single `intake` run against a pytest-shaped temp DB published a one-profile
bundle onto the live device under the predecessor guard, which had the same
blind spot. The two guards are complementary and both remain.

`is_state_root_registry` is **fail-closed**: an unresolvable state root answers
`False`. A wrong `False` costs a convergence an operator can re-run; a wrong
`True` costs an unrelated database published to a device. It deliberately
ignores the `store._DEFAULT_DB_PATH` override slot, which is a test seam no
production code sets — honouring it would let a redirected default make a tmp
database authoritative, disarming the guard exactly inside a test suite.

**F152-01B is closed (BL-152 AP-3B).** The direct `python -m
Gepetto.EC.profiles reconcile --db <path>` entry now consults the same
function, inside `reconcile_all`, ahead of generation: a non-authoritative
`--db` generates nothing, contacts no device, and reports
`NOT_STATE_ROOT_REGISTRY` per client with exit 2. That door is how a temp
database published a one-profile bundle onto `spark-509a` during AP-1 — the
write hook was guarded and this entry was not.

---

### Reconciliation contracts (BL-143)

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
`test_runtime_lifecycle_store.py` (facade semantics, `since` preservation,
`test_already_running_is_a_noop_preserving_since`) · `test_store.py`
(`test_since_marks_the_reacquisition_instant`, `test_already_running_is_a_noop_and_preserves_since`,
`test_off_is_a_noop_and_preserves_since`, atomicity and intermediate invisibility).

---

## CLI

**Productive Registry** (`D:\Gepetto_State\registry\registry.db`): only from the production
operator shell (`Core/Runbook.md` §Golden Path: Production operator shell — release interpreter
`$GP` of `D:\Gepetto_Prod\current`, `GEPETTO_INSTANCE_DIR=D:\Gepetto_Prod\instance`, cwd outside
every worktree):

```powershell
& $GP -m Gepetto.EC.registry.cli <subcommand>
```

Audit triad: code origin = the release (`& $GP -c "import Gepetto;print(Gepetto.__file__)"`) ·
mutation destination = `D:\Gepetto_State\registry\registry.db` · binding verified =
`& $GP -m Gepetto.persistence release-identity` ends `production=True`. Any other code that
opens this DB — a dev lane, a rehearsal or a materialized but inactive release, via instance
config or an explicit path — is refused `NOT_PRODUCTION_ROOT` before the SQLite open
(*Opening a store*, §Three write surfaces); the marker `D:\Gepetto_State\gepetto-productive-state-root.json` is what makes
the root productive.

**Dev store** (a lane's own `<lane root>\Gepetto\var\data\registry\registry.db`, no
`data_dir` set): from the lane root, the lane's interpreter:

```powershell
cd <lane root>; $env:PYTHONPATH = "<lane root>"
.\.venv\Scripts\python.exe -m Gepetto.EC.registry.cli <subcommand>
```

A lane's store exists only after `python -m Gepetto.persistence migrate up --db registry` in that
lane; until then every open is `REGISTRY_MISSING` (nothing is created).

Subcommands:

| Command | Purpose |
|---------|---------|
| `list` | List all runtime instances |
| `show <runtime_profile_id>` | Show full detail for one instance. **Renders every provisionable column** — a column a release can refuse over must be readable here |
| `add-instance <runtime_profile_id> <model_id> <runtime> ...` | Register new instance (Pydantic-validated, FK-checked) |
| `intake <file> --created-via {assessment\|admin_bootstrap}` | Register a **validated, generatable** instance from one launch-parameter file. See below |
| `intake-update <file>` | **Governed update** of an existing instance: the same checks as `intake` on the complete merged row, identity refused if changed. The path for qualified data (Assessment handoff). See below |
| `update-instance <runtime_profile_id> [fields]` | **Admin corrections only** — a raw partial patch (typed write-model validation, but no unit/ordering/generatability check, cannot set an identity column or clear one); qualified data must go through `intake-update`. BL-152 AP-1 added `--dtype` and `--model-revision`: both are canonical launch columns the generator reads and both were updatable in the store all along, so until now the only way to correct either was a hand-written UPDATE against the live database |
| `delete-instance <runtime_profile_id>` | Delete instance (pre-delete auto-backup) |
| `export --output <path>` | JSON snapshot of all instances |
| `import --source <path>` | Restore from JSON (pre-import auto-backup, clears + reinserts) |

### `intake` — validated profile intake (BL-152 AP-1)

`python -m Gepetto.EC.registry.cli intake <file> --created-via {assessment|admin_bootstrap} [--no-reconcile] [--allow-dev-root]` (`--allow-dev-root`: accepted and has **no effect** (BL-168 D1))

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

Then, still before the write:
- create-only, an existing `runtime_profile_id` is `DUPLICATE_PROFILE_ID`. Intake never overwrites; use `intake-update`.
- a `container_name` another profile already uses is `CONTAINER_NAME_COLLISION` (F152-23). The rule is `launch_schema.container_name_collisions`, and the tooling writers enforce it too (`ContainerNameCollisionError`, `code = CONTAINER_NAME_COLLISION`), so `add-instance`/`update-instance` cannot create the collision either. The bulk restores (`import`, `import-baseline`) go through `tooling.import_instances`, which checks the batch against itself (and against the surviving rows when the table is not cleared) **before** the pre-import backup, the clear or any insert (O-3). `container_name` is `seedable-local`, so a baseline file never carries one.

Rules that are easy to get wrong:

* **Every offending field is named in one pass.** A file with four faults
  reports four refusals and exits 1. A typo'd column is reported twice over —
  once as `UNKNOWN_KEY`, once as the `REQUIRED_FIELD_NULL` it failed to supply.
* **Nothing is written on any refusal**, and the reconcile hook does not fire.
  `check_generatable` runs on the UNPERSISTED candidate; there is no
  insert-then-check and so no compensating delete.
* **Intake never rewrites a value** (Campaign P19). A manifest spelling such as
  `ModelOpt_NVFP4` is refused with the canonical set named, not mapped.
  `canonical_quantization` belongs to `ingest-manifest`, which is translating
  an external document; intake is recording an operator's claim.
* **`created_via` comes only from the flag.** Naming it in the file is a
  `NOT_WRITABLE` refusal, so the provenance marker stays falsifiable.
* On success the write goes through `tooling.add_instance` — the same
  sanctioned path as `add-instance`, so Pydantic, the MK client FK (exit 2),
  the auto-snapshot and the reconcile hook all apply unchanged. Whether that
  hook converges a device depends on the authority rule below: a temp or
  copied Registry commits and reports `NOT_STATE_ROOT_REGISTRY` instead.

### `intake-update` — governed update (BL-157 AP-3B)

`python -m Gepetto.EC.registry.cli intake-update <file> [--no-reconcile] [--allow-dev-root]` (`--allow-dev-root`: accepted and has **no effect** (BL-168 D1))

The file names `runtime_profile_id` and states the columns it changes: a value
replaces, an explicit `null` clears, an omitted key keeps. `intake.plan_update`
merges that onto the existing row into a COMPLETE candidate and runs the one
decision procedure `plan_intake` uses (`intake._decide`): key admissibility,
`validate_launch_fields`, `check_generatable`. There is no second validator.

| Rule | Behaviour |
|---|---|
| Identity | `IDENTITY_COLUMNS` = `runtime_profile_id`, `model_id`, `runtime`, `device`. A different value is `IDENTITY_CHANGE`: a different profile is a CREATE under a new id. The first three are the Registry's existing contract (`RegistryStore.update_instance` forbids the PK and `model_id`; the manifest ingest refuses an artefact/family mismatch rather than rewrite an identity); `device` joined by PL ruling (BL-157 AP-3B, O-1) — the same model on another device is another qualified deployment. The admin `update-instance --device` is unchanged and stays a correction tool, not a qualified-data path |
| Absent row | `PROFILE_NOT_FOUND`; use `intake` |
| Collision | `CONTAINER_NAME_COLLISION` before the write |
| Write | only the changed columns, in one `UPDATE` statement through `tooling.update_instance` (client FK exit 2, auto-snapshot, reconcile hook on a generator-relevant change). Nothing changed → `Unchanged:` and no write |
| Provenance | `created_via`, `created_by`, `created_at`, `registered_at`, lifecycle state: untouched. `last_updated` moves |
| Output | `Updated (intake): <id> (<columns>)` / `Unchanged: <id>`, and `profile_revision: <digest>` (also printed by `intake`) |

### Generatability and writability authority (BL-152 AP-1)

Three facts that used to live inside the generator's loop, or nowhere, are now
callable:

| Authority | Where | Answers |
|---|---|---|
| `generator.check_generatable(row)` | `generator/core.py` | "would this row generate?" — the same `ProfileRefusal` list `generate_client_release` acts on, from the same `_evaluate` call. Pure: no filesystem, network, device or Registry. One row; the derived-name collision guard stays with the release, where the set exists |
| `launch_schema.FIELD_UNITS` | `launch_schema.py` | the declared type, unit and range of every launch column. `kv_cache_budget_*` are GPU-memory **fractions** (`0 < x <= 1`), `context_*` are **token counts** (`int >= 1`) — the confusion the table exists to stop. Keyed by `GENERATOR_RELEVANT_PROFILE_FIELDS` plus dotted nested facts (`cli_flags.runtime.max_batch_size`) |
| `launch_schema.intake_writable(column)` | `launch_schema.py` | whether an intake path may set a column. A **positive allowlist** of 47, with 7 closed columns each carrying an operator-facing reason (47 + 7 = the 54 columns; `capabilities` left the allowlist with migration 013). Raises `LaunchVocabularyError` on an unclassified column — an unknown column is a schema change nobody ruled on, and defaulting it to read-only would let that land looking deliberate |

`validate_launch_fields` judges only values the row **states**; absence is
UNRECORDED and is `check_generatable`'s question, answered against a named
emitter. The two are deliberately separate, so a row can be told "this number
is on the wrong scale" without also being told which runtime it fails to launch.

The closed 7: `runtime_status`, `runtime_status_since`, `registered_at`,
`last_updated`, `created_via`, `created_by`, `created_at`. `chat_template`
was the eighth (dormant, F152-11) until BL-157 AP-4-pre opened it together
with its emitter and digest; it is admitted only through the
`chat_template` rule above.

It was 13 until migration 012. The five retired UI columns were closed with
the reason "retired legacy UI column"; dropping them removed the columns and
the rulings together, because a ruling about a column that does not exist is
not a stricter rule, it is a stale one. An intake naming one of the five now
refuses as `UNKNOWN_KEY` rather than `NOT_WRITABLE` — a different and more
accurate answer, and either way nothing is written.

A test asserts every `_INSTANCE_COLUMNS` entry is classified, and another that
every emitter-required field — nested paths included — is intake-writable and
has a `FIELD_UNITS` entry. A future required field with no writer fails the
suite rather than surfacing as a row nothing can provision.

### Auto-backup

Before each destructive operation (import, delete, baseline restore) `tooling._auto_export` writes a timestamped JSON snapshot of all `runtime_instances`. INSERT and UPDATE are non-destructive and write no snapshot.

| Property | Rule |
|---|---|
| Location | `store.db_path.parent / "backups"`, derived **per call** from the store in use — a `RegistryStore` on a non-default `db_path` backs itself up beside *that* database, not beside the default one. For the default store that is `state_root.registry_backups_dir()` (BL-050 AP-3: the default `db_path` now resolves from `paths.data_dir`, so this per-call derivation follows it there without changing). |
| Name | `registry_<YYYYmmdd>_<HHMMSS>_<operation>.json`, UTC |
| Retention | The newest `tooling.BACKUP_KEEP_LAST` = **20** survive, ordered by the timestamp in the name with mtime breaking ties. Rotation runs after a successful write and can never remove the snapshot just written. Files not matching the name pattern are never removed. |
| Failure | A failed *write* returns `None`; `cli.cmd_import_baseline` treats that as fail-closed and refuses to clear the registry. A failed *rotation* is logged and swallowed — housekeeping must not turn a successful backup into a refused restore. |

---

## Fresh-host provisioning

The sequence that takes a machine with a checkout and no live state to a host
that can generate a release and converge it onto a device. Every step below was
replayed against a scratch state root (BL-050 AP-5 WO-5-B1); the outputs quoted
are that replay's, not a reconstruction.

Prerequisite: a materialized and activated release (`tools/release/README.md`)
and the production operator shell of the Runbook (*Golden Path: Production
operator shell* — release interpreter, `PYTHONPATH`/`GEPETTO_ROOT` on
`D:\Gepetto_Prod\current`, `GEPETTO_INSTANCE_DIR=D:\Gepetto_Prod\instance`). The
BL-050 replay ran the same commands from a dev checkout against a scratch state
root; from a checkout every reconcile refuses (`NOT_PRODUCTION_ROOT`) before it
reads a binding, and nothing overrides that (`--allow-dev-root` is accepted and has **no effect** (BL-168 D1)).

**1 — Name the state root.** `paths.data_dir` in the instance's
`runtime.local.json` (`D:\Gepetto_Prod\instance\`), an **absolute path outside
the release root**. Verify before going on:

```
resolve_state_root()   -> D:\Gepetto_State
is_production_root()   -> True   (from the sealed, non-rehearsal release `current` names only)
```

Contract and the full truth table: `Gepetto/config/FACT_SHEET.md` § *State root*.
A productive state root also carries the marker `gepetto-productive-state-root.json`
(`persistence.state_root.productive_marker`; operator-created, never by code — provisioning in
`Core/Runbook.md`). It classifies the root as productive (BL-168 Y1) so that no code other than the
active CURRENT can open its stores; it grants no authority by itself.

**2 — Classify.** `python -m Gepetto.persistence status` names the gap and its
own recovery command; there is no auto-create and no auto-migrate at boot.

```
registry | db_missing | current=- | expected=10
  failure_class: missing_empty | boot: yes
  recovery: python -m Gepetto.persistence migrate up --db registry
```

**3 — Create the schema.** `python -m Gepetto.persistence migrate up --db registry`
→ `registry: applied 001, 002, ... 010`. The store creates the parent directory;
the state root does not have to exist beforehand.

**4 — Stamp identity.** `python -m Gepetto.persistence stamp --db registry`.
Without it the next step refuses:

```
Refusing import: No identity stamp (...\registry.db). Expected role='registry' owner='EC'.
```

Pass `--db registry`. The bare form stamps **every** managed DB (governance,
access, assessment) — idempotent for an identical identity, but it is not this host's
registry provisioning talking.

**5 — Restore the curated baseline.**
`python -m Gepetto.EC.registry.cli import-baseline --no-reconcile` → *Baseline
restored: 6 instances*, with a pre-restore auto-backup written beside the new
database. `--no-reconcile` because there is no binding yet and nothing to
converge onto.

**6 — Provision the per-host operator fields.** ⚠ **This is the step a fresh
host cannot skip.** `container_name` and `port` are not `seedable-public`, so no
restore supplies them, and the release generator refuses a row without either:

```
python -m Gepetto.EC.registry.cli update-instance <profile_id> \
    --container-name <name> --port <port> --no-reconcile
```

`--no-reconcile` on each write, then converge once at the end. Running
`reconcile --all` before this step reports **`PROVISIONING_REQUIRED`**, not a
hard refusal: `PROVISIONABLE_FIELDS` is `{port, kv_cache_budget_default,
container_name}` (`profiles/contracts.py:249-253`). `container_name` was added
to that set precisely because the earlier two-field version did nothing on the
one state a fresh host is guaranteed to be in — classification is
all-or-nothing per client, and `container_name` is NULL alongside `port` after
every restore, so the set that existed to keep first boot alive was never
reached. Of the three, only `port` and `container_name` are actually NULL after
a restore; `kv_cache_budget_default` *is* seedable-public, comes back
populated, and needs setting only where the ruled ceiling differs from the
seeded one.

**7 — Ingest the frozen launch manifest**, if this host owns one:
`python -m Gepetto.EC.registry.cli ingest-manifest <manifest.yaml> [--addendum <overlay.yaml>] --no-reconcile`.
This is what fills `cli_flags` (mounts, env, launch args); a baseline-only host
generates valid artefacts without it, but not the ones a real device was
observed running. The ingest deliberately does not refresh
`seeds/registry_baseline.json` — see *Pending architectural items*.

**8 — Place the deployment binding.** `deployment_targets.yaml` on the **state
root** (`deployment_binding_path()`), not beside the device-agent code — it is
operator state. Template:
`Gepetto/EC/device_agents/deploy/deployment_targets.yaml.template`.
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
python -m Gepetto.EC.registry.cli generate --client <client_id> --out <release_dir>
python -m Gepetto.EC.device_agents.deploy build --kind full `
    --profiles-dir <release_dir> --client-id <client_id> --target-type <type>
python -m Gepetto.EC.device_agents.deploy deploy --target <binding_name> --bundle <tar.gz>
```

`deploy bootstrap --target … --bundle …` replaces the last line for a device
that has never been provisioned (one-time, interactive: it writes
`identity.json` from the binding's identity inputs).

**10 — Prove convergence.** `python -m Gepetto.EC.profiles reconcile --all --json`
must answer `UNCHANGED` for the client with the same `profile_bundle_id` the
build carried. Anything else after a successful deploy is bundle-id drift, not a
provisioning step that was missed.

---

## Consumers

External imports of registry classes (all read-only or status-write):

| Consumer | Class | Use |
|----------|-------|-----|
| `EC/router/bootstrap.py` | `RegistryStore` | Boot-time reads |
| `EC/router/service.py` | `RegistryStore` | Per-request reads |
| `EC/router/api/clients.py` | `RegistryStore` | DTO composition |
| `EC/router/api/profiles.py` | `RegistryStore` | Read-only productive profile/status DTO composition |
| `EC/router/config/runtimes_loader.py` | `RegistryStore` | Runtime config materialisation |
| `M2/policy/governance_bundle.py` | `RuntimeInstance` | Read-only semantic capability and worker-governance projection |
| `EC/router/core/_reconciler.py` | `RuntimeLifecycleStore` | `mark_dead_runtime_off` — sole dead-runtime writer |
| `EC/router/core/runtime_manager.py` | `RuntimeLifecycleStore` | `mark_alive_runtime_running` — sole attach writer |

`RegistryTooling` is used by `cli.py` and by `manifest_ingest.py`, which the CLI drives. `EC/profiles` is the trigger seam's consumer: it never writes to the Registry, it is *called* by the post-commit hook the CLI composition wires in (BL-050 AP-3 WO-3-B2, live since AP-5). Direction stays one-way — `EC/registry` imports `EC/profiles`, never the reverse.

---

## Pending architectural items

| Item | What |
|------|------|
| `spec_generator.py` | CLOSED by BL-050 AP-2 WO-2-B3: the stubs are gone and generation lives in `generator/`. The module keeps `_derive_filename` / `_spec_to_yaml` (imported by the generator) and the reference-comparison helpers. |
| `fc_parser` backfill / wiring | CLOSED by BL-050 AP-2: column dropped in migration 010, superseded by `tool_parser` + `reasoning_parser`. |
| `RegistryTooling` adoption | `cli.py` and `manifest_ingest.py` (BL-050 AP-2 WO-2-B2) write through Tooling, and since AP-X the write-surface guard resolves the RECEIVER rather than the method name — so a facade call is no longer indistinguishable from a raw one and the two files are no longer allowlisted. Other write-needing consumers either don't exist yet or bypass validation. Worth a watch. |
| `max_seq_len` retained column | CLOSED by BL-050 AP-X: dropped in migration 011 once it had no semantic reader left. The downstream DTO field names (`ProfileConfig.max_seq_len`, `UnifiedProfileDTO.max_seq_len`) keep the name and are fed from `context_ui_max`. |
| The five retained legacy UI columns | CLOSED by BL-152 AP-6: `max_context_ui_value`, `max_context_ui_min`, `kv_cache_budget_ui_value`, `kv_cache_budget_ui_min`, `kv_cache_dtype_ui_value` dropped in migration 012. The census found four of them constant across all six productive rows (4096 / 2048 / 0.1 / `auto`) — retired slider positions distinguishing no profile from another; the fifth carried 0.15–0.85 and was dropped without export by PL disposition, the launch path reading `kv_cache_budget_default`. No `profile_revision` moves and the generated client bundle is byte-identical across the drop, so no device is owed a redeploy. |
| `capabilities` column | CLOSED by BL-157 AP-5 (F157-05): dropped in migration 013 after F152-15 left it without a reader. Models, store, Tooling backup DTO, intake, classification manifest and seed no longer carry it; a pre-013 JSON export is refused by name (`cli._RETIRED_COLUMNS`). No `profile_revision` moves and the generated client bundle for the 7 productive profiles is byte-identical across the drop (proved on a copy, 2026-10-06). |
| `chat_template` | OPENED by BL-157 AP-4-pre (F152-11, first qualified consumer: Llama-4-Scout NVIDIA NVFP4, in-image `tool_chat_template_llama4_pythonic.jinja`). Intake, vLLM emitter and revision digest (optional field) opened together; only an in-image path of a digest-pinned image. Host/mounted templates remain refused (BL-167). |
| Seed baseline vs ingested state | The manifest ingest deliberately does NOT refresh `seeds/registry_baseline.json` — a curated write never auto-refreshes the git baseline (pinned by the write-surface guard). After an ingest the seed is behind the DB until an operator runs `python -m Gepetto.persistence export-baseline --db registry`. |
| `port` is not in the baseline | `port`/`endpoint`/`health_url` are not classified `seedable-public`, so they are absent from `seeds/registry_baseline.json` and an `import-baseline` neither carries nor restores them. Since M7 the ingest does not write them either: they are purely operator-local state, set once per host through `update-instance`. Moving `port` from per-row to client/binding level stays an AP-X-4 candidate. |

---

## Migrations

Test-prep helper: `test_support.apply_registry_migrations(db_path)` runs all migrations idempotently via `MigrationRunner`. Migrations live in `Gepetto/EC/registry/migrations/` as numbered SQL files. Head is **013** (BL-157 AP-5, drops `capabilities`); a live registry at 13 has 54 columns on `runtime_instances`. Code at 13 on a DB at 12: `persistence status`/`preflight` classify `needs_migration` → `schema_drift`, preflight exits 1 with `migrate up --db registry` and changes nothing, so the launcher refuses to start services. The services themselves do not check the version (a service started outside the launcher would run: v13 code neither selects nor writes the column, and the v12 column has a default). Code at 12 on a DB at 13 is `code_too_old` (also refused by preflight); started directly it fails on its first `SELECT … capabilities`.

Productive application is an OPERATOR step, never an executor one, in the production
operator shell (`Core/Runbook.md`) — from any other code the persistence CLI refuses every
command on the marked state root, `--dry-run` included (`NOT_PRODUCTION_ROOT`, exit 1, BL-168
WO-2b2-A):

```powershell
& $GP -m Gepetto.persistence migrate up --db registry --dry-run
& $GP -m Gepetto.persistence migrate up --db registry
```

In a dev lane the same two lines run on the lane interpreter (`.\.venv\Scripts\python.exe`)
against the lane's dev store.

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
v12 DB).

---

## Tests

Test path: `Gepetto/EC/registry/tests/`. Run from `D:\Gepetto_Os`:

```powershell
.\.venv\Scripts\python.exe -m pytest Gepetto/EC/registry -v --basetemp=D:\Temp\pytest-manual
```
Basetemp authority is master.md §3 (lane-private names); the value above is the lane-1 example.
