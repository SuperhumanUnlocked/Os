# EC Profiles — Fact Sheet

**Component:** `os_organism.EC.profiles`
**Path:** `os_organism/EC/profiles/`

---

## What it is

The **profile-reconcile seam**: converges the Registry's desired profile releases onto the devices
that serve them.

| File | What |
|---|---|
| `contracts.py` | the seam's vocabulary; dependency-free (no Registry, no `persistence`, no I/O) |
| `reconcile.py` | the reconciler (`reconcile_all`, `reconcile_client`), `production_refusal`, `make_reconcile_hook`, `load_bindings_or_empty`, the service entry `reconcile_client_bundle` |
| `__main__.py` | `python -m os_organism.EC.profiles [--db <path>] reconcile --all\|--client <id> [--json]` |
| `__init__.py` | re-exports `reconcile_client_bundle`, `BundleRefusal`, `ClientBundleOutcome` |

Direction: `EC/registry` (`tooling.py`, `cli.py`) imports this package at module scope; `contracts.py`
imports nothing back. The reconciler reaches `registry.generator`, `registry.store`,
`persistence.state_root` and `device_agents.deploy` only through imports inside the call, so
importing the package resolves no config. `persistence` knows nothing of this package.

---

## The convergence rule

For one client: read its rows, generate the **complete** desired artefact set, hand it to the deploy
port. One complete immutable release closes ADD, UPDATE, DELETE, client-move and orphan cases: a
profile deleted from the Registry leaves the device because it is not generated into the next release.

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

The release lives in a temporary directory only for the deploy call. Generation comes first, so an
UNBOUND client still reports what a device *would* receive, and a refusal is found on a dev lane
exactly as in production.

### The authority gate (once per run)

`reconcile_all` asks `registry.store.is_state_root_registry(store.db_path)` after reading the universe
and **before** generating anything: are these rows the Registry of the ACTIVE state root? `False`
(fail-closed; see `os_organism/EC/registry/FACT_SHEET.md`, "Reconcile authority — only the state
root's Registry") → `NOT_STATE_ROOT_REGISTRY` for every client in the universe, a message that states
the refusal even for an empty universe, aggregate `DEGRADED`. Every entry passes through it: the
write hook, the boot campaign's `reconcile --all`, the operator's `--db`, `reconcile_client_bundle`.
The Registry write composition (`registry/cli.py` `_reconcile_hook_for`) applies the same predicate
when wiring the hook. `is_authoritative` (and `is_production`) are injectable test seams that default
to the shared rules.

### Fail-closed production gate

`production_refusal(is_production=None)` returns `None` only when both hold, asked in this order:
1. `persistence.state_root.is_production_root()`: this code is the active production release (a
   valid non-rehearsal `release.json` beside the code, no `.git` at or above it, the release `current`
   names, the state root outside it). Refusal text `NOT_PRODUCTION_DETAIL`. No git subprocess, no
   environment variable, no override: `--allow-dev-root` has **no effect** and there is no dry run.
2. `state_root.productive_root_problem()` is `None`: the configured state root exists and carries a
   valid marker of its own. Otherwise (or if the check raises): `UNMARKED_PRODUCTION_ROOT: <problem>;
   refusing to mutate a device -- nothing overrides this`.

The deploy gate (`EC/device_agents/deploy/binding.production_refusal`) asks the same two questions.
The leg status is always `NOT_PRODUCTION_ROOT` (closed vocabulary); the detail carries which rule
refused. The `is_production` seam replaces question 1 only.

Asked first, before any binding read, store open or Agent call:

| Entry | Answer on refusal |
|---|---|
| operator CLI `cmd_reconcile` | exit 2 (`DEGRADED`); no clients named; the refusal is the message (`--json` too) |
| `reconcile_client_bundle` | the client's leg `NOT_PRODUCTION_ROOT` |
| write hook (`make_reconcile_hook`) | every target `NOT_PRODUCTION_ROOT`, binding loader not called; a change touching no client returns `UNCHANGED` before the check |
| `reconcile_client` (per leg) | backstop for a direct `reconcile_all` caller |

`NOT_PRODUCTION_ROOT` **degrades** (exit 2): the guard held, nothing was deployed, and running from a
checkout is the normal state of every dev host, so a lane or rehearsal boot reports a reconcile
warning and starts. Exit 3 stays for `REFUSED` and binding errors.

### Refusal classification (`classify_refusals`)

Two questions, in this order:
1. **Codes decide degrade or refuse.** If every refusal is an absence (`REQUIRED_FIELD_NULL` or
   `SCRIPT_NAME_NULL`, each naming at least one field), the client degrades (exit 2). Any other code
   (`UNSUPPORTED_RUNTIME`, `EMITTER_REFUSED`, `SCRIPT_NAME_MISMATCH`, a collision, …) is a defect →
   `REFUSED` (exit 3), also when mixed with absences.
2. **Fields decide the advice.** All missing fields in `PROVISIONABLE_FIELDS` = `{port,
   kv_cache_budget_default, container_name, start_script, stop_script}` → `PROVISIONING_REQUIRED`
   (provision the host); otherwise → `PROFILE_COMPLETION_REQUIRED` (finish the row, e.g. a staged
   `add-instance`). Same exit, no remote call either way; redeploy stays blocked until resolved.

Classification is all-or-nothing **per client**: a client two thirds provisioned deploys nothing.
The five provisionable fields are per-host operator decisions; a MainHost restored from the seed
baseline has NULLs in all but `kv_cache_budget_default` (the other four are `seedable-local` in
`EC/registry/classification_manifest.yaml`), so a first boot degrades instead of failing. For a
script column the report line carries the exact name to write, taken from the refusal's `expected`
(the emitter's `lifecycle_scripts` is the only authority). Report shape:

```
  internal_2  PROVISIONING_REQUIRED   6 profile(s)  -
                refused: vllm-gptoss120b: container_name, port
                refused: trt-qwen30b-moe-fp4: container_name, port, start_script (expected '<container>_start.sh')
```

### Universe

| Case | Outcome |
|---|---|
| binding, no EC rows | an **empty release**, deployed — how a decommissioned client's last profile leaves the device |
| EC rows, no binding | `UNBOUND`; not an error, no remote call |
| MK only | not a case; the reconciler never asks MK |
| `runtime = ollama` | excluded (own daemon, no emitter fields) |

**Sequential**, clients in sorted order, a finite `budget` per client; a timed-out client is
classified and the run continues. **Idempotent**: each leg regenerates the complete set and the deploy
port answers `UNCHANGED` when the device already holds that `profile_bundle_id`; two runs on an
unchanged world report only `UNCHANGED` and `UNBOUND` (asserted by test).

---

## Two vocabularies

| | Type | Members |
|---|---|---|
| leg | `ClientSyncStatus` | the eight `deploy.ops` result classes **verbatim** (`ACTIVATED`, `UNCHANGED`, `UNREACHABLE`, `DEPLOYMENT_BUSY`, `DEPLOY_IN_PROGRESS`, `INVALID_RELEASE_ROLLED_BACK`, `ROLLBACK_FAILED`, `ACTIVATION_UNVERIFIED`); no remote call: `UNBOUND`, `REFUSED`, `PROVISIONING_REQUIRED`, `PROFILE_COMPLETION_REQUIRED`, `NOT_PRODUCTION_ROOT`, `NOT_STATE_ROOT_REGISTRY`; and `FAILED` |
| aggregate | `ProfileSyncStatus` | `SYNCED`, `UNCHANGED`, `ACTIVATION_UNVERIFIED`, `DEGRADED`, `FAILED`, `REGISTRY_COMMITTED_PROFILE_SYNC_FAILED` |

`DEGRADED` is a run fact, never a leg. `tests/test_contracts.py` pins every `deploy.ops` class
against a `ClientSyncStatus` member (an unknown class would be a `ValueError` mid-reconciliation).

### Aggregation (`reconcile.aggregate`, worst first) and CLI exit

| Any leg in | Aggregate | Exit | Operator |
|---|---|---|---|
| `REFUSED`, `INVALID_RELEASE_ROLLED_BACK`, `ROLLBACK_FAILED`, `FAILED` | `FAILED` | **3** | act now; retrying changes nothing |
| `UNREACHABLE`, `ACTIVATION_UNVERIFIED`, `DEPLOYMENT_BUSY`, `DEPLOY_IN_PROGRESS`, `PROVISIONING_REQUIRED`, `PROFILE_COMPLETION_REQUIRED`, `NOT_PRODUCTION_ROOT`, `NOT_STATE_ROOT_REGISTRY` | `DEGRADED` | **2** | retry when the device is back or free, the host is provisioned, the row is finished, from the active production release, or against the authoritative Registry |
| any `ACTIVATED` | `SYNCED` | 0 | — |
| only `UNCHANGED` / `UNBOUND` / none | `UNCHANGED` | 0 | — |

A precondition failure outranks a degradation. `__main__.exit_code_for` also maps
`REGISTRY_COMMITTED_PROFILE_SYNC_FAILED` → 3, `ACTIVATION_UNVERIFIED` → 2, anything unknown → 3.

---

## Entry points

### Operator / boot campaign

```powershell
python -m os_organism.EC.profiles [--db <path>] reconcile --all [--json]
python -m os_organism.EC.profiles [--db <path>] reconcile --client <client_id> [--json]
```

On a productive host run it from the production operator shell (`& $GP -m os_organism.EC.profiles …`,
`tools/release/README.md`, "Golden Path entries"); anywhere else it reports `NOT_PRODUCTION_ROOT`
(exit 2). `--db` (default: the state root's Registry) is top-level and precedes `reconcile`. `--all`
and `--client` are mutually exclusive and one is required. `--allow-dev-root` is accepted with **no
effect**. A malformed binding file → `binding error: …` on stderr, exit 3 (a missing file means
"deploys to nothing": every client `UNBOUND`). A Registry open refusal (`store.OPEN_REFUSALS`:
`REGISTRY_MISSING`, `NOT_PRODUCTION_ROOT`, a store-generation code) → `reconcile | REFUSED | <code> |
<path> <detail>` on stderr, exit 3, nothing reconciled; any other open fault is not reclassified.
No subcommand → help, exit 3.

**Exit-class contract with the boot campaign** (`EC/bootstrap/campaign.py`
`default_profile_reconcile`, which runs `reconcile --all --json` after the mutating DB preflight and
before ENV export and any spawn, as a subprocess so the campaign holds no Registry, binding or deploy
code): **exit 2 must not stop a MainHost** (warning, startup continues); **exit 3 must stop it**, and
so does any other non-zero code or a timeout. The `--json` document (`status`, `exit_code`, per-client
entries) must stay parseable. Campaign side: `os_organism/EC/bootstrap/FACT_SHEET.md`, §4 "The profile reconcile".

**Opt-out on writes.** Every Registry writer subcommand carries `--no-reconcile`; the write still
commits; converge later with `reconcile --all`.

### Service entry — `reconcile_client_bundle`

```python
from os_organism.EC.profiles import reconcile_client_bundle, BundleRefusal
outcome = reconcile_client_bundle(db_path=<path>, client_id="internal_2", deploy=<port or None>)
```

Used by the Router's profile route (`EC/router/api/profiles.py`). Order: `production_refusal()` →
`load_bindings_or_empty()` → opens its **own** `RegistryStore(db_path)` (closed by `with`) →
`reconcile_all(clients={client_id}, …)` (authority gate and per-device single-flight apply). Returns a
frozen `ClientBundleOutcome` with exactly one of `sync` (the reconciler's verdict, verbatim) or
`refusal`.

| Property | Why |
|---|---|
| db **path**, not a store | it runs off an event loop; a `sqlite3` connection is bound to its creating thread |
| blocking | the caller owns threading (`run_exclusive` / `to_thread` is the Router's business) |
| `BindingError` → `BundleRefusal.BINDING_FILE_UNREADABLE` + `detail` | a classified answer, not a traceback |
| `deploy=None` | the real `device_agents.deploy.ops.deploy_profiles` (ssh); every test replaces it |
| scope = the client | one complete immutable bundle; there is no single-profile reconcile |

### Post-commit hook — `make_reconcile_hook`

`make_reconcile_hook(*, store, bindings_loader, budget=None, deploy=None, is_production=None,
is_authoritative=None)` returns the `ReconcileHook` `registry/cli.py` wires into `RegistryTooling`
(only for the authoritative Registry). It reconciles `old_clients ∪ new_clients` of the
`ProfileChange` (a client move owes both sides) and converts **every** exception into
`REGISTRY_COMMITTED_PROFILE_SYNC_FAILED` (every target `FAILED`): the write is committed and must never
look failed. `bindings_loader` is a callable (`load_bindings_or_empty`) so a long-running writer sees a
binding file edited since startup.

---

## Catalog registration

Family `ec_profiles.desired_release_convergence`, owner `EC.Profiles`, prefix
`os_organism/EC/profiles/**`, ORACLE = this package's tests (`pytest:os_organism/EC/profiles`). Its
WIRING members, and the Families this package's tests serve as WIRING members of
(`ec_registry.instance_lifecycle_authority`, `ec_device_agents.target_launch_contract`,
`persistence.managed_database_lifecycle`), are declared in DevInfra
(`<gepetto.devinfraRoot>/os_devinfra/quality/catalog_capabilities.py` and `catalog_slots.py`), the
canonical source.

---

## Not here

- No device or transport code: every remote leg is `deploy.ops`.
- No generator: artefacts come from `registry.generator`.
- No campaign code: the startup step lives in `EC/bootstrap/campaign.py` and calls this package as a
  subprocess.
- No scheduler: sequential while the scope is one Agent.

---

## Tests

From the lane root:

```powershell
.\.venv\Scripts\python.exe -m pytest os_organism/EC/profiles -v --basetemp=<scratch-dir>
```

The deploy port and the root/authority predicates are injected, so every branch is reachable
in-process; a remote mutation from a dev lane is disproved by counting calls a fake never received.
The generator and `RegistryStore` are real, so `profile_bundle_id` stability across two runs (the
second run `UNCHANGED`) is a real property. `tier_b` tests run only at T3.
