# EC Profiles — Fact Sheet

**Component:** `Gepetto.EC.Profiles`
**Path:** `Gepetto/EC/profiles/`
**Last refreshed:** 2026-10-13 · **Verified against:** `89c92bca` (BL-162: release-root production gate)

---

## What it is

The **profile-reconcile seam**: the package that converges the Registry's
desired profile releases onto the devices that serve them. Four files.

| File | What |
|------|------|
| `contracts.py` | The vocabulary the seam speaks. Dependency-free by design |
| `reconcile.py` | The one reconciler, plus the `reconcile_hook` factory |
| `__main__.py` | `python -m Gepetto.EC.profiles reconcile --all\|--client` |
| `tests/` | The ORACLE of the `ec_profiles.desired_release_convergence` Family |

Direction is one-way and deliberate: `EC/registry` imports `EC/profiles`, never
the reverse. The Registry is the authority for what a profile *is* and must be
able to announce a committed change without knowing who converges it.
`persistence` is on neither side of it (concept R14).

---

## The convergence rule

For one client: read its productive rows, generate the **complete** desired
artefact set, hand it to the deploy port. Not a diff, not an incremental patch
— D6's complete immutable release is what closes ADD, UPDATE, DELETE,
client-move and orphan cases with one mechanism. A profile deleted from the
Registry disappears from the next release because it was never generated into
it, not because anything computed a deletion.

```
reconcile_all(*, store, bindings, clients=None, ...)

    authority? → NOT_STATE_ROOT_REGISTRY   nothing generated, no remote call
               → per client:

reconcile_client(client_id, *, store, bindings, budget, deploy=None, is_production=None)

    generate → refusals?  → REFUSED                     no remote call
                          | PROVISIONING_REQUIRED       no remote call
                          | PROFILE_COMPLETION_REQUIRED no remote call
             → binding?   → UNBOUND                no remote call
             → root?      → NOT_PRODUCTION_ROOT    no remote call
             → deploy_profiles(...)                the port's class, verbatim
                                                   incl. DEPLOY_IN_PROGRESS
```

### The authority gate — asked once, ahead of everything (BL-152 AP-3B)

`reconcile_all` asks `registry.store.is_state_root_registry(store.db_path)`
**before the loop and before any release is generated**: are these rows the
Registry of the ACTIVE state root? A reconciliation publishes what a database
says onto a real device, so the database it read has to be the one this host is
run from. A `False` answer yields `NOT_STATE_ROOT_REGISTRY` for every client in
the universe — nothing generated, nothing transferred, no device addressed.

The question belongs to the RUN, not to a client leg: it has the same answer
for every client, and `reconcile_client` cannot be reached with a different
one. Asking it in `reconcile_all` binds **every** entry to one rule — the
Registry write hook (through `make_reconcile_hook`), the boot campaign's
out-of-process `reconcile --all`, and the operator's `--db`.

**F152-01B, closed here.** Until BL-152 AP-3B, `python -m Gepetto.EC.profiles
--db <anything> reconcile` consulted no such rule. That is how a temp database
published a one-profile bundle onto `spark-509a` during AP-1: `registry/cli.py`
guarded the write hook's composition and this door was open beside it. The
reason is now a typed `ClientSyncStatus` member rather than a token prefixed
onto a message.

`is_authoritative` is injectable on `reconcile_all` and `make_reconcile_hook`
for the same reason `is_production` is on `reconcile_client` — so a test can drive both branches —
and defaults to the shared rule, never to a second copy of it.

### The two expected slices of `REFUSED` (WO-3-B2b, extended BL-152 AP-7)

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

`PROFILE_COMPLETION_REQUIRED` was added in BL-152 AP-7 on F152-22's evidence.
A row staged by `add-instance` and not yet completed is the normal intermediate
state of the two-step write path, and as a precondition failure ONE such row
made the next `gepetto start` of the whole MainHost exit 3 and spawn nothing —
a boot refusing over work nobody had started yet. It degrades for
`NOT_PRODUCTION_ROOT`'s reason rather than `PROVISIONING_REQUIRED`'s: the guard
HELD. Nothing was generated, nothing was deployed, and no device can diverge
while it stands — which is also why **redeploy stays blocked** until the row is
finished (PL ruling A).

All five are per-**host** operator decisions, not facts about a model: the port
is deployment convention (WO-3-B1b M7 removed it from the ingest precisely
because no manifest owns it), the KV budget default is a ruling on a qualified
ceiling, `container_name` is the docker name this host runs the profile under,
and the two script columns name the files the generator writes for that
container. A fresh MainHost restored from the seed baseline has NULLs in all of
them except `kv_cache_budget_default` by construction — none of the others is
`seedable-public`, so no restore supplies them — which made **every first boot**
exit 3 and fail startup on the one condition a first boot is guaranteed to
have.

**`container_name` joined the set in AP-5 (WO-5-B2, PM ruling A), and the reason
is that the degrade had never once fired on a real fresh host.** WO-5-B1
provisioned a scratch state root end to end and the baseline-restored client
answered `REFUSED`, exit 3 — because `container_name` was NULL alongside `port`
and the classification is all-or-nothing per client. With only the original two
members the set described a state no restore actually produces. Of those two,
`kv_cache_budget_default` **is** seedable-public and comes back populated, so
`port` was the only member that was ever genuinely NULL after a restore, and it
never appeared alone.

**The two script columns joined the set in BL-152 F152-14 (WO-F14-A), for the
same reason and after the same kind of evidence.** Once `check_generatable`
started refusing a row whose `start_script` / `stop_script` does not name the
artefact the emitter writes — which is what makes `DEPLOYED` mean startable —
a restored host that had just been given its `port` and `container_name`
answered `REFUSED` again, on the next step of the very sequence the degrade
exists to keep alive. The refusals are split by code so the line stays where it
was: **`SCRIPT_NAME_NULL`** (column empty — a host fact nobody has written yet)
is provisioning, **`SCRIPT_NAME_MISMATCH`** (column filled, names a file that
will not exist) is a defect and stays `REFUSED`.

Degrading instead means the boot continues and the report says what is
outstanding, per profile and per field — and, for a script column, the exact
string to write, taken from the refusal's own `expected` (the emitter's
`lifecycle_scripts` is the one authority on what a generated file is called;
this module never re-derives it):

```
  internal_2  PROVISIONING_REQUIRED   6 profile(s)  -
                refused: vllm-gptoss120b: container_name, port
                refused: trt-qwen30b-moe-fp4: container_name, kv_cache_budget_default, port
                refused: vllm-qwen32b-fp4: start_script (expected 'vllm_qwen32b_start.sh')
```

The classification is all-or-nothing **per client**, matching the release it
describes: a release is complete or it is not, and a client two thirds
provisioned still deploys nothing. One field outside `PROVISIONABLE_FIELDS` no
longer refuses the client — it moves the whole client to
`PROFILE_COMPLETION_REQUIRED`, because the advice follows the column that is
not the host's. Neither class
makes a remote call, and both are decided before the binding and the root guard,
so a dev lane and a production host report the same actionable thing.

**Order matters, and generation comes first.** That is why an UNBOUND client
still reports a `profile_bundle_id`: an operator can see what a device *would*
receive before there is any device to send it to, and a refusal is found on a
dev lane exactly as it would be in production rather than hiding behind a
missing binding.

**The universe** (D5/R15) is `bindings ∪ EC clients`, and the two halves fail
differently:

| Case | Outcome |
|------|---------|
| binding, no EC rows | an **empty release**, deployed. A complete release with zero files (R19) — and deploying it is how a decommissioned client's last profile actually leaves the device |
| EC rows, no binding | `UNBOUND`. The profiles are real; this machine has no deployment configured for them. Not an error, and not a remote call |
| MK only | not a case. The reconciler never asks MK |
| `runtime = ollama` | excluded from the universe. Served by its own daemon, carries none of the fields an emitter needs |

**Fail-closed on the release root (BL-162 AP-2).** A remote mutation happens
only when `persistence.state_root.is_production_root()` says this code runs
from a sealed production release — a valid, non-rehearsal `release.json`
beside the executing code, no `.git` at or above it, the release its
ProdRoot's `current` names (BL-168 D1), the state root outside it. Nothing
overrides it: `--allow-dev-root` is accepted and has **no effect** (BL-168 D1), and there is no dry run. No git
subprocess and no environment variable takes part. A dev lane holds test rows
(and a dev lane with an external state root is still a dev lane); without this
gate, running a suite could deploy them to a real device. A rehearsal release
reports `NOT_PRODUCTION_ROOT` by design (`"rehearsal": true`, AP-4 drill).

**Checked first at every entry (BL-168 AC2).** `production_refusal()` is asked
before any binding read, Registry open or Agent call by the operator CLI
(`cmd_reconcile`: exit 2, `--json` with no clients and the refusal as the
message), the service entry `reconcile_client_bundle` (the client's leg
`NOT_PRODUCTION_ROOT`, the shape a bound client always got off production)
and the write hook (every target `NOT_PRODUCTION_ROOT`, the binding loader
never called). The per-leg check in `reconcile_client` stays as the backstop
for a direct `reconcile_all` caller. A lane or rehearsal boot therefore
always reports the refusal as a reconcile warning and starts as before.

`NOT_PRODUCTION_ROOT` **degrades** (exit 2); it is not a precondition failure
(BL-050 AP-3 WO-3-B3, PM ruling — this corrects the WO-3-B2 note that grouped
it with `REFUSED`; BL-162 renamed the BL-050 state-root token to this one and
kept the exit class). The guard *held*: nothing was deployed and nothing is
corrupt, and running from a checkout is the permanent and correct
condition of every dev host. As exit 3 it made the startup campaign fail on
every dev host that has a binding — a guard punishing the situation it exists
to protect. Exit 3 stays for `REFUSED` and binding errors, which say the
desired state cannot be produced at all.

**Sequential** (R18). One Agent in scope: clients run in sorted order with a
finite budget each, and a client that times out is classified while the run
continues. Stopping at the first unreachable device would let one offline
machine block every other client's convergence.

**Idempotent by construction.** Each leg regenerates the complete desired set,
and the deploy port answers `UNCHANGED` when the device already holds that
bundle id. Two runs on an unchanged world report only `UNCHANGED` and
`UNBOUND` — asserted by test, not assumed.

---

## Two vocabularies, kept apart

D8 is explicit that `DEGRADED` "is an AP-3 aggregate, never a leg result", so
the leg and aggregate vocabularies are different enums. A single enum spanning
both would let a reconciler write `DEGRADED` against one client, which reads as
a fact about that device when it is really a fact about the run.

| | Type | Members |
|---|---|---|
| leg | `ClientSyncStatus` | the **eight** `deploy.ops` D8 classes **verbatim** (incl. `DEPLOY_IN_PROGRESS`), plus `UNBOUND`, `REFUSED`, `PROVISIONING_REQUIRED`, `PROFILE_COMPLETION_REQUIRED`, `NOT_PRODUCTION_ROOT`, `NOT_STATE_ROOT_REGISTRY` (all six mean *no remote call was made*) and `FAILED` |
| aggregate | `ProfileSyncStatus` | `SYNCED`, `UNCHANGED`, `ACTIVATION_UNVERIFIED`, `DEGRADED`, `FAILED`, `REGISTRY_COMMITTED_PROFILE_SYNC_FAILED` |

The deploy classes are carried through rather than re-spelled: the reconciler
adds no judgement to what the port observed, and a translation table would be a
second vocabulary to keep in step with the first. `tests/test_contracts.py`
pins every `deploy.ops` class against a `ClientSyncStatus` member — without it,
a class added to the port becomes a `ValueError` deep inside a live
reconciliation, against a real device, in the state hardest to reproduce.

### Aggregation (F3, worst-first)

| Any leg in | Aggregate | CLI exit | What the operator does |
|---|---|---|---|
| `REFUSED`, `INVALID_RELEASE_ROLLED_BACK`, `ROLLBACK_FAILED`, `FAILED` | `FAILED` | **3** | act now — retrying changes nothing |
| `UNREACHABLE`, `ACTIVATION_UNVERIFIED`, `DEPLOYMENT_BUSY`, `DEPLOY_IN_PROGRESS`, `PROVISIONING_REQUIRED`, `PROFILE_COMPLETION_REQUIRED`, `NOT_PRODUCTION_ROOT`, `NOT_STATE_ROOT_REGISTRY` | `DEGRADED` | **2** | retry when the device is back or free, once the host is provisioned **or the row is finished**, from a productive root, or against the authoritative Registry |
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

**Service entry — `reconcile_client_bundle` (BL-152 AP-4, F152-09 #8).** The
one thing a caller outside this package needs, re-exported from
`Gepetto.EC.profiles` so a consumer imports the PACKAGE and never a module
inside it.

```python
from Gepetto.EC.profiles import reconcile_client_bundle, BundleRefusal

outcome = reconcile_client_bundle(
    db_path=<path>, client_id="internal_2", deploy=<port or None>,
)
```

It loads the bindings, **opens its own store from the db path**, enters
through `reconcile_all(clients={client_id}, …)` — so the F152-01B authority
gate and the per-device single-flight both apply — and answers a frozen
`ClientBundleOutcome` carrying exactly one of `sync` (the reconciler's verdict,
verbatim) or `refusal`.

| Property | Why |
|---|---|
| **db PATH, not a store** | It is written to be run off an event loop by a caller that has one. A `sqlite3` connection belongs to the thread that made it; a connection handed in from the loop raises "SQLite objects created in a thread can only be used in that same thread". It opens its own and closes it with the `with`. |
| **BLOCKING** | The caller owns the thread. `run_exclusive`/`to_thread` is the Router's business, not this package's. |
| **`BindingError` → typed refusal** | `BundleRefusal.BINDING_FILE_UNREADABLE` + `detail`. A malformed `deployment_targets.yaml` is a real fault, but the caller asked a question and is owed a classified answer, not a traceback. A file that merely does not exist is already "this host deploys to nothing": an ordinary run in which every client is `UNBOUND`. |
| **`deploy=` injected** | `None` means the real `device_agents.deploy.ops.deploy_profiles`, which opens ssh to a device. Every test replaces it. |
| **Scope is the CLIENT** | The reconciler generates the client's COMPLETE desired release and ships it as one immutable bundle — which is how a profile deleted from the Registry actually leaves the device. There is no single-profile reconcile. |

**Why it exists.** The Router's D6 route composed these four steps itself: it
loaded the bindings, imported `BindingError` from
`device_agents.deploy.binding` to classify what the loader raised, opened its
own store and called `reconcile_all`. That put binding resolution and a deploy
transport's failure vocabulary inside an HTTP layer — PL declined to certify
the edge — and a second caller would have had to repeat all four correctly.
The route now makes one call and does what an API layer is for: turn a typed
outcome into a status code and a body.

**Post-commit trigger.** `make_reconcile_hook(*, store, bindings_loader, budget,
deploy, is_production, is_authoritative)` returns the `ReconcileHook` that `registry/cli.py` wires into
`RegistryTooling` beside the snapshot hook. It reconciles
`old_clients ∪ new_clients` (D5) and converts **every** exception into
`REGISTRY_COMMITTED_PROFILE_SYNC_FAILED`: the Registry write is committed by the
time it runs, and the one thing it must never do is make a successful write look
failed.

`bindings_loader` is a **callable**, not a loaded mapping. The hook outlives the
composition that built it, so a long-running writer must see a binding file the
operator edited since startup.

**Operator / campaign.** `python -m Gepetto.EC.profiles reconcile --all` is a
module entry point rather than a function the campaign imports, because the
bootstrap campaign must hold no `RegistryStore`, no binding and no deploy code
(R17 way 1) — and a subprocess boundary is the only way to guarantee that. The
exit classes are the whole interface at boot: **2 must not stop a MainHost
because a device is offline, and 3 must stop it** because the desired state
cannot currently be produced.

Wired since BL-050 AP-3 WO-3-B3 as `campaign.default_profile_reconcile`, run
with `--json` after the mutating DB preflight and before ENV export and any
spawn. `EC/bootstrap/FACT_SHEET.md` carries the campaign side; the contract
this package owes it is the exit classes above and a `--json` document that
stays parseable.

```
python -m Gepetto.EC.profiles reconcile --all [--json]   # --allow-dev-root: accepted, no effect
python -m Gepetto.EC.profiles reconcile --client internal_2
```

`--all` and `--client` are mutually exclusive and one is required: neither
default is safe to guess, since `--all` touches every device and `--client`
touches none of the others.

**Opt-out.** Every registry subcommand that performs a sanctioned
generator-relevant write carries `--no-reconcile` (and `--allow-dev-root`, accepted and has **no effect** (BL-168 D1)). An
operator editing six rows in sequence should converge once at the end rather
than six times, and a curation session on a host whose device is down should not
report a degraded sync per write. The write still commits; converge later with
`reconcile --all`.

---

## Catalog registration

`ec_profiles.desired_release_convergence`, owner `EC.Profiles`, prefix trigger
`Gepetto/EC/profiles/**`, module-root ORACLE `pytest:Gepetto/EC/profiles`,
**`complete=True`** — earned on the same footing as the other capabilities, with
the two-directional partition measured in
`E3/quality/tests/test_capability_catalog.py`.

WIRING members (outside the prefix, as a WIRING member must be):
`registry/tests/test_tooling_client_fk.py` and
`registry/tests/test_tooling_reconcile_hook.py` — the two suites that would fail
if this package stopped importing, stopped exposing `make_reconcile_hook`, or
changed the shape of what a hook returns to a writer.

Before this registration the package was unmapped, so **every** WO touching it
planned T2 GLOBAL on `UNMAPPED_CHANGED_PATH` alone. That is now closed.

---

## Not here

- **No device or transport code.** Every remote leg is `deploy.ops`
  (AP-4/R24/R25); this package classifies and aggregates, it does not ssh.
- **No generator.** Artefacts come from `registry.generator`; this package
  chooses the rows and the destination.
- **No campaign code.** The startup step lives in `EC/bootstrap/campaign.py`
  (`default_profile_reconcile`, wired since BL-050 AP-3 WO-3-B3) and calls this
  package as a SUBPROCESS. That boundary is the point: the campaign holds no
  `RegistryStore`, no binding and no deploy code, and only a process boundary
  guarantees it rather than intending it. Nothing here knows about the
  campaign; the contract owed to it is the exit classes and a parseable
  `--json` document.
- **No scheduler.** Sequential by ruling (R18) while the scope is one Agent.

---

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest Gepetto/EC/profiles -v --basetemp=D:\Temp\pytest-manual
```

100 nodes. The deploy port and the root predicate are **injected**, so every
branch of the convergence rule is reachable in-process — and the branch that
must never be reachable by accident, a remote mutation from a dev lane, is
proved by counting calls a fake never received. The generator and
`RegistryStore` are real: a fake generator would let the release identity be
anything, and `profile_bundle_id` stability across two runs is exactly what
makes the second run `UNCHANGED` rather than a redeploy.
