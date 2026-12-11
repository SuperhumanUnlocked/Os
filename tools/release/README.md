# tools/release — release roots

This README is the canonical FACT_SHEET for `tools/release/`.

Terms: **PL** is the person who authorizes production changes at the console (types the
confirmations and writes the operator pins); the tools and their comments use the same word.
`<package>` is the package directory of the release concerned: `os_organism`, or `Gepetto` in a
release of the older layout (*Manifest v1 / v2*, Layout); `<PREFIX>` is its environment prefix
(`OS_ORGANISM_` / `GEPETTO_`).

`materialize`, `activate` and `switch-back` turn a git tag into a sealed, self-verifying release
root and switch a production root between releases; `handover` and `activate -AdoptFrom` move
production from one root to a new one (*Handover and adoption*). They never start, stop or restart a
service and print the next command. `<ProdRoot>\<forwarder> release` is the single address of a whole
release operation: its flow stops production once, after a typed PL confirmation, and starts the
new release once. Operator entries: *Golden Path entries*; a release: *release: the host entry*; its
back-out: *The way back*; a cut-over without the verb: *Legacy v1.0.x break-glass (PL)*.

| File | Role |
|---|---|
| `materialize.ps1` | tag → `<ProdRoot>\releases\<id>\`: export, venv, bytecode, Caddy, inventory, manifest, seal, forwarder |
| `activate.ps1` | journaled cut-over `current` → `releases\<id>` (`previous` → the old current); with `-AdoptFrom` the adoption of a handed-over root |
| `switch-back.ps1` | journaled cut-over back to `previous` (current ↔ previous) |
| `handover.ps1` | hands a ProdRoot's current store generation over for an adoption at another root (frozen, `current` unmoved); `-Verify`, `-Revoke` |
| `release-common.ps1` | shared verification, release fence, journal and junction code and handover records (dot-sourced) |
| `release-entry.ps1` | host entry of `<ProdRoot>\<forwarder> release <tag> --source <worktree>`: binds ProdRoot and source, hands over to the next stage |
| `release-prepare.ps1` | the outgoing release's prepare stage: tag → approved commit → clone → the tag's own `materialize.ps1` → the candidate's flow |
| `release-flow.ps1` | the candidate's flow, run from `releases\<tag>` by absolute path: preview → confirmation → stop → snapshots → FREEZE → rehearsal → BUILD → SWITCH → start → identity → retirement (*Stages of the flow* below); receipt in `release-ops\` |
| `gepetto.cmd` | forwarder template, installed as `<ProdRoot>\gepetto.cmd`: reaches `current\Gepetto\bin\gepetto[-mcp].cmd`; the way back to a release without release-level entries |
| `os.cmd` | forwarder template (BL-205), installed as `<ProdRoot>\os.cmd`: reaches only `current\bin\os[-mcp].cmd`, the release-level entries; names no package |
| `caddy.lock` | the Caddy every release carries: `{version, url, zip_sha256, exe_sha256}` |

All of them need PowerShell 7.4+ and run without elevation. `materialize.ps1` runs
from a dev checkout (it needs git, uv and `%SystemRoot%\System32\tar.exe`) and
refuses while `tools/release` has uncommitted changes. `activate.ps1` and
`switch-back.ps1` call Python only by subprocess: the manifest reader on their own
root's interpreter (`<root>\.venv`), the fence's probes on the outgoing release's (`handover.ps1`
likewise: the fence's probes and the store fold on the current release's); every release carries them under
`releases\<id>\tools\release\`, so they also run from a release, independent of
any worktree. They run only from a tree that carries `tools\release\store-generations.v1` (every
release and checkout of this code): any other tree is refused before the lock is taken or anything is
read or changed (`the tool tree <root> is not capable of store generations …`).

**Supported tool trees.** The release tools of the trees `current` and `previous` name (the two
release trees a completed retirement keeps, *Retirement*), and the candidate's own tools inside its
release flow. A pre-generation release's own tools (no capability file, no FREEZE, no freeze record) are
used only for the return onto the base layout it ran on, which is kept while `previous` is
pre-generation; such a return leaves the base freeze record behind, which the next release's FREEZE
replaces as stale.

## Layout

```text
<ProdRoot>\
  releases\<tag>\    sealed: git-archive export + .venv + pyc + Caddy + Observer + release.json + release.files.sha256
  current  -> releases\<tag>    junction (the launch address)
  previous -> releases\<old>    junction (last known-good; absent until the first cut-over)
  instance\          runtime.local.json, client_topology.local.json, gepetto.cmd.sha256 and os.cmd.sha256 (operator pins; never in a release)
  activation.json    cut-over journal
  release.lock       held while a release tool or the release flow runs (never broken automatically)
  gepetto.cmd        forwarder of releases without bin\os.cmd (the way back to a release of the older layout)
  os.cmd             forwarder of releases that carry bin\os.cmd (BL-205): the operator and MCP client address
  tools\cache\       verified Caddy archive (caddy-<version>.zip)
  tools\OpenAITunnelclient\   machine-local tunnel drop (no script creates or restores it)
<StateRoot>\    data_dir: registry\ governance\ access\ assessment\ log\ epoptis\ dist\ release\ deploy-locks\ deployment_targets.yaml
                     gepetto-productive-state-root.json (operator-created marker)
                     epoptis\observer\ (the production Observer's state_dir; created by its first start)
<MachineLocal>\machine-config\observer.local.json
                     the Observer's machine file (machine-local, never in a release or in Git): one
                     entry per instance; production's is `production` (port 8900)
```

Production's ports are the
8xxx defaults (`instance\runtime.local.json`: access 8100, router 8000, caddy 8080; M2 8200 and
WorkerBee 8300 from `config\runtime.json`); dev lanes run on their own blocks (Lane 1 18xxx,
Lane 2 28xxx) from their worktree `os_organism\config\runtime.local.json`. The Observer's port is not
configured: it is Caddy + 820 (production 8900, Lane 1 18900, Lane 2 28900), and MainHost, the
Observer lane command and the fence find the instance by that port in the machine file. Without
an entry for it MainHost does not start the Observer (`START_CHECK_REFUSED`, `DEGRADED_USABLE`;
`os_organism/EC/bootstrap/FACT_SHEET.md`) and every activate, switch-back and release refuses at the
fence (*Fence*, row Observer).

## Golden Path entries

| Who | Entry | Runs |
|---|---|---|
| Production lifecycle | `<ProdRoot>\os.cmd start\|stop\|status\|restart` | forwarder → `current\bin\os.cmd` (release entry) with `GEPETTO_INSTANCE_DIR` and `OS_ORGANISM_INSTANCE_DIR` = `<ProdRoot>\instance` |
| Production MCP clients | `<ProdRoot>\os.cmd mcp` (command + single arg `mcp`) | forwarder → `current\bin\os-mcp.cmd`; prints nothing on stdout |
| Release operation (once the bridge below is done) | `<ProdRoot>\os.cmd release <tag> --source <worktree>` | forwarder → `pwsh -NoProfile -File current\tools\release\release-entry.ps1 -ProdRoot <ProdRoot> …` |
| Way back: a current release without `bin\os.cmd` | `<ProdRoot>\gepetto.cmd` with the same verbs | forwarder → `current\Gepetto\bin\gepetto[-mcp].cmd` / the release entry, `GEPETTO_INSTANCE_DIR` only |
| Productive operator commands (`persistence`, `registry.cli`, `EC.profiles`, deploy, assessment) | the production operator shell (release interpreter `current\.venv`, instance dir, cwd outside every worktree) | release code against `<StateRoot>` |
| A dev lane | `<LaneRoot>\bin\os.cmd …` | the worktree, its own ports and `<LaneRoot>\os_organism\var\data`; never production |

**Which forwarder (BL-205).** A release that carries the release-level entries `bin\os.cmd` and
`bin\os-mcp.cmd` (they hold the start logic) is reached through `<ProdRoot>\os.cmd`, which sets `GEPETTO_INSTANCE_DIR` and
`OS_ORGANISM_INSTANCE_DIR` and calls only `current\bin\os[-mcp].cmd` and the release entry; an
older release through `<ProdRoot>\gepetto.cmd`, as in the table above. The release flow decides per
release from its verified `release.files.sha256` (listed `bin/os.cmd` → `os.cmd`), never by trying a
forwarder; the forwarder entries below name `gepetto.cmd` and hold the same way for `os.cmd`.

**A root without a usable `current`** (a prepared new root, a renamed old root whose junction
dangles, a `current` without the wrapper): the forwarder tests each target before it launches it and
refuses at once — exit 2, one line on stderr naming the missing target and the ProdRoot, nothing on
stdout — `gepetto: no usable current release under ProdRoot "<ProdRoot>\": "<target>" does not exist`
(lifecycle: `current\Gepetto\bin\gepetto.cmd`; `mcp`: `current\Gepetto\bin\gepetto-mcp.cmd`; the
release verb: `current` itself, "is missing or dangling"; through `os.cmd` the line starts `os:` and
names `current\bin\os.cmd` / `current\bin\os-mcp.cmd`, with no fallback to another entry). Every
launch is followed by an exit,
so no path continues after a failed launch (a fall-through would re-enter the forwarder and leave an
MCP client hanging on a busy cmd.exe). A reached target's exit code is the
forwarder's, unchanged.

Audit triad for every productive path: **code origin** = `<ProdRoot>\current` (the release
wrapper or `& $GP -c "import os_organism;print(os_organism.__file__)"` (`Gepetto` in a release of the older layout), never a worktree) · **mutation
destination** = `<StateRoot>\<role>` · **binding verified** = `release-identity` ends
`production=True`.

**Refusals in force.** Off the active CURRENT (a dev lane, a rehearsal, or a materialized but
inactive release): profile reconcile, `deploy`/`deploy-profiles`/`bootstrap` and the Registry
write hook refuse `NOT_PRODUCTION_ROOT` before any binding read; `RegistryStore` refuses a marked
productive DB (`NOT_PRODUCTION_ROOT`) and any absent DB (`REGISTRY_MISSING`, nothing created); the
persistence CLI refuses every command that may open a store on the marked root, `status` and
`--dry-run` included (not guarded, because they open no live store: `release-identity`,
`resilience-policy-check`, `release-preview`, `release-rehearse`, `release-receipt-check`); the
Assessment CLI refuses a productive target without a release-source proof (`SourceRefusal`), and a
run that needs the QUALIFICATION oracle refuses `OracleNotReady` before its scope exists; Epoptis
exits 4 for a reports or cache dir inside a release.

## materialize

```powershell
pwsh -NoProfile -File tools\release\materialize.ps1 -Tag <tag> -ProdRoot <ProdRoot> [-ForceForwarder]
```

`-ProdRoot` is required and absolute in `materialize`, `activate` and `switch-back`: the release
tools have no default root. A call without it, or with an empty or relative one, is refused with
one line (exit 2) before anything is read, created or changed. Every printed next step names
`-ProdRoot`.

| Step | Does |
|---|---|
| preflight | among the refusals before anything is created: the tag must carry exactly one package of the layout table (`<package>/__init__.py` for `Gepetto` or `os_organism`, `$LAYOUTS` in `release-common.ps1`; none or several is refused naming what was found); every path below follows it; the tag's tree must carry `<package>/E3/assessment/{pyproject.toml,uv.lock,.python-version}` (read with `git ls-tree`, not from an extraction) |
| 1 | refuse when `releases\<id>` exists, then create it |
| 2 | `git archive --format=tar -o <tmp>\<tag>.tar refs/tags/<tag>` with `core.autocrlf=false`, `core.eol=lf` → `source_digest` |
| 3 | `tar.exe -xf` into the release; `uv.lock` → `lock_digest` |
| 4 | `uv sync --frozen --no-dev --link-mode copy --python-preference only-managed` (root world). Invariant: a sealed release is physically independent of mutable dependency caches, regardless of their filesystem location. Every venv file is a copy, never a link into uv's cache; `--link-mode copy` is an argument, so a caller's `UV_LINK_MODE` cannot change it. The base interpreter stays outside the release (step 6b) |
| 5 | `python -m compileall -q <package>` |
| 5b | the same sync for the Assessment world, `--project <package>\E3\assessment` → `<package>\E3\assessment\.venv`; after step 5 so compileall never walks the nested venv; its files are tree content (step 7), not part of `venv_digest` |
| 6 | Caddy from `caddy.lock`: cache hit when `zip_sha256` matches (a mismatching cache entry is discarded), else one download, verified, cached; `caddy.exe` verified against `exe_sha256` and placed at `<package>\EC\caddy\runtime\caddy.exe` |
| 6b | for both venvs, root and Assessment: the uv-managed interpreter exists under `uv python dir` and reports the release's Python, which each world's own `.python-version` pins |
| 6c | the Epoptis Observer: the tag's own lane command `<package>\Epoptis\dependency_reporting\Invoke-Observer.ps1 build -ReleaseCommit <commit>`, run from the release directory, builds the crate from the extracted sources (offline, `--frozen`, `/Brepro`, its target directory outside the tree and removed afterwards) and places `<package>\Epoptis\observer\bin\epoptis-observer.exe` and `epoptis-observer.receipt.json` (receipt schema 1: `commit` = the tag commit, `dirty` false, `lane_root` the release directory); the materializer checks both files are there and that the receipt names this commit and this binary. Needs the pinned Rust toolchain and the offline crate cache on the materializing host. A failure ends as `FAILED at step 6c (observer): …` |
| 7 | `release.files.sha256` → `tree_digest`; `venv_digest`; `release.json`; full self-check |
| 8 | seal (below) and prove it: a new file and an append must fail |
| 9 | install `<ProdRoot>\gepetto.cmd` and `<ProdRoot>\os.cmd` when absent (kept otherwise; `-ForceForwarder` replaces them); print the activate command. The first `os.cmd` is the PL's, installed and pinned before the release (*Operator pin of `os.cmd`*) |

**The installed forwarder is kept.**
Materialize while production runs **without** `-ForceForwarder`; replacing the installed forwarder is
a PL-approved operational step (the bridge below), never a side effect of a materialization.

Exit 0 materialized and self-checked · 1 a step failed, named, and the partial
release was removed (unsealed first) · 2 refused before anything was created.
Measured (rehearsal of a tip carrying the Assessment venv, 2026-10-30): 235 s with a
Caddy download; 22,383 inventory lines, 691.6 MB.

**Manifest v1 / v2** (`release.json`, closed key set, read by
`<package>/persistence/state_root.py`, rules in `persistence/release_manifest.py`;
v1 for the `Gepetto` layout, v2 with one more key `package` for any other
layout-table package): `schema_version`, `tag`, `commit` (40 hex),
`source_digest`, `tree_digest`, `lock_digest`, `python`, `uv_version`,
`materializer_version` (the `tools/release` tree), `caddy {version, sha256}`,
`venv_digest`, `rehearsal`, `materialized_at`.

- **Layout (BL-205).** The release tools take every package path from a layout
  of the table: a target's from its verified manifest (the strict reader's
  `layout`; a reader older than BL-205 states none and reads v1 only, i.e.
  `Gepetto`), their own from the tool root's manifest or, in a checkout, from
  the one layout-table package present (none or several is refused). Every
  Python snippet is given `<root> <package>` as `argv[1:3]` and imports
  `<package>.<module>` through `importlib`; a child gets `<PREFIX>INSTANCE_DIR`
  and has `<PREFIX>ROOT` removed (prefix of the target's layout). The Caddy path,
  the tree exclusions, the Observer probe path, the recovery-command pattern
  and the printed hints follow the layout of the release concerned. A
  manifest naming a package outside the table, or one its release does not
  carry, is refused (`contradicting layout`). The forwarders name
  fixed entries and no layout: `gepetto.cmd` reaches `current\Gepetto\bin\gepetto[-mcp].cmd`,
  `os.cmd` reaches `current\bin\os[-mcp].cmd`.
- `tree_digest` = sha256 of `release.files.sha256`: one `<sha256>  <path>` line
  per file, ordinal order, LF, over the whole tree except `.venv/`,
  `__pycache__/`, `<package>/EC/caddy/runtime/caddy.exe`, `release.json` and
  `release.files.sha256`. Recomputable from the release root alone. The
  Observer binary and its receipt (step 6c) are ordinary listed files; no
  manifest key names them. Inside a release (a `release.json` at its root) the
  lane command uses exactly these two files, checks that the receipt names
  `release.json`'s commit, and never builds.
- `source_digest` is provenance: reproducible only where git and the tag exist
  (`git -c core.autocrlf=false -c core.eol=lf archive --format=tar -o x.tar refs/tags/<tag>`).
- `venv_digest` covers `.venv\Lib\site-packages` and `.venv\Scripts`. The venv
  embeds its own absolute path, so two releases of one tag share `tree_digest`
  but not `venv_digest`.

## Seal and unseal

The seal is one inheritable **Deny** ACE on the release root for the operator
account that ran materialize, over WriteData, AppendData, WriteAttributes,
WriteExtendedAttributes, Delete and DeleteSubdirectoriesAndFiles, set through
.NET. Not `icacls /deny`: it adds SYNCHRONIZE (the tree becomes unreadable) and
its plain set leaves deletion open through the parent's DeleteChild. Read and
execute stay intact, the owner keeps WRITE_DAC, so neither direction needs
elevation. Services run under the same account, so a sealed release refuses
every runtime write into itself (no bytecode, no logs, no Caddy state).

**Every release deletion starts with unseal** (step 8 prints the exact line; prepare prints both lines,
one `icacls` per Deny-ACE SID, for an inactive `releases\<tag>` it refuses to overwrite):

```powershell
icacls "<ProdRoot>\releases\<id>" /remove:d *<operator SID> /t
Remove-Item -LiteralPath "<ProdRoot>\releases\<id>" -Recurse -Force
```

Only a release that neither `current` nor `previous` names, with production's services stopped or the
release never started. Remove the `current`/`previous` junctions as links
(`[IO.Directory]::Delete(<link>, $false)`) before deleting a ProdRoot recursively.

## activate, switch-back, resume

```powershell
pwsh -NoProfile -File tools\release\activate.ps1 -ReleaseId <id> -ProdRoot <ProdRoot>
pwsh -NoProfile -File tools\release\switch-back.ps1 -ProdRoot <ProdRoot>
pwsh -NoProfile -File tools\release\activate.ps1 -Resume -ProdRoot <ProdRoot>
```

Each run holds `<ProdRoot>\release.lock` (created exclusively; an existing one is refused and never
broken). `activate -ReleaseLock <token> -Commit <sha>` is the release flow's call: it uses the flow's
lock (token and parent pid must match), checks the target manifest is `-Tag @ -Commit`, and refuses
any pending journal that is not that cut-over.

Preconditions of the target (refusal = exit 2, nothing changed): `releases\<id>\release.json` is
manifest v1; a rehearsal only at a root without production authority, a new production release only at
a root that holds no rehearsal and can be classified (*Rehearsal mode*); full verification (canonical list =
`tree_digest`, every listed file matches, no unlisted file, `venv_digest`, `caddy.exe`) naming the
first mismatching path; the step-6b interpreter check; not already current. `switch-back` refuses
when there is no `previous` or `previous` is `current`. A new cut-over checks, in this order: the
failed-release guard (below), these preconditions and the target's stores (`switch-back` checks the
stores first), the fence, then — standalone only — the steps of *Standalone cut-over*, then the
journal.

**The target's stores** (refusal = exit 2, nothing changed):

- **Inside a release attempt** (`activate -ReleaseLock`): a capable target's generation
  `<state root>\generations\<id>` is valid and COMPLETE, was built by this attempt (its
  `generation.json` `attempt_id` is the lock's) and has no freeze record — `[target] the store
  generation <dir> is this attempt's, valid, COMPLETE and not frozen`.
- **Standalone** (every `switch-back`, `activate` without `-ReleaseLock`): see *Standalone cut-over*.
- A capable target's generation is held to the fence: every file of it must be FREE (row
  *target generation* below).

The state root is `paths.data_dir` of `instance\runtime.local.json` (absolute, else refused). A
generation is valid when its `generation.json` has exactly the v1 keys, kind
`gepetto.store-generation`, `schema_version` 1, `release_id` = its directory = the tree's id,
`commit` = the tree's manifest commit, `state` COMPLETE, and each of `access`, `assessment`,
`governance`, `registry` holds its `<role>.db`.

The fence's Observer proof runs the lane command of the root the running tool belongs to: in a
release its sealed binary (step 6c). Run from a worktree (`tools\release\activate.ps1` above), it
needs that worktree's own Observer binary: build it first, with the machine file the instance
names (`os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 build -Config <machine-config dir>\observer.local.json`;
there is no default machine file), else the fence refuses with
`… the lane command refused: no binary at …`. A lane keeps its binary under the parent of the
`machine-config` directory, so a build for one machine file is not found through another.

**Fence** — immediately before every journal resume (and on every `-Resume`) and again
immediately before every new cut-over; any failure = exit 2, no junction and no journal changed:

| Check | Refused when |
|---|---|
| release lock | missing, or not this operation's |
| instance | `instance\runtime.local.json` missing |
| services | a listener on any port the instance configures, or a live / unverifiable lifecycle lock; or a port observation that was not made or not reported (`cannot prove the services stopped: the port observation was not made (<by>: <reason>)` / `… does not say whether it was made`) — the TCP table could not be run, exited non-zero or had no readable row; configuration that does not load refuses the same way. When the answering release's `PortObservation` has no `unobserved` field, a witness read of the TCP table through psutil decides (`the witness TCP table (psutil) could not be read: …` / `answered without a row`), and its listeners on those ports count too. A pass prints `[fence] port observation made (by the probe\|witness)` |
| Observer | the instance's Observer is not proven absent. The Observer port is the outgoing code's Observer fact, else Caddy + 820, derived by the fence itself (an outgoing release older than the Observer). The proof is the `probe <port>` of the Observer lane command (`<package>\Epoptis\dependency_reporting\Invoke-Observer.ps1`) of the release or checkout the running tool belongs to: read-only, it stops, signals and writes nothing. It passes only on "not running" (exit 4: no control pipe and no stop event) **and** no listener on that port. It refuses, naming what was found: `… is running: <probe line>` (also an Observer without its listener), `… the probe cannot tell: …`, `… the lane command refused: …` (no instance entry for the port in the machine file, binary or receipt missing), `no lane command at <path>`, or `… is not running, but its port <n> is held (pid …)`. A pass prints `[fence] Observer absent: port <n> free; <probe line> (<where the port came from>; probe by <lane command> -Config <machine file>)`. The same proof runs in switch-back's emergency fence, with the binding's Observer port, else its Caddy port + 820. There is no target check for older releases: they pass the same fence. **Machine file (BL-203):** in both fence paths the probe reads the machine file the instance names. `Get-MachineConfigFile` reads `paths.machine_config_dir` from `instance\runtime.local.json` with PowerShell alone (no Python of any release; the rule of `os_organism/config/FACT_SHEET.md`): key absent → refused before the lane command is called: `paths.machine_config_dir is not set in <file>: the Observer cannot be proven absent; nothing was changed` (the lane command has no default machine file, F203-02, so nothing would name the file the instance's Observer reads); a fully qualified path (drive with root, or UNC share) whose leaf directory is `machine-config` → `probe <port> -Config <dir>\observer.local.json`, and the pass line ends `probe by <lane command> -Config <file>)`. The probe is the one verb of the lane command that may ask about another tree's instance (the outgoing release's), so the tool's own lane command can answer for it. Everything else refuses before the probe, naming the file: `paths.machine_config_dir in <file>: <reason>` (null, not a string, empty or whitespace-only, relative, drive-relative `D:x`, root-relative `\x`, another leaf) or `paths.machine_config_dir cannot be read: …` (the instance file unreadable, not JSON, not an object, or its `paths` not an object). Nothing is coerced to unset |
| writers | any MCP adapter, tunnel or uninspectable python of this ProdRoot (the flow's writer rules below); one check, no prompt; never ended |
| stores | any DbSpec file or sidecar HELD or UNKNOWN (the flow's holder probe below); an absent store is held by nobody and is printed `ABSENT` — the tools never create or restore one, and a switch says nothing about instance readiness (the flow's snapshot stage still needs all four present) |
| target generation | a capable target (a new cut-over or a pending journal's target): any file of its `generations\<id>` not FREE (an exclusive open fails); a pass prints `[fence] the target's store generation <dir>: every file free`. Not part of the fence of a `-Resume` with nothing pending |

The probes run on the release production last ran on (a pending journal's `old_current`, else
`current`; the tool's own root only on a first cut-over), never on the target.

**Switch-back's emergency proof.** After a failed release, `current` is that release, and
switch-back's probes (and, run from it as the way back runs it, its manifest reader) are its code on
its interpreter. When one of them **does not run to an answer** — no interpreter, a non-zero exit, no
JSON — switch-back may prove the same facts a second way; when they run and answer a problem (a
listener, a held lock, a store), they refuse as always and the second way is never tried. The same
branch serves the finishing of an interrupted switch-back (a pending `switch-back` journal, finished
by any tool at its start or on `-Resume`).

- **When it applies** (read as data, no Python of any release): `current` is release X — at a resumed
  switch-back the journal's `old_current` — and the target is `previous` — there the journal's
  `target`; X's `release.json` tag and commit equal the newest receipt in `release-ops\` naming X as
  its candidate (every receipt there must parse, else which is newest is unknown; the cut-over and
  thaw records `cutover-*.json` / `thaw-*.json` there are no receipts and are not read); that receipt is
  named by its `attempt_id`, is for this ProdRoot, reached `SWITCHED` or later (`SWITCHED`,
  `MIGRATING`, `MIGRATED`, `STARTED`, `VERIFIED`) and ended `FAILED_AFTER_STOP` or `INCOMPLETE`; the
  target is its `outgoing_release_id`; the journal is `activate` `target → X`, `done` — at a resumed
  switch-back instead the `switch-back` `X → target` at any step but `done`; and it holds exactly one
  well-formed binding `candidate probes before the stop` for X (the candidate's fence probes before the
  stop, below). Anything missing or contradictory: the normal refusal, with `(no emergency proof:
  <reason>)`.
- **What it proves**, from the binding, with PowerShell and OS reads only; every read fails closed
  (an error or an empty answer refuses): the release lock is this operation's and the instance is
  configured (as in the fence); no listener on any bound port (`Get-NetTCPConnection`); the bound lifecycle
  lock absent, or its holder pid gone (a live pid, even a reused one, refuses; an unreadable lock
  refuses); no process — other than this tool's own ancestry — whose image, command line or loaded
  modules lie under `releases\X`, `current` or any other `<ProdRoot>\releases\<id>` (a python or
  tunnel-client whose command line or modules cannot be read refuses after three re-reads); the
  Observer absent (the fence's Observer proof, on the binding's Observer port, else its Caddy port +
  820); no writer (the fence's writer check); every bound store and sidecar passes the holder test
  (absent counts as free); a capable target's generation every file FREE.
- **The target** is verified with nothing weakened: when the failed release's manifest reader did not
  run, the target's manifest is read by the target's own interpreter and code — as `activate` reads
  its target when it runs from it — and the full PowerShell verification and interpreter check follow
  unchanged. The journal, the re-point and — at a new switch-back — the steps of *Standalone
  cut-over* are the normal ones.
- **It prints** `[fence] the probes of releases\X did not run: <why>`, `[fence] emergency proof: the
  failed attempt of releases\X, from its receipt <path>`, then `[fence] emergency proof (receipt
  <path>): no listener on <n> bound port(s) (<keys>); lifecycle lock <state>; no process of releases\X
  or current; no writer` and the store lines; refusals keep the fence's shapes (`services are
  running: listener on port …`, `a lifecycle lock is held (…)`, `BLOCKED: the process table cannot be
  read …`, `BLOCKED: not provably free: …`). A running process is named with the release it belongs
  to — the `releases\<id>` its path, command line or a module names, the release `current` names for
  a `current\…` spelling, else X: `BLOCKED: processes of releases\<id> are running: <name> pid <n>; …;
  this tool never ends a process`, so a process of another release is named as that release's; when
  they belong to more than one release, `BLOCKED: processes are running: <name> pid <n>
  (releases\<id>); …`. An unreadable one: `BLOCKED: processes that cannot be read cannot be cleared:
  …`.
- **What it cannot see:** ports moved by an environment variable at the failed start (it knows the
  ports the binding read before the stop); an orphaned process that names nothing of the release and
  has loaded none of its modules (a base interpreter started outside it); a process whose module list
  cannot be read when its image is not python or tunnel-client; a receipt that is not signed — any
  writer of `release-ops\` could forge one; a receipt frozen before `SWITCHED` (the receipt rule stops
  the flow, so no such attempt qualifies and the refusal stands).
- **Exercised before the stop:** right after the candidate's own fence probes the flow runs the
  proof's observations once against that fresh binding, and the outgoing release's manifest through
  its own interpreter (the future target). It must run to an answer; what it sees of the running
  production is not judged (`[probes] the emergency proof runs: …`, observation `emergency proof
  exercise`, counts only). If it cannot run: BLOCKED (2), `release: refused: the emergency proof cannot
  run before the stop: …; nothing was stopped`.

**A failed release is never a cut-over target.** After a way back `previous` names the
failed release, so a second switch-back — or an `activate` naming it — would start the original
fault again. Every **new** cut-over of `activate` and `switch-back` (never a `-Resume`, which only
finishes what the journal says) reads the receipts in `release-ops\` (every `*.json` but `cutover-*` and
`thaw-*`) as data before its preconditions, and the
release flow applies the same rules to its candidate before the stop (its own attempt's receipt is
not yet a verdict), so a refusal comes while production still runs (in the flow after the
emergency-proof exercise, before the confirmation: `release: refused: <text>; nothing was stopped`,
BLOCKED (2)):

- **Proven failed** → refused, journal and pointers unchanged: the newest readable receipt naming the
  target has the target's manifest tag and commit, reached `SWITCHED` or later and ended
  `FAILED_AFTER_STOP` or `INCOMPLETE` — `release <id> is a failed release attempt: its receipt <path>
  ended <terminal> after the cut-over (phase <phase>); a failed release is never made current again;
  release a new tag instead`.
- **Not judgeable** → refused: any receipt that cannot be read — `the receipt <path> cannot be read;
  whether release <id> failed cannot be judged, so it is not made current`. One exception: the return
  from a completed activation, a switch-back whose journal is `activate`, target = `current`,
  old_current = the switch-back's target, `done`, and whose target no readable receipt proves
  failed (`[guard] … this is the return from the completed activation …`). The journal is that
  return's independent proof; after a switch-back it is no longer an activation, so the exception
  cannot carry a failed release back in.
- **Passes:** a release without any receipt and a receipt before `SWITCHED` prove nothing and do not
  refuse; a missing receipt is never read as a success — it is simply no proof of a failure.
- **What it does not cover:** a receipt removed, or frozen before `SWITCHED` (no proof is left); a
  release activated by hand, which writes no receipt; an edited receipt (receipts are not signed).
- **Binding entry:** the tools of the newest release on disk. A sealed older release's
  own tools do not carry the guard. There is no override: who wants the failed code back releases a
  new tag.
- **The newest release on disk** is the release under `<ProdRoot>\releases\` whose readable
  `release.json` carries the latest `materialized_at` (fixed-width UTC, written by materialize; the
  only order the tools record) — not the highest tag, and not the one `current` or `previous` names.
  After a way back it is the failed release, whose tools carry this guard. Read it from the manifests
  only (no tool runs; PowerShell 7.5+ for `-DateKind String`). The command names every release it
  skips (no `release.json`, unreadable, or no `materialized_at`) and gives no result when no manifest
  is readable or two share the latest `materialized_at` — then stop, to the PL:
  `$found = @(@(foreach ($d in Get-ChildItem -LiteralPath <ProdRoot>\releases -Directory) { $f = Join-Path $d.FullName 'release.json'; try { $m = Get-Content -Raw -LiteralPath $f -ErrorAction Stop | ConvertFrom-Json -DateKind String -ErrorAction Stop; if ([string]::IsNullOrEmpty($m.materialized_at)) { throw 'no materialized_at' }; [pscustomobject]@{ id = $d.Name; tag = $m.tag; materialized_at = $m.materialized_at } } catch { Write-Host "skipped $($d.Name): $($_.Exception.Message)" } }) | Sort-Object materialized_at); if ($found.Count -eq 0) { Write-Host 'no newest release: no release.json is readable' } elseif ($found.Count -gt 1 -and $found[-1].materialized_at -ceq $found[-2].materialized_at) { Write-Host "no newest release: $($found[-2].id) and $($found[-1].id) share materialized_at $($found[-1].materialized_at)" } else { $found[-1] }`.
  Its tools need their own interpreter (the target's manifest is read on it, except on switch-back's
  emergency proof).

**Journal** `<ProdRoot>\activation.json` =
`{op, target, old_current, step, started_at, updated_at}` (closed: sealed releases read it with
their own tools), op `activate` | `switch-back`, steps `intent → previous_done → current_done →
done`. Every write is atomic (temp file beside it, flushed, renamed over it). Re-pointing is remove +
create, so finishing twice is finishing once. Nothing ever switches back by itself.

| Journal at tool start | Result |
|---|---|
| none / `done` | without `-Resume`: the tool's own work. On `-Resume`: the fence on `current`, then the thaw of a frozen current generation (*Resume and thaw* below); pointers and journal unchanged |
| `intent` / `previous_done` / `current_done` | finished from the journal alone, then the tool's own work (an `activate` of the release just finished then refuses "already current") — only if the pointers are a state that interruption leaves (`intent` current = old current; `previous_done` previous = old current, current old / absent / target; `current_done` both re-pointed), **and** the target has stores to run on (a capable target a valid generation, a pre-generation target its four base `<role>.db`: `the interrupted <op> -> <target> is not finished: …; the journal and the pointers are left as they are`), **and** its target passes the preconditions above (manifest, rehearsal rule, full verification, interpreter; "already current" is not one of them), **and** the fence on `old_current` passes, with switch-back's emergency branch for a probe that did not run and a capable target's generation held to it as at a new cut-over (row *target generation*). A failing target refuses naming the check; journal and pointers stay byte-equal; way out (named in the refusal): repair or re-materialize the target, or set `current`/`previous` by hand and only then remove the journal. Afterwards the target's freeze record, if any, is removed only on the confirmed cut-over record of exactly this operation (*Resume and thaw*); no question is asked, no new freeze record is written and the failed-release guard is not asked |
| `intent` / `previous_done` / `current_done` beside an adoption's pending record (`release-ops\handover\pending.json`) | refused at every tool start: only `activate -Tag <target> -ProdRoot <ProdRoot> -AdoptFrom <handed-over root> -Resume` finishes it (*Handover and adoption*); journal and pointers kept |
| unparsable | refused naming the file, never rewritten |
| orphaned (a release it names is missing), pointers that contradict it, or — inside a release operation — another cut-over or a target that is not `-Tag @ -Commit` | refused, kept as it is |

Exit 0 done (`[done] current -> releases\<id>; previous -> releases\<old>`, then the next commands;
nothing is started) · 1 a re-point failed (the journal keeps the step) or any other failure
(`<tool>: FAILED: …`) · 2 refused, nothing changed (`<tool>: refused: …`).

Measured (scratch junction, 2026-10-18): re-pointing `current` succeeds while a
process launched through it and one with its cwd inside it are alive. The launched image keeps
running from the old release, but the process table reports its path as `current\…`, which now
resolves to the new one; the cwd process still opens relative paths in the old release while
`getcwd()` and its realpath name the new one. Stop every production process first.

Measured (rehearsal, 2026-10-13): activate and switch-back ≈ 2.6 s each, resume 0.4 s.

### Store generations and freeze records

A release capable of store generations runs on its own generation `<state root>\generations\<id>`;
a pre-generation release on the base layout (the stores directly under `<state root>\<role>`,
generation `base`). `switch-back.ps1` is **not** a data rollback: every cut-over freezes the
generation it leaves, and the target runs on its own stores as it left them.

A generation is **frozen** while its freeze record `<ProdRoot>\release-ops\generation-frozen\<generation>.json`
exists (`base.json` for the base layout): kind `gepetto.generation-freeze`, `schema_version` 1,
`generation`, `operation {kind release | cutover, id}`, `frozen_at`, `complete`, `files [{role, name,
bytes, sha256}]`. It is written incomplete first (from then on persistence's admission refuses the
generation), every file of the generation is opened read-only with share-read and kept open (a file
held for writing ends the freeze), each is hashed through its own handle, and the record is completed.
**Thawing** removes the record. Its **frozen integrity** compares the record with the files now:
PROVEN (a complete record, every listed file equal, nothing else but SQLite's own `-shm` and an empty
`-wal`), DIFFER (a listed file missing or different, or an unlisted file), NOT_PROVEN (no readable v1
record of that generation, an incomplete one, a file that cannot be read).

### Resume and thaw

`activate.ps1 -Resume` and `switch-back.ps1 -Resume` do the same, under a lock of their own:

- **A pending journal** is finished as in the table above (every tool start does the same). Then the target's freeze record is removed
  only when a cut-over record `release-ops\cutover-*.json` of exactly this operation (op, target,
  old_current, outcome CONFIRMED) names that freeze record with its present sha256: a thaw record is
  written first, then the record removed (`[thaw] <record> removed (the cut-over record <id>); thaw
  record <path>`). Without one: `[resume] releases\<target> is current, but its store generation
  <generation> stays frozen (<record>): no cut-over record of this <op> names that freeze record. Run
  -Resume to decide.`
- **Nothing pending:** the fence on `current`, then, if the current generation is frozen (`[resume]
  the current store generation <generation> is frozen (<record>)`): a cut-over record of the journal's
  last operation whose target is current, naming the present freeze record, thaws it; otherwise its
  frozen integrity decides — PROVEN thaws (`[resume] integrity proven: …`); DIFFER (`[resume]
  INTEGRITY WARNING: …`) and NOT_PROVEN (`[resume] integrity not proven for …`) list the differences
  and ask `y/n` (`y` or `yes`, any case, thaws; anything else keeps it frozen: `[resume] <generation>
  stays frozen (<record>)`). Then `[resume] nothing left to finish`.
- Every thaw `-Resume` decides is recorded before the freeze record is removed:
  `release-ops\thaw-<yyyyMMddTHHmmssZ>-thaw-<8 hex>.json` = `{thaw_id, generation, freeze_record,
  freeze_sha256, decision, detail, at}` (decision: the cut-over record, `integrity proven` or `y`).
- **A handed-over ProdRoot** (`release-ops\handover\handover.json` present) is never thawed here:
  both thaws above refuse (exit 2) naming the record, and only `handover -Revoke` ends the handover
  (*Handover and adoption*).

### Standalone cut-over

Every `switch-back` and every `activate` without `-ReleaseLock` is a standalone cut-over: it holds its
own lock, and its target must have stores to return to.

- **Target requirement** (before the fence; refusal = exit 2): a capable target needs a valid
  generation (above) **and** its freeze record — it was active and was left (`… has no freeze record
  (<record>): it was never active and left`); a pre-generation target needs the four base
  `<role>.db` **and** `base.json` (`… it was never left by a capable release`). A capable tree whose
  `tools\release` is gone counts as capable when its `generations\<id>\generation.json` exists. A
  release that was never current therefore goes live only through the release flow — or, at a new
  root without `current`, by an adoption (*Handover and adoption*).
- **After the fence**, in this order:
  1. **FREEZE of the side being left** (current's generation, or the base layout), as found: no fold,
     no at-rest check — a `-wal` with content or a recovery marker is recorded as it is; a file held
     for writing still ends it. `[freeze] the generation being left, <generation> (<dir>): <n> file(s)
     held read-only and hashed as found; record <record>`.
  2. **`[target]`** — the target's frozen integrity: PROVEN prints `[target] integrity proven: every
     file of <generation> equals its freeze record`; DIFFER (`[target] INTEGRITY WARNING: <generation>
     differs from its freeze record <record>`) and NOT_PROVEN (`[target] integrity not proven for
     <generation>`) list the differences and ask `[target] switch to releases\<id> anyway? y/yes
     continues, anything else cancels`.
  3. **`[data]`** — every `<role>.db` and Access pending payload that differs between the side being
     left (as frozen) and the target, or exists on one side only (a file that cannot be read is "not
     verifiable"): `[data] POTENTIAL DATA LOSS: what <generation> holds and releases\<id> will not
     see:` with one line per file, then `[data] accept the potential data loss and switch to
     releases\<id>? y/yes continues, anything else cancels`; with none, `[data] no store and no
     pending payload differs between the two generations`.
  4. **The cut-over record** `release-ops\cutover-<yyyyMMddTHHmmssZ>-<op>-<8 hex>.json`, written
     durably before the journal intent (`[record] <path>`): `record_id`, `operation`, `target`,
     `old_current`, `left {generation, freeze_record, files}`, `target_side {generation,
     freeze_record, freeze_sha256, files}`, `potential_data_loss`, `answers {integrity, data_loss}`,
     `outcome` (CONFIRMED | DECLINED), `written_at`. It is the durable consent a resume thaws on.
  5. The journal and the re-point; then **`[thaw]`** of the target: its freeze record removed (`[thaw]
     <record> removed: releases\<id> opens its stores again`), then the handles on the side left
     released; the side left stays frozen.
- **Declined** (either question): the record is written with outcome DECLINED, then refused (exit 2,
  `…; nothing was switched, the generation being left is thawed again`): its freeze record is removed
  and the handles released, nothing moved. A file held for writing at step 1 (or one that cannot be
  opened) is refused the same way (exit 2, `<tool>: refused: the generation being left, <generation>,
  cannot be frozen: <path> is held for writing; …; nothing was changed`): that freeze record is removed,
  nothing moved, and no cut-over record is written.

## Handover and adoption

```powershell
pwsh -NoProfile -File tools\release\handover.ps1 -ProdRoot <A>
pwsh -NoProfile -File tools\release\handover.ps1 -ProdRoot <A> -Verify [-ReleaseLock <token>]
pwsh -NoProfile -File tools\release\handover.ps1 -ProdRoot <A> -Revoke
pwsh -NoProfile -File tools\release\activate.ps1 -Tag <id> -ProdRoot <X> -AdoptFrom <A> [-CheckOnly | -Cancel | -Resume]
```

Production moves from root A to a new root X without a release. A = the handed-over ProdRoot, SA = its
state root, X = the target ProdRoot, Y = X's state root (each state root is `paths.data_dir` of the
root's `instance\runtime.local.json`). A hands over its current store generation (frozen, `current`
unmoved); the operator copies it to Y; X adopts it: A and SA are renamed aside to A' =
`<A>.relocated-<handover_id>` and SA' = `<SA>.relocated-<handover_id>` (same parent), then a first
cut-over at X makes `releases\<id>` current. This is the only way a root without
`current` takes production over: `release` refuses it (prepare step 1) and a standalone `activate`
refuses a target that was never current (*Standalone cut-over*).

`-ProdRoot` is mandatory in both modes (no default) and must be absolute; `-Tag` (alias `-ReleaseId`)
a safe release name; `-CheckOnly`, `-Cancel` and `-Resume` exclude each other. Both tools refuse a tool
tree that is not capable of store generations (`handover -Verify` excepted). PL authorization is the
release tools' own: the PL types the token at the console; anything else, an empty line or end of
input refuses (exit 2) before the change it guards.

| Command | Typed token | Exit |
|---|---|---|
| `handover` | `handover <current id>` | 0 handed over · 1 failed (a FREEZE that fails after its record was written leaves that incomplete freeze record and no handover record: `-Revoke` thaws it) · 2 refused, nothing changed |
| `handover -Verify` | — | 0 `[verify] PASS: …` · 2 refused · 1 failed; writes nothing (its own lock aside) |
| `handover -Revoke` | `revoke <generation>` | 0 · 1 · 2 as above |
| `activate -AdoptFrom` | `adopt <handover_id>` (again on a continuation) | 0 `ADOPTED: …` · 1 failed: the second rename failed and renaming A' back failed too (only `-Cancel` ends it), or a failure after the commit point (`FAILED after the commit point`; only `-Resume` finishes it) · 2 refused — nothing changed before #9; from #9 on, what earlier steps wrote stays (claim, pending record, renames) and the message names the way on |
| `… -CheckOnly` | — | 0 `CHECK PASSED` · 1 · 2; nothing written but the two locks |
| `… -Cancel` | `cancel <handover_id>` | 0 `CANCELLED: …` · 1 · 2 |
| `… -Resume` | — (no question) | 0 · 1 · 2 |

**handover** (default), under A's `release.lock` (op `activate`; its attempt id is the handover id
`<yyyyMMddTHHmmssZ>-handover-<8 hex>`): refused when A's journal is pending (`a handover never finishes
a cut-over; finish it with activate -Resume first`), `current` is missing, not capable or its
generation not valid and COMPLETE, the handover record exists, the current generation already has a
freeze record, or the fence on `current` fails (*Fence*). Then the PL's `handover <current id>`; every
store folded by the current release's own `checkpoint_wal` on its interpreter (a store not folded
completely refuses before any record); the FREEZE of the current generation as the flow freezes (at
rest required; operation `{kind cutover, id <handover id>}`; *Store generations and freeze records*);
then the handover record, durably. No journal, no pointer change, no thaw: `current` stays and its
generation stays frozen until it is adopted or the handover revoked.

**-Verify** writes nothing. The lock is the caller's (`-ReleaseLock <token>`, as `activate
-ReleaseLock`) or taken and released here. PASS only when the handover record is valid and names the
present state root, `current`, generation and commit; the freeze record is present with the recorded
sha256; the frozen integrity is PROVEN; the fence on `current` passes; the manifest holds as an exact
set (every file unchanged, none added under its trees, no path twice, no reparse point).

**-Revoke**: the lock; the fence; refused while `claim.json` exists (`an adoption has started at another
root`). The record, if any, must name the present state root, `current`, generation and commit (the one
validation `-Verify`, `-Revoke` and the adoption share). No y/n question: DIFFER or NOT_PROVEN refuses.

| Found | After `revoke <generation>` |
|---|---|
| handover record, its freeze record with the recorded sha256, PROVEN | thaw record first, freeze record removed; the handover record moved to `release-ops\handover\archive\<handover_id>-revoked.json` |
| handover record, freeze record gone | the record archived only |
| handover record, a freeze record with another sha256 | refused (`not its freeze`) |
| no handover record; an incomplete freeze record of the current generation whose operation id is a handover id | thawed (a FREEZE that failed before the handover record) |
| no handover record; such a freeze record, complete | thawed only on PROVEN (a record archived by hand, or never written) |
| none of these | refused, nothing to revoke |

**Records** (every write durable: temp file beside it, flushed, renamed; an archive entry that already
exists refuses):

| Record | Path | Written / ended by | Content |
|---|---|---|---|
| handover record | `<A>\release-ops\handover\handover.json` | `handover`; archived by `-Revoke`; an adoption leaves it | kind `gepetto.production-handover`, `schema_version` 1, `handover_id`, `prod_root`, `state_root`, `generation`, `commit`, `current`, `freeze_sha256`, `created_at`, `manifest [{path, bytes, sha256}]` — relative to SA: the productive marker, the generation's `generation.json`, `deployment_targets.yaml` if present, every file under `assessment\inputs`, `assessment\derived` and `release\` if present (a reparse point refuses) |
| its freeze record | `<A>\release-ops\generation-frozen\<generation>.json` | the handover's FREEZE; removed by `-Revoke` after its thaw record `release-ops\thaw-<yyyyMMddTHHmmssZ>-thaw-<8 hex>.json`; an adoption leaves it | freeze record v1 (*Store generations and freeze records*) |
| claim | `<A>\release-ops\handover\claim.json` | adoption #9; archived by `-Cancel` as `archive\<handover_id>-claim-<created_at, letters and digits only>-cancelled.json`; an adoption leaves it (at A') | kind `gepetto.production-claim`, `schema_version` 1, `handover_id`, `target_prod_root`, `target_state_root`, `created_at` |
| pending record | `<X>\release-ops\handover\pending.json` | adoption #9; removed by `-Cancel`; archived by #14 as `archive\<handover_id>-pending-adopted.json` | kind `gepetto.production-adoption`, `schema_version` 1, `handover_id`, `source_prod_root`, `source_state_root`, `target_prod_root`, `target_state_root`, `relocated_prod_root` (A', exactly `<source_prod_root>.relocated-<handover_id>`), `relocated_state_root` (SA', likewise), `generation`, `commit`, `freeze_sha256`, `freeze_record` (the freeze record's text), `manifest`, `created_at` — exactly these keys |
| cut-over record | `<X>\release-ops\cutover-<yyyyMMddTHHmmssZ>-activate-<8 hex>.json` | adoption #14, once | the standalone record's keys (*Standalone cut-over*) with `old_current` and `left` null, `target_side {generation, state_root, freeze_record null, freeze_sha256 null, files}`, `potential_data_loss` empty, `answers {adopt: confirmed}`, outcome CONFIRMED, plus `adopted_from {prod_root, state_root, relocated_prod_root, relocated_state_root, handover_id, freeze_sha256}` |

The receipt readers list `release-ops\` without recursing: nothing under `handover\` is a receipt.

**The sequence.**

1. **Handover** at A (above): A's services stopped (the fence), its current generation frozen.
2. **Copy** — no tool does it: `<SA>\generations\<generation>` and every manifest file to the same
   relative paths under Y; X holds `releases\<id>` of A's current commit (materialized for
   `-ProdRoot <X>`) and its own `instance\`.
3. **Check**: `activate -AdoptFrom … -CheckOnly`, steps A1–#7.
4. **Adoption**: `activate -AdoptFrom …`, run from a tool tree outside A and SA (#7 refuses a root
   around the running tool tree):

| Step | Proves or changes |
|---|---|
| A1 | before any lock: A, SA, X and Y pairwise disjoint as physical paths (every reparse point followed, long names); a renamed root is held by its present name A' (SA'), one under neither name overlaps nothing. SA, A' and SA' are read from X's pending record of A, or X's cut-over record of an adoption of A; otherwise SA from A's instance (no root at A then refuses) |
| #1 | X's lock, then A's |
| #2 | Y: its own valid productive marker; no base `<role>.db`; under `generations\` only `<id>`, valid and COMPLETE for X's tree |
| #3 | X holds the release and nothing else: no `current`, `previous` or journal, no top-level file in `release-ops\`, no file under `generation-frozen\`, under `releases\` only `<id>`, capable, `rehearsal` false; under `release-ops\handover\` only its own pending record |
| #4 | A bound to this adoption: `current` = `<id>` with X's commit; journal settled; handover record valid and naming the present state; freeze record with the recorded sha256; no claim, or this adoption's (handover id; X and Y physically); a pending record at X equal in every field to what this run writes |
| #5 | `handover -Verify -ReleaseLock` of A's own current tree (`<A>\releases\<id>\tools\release\handover.ps1`) as a direct child under A's lock: exit 0 |
| #6 | at X: the cut-over preconditions of `releases\<id>` and the fence (no `current`: the probes run on this tool's tree), Y's generation free; no `<X>\instance\*.json` and no machine file X's instance names contains A, SA, A' or SA' (as given, with `\\` or `/`, case ignored) |
| #7 | Y's generation PROVEN against A's freeze record; the manifest an exact set at Y; A' and SA' do not exist (a rename never meets an existing name); A and SA each their own physical path (a rename of a junction would leave the tree reachable) and neither around the running tool tree |
| #8 | the PL's `adopt <handover_id>` after a summary of A, X, Y and the handover |
| #9 | A's claim, then X's pending record, each durable (kept when #4 proved them this adoption's): `[adopt] PREPARED` |
| #10 | #5 again; the process check; A's lock released |
| #11 | A renamed to A', then SA to SA' (one rename each, no retry, nothing else written to either root). A failed rename refuses naming the root (an open handle anywhere under it blocks it: `nothing was renamed`); when the second fails, A' is renamed back at once (`nothing is renamed`); if that fails too, exit 1 naming both paths. The order never leaves SA under its old name without A |
| #12 | A and SA absent; A' and SA' present, A' carrying this adoption's claim (handover id; X and Y physically) and its handover record of A; then the process check again, on all four names |
| #13 | #2; X's release still names the pending record's commit, `rehearsal` false; #6; #7 against the freeze record and the handover manifest at A', each equal to the copy the pending record keeps |
| #14 | A and SA still absent, directly before the journal intent at X (`activate → <id>`, old current none): **the commit point**; `current` (no `previous`); the cut-over record; journal done; the pending record archived. `ADOPTED: <X> runs releases\<id> on <Y>, adopted from <A> (handover <id>)` and the start hint. Never a freeze record at X; nothing is started |

The process check (#10, #12): no process of this account of the root-reaching kinds whose image path
or command line names A, SA, A' or SA', this run's own process tree aside; one of those kinds whose command
line cannot be read refuses too (*Known limits*).

**Re-runs.** Every run but `-Cancel` first holds the present X and Y physically to the
`target_prod_root` and `target_state_root` a pending record of A keeps (`was written for another
target`, refused); a pending record whose source state root or renamed names changed while the run
waited for X's lock refuses. Then, under X's lock, the pending record and the four paths decide:

| Found | Runs |
|---|---|
| an old path beside its renamed counterpart (A and A', or SA and SA') | every run refuses, `-Cancel` and `-Resume` included, naming both (`exists beside …, its renamed counterpart`); nothing is changed: something re-created the old path |
| a journal at X | only `-Resume` continues, X's lock only: the journal must be `activate → <id>` with no old current; #12 (`-Resume continues only while A and SA are absent …`); a pending journal: the resumable-journal check and #13, then the rest of #14; a done journal: `current` = `<id>` and no `previous`, then a missing cut-over record written and an unarchived pending record archived. Every other mode, `-CheckOnly` included, is refused naming `-Resume`. Without a pending record: a done journal with this adoption's cut-over record answers `nothing left to finish` on `-Resume` (refused while A or SA exists again) and refuses otherwise; anything else refuses (`the target root is not empty`) |
| no pending record of A, or A and SA present (A' and SA' absent) | from #1 with every check and both locks; claim and pending record kept when #4 proves them this adoption's |
| A and SA absent, A' and SA' present | the continuation, X's lock only: #3 again, the PL's `adopt <handover_id>` again, then #12, #13, #14. `-CheckOnly` refuses |
| any other layout (only A renamed: a run stopped between its renames) | refused; only `-Cancel` ends it |

`-Resume` with no journal at X refuses (`nothing to resume`).

**-Cancel**: X's lock; refused when X has a journal at any step, when an old path exists beside its
renamed counterpart, or when the pending record adopts another root. The handover id comes from the
pending record, else from A's claim; neither → `nothing to cancel`. A claim of another adoption
(read where A is now, A or A') refuses before anything. Then `cancel <handover_id>`; SA' renamed
back to SA, then A' to A, each only if renamed and its old name absent (a root under neither name
refuses before the question); a failed rename back refuses and keeps the pending record (`-Cancel`
again continues). Then A's lock, the pending record removed, the claim archived, A's lock released:
`CANCELLED: <A> is handed over again` (`-Revoke` works again). Never overwrites.

**Refusals in force.** At a handed-over root (`handover.json` present):

- `release`: prepare refuses before anything is read or written, naming the record and `handover
  -Revoke`.
- a standalone `activate` or `switch-back`: no check of its own names the handover; after the fence the
  FREEZE of the generation being left refuses, because the handover holds it frozen (`the generation
  being left, <generation>, cannot be frozen: … is already frozen …; nothing was changed`).
- `-Resume` (activate, switch-back) with nothing pending: the fence, then refused — no thaw of the
  current generation (*Resume and thaw*); the flow's end before SWITCH never thaws it either.
- `handover` again: refused (the record exists). `-Revoke` while `claim.json` exists: refused.

At a prepared target (`pending.json` present):

- `activate -Tag <id>` without `-AdoptFrom`: refused (`this ProdRoot is PREPARED for an adoption …: only
  activate -AdoptFrom continues or cancels it`), after its journal check.
- a pending journal: every tool start refuses to finish it (the journal table above) — only the
  adoption's `-Resume`.
- `release`: prepare step 1, no `current`. `switch-back`: no `previous`. A plain `activate -Resume`
  with no journal runs the fence and changes nothing.

**What no verb does.** Nothing takes an adoption back once its journal intent is written: `-Cancel`
refuses any journal at X, and only `-Resume` continues. A and SA stay renamed after an adoption: no
verb renames them back or removes A' or SA', and A' keeps A's handover record, claim and freeze
record. Junctions under A' keep their absolute targets under the old names and dangle, and A's
`instance\runtime.local.json` still names SA. No tool copies the generation, materializes X, writes
X's instance or starts a service.

### Known limits

- **The process check** sees only images of its kinds (`python*`, `pwsh` / `powershell` / `cmd`,
  `caddy`, `epoptis-observer`, `tunnel-client`, `claude` / `node`, `ssh`, case ignored); any other image
  that reaches A is not looked at. Only this account's processes count: one whose owner reads as
  another identity is dropped; one whose owner cannot be read (an elevated process of the same account
  among them) is dropped when its command line cannot be read either, and stays a finding when its
  command line names a root. Naming is textual: A, SA, A' or SA' as given (either slash, case ignored, as a
  whole path component) in the image path or command line. Another spelling — an 8.3 short name, a
  path through a junction, a substituted or mapped drive, a relative path from a working directory
  inside A — and a working directory or open handle the command line does not show are not seen. An
  empty command line is read again three times; the finding leaves when the process has ended, when
  the pid now names a younger process (that one is judged in its place), or when the re-read command
  line is readable and names no root; a re-query that fails or returns nothing keeps it.
- **The rename** takes only the old names away: a handle opened under A or SA before #11 blocks the
  rename (a process whose working directory lies inside the root holds one), and a process that
  reaches the tree by a path resolved earlier is what the process check looks for. Every run of the
  adoption, `-Resume` included, re-checks that A and SA are absent; once the adoption is done and its
  pending record archived, nothing watches the old names (A' still has an `instance\runtime.local.json`
  naming SA: anything started from A' may re-create SA).
- **States only manual recovery leaves** (no verb ends them; the journal, pointers and records stay):
  - an old path re-created beside its renamed counterpart (A and A', or SA and SA') while the adoption
    is pending: every run refuses, `-Cancel` and `-Resume` included, and nothing is overwritten. Move
    the re-created path away by hand, then re-run;
  - the pending record removed by hand after #11: a run finds no record naming A' and SA' and refuses
    (`no AdoptFrom root at …`); rename A' and SA' back by hand, then `-Cancel`;
  - A' or SA' removed or renamed by hand while the adoption is pending: `-Cancel` refuses (`neither …
    nor … exists`), a re-run refuses (only `-Cancel`), `-Resume` refuses at #12.

## release: the host entry

```powershell
<ProdRoot>\os.cmd release <tag> --source <absolute path of the source worktree>
```

(Current release without `bin\os.cmd`: the same line through `<ProdRoot>\gepetto.cmd`.)

The forwarder routes a leading `release` / `"release"` (any case) to
`current\tools\release\release-entry.ps1` under `pwsh -NoProfile -File` (PowerShell 7 on `PATH`),
with `-ProdRoot <the forwarder's own directory>` first and the rest of the line as typed; every other
line keeps its route (`mcp`, lifecycle verbs, `release` as a later argument). The entry reads its
arguments itself — a typed `-ProdRoot` is refused, never bound — and takes nothing from the current
directory or the environment. The leading `-ProdRoot` pair is checked for its **shape only**: it binds
the ProdRoot, it does not prove who called. Authority is the PL at the console and, before any change,
the forwarder pin the candidate checks. pwsh swallows a literal `--%` before any script runs; no accepted
argument is spelled that way.

Refused before any further action (exit 2, `release: refused: …` on stderr, nothing on stdout): no
tag, a tag that is not a safe release name, a second tag, no `--source` or no path after it, a second
`--source`, any other argument, a relative or missing source, a source without `.git` or without
`tools\release\materialize.ps1`, a source inside the ProdRoot, and a line that does not start with
the `-ProdRoot <ProdRoot>` pair. The forwarder itself refuses (exit 2, stderr) when `current` is missing
or dangling, and when the active release ships no entry — true of every release up to `v1.0.1`. After the checks the entry hands over,
in-process, to `release-prepare.ps1` beside it (`-Tag -Source -ProdRoot`, the stage's exit code is the
entry's); a release without that stage refuses "carries no release flow yet". The entry itself never
materializes, stops a service or moves a junction.

**Prepare** (`release-prepare.ps1`, the outgoing release's):

| Step | Does | Refusal (exit 2) / failure (exit 1) |
|---|---|---|
| 1 | `current` and its absolute `releases\<id>` path (the outgoing release) | a handed-over ProdRoot (`release-ops\handover\handover.json` present; checked right after the tag's name, before anything is read or written); no `current` (release never creates a first `current`; a new root takes production over only by `activate -AdoptFrom`); `current` is already `<tag>`; `releases\<tag>` exists — an inactive one is named with its exact unseal + delete line (`icacls … /remove:d *<SID of its Deny ACE> /t; Remove-Item … -Recurse -Force`), the previous release never |
| 2 | `refs/tags/<tag>` → one commit in the source; prints the **local** `origin/master` tip and when that ref was last updated (reflog; commit date without one) — nothing is fetched | no such tag; no `origin/master`; the commit is not contained in it |
| 3 | `git clone --local --no-hardlinks --no-checkout` of the source into `%TEMP%\gepetto-release-prepare-<guid>\source`, detached at the commit (never inside the source or `releases\`); a dirty source worktree does not matter | clone not at the commit (1) |
| 4 | the clone's own `tools\release\materialize.ps1 -Tag <tag> -ProdRoot <ProdRoot>` (the tag's materializer, unchanged, never `-ForceForwarder`); the clone's HEAD is checked before and after | materializer refusal → 2, failure → 1 (it removes its own partial release) |
| 5 | the work dir is removed on every path and the removal checked; a failed removal is a stderr warning, never fatal | — |
| 6 | `pwsh -File <ProdRoot>\releases\<tag>\tools\release\release-flow.ps1` with `-Tag -Commit -ProdRoot -Candidate -Outgoing`, all absolute; its exit code is the operation's | the candidate ships no flow → 2 (it stays materialized, inactive) |

Prepare never deletes a release: a candidate whose flow refuses stays in `releases\` (inactive;
removing it is the documented unseal + delete).

**Stages of the flow**, in order (receipt phase in capitals; each stage below):

1. PREPARED — manifest, forwarder pin, the candidate's `production=False`, the capability file
   (a candidate without `tools\release\store-generations.v1` is refused: `… this flow migrates no
   store in place; nothing was stopped`), the retention preview.
2. PREVIEWED — the candidate's `release-preview`; then, without a phase, the candidate's own fence
   probes, the emergency-proof exercise and the failed-release guard; the `stale` and `retire` lines.
3. CONFIRMED — the PL types the tag; then the lock and the writer check.
4. STOP_ISSUED → STOPPED — `<forwarder of the outgoing release> stop` and the port/lock proof.
5. quiet proof (no phase) — the writer listing once more and the holder test of every store file.
6. SNAPSHOTTED — one `persistence snapshot` per store, verified.
7. FREEZE (no phase; `[FROZEN]`) — the outgoing generation folded, frozen and held.
8. REHEARSED — the candidate's `release-rehearse`, one y/n per required approval; then the
   candidate's `release-receipt-check` (no phase).
9. BUILDING → BUILT — the candidate's `release-build`, its build integrity and validity, then the
   outgoing generation's frozen integrity through the held handles.
10. SWITCHED — the candidate's `activate.ps1`.
11. STARTED — `<forwarder of the candidate> start --release`.
12. VERIFIED — the identity; then the retirement (*Retirement*).

**Flow, leg 1 — PREPARED** (`release-flow.ps1`, the candidate's own): it runs from `-Candidate`, which
must be `<ProdRoot>\releases\<tag>`; the candidate manifest names `-Tag`/`-Commit`; the installed
forwarders hash to their pins and each release's forwarder is chosen (*Operator pin*); the candidate's own `state_root` on its own interpreter
reports `release | OK | … | production=False` (the predicates `release-identity` prints, without the
CLI's imports; one file read, no store opened). It then prints `[PREPARED]` with tag, commit, candidate,
current (and the outgoing path), previous, the `prunes` lines and per store a `kept` line
(*Stop-state snapshots*). It also refuses when `current` no longer names the outgoing release prepare
resolved, and when the candidate is not capable of store generations.

**Invariant until SWITCH.** Only the **outgoing** release's code, on its own interpreter (`-I`, its root
first on `sys.path`, `<PREFIX>INSTANCE_DIR=<ProdRoot>\instance` for its layout), opens live productive stores. The
candidate's code (the same way, on its own `.venv`, a direct child of the flow's pwsh) may read the
verified snapshots as files, work on copies outside the productive state root, and read release trees
and local input files; it writes no productive store and triggers no device action before SWITCH. The
flow is the only writer of the receipt.

**Flow, preview — PREVIEWED** (after PREPARED, before the confirmation): the candidate's
`python -m <package>.persistence release-preview --outgoing-root <outgoing> --instance-dir <ProdRoot>\instance`
(classes and lines: `os_organism/persistence/FACT_SHEET.md`, "Release preview, rehearsal and receipt check"). Its lines are
echoed as `    | …`, its JSON result is kept as the observation `release preview`. Exit 1 (a BLOCK) or 3
(refused) → BLOCKED (2), nothing stopped; any other exit or no JSON result → FAILED (1). Exit 0 prints
`[PREVIEWED] <n> WARN, <n> INFO, no BLOCK; changes expected: <bool>`.

One rule of the reference judgement, as delivered:

- **A manifest role only for an ADD.** An introduced client without its own role in the candidate's
  `authz_manifest.json` is a preview WARN (`AUTHZ_ROLE_MISSING … (BLOCK in the rehearsal if
  production needs the ADD)`). The rehearsal refuses `AUTHZ_ROLE_MISSING` only for an ID production
  lacks (an ADD), before SWITCH and before anything is written; an introduced ID already present
  identically in production is NOOP and needs no role.

**Flow, the candidate's own fence probes** (after PREVIEWED, before the confirmation; no phase of its
own): the fence's two probes — the port/lock proof (`$SERVICES_SNIPPET`) and the store listing
(`$STORES_SNIPPET`) — run on the **candidate's** code exactly as the fence runs them (`Read-FenceJson`:
its interpreter, `-I -B`, the candidate as cwd and first on `sys.path`, the instance dir). They read
configuration, the lifecycle lock file and the TCP and process tables and resolve store paths; neither
opens a store or acts on a device. The step passes when both run, both answer well-formed (service
ports, the lock path, a store path per role) and the port observation was made; what they say about
listeners or the lock is not judged (production runs at this moment, so both are expected). Anything
else → BLOCKED (2), one line `release: refused: the candidate's probe <the port/lock proof | the store
listing> …` naming why, nothing stopped, snapshotted or switched, phase PREVIEWED. A pass prints the keys
and counts only, never values: `[probes] releases\<tag> answers its fence probes: <n> service port(s)
(<keys>), the lifecycle lock, <n> store(s) (<roles>) with <n> sidecar(s) each; port observation made
(by the probe)`, and the observation `candidate probes before the stop` binds for this attempt
`release_id`, `read_at`, `services` (key → effective port), `lifecycle_lock`, `stores` (role → `{db,
sidecars}`), `sidecar_rule` and `port_observation` — what the way back reads as data. It is an
early warning only: it proves that this code answered before the stop, not that the same code still runs
after the cut-over. Then switch-back's emergency proof is exercised once against that binding and the
outgoing release (*Switch-back's emergency proof* above); if it cannot run, BLOCKED (2) before the stop.
Then the failed-release guard judges the candidate (*A failed release is never a cut-over target*); a
refusal is BLOCKED (2), nothing stopped.

**Flow, leg 2 — from the confirmation to SWITCHED.**

| Step | Does | Ends with |
|---|---|---|
| confirm | PREPARED lists every restore point retention will delete (`prunes`); the question also names a stale candidate generation to remove, a stale `base.json` to replace and the number of `retire` items; the PL types the tag, or exactly `<tag> prune` when the `prunes` list is not empty | anything else or end of input → CANCELLED (2), nothing changed |
| lock | `<ProdRoot>\release.lock` created exclusively, one JSON line `{pid, op, tag, host, started_at, token, attempt_id}` — `pid` the flow's pwsh, `op` `release`, `token` the one it hands to `activate -ReleaseLock`, `attempt_id` this attempt's receipt name (exactly the key set persistence's release admission reads); removed on every end | an existing lock → refusal (2) naming its holder; never broken automatically, the PL deletes it after checking |
| writers | process table: every MCP adapter (`adapters.mcp_adapter`, `gepetto-mcp`, `gepetto.cmd mcp`, `os-mcp.cmd`, `os.cmd mcp` -- the os names after a separator, quote or blank) and tunnel (`tunnel-client.exe`, `start_chatgpt_mcp`) process is a writer — bound (its path or command line names this ProdRoot) or not — unless it, or its nearest ancestor that names any root (`<root>\.venv\`, `\Gepetto\bin\`, `\tools\OpenAITunnelclient\`, `\gepetto[-mcp].cmd`, `\bin\os[-mcp].cmd`, `\os.cmd`), names only provably **different** roots: a git checkout, or a release / ProdRoot none of whose `release.json` is this ProdRoot's (content compared, so a path alias still counts as this root). An unreadable command line, a missing parent or a reused pid ends the walk unproven. **Any** `python*.exe` / `tunnel-client.exe` with an unreadable command line is `unknown` unless it has exited. Listed, **never ended** — a tunnel line shows `taskkill /PID <pid> /T /F` for the PL to run; Enter re-checks, 3 checks | `abort`/end of input → CANCELLED (2); still listed after 3, or the process table unreadable → BLOCKED (2) |
| stop | `"<ProdRoot>\<forwarder of the outgoing release>" stop` with the outgoing root as cwd (the wrapper's `python -m` puts the cwd ahead of `PYTHONPATH`), then the bootstrap's port/lock proof on the outgoing code (a port observation not made is no proof). Exit 3 is named: `MainHost stop returned exit 3: the Observer was not stopped (MainHost stopped the other services only); nothing was snapshotted or switched -- close the Observer's pane, then run the release again`. Before SWITCH the cut-over's fence proves the Observer absent (above) | non-zero exit or proof failed → 1, state ATTEMPTED |
| quiet | after STOPPED, immediately before the first snapshot: the writer listing once more (no prompt, no retry), then every DbSpec file and its `-wal`/`-shm`/`-journal` opened exclusively (no SQLite connection, no WAL fold): FREE / HELD (sharing or lock violation) / ABSENT (sidecars only) / UNKNOWN (any other error, e.g. access denied). This holder test is side-effect free; persistence's own holder probe (in `restore`) is side-effect free on Windows only and takes an SQLite lock on the live file elsewhere | any writer (`BLOCKED: a writer appeared after the stop: …`), or anything but FREE/ABSENT (`BLOCKED: not provably free: …`) → FAILED_AFTER_STOP (1), no snapshot taken, the full start named |
| snapshot | before **each** one the prune lists are re-read and must equal the confirmed ones; then `persistence snapshot --db <name>`, `PRAGMA integrity_check` (read-only) + sha256 of the file it names; the snapshot stays where the producer wrote it and goes into the receipt | a moved prune list or a failure → 1, no further snapshot or deletion, no cut-over |
| freeze | after SNAPSHOTTED: the outgoing generation (a capable outgoing release: its own `generations\<id>`, where its stores must lie; a pre-generation one: the base layout, record `base.json`) is folded by the outgoing release's own code (`checkpoint_wal` of every store), then frozen (*Store generations and freeze records*): the record written, every file held read-only until the cut-over call, at rest proven — a `-wal` with content, a `-journal`, a `recovery_breaker.*.json` or a `panic_recovery.*.marker` ends it, no remedy is tried — and the record completed; the receipt's `generation` block binds the record's sha256. `[FROZEN] <generation> (<dir>): <n> file(s) held read-only, record <record> (sha256 …)`. A stale `base.json` a pre-generation return left is named before the confirmation and replaced | a store not folded, not at rest, a file held for writing, or a freeze record already present (`… is already frozen (…); this attempt froze nothing and removes nothing`) → FAILED_AFTER_STOP (1); see *The end of an attempt before SWITCH* |
| rehearse | the candidate's `release-rehearse --receipt <receipt> --outgoing-root <outgoing> --scratch-dir <scratch> --instance-dir <ProdRoot>\instance`; `<scratch>` = `%TEMP%\gepetto-release-rehearse-<attempt_id>`, created fresh, refused inside the ProdRoot or the state root, removed afterwards (a failed removal is a stderr warning); it reads the receipt file (a receipt that could not be written never gets here: the receipt rule below). Lines echoed; observation `final rehearsal`. **NO-CHANGE** → `rehearsals` stay empty; **PASS** → the returned `rehearsals` go into the receipt; **APPROVAL_REQUIRED** → per approval its text block and one question: `y` or `yes`, in any case, approves; anything else declines, an empty line and end of input included (observation `PL approval <n>/<N>` with the answer); after the last approval the approval entries go into `approvals` and the rehearsals into `rehearsals` | exit 1 (BLOCK) or 3 (refused) → FAILED_AFTER_STOP (1); a declined approval → CANCELLED (2), no approval and no rehearsal written; both: no cut-over, services STOPPED on the unchanged release, its full start named; any other exit or no JSON result → FAILED_AFTER_STOP |
| receipt check | after REHEARSED, on every release: the candidate's `release-receipt-check --receipt <receipt> --rehearsal-result <file>`, the file holding the JSON line `release-rehearse` printed last (in `%TEMP%\gepetto-release-check-<attempt_id>`, removed afterwards). It proves every record in the written receipt still matches its `record_digest` and that `rehearsals` and `approvals` equal the rehearsal's result as canonical JSON: a value the flow's own JSON round trip changed is caught before the cut-over. Observation `receipt check` | exit 1 (a mismatch) or 3 (refused) → FAILED_AFTER_STOP (1) as a blocking rehearsal: no cut-over, current unchanged, its full start named |
| build | a stale generation of this id an earlier attempt left (BUILDING, or COMPLETE but never activated; named as `stale` before the confirmation, refused before the stop when its `generation.json` does not prove it) removed first; phase BUILDING; the candidate's `python -m <package>.persistence release-build --release-lock <token>`, a direct child of the flow's pwsh, its lines echoed: the eight steps into `<state root>\generations\<tag>` from the frozen outgoing generation (persistence FACT_SHEET, *Release build*); then the candidate's own `store_generation` judges the new generation's build integrity and validity; phase BUILT (`[BUILT] <dir> is COMPLETE; its build integrity and validity hold`, receipt `generation.candidate`); then the outgoing generation's frozen integrity through the held handles: the record is unchanged, every listed file hashes to its entry through its own handle, nothing but a tolerated sidecar appeared (`[build] the outgoing generation <generation> still equals its freeze record (hashed through the held handles)`) | a refusal, a failed step, a build integrity or validity problem, or a changed outgoing file (`the outgoing generation <generation> changed while frozen: …`) → FAILED_AFTER_STOP (1): no cut-over; the generation stays as the build left it, for the next attempt to remove |
| cut-over | the held handles released, then the candidate's own `releases\<tag>\tools\release\activate.ps1 -Tag -Commit -ReleaseLock` by absolute path, the candidate as cwd: the target check (`[target] the store generation <dir> is this attempt's, valid, COMPLETE and not frozen`), the fence (above, with the target generation), then the journaled re-point; then the flow proves current = candidate, previous = outgoing, journal `activate → <tag>` `done`, and the port/lock proof once more. The outgoing generation stays frozen: its freeze record is what a way back needs | activate refused or failed, or any of it unproven → 1; the end block shows the pointers as they are |

Retention: `snapshot` keeps the newest 10 `manual` snapshots per DB; when 10 exist the next one
**deletes the oldest manual restore point**. `auto`, `pre_migration` and `pre_restore` snapshots are never
pruned by it (each of those tags prunes only itself, at 10).

**Stop-state snapshots.** The flow takes ordinary `manual` snapshots of the outgoing stores
(`persistence snapshot --db <role>`), each left where the producer wrote it, under the store's
`snapshots\` — nothing renames them into restore points, and they are frozen with the outgoing
generation. Ordinary manual retention applies to them, and nothing reads them by receipt after the
attempt. They are named like every manual snapshot, `<store>.<yyyyMMddTHHmmssZ>.v<n>.manual.snapshot.db`
(UTC): identify them by that timestamp (the end block, the `snapshot` lines and the receipt's
`snapshots` name each path). PREPARED's `kept <store>: <n> release restore point(s), <bytes> bytes
(outside the manual pool: retention never deletes them; they go with the base layout when it is
retired)` counts the `release_*` snapshots earlier releases left in the store's `snapshots\`: one per tag, so
retention never deletes one; they are removed only with the base layout's `snapshots\` when the base
layout is retired (*Retirement*).

**The end of an attempt before SWITCH.** An attempt that froze the outgoing generation and ends before
the cut-over call releases the handles and compares the record with the files: PROVEN →
`freeze     integrity proven: …`, thawed (`freeze     thawed: <record> removed`); DIFFER →
`freeze     INTEGRITY WARNING: …` with a `differs` line per file; NOT_PROVEN → `freeze     integrity
not proven …` with `unproven` lines; both then ask `[freeze] thaw the outgoing generation <generation>
anyway (remove <record>)? y/yes thaws, anything else keeps it frozen`. Without a thaw — and after a
cut-over call that left `current` unchanged, which asks nothing — the generation stays frozen, and the
end block prints no start: `frozen     the outgoing generation <generation> stays frozen (<record>); no
restart before it is thawed` and `thaw       pwsh -NoProfile -File "<candidate>\tools\release\activate.ps1"
-Resume -ProdRoot "<ProdRoot>"`, the way to thaw (*Resume and thaw*: compares it with its freeze
record, thaws on proven integrity or your `y`, records the thaw). The observation `outgoing generation
at the end` keeps the comparison and whether it thawed.

**Retirement** (after VERIFIED, once the identity is proven — PASS or DEGRADED). Before the
confirmation the flow lists, as `retire <kind> <path>` lines, everything the release will remove, and
the confirmation names their count; there is no second prompt:

- the tree (`releases\<id>`), the generation (`generations\<id>`) and the freeze record of every
  release that is neither the candidate (the new `current`) nor the outgoing release (the new
  `previous`) — a pre-generation tree without a generation or record only when the outgoing release
  is capable;
- when the outgoing release is capable: every base-store entry of the four role directories (the
  `<role>.db` and its sidecars, `snapshots\`, `registry\backups\`, `access\pending_payloads\`,
  `recovery_breaker.*.json`, `panic_recovery.*.marker`) and `base.json`;
- never `current`, `previous`, a shared role, the binding file, the marker or anything outside that
  closed list.

A generation is listed `(was active after its build: its later writes exist nowhere else)` when it has a
freeze record or a readable receipt names its release as candidate at `SWITCHED` or later (which also
holds after a return with a pre-generation tool, which writes no freeze record); a receipt that cannot
be read marks nothing. An item an earlier attempt could not remove is listed `(left RETENTION_PENDING by
<attempt>)`. Immediately before removing, the flow re-validates: its lock, current = candidate,
previous = outgoing, the start verdict READY or DEGRADED_USABLE, and the list recomputed now equal to
the confirmed one, identities included (NTFS file id, creation time, and the manifest's or generation
record's sha256 for a directory; times, size and sha256 for a file). Any mismatch removes nothing. Per
item: it must lie where its kind lives and hold no reparse point, else it is skipped; a tree is
unsealed and removed, the rest removed recursively. An item that cannot be removed stays — no process
is ended, nothing is retried. Outcome in the receipt's `generation.retire` (`state` NONE | DONE |
RETENTION_PENDING, `removed`, `remaining`, `reasons`) and as `[retire]` lines; RETENTION_PENDING
(`[retire] RETENTION_PENDING: <n> item(s) stay; the next release lists them (the release itself
succeeded)`) does not change the release's outcome.

### The way back

After any end between the cut-over and a proven start the end block prints `stores  unchanged:
releases\<tag> runs on its own store generation; the outgoing generation <id> stays as it was frozen`
and the attended way back, numbered and complete with paths and flags; nothing is restored. The flow
itself restarts, retries and switches back nothing. In the production operator shell (`$GP` =
`<ProdRoot>\current\.venv\Scripts\python.exe`):

| End | Printed, in this order |
|---|---|
| no start issued | `pwsh -NoProfile -File "<candidate>\tools\release\switch-back.ps1" -ProdRoot "<ProdRoot>"`; `& $GP -m <package>.persistence status`; `… preflight --dry-run`; `& "<ProdRoot>\<forwarder of the outgoing release>" start --release` |
| a start was issued (a failed start, an unproven identity) | **option A**: diagnose, then `& "<ProdRoot>\<forwarder of the new release>" stop` and `start --release` of the new release again; **option B**: the same stop, then the way back above. Never a lone switch-back. |

The switch-back is a standalone cut-over (*Standalone cut-over*): its target, the outgoing release,
has its frozen generation and freeze record (or the base layout and `base.json`) from this attempt's
FREEZE; the candidate's generation is frozen as found, `[target]` compares the outgoing generation
with its freeze record, `[data]` lists what the candidate's generation holds that the outgoing one
will not see, and `[thaw]` reopens the outgoing generation. When the candidate's probes do not run,
its emergency proof applies (*Switch-back's emergency proof*). A note names the outgoing tree's own
`switch-back.ps1` (`if the candidate tree's switch-back cannot run, the outgoing tree's: pwsh
-NoProfile -File "<outgoing>\tools\release\switch-back.ps1" -ProdRoot "<ProdRoot>"`) for when the
candidate's scripts or Python are gone: the candidate then still counts as capable by its
`generations\<tag>\generation.json` once its `tools\release` is gone, its probes that do not run
open the emergency proof, and the target's manifest is read on the target's own interpreter (a
pre-generation outgoing tree's switch-back is the older tool of *Supported tool trees*). The
second note: after the way back `previous` names the failed release, which is not a safe fallback;
the next attempt takes a new tag. `preflight --dry-run` is expected to show `action=none` for every boot-gated store;
any other action: start nothing, take it to the PL. Every printed line runs as printed (the forwarder
with `&`, every path quoted); `test_release_activate.py` executes them on scratch ProdRoots and starts
the outgoing release on the result. The commands also go into the receipt's `manual_actions`
(`way back <n>: …`, `option A: …`).

**Flow, leg 4 — start and verify, once.** `"<ProdRoot>\<forwarder of the candidate>" start --release` with the
candidate root as cwd; its output is shown and kept. Its exit is the MainHost verdict (0 READY, 3
DEGRADED_USABLE, anything else failed) and the evidence for the services — preflight, profile
reconcile and startup evidence ran inside it; nothing is reconciled or probed a second time. A planned
snapshot/seed restore is never run unattended: the start stops with `<db> | REFUSED | …` and
`recovery: python -m <package>.persistence recover --db <db>`, which the flow picks out of its output.
Then the candidate's own `state_root` on its own interpreter (`<PREFIX>INSTANCE_DIR=<ProdRoot>\instance`)
must report the expected tag @ commit with `production=True`. The state root is resolved first: an
unreadable manifest, no manifest, an unresolvable state root or a probe that does not run is **no
answer**; a resolved root makes `production=False` an answer. Optional runtimes that are intentionally
OFF are part of the MainHost verdict, never a failure of their own.

| Outcome | When | Exit |
|---|---|---|
| PASS | READY + expected tag @ commit + `production=True`, receipt written | 0 |
| DEGRADED | DEGRADED_USABLE + expected identity; or PASS whose receipt write failed | 3 |
| INCOMPLETE | READY or DEGRADED_USABLE, the identity unanswerable | 3 |
| FAILED | a workflow failure before the stop was issued | 1 |
| FAILED_AFTER_STOP | any failure once the stop was issued: a FREEZE that failed, a blocking or refused final rehearsal, a failed receipt check, a failed or refused build (no cut-over), a failed start, an identity naming another tag or commit, `production=False` | 1 |
| BLOCKED / CANCELLED | refused (a blocking preview included) / not confirmed or aborted: nothing changed; or CANCELLED after the stop by a declined approval: services stopped on the unchanged release, nothing switched | 2 |

Nothing is restarted, retried, restored or switched back automatically. Every end prints the services
state — `NOT_RUN`, `ATTEMPTED` (stop issued, not proven), `STOPPED` (exit 0 and port/lock proof),
`READY` / `DEGRADED_USABLE` (started), `START_FAILED` — the snapshots, any `refused` and `recovery`
lines, and the commands true for the pointers read from disk at that moment:

| Pointers at the end | Printed |
|---|---|
| current unchanged | the full start of the outgoing release (`next (services are NOT started by this tool) …`) and `rerun` (a rerun of the tag needs its candidate tree removed first); while the outgoing generation stays frozen instead `frozen …` and `thaw … activate.ps1 -Resume …` and no start (*The end of an attempt before SWITCH*) |
| switched, not a proven start (a failed start, an unproven identity) | `current`, `previous`, `stores  unchanged: …` and the way back (*The way back*); `runbook` (this file) |
| switched, started, identity proven | `current`, `previous` |
| anything else | `current`, `previous`, the journal step and `resume  … activate.ps1 -Resume -ProdRoot …` |

`[reopen]` — Claude Desktop and every other MCP client, the tunnel if it ran, the writers the window
listed (`closed for the window: …`) — is printed once the window has opened (the lock is held and the
PL was told to close the clients) and either the identity is proven (PASS, DEGRADED) or the stop never
ran (`NOT_RUN`: a CANCELLED, BLOCKED or FAILED end at the writer check; the old release still serves).
Never after a stop was issued without a proven identity: INCOMPLETE and FAILED_AFTER_STOP print
`diagnosis  expected <tag> @ <commit>, production=True; answered …` (or the start's exit and refusal)
with the pointers, the way back and runbook lines; an end with services `STOPPED` or
`ATTEMPTED` and current unchanged names the full start first. The reopen lines also go into the receipt's
`manual_actions`.

| Diagnosis | Means | Next |
|---|---|---|
| `answered nothing (the state root does not resolve …)` | the candidate's own interpreter cannot import its config (venv) or find `instance\runtime.local.json` | the printed way back (option B); inspect the candidate's `.venv` and the instance dir |
| `answered nothing (no release.json …` / `the manifest is unreadable …)` | the candidate tree is not a release | the printed way back (option B); the candidate is `previous` afterwards — the next attempt takes a new tag |
| `answered <other tag> @ <commit>` | the candidate's own `release.json` no longer names what leg 1 read | the printed way back (option B); the running release is not the approved one |
| `production=False` | the state root resolved, but the release is a rehearsal, sits under a `.git`, is not what `<release>\..\..\current` resolves to, or holds the state root itself | the printed way back (option B) |
| `start --release exited <n>` with `refused` / `recovery` lines | a planned restore was refused (never run unattended) | option A: the attended `recover --db` from the new release, then `start --release` again — or option B, the way back |

**Receipt** `<ProdRoot>\release-ops\<yyyyMMddTHHmmssZ>-<tag>-<8 hex>.json`, outside `releases\` and the
state root, rewritten atomically (temporary + rename) from the moment leg 1 bound the flow and after
each transition: `attempt_id`, `tag`, `commit`, `prod_root`, `candidate`, `outgoing`, `started_at`,
`confirmed_at` (PL confirmation), `phase` (BOUND → PREPARED → PREVIEWED → CONFIRMED → STOP_ISSUED →
STOPPED → SNAPSHOTTED → REHEARSED → BUILDING → BUILT → SWITCHED → STARTED → VERIFIED), `terminal`, `current` / `previous` (read from the
junctions at each write), `snapshots`, `last_command` (command, cwd, exit), `start` (exit, verdict,
refused, recovery), `identity` (answer, proven, problem), `generation` (from the FREEZE:
`outgoing` (the frozen generation: a release id or `base`), `freeze_sha256` (of its freeze record),
`retire` — `items [{kind, path, release, identity, marked, pending_from}]` as confirmed, `state`
CONFIRMED until the retirement sets NONE / DONE / RETENTION_PENDING, `removed`, `remaining`,
`reasons` (*Retirement*); after BUILT `candidate {id, state COMPLETE}`),
`manual_actions`, `observations`, and — the
fields persistence's release admission reads beside `attempt_id`, `tag`, `commit`, `phase` and
`snapshots[{db, path, sha256, …}]` — `receipt_version` (`1`), `outgoing_release_id` (the outgoing
release's **directory id** under `releases\`, the `current` id prepare resolved; not a tag),
`rehearsals` (`[{db, record}]` exactly as `release-rehearse` returns them; empty for NO-CHANGE) and
`approvals` (the returned approval entries the PL answered `y`). The flow is their only writer. Every
observation carries `source` and `at` (UTC). Admission does not read `observations`, so the binding
`candidate probes before the stop` changes nothing it accepts or refuses. A write that fails is a stderr warning, and the outcome can
no longer be PASS.

**The receipt is part of the release authorization**: without a written receipt
nothing switches and nothing mutates. A failed write is remembered and stops the flow at the next
boundary:

| Write failed | Stops | Outcome and end block |
|---|---|---|
| its first write, or any before the confirmation | before the confirmation is asked | FAILED (1); services `NOT_RUN`, nothing stopped |
| after the stop, before the cut-over (STOP_ISSUED, STOPPED, each snapshot, SNAPSHOTTED, the FREEZE, the rehearsal's records and approvals, REHEARSED, BUILDING, BUILT) | before the snapshots / before the build / before the cut-over (the rehearsal, the receipt check and the build's admission also read the file) | FAILED_AFTER_STOP (1); current unchanged, its full start named — or, while the outgoing generation stays frozen, the thaw (*The end of an attempt before SWITCH*) |
| after the start | — (nothing is left to authorize) | never PASS: a PASS becomes DEGRADED (3) |

It is a receipt of this attempt, not an activation record or a last-good marker.

The lock of `activate` and `switch-back` run on their own has the same keys, with `op` `activate` /
`switch-back`, `tag` the target (empty for switch-back and a resume) and an `attempt_id`
`<yyyyMMddTHHmmssZ>-<op>-<8 hex>` that names no receipt (they write none).

**Operator pin** `<ProdRoot>\instance\gepetto.cmd.sha256`: written only by the PL, one ASCII line
`<sha256 of <ProdRoot>\gepetto.cmd, 64 lowercase hex>  gepetto.cmd` and a LF. It is independent of
every release; the sealed candidate compares it with the installed forwarder before any stop or
re-point (`release-flow.ps1`; missing, malformed or different is a refusal). It detects drift, not a
same-user change of both files.

**Operator pin of `os.cmd`** `<ProdRoot>\instance\os.cmd.sha256` (BL-205): the same form for
`<ProdRoot>\os.cmd` (`<sha256>  os.cmd` and a LF), written only by the PL. **The first `os.cmd` is
installed and pinned before the first release that carries `bin\os.cmd`**, never after it (PL ruling
2026-12-09, proven on materialized releases in BL-205 M1.2):

1. The PL copies `tools\release\os.cmd` from the release commit's source tree (the `--source` worktree
   at that commit, clean) to `<ProdRoot>\os.cmd`, and writes its pin.
2. `release <tag>` runs through `<ProdRoot>\gepetto.cmd` (the current release has no `bin\os.cmd`).
   Prepare's materialize finds `os.cmd` present and keeps it (`[9] forwarder kept`); the flow checks
   both forwarders against their pins.
3. At the flow's `[confirm]`, before typing the tag, the PL checks that `<ProdRoot>\os.cmd` equals the
   candidate's sealed `releases\<tag>\tools\release\os.cmd`. If they differ, any other answer cancels
   the attempt before anything is stopped.

No `-ForceForwarder`, and no release is deleted or materialized again to get the forwarder
installed.

```powershell
$P = '<ProdRoot>'; $S = '<source worktree at the release commit>'
git -C $S rev-parse HEAD; git -C $S status --short                    # the release commit; nothing
Copy-Item "$S\tools\release\os.cmd" "$P\os.cmd"
$h = (Get-FileHash "$P\os.cmd" -Algorithm SHA256).Hash.ToLower()
[IO.File]::WriteAllText("$P\instance\os.cmd.sha256", "$h  os.cmd`n", [Text.UTF8Encoding]::new($false))
# at the flow's [confirm], before typing the tag:
(Get-FileHash "$P\os.cmd" -Algorithm SHA256).Hash.ToLower() -ceq (Get-FileHash "$P\releases\<tag>\tools\release\os.cmd" -Algorithm SHA256).Hash.ToLower()   # True, else cancel
```

The flow checks every installed forwarder against its own pin: a
forwarder without its pin, or a pin without its forwarder, is a refusal; `gepetto.cmd` and each
forwarder the flow selects must be installed and pinned. `gepetto.cmd` and its pin stay: they are
the way back to a release without release-level entries.

### One-time forwarder bridge (PL)

The verb governs the releases after the first one that ships it. These tools make no first release
current by hand: a standalone `activate` refuses a release that was never current (*Standalone
cut-over*), and a root without `current` takes production over only by `activate -AdoptFrom`
(*Handover and adoption*). Once `current` ships the entry,
in a window with Claude Desktop closed and the tunnel stopped (cmd reads a running batch file by
offset), from the production operator shell:

```powershell
$P = '<ProdRoot>'                                                 # set: this machine's ProdRoot
Test-Path "$P\current\tools\release\release-entry.ps1"            # True, else stop: no bridge yet
# 1 backup, hash-proven
$old = (Get-FileHash "$P\gepetto.cmd" -Algorithm SHA256).Hash.ToLower()
$bak = "$P\gepetto.cmd.$($old.Substring(0, 12)).bak"
Copy-Item -LiteralPath "$P\gepetto.cmd" -Destination $bak
(Get-FileHash $bak -Algorithm SHA256).Hash.ToLower() -eq $old      # True
# 2 install the active release's sealed template (temp + rename, never in place)
$new = (Get-FileHash "$P\current\tools\release\gepetto.cmd" -Algorithm SHA256).Hash.ToLower()
Copy-Item -LiteralPath "$P\current\tools\release\gepetto.cmd" -Destination "$P\gepetto.cmd.new"
Move-Item -LiteralPath "$P\gepetto.cmd.new" -Destination "$P\gepetto.cmd" -Force
(Get-FileHash "$P\gepetto.cmd" -Algorithm SHA256).Hash.ToLower() -eq $new   # True
# 3 pin
[IO.File]::WriteAllText("$P\instance\gepetto.cmd.sha256", "$new  gepetto.cmd`n", [Text.UTF8Encoding]::new($false))
# 4 old-verb check, then the new verb's dispatch without an action
& "$P\gepetto.cmd" status; $LASTEXITCODE                            # as before the install
& "$P\gepetto.cmd" release; $LASTEXITCODE                           # 2, "no release tag given"
```

Then open Claude Desktop, start the tunnel and make one tool call per client in a new chat.
**Restore** when any check fails, or at a back-out, then the client calls again. `$P` as in step 1;
`$old` and `$bak` too when it is the same shell — in a new one (a back-out runs it after
stop, switch-back and start) the first line re-derives them from the one bridge backup:

```powershell
if (-not $bak) { $found = @(Get-ChildItem -LiteralPath $P -File | ? Name -cmatch '^gepetto\.cmd\.[0-9a-f]{12}\.bak$' | % FullName); if ($found.Count -ne 1) { throw "expected one bridge backup in $P, found: $found" }; $bak = $found[0]; $old = (Get-FileHash $bak -Algorithm SHA256).Hash.ToLower(); if (-not $bak.EndsWith(".$($old.Substring(0, 12)).bak")) { throw "$bak does not carry its own hash" } }
Copy-Item -LiteralPath $bak -Destination "$P\gepetto.cmd.new"
Move-Item -LiteralPath "$P\gepetto.cmd.new" -Destination "$P\gepetto.cmd" -Force
(Get-FileHash "$P\gepetto.cmd" -Algorithm SHA256).Hash.ToLower() -eq $old   # True
Remove-Item -LiteralPath "$P\instance\gepetto.cmd.sha256" -ErrorAction SilentlyContinue
Test-Path "$P\instance\gepetto.cmd.sha256"                          # False
& "$P\gepetto.cmd" status; $LASTEXITCODE                            # as before the install
```

The backup stays beside the forwarder. No sealed release changes either way; `materialize
-ForceForwarder` is not the bridge (it installs the source worktree's template, not the active
release's). Both blocks are executed line for line on a scratch ProdRoot by
`test_release_activate.py::TestActivationCycle::test_the_one_time_bridge_runs_as_documented_and_restores`.

### Legacy v1.0.x break-glass (PL)

Releases up to `v1.0.1` ship materialize, activate and switch-back only, without the fence. While `current` is one of them the `release` verb
refuses (exit 2, no entry) — true for the first release that ships the verb and after any switch-back
to a v1.0.x — and its own tools lack every guard above:

| v1.0.x tool | Missing |
|---|---|
| `activate.ps1` / `switch-back.ps1` / `-Resume` | a pending journal is finished at tool start before any check: no release lock, no writer listing, no holder probe, no re-verification of its target |
| new cut-over | target integrity, instance, ports/lifecycle lock and interpreter only: no release lock, no writer listing, no holder probe |
| `gepetto.cmd start` (no `--release`) | a planned `restore_snapshot` / `restore_seed` runs unattended |

Rules for a cut-over without the verb:

- Run the cut-over tools of the **newest release on disk** by absolute path
  (`releases\<newest>\tools\release\activate.ps1 -ReleaseId <id>`, `switch-back.ps1`, `activate.ps1 -Resume`,
  each with `-ProdRoot`); run without the flow's lock they are standalone cut-overs and take only a
  target with stores to return to (*Standalone cut-over*: a v1.0.x target needs the four base stores
  and `base.json`; a release that was never current is refused), and their fence probes run on the
  release production last ran on. Never run a v1.0.x copy while `activation.json` is not `done`.
- Before that: services stopped, Claude Desktop and every MCP client closed, the tunnel stopped (the
  fence lists, never ends, them), and `persistence snapshot --db <role>` per store from the outgoing
  `current` (production operator shell).
- Before a v1.0.x `start`: `persistence preflight --dry-run` from that release; a planned restore in it
  runs unattended at that start, so run it attended first (`recover --db <db>`) or do not start. A
  target that ships the verb starts with `"<ProdRoot>\gepetto.cmd" start --release` instead, which
  refuses such a restore and names its `recover` command. The dry run is a plan, not a proof: it
  does not evaluate the breaker counter, productive recovery authority or seed-rebuild success.

## Release lifecycle: RELEASE PENDING → PL GO / DEFER

A BL merged to master after T3 is **RELEASE PENDING**; nothing in a BL activates production. Before
**PL GO** the PL confirms a separately made, independent **external full backup** of the productive
state (`<StateRoot>` and `<ProdRoot>\instance`) with its presence, readability and
provenance recorded. No tool makes or reads it, and it is not the flow's stop-state snapshots. On
**PL GO** the operator runs
`<ProdRoot>\os.cmd release <tag> --source <worktree>` (or `<ProdRoot>\gepetto.cmd`, when the
current release has no `bin\os.cmd`; *release: the host entry* above), then the health and
post-start checks. A release that was never current goes live only through the verb: a standalone
`activate` refuses it (*Standalone cut-over*); the one exception is a new root without `current`,
which takes production over by an adoption of the tag its handed-over root runs (*Handover and
adoption*). On **DEFER** production stays on its current release; a later release
may carry several integrated BLs. A failed or blocked activation is an operational incident: no
automatic rollback, recovery or restore.

**Pre-activation operator contract.** A materialized but inactive release
is not production (`is_production_root()` requires `<release>\..\..\current` to resolve to the
executing release), so:

| When | From which code | Allowed |
|---|---|---|
| candidate materialized, `current` still the old release | the **candidate** `releases\<tag>\.venv` (`PYTHONPATH=releases\<tag>`, instance dir, neutral cwd) | `python -m <package>.persistence release-identity` — expected `release \| OK \| tag=<tag> \| … \| production=False`; inside the release flow also `release-preview`, `release-rehearse` and `release-receipt-check` (no live store opened; the invariant above) |
| productive DB check and stop-state snapshots before activation | the **previous active CURRENT** (`current\.venv`, the production operator shell) | `persistence status`, `persistence snapshot --db <role>` |
| after activation | the **new CURRENT** | `persistence status` (and the post-start checks) |

The candidate must not run `persistence status`, any `--dry-run` or any other store command against
`<StateRoot>`: they are refused there (`NOT_PRODUCTION_ROOT`), and they
are not write-free (`connect_read` opens the store read-write).

## Rehearsal mode

```powershell
pwsh -NoProfile -File tools\release\materialize.ps1 -Tag <tag> -Rehearsal -ReleaseId r1 -ProdRoot <rehearsal root>
```

`-Rehearsal` lets `-ReleaseId` name the
directory (one tag under two names for an activate/switch-back cycle) and writes
`"rehearsal": true`. A rehearsal release boots, but is never production:
`is_production_root()` answers `False`, so the boot's profile reconcile reports
`NOT_PRODUCTION_ROOT` (exit 2, startup continues) and no device is touched. The same holds for a
non-rehearsal release that `current` does not name; its pane titles read `DEV <release folder>`, not `PROD` (`EC/bootstrap/campaign.py::instance_label_from`).
`-NoSeal` is for tests only and needs `-Rehearsal`.

Rehearsal and production release authority stay apart by what the target root holds, not by
where it is (`release-common.ps1`, `Get-RehearsalTargetProblem`). A rehearsal release is refused
(exit 2, nothing changed) by `materialize -Rehearsal`, by `activate` and `switch-back` before the
lock (when the target's manifest -- for a pending journal its target, for `switch-back` also its old
current -- reads as a rehearsal; a journal at step `done` names nothing) and again on the verified
manifest under the lock, and by a journal resume, when the root
shows any of (a read the guard cannot complete refuses the same way):

| Case | The root shows |
|---|---|
| a | a release under `releases\` whose manifest says `rehearsal: false` |
| b | `current` or `previous` naming a non-rehearsal release, or present but not a junction to a readable `releases\<id>` |
| c | a release whose manifest is missing, unreadable or has no boolean `rehearsal`; an entry under `releases\` that is not a plain folder |
| d | `instance\runtime.local.json` binding a state root (`paths.data_dir`) that carries `gepetto-productive-state-root.json`, damaged or unreadable included, on the spelled path or its resolved physical path (junctions and aliases) or any ancestor of either |
| e | `instance\runtime.local.json` present but unreadable, not JSON, or without an absolute `paths.data_dir`; `instance` not a folder |
| f | no release (no `releases\` folder, or an empty one) but `activation.json` or `release-ops\handover\` |

Allowed: an absent or empty root, and a root holding only valid rehearsal releases and no
productive binding.

The other direction is guarded by the same reading (`Get-ProductionTargetProblem`). A new production
operation -- `materialize` without `-Rehearsal`, `release <tag>` (its prepare), or `activate` of a target
whose manifest does not say `rehearsal: true`, standalone or inside the release flow -- is refused
(exit 2) when the root shows:

| Case | The root shows |
|---|---|
| a | an entry under `releases\` whose manifest (read through a junction too) says `rehearsal: true` |
| b | `current` or `previous` naming a release whose manifest says `rehearsal: true` |
| c | a release that cannot be classified (an entry under `releases\` that is not a plain folder, or one without a readable manifest with a boolean `rehearsal`; `releases` itself not a plain folder), or a `current`/`previous` that is present but not a junction (or other directory link, as `Get-ReleaseJunction` reads it) to a release of this root with such a manifest (dangling, outside the root, a plain folder), at a root without positive production evidence; behind a `releases` junction the entries are still read for a, but none is evidence |

Positive production evidence only classifies the root and replaces no other check: a manifest saying
`rehearsal: false` (never the activation target's own, its name compared case-insensitively), or a valid productive marker (exactly
`{kind, schema_version: 1}`, read without Python) on the state root `instance\runtime.local.json`
binds. A damaged, unreadable or ancestor-only marker is no evidence (it still refuses a rehearsal).
Allowed: an absent or empty root, production releases only, and production evidence beside damaged
releases. With positive evidence a pointer of case c is allowed here; the activation and recovery guards
(`Get-ReleaseJunction`) stay binding and unchanged. `materialize` and `release` (prepare) refuse
before anything is created; `activate` refuses before its own lock
(inside the release flow the flow's lock is already held) and before the implicit resume of a pending
journal (which stays for an explicit `-Resume`), and again under the lock on the verified manifest
right before the fence, naming what that run already changed. Refusal text: `<tool>: refused: a production
release is never materialized or activated at a root that holds rehearsal releases or cannot be
classified: <problem>; nothing was changed`.

Recovery is not judged by this rule: an explicit `-Resume`, `switch-back` (its emergency proof
included), an adoption's `-Resume` and `-Cancel` and the resume fence run as before, with every check
they had; a damaged release beside production evidence blocks neither them nor a new production
release. An adoption needs no rule of its own: its target root holds only the adopted release, with
`rehearsal: false`, and no `current`/`previous` (#3); `rehearsal: false` is checked again at #13.
Inside `release <tag>` the rule runs in the active release's `release-prepare.ps1`, after the handover
check and before anything is written, and -- when the tag carries it -- again in the tag's own
`materialize.ps1` and the candidate's own `activate.ps1` (the flow). Version boundary: the prepare check is the active
release's, so it protects a candidate tag whose own tools predate the rule for as long as the active
release carries it; returning to older release tooling (an active release from before it) restores
that tooling's former guarantees, no more.

## Tests

`os_organism/E3/devtools/tests/test_release_materialize.py`,
`test_release_activate.py` (Family `dev.release_tooling`, triggered by
`tools/release/**`). Scratch ProdRoots only; offline. The one full chain
(`test_a_confirmed_release_stops_production_and_snapshots_every_database`: forwarder → entry → prepare →
materialize → confirm → stop → snapshots → activate → start → identity → receipt) ends PASS on a candidate
whose venv the materializer synced from its own `uv.lock` (PyYAML, pydantic, pinned as this repository
locks them, from uv's local cache — a `uv sync` of this worktree fills it). Only the MainHost entry
modules are stubs; the outgoing fixture releases borrow the suite's site-packages for the probes. Both
the candidate and the outgoing releases carry this worktree's persistence, config, MK governance and EC
registry code with their reference artifacts, so the preview and the final rehearsal run for real; a
case makes its difference by editing the outgoing release's reference artifact (the candidate stays
sealed-identical) and, for an approval, by placing a Governance store that holds the conflicting row.
The whole-chain cases (preview → rehearsal → receipt check → FREEZE → build → cut-over → start) mark
the scratch state root and make the outgoing copy a production release (`rehearsal` lives in
`release.json`, outside `tree_digest`), so the real admission of the build decides: a pending Access
migration (production one migration behind, declared by the candidate), a Governance and a Registry
ADD, and an approved conflict exception. The cut-over cases run on releases r1 and r2 capable of store
generations whose generations two real flows built once per module (r0 → r1 → r2); the pre-generation
outgoing and target sides (a first transition, a return to a legacy release) keep their own cases.
