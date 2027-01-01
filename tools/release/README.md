# tools/release — release roots

Canonical FACT_SHEET of `tools/release/`.

Terms: **PL** = the person who authorizes production changes at the console (types the confirmations,
writes the operator pins). `<package>` = the package directory of the release concerned: `os_organism`,
or `Gepetto` in a release of the older v1 layout (*Manifest v1 / v2*); `<PREFIX>` = its environment
prefix (`OS_ORGANISM_` / `GEPETTO_`). A = handed-over ProdRoot, X = adopting ProdRoot (*Handover and
adoption*).

`materialize`, `activate` and `switch-back` turn a git tag into a sealed, self-verifying release root and
switch a production root between releases; `handover` and `activate -AdoptFrom` move production to a new
root. None of them starts, stops or restarts a service; each prints the next command.
`<ProdRoot>\os.cmd release` is the single address of a whole release: its flow stops production once,
after a typed PL confirmation, and starts the new release once (*release: the host entry*; back-out:
*The way back*).

| File | Role |
|---|---|
| `materialize.ps1` | tag → `<ProdRoot>\releases\<id>\`: export, venvs, bytecode, Caddy, Observer, inventory, manifest, seal, forwarder |
| `activate.ps1` | journaled cut-over `current` → `releases\<id>` (`previous` → the old current); `-AdoptFrom`: adoption of a handed-over root |
| `switch-back.ps1` | journaled cut-over back to `previous` (current ↔ previous) |
| `handover.ps1` | hands a ProdRoot's current store generation over for an adoption elsewhere (frozen, `current` unmoved); `-Verify`, `-Revoke` |
| `release-common.ps1` | shared verification, fence, journal, junction, freeze and handover code (dot-sourced) |
| `release-entry.ps1` | host entry of `<ProdRoot>\os.cmd release <tag> --source <worktree>`: binds ProdRoot and source, hands over to prepare |
| `release-prepare.ps1` | the outgoing release's prepare: tag → approved commit → clone → the tag's own `materialize.ps1` → the candidate's flow |
| `release-flow.ps1` | the candidate's flow, run from `releases\<tag>` by absolute path (*Stages of the flow*); receipt in `release-ops\` |
| `os.cmd` | forwarder template, installed as `<ProdRoot>\os.cmd`; reaches only `current\bin\os[-mcp].cmd` and `current\tools\release\release-entry.ps1`; names no package. The only forwarder these tools install (the former `gepetto.cmd` is retired and never installed) |
| `caddy.lock` | the Caddy every release carries: `{version, url, zip_sha256, exe_sha256}` |
| `store-generations.v1` | capability file (empty): a tree carrying it is "capable of store generations" |

All scripts need PowerShell 7.4+ (`#Requires -Version 7.4`) and run without elevation. `materialize.ps1`
runs from a dev checkout (needs git, uv, `%SystemRoot%\System32\tar.exe`) and refuses while
`tools/release` has uncommitted changes. `activate.ps1`, `switch-back.ps1` and `handover.ps1` call
Python only by subprocess: the manifest reader on their own root's `.venv`, the fence probes (and the
handover's store fold) on the release production last ran on. Every release carries them under
`releases\<id>\tools\release\`, so they run from a release, independent of any worktree. They run only
from a tree carrying `tools\release\store-generations.v1`; any other tree is refused before the lock or
any read (`the tool tree <root> is not capable of store generations …`; `handover -Verify` excepted).

**Supported tool trees.** The release tools of the trees `current` and `previous` name (the two a
completed retirement keeps, *Retirement*) and the candidate's own tools inside its flow. A
pre-generation release's own tools (no capability file) serve only a return onto the base layout it ran
on, while `previous` is pre-generation; such a return leaves a stale `base.json`, which the next release's
FREEZE replaces.

## Layout

```text
<ProdRoot>\
  releases\<tag>\    sealed: git-archive export + .venv + pyc + Caddy + Observer + release.json + release.files.sha256
  current  -> releases\<tag>    junction (the launch address)
  previous -> releases\<old>    junction (last known-good; absent until the first cut-over)
  instance\          runtime.local.json, client_topology.local.json, os.cmd.sha256 (operator pin; never in a release)
  activation.json    cut-over journal
  release.lock       held while a release tool or the flow runs (never broken automatically)
  release-ops\       receipts, cutover-*/thaw-* records, generation-frozen\, handover\
  os.cmd             forwarder: the operator and MCP client address
  tools\cache\       verified archives: caddy-<version>.zip, and the ZIP of each pinned adapter host under its own name
  tools\OpenAITunnelclient\   machine-local tunnel drop (no script creates or restores it)
<StateRoot>\         paths.data_dir of instance\runtime.local.json:
                     generations\<id>\ (a capable release's stores) or the base layout <role>\ ;
                     registry\ governance\ access\ assessment\ log\ epoptis\ dist\ release\ deploy-locks\
                     deployment_targets.yaml; gepetto-productive-state-root.json (operator-created marker);
                     epoptis\observer\ (the production Observer's state_dir; created by its first start)
<machine-config>\observer.local.json
                     the Observer machine file (machine-local, never in a release or in Git), named by
                     instance\runtime.local.json paths.machine_config_dir; production's entry: `production`
```

Ports: production uses the 8xxx defaults (`instance\runtime.local.json`: access 8100, router 8000, caddy
8080; M2 8200 and WorkerBee 8300 from `config\runtime.json`); dev lanes their own blocks (Lane 1 18xxx,
Lane 2 28xxx) from `<LaneRoot>\os_organism\config\runtime.local.json`. The Observer port is Caddy + 820
(production 8900); MainHost, the Observer lane command and the fence find the instance by that port in the
machine file. Without an entry for it MainHost does not start the Observer (`START_CHECK_REFUSED`,
`DEGRADED_USABLE`; `os_organism/EC/bootstrap/FACT_SHEET.md` §9) and every activate, switch-back and
release refuses at the fence (*Fence*, row Observer).

## Golden Path entries

| Who | Entry | Runs |
|---|---|---|
| Production lifecycle | `<ProdRoot>\os.cmd start\|stop\|status\|restart` (`start --release` for a release start) | → `current\bin\os.cmd` with `GEPETTO_INSTANCE_DIR` and `OS_ORGANISM_INSTANCE_DIR` = `<ProdRoot>\instance` |
| Production MCP clients | `<ProdRoot>\os.cmd mcp` (command + single arg `mcp`) | → `current\bin\os-mcp.cmd`; prints nothing on stdout |
| Release operation | `<ProdRoot>\os.cmd release <tag> --source <worktree>` | → `pwsh -NoProfile -File current\tools\release\release-entry.ps1 -ProdRoot <ProdRoot> …` |
| Productive operator commands (`persistence`, `registry.cli`, `EC.profiles`, deploy, assessment) | the production operator shell (below) | release code against `<StateRoot>` |
| A dev lane | `<LaneRoot>\bin\os.cmd …` | the worktree, its own ports and `<LaneRoot>\os_organism\var\data`; never production |

**Production operator shell** (PowerShell; the release venv does not install the package, so
`PYTHONPATH` is its only source, and with `-m` the cwd precedes `PYTHONPATH`):

```powershell
$GP = '<ProdRoot>\current\.venv\Scripts\python.exe'
$env:PYTHONPATH = '<ProdRoot>\current'
$env:OS_ORGANISM_INSTANCE_DIR = '<ProdRoot>\instance'
$env:PYTHONDONTWRITEBYTECODE = '1'
Set-Location $env:TEMP          # a cwd outside every worktree and release
& $GP -m os_organism.persistence release-identity   # must end production=True
```

The forwarder `os.cmd` decides only: the instance dir (from its own location, both prefixes), the entry
(a leading `mcp`/`"mcp"`, any case → `os-mcp.cmd` with that argument removed; a leading
`release`/`"release"` → the release entry with `-ProdRoot "<its directory>."` first; anything else →
`bin\os.cmd` with the whole line). It tests each target before launching it and refuses at once — exit 2,
one stderr line, nothing on stdout, no fallback — `os: no usable current release under ProdRoot
"<ProdRoot>\": "<target>" does not exist` (lifecycle: `current\bin\os.cmd`; `mcp`:
`current\bin\os-mcp.cmd`; release verb: `"…current" is missing or dangling`, or `os: the current release
carries no release entry: …` when `current\tools\release\release-entry.ps1` is absent). Every launch is
followed by an exit (a fall-through would re-enter the forwarder and leave an MCP client hanging); a
reached target's exit code is the forwarder's.

The release flow serves only releases whose verified `release.files.sha256` lists `bin/os.cmd`; an
outgoing or candidate release without it (it was reached only through the retired `gepetto.cmd`) is
refused before anything is stopped (`… its verified listing names no bin/os.cmd …`), decided from the
listing, never by trying a forwarder.

Audit triad for every productive path: **code origin** = `<ProdRoot>\current` (`& $GP -c "import
os_organism;print(os_organism.__file__)"`; `Gepetto` in a v1-layout release), never a worktree ·
**mutation destination** = `<StateRoot>\<role>` (a capable release: `<StateRoot>\generations\<id>\<role>`)
· **binding verified** = `release-identity` ends `production=True`.

**Refusals in force** off the active CURRENT (a dev lane, a rehearsal, a materialized but inactive
release): profile reconcile, `deploy`/`deploy-profiles`/`bootstrap` and the Registry write hook refuse
`NOT_PRODUCTION_ROOT` before any binding read; `RegistryStore` refuses a marked productive DB
(`NOT_PRODUCTION_ROOT`) and an absent DB (`REGISTRY_MISSING`, nothing created); the persistence CLI
refuses every command that may open a store on the marked root, `status` and `--dry-run` included
(exempt, they open no live store: `release-identity`, `resilience-policy-check`, `release-preview`,
`release-rehearse`, `release-receipt-check`; `release-build` is admitted only by its own build context —
`os_organism/persistence/cli.py` `WRITE_FREE_COMMANDS`); the Assessment CLI refuses a productive target
without a release-source proof (`SourceRefusal`), and a run needing the QUALIFICATION oracle refuses
`OracleNotReady` before its scope exists; Epoptis exits 4 for a reports or cache dir inside a release.

## materialize

```powershell
pwsh -NoProfile -File tools\release\materialize.ps1 -Tag <tag> -ProdRoot <ProdRoot> [-ForceForwarder]
```

`-ProdRoot` is required and absolute in `materialize`, `activate`, `switch-back` and `handover` (every
mode; no default root): a call without it, or with a blank or relative one, is refused with one line,
exit 2, before any read or lock and without a prompt
(`-ProdRoot is required and must be an absolute path: the release tools have no default root (given:
'<x>'); nothing was changed`). Every printed next step names `-ProdRoot`. `-ReleaseId` and `-NoSeal` need
`-Rehearsal` (*Rehearsal mode*).

| Step | Does |
|---|---|
| preflight | refusals before anything is created: safe tag name (`^[A-Za-z0-9][A-Za-z0-9._-]*$`); the materializer sits at `<repo>\tools\release`; `tools/release` clean; the tag resolves to a commit; the tag carries exactly one layout-table package (`<package>/__init__.py`, `$LAYOUTS` in `release-common.ps1`; none or several refused, naming what was found); the tag's tree carries `<package>/E3/assessment/{pyproject.toml,uv.lock,.python-version}` (read with `git ls-tree`); the production/rehearsal root guard (*Rehearsal mode*) |
| 1 | refuse when `releases\<id>` exists, then create it |
| 2 | `git -c core.autocrlf=false -c core.eol=lf archive --format=tar -o <tmp>\<tag>.tar refs/tags/<tag>` → `source_digest` |
| 3 | `tar.exe -xf` into the release; `uv.lock` → `lock_digest` |
| 4 | `uv sync --frozen --no-dev --link-mode copy --python-preference only-managed` (root world). Invariant: a sealed release is physically independent of mutable dependency caches; every venv file is a copy (`--link-mode copy` is an argument, so `UV_LINK_MODE` cannot change it). The base interpreter stays outside the release (step 6b) |
| 5 | `python -I -m compileall -q <package>` |
| 5b | the same sync for the Assessment world, `--project <package>\E3\assessment` → `<package>\E3\assessment\.venv`; after step 5 so compileall never walks the nested venv; its files are tree content (step 7), not part of `venv_digest` |
| 6 | Caddy from `caddy.lock`: cache hit when `zip_sha256` matches (a mismatching cache entry is discarded), else one download, verified, cached; `caddy.exe` verified against `exe_sha256` and placed at `<package>\EC\caddy\runtime\caddy.exe` |
| 6a | the ZIP of every host the tag pins for a language adapter (`<package>\Epoptis\language_adapters\<host id>-host.json`: `url`, `zip_sha256`), by the rule of step 6, as `tools\cache\<ZIP name of the url>`; nothing for a tag without a pin. Failure: `FAILED at step 6a (adapter hosts): …` |
| 6b | for both venvs: the uv-managed interpreter exists under `uv python dir` and reports the Python each world's `.python-version` pins |
| 6c | the Epoptis Observer: the tag's own lane command `<package>\Epoptis\dependency_reporting\Invoke-Observer.ps1 build -ReleaseCommit <commit>` (with `-HostCache <ProdRoot>\tools\cache` when step 6a found a pin), run from the release directory, builds the crate offline (`--frozen`, `/Brepro`, target dir outside the tree, removed afterwards) and places `<package>\Epoptis\observer\bin\epoptis-observer.exe` and `epoptis-observer.receipt.json` (schema 1: `commit` = the tag commit, `dirty` false, `lane_root` the release directory); both checked. Before them it stages the language adapters in `<package>\Epoptis\observer\adapters\<id>\`, with their receipts and a pinned host's own copy (PowerShell: 810 files, 269 MB). Fetches nothing. Needs the pinned Rust toolchain and the offline crate cache. Failure: `FAILED at step 6c (observer): …` |
| 7 | `release.files.sha256` → `tree_digest`; `venv_digest`; `release.json`; full self-check (the verification activate runs) |
| 8 | seal (*Seal and unseal*) and prove it (a new file and an append must fail); prints the unseal line |
| 9 | install `<ProdRoot>\os.cmd` when absent (kept otherwise: `[9] forwarder kept`; `-ForceForwarder` replaces it); a `<ProdRoot>\gepetto.cmd` is neither installed nor touched; print the activate command |

**The installed forwarder is kept.** Materialize while production runs **without** `-ForceForwarder`;
replacing the forwarder is a PL step (*Operator pin of `os.cmd`*), never a side effect.

Exit 0 materialized and self-checked · 1 a step failed (`materialize: FAILED at step <n>: …`) and the
partial release was removed (unsealed first) · 2 refused before anything was created
(`materialize: refused: …`).

**Manifest v1 / v2** (`release.json`, closed key set; rules `os_organism/persistence/release_manifest.py`,
read by `persistence/state_root.py`): `schema_version`, `tag`, `commit` (40 hex), `source_digest`,
`tree_digest`, `lock_digest`, `python`, `uv_version`, `materializer_version` (the `tools/release` tree
id), `caddy {version, sha256}`, `venv_digest`, `rehearsal`, `materialized_at` (UTC
`yyyy-MM-ddTHH:mm:ssZ`). v1 = the `Gepetto` layout; v2 = v1 plus `package` (any other layout-table
package; today `os_organism`).

- **Layout.** The release tools take every package path from a layout of the table: a target's from its
  verified manifest (a reader that states no layout reads v1 only, i.e. `Gepetto`), their own from the
  tool root's manifest or, in a checkout, the one layout-table package present. Every Python snippet gets
  `<root> <package>` as `argv[1:3]` and imports through `importlib`; a child gets `<PREFIX>INSTANCE_DIR`
  and has `<PREFIX>ROOT` removed. Caddy path, tree exclusions, Observer probe path, recovery-command
  pattern and printed hints follow the release concerned. A manifest naming a package outside the table,
  or one its release does not carry, is refused (`contradicting layout`).
- `tree_digest` = sha256 of `release.files.sha256`: one `<sha256>  <path>` line per file, ordinal order,
  LF, over the whole tree except `.venv/`, `__pycache__/`, `<package>/EC/caddy/runtime/caddy.exe`,
  `release.json` and `release.files.sha256`; recomputable from the release root alone. The Observer
  binary and receipt and the language adapters with their hosts are ordinary listed files; inside a release the lane command uses exactly that binary and receipt,
  checks the receipt names `release.json`'s commit, and never builds.
- `source_digest` is provenance, reproducible only where git and the tag exist.
- `venv_digest` covers `.venv\Lib\site-packages` and `.venv\Scripts`. The venv embeds its absolute path:
  two releases of one tag share `tree_digest`, not `venv_digest`.

## Seal and unseal

The seal is one inheritable **Deny** ACE on the release root for the account that ran materialize, over
WriteData, AppendData, WriteAttributes, WriteExtendedAttributes, Delete and DeleteSubdirectoriesAndFiles,
set through .NET. Never `icacls /deny`: it adds SYNCHRONIZE (the tree becomes unreadable) and its plain
set leaves deletion open through the parent's DeleteChild. Read and execute stay; the owner keeps
WRITE_DAC, so neither direction needs elevation. Services run under the same account, so a sealed release
refuses every runtime write into itself (no bytecode, logs or Caddy state).

**Every release deletion starts with unseal** (step 8 prints the exact line; prepare prints both lines,
one `icacls` per Deny-ACE SID, for an inactive `releases\<tag>` it refuses to overwrite):

```powershell
icacls "<ProdRoot>\releases\<id>" /remove:d *<operator SID> /t
Remove-Item -LiteralPath "<ProdRoot>\releases\<id>" -Recurse -Force
```

Only for a release that neither `current` nor `previous` names, with production's services stopped or
the release never started. Before deleting a ProdRoot recursively, remove the `current`/`previous`
junctions as links (`[IO.Directory]::Delete(<link>, $false)`).

## activate, switch-back, resume

```powershell
pwsh -NoProfile -File tools\release\activate.ps1 -ReleaseId <id> -ProdRoot <ProdRoot>
pwsh -NoProfile -File tools\release\switch-back.ps1 -ProdRoot <ProdRoot>
pwsh -NoProfile -File tools\release\activate.ps1 -Resume -ProdRoot <ProdRoot>
pwsh -NoProfile -File tools\release\switch-back.ps1 -Resume -ProdRoot <ProdRoot>
```

`-ReleaseId` is an alias of `-Tag`. Each run holds `<ProdRoot>\release.lock` (created exclusively; an
existing one is refused naming its holder — `If no release operation is running (check that pid), delete
that file by hand` — and never broken). Lock = one JSON line `{pid, op, tag, host, started_at, token,
attempt_id}`; standalone `op` `activate` / `switch-back`, `tag` the target (empty for switch-back and a
resume), `attempt_id` `<yyyyMMddTHHmmssZ>-<op>-<8 hex>` naming no receipt. `activate -Tag <t> -Commit
<sha> -ReleaseLock <token>` is the release flow's call: it uses the flow's lock (token, and the lock's pid this process or its parent, must match),
checks the target manifest is `<t> @ <sha>`, and refuses any pending journal that is not that cut-over.

**Preconditions of the target** (refusal = exit 2, nothing changed), `Assert-CutoverPreconditions`:
`releases\<id>` is a plain directory; `release.json` passes the strict reader (v1 or v2); the rehearsal
rule (*Rehearsal mode*); full verification (canonical list = `tree_digest`, every listed file matches, no
unlisted file, `venv_digest`, `caddy.exe`) naming the first mismatch (`release <id> failed verification:
…`); the step-6b interpreter check; not already current. `switch-back` refuses when there is no
`previous` or `previous` is `current`. Order of a new cut-over: `activate` — the failed-release guard,
these preconditions, the target's stores, the production rule again, the fence, then (standalone only)
the steps of *Standalone cut-over*, then the journal; `switch-back` — the guard, the target's stores,
preconditions + fence (with its emergency branch), *Standalone cut-over*, journal.

**The target's stores** (refusal = exit 2):

- **Inside a release attempt** (`-ReleaseLock`): a capable target's `<state root>\generations\<id>` is
  valid and COMPLETE, built by this attempt (`generation.json` `attempt_id` = the lock's) and not frozen
  — `[target] the store generation <dir> is this attempt's, valid, COMPLETE and not frozen`.
- **Standalone** (every `switch-back`, `activate` without `-ReleaseLock`): *Standalone cut-over*.
- A capable target's generation is held to the fence (row *target generation*).

The state root is `paths.data_dir` of `instance\runtime.local.json` (absolute, else refused). A
generation is valid when its `generation.json` has exactly the v1 keys (`attempt_id, built_from, commit,
completed_at, files, kind, release_id, schema_version, state`), kind `gepetto.store-generation`,
`schema_version` 1, `release_id` = its directory = the tree's id, `commit` = the tree's manifest commit,
`state` COMPLETE, and each of `access`, `assessment`, `governance`, `registry` holds its `<role>.db`.

**Observer binary from a worktree.** The fence's Observer proof runs the lane command of the tree the
running tool belongs to (in a release, its sealed binary). Run from a worktree it needs that worktree's
own Observer binary, built for the machine file the instance names
(`pwsh -NoProfile -File os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 build -Config
<machine-config>\observer.local.json`; no default machine file), else the fence refuses with `… the lane
command refused: no binary at …`. A lane keeps its binary under the parent of its `machine-config`
directory, so a build for one machine file is not found through another.

### Fence

Immediately before every journal resume (and on every `-Resume`) and again immediately before every new
cut-over (`Assert-CutoverFence`); any failure = exit 2, no junction and no journal changed. Checks in
this order:

| Check | Refused when |
|---|---|
| release lock | missing, or not this operation's |
| instance | `instance\runtime.local.json` missing (`no instance configuration: …`) |
| services | a listener on any port the instance configures (`services are running: listener on port …`), a live / unverifiable lifecycle lock (`a lifecycle lock is held (…)`), configuration that does not load, or a port observation not made or not reported (`cannot prove the services stopped: the port observation was not made (<by>: <reason>)` / `… does not say whether it was made`). An answering release without the `unobserved` field gets a psutil witness read of the TCP table (`the witness TCP table (psutil) could not be read: …` / `answered without a row`); its listeners count too. Pass: `[fence] port observation made (by the probe\|witness)` |
| Observer | the instance's Observer not proven absent. Port: the outgoing code's Observer fact, else Caddy + 820 derived by the fence. Proof: `probe <port> -Config <machine file>` of the Observer lane command (`<package>\Epoptis\dependency_reporting\Invoke-Observer.ps1`) of the tree the running tool belongs to — read-only, stops/signals/writes nothing. Passes only on exit 4 ("not running": no control pipe, no stop event) **and** no listener on the port. Refusals: `BLOCKED: the Observer of port <n> (…) is running: <probe line>; this tool never stops it (os stop ends it)` (exit 0), `… the probe cannot tell: …` (5), `… the lane command refused: …` (2: no instance entry for the port, binary or receipt missing), `… the probe exited <code> …`, `… no lane command at <path>`, `… is not running, but its port <n> is held (pid …)`. Machine file: `paths.machine_config_dir` of `instance\runtime.local.json`, read by PowerShell alone (`Get-MachineConfigFile`; the rule of `os_organism/config/FACT_SHEET.md`): key absent → `paths.machine_config_dir is not set in <file>: the Observer cannot be proven absent; nothing was changed`; a fully qualified path (drive with root, or UNC) whose leaf is `machine-config` → `<dir>\observer.local.json`; anything else refuses before the probe — `paths.machine_config_dir in <file>: <reason>` (null, not a string, blank, relative, `D:x`, `\x`, another leaf) or `paths.machine_config_dir cannot be read: …` (file unreadable/not JSON/not an object, `paths` not an object). Nothing is coerced to unset. Pass: `[fence] Observer absent: port <n> free; <probe line> (<port origin>; probe by <lane command> -Config <file>)`. The same proof runs in switch-back's emergency fence |
| writers | any MCP adapter, tunnel or uninspectable python of this ProdRoot (the flow's writer rules, *Flow, leg 2*); one check, no prompt; never ended (`BLOCKED: writers of this ProdRoot are running: …`) |
| stores | any DbSpec file or sidecar HELD or UNKNOWN (holder test, *Flow, leg 2* row quiet); an absent store passes and is printed `ABSENT` — the tools never create or restore one, and a switch proves nothing about readiness |
| target generation | a capable target (new cut-over or pending journal's target): any file of `generations\<id>` not FREE. Pass: `[fence] the target's store generation <dir>: every file free`. Not part of a `-Resume` with nothing pending |

The probes run on the release production last ran on (a pending journal's `old_current`, else
`current`; the tool's own root only on a first cut-over), never on the target.

**Switch-back's emergency proof.** After a failed release `current` is that release, and switch-back's
probes (and, run from it, its manifest reader) are its code on its interpreter. When one of them **does
not run to an answer** (no interpreter, non-zero exit, no JSON), switch-back may prove the same facts a
second way; when they answer a problem (a listener, a held lock, a store) they refuse as always. The
same branch finishes an interrupted switch-back (a pending `switch-back` journal).

- **When it applies** (read as data, no Python of any release): `current` is release X (resumed
  switch-back: the journal's `old_current`) and the target is `previous` (resumed: the journal's
  `target`); X's `release.json` tag and commit equal the newest receipt in `release-ops\` naming X as
  candidate (every receipt must parse; `cutover-*.json` / `thaw-*.json` are not receipts); that receipt
  is for this ProdRoot, reached `SWITCHED` or later (`SWITCHED`, `MIGRATING`, `MIGRATED`, `STARTED`,
  `VERIFIED` — the middle two occur in older receipts) and ended `FAILED_AFTER_STOP` or `INCOMPLETE`; the
  target is its `outgoing_release_id`; the journal is `activate target → X`, `done` (resumed: the
  `switch-back X → target` at any step but `done`); the receipt holds exactly one well-formed binding
  `candidate probes before the stop` for X. Otherwise the normal refusal with `(no emergency proof:
  <reason>)`.
- **What it proves**, from the binding, with PowerShell and OS reads only, each failing closed: lock and
  instance as in the fence; no listener on any bound port (`Get-NetTCPConnection`); the bound lifecycle
  lock absent or its holder pid gone (a live pid, even reused, refuses; unreadable refuses); no process —
  other than this tool's ancestry — whose image, command line or loaded modules lie under `releases\X`,
  `current` or any other `<ProdRoot>\releases\<id>` (a python or tunnel-client unreadable after three
  re-reads refuses); the Observer absent (the fence's proof, on the binding's Observer port, else its
  Caddy port + 820); no writer; every bound store and sidecar passes the holder test (absent = free); a
  capable target's generation every file FREE.
- **The target** is verified unweakened: when X's manifest reader did not run, the target's manifest is
  read by the target's own interpreter and code, then full verification and interpreter check.
- **Prints** `[fence] the probes of releases\X did not run: <why>`, `[fence] emergency proof: the failed
  attempt of releases\X, from its receipt <path>`, `[fence] emergency proof (receipt <path>): no
  listener on <n> bound port(s) (<keys>); lifecycle lock <state>; no process of releases\X or current; no
  writer` and the store lines. Refusals keep the fence shapes; processes are named with the release they
  belong to: `BLOCKED: processes of releases\<id> are running: <name> pid <n>; …; this tool never ends a
  process`, or across releases `BLOCKED: processes are running: <name> pid <n> (releases\<id>); …`;
  unreadable: `BLOCKED: processes that cannot be read cannot be cleared: …`.
- **Blind spots:** ports moved by an environment variable at the failed start; an orphan naming nothing
  of the release and holding none of its modules; a non-python/tunnel-client process whose module list
  cannot be read; a forged receipt (receipts are not signed); a receipt frozen before `SWITCHED` (no
  attempt qualifies; the refusal stands).
- **Exercised before the stop:** the flow runs the proof's observations once against the fresh binding,
  and the outgoing release's manifest through its own interpreter. It must run to an answer (`[probes] the
  emergency proof runs: …`; observation `emergency proof exercise`, counts only); else BLOCKED (2):
  `release: refused: the emergency proof cannot run before the stop: …; nothing was stopped`.

**A failed release is never a cut-over target** (`Get-CutoverTargetProblem`). After a way back `previous`
names the failed release; switching back again would restart the fault. Every **new** cut-over of
`activate` and `switch-back` (never a `-Resume`) reads the receipts in `release-ops\` (every `*.json` but
`cutover-*` and `thaw-*`) before its preconditions; the flow applies the same rule to its candidate
before the stop (its own receipt excluded): `release: refused: <text>; nothing was stopped`, BLOCKED (2).

- **Proven failed** → refused: the newest readable receipt naming the target carries its manifest tag and
  commit, reached `SWITCHED` or later and ended `FAILED_AFTER_STOP` or `INCOMPLETE` — `release <id> is a
  failed release attempt: its receipt <path> ended <terminal> after the cut-over (phase <phase>); a
  failed release is never made current again; release a new tag instead`.
- **Not judgeable** → refused: `the receipt <path> cannot be read; whether release <id> failed cannot be
  judged, so it is not made current`. Exception: a switch-back whose journal is `activate`, target =
  `current`, old_current = the switch-back's target, `done`, and whose target no readable receipt proves
  failed (`[guard] … this is the return from the completed activation …`).
- **Passes:** no receipt, or a receipt before `SWITCHED` (no proof of failure; never read as success).
- **Not covered:** a removed receipt, a release activated by hand (no receipt), an edited receipt.
- **Binding entry:** the tools of the newest release on disk (an older sealed release's tools lack the
  guard). No override: who wants the failed code back releases a new tag.
- **The newest release on disk** = the release under `<ProdRoot>\releases\` whose readable `release.json`
  carries the latest `materialized_at` — not the highest tag, not what `current`/`previous` name; after a
  way back it is the failed release. Read it from the manifests only (PowerShell 7.5+ for `-DateKind
  String`); the command names every skipped release and gives no result when none is readable or two
  share the latest value — then stop and take it to the PL:
  `$found = @(@(foreach ($d in Get-ChildItem -LiteralPath <ProdRoot>\releases -Directory) { $f = Join-Path $d.FullName 'release.json'; try { $m = Get-Content -Raw -LiteralPath $f -ErrorAction Stop | ConvertFrom-Json -DateKind String -ErrorAction Stop; if ([string]::IsNullOrEmpty($m.materialized_at)) { throw 'no materialized_at' }; [pscustomobject]@{ id = $d.Name; tag = $m.tag; materialized_at = $m.materialized_at } } catch { Write-Host "skipped $($d.Name): $($_.Exception.Message)" } }) | Sort-Object materialized_at); if ($found.Count -eq 0) { Write-Host 'no newest release: no release.json is readable' } elseif ($found.Count -gt 1 -and $found[-1].materialized_at -ceq $found[-2].materialized_at) { Write-Host "no newest release: $($found[-2].id) and $($found[-1].id) share materialized_at $($found[-1].materialized_at)" } else { $found[-1] }`.
  Its tools need their own interpreter (except on switch-back's emergency proof).

**Journal** `<ProdRoot>\activation.json` = `{op, target, old_current, step, started_at, updated_at}`
(closed key set), op `activate` | `switch-back`, steps `intent → previous_done → current_done → done`.
Every write atomic (temp beside it, flushed, renamed). Re-pointing is remove + create, so finishing twice
is finishing once. Nothing ever switches back by itself.

| Journal at tool start | Result |
|---|---|
| none / `done` | without `-Resume`: the tool's own work. `-Resume`: the fence on `current`, then the thaw of a frozen current generation (*Resume and thaw*); pointers and journal unchanged; `[resume] nothing left to finish` |
| `intent` / `previous_done` / `current_done` | finished from the journal alone, then the tool's own work (an `activate` of the release just finished then refuses "already current") — only if the pointers are a state that interruption leaves (`intent`: current = old current; `previous_done`: previous = old current, current old / absent / target; `current_done`: both re-pointed), **and** the target has stores (capable: a valid generation; pre-generation: its four base `<role>.db` — else `the interrupted <op> -> <target> is not finished: …; the journal and the pointers are left as they are`), **and** the target passes the preconditions (except "already current"), **and** the fence on `old_current` passes (with switch-back's emergency branch, and a capable target's generation held to it). A failing target refuses naming the check; journal and pointers stay byte-equal. Way out (named in the refusal): repair or re-materialize the target, or set `current`/`previous` by hand and only then remove the journal. Afterwards the target's freeze record is removed only on the confirmed cut-over record of exactly this operation (*Resume and thaw*); no question, no new freeze record, no failed-release guard |
| pending, beside an adoption's `release-ops\handover\pending.json` | refused at every tool start: only `activate -Tag <target> -ProdRoot <X> -AdoptFrom <A> -Resume` finishes it; journal and pointers kept |
| unparsable | refused naming the file, never rewritten |
| orphaned (a release it names is missing), pointers that contradict it, or — inside a release operation — another cut-over or a target that is not `-Tag @ -Commit` | refused, kept as it is |

Exit 0 done (`[done] current -> releases\<id>; previous -> releases\<old>`, then the start hint: `next
(services are NOT started by this tool), from a directory outside every worktree: "<ProdRoot>\os.cmd"
start --release` and the way back via `switch-back.ps1` of the newest release on disk; nothing is
started) · 1 a re-point failed (`<tool>: FAILED during the cut-over: …`; the journal keeps the step —
run any release tool again to finish it) or another failure (`<tool>: FAILED: …`) · 2 refused, nothing
changed (`<tool>: refused: …`).

Stop every production process before a cut-over: re-pointing `current` succeeds while a process launched
through it or with its cwd inside it is alive; such a process keeps running the old release while the
process table and `getcwd()` already name the new one.

### Store generations and freeze records

A capable release runs on its own generation `<state root>\generations\<id>`; a pre-generation release
on the base layout (the stores directly under `<state root>\<role>`, generation `base`). `switch-back.ps1`
is **not** a data rollback: every cut-over freezes the generation it leaves, and the target runs on its
own stores as it left them. How a release builds its generation and migrates stores:
`os_organism/persistence/FACT_SHEET.md`, "Release migration".

A generation is **frozen** while `<ProdRoot>\release-ops\generation-frozen\<generation>.json` exists
(`base.json` for the base layout): kind `gepetto.generation-freeze`, `schema_version` 1, `generation`,
`operation {kind release | cutover, id}`, `frozen_at`, `complete`, `files [{role, name, bytes, sha256}]`.
Written incomplete first (from then on persistence's admission refuses the generation), every file opened
read-only with share-read and kept open (a file held for writing ends the freeze), each hashed through its
own handle, then completed. **Thawing** removes the record. **Frozen integrity** compares record and
files: PROVEN (a complete record, every listed file equal, nothing else but SQLite's `-shm` and an empty
`-wal`), DIFFER (a listed file missing or different, or an unlisted file), NOT_PROVEN (no readable v1
record of that generation, an incomplete one, an unreadable file).

### Resume and thaw

`activate.ps1 -Resume` and `switch-back.ps1 -Resume` do the same, under their own lock:

- **A pending journal** is finished as in the table above. Then the target's freeze record is removed only
  when a cut-over record `release-ops\cutover-*.json` of exactly this operation (op, target, old_current,
  outcome CONFIRMED) names it with its present sha256: thaw record first, then removal (`[thaw] <record>
  removed (the cut-over record <id>); thaw record <path>`). Without one: `[resume] releases\<target> is
  current, but its store generation <generation> stays frozen (<record>): no cut-over record of this <op>
  names that freeze record. Run -Resume to decide.`
- **Nothing pending:** the fence on `current`; if the current generation is frozen (`[resume] the current
  store generation <generation> is frozen (<record>)`): a cut-over record of the journal's last operation
  whose target is current, naming the present freeze record, thaws it; otherwise frozen integrity decides —
  PROVEN thaws (`[resume] integrity proven: …`); DIFFER (`[resume] INTEGRITY WARNING: …`) and NOT_PROVEN
  (`[resume] integrity not proven for …`) list the differences and ask `y/n` (`y`/`yes`, any case, thaws;
  anything else: `[resume] <generation> stays frozen (<record>)`). Then `[resume] nothing left to finish`.
- Every thaw is recorded before the freeze record is removed:
  `release-ops\thaw-<yyyyMMddTHHmmssZ>-thaw-<8 hex>.json` = `{thaw_id, generation, freeze_record,
  freeze_sha256, decision, detail, at}` (decision: the cut-over record, `integrity proven` or `y`).
- **A handed-over ProdRoot** (`release-ops\handover\handover.json` present) is never thawed here: both
  thaws refuse (exit 2) naming the record; only `handover -Revoke` ends the handover.

### Standalone cut-over

Every `switch-back` and every `activate` without `-ReleaseLock`: own lock, and a target with stores to
return to.

- **Target requirement** (before the fence; exit 2): a capable target needs a valid generation **and** its
  freeze record (`… has no freeze record (<record>): it was never active and left`); a pre-generation
  target needs the four base `<role>.db` **and** `base.json` (`… it was never left by a capable
  release`). A capable tree whose `tools\release` is gone counts as capable when its
  `generations\<id>\generation.json` exists. A release that was never current therefore goes live only
  through the release flow — or, at a new root without `current`, by an adoption.
- **After the fence**, in order:
  1. **FREEZE of the side being left** (current's generation or the base layout), as found: no fold, no
     at-rest check (a `-wal` with content or a recovery marker is recorded as is); a file held for writing
     ends it. `[freeze] the generation being left, <generation> (<dir>): <n> file(s) held read-only and
     hashed as found; record <record>`.
  2. **`[target]`** — the target's frozen integrity: PROVEN → `[target] integrity proven: every file of
     <generation> equals its freeze record`; DIFFER / NOT_PROVEN list the differences and ask `[target]
     switch to releases\<id> anyway? y/yes continues, anything else cancels`.
  3. **`[data]`** — every `<role>.db` and Access pending payload that differs between the side being left
     (as frozen) and the target, or exists on one side only (unreadable = "not verifiable"): `[data]
     POTENTIAL DATA LOSS: what <generation> holds and releases\<id> will not see:` one line per file, then
     `[data] accept the potential data loss and switch to releases\<id>? y/yes continues, anything else
     cancels`; with none, `[data] no store and no pending payload differs between the two generations`.
  4. **Cut-over record** `release-ops\cutover-<yyyyMMddTHHmmssZ>-<op>-<8 hex>.json`, durable before the
     journal intent (`[record] <path>`): `record_id`, `operation`, `target`, `old_current`, `left
     {generation, freeze_record, files}`, `target_side {generation, freeze_record, freeze_sha256, files}`,
     `potential_data_loss`, `answers {integrity, data_loss}`, `outcome` (CONFIRMED | DECLINED),
     `written_at` — the durable consent a resume thaws on.
  5. Journal and re-point; then **`[thaw]`** of the target (`[thaw] <record> removed: releases\<id> opens
     its stores again`), then the handles on the side left released; the side left stays frozen.
- **Declined** (either question): record written with DECLINED, then exit 2 (`…; nothing was switched,
  the generation being left is thawed again`): its freeze record removed, handles released. A file held
  for writing (or unopenable) at step 1: exit 2, `<tool>: refused: the generation being left,
  <generation>, cannot be frozen: …; nothing was changed`, freeze record removed, no cut-over record.

## Handover and adoption

```powershell
pwsh -NoProfile -File tools\release\handover.ps1 -ProdRoot <A>
pwsh -NoProfile -File tools\release\handover.ps1 -ProdRoot <A> -Verify [-ReleaseLock <token>]
pwsh -NoProfile -File tools\release\handover.ps1 -ProdRoot <A> -Revoke
pwsh -NoProfile -File tools\release\activate.ps1 -Tag <id> -ProdRoot <X> -AdoptFrom <A> [-CheckOnly | -Cancel | -Resume]
```

Production moves from root A to a new root X without a release. SA = A's state root, Y = X's state root
(each `paths.data_dir` of the root's `instance\runtime.local.json`). A hands over its current store
generation (frozen, `current` unmoved); the operator copies it to Y; X adopts it: A and SA are renamed to
A' = `<A>.relocated-<handover_id>` and SA' = `<SA>.relocated-<handover_id>` (same parent), then a first
cut-over at X makes `releases\<id>` current. This is the only way a root without `current` takes
production over: `release` refuses it (prepare step 1) and a standalone `activate` refuses a target that
was never current.

`-ProdRoot` is mandatory and absolute in both tools; `-Tag` (alias `-ReleaseId`) a safe release name;
`-CheckOnly`, `-Cancel`, `-Resume` exclude each other. Both refuse a tool tree not capable of store
generations (`handover -Verify` excepted). PL authorization: the PL types the token at the console;
anything else, an empty line or end of input refuses (exit 2) before the change it guards.

| Command | Typed token | Exit |
|---|---|---|
| `handover` | `handover <current id>` | 0 handed over · 1 failed (a FREEZE failing after its record was written leaves that incomplete record and no handover record: `-Revoke` thaws it) · 2 refused, nothing changed |
| `handover -Verify` | — | 0 `[verify] PASS: …` · 2 refused · 1 failed; writes nothing (its own lock aside) |
| `handover -Revoke` | `revoke <generation>` | 0 · 1 · 2 |
| `activate -AdoptFrom` | `adopt <handover_id>` (again on a continuation) | 0 `ADOPTED: …` · 1 failed: the second rename failed and renaming A' back failed too (only `-Cancel` ends it), or a failure after the commit point (`FAILED after the commit point`; only `-Resume` finishes it) · 2 refused — nothing changed before #9; from #9 on, what earlier steps wrote stays (claim, pending record, renames) and the message names the way on |
| `… -CheckOnly` | — | 0 `CHECK PASSED` · 1 · 2; nothing written but the two locks |
| `… -Cancel` | `cancel <handover_id>` | 0 `CANCELLED: …` · 1 · 2 |
| `… -Resume` | — | 0 · 1 · 2 |

**handover** (default), under A's `release.lock` (op `activate`; attempt id = handover id
`<yyyyMMddTHHmmssZ>-handover-<8 hex>`): refused when A's journal is pending (`a handover never finishes a
cut-over; finish it with activate -Resume first`), `current` is missing, not capable or its generation
not valid and COMPLETE, the handover record exists, the current generation already has a freeze record,
or the fence on `current` fails. Then the PL's `handover <current id>`; every store folded by the current
release's own `checkpoint_wal` on its interpreter (a store not folded completely refuses before any
record); the FREEZE of the current generation as the flow freezes (at rest required; operation `{kind
cutover, id <handover id>}`); then the handover record, durably. No journal, pointer change or thaw:
`current` stays and its generation stays frozen until adopted or revoked.

**-Verify** writes nothing. The lock is the caller's (`-ReleaseLock <token>`) or taken and released here.
PASS only when the handover record is valid and names the present state root, `current`, generation and
commit; the freeze record is present with the recorded sha256; frozen integrity PROVEN; the fence on
`current` passes; the manifest holds as an exact set (every file unchanged, none added under its trees,
no path twice, no reparse point).

**-Revoke**: the lock; the fence; refused while `claim.json` exists (`an adoption has started at another
root`). A record, if any, must name the present state root, `current`, generation and commit. No y/n
question: DIFFER or NOT_PROVEN refuses.

| Found | After `revoke <generation>` |
|---|---|
| handover record, its freeze record with the recorded sha256, PROVEN | thaw record first, freeze record removed; the handover record moved to `release-ops\handover\archive\<handover_id>-revoked.json` |
| handover record, freeze record gone | the record archived only |
| handover record, a freeze record with another sha256 | refused (`not its freeze`) |
| no handover record; an incomplete freeze record of the current generation whose operation id is a handover id | thawed (a FREEZE that failed before the handover record) |
| no handover record; such a freeze record, complete | thawed only on PROVEN |
| none of these | refused, `nothing to revoke` |

**Records** (every write durable: temp beside it, flushed, renamed; an existing archive entry refuses):

| Record | Path | Written / ended by | Content |
|---|---|---|---|
| handover record | `<A>\release-ops\handover\handover.json` | `handover`; archived by `-Revoke`; an adoption leaves it | kind `gepetto.production-handover`, `schema_version` 1, `handover_id`, `prod_root`, `state_root`, `generation`, `commit`, `current`, `freeze_sha256`, `created_at`, `manifest [{path, bytes, sha256}]` — relative to SA: the productive marker, the generation's `generation.json`, `deployment_targets.yaml` if present, every file under `assessment\inputs`, `assessment\derived` and `release\` if present (a reparse point refuses) |
| its freeze record | `<A>\release-ops\generation-frozen\<generation>.json` | the handover's FREEZE; removed by `-Revoke` after its thaw record; an adoption leaves it | freeze record v1 |
| claim | `<A>\release-ops\handover\claim.json` | adoption #9; archived by `-Cancel` as `archive\<handover_id>-claim-<created_at, letters and digits only>-cancelled.json`; an adoption leaves it (at A') | kind `gepetto.production-claim`, `schema_version` 1, `handover_id`, `target_prod_root`, `target_state_root`, `created_at` |
| pending record | `<X>\release-ops\handover\pending.json` | adoption #9; removed by `-Cancel`; archived by #14 as `archive\<handover_id>-pending-adopted.json` | kind `gepetto.production-adoption`, `schema_version` 1, `handover_id`, `source_prod_root`, `source_state_root`, `target_prod_root`, `target_state_root`, `relocated_prod_root` (exactly `<source_prod_root>.relocated-<handover_id>`), `relocated_state_root` (likewise), `generation`, `commit`, `freeze_sha256`, `freeze_record` (its text), `manifest`, `created_at` — exactly these keys |
| cut-over record | `<X>\release-ops\cutover-<yyyyMMddTHHmmssZ>-activate-<8 hex>.json` | adoption #14, once | the standalone record's keys with `old_current` and `left` null, `target_side {generation, state_root, freeze_record null, freeze_sha256 null, files}`, `potential_data_loss` empty, `answers {adopt: confirmed}`, outcome CONFIRMED, plus `adopted_from {prod_root, state_root, relocated_prod_root, relocated_state_root, handover_id, freeze_sha256}` |

Receipt readers list `release-ops\` without recursing: nothing under `handover\` is a receipt.

**The sequence.**

1. **Handover** at A (above): A's services stopped (the fence), its current generation frozen.
2. **Copy** — no tool does it: `<SA>\generations\<generation>` and every manifest file to the same
   relative paths under Y; X holds `releases\<id>` of A's current commit (materialized with `-ProdRoot
   <X>`) and its own `instance\`.
3. **Check**: `activate -AdoptFrom … -CheckOnly` (steps A1–#7).
4. **Adoption**: `activate -AdoptFrom …`, run from a tool tree outside A and SA:

| Step | Proves or changes |
|---|---|
| A1 | before any lock: A, SA, X and Y pairwise disjoint as physical paths (reparse points followed, long names); a renamed root is held by its present name A' (SA'). SA, A' and SA' come from X's pending record of A, or X's cut-over record of an adoption of A; otherwise SA from A's instance (no root at A then refuses) |
| #1 | X's lock, then A's |
| #2 | Y: its own valid productive marker; no base `<role>.db`; under `generations\` only `<id>`, valid and COMPLETE for X's tree |
| #3 | X holds the release and nothing else: no `current`, `previous` or journal, no top-level file in `release-ops\`, nothing under `generation-frozen\`, under `releases\` only `<id>`, capable, `rehearsal` false; under `release-ops\handover\` only its own pending record |
| #4 | A bound to this adoption: `current` = `<id>` with X's commit; journal settled; handover record valid and naming the present state; freeze record with the recorded sha256; no claim, or this adoption's; a pending record at X equal in every field to what this run writes |
| #5 | `handover -Verify -ReleaseLock` of A's own current tree (`<A>\releases\<id>\tools\release\handover.ps1`) as a direct child under A's lock: exit 0 |
| #6 | at X: the cut-over preconditions of `releases\<id>` and the fence (no `current`: probes on this tool's tree), Y's generation free; no `<X>\instance\*.json` and no machine file X's instance names contains A, SA, A' or SA' (as given, `\\` or `/`, case ignored) |
| #7 | Y's generation PROVEN against A's freeze record; the manifest an exact set at Y; A' and SA' do not exist; A and SA each their own physical path (renaming a junction would leave the tree reachable) and neither around the running tool tree |
| #8 | the PL's `adopt <handover_id>` after a summary of A, X, Y and the handover |
| #9 | A's claim, then X's pending record, each durable (kept when #4 proved them this adoption's): `[adopt] PREPARED` |
| #10 | #5 again; the process check; A's lock released |
| #11 | A renamed to A', then SA to SA' (one rename each, no retry). A failed rename refuses naming the root (an open handle under it blocks it: `nothing was renamed`); when the second fails, A' is renamed back at once; if that fails too, exit 1 naming both paths. SA is never left under its old name without A |
| #12 | A and SA absent; A' and SA' present, A' carrying this adoption's claim and its handover record; the process check again, on all four names |
| #13 | #2; X's release still names the pending record's commit, `rehearsal` false; #6; #7 against the freeze record and handover manifest at A', each equal to the copy in the pending record |
| #14 | A and SA still absent, directly before the journal intent at X (`activate → <id>`, old current none): **the commit point**; `current` (no `previous`); the cut-over record; journal done; the pending record archived. `ADOPTED: <X> runs releases\<id> on <Y>, adopted from <A> (handover <id>)` and the start hint. Never a freeze record at X; nothing is started |

The process check (#10, #12): no process of this account of the root-reaching kinds whose image path or
command line names A, SA, A' or SA' (this run's own process tree aside); one of those kinds whose
command line cannot be read refuses too (*Known limits*).

**Re-runs.** Every run but `-Cancel` first holds the present X and Y physically to the
`target_prod_root` / `target_state_root` of a pending record of A (`was written for another target`); a
pending record that changed while the run waited for X's lock refuses. Then, under X's lock:

| Found | Runs |
|---|---|
| an old path beside its renamed counterpart (A and A', or SA and SA') | every run refuses, `-Cancel` and `-Resume` included (`exists beside …, its renamed counterpart`); nothing changed |
| a journal at X | only `-Resume` continues, X's lock only: journal `activate → <id>` with no old current; #12; pending journal: the resumable-journal check and #13, then the rest of #14; done journal: `current` = `<id>`, no `previous`, then a missing cut-over record written and an unarchived pending record archived. Every other mode, `-CheckOnly` included, refused naming `-Resume`. Without a pending record: a done journal with this adoption's cut-over record answers `nothing left to finish` on `-Resume` (refused while A or SA exists again); anything else refuses (`the target root is not empty`) |
| no pending record of A, or A and SA present (A', SA' absent) | from #1 with every check and both locks; claim and pending record kept when #4 proves them this adoption's |
| A and SA absent, A' and SA' present | the continuation, X's lock only: #3, the PL's `adopt <handover_id>` again, then #12, #13, #14. `-CheckOnly` refuses |
| any other layout (only A renamed) | refused; only `-Cancel` ends it |

`-Resume` with no journal at X refuses (`nothing to resume`).

**-Cancel**: X's lock; refused when X has a journal at any step, an old path exists beside its renamed
counterpart, or the pending record adopts another root. The handover id comes from the pending record,
else A's claim; neither → `nothing to cancel`. A claim of another adoption refuses. Then `cancel
<handover_id>`; SA' renamed back to SA, then A' to A, each only if renamed and its old name absent (a root
under neither name refuses before the question); a failed rename back refuses and keeps the pending
record (`-Cancel` again continues). Then A's lock, pending record removed, claim archived, lock released:
`CANCELLED: <A> is handed over again` (`-Revoke` works again). Never overwrites.

**Refusals in force.** At a handed-over root (`handover.json` present):

- `release`: prepare refuses before anything is read or written, naming the record and `handover -Revoke`.
- a standalone `activate` / `switch-back`: after the fence the FREEZE of the side being left refuses (`the
  generation being left, <generation>, cannot be frozen: … is already frozen …; nothing was changed`).
- `-Resume` with nothing pending: the fence, then refused (no thaw); the flow's end before SWITCH never
  thaws it either.
- `handover` again: refused. `-Revoke` while `claim.json` exists: refused.

At a prepared target (`pending.json` present): `activate -Tag <id>` without `-AdoptFrom` refuses (`this
ProdRoot is PREPARED for an adoption …: only activate -AdoptFrom continues or cancels it`); a pending
journal is finished only by the adoption's `-Resume`; `release`: prepare step 1 (no `current`);
`switch-back`: no `previous`; a plain `activate -Resume` with no journal runs the fence and changes
nothing.

**What no verb does.** Nothing takes an adoption back once its journal intent is written (`-Cancel`
refuses any journal at X). A and SA stay renamed: no verb renames them back or removes A'/SA'; A' keeps
A's handover record, claim and freeze record; junctions under A' dangle; A's
`instance\runtime.local.json` still names SA. No tool copies the generation, materializes X, writes X's
instance or starts a service.

### Known limits

- **The process check** sees only images of its kinds (`python*`, `pwsh` / `powershell` / `cmd`,
  `caddy`, `epoptis-observer`, `tunnel-client`, `claude` / `node`, `ssh`, case ignored). Only this
  account's processes count: another owner is dropped; an unreadable owner is dropped when its command
  line is unreadable too, and stays a finding when its command line names a root. Naming is textual (A,
  SA, A' or SA' as given, either slash, case ignored, a whole path component); an 8.3 name, a path
  through a junction, a substituted or mapped drive, a relative path from a cwd inside A, and a cwd or
  handle the command line does not show are not seen. An empty command line is re-read three times; the
  finding leaves when the process ended, the pid now names a younger process (judged in its place), or
  the re-read names no root.
- **The rename** takes only the old names away: a handle opened under A or SA before #11 blocks it (a
  process whose cwd lies inside does); a process that resolved the tree earlier is what the process check
  looks for. After the adoption nothing watches the old names (A' still has an
  `instance\runtime.local.json` naming SA: anything started from A' may re-create SA).
- **States only manual recovery ends** (journal, pointers and records stay):
  - an old path re-created beside its renamed counterpart while pending: every run refuses; move the
    re-created path away by hand, then re-run;
  - the pending record removed by hand after #11: a run refuses (`no AdoptFrom root at …`); rename A' and
    SA' back by hand, then `-Cancel`;
  - A' or SA' removed or renamed by hand while pending: `-Cancel` refuses (`neither … nor … exists`), a
    re-run refuses, `-Resume` refuses at #12.

## release: the host entry

```powershell
<ProdRoot>\os.cmd release <tag> --source <absolute path of the source worktree>
```

The forwarder routes a leading `release` / `"release"` (any case) to
`current\tools\release\release-entry.ps1` under `pwsh -NoProfile -File` (PowerShell 7 on `PATH`), with
`-ProdRoot <its own directory>` first and the rest of the line as typed. The entry has no param block: it
reads its arguments itself (`<tag> --source <path>`, any order), refuses a typed `-ProdRoot`, and takes
nothing from the cwd or environment. The leading `-ProdRoot` pair is checked for shape only: it binds the
ProdRoot, it does not prove the caller. Authority is the PL at the console and the forwarder pin the
candidate checks. pwsh swallows a literal `--%`; no accepted argument is spelled that way.

Refused before any action (exit 2, `release: refused: …` on stderr, nothing on stdout): no tag, an unsafe
tag name, a second tag, no `--source` or no path after it, a second `--source`, any other argument, a
relative or missing source, a source without `.git` or without `tools\release\materialize.ps1`, a source
inside the ProdRoot, a line not starting with the `-ProdRoot <ProdRoot>` pair. Then the entry hands over
in-process to `release-prepare.ps1` beside it (`-Tag -Source -ProdRoot`; its exit code is the entry's); a
release without it refuses `this release carries no release flow yet`. The entry never materializes,
stops a service or moves a junction.

**Prepare** (`release-prepare.ps1`, the outgoing release's):

| Step | Does | Refusal (exit 2) / failure (exit 1) |
|---|---|---|
| 0 | safe tag name; a handed-over ProdRoot (`release-ops\handover\handover.json`); the production root guard (*Rehearsal mode*) — before anything is read or written | refusal |
| 1 | `current` and its absolute `releases\<id>` path (the outgoing release) | no `current` (release never creates a first `current`; a new root takes production over only by `activate -AdoptFrom`); `current` is already `<tag>`; `releases\<tag>` exists — inactive: named with its exact unseal + delete line (`icacls … /remove:d *<SID of its Deny ACE> /t` + `Remove-Item … -Recurse -Force`); the previous release: never; the outgoing release directory missing |
| 2 | `refs/tags/<tag>` → one commit in the source; prints the **local** `origin/master` tip and its age (reflog; commit date without one) — nothing is fetched | no such tag; no `origin/master`; the commit not contained in it |
| 3 | `git clone --local --no-hardlinks --no-checkout` of the source into `%TEMP%\gepetto-release-prepare-<guid>\source`, detached at the commit; a dirty source worktree does not matter | TEMP inside the source or `releases\` (2); clone not at the commit (1) |
| 4 | the clone's own `tools\release\materialize.ps1 -Tag <tag> -ProdRoot <ProdRoot>` (never `-ForceForwarder`); the clone's HEAD checked before and after | materializer refusal → 2, failure → 1 (it removes its own partial release) |
| 5 | the work dir removed on every path; a failed removal is a stderr warning, never fatal | — |
| 6 | `pwsh -NoProfile -File <ProdRoot>\releases\<tag>\tools\release\release-flow.ps1 -Tag -Commit -ProdRoot -Candidate -Outgoing`, all absolute; its exit code is the operation's | the candidate ships no flow → 2 (it stays materialized, inactive) |

Prepare never deletes a release: a candidate whose flow refuses stays in `releases\` (inactive; removing it
is the unseal + delete).

**Stages of the flow**, in order (receipt phase in capitals):

1. PREPARED — manifest, forwarder pins, the candidate's `production=False`, capability file, retention
   preview.
2. PREVIEWED — the candidate's `release-preview`; then (no phase) the candidate's fence probes, the
   emergency-proof exercise, the failed-release guard, the `stale` and `retire` lines.
3. CONFIRMED — the PL types the tag; then the lock and the writer check.
4. STOP_ISSUED → STOPPED — `<ProdRoot>\os.cmd stop` and the port/lock proof.
5. quiet proof (no phase) — the writer listing once more and the holder test of every store file.
6. SNAPSHOTTED — one `persistence snapshot` per store, verified.
7. FREEZE (no phase; `[FROZEN]`) — the outgoing generation folded, frozen and held.
8. REHEARSED — the candidate's `release-rehearse`, one y/n per required approval; then the candidate's
   `release-receipt-check` (no phase).
9. BUILDING → BUILT — the candidate's `release-build`, its build integrity and validity, then the
   outgoing generation's frozen integrity through the held handles.
10. SWITCHED — the candidate's `activate.ps1`.
11. STARTED — `<ProdRoot>\os.cmd start --release`.
12. VERIFIED — the identity; then the retirement.

**Flow, leg 1 — PREPARED** (`release-flow.ps1`, the candidate's own): `-Candidate` must be
`<ProdRoot>\releases\<tag>` and the flow must run from it; `current` must still name `-Outgoing`; the
candidate manifest names `-Tag`/`-Commit`; each release's forwarder is chosen from its listing and every
installed forwarder matches its pin (*Operator pin of `os.cmd`*); the candidate's own `state_root` on its
own interpreter reports `release | OK | … | production=False` (one file read, no store opened); the
candidate carries `store-generations.v1` (else `… this flow migrates no store in place; nothing was
stopped`). It prints `[PREPARED]` with tag, commit, candidate, current (and the outgoing path), previous,
the `prunes` lines and per store a `kept` line (*Stop-state snapshots*).

**Invariant until SWITCH.** Only the **outgoing** release's code, on its own interpreter (`-I`, its root
first on `sys.path`, `<PREFIX>INSTANCE_DIR=<ProdRoot>\instance`), opens live productive stores. The
candidate's code (the same way, on its own `.venv`, a direct child of the flow's pwsh) may read the
verified snapshots as files, work on copies outside the productive state root, and read release trees
and local input files; it writes no productive store and triggers no device action before SWITCH, except
its own `release-build` into its new generation. The flow is the only writer of the receipt.

**Flow, preview — PREVIEWED**: the candidate's `python -m <package>.persistence release-preview
--outgoing-root <outgoing> --instance-dir <ProdRoot>\instance` (classes and lines:
`os_organism/persistence/FACT_SHEET.md`, "Release preview, rehearsal and receipt check"). Lines echoed
as `    | …`, the JSON result kept as observation `release preview`. Exit 1 (BLOCK) or 3 (refused) →
BLOCKED (2), nothing stopped; any other exit or no JSON → FAILED (1). Exit 0 prints `[PREVIEWED] <n>
WARN, <n> INFO, no BLOCK; changes expected: <bool>`. An introduced client without its own role in the
candidate's `authz_manifest.json` is a preview WARN (`AUTHZ_ROLE_MISSING … (BLOCK in the rehearsal if
production needs the ADD)`); the rehearsal refuses it only for an ID production lacks (an ADD).

**Flow, the candidate's own fence probes** (after PREVIEWED, before the confirmation): the fence's
port/lock proof (`$SERVICES_SNIPPET`) and store listing (`$STORES_SNIPPET`) run on the **candidate's**
code exactly as the fence runs them (`Read-FenceJson`: its interpreter, `-I -B`, the candidate first on
`sys.path`, the instance dir). Neither opens a store or acts on a device. The step passes when both run
and answer well-formed (service ports, the lock path, an absolute store path per role) and the port
observation was made; listeners and the lock are production's and not judged. Anything else → BLOCKED
(2), `release: refused: the candidate's probe <the port/lock proof | the store listing> …; nothing was
stopped`. A pass prints keys and counts only (`[probes] releases\<tag> answers its fence probes: …`), and
the observation `candidate probes before the stop` binds `release_id`, `read_at`, `services` (key →
port), `lifecycle_lock`, `stores` (role → `{db, sidecars}`), `sidecar_rule`, `port_observation` — what
the way back reads as data. It proves this code answered before the stop, not that it still runs after
the cut-over. Then the emergency proof is exercised, then the failed-release guard judges the candidate;
either failing is BLOCKED (2) before the stop.

**Flow, leg 2 — from the confirmation to SWITCHED.**

| Step | Does | Ends with |
|---|---|---|
| confirm | PREPARED listed every restore point retention will delete (`prunes`); the question also names a stale candidate generation to remove, a stale `base.json` to replace and the `retire` count; the PL types the tag, or exactly `<tag> prune` when `prunes` is not empty | anything else or end of input → CANCELLED (2), nothing changed |
| lock | `<ProdRoot>\release.lock` created exclusively, `{pid, op, tag, host, started_at, token, attempt_id}` — `pid` the flow's pwsh, `op` `release`, `token` the one handed to `activate -ReleaseLock`, `attempt_id` the receipt name (the key set persistence's release admission reads); removed on every end | an existing lock → refusal (2) naming its holder; the PL deletes it after checking |
| writers | process table: every MCP adapter (`adapters.mcp_adapter`, `gepetto-mcp`, `gepetto.cmd mcp`, `os-mcp.cmd`, `os.cmd mcp` — the os names after a separator, quote or blank; the legacy shapes stay because v1-layout trees and old client configurations still produce them) and tunnel (`tunnel-client`, `start_chatgpt_mcp`) is a writer — bound or not — unless it, or its nearest ancestor that names any root (`<root>\.venv\`, `\Gepetto\bin\`, `\tools\OpenAITunnelclient\`, `\gepetto[-mcp].cmd`, `\bin\os[-mcp].cmd`, `\os.cmd`), names only provably **different** roots: a git checkout, or a release / ProdRoot none of whose `release.json` is this ProdRoot's (content compared, so a path alias still counts). An unreadable command line, missing parent or reused pid ends the walk unproven. **Any** `python*.exe` / `tunnel-client.exe` with an unreadable command line is unknown unless exited. Listed, **never ended** — a tunnel line shows `taskkill /PID <pid> /T /F` for the PL; Enter re-checks, 3 checks | `abort` / end of input → CANCELLED (2); still listed after 3, or the process table unreadable → BLOCKED (2) |
| stop | `"<ProdRoot>\os.cmd" stop` with the outgoing root as cwd, then the port/lock proof on the outgoing code (a port observation not made is no proof). Exit 3: `MainHost stop returned exit 3: the Observer was not stopped (MainHost stopped the other services only); nothing was snapshotted or switched -- close the Observer's pane, then run the release again` | non-zero exit or proof failed → FAILED_AFTER_STOP (1), services ATTEMPTED |
| quiet | immediately before the first snapshot: the writer listing again (no prompt, no retry), then every DbSpec file and its `-wal`/`-shm`/`-journal` opened exclusively (no SQLite connection, no WAL fold): FREE / HELD (sharing or lock violation) / ABSENT (sidecars only) / UNKNOWN (any other error). Side-effect free; persistence's own holder probe (in `restore`) is side-effect free on Windows only | `BLOCKED: a writer appeared after the stop: …` or `BLOCKED: not provably free: …` → FAILED_AFTER_STOP (1), no snapshot |
| snapshot | before **each** one the prune lists are re-read and must equal the confirmed ones; then `persistence snapshot --db <name>`, `PRAGMA integrity_check` (read-only) + sha256; the snapshot stays where the producer wrote it and goes into the receipt | a moved prune list or a failure → 1, no further snapshot or deletion, no cut-over |
| freeze | the outgoing generation (capable outgoing: its own `generations\<id>`, where its stores must lie; pre-generation: the base layout, record `base.json`) folded by the outgoing release's own code (`checkpoint_wal` of every store), then frozen: record written, every file held read-only until the cut-over call, at rest proven — a `-wal` with content, a `-journal`, a `recovery_breaker.*.json` or a `panic_recovery.*.marker` ends it, no remedy tried — record completed; the receipt's `generation` block binds its sha256. `[FROZEN] <generation> (<dir>): <n> file(s) held read-only, record <record> (sha256 …)`. A stale `base.json` is named before the confirmation and replaced | a store not folded, not at rest, a file held for writing, or a freeze record already present (`… is already frozen (…); this attempt froze nothing and removes nothing`) → FAILED_AFTER_STOP (1) (*The end of an attempt before SWITCH*) |
| rehearse | `release-rehearse --receipt <receipt> --outgoing-root <outgoing> --scratch-dir <scratch> --instance-dir <ProdRoot>\instance`; `<scratch>` = `%TEMP%\gepetto-release-rehearse-<attempt_id>`, fresh, refused inside the ProdRoot or the state root, removed afterwards (failure = stderr warning). Observation `final rehearsal`. **NO-CHANGE** → `rehearsals` empty; **PASS** → the returned `rehearsals` into the receipt; **APPROVAL_REQUIRED** → per approval its text and one question: `y`/`yes`, any case, approves; anything else declines (observation `PL approval <n>/<N>`); after the last approval, entries into `approvals` and rehearsals into `rehearsals` | exit 1 (BLOCK) or 3 (refused) → FAILED_AFTER_STOP (1); a declined approval → CANCELLED (2), nothing written; both: no cut-over, services STOPPED on the unchanged release; other exit or no JSON → FAILED_AFTER_STOP |
| receipt check | `release-receipt-check --receipt <receipt> --rehearsal-result <file>` (the rehearsal's last JSON line, in `%TEMP%\gepetto-release-check-<attempt_id>`, removed afterwards): every record in the written receipt still matches its `record_digest`, and `rehearsals`/`approvals` equal the rehearsal's result as canonical JSON. Observation `receipt check` | exit 1 (mismatch) or 3 (refused) → FAILED_AFTER_STOP (1) |
| build | a stale generation of this id an earlier attempt left (BUILDING, or COMPLETE but never activated; named `stale` before the confirmation; refused before the stop when its `generation.json` does not prove it) removed first; phase BUILDING; the candidate's `release-build --release-lock <token>` (direct child of the flow's pwsh, lines echoed) builds `<state root>\generations\<tag>` from the frozen outgoing generation (`os_organism/persistence/FACT_SHEET.md`, "Release migration"); the candidate's `store_generation` judges build integrity and validity; phase BUILT (`[BUILT] <dir> is COMPLETE; its build integrity and validity hold`, receipt `generation.candidate`); then the outgoing generation's frozen integrity through the held handles (`[build] the outgoing generation <generation> still equals its freeze record (hashed through the held handles)`) | a refusal, failed step, integrity or validity problem, or a changed outgoing file (`the outgoing generation <generation> changed while frozen: …`) → FAILED_AFTER_STOP (1); no cut-over; the generation stays for the next attempt to remove |
| cut-over | handles released, then `releases\<tag>\tools\release\activate.ps1 -Tag -Commit -ProdRoot -ReleaseLock` by absolute path, candidate as cwd: target check, fence (with the target generation), journaled re-point; then the flow proves current = candidate, previous = outgoing, journal `activate → <tag>` `done`, and the port/lock proof again. The outgoing generation stays frozen: its freeze record is what a way back needs | activate refused or failed, or anything unproven → 1; the end block shows the pointers as they are |

Retention: `snapshot` keeps the newest 10 `manual` snapshots per DB; the 11th **deletes the oldest
manual restore point**. `auto`, `pre_migration` and `pre_restore` each prune only themselves, at 10.

**Stop-state snapshots.** Ordinary `manual` snapshots of the outgoing stores, left under the store's
`snapshots\`, frozen with the outgoing generation; ordinary manual retention applies, and nothing reads
them by receipt afterwards. Named `<store>.<yyyyMMddTHHmmssZ>.v<n>.manual.snapshot.db` (UTC); the end
block, `snapshot` lines and receipt `snapshots` name each path. PREPARED's `kept <store>: <n> release
restore point(s), <bytes> bytes (…)` counts the `release_*` snapshots earlier releases left (one per tag,
never pruned by retention; removed only with the base layout's `snapshots\` at *Retirement*).

**The end of an attempt before SWITCH.** An attempt that froze the outgoing generation and ends before
the cut-over call releases the handles and compares: PROVEN → `freeze     integrity proven: …`, thawed
(`freeze     thawed: <record> removed`); DIFFER (`freeze     INTEGRITY WARNING: …`, `differs` lines) and
NOT_PROVEN (`freeze     integrity not proven …`, `unproven` lines) ask `[freeze] thaw the outgoing
generation <generation> anyway (remove <record>)? y/yes thaws, anything else keeps it frozen`. A
handed-over ProdRoot is never thawed here. Without a thaw (and after a cut-over call that left `current`
unchanged, which asks nothing) the end block prints no start: `frozen     the outgoing generation
<generation> stays frozen (<record>); no restart before it is thawed` and `thaw       pwsh -NoProfile
-File "<candidate>\tools\release\activate.ps1" -Resume -ProdRoot "<ProdRoot>"` (*Resume and thaw*).
Observation `outgoing generation at the end`.

**Retirement** (after VERIFIED). Before the confirmation the flow lists `retire <kind> <path>` lines and
the confirmation names their count; no second prompt:

- the tree (`releases\<id>`), generation (`generations\<id>`) and freeze record of every release that is
  neither the candidate (new `current`) nor the outgoing release (new `previous`) — a pre-generation tree
  without generation or record only when the outgoing release is capable;
- when the outgoing release is capable: every base-store entry of the four role directories (`<role>.db`
  and sidecars, `snapshots\`, `registry\backups\`, `access\pending_payloads\`, `recovery_breaker.*.json`,
  `panic_recovery.*.marker`) and `base.json`;
- never `current`, `previous`, a shared role, the binding file, the marker or anything outside that list.

A generation is listed `(was active after its build: its later writes exist nowhere else)` when it has a
freeze record or a readable receipt names its release as candidate at `SWITCHED` or later; an item an
earlier attempt could not remove is listed `(left RETENTION_PENDING by <attempt>)`. Immediately before
removing, the flow re-validates its lock, current = candidate, previous = outgoing, the start verdict
READY or DEGRADED_USABLE, and the recomputed list equal to the confirmed one, identities included (NTFS
file id, creation time, manifest's or generation record's sha256 for a directory; times, size, sha256 for
a file); any mismatch removes nothing. Per item: it must lie where its kind lives and hold no reparse
point, else skipped; a tree is unsealed and removed, the rest removed recursively; an item that cannot be
removed stays (no process ended, no retry). Outcome in receipt `generation.retire` (`state` NONE | DONE |
RETENTION_PENDING, `removed`, `remaining`, `reasons`) and `[retire]` lines; RETENTION_PENDING (`[retire]
RETENTION_PENDING: <n> item(s) stay; the next release lists them (the release itself succeeded)`) does
not change the outcome.

### The way back

After any end between the cut-over and a proven start the end block prints `stores     unchanged:
releases\<tag> runs on its own store generation; the outgoing generation <id> stays as it was frozen` and
the attended way back, numbered, with paths and flags (`way back   in the production operator shell
(tools\release\README.md, The way back; $GP = "<ProdRoot>\current\.venv\Scripts\python.exe")`); nothing
is restored. The flow restarts, retries and switches back nothing. Run in the production operator shell
(*Golden Path entries*); after the switch-back `$GP` and `PYTHONPATH` resolve to the outgoing release:

| End | Printed, in this order |
|---|---|
| services STOPPED (no start issued) | 1 `pwsh -NoProfile -File "<candidate>\tools\release\switch-back.ps1" -ProdRoot "<ProdRoot>"`; 2 `& $GP -m <package>.persistence status`; 3 `& $GP -m <package>.persistence preflight --dry-run`; 4 `& "<ProdRoot>\os.cmd" start --release` |
| a start was issued (a failed start, an unproven identity) | **option A**: diagnose, then `& "<ProdRoot>\os.cmd" stop` and `& "<ProdRoot>\os.cmd" start --release` of the new release again; **option B**: `& "<ProdRoot>\os.cmd" stop`, then the four steps above. Never a lone switch-back |

`<package>` is the outgoing release's. The switch-back is a standalone cut-over: its target, the outgoing
release, has the freeze record (or `base.json`) from this attempt's FREEZE; the candidate's generation
is frozen as found, `[target]` compares the outgoing generation with its freeze record, `[data]` lists
what the candidate's generation holds that the outgoing one will not see, `[thaw]` reopens the outgoing
generation. When the candidate's probes do not run, its emergency proof applies. Printed notes: (1) `if
the candidate tree's switch-back cannot run, the outgoing tree's: pwsh -NoProfile -File
"<outgoing>\tools\release\switch-back.ps1" -ProdRoot "<ProdRoot>"` — for when the candidate's scripts or
Python are gone (the candidate still counts as capable by `generations\<tag>\generation.json`, its probes
open the emergency proof, the target's manifest is read on the target's interpreter; a pre-generation
outgoing tree's switch-back is the older tool of *Supported tool trees*); (2) after the way back
`previous` names the failed release, which is not a safe fallback; the next attempt takes a new tag.
`preflight --dry-run` must show `action=none` for every boot-gated store; any other action: start
nothing, take it to the PL. Every printed line runs as printed (`test_release_activate.py` executes them
on scratch ProdRoots). The commands also go into receipt `manual_actions` (`way back <n>: …`, `option A:
…`).

**Flow, leg 4 — start and verify, once.** `"<ProdRoot>\os.cmd" start --release` with the candidate root
as cwd; its output shown and kept. Its exit is the MainHost verdict (0 READY, 3 DEGRADED_USABLE, anything
else failed) and the evidence for the services — preflight, profile reconcile and startup evidence ran
inside it. A planned snapshot/seed restore is never run unattended: the start stops with `<db> | REFUSED
| …` and `recovery: python -m <package>.persistence recover --db <db>`, which the flow picks out. Then
the candidate's own `state_root` on its own interpreter must report the expected tag @ commit with
`production=True`. The state root is resolved first: an unreadable or missing manifest, an unresolvable
state root or a probe that does not run is **no answer**; a resolved root makes `production=False` an
answer. Optional runtimes intentionally OFF are part of the MainHost verdict, never a failure.

| Outcome | When | Exit |
|---|---|---|
| PASS | READY + expected tag @ commit + `production=True`, receipt written | 0 |
| DEGRADED | DEGRADED_USABLE + expected identity; or PASS whose receipt write failed | 3 |
| INCOMPLETE | READY or DEGRADED_USABLE, the identity unanswerable | 3 |
| FAILED | a workflow failure before the stop was issued | 1 |
| FAILED_AFTER_STOP | any failure once the stop was issued: a failed FREEZE, a blocking or refused final rehearsal, a failed receipt check, a failed or refused build, a failed start, an identity naming another tag or commit, `production=False` | 1 |
| BLOCKED / CANCELLED | refused (a blocking preview included) / not confirmed or aborted: nothing changed; or CANCELLED after the stop by a declined approval: services stopped on the unchanged release, nothing switched | 2 |

Every end prints the services state — `NOT_RUN`, `ATTEMPTED` (stop issued, not proven), `STOPPED` (exit
0 and port/lock proof), `READY` / `DEGRADED_USABLE` (started), `START_FAILED` — the snapshots, any
`refused` and `recovery` lines, and the commands true for the pointers read from disk at that moment:

| Pointers at the end | Printed |
|---|---|
| current unchanged | the full start of the outgoing release (`next (services are NOT started by this tool) …`) and `rerun` (a rerun of the tag needs its candidate tree removed first); while the outgoing generation stays frozen instead `frozen …` and `thaw … activate.ps1 -Resume …`, no start |
| switched, not a proven start | `current`, `previous`, `stores  unchanged: …`, the way back, and `runbook    <candidate>\tools\release\README.md   (The way back; nothing is retried automatically)` |
| switched, started, identity proven | `current`, `previous` |
| anything else | `current`, `previous`, the journal step and `resume     pwsh -NoProfile -File "<candidate>\tools\release\activate.ps1" -Resume -ProdRoot "<ProdRoot>"` |

`[reopen]` (reopen Claude Desktop and every other MCP client; start the tunnel again if it ran; `closed
for the window: …`) is printed once the window opened (lock held, PL told to close the clients) and either
the identity is proven (PASS, DEGRADED) or the stop never ran (`NOT_RUN`). Never after a stop without a
proven identity: INCOMPLETE and FAILED_AFTER_STOP print `diagnosis  expected <tag> @ <commit>,
production=True; answered …` (or the failing step) with the pointers and the way back. The reopen lines
also go into `manual_actions`.

| Diagnosis | Means | Next |
|---|---|---|
| `answered nothing (the state root does not resolve …)` | the candidate's interpreter cannot import its config (venv) or find `instance\runtime.local.json` | the way back (option B); inspect the candidate's `.venv` and the instance dir |
| `answered nothing (no release.json …` / `the manifest is unreadable …)` | the candidate tree is not a release | the way back (option B); the candidate is `previous` afterwards — the next attempt takes a new tag |
| `answered <other tag> @ <commit>` | the candidate's `release.json` no longer names what leg 1 read | the way back (option B); the running release is not the approved one |
| `production=False` | the state root resolved, but the release is a rehearsal, lies under a `.git`, is not what `<release>\..\..\current` resolves to, or holds the state root itself | the way back (option B) |
| `start --release exited <n>` with `refused` / `recovery` lines | a planned restore was refused | option A: the attended `recover --db` from the new release, then `start --release` again — or option B |

**Receipt** `<ProdRoot>\release-ops\<yyyyMMddTHHmmssZ>-<tag>-<8 hex>.json`, outside `releases\` and the
state root, rewritten atomically after each transition from the moment leg 1 bound the flow:
`attempt_id`, `tag`, `commit`, `prod_root`, `candidate`, `outgoing`, `started_at`, `confirmed_at`,
`phase` (BOUND → PREPARED → PREVIEWED → CONFIRMED → STOP_ISSUED → STOPPED → SNAPSHOTTED → REHEARSED →
BUILDING → BUILT → SWITCHED → STARTED → VERIFIED), `terminal`, `current` / `previous` (read from the
junctions at each write), `snapshots`, `last_command` (command, cwd, exit), `start` (exit, verdict,
refused, recovery), `identity` (answer, proven, problem), `generation` (`outgoing` — a release id or
`base`; `freeze_sha256`; `retire {items [{kind, path, release, identity, marked, pending_from}], state
CONFIRMED → NONE | DONE | RETENTION_PENDING, removed, remaining, reasons}`; after BUILT `candidate {id,
state COMPLETE}`), `manual_actions`, `observations` (each with `source` and `at`), and the fields
persistence's release admission reads beside `attempt_id`, `tag`, `commit`, `phase` and
`snapshots[{db, path, sha256, …}]`: `receipt_version` (`1`), `outgoing_release_id` (the outgoing
release's **directory id** under `releases\`, not a tag), `rehearsals` (`[{db, record}]` exactly as
`release-rehearse` returned them; empty for NO-CHANGE), `approvals` (entries the PL answered `y`).
Admission does not read `observations`. A receipt of this attempt, not an activation record or a
last-good marker.

**The receipt is part of the release authorization**: without a written receipt nothing switches and
nothing mutates. A failed write is a stderr warning, remembered, and stops the flow at the next boundary:

| Write failed | Stops | Outcome and end block |
|---|---|---|
| the first write, or any before the confirmation | before the confirmation is asked | FAILED (1); services `NOT_RUN` |
| after the stop, before the cut-over (STOP_ISSUED, STOPPED, each snapshot, SNAPSHOTTED, FREEZE, the rehearsal's records and approvals, REHEARSED, BUILDING, BUILT) | before the snapshots / the build / the cut-over (the rehearsal, the receipt check and the build's admission read the file) | FAILED_AFTER_STOP (1); current unchanged, its full start named — or, while the outgoing generation stays frozen, the thaw |
| after the start | — | never PASS: a PASS becomes DEGRADED (3) |

### Operator pin of `os.cmd`

`<ProdRoot>\instance\os.cmd.sha256`, written only by the PL: one ASCII line `<sha256 of
<ProdRoot>\os.cmd, 64 lowercase hex>  os.cmd` and a LF. Independent of every release; the sealed
candidate compares it with the installed forwarder before any stop or re-point (missing, malformed or
different → refusal: `no forwarder pin at …`, `… is not one line …`, `… does not match its pin …`). It
detects drift, not a same-user change of both files. The flow checks every installed forwarder of
`gepetto.cmd`, `os.cmd` against its own pin: a forwarder without its pin, or a pin without its
forwarder, refuses; `os.cmd` must be installed and pinned. A ProdRoot may still hold a retired
`gepetto.cmd` with its pin; the PL removes both together (one without the other refuses the next
release), and nothing installs it again.

Installing or replacing `<ProdRoot>\os.cmd` is a PL step, never `-ForceForwarder` and never a re-
materialization: the PL copies `tools\release\os.cmd` from the release commit's clean source tree and
writes its pin before the release; at the flow's `[confirm]`, before typing the tag, the PL checks that
`<ProdRoot>\os.cmd` equals the candidate's sealed `releases\<tag>\tools\release\os.cmd`, and cancels
(any other answer) if they differ.

```powershell
$P = '<ProdRoot>'; $S = '<source worktree at the release commit>'
git -C $S rev-parse HEAD; git -C $S status --short                    # the release commit; nothing
Copy-Item "$S\tools\release\os.cmd" "$P\os.cmd"
$h = (Get-FileHash "$P\os.cmd" -Algorithm SHA256).Hash.ToLower()
[IO.File]::WriteAllText("$P\instance\os.cmd.sha256", "$h  os.cmd`n", [Text.UTF8Encoding]::new($false))
# at the flow's [confirm], before typing the tag:
(Get-FileHash "$P\os.cmd" -Algorithm SHA256).Hash.ToLower() -ceq (Get-FileHash "$P\releases\<tag>\tools\release\os.cmd" -Algorithm SHA256).Hash.ToLower()   # True, else cancel
```

### Legacy v1.0.x break-glass (PL)

No v1.0.x release carries `bin\os.cmd`: `os.cmd` cannot reach one and the release flow refuses it on
either side. Their own tools (materialize, activate, switch-back only) lack every guard above:

| v1.0.x tool | Missing |
|---|---|
| `activate.ps1` / `switch-back.ps1` / `-Resume` | a pending journal is finished at tool start before any check: no release lock, writer listing, holder probe or re-verification of its target |
| new cut-over | only target integrity, instance, ports/lifecycle lock and interpreter |
| `gepetto.cmd start` (retired forwarder, no `--release`) | a planned `restore_snapshot` / `restore_seed` runs unattended |

Rules for a cut-over by hand:

- Run the cut-over tools of the **newest release on disk** by absolute path
  (`releases\<newest>\tools\release\activate.ps1 -ReleaseId <id> -ProdRoot <ProdRoot>`, `switch-back.ps1`,
  `activate.ps1 -Resume`); they are standalone cut-overs (a v1.0.x target needs its four base stores and
  `base.json`; a release never current is refused), their probes run on the release production last ran
  on. Never run a v1.0.x copy while `activation.json` is not `done`.
- Before: services stopped, Claude Desktop and every MCP client closed, the tunnel stopped (the fence lists,
  never ends, them), and `persistence snapshot --db <role>` per store from the outgoing `current`.
- Before a v1.0.x start: `persistence preflight --dry-run` from that release; a planned restore runs
  unattended at that start, so run it attended first (`recover --db <db>`) or do not start. The dry run
  is a plan, not a proof (no breaker counter, productive recovery authority or seed-rebuild success).

## Release lifecycle: RELEASE PENDING → PL GO / DEFER

A BL merged to master after T3 is **RELEASE PENDING**; nothing in a BL activates production. Before **PL
GO** the PL confirms a separately made, independent **external full backup** of the productive state
(`<StateRoot>` and `<ProdRoot>\instance`) with its presence, readability and provenance recorded. No tool
makes or reads it; it is not the flow's stop-state snapshots. On **PL GO** the operator runs
`<ProdRoot>\os.cmd release <tag> --source <worktree>`, then the health and post-start checks. A release
that was never current goes live only through the verb (exception: a new root without `current`, by an
adoption). On **DEFER** production stays on its current release. A failed or blocked activation is an
operational incident: no automatic rollback, recovery or restore.

**Pre-activation operator contract.** A materialized but inactive release is not production
(`is_production_root()` requires `<release>\..\..\current` to resolve to the executing release):

| When | From which code | Allowed |
|---|---|---|
| candidate materialized, `current` still the old release | the **candidate** `releases\<tag>\.venv` (`PYTHONPATH=releases\<tag>`, instance dir, neutral cwd) | `python -m <package>.persistence release-identity` — expected `release \| OK \| tag=<tag> \| … \| production=False`; inside the flow also `release-preview`, `release-rehearse`, `release-receipt-check` |
| productive DB check and snapshots before activation | the **active CURRENT** (the production operator shell) | `persistence status`, `persistence snapshot --db <role>` |
| after activation | the **new CURRENT** | `persistence status` and the post-start checks |

The candidate must not run `persistence status`, any `--dry-run` or any other store command against
`<StateRoot>`: they are refused there (`NOT_PRODUCTION_ROOT`), and they are not write-free
(`connect_read` opens the store read-write; the last close folds and deletes the `-wal`).

## Rehearsal mode

```powershell
pwsh -NoProfile -File tools\release\materialize.ps1 -Tag <tag> -Rehearsal -ReleaseId r1 -ProdRoot <rehearsal root>
```

`-Rehearsal` lets `-ReleaseId` name the directory (one tag under two names for an activate/switch-back
cycle) and writes `"rehearsal": true`. A rehearsal release boots but is never production:
`is_production_root()` answers `False`, so the boot's profile reconcile reports `NOT_PRODUCTION_ROOT`
(exit 2, startup continues) and no device is touched. The same holds for a non-rehearsal release that
`current` does not name; its pane titles read `DEV <release folder>`, not `PROD`
(`EC/bootstrap/campaign.py::instance_label_from`). `-NoSeal` is for tests only and needs `-Rehearsal`.

Rehearsal and production authority stay apart by what the target root holds, not where it is
(`release-common.ps1`). **A rehearsal release** (`Get-RehearsalTargetProblem`) is refused (exit 2,
`<tool>: refused: a rehearsal release is never materialized or activated at a root that shows production
authority: <problem>; nothing was changed`) by `materialize -Rehearsal`, by `activate` and `switch-back`
before the lock (when the target's manifest — for a pending journal its target, for `switch-back` also its
old current — reads as a rehearsal; a `done` journal names nothing) and again on the verified manifest
under the lock, and by a journal resume, when the root shows any of (an incomplete read refuses too):

| Case | The root shows |
|---|---|
| a | a release under `releases\` whose manifest says `rehearsal: false` |
| b | `current` or `previous` naming a non-rehearsal release, or present but not a junction to a readable `releases\<id>` |
| c | a release whose manifest is missing, unreadable or has no boolean `rehearsal`; an entry under `releases\` that is not a plain folder |
| d | `instance\runtime.local.json` binding a state root (`paths.data_dir`) that carries `gepetto-productive-state-root.json` (damaged or unreadable included), on the spelled or resolved physical path or any ancestor of either |
| e | `instance\runtime.local.json` present but unreadable, not JSON, or without an absolute `paths.data_dir`; `instance` not a folder |
| f | no release (no or empty `releases\`) but `activation.json` or `release-ops\handover\` |

Allowed: an absent or empty root, or one holding only valid rehearsal releases and no productive binding.

**A new production operation** (`Get-ProductionTargetProblem`) — `materialize` without `-Rehearsal`,
`release <tag>` (prepare), or `activate` of a target whose manifest does not say `rehearsal: true`,
standalone or in the flow — is refused (exit 2, `<tool>: refused: a production release is never
materialized or activated at a root that holds rehearsal releases or cannot be classified: <problem>;
nothing was changed`) when the root shows:

| Case | The root shows |
|---|---|
| a | an entry under `releases\` whose manifest (read through a junction too) says `rehearsal: true` |
| b | `current` or `previous` naming a release whose manifest says `rehearsal: true` |
| c | a release that cannot be classified (an entry under `releases\` that is not a plain folder, or without a readable manifest with a boolean `rehearsal`; `releases` itself not a plain folder), or a `current`/`previous` present but not a directory link to a release of this root with such a manifest — only at a root without positive production evidence; behind a `releases` junction the entries are still read for a, but none is evidence |

Positive production evidence only classifies the root: a manifest saying `rehearsal: false` (never the
activation target's own), or a valid productive marker (exactly `{kind, schema_version: 1}`, read without
Python) on the state root `instance\runtime.local.json` binds. A damaged, unreadable or ancestor-only
marker is no evidence (it still refuses a rehearsal). With evidence a pointer of case c is allowed here;
the activation and recovery checks (`Get-ReleaseJunction`) stay binding. `materialize` and prepare refuse
before anything is created; `activate` refuses before its own lock and before the implicit resume of a
pending journal (which stays for an explicit `-Resume`), and again under the lock on the verified
manifest right before the fence, naming what that run already changed.

Recovery is not judged by this rule: an explicit `-Resume`, `switch-back` (emergency proof included), an
adoption's `-Resume` and `-Cancel` and the resume fence run with every check they had. An adoption needs
no rule of its own (#3 and #13 check `rehearsal: false`). Inside `release <tag>` the rule runs in the
active release's prepare and again in the tag's own `materialize.ps1` and `activate.ps1` when they carry
it; returning to older release tooling restores that tooling's guarantees, no more.

## Tests

`os_organism/E3/devtools/tests/test_release_materialize.py` and `test_release_activate.py` (DevInfra Family
`dev.release_tooling`, triggered by `tools/release/**`). Scratch ProdRoots only; offline. The full chain
(`test_a_confirmed_release_stops_production_and_snapshots_every_database`: forwarder → entry → prepare →
materialize → confirm → stop → snapshots → activate → start → identity → receipt) ends PASS on a
candidate whose venv the materializer synced from its own `uv.lock` from uv's local cache (a `uv sync` of
this worktree fills it). Only the MainHost entry modules are stubs; outgoing fixture releases borrow the
suite's site-packages for the probes. Candidate and outgoing releases carry this worktree's persistence,
config, MK governance and EC registry code with their reference artifacts, so preview and final
rehearsal run for real; whole-chain cases mark the scratch state root and make the outgoing copy a
production release (`rehearsal` lives in `release.json`, outside `tree_digest`), so the real build
admission decides. Cut-over cases run on capable releases r1 and r2 whose generations real flows built
(r0 → r1 → r2); pre-generation sides keep their own cases.
