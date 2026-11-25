# tools/release — release roots

This README is the canonical FACT_SHEET for `tools/release/`.

`materialize`, `activate` and `switch-back` turn a git tag into a sealed, self-verifying release
root and switch a production root between releases; they never start, stop or restart a service
and print the next command. `<ProdRoot>\gepetto.cmd release` is the single address of a whole
release operation: its flow stops production once, after a typed PL confirmation, and starts the
new release once. Operator Golden Paths (cutover, abort, emergency restart):
`D:\Gepetto_PM\Core\Runbook.md`.

| File | Role |
|---|---|
| `materialize.ps1` | tag → `<ProdRoot>\releases\<id>\`: export, venv, bytecode, Caddy, inventory, manifest, seal, forwarder |
| `activate.ps1` | journaled cut-over `current` → `releases\<id>` (`previous` → the old current) |
| `switch-back.ps1` | journaled cut-over back to `previous` (current ↔ previous) |
| `release-common.ps1` | shared verification, release fence, journal and junction code (dot-sourced) |
| `release-entry.ps1` | host entry of `<ProdRoot>\gepetto.cmd release <tag> --source <worktree>`: binds ProdRoot and source, hands over to the next stage |
| `release-prepare.ps1` | the outgoing release's prepare stage: tag → approved commit → clone → the tag's own `materialize.ps1` → the candidate's flow |
| `release-flow.ps1` | the candidate's flow, run from `releases\<tag>` by absolute path: PREPARED (manifest, pin, `production=False`), PREVIEWED (the candidate's `release-preview`, its own fence probes, the emergency-proof exercise, the failed-release guard), SNAPSHOTTED (confirmation, lock, writers, stop, holder proof, snapshots), REHEARSED (the candidate's `release-rehearse`, one y/n per required approval, then `release-receipt-check`), SWITCHED (the candidate's `activate.ps1`), MIGRATED (the new release's `release-migrate`), then `start --release` and the identity: PASS / DEGRADED / INCOMPLETE / FAILED_AFTER_STOP, receipt in `release-ops\` |
| `gepetto.cmd` | forwarder template, installed as `<ProdRoot>\gepetto.cmd` |
| `caddy.lock` | the Caddy every release carries: `{version, url, zip_sha256, exe_sha256}` |

All of them need PowerShell 7.4+ and run without elevation. `materialize.ps1` runs
from a dev checkout (it needs git, uv and `%SystemRoot%\System32\tar.exe`) and
refuses while `tools/release` has uncommitted changes. `activate.ps1` and
`switch-back.ps1` call Python only by subprocess: the manifest reader on their own
root's interpreter (`<root>\.venv`), the fence's probes on the outgoing release's; every release carries them under
`releases\<id>\tools\release\`, so they also run from a release, independent of
any worktree.

## Layout

```text
D:\Gepetto_Prod\
  releases\<tag>\    sealed: git-archive export + .venv + pyc + Caddy + Observer + release.json + release.files.sha256
  current  -> releases\<tag>    junction (the launch address)
  previous -> releases\<old>    junction (last known-good; absent until the first cut-over after v1.0.0)
  instance\          runtime.local.json, client_topology.local.json, gepetto.cmd.sha256 (operator pin; never in a release)
  activation.json    cut-over journal
  release.lock       held while a release tool or the release flow runs (never broken automatically)
  gepetto.cmd        forwarder (stable address for shortcut and MCP clients)
  tools\cache\       verified Caddy archive (caddy-<version>.zip)
  tools\OpenAITunnelclient\   machine-local tunnel drop (no script creates or restores it)
D:\Gepetto_State\    data_dir: registry\ governance\ access\ assessment\ log\ epoptis\ dist\ release\ deploy-locks\ deployment_targets.yaml
                     gepetto-productive-state-root.json (operator-created marker)
                     epoptis\observer\ (the production Observer's state_dir; created by its first start)
D:\Gepetto_Local\machine-config\observer.local.json
                     the Observer's machine file (machine-local, never in a release or in Git): one
                     entry per instance; production's is `production` (port 8900)
```

Production's ports are the
8xxx defaults (`instance\runtime.local.json`: access 8100, router 8000, caddy 8080; M2 8200 and
WorkerBee 8300 from `config\runtime.json`); dev lanes run on their own blocks (Lane 1 18xxx,
Lane 2 28xxx) from their worktree `Gepetto\config\runtime.local.json`. The Observer's port is not
configured: it is Caddy + 820 (production 8900, Lane 1 18900, Lane 2 28900), and MainHost, the
Observer lane command and the fence find the instance by that port in the machine file. Without
an entry for it MainHost does not start the Observer (`START_CHECK_REFUSED`, `DEGRADED_USABLE`;
`Gepetto/EC/bootstrap/FACT_SHEET.md`) and every activate, switch-back and release refuses at the
fence (*Fence*, row Observer).

## Golden Path entries

| Who | Entry | Runs |
|---|---|---|
| Production lifecycle | `D:\Gepetto_Prod\gepetto.cmd start\|stop\|status\|restart` | forwarder → `current\Gepetto\bin\gepetto.cmd` (release wrapper) with `GEPETTO_INSTANCE_DIR=<ProdRoot>\instance` |
| Production MCP clients | `D:\Gepetto_Prod\gepetto.cmd mcp` (command + single arg `mcp`) | forwarder → `current\Gepetto\bin\gepetto-mcp.cmd`; prints nothing on stdout |
| Release operation (once the bridge below is done) | `D:\Gepetto_Prod\gepetto.cmd release <tag> --source <worktree>` | forwarder → `pwsh -NoProfile -File current\tools\release\release-entry.ps1 -ProdRoot <ProdRoot> …` |
| Productive operator commands (`persistence`, `registry.cli`, `EC.profiles`, deploy, assessment) | the production operator shell, `D:\Gepetto_PM\Core\Runbook.md` (release interpreter `current\.venv`, instance dir, cwd outside every worktree) | release code against `D:\Gepetto_State` |
| A dev lane | `<lane root>\Gepetto\bin\gepetto.cmd …` | the worktree, its own ports and `<lane root>\Gepetto\var\data`; never production |

Audit triad for every productive path: **code origin** = `D:\Gepetto_Prod\current` (the release
wrapper or `& $GP -c "import Gepetto;print(Gepetto.__file__)"`, never a worktree) · **mutation
destination** = `D:\Gepetto_State\<role>` · **binding verified** = `release-identity` ends
`production=True`.

**Refusals in force.** Off the active CURRENT (a dev lane, a rehearsal, or a materialized but
inactive release): profile reconcile, `deploy`/`deploy-profiles`/`bootstrap` and the Registry
write hook refuse `NOT_PRODUCTION_ROOT` before any binding read; `RegistryStore` refuses a marked
productive DB (`NOT_PRODUCTION_ROOT`) and any absent DB (`REGISTRY_MISSING`, nothing created); the
persistence CLI refuses every command that may open a store on the marked root, `status` and
`--dry-run` included (not guarded, because they open no live store: `release-identity`,
`resilience-policy-check`, `release-preview`, `release-rehearse`, `release-receipt-check`,
`release-store-check`); the
Assessment CLI refuses a productive target without a release-source proof (`SourceRefusal`), and a
run that needs the QUALIFICATION oracle refuses `OracleNotReady` before its scope exists; Epoptis
exits 4 for a reports or cache dir inside a release.

## materialize

```powershell
pwsh -NoProfile -File tools\release\materialize.ps1 -Tag <tag> [-ProdRoot D:\Gepetto_Prod] [-ForceForwarder]
```

| Step | Does |
|---|---|
| preflight | among the refusals before anything is created: the tag's tree must carry `Gepetto/E3/assessment/{pyproject.toml,uv.lock,.python-version}` (read with `git ls-tree`, not from an extraction) |
| 1 | refuse when `releases\<id>` exists, then create it |
| 2 | `git archive --format=tar -o <tmp>\<tag>.tar refs/tags/<tag>` with `core.autocrlf=false`, `core.eol=lf` → `source_digest` |
| 3 | `tar.exe -xf` into the release; `uv.lock` → `lock_digest` |
| 4 | `uv sync --frozen --no-dev --python-preference only-managed` (root world) |
| 5 | `python -m compileall -q Gepetto` |
| 5b | the same sync for the Assessment world, `--project Gepetto\E3\assessment` → `Gepetto\E3\assessment\.venv`; after step 5 so compileall never walks the nested venv; its files are tree content (step 7), not part of `venv_digest` |
| 6 | Caddy from `caddy.lock`: cache hit when `zip_sha256` matches (a mismatching cache entry is discarded), else one download, verified, cached; `caddy.exe` verified against `exe_sha256` and placed at `Gepetto\EC\caddy\runtime\caddy.exe` |
| 6b | for both venvs, root and Assessment: the uv-managed interpreter exists under `uv python dir` and reports the release's Python, which each world's own `.python-version` pins |
| 6c | the Epoptis Observer (BL-192 AP-9): the tag's own lane command `Gepetto\Epoptis\dependency_reporting\Invoke-Observer.ps1 build -ReleaseCommit <commit>`, run from the release directory, builds the crate from the extracted sources (offline, `--frozen`, `/Brepro`, its target directory outside the tree and removed afterwards) and places `Gepetto\Epoptis\observer\bin\epoptis-observer.exe` and `epoptis-observer.receipt.json` (receipt schema 1: `commit` = the tag commit, `dirty` false, `lane_root` the release directory); the materializer checks both files are there and that the receipt names this commit and this binary. Needs the pinned Rust toolchain and the offline crate cache on the materializing host. A failure ends as `FAILED at step 6c (observer): …` |
| 7 | `release.files.sha256` → `tree_digest`; `venv_digest`; `release.json`; full self-check |
| 8 | seal (below) and prove it: a new file and an append must fail |
| 9 | install `<ProdRoot>\gepetto.cmd` when absent (kept otherwise; `-ForceForwarder` replaces it); print the activate command |

**The installed forwarder is kept.**
Materialize while production runs **without** `-ForceForwarder`; replacing the installed forwarder is
a PL-approved operational step (the bridge below), never a side effect of a materialization.

Exit 0 materialized and self-checked · 1 a step failed, named, and the partial
release was removed (unsealed first) · 2 refused before anything was created.
Measured (rehearsal of a tip carrying the Assessment venv, 2026-10-30): 235 s with a
Caddy download; 22,383 inventory lines, 691.6 MB.

**Manifest v1** (`release.json`, closed key set, read by
`Gepetto/persistence/state_root.py`): `schema_version`, `tag`, `commit` (40 hex),
`source_digest`, `tree_digest`, `lock_digest`, `python`, `uv_version`,
`materializer_version` (the `tools/release` tree), `caddy {version, sha256}`,
`venv_digest`, `rehearsal`, `materialized_at`.

- `tree_digest` = sha256 of `release.files.sha256`: one `<sha256>  <path>` line
  per file, ordinal order, LF, over the whole tree except `.venv/`,
  `__pycache__/`, `Gepetto/EC/caddy/runtime/caddy.exe`, `release.json` and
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
icacls "D:\Gepetto_Prod\releases\<id>" /remove:d *<operator SID> /t
Remove-Item -LiteralPath "D:\Gepetto_Prod\releases\<id>" -Recurse -Force
```

Only a release that neither `current` nor `previous` names, with production's services stopped or the
release never started. Remove the `current`/`previous` junctions as links
(`[IO.Directory]::Delete(<link>, $false)`) before deleting a ProdRoot recursively.

## activate, switch-back, resume

```powershell
pwsh -NoProfile -File tools\release\activate.ps1 -ReleaseId <id> [-ProdRoot D:\Gepetto_Prod]
pwsh -NoProfile -File tools\release\switch-back.ps1 [-ProdRoot D:\Gepetto_Prod]
pwsh -NoProfile -File tools\release\activate.ps1 -Resume [-ProdRoot D:\Gepetto_Prod]
```

Each run holds `<ProdRoot>\release.lock` (created exclusively; an existing one is refused and never
broken). `activate -ReleaseLock <token> -Commit <sha>` is the release flow's call: it uses the flow's
lock (token and parent pid must match), checks the target manifest is `-Tag @ -Commit`, and refuses
any pending journal that is not that cut-over.

Preconditions of the target (refusal = exit 2, nothing changed): `releases\<id>\release.json` is
manifest v1; not a rehearsal on the default ProdRoot; full verification (canonical list =
`tree_digest`, every listed file matches, no unlisted file, `venv_digest`, `caddy.exe`) naming the
first mismatching path; the step-6b interpreter check; not already current. `switch-back` refuses
when there is no `previous`.

The fence's Observer proof runs the lane command of the root the running tool belongs to: in a
release its sealed binary (step 6c). Run from a worktree (`tools\release\activate.ps1` above), it
needs that worktree's own Observer binary: build it first
(`Gepetto\Epoptis\dependency_reporting\Invoke-Observer.ps1 build`), else the fence refuses with
`… the lane command refused: no binary at …`.

**Fence** — immediately before every journal resume (and on every `-Resume`) and again
immediately before every new cut-over; any failure = exit 2, no junction and no journal changed:

| Check | Refused when |
|---|---|
| release lock | missing, or not this operation's |
| instance | `instance\runtime.local.json` missing |
| services | a listener on any port the instance configures, or a live / unverifiable lifecycle lock; or a port observation that was not made or not reported (`cannot prove the services stopped: the port observation was not made (<by>: <reason>)` / `… does not say whether it was made`) — the TCP table could not be run, exited non-zero or had no readable row; configuration that does not load refuses the same way. When the answering release's `PortObservation` has no `unobserved` field, a witness read of the TCP table through psutil decides (`the witness TCP table (psutil) could not be read: …` / `answered without a row`), and its listeners on those ports count too. A pass prints `[fence] port observation made (by the probe\|witness)` |
| Observer (BL-192 AP-9, Part B D1.2) | the instance's Observer is not proven absent. The Observer port is the outgoing code's Observer fact, else Caddy + 820, derived by the fence itself (an outgoing release older than the Observer). The proof is the `probe <port>` of the Observer lane command (`Gepetto\Epoptis\dependency_reporting\Invoke-Observer.ps1`) of the release or checkout the running tool belongs to: read-only, it stops, signals and writes nothing. It passes only on "not running" (exit 4: no control pipe and no stop event) **and** no listener on that port. It refuses, naming what was found: `… is running: <probe line>` (also an Observer without its listener), `… the probe cannot tell: …`, `… the lane command refused: …` (no instance entry for the port in the machine file, binary or receipt missing), `no lane command at <path>`, or `… is not running, but its port <n> is held (pid …)`. A pass prints `[fence] Observer absent: port <n> free; <probe line> (<where the port came from>; probe by <lane command>)`. The same proof runs in switch-back's emergency fence, with the binding's Observer port, else its Caddy port + 820. There is no target check for older releases (H17): they pass the same fence |
| writers | any MCP adapter, tunnel or uninspectable python of this ProdRoot (the flow's writer rules below); one check, no prompt; never ended |
| stores | any DbSpec file or sidecar HELD or UNKNOWN (the flow's holder probe below); an absent store is held by nobody and is printed `ABSENT` — the tools never create or restore one, and a switch says nothing about instance readiness (the flow's snapshot stage still needs all four present) |

The probes run on the release production last ran on (a pending journal's `old_current`, else
`current`; the tool's own root only on a first cut-over), never on the target.

**Switch-back's emergency proof.** After a failed release, `current` is that release, and
switch-back's probes (and, run from it as the way back runs it, its manifest reader) are its code on
its interpreter. When one of them **does not run to an answer** — no interpreter, a non-zero exit, no
JSON — switch-back may prove the same facts a second way; when they run and answer a problem (a
listener, a held lock, a store), they refuse as always and the second way is never tried.

- **When it applies** (read as data, no Python of any release): `current` is release X; X's
  `release.json` tag and commit equal the newest receipt in `release-ops\` naming X (every receipt
  there must parse, else which is newest is unknown); that receipt is named by its `attempt_id`, is
  for this ProdRoot, reached `SWITCHED` or later and ended `FAILED_AFTER_STOP` or `INCOMPLETE`;
  `previous` is its `outgoing_release_id`; the journal is `activate` `previous → X`, `done`; and it
  holds exactly one well-formed binding `candidate probes before the stop` for X (the candidate's
  fence probes before the stop, below). Anything missing or contradictory: today's refusal, with `(no emergency proof: <reason>)`.
- **What it proves**, from the binding, with PowerShell and OS reads only; every read fails closed
  (an error or an empty answer refuses): the release lock is this operation's and the instance is
  configured (as today); no listener on any bound port (`Get-NetTCPConnection`); the bound lifecycle
  lock absent, or its holder pid gone (a live pid, even a reused one, refuses; an unreadable lock
  refuses); no process — other than this tool's own ancestry — whose image, command line or loaded
  modules lie under `releases\X` or `current` (a python or tunnel-client whose command line or modules
  cannot be read refuses after the writer check's three re-asks); no writer (the writer check as
  today); every bound store and sidecar passes the holder test (absent counts as free).
- **The target** is verified with nothing weakened: when the failed release's manifest reader did not
  run, the target's manifest is read by the target's own interpreter and code — as `activate` reads
  its target when it runs from it — and the full PowerShell verification and interpreter check follow
  unchanged. The journal and the re-point are the normal ones.
- **It prints** `[fence] the probes of releases\X did not run: <why>`, `[fence] emergency proof: the
  failed attempt of releases\X, from its receipt <path>`, then `[fence] emergency proof (receipt
  <path>): no listener on <n> bound port(s) (<keys>); lifecycle lock <state>; no process of releases\X
  or current; no writer` and the store lines; refusals keep today's shapes (`services are running:
  listener on port …`, `a lifecycle lock is held (…)`, `BLOCKED: the process table cannot be read …`,
  `BLOCKED: not provably free: …`), plus `BLOCKED: processes of releases\X are running: …`.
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
finishes what the journal says) reads `release-ops\*.json` as data before its preconditions, and the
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
- **Binding entry:** the tools of the newest release on disk (Runbook rule). A sealed older release's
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
| none / `done` | fence (on `-Resume`), then the tool's own work; pointers and journal unchanged by the resume |
| `intent` / `previous_done` / `current_done` | finished behind the fence from the journal alone, then the tool's own work (an `activate` of the release just finished then refuses "already current") — only if the pointers are a state that interruption leaves (`intent` current = old current; `previous_done` previous = old current, current old / absent / target; `current_done` both re-pointed) **and** its target passes the preconditions above (manifest, rehearsal rule, full verification, interpreter; "already current" is not one of them). A failing target refuses naming the check; journal and pointers stay byte-equal; way out: Runbook, Golden Path: Release Roots |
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

`switch-back.ps1` re-points the junctions only. It is **not** a data rollback: stores under
`D:\Gepetto_State` stay as the newer release left them.

## release: the host entry

```powershell
D:\Gepetto_Prod\gepetto.cmd release <tag> --source <absolute path of the source worktree>
```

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
the `-ProdRoot <ProdRoot>` pair. The forwarder itself refuses (exit 2, stderr) when the active release
ships no entry — true of every release up to `v1.0.1`. After the checks the entry hands over,
in-process, to `release-prepare.ps1` beside it (`-Tag -Source -ProdRoot`, the stage's exit code is the
entry's); a release without that stage refuses "carries no release flow yet". The entry itself never
materializes, stops a service or moves a junction.

**Prepare** (`release-prepare.ps1`, the outgoing release's):

| Step | Does | Refusal (exit 2) / failure (exit 1) |
|---|---|---|
| 1 | `current` and its absolute `releases\<id>` path (the outgoing release) | no `current`; `current` is already `<tag>`; `releases\<tag>` exists — an inactive one is named with its exact unseal + delete line (`icacls … /remove:d *<SID of its Deny ACE> /t; Remove-Item … -Recurse -Force`), the previous release never |
| 2 | `refs/tags/<tag>` → one commit in the source; prints the **local** `origin/master` tip and when that ref was last updated (reflog; commit date without one) — nothing is fetched | no such tag; no `origin/master`; the commit is not contained in it |
| 3 | `git clone --local --no-hardlinks --no-checkout` of the source into `%TEMP%\gepetto-release-prepare-<guid>\source`, detached at the commit (never inside the source or `releases\`); a dirty source worktree does not matter | clone not at the commit (1) |
| 4 | the clone's own `tools\release\materialize.ps1 -Tag <tag> -ProdRoot <ProdRoot>` (the tag's materializer, unchanged, never `-ForceForwarder`); the clone's HEAD is checked before and after | materializer refusal → 2, failure → 1 (it removes its own partial release) |
| 5 | the work dir is removed on every path and the removal checked; a failed removal is a stderr warning, never fatal | — |
| 6 | `pwsh -File <ProdRoot>\releases\<tag>\tools\release\release-flow.ps1` with `-Tag -Commit -ProdRoot -Candidate -Outgoing`, all absolute; its exit code is the operation's | the candidate ships no flow → 2 (it stays materialized, inactive) |

Prepare never deletes a release: a candidate whose flow refuses stays in `releases\` (inactive;
removing it is the documented unseal + delete).

**Flow, leg 1 — PREPARED** (`release-flow.ps1`, the candidate's own): it runs from `-Candidate`, which
must be `<ProdRoot>\releases\<tag>`; the candidate manifest names `-Tag`/`-Commit`; the installed
`<ProdRoot>\gepetto.cmd` hashes to the pin; the candidate's own `state_root` on its own interpreter
reports `release | OK | … | production=False` (the predicates `release-identity` prints, without the
CLI's imports; one file read, no store opened). It then prints `[PREPARED]` with tag, commit, candidate,
current (and the outgoing path), previous, the `prunes` lines and per store `kept <store>: <n> release
restore point(s), <bytes> bytes (…)`. It also refuses when `current` no longer names the
outgoing release prepare resolved.

**Invariant until SWITCH.** Only the **outgoing** release's code, on its own interpreter (`-I`, its root
first on `sys.path`, `GEPETTO_INSTANCE_DIR=<ProdRoot>\instance`), opens live productive stores. The
candidate's code (the same way, on its own `.venv`, a direct child of the flow's pwsh) may read the
verified snapshots as files, work on copies outside the productive state root, and read release trees
and local input files; it writes no productive store and triggers no device action before SWITCH. The
flow is the only writer of the receipt.

**Flow, preview — PREVIEWED** (after PREPARED, before the confirmation): the candidate's
`python -m Gepetto.persistence release-preview --outgoing-root <outgoing> --instance-dir <ProdRoot>\instance`
(classes and lines: `Gepetto/persistence/FACT_SHEET.md`, "Release preview, rehearsal and receipt check"). Its lines are
echoed as `    | …`, its JSON result is kept as the observation `release preview`. Exit 1 (a BLOCK) or 3
(refused) → BLOCKED (2), nothing stopped; any other exit or no JSON result → FAILED (1). Exit 0 prints
`[PREVIEWED] <n> WARN, <n> INFO, no BLOCK; changes expected: <bool>`.

Two rules of the reference judgement, as delivered:

- **The shipped v1.5.0 governance baseline.** v1.5.0 shipped it at `schema_version` 6 beside its
  own migration head 7. As the **outgoing** artifact it is accepted only byte for byte (its sha256,
  declared version 6 and tree head 7 all match the one entry in `reference_intake`); only the version
  label is waived, every other check stays, and the preview prints
  `WARN governance OUTGOING_VERSION_LABEL_ACCEPTED: …` with label, versions and sha256. Any other
  stale or invalid artifact, and a candidate with a stale label, stays `BLOCK … REFERENCE_SOURCE_INVALID`.
  Temporary: removed once v1.5.0 is neither `current` nor `previous`.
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

**Flow, leg 2 — SNAPSHOTTED.**

| Step | Does | Ends with |
|---|---|---|
| confirm | PREPARED lists every restore point retention will delete (`prunes`); the PL types the tag, or exactly `<tag> prune` when that list is not empty | anything else or end of input → CANCELLED (2), nothing changed |
| lock | `<ProdRoot>\release.lock` created exclusively, one JSON line `{pid, op, tag, host, started_at, token, attempt_id}` — `pid` the flow's pwsh, `op` `release`, `token` the one it hands to `activate -ReleaseLock`, `attempt_id` this attempt's receipt name (exactly the key set persistence's release admission reads); removed on every end | an existing lock → refusal (2) naming its holder; never broken automatically, the PL deletes it after checking |
| writers | process table: every MCP adapter (`adapters.mcp_adapter`, `gepetto-mcp`, `gepetto.cmd mcp`) and tunnel (`tunnel-client.exe`, `start_chatgpt_mcp`) process is a writer — bound (its path or command line names this ProdRoot) or not — unless it, or its nearest ancestor that names any root (`<root>\.venv\`, `\Gepetto\bin\`, `\tools\OpenAITunnelclient\`, `\gepetto[-mcp].cmd`), names only provably **different** roots: a git checkout, or a release / ProdRoot none of whose `release.json` is this ProdRoot's (content compared, so a path alias still counts as this root). An unreadable command line, a missing parent or a reused pid ends the walk unproven. **Any** `python*.exe` / `tunnel-client.exe` with an unreadable command line is `unknown` unless it has exited. Listed, **never ended** — a tunnel line shows `taskkill /PID <pid> /T /F` for the PL to run; Enter re-checks, 3 checks | `abort`/end of input → CANCELLED (2); still listed after 3, or the process table unreadable → BLOCKED (2) |
| stop | `"<ProdRoot>\gepetto.cmd" stop` with the outgoing root as cwd (the wrapper's `python -m` puts the cwd ahead of `PYTHONPATH`), then the bootstrap's port/lock proof on the outgoing code (a port observation not made is no proof). Exit 3 is named: `MainHost stop returned exit 3: the Observer was not stopped (MainHost stopped the other services only); nothing was snapshotted or switched -- close the Observer's pane, then run the release again`. Before SWITCH the cut-over's fence proves the Observer absent (above) | non-zero exit or proof failed → 1, state ATTEMPTED |
| quiet | after STOPPED, immediately before the first snapshot: the writer listing once more (no prompt, no retry), then every DbSpec file and its `-wal`/`-shm`/`-journal` opened exclusively (no SQLite connection, no WAL fold): FREE / HELD (sharing or lock violation) / ABSENT (sidecars only) / UNKNOWN (any other error, e.g. access denied). This holder test is side-effect free; persistence's own holder probe (in `restore`) is side-effect free on Windows only and takes an SQLite lock on the live file elsewhere | any writer (`BLOCKED: a writer appeared after the stop: …`), or anything but FREE/ABSENT (`BLOCKED: not provably free: …`) → FAILED_AFTER_STOP (1), no snapshot taken, `restart` line |
| snapshot | before **each** one the prune lists are re-read and must equal the confirmed ones; then `persistence snapshot --db <name>`, `PRAGMA integrity_check` (read-only) + sha256 of the file it names; then the rename out of the manual pool (*Release restore points*) and the same check on the renamed file | a moved prune list, a failure, an existing rename target or a failed rename → 1, no further snapshot or deletion, no cut-over |
| rehearse | the candidate's `release-rehearse --receipt <receipt> --outgoing-root <outgoing> --scratch-dir <scratch> --instance-dir <ProdRoot>\instance`; `<scratch>` = `%TEMP%\gepetto-release-rehearse-<attempt_id>`, created fresh, refused inside the ProdRoot or the state root, removed afterwards (a failed removal is a stderr warning); it reads the receipt file (a receipt that could not be written never gets here: the receipt rule below). Lines echoed; observation `final rehearsal`. **NO-CHANGE** → `rehearsals` stay empty; **PASS** → the returned `rehearsals` go into the receipt; **APPROVAL_REQUIRED** → per approval its text block and one question: `y` or `yes`, in any case, approves; anything else declines, an empty line and end of input included (observation `PL approval <n>/<N>` with the answer); after the last approval the approval entries go into `approvals` and the rehearsals into `rehearsals` | exit 1 (BLOCK) or 3 (refused) → FAILED_AFTER_STOP (1); a declined approval → CANCELLED (2), no approval and no rehearsal written; both: no cut-over, services STOPPED on the unchanged release, `restart` line; any other exit or no JSON result → FAILED_AFTER_STOP |
| receipt check | after REHEARSED, on every release: the candidate's `release-receipt-check --receipt <receipt> --rehearsal-result <file>`, the file holding the JSON line `release-rehearse` printed last (in `%TEMP%\gepetto-release-check-<attempt_id>`, removed afterwards). It proves every record in the written receipt still matches its `record_digest` and that `rehearsals` and `approvals` equal the rehearsal's result as canonical JSON: a value the flow's own JSON round trip changed is caught before the cut-over. Observation `receipt check` | exit 1 (a mismatch) or 3 (refused) → FAILED_AFTER_STOP (1) as a blocking rehearsal: no cut-over, current unchanged, `restart` line |
| cut-over | the candidate's own `releases\<tag>\tools\release\activate.ps1 -Tag -Commit -ReleaseLock` by absolute path, the candidate as cwd: the fence (above), then the journaled re-point; then the flow proves current = candidate, previous = outgoing, journal `activate → <tag>` `done`, and the port/lock proof once more | activate refused or failed, or any of it unproven → 1; the end block shows the pointers as they are |

Retention: `snapshot` keeps the newest 10 `manual` snapshots per DB; when 10 exist the next one
**deletes the oldest manual restore point**. `auto`, `pre_migration` and `pre_restore` snapshots are never
pruned by it (each of those tags prunes only itself, at 10).

**Release restore points.** Each stop-state snapshot is first written by the outgoing release's
`persistence snapshot` as `manual` (it enters the manual pool, so the PREPARED prune prediction holds),
verified, and then renamed by the candidate's flow to `<stem>.<ts>.v<n>.release_<hex>.snapshot.db`,
where `<hex>` is the attempt id's last 8 hex. The rename never overwrites: an existing target, a sidecar
beside the snapshot or a failed move ends the flow before the cut-over (exit 1). The renamed file is
verified again, and only it goes into the receipt, with that sha256. A file renamed but not recorded is
named in the failure line. No producer prunes the `release_` tag, so no manual snapshot can delete a
restore point a receipt names. Restore, recover, `release-store-check` and the way back find snapshots by
path or by `<stem>.*.snapshot.db`, so they read these files as before. PREPARED prints, per store, how
many release restore points are kept and their size (`kept`). **These files accumulate until BL-195
decides retention.**

**Flow, migration — MIGRATED** (after SWITCHED, before the start, on every release): phase `MIGRATING`
is saved, then the new release's `python -m Gepetto.persistence release-migrate --release-lock <token>`
runs with `GEPETTO_INSTANCE_DIR=<ProdRoot>\instance`. Its admission requires the lock holder as its
parent, so the flow starts the venv's base interpreter itself, as its direct child, with
`__PYVENV_LAUNCHER__` naming the venv's `python.exe` (what the venv launcher would pass it). One
authorization covers its migrations, Governance ADDs and Registry ADDs; the first failure stops the run
(persistence FACT_SHEET, "release-migrate"). Its stdout and stderr lines are echoed and kept in the
receipt's `migration` (`exit`, `lines`, `pre_migration_snapshots` = each
`<db>: pre-migration snapshot -> <path>` line), plus what those lines prove: `roles` and `store_state`
(*The way back* below). A release without work prints `release-migrate | NO-OP | …`. Exit 0 → phase
`MIGRATED`, then the start. Any other exit (a failure, or a refusal `release-migrate | REFUSED | …`
before any write) → FAILED_AFTER_STOP and **no start**. The end block shows `current`, `previous`, one
`migration` line per role and per ID as release-migrate printed it (APPLIED, FAILED, UNTOUCHED, NO-OP,
`ADD <id> ADDED|FAILED|UNTOUCHED`), each pre-migration `snapshot`, one `store` line per role, the proven
`stores` state and the way back for it.

### The way back

After any end between the cut-over and a proven start, the end block states the **proven store state**
and prints the attended way back for it, numbered and complete with paths and flags. The flow itself restarts, retries, restores and switches back nothing.

**The store state** (`receipt.migration.store_state`) is read from `release-migrate`'s own lines,
never from the exit code or the terminal alone:

| State | Proven by | Stores |
|---|---|---|
| `NOT_STARTED` | `release-migrate` was never launched (a failure before it, or the receipt not written at SWITCHED / MIGRATING) | unchanged |
| `REFUSED_BEFORE_WRITE` | a non-zero exit with a `release-migrate \| REFUSED \| …` line and no role, ID or `NO-OP` line | unchanged |
| `COMPLETED` | exit 0, no `REFUSED` line, no `FAILED` role or `ADD … FAILED` line, and at least one role, ID or `NO-OP` line | at the new release's state (a start after it may have written too) |
| `CHANGED` | a non-zero exit after role or ID lines | as the lines leave them |
| `UNKNOWN` | anything else: no line it owns, a traceback, a line for an unknown role, a `REFUSED` line beside role lines, exit 0 beside a failure, or launched and left no record | treated as changed |

`receipt.migration.roles` = per role `{db, from, reached, changed, added_ids}` (versions as integers,
`null` where no line names them; `changed` `null` where nothing proves it either way — also for a role
whose migration FAILED at `v<n> -> v<n>`: the runner's write connection sets `journal_mode=WAL`, a
persistent header change, before the failed transaction begins, so its file is not proven unwritten).

**The way back per state** (the production operator shell, `$GP` = `<ProdRoot>\current\.venv\Scripts\python.exe`,
which names the new release until the switch-back and the outgoing one after it. **Limit:** every
`release-store-check` and `restore` before the switch-back runs the failed release's code on its
interpreter; only switch-back carries the emergency proof, the restores and store checks do not;
*A restore or store check that cannot run* below):

| State | Printed, in this order |
|---|---|
| `NOT_STARTED`, `REFUSED_BEFORE_WRITE` | `pwsh -NoProfile -File "<candidate>\tools\release\switch-back.ps1" -ProdRoot "<ProdRoot>"`; `& $GP -m Gepetto.persistence status`; `… preflight --dry-run`; `& "<ProdRoot>\gepetto.cmd" start --release`. No restore. |
| `CHANGED`, `UNKNOWN` | the full way back: `& "<ProdRoot>\gepetto.cmd" stop`; `release-store-check --receipt <receipt> --sources` (all four must pass, else restore nothing); `restore --db <db> --snapshot <stop-state snapshot>` for all four roles **as the current (new) release**, `--allow-downgrade` where the role's version moved, is unknown, or nothing is proven; `release-store-check … --restored` (each must pass, else no switch-back, no start); `switch-back.ps1 -ProdRoot …`; `status`; `preflight --dry-run`; `start --release` |
| `COMPLETED` (a failed start, an unproven identity, or the receipt not written after `release-migrate`) | **option A**: diagnose, then (`& "<ProdRoot>\gepetto.cmd" stop` if anything may run) `& "<ProdRoot>\gepetto.cmd" start --release` of the new release again; **option B**: the full way back above. Never a lone switch-back. |

`preflight --dry-run` is expected to show `action=none` for every boot-gated store. Its readiness is
a plan, not a proof: a `restore_snapshot` plan shows `boots=True` only when a source qualifies (no
panic marker, then the newest valid snapshot, else a wired seed arm); it does not evaluate the breaker
counter, a productive store's recovery authority or whether a seed rebuild would succeed. Any action
other than `none`: start nothing, take it to the PL. `--allow-downgrade` is printed where the role's
version rose (`reached > from`), its reached version is unknown, or nothing is proven about it;
`restore` needs it only for an older snapshot and it changes nothing at the same version.

Every printed line runs as printed in the production operator shell (PowerShell, `$GP` set as there):
the forwarder is called with `&`, every path is quoted. `test_release_activate.py` executes the printed
lines of a changed and of an unchanged end state on scratch ProdRoots and starts the outgoing release on
the result.

Every state ends with two notes: after the way back `previous` names the failed release, which is not
a safe fallback, and the next attempt takes a new tag; and the stop-state restore points carry the tag
`release_<attempt hex>`, outside the manual pool, so no manual snapshot's retention deletes them, and they
accumulate until BL-195 decides retention. The commands also go into the
receipt's `manual_actions` (`way back <n>: …`, `option A: …`).

**`release-store-check`** (persistence FACT_SHEET): `--sources` proves each receipt snapshot present,
with the receipt's sha256, intact and stamped for its role (on a byte copy); `--restored` proves each
live store file is its snapshot's bytes (no SQLite open, no `-wal` / `-journal` beside it). One line per
role, a verdict, exit 0 / 1 / 3.

**A restore or store check that cannot run.** The two `release-store-check` lines and the four `restore`
lines run as the current release — after a failed attempt the failed release's code on its interpreter
(`$GP` = `current\.venv`). This is a limit: switch-back is proven without that code (its emergency
proof), the restores and store checks are not. A `restore` that answers exit 1 (`<db> | restore
REFUSED | …` or `<db> | restore FAILED | … (the live state was saved first)`; also
`RECOVERY_UNDER_RELEASE_LOCK` while a `release.lock` is left behind) is no retry case: do not change its
flags; the `--restored` check then fails for that store, so there is no switch-back and no start; take
the output to the PL. When one of them cannot run — no interpreter, a traceback, no verdict line, an
exit other than 0 / 1 / 3 — **stop**: start nothing, re-point nothing (no switch-back, no `activate`, no
junction by hand), restore nothing by hand (no file copy, no `restore` from another release's
interpreter); leave the stores and the receipt as they are and take the output and the receipt to the
PL.

**Flow, leg 4 — start and verify, once.** `"<ProdRoot>\gepetto.cmd" start --release` with the
candidate root as cwd; its output is shown and kept. Its exit is the MainHost verdict (0 READY, 3
DEGRADED_USABLE, anything else failed) and the evidence for the services — preflight, profile
reconcile and startup evidence ran inside it; nothing is reconciled or probed a second time. A planned
snapshot/seed restore is never run unattended: the start stops with `<db> | REFUSED | …` and
`recovery: python -m Gepetto.persistence recover --db <db>`, which the flow picks out of its output.
Then the candidate's own `state_root` on its own interpreter (`GEPETTO_INSTANCE_DIR=<ProdRoot>\instance`)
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
| FAILED_AFTER_STOP | any failure once the stop was issued: a blocking or refused final rehearsal, a failed receipt check, a failed or refused `release-migrate` (no start), a failed start, an identity naming another tag or commit, `production=False` | 1 |
| BLOCKED / CANCELLED | refused (a blocking preview included) / not confirmed or aborted: nothing changed; or CANCELLED after the stop by a declined approval: services stopped on the unchanged release, nothing switched | 2 |

**The first observer-capable release** (the first `current` that carries the Observer, BL-192) is
accepted only when all three hold; neither the flow nor MainHost judges the last two:

1. the flow ends **PASS** (0). MainHost's READY then includes `[READY] epoptis` (listener owned by
   the Observer binary, `/health` 200); a DEGRADED (3) whose start names
   `non-required service(s) unavailable: epoptis` is not accepted;
2. the Observer's own `GET http://127.0.0.1:8900/health` (exactly one `Host: 127.0.0.1:8900`)
   answers `"readiness": "READY"`. On a fresh state directory (`D:\Gepetto_State\epoptis\observer`
   does not exist before that release) it reads `NOT_LOADED` for about 90 s, until its first
   collection is published: wait for it. `PAUSED` is not READY;
3. the `observer_control` grant in mode `auto` for `internal_0`, given by the operator in the
   Governance view (an existing governance database lacks it; no migration adds it), and one scan
   the Os page "Epoptis Observer" accepts. Before the grant the page shows
   `Not granted: grant observer_control (auto) to internal_0 in Governance` (HTTP 403
   `cluster_not_granted`); reads work without it.

Nothing is restarted, retried, restored or switched back automatically. Every end prints the services
state — `NOT_RUN`, `ATTEMPTED` (stop issued, not proven), `STOPPED` (exit 0 and port/lock proof),
`READY` / `DEGRADED_USABLE` (started), `START_FAILED` — the snapshots, any `refused` and `recovery`
lines, and the commands true for the pointers read from disk at that moment:

| Pointers at the end | Printed |
|---|---|
| current unchanged | `restart  "<ProdRoot>\gepetto.cmd" start` (the outgoing release) |
| switched, not a proven start (release-migrate refused, failed or not started; the receipt not written; a failed start; an unproven identity) | `current`, `previous`, the `migration`, pre-migration `snapshot` and per-role `store` lines, `stores  <state> (…)` and the way back for that state (*The way back*); `runbook` (this file) |
| switched, started, identity proven | `current`, `previous` |
| anything else | `current`, `previous`, the journal step and `resume  … activate.ps1 -Resume -ProdRoot …` |

`[reopen]` — Claude Desktop and every other MCP client, the tunnel if it ran, the writers the window
listed (`closed for the window: …`) — is printed once the window has opened (the lock is held and the
PL was told to close the clients) and either the identity is proven (PASS, DEGRADED) or the stop never
ran (`NOT_RUN`: a CANCELLED, BLOCKED or FAILED end at the writer check; the old release still serves).
Never after a stop was issued without a proven identity: INCOMPLETE and FAILED_AFTER_STOP print
`diagnosis  expected <tag> @ <commit>, production=True; answered …` (or the start's exit and refusal)
with the pointers, the way back and runbook lines; an end with services `STOPPED` or
`ATTEMPTED` and current unchanged prints `restart` first. The reopen lines also go into the receipt's
`manual_actions`.

| Diagnosis | Means | Next |
|---|---|---|
| `answered nothing (the state root does not resolve …)` | the candidate's own interpreter cannot import its config (venv) or find `instance\runtime.local.json` | the printed way back (option B); inspect the candidate's `.venv` and the instance dir |
| `answered nothing (no release.json …` / `the manifest is unreadable …)` | the candidate tree is not a release | the printed way back (option B); the candidate is `previous` afterwards — the next attempt takes a new tag |
| `answered <other tag> @ <commit>` | the candidate's own `release.json` no longer names what leg 1 read | the printed way back (option B); the running release is not the approved one |
| `production=False` | the state root resolved, but the release is a rehearsal, sits under a `.git`, is not what `<release>\..\..\current` resolves to, or holds the state root itself | the printed way back (option B) |
| `start --release exited <n>` with `refused` / `recovery` lines | a planned restore was refused (never run unattended) | option A: the attended `recover --db` from the new release, then `start --release` again — or option B, the full way back |

**Receipt** `<ProdRoot>\release-ops\<yyyyMMddTHHmmssZ>-<tag>-<8 hex>.json`, outside `releases\` and the
state root, rewritten atomically (temporary + rename) from the moment leg 1 bound the flow and after
each transition: `attempt_id`, `tag`, `commit`, `prod_root`, `candidate`, `outgoing`, `started_at`,
`confirmed_at` (PL confirmation), `phase` (BOUND → PREPARED → PREVIEWED → CONFIRMED → STOP_ISSUED →
STOPPED → SNAPSHOTTED → REHEARSED → SWITCHED → MIGRATING → MIGRATED → STARTED → VERIFIED), `terminal`, `current` / `previous` (read from the
junctions at each write), `snapshots`, `last_command` (command, cwd, exit), `start` (exit, verdict,
refused, recovery), `identity` (answer, proven, problem), `migration` (exit, lines,
pre_migration_snapshots of `release-migrate`, its `roles` `[{db, from, reached, changed, added_ids}]`
and `store_state`; `null` until the release-migrate stage or an end after the cut-over sets it),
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
| after the stop, before the cut-over (STOP_ISSUED, STOPPED, each snapshot, SNAPSHOTTED, the rehearsal's records and approvals, REHEARSED) | before the snapshots / before the cut-over (the rehearsal, the receipt check and admission also read the file) | FAILED_AFTER_STOP (1); current unchanged, `restart` line |
| SWITCHED or MIGRATING | before `release-migrate` (admission would accept a SWITCHED still on disk) | FAILED_AFTER_STOP (1); `receipt  not written …`, `stores  NOT_STARTED (…)` and its way back (switch-back only, no restore) |
| after `release-migrate` returned 0 (its record, MIGRATED) | before the start | FAILED_AFTER_STOP (1); the `migration` lines, `receipt  incomplete …`, `stores  COMPLETED (…)` and both options: `start --release` again, or the full way back |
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

### One-time forwarder bridge (PL)

The verb governs the releases after the first one that ships it; that first release goes live by the
manual Golden Path (Runbook, Release switch; the legacy rules below). Afterwards,
in a window with Claude Desktop closed and the tunnel stopped (cmd reads a running batch file by
offset), from the production operator shell:

```powershell
$P = 'D:\Gepetto_Prod'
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
`$old` and `$bak` too when it is the same shell — in a new one (the Runbook back-out runs it after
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

Rules for a cut-over without the verb (Runbook, Golden Path: Release switch):

- Run the cut-over tools of the **newest release on disk** by absolute path
  (`releases\<newest>\tools\release\activate.ps1 -ReleaseId <id>`, `switch-back.ps1`, `activate.ps1 -Resume`,
  each with `-ProdRoot`); they take any release as target, v1.0.x included, and their fence probes run on
  the release production last ran on. Never run a v1.0.x copy while `activation.json` is not `done`.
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
state (`D:\Gepetto_State` and `D:\Gepetto_Prod\instance`) with its presence, readability and
provenance recorded. No tool makes or reads it, and it is not the flow's stop-state snapshots, which
are the release restore points of the way back. On **PL GO** the operator runs
`D:\Gepetto_Prod\gepetto.cmd release <tag> --source <worktree>` (*release: the host entry* above;
`D:\Gepetto_PM\Core\Runbook.md`, Golden Path: Release with one command), or as the manual fallback
the release window (Golden Path: Release switch) with the scripts above: tag → `materialize`
(forwarder kept; step 6c builds the Observer and needs the pinned Rust toolchain and the offline
crate cache on the materializing host) → pre-activation checks (below) → stop writers, MCP clients
and the tunnel → `gepetto.cmd stop` → stop-state restore points → `activate` (its fence proves the
Observer absent, needing the instance's machine-file entry) → `D:\Gepetto_Prod\gepetto.cmd start --release`
→ health and post-start checks; for the first observer-capable release the acceptance under
*Flow, leg 4*. On **DEFER** production stays on its current release; a later release
may carry several integrated BLs. A failed or blocked activation is an operational incident: no
automatic rollback, recovery or restore.

**Pre-activation operator contract.** A materialized but inactive release
is not production (`is_production_root()` requires `<release>\..\..\current` to resolve to the
executing release), so:

| When | From which code | Allowed |
|---|---|---|
| candidate materialized, `current` still the old release | the **candidate** `releases\<tag>\.venv` (`PYTHONPATH=releases\<tag>`, instance dir, neutral cwd) | `python -m Gepetto.persistence release-identity` — expected `release \| OK \| tag=<tag> \| … \| production=False`; inside the release flow also `release-preview`, `release-rehearse` and `release-receipt-check` (no live store opened; the invariant above) |
| productive DB check and restore points before activation | the **previous active CURRENT** (`current\.venv`, the production operator shell) | `persistence status`, `persistence snapshot --db <role>` |
| after activation | the **new CURRENT** | `persistence status` (and the post-start checks) |

The candidate must not run `persistence status`, any `--dry-run` or any other store command against
`D:\Gepetto_State`: they are refused there (`NOT_PRODUCTION_ROOT`), and they
are not write-free (`connect_read` opens the store read-write).

## Rehearsal mode

```powershell
pwsh -NoProfile -File tools\release\materialize.ps1 -Tag <tag> -Rehearsal -ReleaseId r1 -ProdRoot D:\Gepetto_Prod_Rehearsal
```

`-Rehearsal` requires a non-default `-ProdRoot`, lets `-ReleaseId` name the
directory (one tag under two names for an activate/switch-back cycle) and writes
`"rehearsal": true`. A rehearsal release boots, but is never production:
`is_production_root()` answers `False`, so the boot's profile reconcile reports
`NOT_PRODUCTION_ROOT` (exit 2, startup continues) and no device is touched. The same holds for a
non-rehearsal release that `current` does not name; its pane titles read `DEV <release folder>`, not `PROD` (`EC/bootstrap/campaign.py::instance_label_from`).
`activate` refuses a rehearsal manifest on the default ProdRoot. `-NoSeal` is
for tests only and needs `-Rehearsal`.

## Tests

`Gepetto/E3/devtools/tests/test_release_materialize.py`,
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
The whole-chain cases (preview → rehearsal → receipt check → cut-over → `release-migrate` → start) mark
the scratch state root and make the outgoing copy a production release (`rehearsal` lives in
`release.json`, outside `tree_digest`), so the real admission decides: a pending Access migration
(production one migration behind, declared by the candidate) with a Governance and a Registry ADD; an
approved conflict exception; and an admission refusal after the cut-over (the excepted row changed while
the flow waited for the answer).
