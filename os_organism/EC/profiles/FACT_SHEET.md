# EC Profiles — Fact Sheet

**Component:** `os_organism.EC.profiles` (`os_organism/EC/profiles/`)
**Purpose:** The profile-reconcile seam: converges the Registry's desired profile releases onto the devices that serve them, one complete immutable release per client, and aggregates the per-client outcomes into one run verdict and exit class.
**Fact Sheet Version:** v2.0.0
**Describes Code Version:** Lane 1 `ff7274f31d65095996ee3903ec31f2b5e6530b19`
**Last Updated:** 2026-12-14
**Maintainer:** PM2 (BL-205 review stream)
**Status:** Production-Ready

---

## Interface

| File | Content |
|---|---|
| `contracts.py` | the seam's vocabulary; dependency-free (no Registry, no `persistence`, no I/O) |
| `reconcile.py` | `reconcile_all`, `reconcile_client`, `aggregate`, `classify_refusals`, `production_refusal`, `make_reconcile_hook`, `load_bindings_or_empty`, `reconcile_client_bundle` |
| `__main__.py` | operator CLI; `exit_code_for` |
| `__init__.py` | re-exports `reconcile_client_bundle`, `BundleRefusal`, `ClientBundleOutcome` |

### Operator / boot campaign CLI

```powershell
python -m os_organism.EC.profiles [--db <path>] reconcile --all [--json]
python -m os_organism.EC.profiles [--db <path>] reconcile --client <client_id> [--json]
```

- On a productive host run it from the production operator shell (`& $GP -m os_organism.EC.profiles …`, `tools/release/README.md` "Golden Path entries"); anywhere else the run reports `NOT_PRODUCTION_ROOT` with no clients named (exit 2; *Production gate*).
- `--db` (default: the state root's Registry) is top-level and precedes `reconcile`. `--all` and `--client` are mutually exclusive, one is required. `--allow-dev-root` is accepted with **no effect**. No subcommand → help, exit 3.
- Malformed binding file → `binding error: …` on stderr, exit 3; a missing file deploys to nothing (every client `UNBOUND`).
- Registry open refusal (`store.OPEN_REFUSALS`: `REGISTRY_MISSING`, `NOT_PRODUCTION_ROOT`, a store-generation code) → `reconcile | REFUSED | <code> | <path> <detail>` on stderr, exit 3, nothing reconciled; any other open fault is not reclassified.
- `--json` document: `status`, `message`, `exit_code`, `clients[]` (`client_id`, `status`, `profile_bundle_id`, `profile_ids`, `refusals`, `phase`, `detail`).

**Exit-class contract with the boot campaign** (`EC/bootstrap/campaign.py` `default_profile_reconcile`, which runs `reconcile --all --json` as a subprocess after the mutating DB preflight and before ENV export and any spawn): **exit 2 must not stop a MainHost** (warning, startup continues); **exit 3 must stop it**, and so does any other non-zero code or a timeout. The `--json` document must stay parseable. Campaign side: `os_organism/EC/bootstrap/FACT_SHEET.md`, §4 "The profile reconcile".

### Service entry — `reconcile_client_bundle`

```python
from os_organism.EC.profiles import reconcile_client_bundle, BundleRefusal
outcome = reconcile_client_bundle(db_path=<path>, client_id="internal_2", deploy=<port or None>)
```

Used by the Router's profile route (`EC/router/api/profiles.py`). Order: `production_refusal()` → `load_bindings_or_empty()` → its **own** `RegistryStore(db_path)` (closed by `with`) → `reconcile_all(clients={client_id}, …)`. Returns a frozen `ClientBundleOutcome` with exactly one of `sync` (the reconciler's verdict) or `refusal`.

| Property | Rule |
|---|---|
| input | db **path**, not a store (a `sqlite3` connection is bound to its creating thread) |
| threading | blocking; the caller owns threading |
| `BindingError` | `BundleRefusal.BINDING_FILE_UNREADABLE` + `detail` |
| `deploy=None` | the real `device_agents.deploy.ops.deploy_profiles` (ssh); every test replaces it |
| scope | the client's complete bundle; there is no single-profile reconcile |

### Post-commit hook — `make_reconcile_hook`

`make_reconcile_hook(*, store, bindings_loader, budget=None, deploy=None, is_production=None, is_authoritative=None)` returns the `ReconcileHook` that `registry/cli.py` wires into `RegistryTooling` (only for the authoritative Registry).

- Reconciles `old_clients ∪ new_clients` of the `ProfileChange` (a client move owes both sides).
- Converts **every** exception into `REGISTRY_COMMITTED_PROFILE_SYNC_FAILED` (every target `FAILED`): the write is committed and must never look failed.
- `bindings_loader` is a callable (`load_bindings_or_empty`), so a long-running writer sees a binding file edited since startup.

### Library — `reconcile_all`

```
reconcile_all(*, store, bindings, budget=None, clients=None, deploy=None,
              is_production=None, is_authoritative=None)
    universe = (bindings ∪ EC clients) [∩ clients]
    authority? no → every client NOT_STATE_ROOT_REGISTRY   nothing generated, no remote call
    per client, sorted → reconcile_client(client_id, *, store, bindings, budget, deploy, is_production)

reconcile_client:
    generate → refusals? → REFUSED | PROVISIONING_REQUIRED | PROFILE_COMPLETION_REQUIRED   no remote call
             → binding?  → UNBOUND (with profile_bundle_id)                              no remote call
             → root?     → NOT_PRODUCTION_ROOT (production_refusal)                      no remote call
             → deploy_profiles(binding, release_dir, budget=…) → the port's class, verbatim
```

The release lives in a temporary directory only for the deploy call. Generation comes first, so an `UNBOUND` client still reports the `profile_bundle_id` a device would receive, and a refusal shows on a dev lane exactly as in production. `is_authoritative` and `is_production` are injectable test seams defaulting to the shared rules; `is_production` replaces gate question 1 only.

---

## Gates

### Registry authority gate (once per run)

`reconcile_all` asks `registry.store.is_state_root_registry(store.db_path)` after reading the universe and **before** generating anything; rule and fail-closed semantics: `os_organism/EC/registry/FACT_SHEET.md`, "Reconcile authority — only the state root's Registry". `False` → `NOT_STATE_ROOT_REGISTRY` for every client of the universe, a message stating the refusal even for an empty universe, aggregate `DEGRADED`. Every entry reaches it. Order per entry: the operator CLI (boot campaign, `--db`) and `reconcile_client_bundle` ask the production gate first (*Production gate*); a Registry write decides authority first, at hook composition (`registry/cli.py` `_reconcile_hook_for`: a non-authoritative DB gets the skipping hook, `NOT_STATE_ROOT_REGISTRY`, no production check), then the real hook asks the production gate and `reconcile_all` asks authority again; a direct `reconcile_all` caller meets authority first.

### Production gate

`production_refusal(is_production=None)` asks the same two questions as the deploy gate (`binding.production_refusal`; `EC/device_agents/FACT_SHEET.md`, *Deploy channel (production operator shell)*): `persistence.state_root.is_production_root()` (refusal text `NOT_PRODUCTION_DETAIL`), then `state_root.productive_root_problem()` (`UNMARKED_PRODUCTION_ROOT: <problem>; refusing to mutate a device -- nothing overrides this`). No git subprocess, environment variable, override or dry run. The status is always `NOT_PRODUCTION_ROOT` (closed vocabulary); the detail names the refusing rule.

| Entry | When asked | Answer on refusal |
|---|---|---|
| operator CLI `cmd_reconcile` | first: before the binding file, the store open and the authority gate | `not_production_sync()`: aggregate `DEGRADED`, exit 2, **no clients named**; the refusal is the message (`--json` too) |
| `reconcile_client_bundle` | first: before the binding file and the store open | the named client's leg `NOT_PRODUCTION_ROOT` |
| write hook (`make_reconcile_hook`) | after the no-client check (a change touching no client returns `UNCHANGED`), before `bindings_loader` and `reconcile_all` | every target `NOT_PRODUCTION_ROOT` |
| `reconcile_client` (internal per-client backstop, reached by a direct `reconcile_all` caller) | after universe read, authority gate, generation (refusal classification) and binding lookup; before `deploy_profiles` | that client's leg `NOT_PRODUCTION_ROOT` with its `profile_bundle_id`; refused and `UNBOUND` clients keep those statuses |

`NOT_PRODUCTION_ROOT` **degrades** (exit 2): nothing was deployed, and a lane or rehearsal boot reports a reconcile warning and starts. Exit 3 stays for `REFUSED` and binding errors.

---

## Refusal classification (`classify_refusals`)

1. **Codes decide degrade or refuse.** Every refusal an absence (`REQUIRED_FIELD_NULL` or `SCRIPT_NAME_NULL`, each naming at least one field) → the client degrades (exit 2). Any other code (`UNSUPPORTED_RUNTIME`, `EMITTER_REFUSED`, `SCRIPT_NAME_MISMATCH`, a collision, …) → `REFUSED` (exit 3), also when mixed with absences.
2. **Fields decide the advice.** All missing fields in `PROVISIONABLE_FIELDS` = `{port, kv_cache_budget_default, container_name, start_script, stop_script}` → `PROVISIONING_REQUIRED` (provision the host: `EC/registry/FACT_SHEET.md`, *Fresh-host provisioning*, step 6); otherwise `PROFILE_COMPLETION_REQUIRED` (finish the row, e.g. a staged `add-instance`). No remote call either way; redeploy stays blocked until resolved.

Classification is all-or-nothing **per client**: a partly provisioned client deploys nothing. For a script column the report carries the exact name to write, from the refusal's `expected`:

```
  internal_2  PROVISIONING_REQUIRED   6 profile(s)  -
                refused: vllm-gptoss120b: container_name, port
                refused: trt-qwen30b-moe-fp4: container_name, port, start_script (expected '<container>_start.sh')
```

---

## State and outcomes

Stateless: reads the Registry (never writes it) and the binding file (`device_agents.deploy.binding.list_bindings()`); the release exists only in a temporary directory during the deploy call.

| Universe case | Outcome |
|---|---|
| binding, no EC rows | an **empty release**, deployed (how a decommissioned client's last profile leaves the device) |
| EC rows, no binding | `UNBOUND`; not an error, no remote call |
| MK only | not a case; the reconciler never asks MK |
| `runtime = ollama` | excluded |

**Sequential**, clients sorted, a finite `budget` per client; a timed-out client is classified and the run continues. **Idempotent**: the deploy port answers `UNCHANGED` when the device already holds the `profile_bundle_id`; two runs on an unchanged world report only `UNCHANGED` and `UNBOUND`.

### Two vocabularies

| | Type | Members |
|---|---|---|
| leg | `ClientSyncStatus` | the nine `deploy.ops` classes **verbatim** (`ACTIVATED`, `UNCHANGED`, `UNREACHABLE`, `DEPLOYMENT_BUSY`, `DEPLOY_IN_PROGRESS`, `ACTIVATION_REFUSED`, `INVALID_RELEASE_ROLLED_BACK`, `ROLLBACK_FAILED`, `ACTIVATION_UNVERIFIED`); no remote call: `UNBOUND`, `REFUSED`, `PROVISIONING_REQUIRED`, `PROFILE_COMPLETION_REQUIRED`, `NOT_PRODUCTION_ROOT`, `NOT_STATE_ROOT_REGISTRY`; and `FAILED` |
| aggregate | `ProfileSyncStatus` | `SYNCED`, `UNCHANGED`, `ACTIVATION_UNVERIFIED`, `DEGRADED`, `FAILED`, `REGISTRY_COMMITTED_PROFILE_SYNC_FAILED` |

`DEGRADED` is a run fact, never a leg. `tests/test_contracts.py` pins every `deploy.ops` class against a `ClientSyncStatus` member.

### Aggregation (`reconcile.aggregate`, worst first) and exit

| Any leg in | Aggregate | Exit | Operator |
|---|---|---|---|
| `REFUSED`, `ACTIVATION_REFUSED`, `INVALID_RELEASE_ROLLED_BACK`, `ROLLBACK_FAILED`, `FAILED` | `FAILED` | **3** | act now; retrying changes nothing |
| `UNREACHABLE`, `ACTIVATION_UNVERIFIED`, `DEPLOYMENT_BUSY`, `DEPLOY_IN_PROGRESS`, `PROVISIONING_REQUIRED`, `PROFILE_COMPLETION_REQUIRED`, `NOT_PRODUCTION_ROOT`, `NOT_STATE_ROOT_REGISTRY` | `DEGRADED` | **2** | For ACTIVATION_UNVERIFIED keep access closed, reconcile pending work and verify the live pair before any further decision. Ordinary unavailability still permits degraded startup. |
| any `ACTIVATED` | `SYNCED` | 0 | — |
| only `UNCHANGED` / `UNBOUND` / none | `UNCHANGED` | 0 | — |

A precondition failure outranks a degradation. `__main__.exit_code_for` also maps `REGISTRY_COMMITTED_PROFILE_SYNC_FAILED` → 3, `ACTIVATION_UNVERIFIED` → 2, anything unknown → 3.

---

## Dependencies

**Requires:** `registry.generator` (`generate_client_release`), `registry.store` (`RegistryStore`, `is_state_root_registry`), `persistence.state_root` (production gate), `device_agents.deploy` (`ops.deploy_profiles`, `binding.list_bindings`); all imported inside the call, so importing the package resolves no config.
**Used By:** `EC/registry` (`tooling.py`, `cli.py`; module-scope import; `contracts.py` imports nothing back) · `EC/bootstrap/campaign.py` (subprocess) · `EC/router/api/profiles.py`. `persistence` knows nothing of this package.
**Catalog:** Family `ec_profiles.desired_release_convergence` (owner `EC.Profiles`); members and WIRING Families are declared in DevInfra `os_devinfra/quality/catalog_capabilities.py` and `catalog_slots.py`.

---

## Composed reconciliation

The hook, startup and explicit reconciliation use `_reconcile_approved` for a mixed generation. EC reloads the binding and compares it with the approved target. The handoff pins the proposal across the synchronous hook. Other callers take Device single-flight independently. Generate the entire client from current rows and retained manifests, verify the Device approval and only sync from the recorded predecessor. Missing evidence or a different binding fails closed. The ordinary profiles deploy port remains the path for plain generations.

An equal, approved and synced composed generation still requires the matching Host receipt. Recover missing evidence through the original confirmed handoff. Reconciliation alone never writes a receipt, invents a historical write or grants approval.

## Gotchas

- **`--no-reconcile` on Registry writes:** the write still commits and no hook runs; converge later with `reconcile --all`.
- **Not here:** device or transport code (`deploy.ops`), generation (`registry.generator`), campaign code (`EC/bootstrap/campaign.py`), scheduling (sequential while the scope is one Agent).

---

## Test/Smoke

```powershell
.\.venv\Scripts\python.exe -m pytest os_organism/EC/profiles -v --basetemp=<scratch-dir>
```

From the lane root. Deploy port and root/authority predicates are injected; a remote mutation from a dev lane is disproved by counting calls a fake never received. Generator and `RegistryStore` are real, so `profile_bundle_id` stability across two runs is a real property. `tier_b` tests run only at T3.
