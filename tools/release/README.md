# tools/release — release roots (BL-162)

Three operator tools turn a git tag into a sealed, self-verifying release root
and switch a production root between releases. They never start, stop or
restart a service; each prints the next command and exits. Operator Golden
Paths (cutover, abort, emergency restart): `D:\Gepetto_PM\Core\Runbook.md`.

| File | Role |
|---|---|
| `materialize.ps1` | tag → `<ProdRoot>\releases\<id>\`: export, venv, bytecode, Caddy, inventory, manifest, seal, forwarder |
| `activate.ps1` | journaled cut-over `current` → `releases\<id>` (`previous` → the old current) |
| `switch-back.ps1` | journaled cut-over back to `previous` (current ↔ previous) |
| `release-common.ps1` | shared verification, journal and junction code (dot-sourced) |
| `gepetto.cmd` | forwarder template, installed as `<ProdRoot>\gepetto.cmd` |
| `caddy.lock` | the Caddy every release carries: `{version, url, zip_sha256, exe_sha256}` |

All three need PowerShell 7.4+ and run without elevation. `materialize.ps1` runs
from a dev checkout (it needs git, uv and `%SystemRoot%\System32\tar.exe`) and
refuses while `tools/release` has uncommitted changes. `activate.ps1` and
`switch-back.ps1` call Python only by subprocess on the interpreter of their own
root (`<root>\.venv`); every release carries them under
`releases\<id>\tools\release\`, so they also run from a release, independent of
any worktree.

## Layout

```text
D:\Gepetto_Prod\
  releases\<tag>\    sealed: git-archive export + .venv + pyc + Caddy + release.json + release.files.sha256
  current  -> releases\<tag>    junction (the launch address)
  previous -> releases\<old>    junction (last known-good; absent after the first cut-over)
  instance\          runtime.local.json, client_topology.local.json (never in a release)
  activation.json    cut-over journal
  gepetto.cmd        forwarder (stable address for shortcut and MCP clients)
  tools\cache\       verified Caddy archive (caddy-<version>.zip)
D:\Gepetto_State\    data_dir: registry\ governance\ access\ assessment\ log\ epoptis\ dist\ release\ deploy-locks\ deployment_targets.yaml
```

## materialize

```powershell
pwsh -NoProfile -File tools\release\materialize.ps1 -Tag <tag> [-ProdRoot D:\Gepetto_Prod] [-ForceForwarder]
```

| Step | Does |
|---|---|
| 1 | refuse when `releases\<id>` exists, then create it |
| 2 | `git archive --format=tar -o <tmp>\<tag>.tar refs/tags/<tag>` with `core.autocrlf=false`, `core.eol=lf` → `source_digest` |
| 3 | `tar.exe -xf` into the release; `uv.lock` → `lock_digest` |
| 4 | `uv sync --frozen --no-dev --python-preference only-managed` (root world only) |
| 5 | `python -m compileall -q Gepetto` |
| 6 | Caddy from `caddy.lock`: cache hit when `zip_sha256` matches (a mismatching cache entry is discarded), else one download, verified, cached; `caddy.exe` verified against `exe_sha256` and placed at `Gepetto\EC\caddy\runtime\caddy.exe` |
| 6b | the uv-managed interpreter exists under `uv python dir` and reports the `.python-version` pin |
| 7 | `release.files.sha256` → `tree_digest`; `venv_digest`; `release.json`; full self-check |
| 8 | seal (below) and prove it: a new file and an append must fail |
| 9 | install `<ProdRoot>\gepetto.cmd` when absent (kept otherwise; `-ForceForwarder` replaces it); print the activate command |

Exit 0 materialized and self-checked · 1 a step failed, named, and the partial
release was removed (unsealed first) · 2 refused before anything was created.
Measured (AP-4 rehearsal, 2026-10-13): 62 s with a Caddy download, 45 s on a
cache hit, 1267 files in the digest domain.

**Manifest v1** (`release.json`, closed key set, read by
`Gepetto/persistence/state_root.py`): `schema_version`, `tag`, `commit` (40 hex),
`source_digest`, `tree_digest`, `lock_digest`, `python`, `uv_version`,
`materializer_version` (the `tools/release` tree), `caddy {version, sha256}`,
`venv_digest`, `rehearsal`, `materialized_at`.

- `tree_digest` = sha256 of `release.files.sha256`: one `<sha256>  <path>` line
  per file, ordinal order, LF, over the whole tree except `.venv/`,
  `__pycache__/`, `Gepetto/EC/caddy/runtime/caddy.exe`, `release.json` and
  `release.files.sha256`. Recomputable from the release root alone.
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

**Every release deletion starts with unseal** (step 8 prints the exact line):

```powershell
icacls "D:\Gepetto_Prod\releases\<id>" /remove:d *<operator SID> /t
```

Remove the `current`/`previous` junctions as links (`[IO.Directory]::Delete(<link>, $false)`)
before deleting a ProdRoot recursively.

## activate, switch-back, resume

```powershell
pwsh -NoProfile -File tools\release\activate.ps1 -ReleaseId <id> [-ProdRoot D:\Gepetto_Prod]
pwsh -NoProfile -File tools\release\switch-back.ps1 [-ProdRoot D:\Gepetto_Prod]
pwsh -NoProfile -File tools\release\activate.ps1 -Resume [-ProdRoot D:\Gepetto_Prod]
```

Preconditions, checked before anything changes (refusal = exit 2):
`releases\<id>\release.json` is manifest v1; not a rehearsal on the default
ProdRoot; full verification (canonical list = `tree_digest`, every listed file
matches, no unlisted file, `venv_digest`, `caddy.exe`) naming the first
mismatching path; `instance\runtime.local.json` present; services stopped (no
listener on any port the instance configures, no live lifecycle lock); the
step-6b interpreter check; not already current. `switch-back` refuses when
there is no `previous`.

**Journal** `<ProdRoot>\activation.json` =
`{op, target, old_current, step, started_at, updated_at}`, op `activate` |
`switch-back`, steps `intent → previous_done → current_done → done`. Every
write is atomic (temp file beside it, flushed, renamed over it). Re-pointing is
remove + create, so finishing twice is finishing once. **Every tool start**
first finishes a journal whose step is not `done`, from the journal alone —
never from the junctions on disk — then does its own work (an `activate` of the
release just finished then refuses "already current", exit 2). An unparsable
journal stops every tool with a message naming the file; nothing is
re-pointed. Exit 1 = a re-point failed; the journal keeps the step.

Measured (AP-4 rehearsal): activate and switch-back ≈ 2.6 s each, resume 0.4 s.

## Rehearsal mode

```powershell
pwsh -NoProfile -File tools\release\materialize.ps1 -Tag <tag> -Rehearsal -ReleaseId r1 -ProdRoot D:\Gepetto_Prod_Rehearsal
```

`-Rehearsal` requires a non-default `-ProdRoot`, lets `-ReleaseId` name the
directory (one tag under two names for an activate/switch-back cycle) and writes
`"rehearsal": true`. A rehearsal release boots, but is never production:
`is_production_root()` answers `False`, so the boot's profile reconcile reports
`NOT_PRODUCTION_ROOT` (exit 2, startup continues) and no device is touched.
`activate` refuses a rehearsal manifest on the default ProdRoot. `-NoSeal` is
for tests only and needs `-Rehearsal`.

## Tests

`Gepetto/E3/devtools/tests/test_release_materialize.py`,
`test_release_activate.py` (Family `dev.release_tooling`, triggered by
`tools/release/**`).
