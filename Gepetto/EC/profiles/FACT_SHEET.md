# EC Profiles — Fact Sheet

**Component:** `Gepetto.EC.Profiles`
**Path:** `Gepetto/EC/profiles/`
**Describes Code Version:** `9dbfc405` · **Last Updated:** 2026-10-17

---

## What it is

The **profile-reconcile seam**: the package that converges the Registry's
desired profile releases onto the devices that serve them. Four files.

| File | What |
|------|------|
| `contracts.py` | The vocabulary the seam speaks. Dependency-free by design: no Registry import, no `persistence` import, no I/O |
| `reconcile.py` | The one reconciler, the `make_reconcile_hook` factory and the service entry `reconcile_client_bundle` |
| `__main__.py` | `python -m Gepetto.EC.profiles [--db <path>] reconcile --all\|--client <id>` |
| `tests/` | The ORACLE of the `ec_profiles.desired_release_convergence` Family |

The Registry is the authority for what a profile *is* and must be able to
announce a committed change without knowing who converges it, so the
announcement vocabulary lives here: `EC/registry` (`tooling.py`, `cli.py`)
imports `EC/profiles` at module scope, and `contracts.py` imports nothing back.
The reconciler itself reaches into the Registry (`registry.generator`,
`registry.store`) and into `persistence.state_root` only through imports
inside the call, so importing this package resolves no config. `persistence`
knows nothing of this package: the hook factory lives here, never there.

---

## The convergence rule

For one client: read its productive rows, generate the **complete** desired
artefact set, hand it to the deploy port. Not a diff, not an incremental patch
— one complete immutable release is what closes ADD, UPDATE, DELETE,
client-move and orphan cases with one mechanism. A profile deleted from the
Registry disappears from the next release because it was never generated into
it, not because anything computed a deletion.

```
reconcile_all(*, store, bindings, budget=None, clients=None, deploy=None,
              is_production=None, is_authoritative=None)

    universe (bindings ∪ EC clients, ∩ clients)
    authority? → NOT_STATE_ROOT_REGISTRY   nothing generated, no remote call
               → per client, sorted:

reconcile_client(client_id, *, store, bindings, budget, deploy=None, is_production=None)

    generate → refusals?  → REFUSED                     no remote call
                          | PROVISIONING_REQUIRED       no remote call
                          | PROFILE_COMPLETION_REQUIRED no remote call
             → binding?   → UNBOUND                no remote call
             → root?      → NOT_PRODUCTION_ROOT    no remote call
             → deploy_profiles(...)                the port's class, verbatim
                                                   incl. DEPLOY_IN_PROGRESS
```

The entries (operator CLI, service entry, write hook) ask the production
predicate **before** they reach `reconcile_all` — see "Fail-closed on the
release root" below. The `root?` step inside `reconcile_client` is the
backstop for a caller that enters `reconcile_all` directly.

### The authority gate — asked once per run, before any release is generated

`reconcile_all` asks `registry.store.is_state_root_registry(store.db_path)`
**before the loop and before any release is generated**: are these rows the
Registry of the ACTIVE state root? A reconciliation publishes what a database
says onto a real device, so the database it read has to be the one this host is
run from. The universe is read from the store first, so the refusal can name
every client. A `False` answer yields `NOT_STATE_ROOT_REGISTRY` for every client
in the universe — nothing generated, nothing transferred, no device addressed —
and the run message states the refusal even when the universe is empty.

The question belongs to the RUN, not to a client leg: it has the same answer
for every client, and `reconcile_client` cannot be reached with a different
one. Asking it in `reconcile_all` binds **every** entry to one rule — the
Registry write hook (through `make_reconcile_hook`), the boot campaign's
out-of-process `reconcile --all`, the operator's `--db`, and
`reconcile_client_bundle`. The Registry write composition (`registry/cli.py`
`_reconcile_hook_for`) applies the same predicate when it wires the hook: a
non-authoritative database gets a hook that reports `NOT_STATE_ROOT_REGISTRY`
for every touched client without calling `make_reconcile_hook` at all. The
reason is a typed `ClientSyncStatus` member, not a token prefixed onto a
message.

`is_authoritative` is injectable on `reconcile_all` and `make_reconcile_hook`
for the same reason `is_production` is on `reconcile_client` — so a test can
drive both branches — and defaults to the shared rule, never to a second copy
of it.

### The two expected slices of `REFUSED`

`classify_refusals` asks **two independent questions, in this order**:

1. **The CODES decide degrade-or-refuse.** If every refusal carries an
   *absence* code — `REQUIRED_FIELD_NULL` or `SCRIPT_NAME_NULL`, each naming
   at least one field — then nothing is WRONG, only missing, and the release
   degrades (exit 2). Any other code is a *defect* — an unsupported runtime, a
   name collision, a script column filled with a name that will not exist —
   and the client is `REFUSED` (exit 3), **also when mixed** with absences:
   one defect is enough, because that release will not improve on its own.
2. **The FIELDS decide only which advice.** Every missing field in
   `PROVISIONABLE_FIELDS` = `{port, kv_cache_budget_default, container_name,
   start_script, stop_script}` → `PROVISIONING_REQUIRED` ("go provision the
   host"). Otherwise → `PROFILE_COMPLETION_REQUIRED` ("go finish the row").
   Same exit code, same absence of a remote call; different machine.

`PROFILE_COMPLETION_REQUIRED` degrades because the guard held: a row staged by
`add-instance` and not yet completed is the normal intermediate state of the
two-step write path. Nothing is generated, nothing is deployed, and no device
can diverge while it stands — which is also why **redeploy stays blocked**
until the row is finished. As a precondition failure, one such row would make
the next `gepetto start` exit 3 and spawn nothing.

All five provisionable fields are per-**host** operator decisions, not facts
about a model: the port is deployment convention that no manifest owns, the KV
budget default is a ruling on a qualified ceiling, `container_name` is the
docker name this host runs the profile under, and the two script columns name
the files the generator writes for that container. A MainHost restored from the
seed baseline has NULLs in all of them except `kv_cache_budget_default` by
construction — the other four are `seedable-local`
(`EC/registry/classification_manifest.yaml`), so no restore supplies them.
Without the degrade, every first boot would exit 3 on the one condition a first
boot is guaranteed to have.

The script refusals are split by code so the line stays where it belongs:
**`SCRIPT_NAME_NULL`** (column empty — a host fact nobody has written yet) is
provisioning, **`SCRIPT_NAME_MISMATCH`** (column filled, names a file that will
not exist) is a defect and stays `REFUSED`. That refusal is what makes
`DEPLOYED` mean startable.

Degrading instead means the boot continues and the report says what is
outstanding, per profile and per field — and, for a script column, the exact
string to write, taken from the refusal's own `expected` (the emitter's
`lifecycle_scripts` is the one authority on what a generated file is called;
this module never re-derives it). Example report shape:

```
  internal_2  PROVISIONING_REQUIRED   6 profile(s)  -
                refused: vllm-gptoss120b: container_name, port
                refused: trt-qwen30b-moe-fp4: container_name, kv_cache_budget_default, port
                refused: vllm-qwen32b-fp4: start_script (expected 'vllm_qwen32b_start.sh')
```

The classification is all-or-nothing **per client**, matching the release it
describes: a release is complete or it is not, and a client two thirds
provisioned still deploys nothing. One missing field outside
`PROVISIONABLE_FIELDS` does not refuse the client — it moves the whole client
to `PROFILE_COMPLETION_REQUIRED`, because the advice follows the column that is
not the host's. Neither class makes a remote call, and both are decided before
the binding and the per-leg root check inside `reconcile_client`.

**Order matters, and generation comes first.** That is why an UNBOUND client
still reports a `profile_bundle_id`: an operator can see what a device *would*
receive before there is any device to send it to, and a refusal is found
without hiding behind a missing binding.

**The universe** is `bindings ∪ EC clients`, and the two halves fail
differently:

| Case | Outcome |
|------|---------|
| binding, no EC rows | an **empty release**, deployed. A complete release with zero files — and deploying it is how a decommissioned client's last profile actually leaves the device |
| EC rows, no binding | `UNBOUND`. The profiles are real; this machine has no deployment configured for them. Not an error, and not a remote call |
| MK only | not a case. The reconciler never asks MK |
| `runtime = ollama` | excluded from the universe. Served by its own daemon, carries none of the fields an emitter needs |

**Fail-closed on the release root.** A remote mutation happens only when
`persistence.state_root.is_production_root()` says this code runs from the
active production release — a valid, non-rehearsal `release.json` beside the
executing code, no `.git` at or above it, the release its ProdRoot's `current`
resolves to, the state root outside it. Nothing overrides it:
`--allow-dev-root` is accepted and has **no effect**, and there is no dry run.
No git subprocess and no environment variable takes part. A dev lane holds test
rows (and a dev lane with an external state root is still a dev lane); without
this gate, running a suite could deploy them to a real device. A rehearsal
release (`"rehearsal": true`) and an inactive release both report
`NOT_PRODUCTION_ROOT`.

**And on an admitted state root** (BL-203 F203-08, WO-2-F). The active
production release mutates a device only when
`state_root.productive_root_problem()` is `None`: its configured state root
exists as a directory and carries a valid marker of its own. Otherwise — absent,
not a directory, unmarked, an invalid marker, or a check that raises —
`production_refusal()` returns `UNMARKED_PRODUCTION_ROOT: <problem>; refusing to
mutate a device -- nothing overrides this`. The deploy gate
(`EC/device_agents/deploy/binding.production_refusal`) asks the same two
questions in the same order. Without the second, `--db` outside the state root
and a binding file in an unmarked root reached the device and its deploy lock.
The leg status stays `NOT_PRODUCTION_ROOT` (the closed `ClientSyncStatus`
vocabulary has no other); the detail and the message carry the
`UNMARKED_PRODUCTION_ROOT` refusal. The `is_production` test seam replaces the
first question only.

**Checked first at every entry.** `production_refusal()` is asked before any
binding read, Registry open or Agent call by:

| Entry | Answer off the active production release, or on an unadmitted state root |
|---|---|
| operator CLI `cmd_reconcile` | exit 2 (`DEGRADED`); the report names no clients and carries the refusal as its message (`--json` too) |
| service entry `reconcile_client_bundle` | the client's leg `NOT_PRODUCTION_ROOT`, the shape a bound client always got off production |
| write hook (`make_reconcile_hook`) | every target `NOT_PRODUCTION_ROOT`, the binding loader never called; a change touching no client returns `UNCHANGED` before the check |

The per-leg check in `reconcile_client` (the same `production_refusal`) stays
as the backstop for a direct `reconcile_all` caller. A lane or rehearsal boot therefore always reports the
refusal as a reconcile **warning** and starts: the campaign treats exit 2 as
degraded, not failed (`EC/bootstrap/campaign.py`, profile reconcile step).

`NOT_PRODUCTION_ROOT` **degrades** (exit 2); it is not a precondition failure.
The guard *held*: nothing was deployed and nothing is corrupt, and running from
a checkout is the permanent and correct condition of every dev host. As exit 3
it would make the startup campaign fail on every dev host that has a binding —
a guard punishing the situation it exists to protect. Exit 3 stays for
`REFUSED` and binding errors, which say the desired state cannot be produced at
all.

**Sequential.** One Agent in scope: clients run in sorted order with a finite
budget each, and a client that times out is classified while the run
continues. Stopping at the first unreachable device would let one offline
machine block every other client's convergence.

**Idempotent by construction.** Each leg regenerates the complete desired set,
and the deploy port answers `UNCHANGED` when the device already holds that
bundle id. Two runs on an unchanged world report only `UNCHANGED` and
`UNBOUND` — asserted by test, not assumed.

---

## Two vocabularies, kept apart

`DEGRADED` is a run aggregate, never a leg result, so the leg and aggregate
vocabularies are different enums. A single enum spanning both would let a
reconciler write `DEGRADED` against one client, which reads as a fact about
that device when it is really a fact about the run.

| | Type | Members |
|---|---|---|
| leg | `ClientSyncStatus` | the **eight** `deploy.ops` result classes **verbatim** (incl. `DEPLOY_IN_PROGRESS`), plus `UNBOUND`, `REFUSED`, `PROVISIONING_REQUIRED`, `PROFILE_COMPLETION_REQUIRED`, `NOT_PRODUCTION_ROOT`, `NOT_STATE_ROOT_REGISTRY` (all six mean *no remote call was made*) and `FAILED` |
| aggregate | `ProfileSyncStatus` | `SYNCED`, `UNCHANGED`, `ACTIVATION_UNVERIFIED`, `DEGRADED`, `FAILED`, `REGISTRY_COMMITTED_PROFILE_SYNC_FAILED` |

The deploy classes are carried through rather than re-spelled: the reconciler
adds no judgement to what the port observed, and a translation table would be a
second vocabulary to keep in step with the first. `tests/test_contracts.py`
pins every `deploy.ops` class against a `ClientSyncStatus` member — without it,
a class added to the port becomes a `ValueError` deep inside a live
reconciliation, against a real device, in the state hardest to reproduce.

### Aggregation (worst-first)

| Any leg in | Aggregate | CLI exit | What the operator does |
|---|---|---|---|
| `REFUSED`, `INVALID_RELEASE_ROLLED_BACK`, `ROLLBACK_FAILED`, `FAILED` | `FAILED` | **3** | act now — retrying changes nothing |
| `UNREACHABLE`, `ACTIVATION_UNVERIFIED`, `DEPLOYMENT_BUSY`, `DEPLOY_IN_PROGRESS`, `PROVISIONING_REQUIRED`, `PROFILE_COMPLETION_REQUIRED`, `NOT_PRODUCTION_ROOT`, `NOT_STATE_ROOT_REGISTRY` | `DEGRADED` | **2** | retry when the device is back or free, once the host is provisioned **or the row is finished**, from the active production release, or against the authoritative Registry |
| any `ACTIVATED` | `SYNCED` | 0 | nothing |
| only `UNCHANGED` / `UNBOUND` / empty | `UNCHANGED` | 0 | nothing |

A precondition failure **outranks** a degradation: the two ask different things,
and reporting the milder of them on a run containing both would send someone
away to wait for a device when a refusal needs them now.

`INVALID_RELEASE_ROLLED_BACK` and `ROLLBACK_FAILED` are remote but *semantic*,
not *unavailable* — neither is fixed by retrying later, which is what `DEGRADED`
implies, so neither belongs there.

---

## Entry points

**Service entry — `reconcile_client_bundle`.** The one thing a caller outside
this package needs (the Router's profile route uses it), re-exported from
`Gepetto.EC.profiles` so a consumer imports the PACKAGE and never a module
inside it.

```python
from Gepetto.EC.profiles import reconcile_client_bundle, BundleRefusal

outcome = reconcile_client_bundle(
    db_path=<path>, client_id="internal_2", deploy=<port or None>,
)
```

After the production check it loads the bindings, **opens its own store from
the db path**, enters through `reconcile_all(clients={client_id}, …)` — so the
authority gate and the per-device single-flight both apply — and answers a
frozen `ClientBundleOutcome` carrying exactly one of `sync` (the reconciler's
verdict, verbatim) or `refusal`.

| Property | Why |
|---|---|
| **db PATH, not a store** | It is written to be run off an event loop by a caller that has one. A `sqlite3` connection belongs to the thread that made it; a connection handed in from the loop raises "SQLite objects created in a thread can only be used in that same thread". It opens its own and closes it with the `with`. |
| **BLOCKING** | The caller owns the thread. `run_exclusive`/`to_thread` is the Router's business, not this package's. |
| **`BindingError` → typed refusal** | `BundleRefusal.BINDING_FILE_UNREADABLE` + `detail`. A malformed `deployment_targets.yaml` is a real fault, but the caller asked a question and is owed a classified answer, not a traceback. A file that merely does not exist is already "this host deploys to nothing": an ordinary run in which every client is `UNBOUND`. |
| **`deploy=` injected** | `None` means the real `device_agents.deploy.ops.deploy_profiles`, which opens ssh to a device. Every test replaces it. |
| **Scope is the CLIENT** | The reconciler generates the client's COMPLETE desired release and ships it as one immutable bundle — which is how a profile deleted from the Registry actually leaves the device. There is no single-profile reconcile. |

**Why it is one entry.** Binding resolution and a deploy transport's failure
vocabulary (`device_agents.deploy.binding.BindingError`) belong to this
package, not to an HTTP layer. The Router route makes one call and does what an
API layer is for: turn a typed outcome into a status code and a body; a second
caller cannot get the four steps (bindings, store, authority gate, deploy port)
wrong.

**Post-commit trigger.** `make_reconcile_hook(*, store, bindings_loader,
budget=None, deploy=None, is_production=None, is_authoritative=None)` returns
the `ReconcileHook` that `registry/cli.py` wires into `RegistryTooling` beside
the snapshot hook (only for the authoritative Registry, see the authority gate
above). It reconciles `old_clients ∪ new_clients` — a client move owes work to
the client that lost the profile as much as to the one that gained it — and
converts **every** exception into `REGISTRY_COMMITTED_PROFILE_SYNC_FAILED`: the
Registry write is committed by the time it runs, and the one thing it must
never do is make a successful write look failed.

`bindings_loader` is a **callable**, not a loaded mapping. The hook outlives the
composition that built it, so a long-running writer must see a binding file the
operator edited since startup.

**Operator / campaign.** `python -m Gepetto.EC.profiles reconcile --all` is a
module entry point rather than a function the campaign imports, because the
bootstrap campaign must hold no `RegistryStore`, no binding and no deploy code
— and a subprocess boundary is the only way to guarantee that. The exit classes
are the whole interface at boot: **2 must not stop a MainHost because a device
is offline, and 3 must stop it** because the desired state cannot currently be
produced.

The campaign runs it as `campaign.default_profile_reconcile` with `--json`,
after the mutating DB preflight and before ENV export and any spawn.
`EC/bootstrap/FACT_SHEET.md` carries the campaign side; the contract this
package owes it is the exit classes above and a `--json` document that stays
parseable.

```
python -m Gepetto.EC.profiles [--db <path>] reconcile --all [--json]   # --allow-dev-root: accepted, no effect
python -m Gepetto.EC.profiles [--db <path>] reconcile --client internal_2
```

`--db` (default: the state root's Registry) is a top-level option and comes
before `reconcile`. `--all` and `--client` are mutually exclusive and one is
required: neither default is safe to guess, since `--all` touches every device
and `--client` touches none of the others. A binding-file fault exits 3 with
`binding error: …` on stderr.

**Opt-out.** Every registry subcommand that performs a sanctioned
generator-relevant write carries `--no-reconcile` (and `--allow-dev-root`,
accepted and with **no effect**). An operator editing six rows in sequence
should converge once at the end rather than six times, and a curation session
on a host whose device is down should not report a degraded sync per write. The
write still commits; converge later with `reconcile --all`.

---

## Catalog registration

`ec_profiles.desired_release_convergence`, owner `EC.Profiles`, prefix trigger
`Gepetto/EC/profiles/**`, module-root ORACLE `pytest:Gepetto/EC/profiles`; the
owner boundary is **`complete=True`**, with the two-directional partition
measured by DevInfra's owner-completeness check (a gate property, so it has no
product proof id).

WIRING members (outside the prefix, as a WIRING member must be), declared in
`<gepetto.devinfraRoot>/gepetto_devinfra/quality/catalog_capabilities.py`:

- `EC/bootstrap/tests/test_campaign_reconcile.py::TestIsolation` — the campaign
  holds no Registry, binding or deploy code;
- `EC/registry/tests/test_tooling_client_fk.py` and
  `EC/registry/tests/test_tooling_reconcile_hook.py` — would fail if this
  package stopped importing, stopped exposing `make_reconcile_hook`, or changed
  the shape of what a hook returns to a writer;
- `EC/registry/tests/test_reconcile_authority.py::TestHookSelection` — the
  write hook reports in `ClientSyncStatus` / `ProfileSyncStatus`;
- `EC/router/tests/test_client_deploy.py::TestTypedOutcomes` — the Router route
  carries the reconciler's verdict verbatim.

Tests of this package are in turn WIRING members of three other Families:

- `ec_registry.instance_lifecycle_authority`: `tests/test_cli.py`,
  `tests/test_provisioning.py`, `tests/test_reconcile.py` and
  `tests/test_reconcile_authority.py::TestReconcileAllIsBoundToTheAuthorityRule`;
- `ec_device_agents.target_launch_contract`: `tests/test_cli.py`,
  `tests/test_contracts.py::TestVocabularyStaysInStepWithTheDeployPort` and
  `tests/test_reconcile.py::TestAggregation`;
- `persistence.managed_database_lifecycle`: `tests/test_reconcile.py::TestRootGuard`.

`tier_b` tests run only at T3.

---

## Not here

- **No device or transport code.** Every remote leg is `deploy.ops`; this
  package classifies and aggregates, it does not ssh.
- **No generator.** Artefacts come from `registry.generator`; this package
  chooses the rows and the destination.
- **No campaign code.** The startup step lives in `EC/bootstrap/campaign.py`
  (`default_profile_reconcile`) and calls this package as a SUBPROCESS. That
  boundary is the point: the campaign holds no `RegistryStore`, no binding and
  no deploy code, and only a process boundary guarantees it rather than
  intending it. Nothing here knows about the campaign; the contract owed to it
  is the exit classes and a parseable `--json` document.
- **No scheduler.** Sequential while the scope is one Agent.

---

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest Gepetto/EC/profiles -v --basetemp=D:\Temp\pytest-manual
```

The deploy port and the root predicate are **injected**, so every branch of the
convergence rule is reachable in-process — and the branch that must never be
reachable by accident, a remote mutation from a dev lane, is proved by counting
calls a fake never received. The generator and `RegistryStore` are real: a fake
generator would let the release identity be anything, and `profile_bundle_id`
stability across two runs is exactly what makes the second run `UNCHANGED`
rather than a redeploy.
