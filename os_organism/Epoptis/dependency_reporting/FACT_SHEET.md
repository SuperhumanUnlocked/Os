# Dependency Reporting — Fact Sheet

**Component:** `os_organism.Epoptis.dependency_reporting`
**Purpose:** Report declared, installed and upstream dependency evidence independently. No recommendations, reconciliation, deletion, installation or lock changes.
**Fact Sheet Version:** v2.5.1
**Describes Code Version:** Lane 1 BL-207 AP-1f (base `0a9a35e800cb03c2dce197fe8cdd5b400305526b`)
**Last Updated:** 2026-12-22
**Maintainer:** PM1 (BL-207)
**Status:** Production-Ready

Use the launcher. Never start through bare `uv run` because reconciliation occurs before Python can guard the environment. This package imports neither persistence nor config. Keep strict YAML and release-manifest rules local.

## Interface

### Entry points

| Entry point | Use |
|---|---|
| `Invoke-DependencyReport.ps1` | Canonical. Resolves its own lane root's `.venv\Scripts\python.exe` from the script location (never from `--repo-root`) and runs the module. Starts no uv. |
| `python -m os_organism.Epoptis.dependency_reporting.report` | Direct call. Needs the canonical interpreter and the lane root importable (cwd at the lane root, or `PYTHONPATH=<LaneRoot>`): `os_organism` is not installed in the venv. |
| `report.generate_report(...)` | Library call. Does **not** check that the cache directory lies outside a release; the caller must. |
| `python -m os_organism.Epoptis.dependency_reporting.inventory capture <owner> ... --out FILE` | Owner evidence capture for `--inventory --evidence` (*Owner captures*). Writes one envelope to `FILE`, refused inside an observed root; exit 2 on refusal. |

`Invoke-Observer.ps1` in this directory is **not** a reporter entry point: it is the Epoptis Observer's lane command, hosted here for its test routing (`tests/test_world_state.py`, `TestLaneCommand*`). Its commands are documented in `os_organism/Epoptis/observer/FACT_SHEET.md`, *Lane command* (lane use) and *Commands* (qualification). In a lane, a change to `Invoke-DependencyReport.ps1` makes the Observer build stale: `check` and `start` refuse until it is rebuilt (*Build currency* there).

### Quick example (a dev lane observing itself)
```powershell
Set-Location D:\Os\Dev_Lane1
.\os_organism\Epoptis\dependency_reporting\Invoke-DependencyReport.ps1
```
Writes `reports\latest.json` and `reports\latest.md` under the module directory; `--print-md` also prints the markdown view.

### Production report
Production is observed by the MainHost-managed **Epoptis Observer** of the active release (the optional service `epoptis`, port 8900). Its collector runs this reporter from the instance's `launcher_root` (`<ProdRoot>\current`) with that root's `.venv`, passing `--repo-root`, `--tools-root`, `--instance-root` and writing reports and cache only below the instance's `scratch_dir`. It reproduces what the launcher script does and a parity test binds it to the script
(see *Used By*). Start/stop/refusals and the machine-file prerequisites:
`os_organism/EC/bootstrap/FACT_SHEET.md`, §9 *Reference Tables*, `epoptis`; the collector:
`os_organism/Epoptis/observer/FACT_SHEET.md`, *Collector (Reporter bridge)*.

A one-off production report by hand, run from a lane root (`Set-Location D:\Os\Dev_Lane1`): observe the release, the machine-local tools and the instance explicitly, and write only under the state root:
```powershell
.\os_organism\Epoptis\dependency_reporting\Invoke-DependencyReport.ps1 `
    --repo-root D:\Os\Prod\current `
    -ToolsRoot D:\Os\Prod\tools -InstanceRoot D:\Os\Prod\instance `
    -ReportsDir D:\Os\Prod_State\epoptis\reports -CacheDir D:\Os\Prod_State\epoptis\cache
```
The interpreter is always the launcher's own root `.venv`; `--repo-root` names only what is observed. A reports or cache directory inside a release is refused (exit 4).

### CLI flags

| Flag | Default | Effect |
|---|---|---|
| `--manifest` | module `dependency_manifest.yaml` | Manifest path |
| `--repo-root` | derived from the module location | Observation target behind `%OS_ORGANISM_OS_ROOT%`; its `release.json` / `.git` selects each world's projection. Never switches the interpreter. Drives all fixture-based tests. No `-RepoRoot` alias |
| `--tools-root` (`-ToolsRoot`) | none | Machine-local tools root behind `%OS_ORGANISM_TOOLS_ROOT%` (production `D:\Os\Prod\tools`). Unset: rows under it stay unexpanded and `source-unavailable` |
| `--instance-root` (`-InstanceRoot`) | none | Instance root behind `%OS_ORGANISM_INSTANCE_ROOT%` (production `D:\Os\Prod\instance`). Observed by file presence only (`runtime.local.json`, `client_topology.local.json`), never by content |
| `--reports-dir` (`-ReportsDir`) | module `reports/` | Output directory. Refused inside a release root |
| `--cache-dir` (`-CacheDir`) | module `.upstream_cache/` | Upstream response cache and child envelope. Refused inside a release root |
| `--print-md` | off | Also render the markdown view to stdout |
| `--verify-anchors` | off | Prove every provenance anchor still holds, then exit. Writes nothing, no network, no subprocess |
| `--inventory` | off | Print one offline `InventorySnapshot` v1 JSON object to stdout, then exit (*Offline inventory*). No report, no upstream cache, no network |
| `--evidence FILE` | none | With `--inventory` only, repeatable: an owner evidence envelope read as data |

`--print-md`, `--verify-anchors` and `--inventory` are mutually exclusive, and `--evidence` without `--inventory` is refused (argparse usage error, exit 2). The `-ToolsRoot`/`-InstanceRoot`/`-ReportsDir`/`-CacheDir` spellings exist only in the launcher, which rewrites them token by token; every other argument passes through verbatim.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | Report written (with `--verify-anchors`: every anchor held) |
| 1 | `--verify-anchors`: an anchor failed; otherwise an uncaught crash |
| 2 | Manifest rejected (also under `--verify-anchors`), or an argparse usage error; no report written |
| 3 | Observation invariant broken; no report written (the upstream cache and envelope directories may already exist) |
| 4 | A reports or cache directory, given or defaulted, lies at or below a directory carrying `release.json`; refused before anything runs (CLI only). Under `--inventory`: the child envelope lies inside a release |
| 5 | `--inventory` only: the snapshot is partial (at least one gap); it is still emitted |

Under `--inventory`, exits 0 and 5 emit exactly one JSON object on stdout; 2, 3 and 4 emit none (the reason goes to stderr).
| 64 | (launcher) `.venv` absent |
| 65 | (launcher) interpreter absent |
| 66 | (launcher) module not importable (checked before the reporter runs) |

Version drift is NOT an exit condition: the launcher starts, the reporter records the drift. The launcher is deliberately not a guard; it fails closed only on executability.

## State

**Manifest:** `dependency_manifest.yaml` — 25 `dependencies` rows and 3 `watchlist` entries. Rows identify observation subjects and store facts only where no machine-readable authoritative source exists; declared values are resolved live through anchors. The file header documents every field, vocabulary and rule.

**Output:** both files are replaced atomically per run (`<name>.<pid>.tmp`, then `os.replace`; a failed write leaves the `.tmp`, because nothing is ever deleted). `reports/` is gitignored (`reports/test_justification/` belongs to `Epoptis/test_justification`, not to this reporter).

| File | Role |
|---|---|
| `latest.json` | Primary artifact, machine-readable, complete; the consumer surface |
| `latest.md` | Rendered view. Lossy and self-declared as such. Carries absolute `generated_at` |

**Cache:** `.upstream_cache/` (or `--cache-dir`) — one file per upstream response, TTL ≥ 24 h (a floor enforced in `cache.py`), gitignored. A cache miss can still require network access. Also holds the child envelope's `child-cwd\` (kept empty) and `uv-cache\`.

**Run block:** `run.observed_roots` names path, source (`--repo-root` / `module location` / `--tools-root` / `--instance-root` / `not given`) and existence behind each root token, plus the instance files' presence; `run.world_origins` maps each uv world to its origin; `run.child_envelope` states the envelope.

### Configuration and host boundary

| Input | Classification | Behavior |
|---|---|---|
| CLI flags above | invocation | Select catalog, subject roots and output. No environment variable supplies the tools or instance root |
| `release.json` / `.git` at the observed root | observed origin evidence | Selects each world's projection; read, never written |
| `GITHUB_TOKEN` | host/process | Optional GitHub API auth; empty/whitespace = unset; never reported |
| `WINGET_DISABLE_INTERACTIVITY` | host integration | Forced to `1` for the `winget upgrade` call and restored exactly afterwards |
| `OS_PM_HOME`, `USERPROFILE`, `ProgramFiles`, `SystemRoot` | host roots | Resolve the location tokens (`%PM_ROOT%` from `OS_PM_HOME`; library override `probes.default_roots(pm_root=…)`). Unset `USERPROFILE`/`ProgramFiles`/`SystemRoot` fall back to the home directory, `C:\Program Files`, `C:\Windows` |
| `ProgramFiles(x86)` | host root | Defines `%PROGRAMFILES_X86%`. No default: unset leaves rows under it unexpanded and `source-unavailable` |
| `runtime.json`, TOML and other cited declarations | observed | Read live by anchors; the reporter neither supplies nor defaults them |

Every environment read is registered in `os_organism/config/env_registry.py`; a new one must be added there.

The `caddy` row locates the installed artifact and independently anchors `paths.caddy_bin` in `os_organism/config/runtime.json` as a location contract (a conformance observation, not a second source for Bootstrap) and the `"version":` line of `tools/release/caddy.lock` (JSON under a `.lock` suffix, which the key reader would parse as TOML, so it is located by text).

### Network egress
`--verify-anchors` and `--inventory` make no network call and query no upstream. A report run goes online for every upstream answer not in the cache: HTTP to PyPI (PEP 691 simple API), GitHub Releases, crates.io, `static.rust-lang.org`, and the children `winget upgrade --include-unknown --disable-interactivity` and `npm view <pkg> --json`, which connect out themselves. A first run with an empty `--cache-dir` therefore contacts all of them; a repeat run inside the 24 h TTL makes no request for cached keys. There is no offline switch: an egress fence
around a reporter run sees these as hits.

## Observation axes

| Axis | Scope | Network |
|---|---|---|
| Declared | Installed value vs the system's own declaration, read live through an anchor | no |
| Upstream | Installed value vs latest observable stable release | yes |
| Integrity | SHA match where a digest is published | yes |
| Liveness | Last release date, recent release dates, deprecation signals | yes |

### uv world checks (per world, independent verdicts)

| Check | Question |
|---|---|
| Lock currency | Is `uv.lock` current for `pyproject.toml`? (verdict = `uv export --locked` exit code, not its prose, which may blame a registry) |
| Environment | Do installed packages match the uv-native projection of the frozen lock? |
| Interpreter conformity | Does `.python-version` match the interpreter the venv actually runs? `pyvenv.cfg` corroborates; a contradiction is reported |

### Environment origin (`world_state.environment_origin`, `worlds.classify_origin`)
The environment check's expected set follows how the environment was MADE, as evidenced at the observed root — never what is installed. Lock currency and interpreter conformity do not depend on it.

| Evidence at the observed root | Origin | Projection |
|---|---|---|
| `.git` (dir or worktree file) at or above, no `release.json` | `dev-checkout` | default groups (`dev` included) |
| `release.json` that is an accepted manifest (local copy of the `persistence.release_manifest` rules: v1, or v2 whose `package` is a known layout and whose `<package>/__init__.py` is listed in `release.files.sha256`); no `.git` at or above; `lock_digest` = sha256 of the observed `uv.lock`; root world | `materialized-release` | `--no-dev` — the sync contract of `tools/release/materialize.ps1` step 4, pinned by `tests/test_world_state.py::TestReleaseSyncContractPin` |
| the world `<package>/E3/assessment` under such a root, `<package>` being the one the release's manifest states (v1 → `Gepetto`, v2 → its `package`; never the observing code's own); `release.files.sha256` readable, its sha256 = the manifest's `tree_digest`, listing `<package>/E3/assessment/{uv.lock,.python-version,.venv/pyvenv.cfg,.venv/Scripts/python.exe}`, all four present | `materialized-release` | `--no-dev` — materialize step 5b syncs the Assessment world with step 4's flags |
| both markers; manifest unreadable or not accepted; `lock_digest` naming another lock; any other nested world under a release; Assessment world without the evidence above; no marker at all | `unknown` | none: environment `unknown` / `source-unavailable` with the reason |

Branch on origin kind, never reason text. Nested evidence records both digests, inventory entries and Assessment markers. Distinguish a release without Assessment from missing or unlisted files and an unreadable or contradictory inventory.

**Absent world root** (no directory): origin `unknown` with "project root does not exist: <root>", no projection flags, empty evidence; all three checks `unknown` / `source-unavailable`. `environment_origin` is never `null` in a report: the Observer's collector reads it as a required object (`observer/src/collector/report.rs`, `EnvironmentOrigin`). Only the offline suite's null observer leaves it `null`, and that never feeds a collector.

**Not integrity verification, not release identity.** Beyond the root lock check, nested evidence hashes `release.files.sha256` itself without verifying individual file digests (that is the release tools' `Get-ReleaseIntegrityProblem`). `materialized-release` selects a projection from a structural manifest read and a `lock_digest` match; it does not verify `commit`, `tree_digest`/`venv_digest` of the tree, the seal or that `current` points at the root (that is `persistence release-identity` /
`is_production_root()`). It grants no install, sync or update authority; the Assessment `pyproject.toml` is not read.

**The declarations axis uses the same origin.** `observe_row` passes each world's origin (the observer's, or `classify_origin` when no observer classified one) to `observe_declarations`. A declaration in a group the projection excludes (`--no-dev` → `dev`) carries `expected_installed: false` (status `source-unavailable`): not asked upstream, not reported missing, not a discovery error; the markdown lists it as "not installed by this environment's origin". Under `unknown` nothing is excluded
and a missing declaration names the origin reason. Every declaration carries `environment_origin`.

### Child envelope (`run.child_envelope`)
Every child started against an observed environment — the uv calls, the world interpreter's `-c` probes (version, runtime identity, sqlite3), every row `version_check` — runs inside one envelope (`probes.ChildEnvelope`, passed to `probes.run_argv`), bound by `generate_report` to the run's cache directory via `probes.child_envelope(cache_dir)`. It holds for every entry point; a probe called outside `generate_report` falls back to `%TEMP%\epoptis-child-envelope`.

| Property | Value |
|---|---|
| cwd | `<cache-dir>\child-cwd`, created empty; a non-empty one **refuses** the spawn (never cleaned) |
| set | `PYTHONDONTWRITEBYTECODE=1`, `UV_CACHE_DIR=<cache-dir>\uv-cache` (a pre-set value is replaced) |
| removed (never emptied) | `PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `VIRTUAL_ENV`, every `UV_PROJECT*` (case-insensitive) |

An envelope that cannot be prepared is reported like a missing binary (`source-unavailable`). Only the two host-side adapter calls (`winget upgrade`, `npm view`) keep the parent environment and cwd. The launcher applies the same variable rule to the reporter process itself (removes `PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `VIRTUAL_ENV`, `UV_PROJECT`, `UV_PROJECT_ENVIRONMENT` — removed, never set empty: uv reads an empty `UV_PROJECT` as `--project` without a value — sets
`PYTHONDONTWRITEBYTECODE=1`) and restores the caller's values on exit; its `Push-Location` serves only the `-m` import and is never a child's cwd.

### Subprocesses
Against an observed root everything else is a file read (`rglob` consumer and capability scans, anchors, dist-info `METADATA`, `release.json`, `pyvenv.cfg`).

| Subprocess | When |
|---|---|
| `uv export --locked --offline --no-python-downloads --project <world> [--python <world .venv python>] --format requirements.txt --no-hashes --no-header --no-annotate --no-emit-project` | per uv world whose root exists |
| `uv tree --frozen --offline --no-python-downloads --project <world> [--python …] [--no-dev] --preview-features json-output --format json` | per uv world with an evidenced origin |
| `<world>\.venv\Scripts\python.exe -c "import platform;print(platform.python_version())"` | interpreter conformity |
| `<world>\.venv\Scripts\python.exe -c <identity probe>` (`runtimes.py`), `-c <sqlite3 probe>` (`capabilities.py`) | governed runtime / capability |
| row `version_check`s under the observed roots: `<world>\.venv\Scripts\python.exe --version` ×3, `%OS_ORGANISM_PACKAGE_ROOT%\EC\caddy\runtime\caddy.exe version`, `%OS_ORGANISM_TOOLS_ROOT%\OpenAITunnelclient\tunnel-client.exe --version` | per row |

Host-side `version_check`s, also inside the envelope: `uv/pwsh/git/winget --version`, `%PROGRAMFILES%\nodejs\node.exe --version`, `%PROGRAMFILES%\nodejs\npm.cmd --version`, `%PROGRAMFILES_X86%\cloudflared\cloudflared.exe --version`, the user-profile `python.exe --version`, `rustc`/cargo tools (see *Rust rows*), `%PROGRAMFILES%\nodejs\npm.cmd ls -g --depth=0`, `%SYSTEMROOT%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -Command (Get-AppxPackage …)` (fixed path, never through PATH, F207-12). Outside the envelope, with the parent environment: `winget upgrade`, `npm view` (asked of the row's own `%PROGRAMFILES%\nodejs\npm.cmd`; a non-zero exit is `source-unavailable` before any parse or cache write) and all HTTP (see *Network egress*). uv may itself run the
`--python` interpreter to query it, under the envelope.

**Trusted PowerShell (F207-09).** `probes.trusted_pwsh` is the one decision for the `pwsh` row's probe (regular report and inventory) and the inventory's Rust Verify. It starts nothing. It takes the first PATH entry that answers `pwsh`, follows a WindowsApps execution alias to its target, and compares that file with the verified ones:

| Origin | Evidence |
|---|---|
| `msi` | `<Program Files>\PowerShell\7\pwsh.exe`, Program Files from HKLM `ProgramFilesDir`. Location only: no installer record is read |
| `store` | `pwsh.exe` of a package that Windows lists for this user under family `Microsoft.PowerShell_8wekyb3d8bbwe` (`GetPackagesByPackageFamily`, `GetPackagePathByFullName`) with origin Store (`GetStagedPackageOrigin`) |

The verified file runs, never the PATH entry. Anything else, a WindowsApps look-alike, a preview package or a copy before a trusted one, is `untrusted executable: <path> …`: not started, not even for `--version`, and no later PATH entry stands in. The regular row then is `source-unavailable` with that text in `conflicting_sources`; the inventory row is `failed` with gap `installation-unreadable`. On success the inventory row's `probe` adds `executable` and `trust`. No signature is checked.

**Non-interference guard.** `worlds.run_uv` calls `assert_noninterfering` first, with no bypass: only the verbs `export` and `tree` (`UV_ALLOWED_VERBS`) with mandatory `--frozen`/`--locked` and `--offline`; every reconciling verb and state-changing flag is refused.

### Runtime context (`runtime_context` in `latest.json`)

| Block | What it holds | Read from |
|---|---|---|
| `governed_runtimes` | one per uv world: the interpreter that world's environment actually runs, plus key-addressed declaration provenance | the interpreter itself; `.python-version`, `pyproject.toml` `project.requires-python` and `tool.uv.required-version`, `.venv/pyvenv.cfg` `version` |
| `host_inventory` | manifest interpreter rows restated as bootstrap inventory, each verified against the governed set | the row's existing observation, no second probe |
| `embedded_capabilities` | `runtime-bundled` capabilities, gated on positive repository evidence (SQLite is the registered case) | `sqlite3.sqlite_version` inside each governed interpreter; the floor from the consuming code's own comparison |

A capability with no consumer import edge is **not probed** (`probe_performed: false`). Absence is `none-found`, never `unused`.

### Upstream scope

| Population | Upstream observed |
|---|---|
| Every direct declaration of every uv world (counted per run in `run.direct_declaration_counts`; the device-world names are also declared at root, and the Assessment world re-declares the root runtime names and some root `dev` names) | yes, PyPI PEP 691 JSON simple API |
| Transitive packages | no — resolved, not independently upgradable |
| Toolchain rows | yes, per row adapter (`latest_source`) |

### WinGet offers
One `winget upgrade` enumeration serves every row whose `latest_source` is `winget:<ID>` (cache key `winget:upgrade:v2`). It answers whether winget offers an update, never whether the package is current. No `winget list`, `winget show` or vendor lookup. The outcome is read from `upstream_note` by `adapters.winget_offer`; the report has no key for it. `latest.md` and the inventory (`update.offer`) show it.

| Outcome | When | Row in `latest.json` |
|---|---|---|
| `UPDATE_AVAILABLE` | the ID is listed once, winget's installed version matches the probed one (at the shorter one's precision) and the offered version is newer | the offered version, `ok`, compared as before; `incomparable` instead of `equal` when they differ only in a component the probe does not read |
| `NO_UPDATE_OFFERED` | installed version known, listing complete, ID not in it | no latest version or distance, `unknown` / `source-unavailable`, `upstream_note` `NO_UPDATE_OFFERED`, no `upstream_error`. No discovery error and not listed as incomplete; `observation_status_counts` still counts it |
| `UNKNOWN` | installed version missing; listed twice, for another installed version or with an unusable offer; absent while winget states it withheld packages; or the enumeration failed | no latest version; the reason in `upstream_note` or `upstream_error`. A missing installed version adds no winget error: the probe's own failure stands |

**Acceptance of a listing.** Exit 0, every line recognised, every row inside the header's columns and untruncated, and winget's count (or its empty notice) agreeing with the rows. A failed start or non-zero exit is `manager-failed`, anything else `parse-failed`; neither is cached. English output only. The table layout is verified against a real response (winget 1.30, exit 0, 2026-12-22); the explicit-targeting and withheld-package notices are not. One non-zero exit is an answer: exactly the empty notice with `0x8A150014` is a valid empty listing (real response of a filtered `winget upgrade --name <nonexistent>`, winget 1.30.320, 2026-12-22). That code with any other text, and any other code, stay failures. The enumeration itself runs unfiltered, and an unfiltered empty listing has not been observed: winget may end it on another path (the same notice with exit 0 is accepted too).

**Failure scope.** A winget failure reaches only rows that ask winget. Rows merely acquired through it (npm, `git-mcp-server`, `caddy`) keep their own probe and upstream answer.

### Rust rows
Nine ordinary rows on the existing mechanism. Classes `cargo-world`, `cargo-tool`; acquisition kinds `rustup`, `cargo`.

| Row | Class / kind | Installed reading | Declared constraints |
|---|---|---|---|
| `rust-toolchain` | `toolchain` / `rustup`; `manager_ref` null, `external-manager-no-row` (rustup, driven by `tools/Invoke-RustProvision.ps1`) | `rustc --version` at `%USERPROFILE%/.rustup/toolchains/<pin>-x86_64-pc-windows-msvc/bin/rustc.exe`, never the rustup proxy (it resolves a toolchain from the caller's cwd) | `tools/rust/tool-pins.toml` `toolchain.version`; both `rust-toolchain.toml` `toolchain.channel` |
| `cargo-audit`, `cargo-deny`, `cargo-nextest`, `cargo-llvm-cov`, `cargo-expand`, `sccache` | `cargo-tool` / `cargo`; `manager_ref: rust-toolchain` | `%USERPROFILE%/.cargo/bin/<tool>.exe <sub> --version` (`cargo-<x> <x> --version`; `cargo-llvm-cov` refuses a bare `--version`); `sccache --version` | `tools/rust/tool-pins.toml` `tool.<crate>.version` |
| `cargo-world-observer`, `cargo-world-seed` | `cargo-world` / `cargo`; `manager_ref: rust-toolchain`; scheme `none` | the same toolchain rustc | the world's `Cargo.toml` (whole block), `Cargo.lock` `version`, `rust-toolchain.toml` `toolchain.channel` |

All seven binaries answer with `.cargo\bin` removed from `PATH`, so no probe needs the proxy.

**Renewal lockstep.** The toolchain directory names the pinned version, so these move in **one change**: `tools/rust/tool-pins.toml`, `os_organism/Epoptis/observer/rust-toolchain.toml`, `tools/rust/seed/rust-toolchain.toml`, and in `dependency_manifest.yaml` the `rust-toolchain` `install_location` plus the three `rustc.exe` `version_check.bin` paths (`rust-toolchain`, `cargo-world-observer`, `cargo-world-seed`). A path left behind reads the old toolchain: the pin
anchors report `violates`, or the probe reports `binary not found`.

**Upstream sources** (client rules verified against the live services on 2026-11-21):

| `latest_source` | Adapter | Source | Client rules |
|---|---|---|---|
| `rust-dist:stable` | `RustDistAdapter` | `https://static.rust-lang.org/dist/channel-rust-stable.toml`, `[pkg.rust] version` → `<semver> (<hash> <date>)`, plus `date` | static file; cached |
| `crates-io:<crate>` | `CratesIoAdapter` | versions and `yanked` from the **sparse index** `https://index.crates.io/<path>`; `license` of one version from `https://crates.io/api/v1/crates/<name>/<version>` (build metadata URL-encoded) | the index has no rate limit and is used first; API calls paced to ≥ 1 s across the run (`CRATES_IO_API_INTERVAL_SEC`) and need an identifying User-Agent (none → HTTP 403): `os-organism-dependency-reporter/1 (Epoptis dependency observation)`, no personal contact |

- **Latest:** the highest SemVer core among versions neither prerelease nor yanked; prereleases at or above it go to `prereleases_seen`. Build metadata never orders (`1.2.1+spec-1.1.0` < `1.2.2+spec-1.1.0`); 0.x orders numerically (`0.10.0` > `0.9.152`).
- **Cache keys** (24 h floor): `crates-io:index:<name>:v1` (`{vers, yanked}` list), `crates-io:api:version:<name>:<version>:v1` (`{license}`), `rust-dist:channel:stable:v1` (`{version, date}`).
- **`Observation.crate_facts`** (tool rows only): `{version, license, yanked, reason}` for the **installed** version; `reason` says why a fact is missing (not in the index, or the API failed).
- **License and yanked are value-neutral:** they change no `observation_status`, comparison, coverage entry or refusal. A failed license call leaves the version answer intact.

Cargo worlds are manager-delegated. Read `cargo_state` in `latest.json` for applicability, faults and state. An absent project is not applicable. A malformed project is a discovery error: `fault` is `{file, reason}` and `state`, `cache_population` and `crates` are null. `fault` is null otherwise. The Observer refuses any other combination.

| Key | Content |
|---|---|
| `crates` | every cargo-world row except the seed (`observe.SEED_ROWS`; `None` there — no request). One entry per direct dependency: `name`, `alias`, `kind`, `target`, `requirement`, `locked`, `locked_all`, `latest`, `comparison`, `distance`, `license`, `yanked`, `prereleases_seen`, `status`, `reason`. `requirement` is null for a path, git or workspace declaration without a version (always `not-applicable`); a registry dependency without one is a fault. `status` `ok`; `not-applicable` for path/git/workspace/other-registry deps; `unknown` with reason when unlocked or lookup failed (a discovery error for that entry only). A name locked several times is represented by the **highest** version, all in `locked_all` (which one the edge selects needs Cargo's resolver) |
| `cache_population` | seed row only: per locked crates.io package, whether `<name>-<version>.crate` exists in `%USERPROFILE%/.cargo/registry/cache/index.crates.io-*`. `observed` with `present`, `absent`, `absent_packages`, `locked_crates_io`, `not_looked_up`; `unknown` when no cache directory exists. File existence only; other platforms' packages read `absent`; `CARGO_HOME` is not consulted |

**`cargo_world.observe(root, origin)`** reads `Cargo.toml`, `Cargo.lock`, `rust-toolchain.toml` with `Path.read_bytes` + `tomllib` and returns `CargoWorldState` (package name, toolchain declaration, file sha256s, lock version, every direct dependency across normal/dev/build and `[target.<spec>.*]` tables, every `[[package]]` as a full-tuple `LockedPackage`). Values stay verbatim strings. Any missing/unreadable/non-UTF-8/invalid/wrong-shape file raises `CargoWorldError(file, reason)` (checked
manifest, lock, toolchain); there is no partial state. It does **not** claim lock currency, the target-selected graph, feature resolution, what is fetched/built, or upstream currency; it starts no process, writes nothing, uses no network.

### Node.js chain (BL-207 AP-1a)
`winget -> node -> npm -> git-mcp-server`. `node` (`toolchain`/`winget`, `latest_source winget:OpenJS.NodeJS.LTS`) probes `%PROGRAMFILES%\nodejs\node.exe --version` (leading `v` stripped) and cites the floor once, by the unique text anchor `[version]$NodeVersion -ge [version]` in `os_organism/setup.ps1` (a range: observed, not judged). `npm` is `bundled` (`manager_ref: node`, `latest_source` null) and probes `%PROGRAMFILES%\nodejs\npm.cmd --version`; dispatch answers it before the null-source fallback with `source-unavailable`, no error, and an `upstream_note` naming the parent row — never `os-delivered`. `git-mcp-server` (`manager_ref: npm`) lists the global tree with the same `npm.cmd`. No chain probe uses a PATH shim. A winget enumeration failure cascades `manager-failed` down the whole chain (`manager_subtree` is transitive).

The host `python` row (`%USERPROFILE%\…\Python314\python.exe`) declares nothing since AP-1a (F207-03): the worlds' `.python-version` pins and `requires-python` ranges belong to the governed interpreters (`runtime_context.governed_runtimes`), so a host patch moving apart from a world pin is no verdict.

### Offline inventory (`--inventory`, `inventory.py`, BL-207 D5)
A second view of the same observation code (`probes.probe`, `constraints.resolve_all`/`evaluate_declared`, `consumers.scan`, `worlds.UvWorldObserver`, `cargo_world.observe`, `runtimes.observe_governed_runtimes`) with no adapter, no upstream cache and no network; the only directory it touches is the fallback child envelope (`%TEMP%\epoptis-child-envelope`). Stdout carries exactly one JSON object; the caller keeps the bytes and their SHA-256 outside every observed root (no output switch).

| Key | Content |
|---|---|
| `schema_version` | `1` |
| `scope` | `repository` (root, origin kind and reason, package, `revision` = checkout `HEAD` via `git rev-parse` or the release manifest's `commit`, `release` identity `tag`/`commit`/`tree_digest`), `environment`, `profile` (system, machine, host name), `observed_at`, `binding` (`repo_root`, `revision`) |
| `subjects` | `row:<id>` per manifest row (installation from the row's own probe, declaration, consumers; each constraint with its `state`; `update` `not-observed` unless a captured report supplies it, then `historical: true`; `update.offer` the WinGet outcome, `UNKNOWN` for a winget row without a captured report, null for other sources); `host:ssh`, `host:ssh-fixed`, `host:scp`, `host:wsl` (G8); `rust-provision:<item>` per Verify item (G9); `world:<world_id>` per uv-world row and `world:<row id>` per cargo-world row (AP-1b); `devinfra-checkout:world`, `devinfra-export`, `devinfra-asset:<name>`, `oracle:interpreter`, `oracle:dist:<name>`, `oracle:docker-client`, `oracle:docker-daemon`, `oracle:sandbox-image`, `judge:<tool>` (AP-1c) from owner evidence, or one `not-observed` placeholder per owner. Installation status `present | absent | blocked | failed | not-observed` |
| `nodes` | the packages the links below lead through (*Package links*): graph endpoints with their own ids, never subjects |
| `links` | every `manager_ref` edge (`managed-by`, or `bundled-in` for a bundled row) with `installation_verified` for the Node.js chain; `exported-from-source` from `devinfra-export` to `devinfra-checkout:world` with `source_root_agrees`, `revision_agrees` and both revisions; then the package links |
| `owners` | per owner capture: `owner`, `binding`, `observed_at`, `capture` (`live`/`captured`), `item_count`, `failures` |
| `evidence` | per `--evidence` file: path, owner, binding, capture time, payload digest, accepted, reason |
| `gaps` | `code`, `reason`, `subject`, `scope` (`repository | host | evidence` or the subject's environment); any gap → exit 5 |
| `completeness` | `complete | partial`, gap count; complete never implies AP-1f coverage |

- **Ownership (OD1).** For a bundled row and its parent, `path_candidates(<stem>)` under the reporter process: the first PATH hit must be the probed absolute file, else gap `ownership-unverified` with both paths. Nothing is executed through the shim.
- **Host consumers (G8).** Each resolved by its consumer's mode: `ssh` and `scp` separately through PATH as `ops.py::_ssh_argv`/`_scp_argv` start them (every PATH candidate listed; the inventory's PATH is not the consumer's launch PATH — stated in the entry); `ssh -V` for identity; `host:ssh-fixed` is the Trial channel's client at `%SYSTEMROOT%\System32\OpenSSH\ssh.exe` (`_trial_ssh.py::_argv`), resolved in mode `fixed` and identified by its own `ssh -V`; `wsl.exe --version` (UTF-16LE decoded) as platform presence and host version only — no distribution, guest start or connection. A consumer whose call site is absent from the observed tree is `consumer-absent`. A fixed-path consumer (`probes.CONSUMER_FIXED`) never falls back to PATH.
- **Rust provisioner (G9).** The trusted PowerShell (*Trusted PowerShell* above), 7.4 or later within major 7 (`VERIFY_PWSH_FLOOR`, the provisioner's `#Requires`), `-NoProfile -NonInteractive -File <root>\tools\Invoke-RustProvision.ps1 -RepoRoot <root> -Action Verify`, in the envelope, 300 s, output capped at 8 MiB. Read whole or rejected whole: `PINS=` path and SHA-256 equal to the observed `tools/rust/tool-pins.toml`; every `ITEM=` line split by the ordered delimiters `ITEM= RESULT= PATH= FOUND= EXPECTED= OWNER= REASON=` (a delimiter twice = ambiguous; spaces inside values kept; `-` = empty); exactly the items the pins define, once each; a final `RESULT=`/`EXIT_CODE=` consistent with the process exit (0 all PASS, 2 BLOCKED). A consistent BLOCKED item is a result (`blocked`), not a gap. No action other than `Verify` is ever run. The owner binding records `shell` (path), `shell_origin`, `shell_version` and `shell_reason`. Without a usable shell the provisioner is not started and the failure (gap `owner-response-rejected`) is one of `untrusted executable: …` (version not asked), `PowerShell version insufficient: …` or `PowerShell version unreadable: …` (both identified), or `binary not found: …`.
- **Dependency environments (AP-1b).** Each subject carries `environment` and is attributed to its own root only; none substitutes another. *uv worlds* (root, device-agents, assessment): `declaration` = `declarations.enumerate_declarations` entries and groups; `lock` = `worlds.read_uv_lock_summary` (path, SHA-256, `package_count`, entries name/version/source kind) plus `currency` (`check_lock_currency`); `installation` = environment and interpreter checks of `UvWorldObserver.observe`, the site-packages distributions, the origin and the `governed_runtimes` entry. A lock entry is never an installation. Status `absent` for an absent root or venv (a result), `failed` + gap `world-check-unobserved` for an unknown check; `world-lock-unreadable` for an absent or unreadable lock. `device-agents` is this host's world only (BL-133 owns the Device). *Cargo worlds* (observer, seed): direct declarations, toolchain and lock contents from `cargo_world.observe`; installation `not-observed` (built tools are the `cargo-tool` rows; artifacts are not observed). Absent project = `absent`, no gap; a refused file = `failed` + `world-unreadable` naming file and reason. Measured 2026-12-21 at `4541af32`: lock entries 90/31/167 and 87/278, all three uv checks `conforms` in every uv world.
- **Owner evidence of the other environments.** No owner capture runs inside `--inventory`: it never reads another checkout, never starts lane tooling and never calls WSL. Missing owner evidence leaves one placeholder subject per owner and gap `owner-evidence-absent`; a rejected capture `owner-evidence-rejected`; one envelope per owner. In a sealed release (`environment` `materialized-release`) DevInfra envelopes are recorded `applicability: inapplicable` and read no further, and the DevInfra placeholders are inapplicable without a gap.
  - `devinfra-checkout` (F207-08): binding names the DevInfra checkout and its own revision, never the observed root (refused). Payload: root, revision, origin, the `WorldState` and the same uv facts as a Product world (dev groups, lock, venv distributions, interpreter identity). Subject `devinfra-checkout:world`, environment `devinfra-checkout@<revision>`.
  - `devinfra-export` (E1): captured under `tools/lane-exec.ps1 -Gate NoTest`. Rejected whole unless PYTHONPATH is the product root followed by the executing export (read as the capture interpreter's import path, `sys.path` after its script entry; this module reads no process environment, its children get `probes.ChildEnvelope.environment()`), exactly one layout (`os_devinfra` or `gepetto_devinfra` with `__init__.py`) and its `revisions.py` is the verifier, the records are `resolve`, `status`, `resolve` as `python -I -B <verifier> <action> --repo-root <root>` (`--require-run` on both resolutions when a run state exists, nothing else), every exit 0 with JSON, and the asset manifest is the export's `tools/bin/manifest.toml` with a matching digest. Paths compare by `Path.resolve()`. Then both resolutions must equal each other and agree with the executing export and the activation on source root, revision and export identity, select no binaries, and `status` must say `export_state` and `binary_store_state` `VERIFIED`. Otherwise every identity is kept, gap `devinfra-export-divergent`, and each asset is `not-observed` with `asset-unverified`: a failed group check confirms no member. Verified assets are `present` by group verification only. An expected asset (gitleaks, osv-scanner, lychee, scc, posix_sh) the manifest lacks is `absent` + `asset-undeclared`.
  - `assessment-oracle` (F207-07): the payload is `E3/assessment/dependency_evidence.py` JSON v1; its `observed_at` must equal `captured_at`. `oracle:interpreter` holds the guest identity and marker environment, `comparison_declared` against E³'s `EXPECTED_PYTHON_VERSION`; one `oracle:dist:<canonical name>` per distribution with `Requires-Dist`, `inspect-ai` against `EXPECTED_INSPECT_AI_VERSION`. A pin mismatch is a result (`violates`); every owner failure (stopped or unreachable guest, wrong interpreter) is gap `oracle-unobserved`; a name twice rejects the answer. An unselected profile is inapplicable.
    - *Sandbox (AP-1c).* `oracle:docker-client`, `oracle:docker-daemon`, `oracle:sandbox-image` from the payload's `sandbox`, each with the owner's own `owner_status`. An absent client or image (`absent`) and an unreachable daemon (`blocked`) are results; `failed` and `not-observed` carry gap `sandbox-unobserved`, so an unreachable daemon leaves the image a gap. An answer with a held or absent image but no answering daemon is rejected. `comparison_declared` holds the pin `<repo>@<digest>` against RepoDigests: `conforms`, `violates: wrong repository`, `violates: digest mismatch` or `violates: neither …`; `image_id` is kept apart and never compared.
  - `assessment-judge` (AP-1c, F207-06): `judge:<tool>` per agent CLI. Only the CLI the capture's judge selection names is applicable: `present` with version and path, `absent` (missing: a result), `blocked` (inaccessible) or `failed` (unverified), the last two with gap `judge-cli-unverified`. The others are inapplicable and were neither resolved nor started. No envelope means the selection is unknown: gap `owner-evidence-absent`. A status, version or applicability that contradicts the selection rejects the answer.
- **Owner captures** (`inventory.py capture`, each writes one envelope to `--out`, refused inside an observed root):
  - `devinfra-checkout --devinfra-root D`: a development checkout only; `uv tree --frozen` and `uv export --locked` offline through `worlds.run_uv` (no download, sync or environment creation) and the interpreter identity in the bytecode-free child envelope. Measured 2026-12-21: Lane 9 file tree byte-identical before and after.
  - `devinfra-export --repo-root R`: only inside `tools/lane-exec.ps1 -LaneRoot R -Gate NoTest -Command "python -B -m ... capture devinfra-export --repo-root R --out FILE"`; runs the export's `revisions.py` read-only actions above under the canonical interpreter, `GIT_*` removed, 240 s each. No update, acquire, activation or cleanup.
  - `assessment-oracle --repo-root R --profile ID [--start-guest]`: runs `<R>/<package>/E3/assessment/.venv` Python `-B -m <package>.E3.assessment.dependency_evidence --profile ID` with cwd and PYTHONPATH `R`. Profiles `oracle-required`, `oracle-not-required`. `--start-guest` passes through only an expressly authorized guest start.
  - `assessment-judge --repo-root R --judge SPEC`: the same interpreter and module with `--judge SPEC`; `SPEC` is the run's `--judge` selection (`agent-cli:claude-code`, `agent-cli:codex`, an endpoint) or `none` for an unjudged run. PATH is the capture's, not necessarily the judged run's (stated in the entry).
- **Evidence envelopes.** JSON object with exactly `owner`, `binding`, `captured_at` (ISO with offset), `payload_sha256`, `payload` (text), plus `exit_code` for `rust-provision`. Owners: `devinfra-checkout`, `devinfra-export`, `assessment-oracle`, `assessment-judge` (above), `rust-provision` (a captured Verify answer, parsed as above, replacing the live capture) and `dependency-report` (a captured `latest.json`, BL-121/AP-4c, whose `generated_at` equals `captured_at` and whose observed root is this scope's). A wrong digest, an unsupported owner, extra keys (no raw environment), more than 8 MiB or another binding than the scope's (for `devinfra-checkout`: the observed root's own) is rejected with a gap; it is never substituted for this scope.

### Package links (`package_links.py`, BL-207 AP-1e, D3)
`collect_package_links(scope, observations, scratch)` returns `nodes`, `links` and `gaps` for `--inventory`; `latest.json` carries none of it. The package set the regular report compares stays the flat projection.

| Source | Links | Not claimed |
|---|---|---|
| uv worlds (root, device-agents, assessment) | layer `projection`: `uv tree` by its own ids, for the environment's interpreter and groups. Layer `lock`: every original `uv.lock` reference with its marker. Layer `declaration`: each `pyproject.toml` line joined to the lock's project entry; `selected` says whether the projection took its root | a lock link is possible, not installed |
| DevInfra checkout | the same builder on `facts.link_sources` of the owner capture. A capture without it: gap `package-evidence-absent` | |
| Cargo worlds | layer `lock`: `Cargo.lock` references (name, version, source as far as the lock states them); `condition_state` is `not-recorded`, because the lock keeps no target. Layer `declaration`: `Cargo.toml` entries with alias, kind, target, requirement | no build, target or feature selection |
| Oracle guest | layer `installed`: captured `Requires-Dist` between `oracle:dist:*` subjects. Markers are evaluated only against the captured marker environment; a missing value or an extra (which ones were requested is not recorded) leaves `conditional`. `satisfied: false` is a result, not a gap | |
| Git MCP | layer `installed`: `package.json` files below `<install_location>\node_modules` of the `npm-global` row, resolved by Node's upward search. `requires-peer` apart from `requires`; `optional`, `bundled`, `alias` kept; an absent optional package is a result | semver ranges are recorded, not evaluated; `devDependencies` are not read; nothing about what the shipped code imports |

- **Link.** `from`, `to`, `kind` (`package-root`, `requires`, `requires-peer`, `extra-of`, `declares`), `layer`, `source`, verbatim `reference`, `condition` and `condition_state` (`unconditional | conditional | applies | excluded | not-recorded`), `resolution`, `candidates`, `attributes`, `evidence` (locator and SHA-256). `package-root` leads from the world's subject to its root packages. Read backwards by `to`, links give a package's consumers. Cycles are kept; a walk must guard against them.
- **Only unique targets.** `resolution` other than `unique` (`missing`, `ambiguous`, `refused`) leaves `to` null and the candidates listed. No version is ever preferred.
- **Node id** `pkg:<ecosystem>:<world>@<revision>:<native id>`; lock and projection describe one package as one node (`layers`). Extras (`name[extra]`), groups (`name:group`), the project and the workspace are nodes of their own `kind`. The revision is the observed `HEAD`; uncommitted input shows only in the evidence digests.
- **npm authorization.** The manifest row's `install_location` binds the one tree that is read. Unexpanded: `npm-root-unauthorized`. A root package other than the name and version `npm ls -g` listed: `npm-root-contradicted`, nothing kept. Junctions and links are resolved first; one that leaves the root, or a name that is no package name, is `npm-path-escape` and not followed.
- **Gaps** (each makes the snapshot partial): the npm codes above, `npm-root-missing`, `package-endpoint-missing`, `package-endpoint-ambiguous`, `package-projection-unavailable` (unknown origin, no environment, uv failed), `package-lock-unreadable`, `package-schema-unsupported` (uv.lock 1, uv tree `preview`, Cargo.lock 3 and 4), `package-evidence-moved` (lock changed since the world was observed), `package-evidence-malformed`, `package-evidence-absent`, `package-requirement-unreadable`, `package-layout-missing`, `package-world-escape`, `package-scratch-refused`. A malformed source costs only its own environment's graph.
- **Scratch.** `uv tree` runs once more per uv world, with cwd and cache in the child envelope, refused when that lies inside an observed tree. Everything else is a file read. Credentials in URLs are replaced by `***`.
- Measured 2026-12-22 on Lane 1 without owner evidence: 722 nodes, 2,225 package links, no package gap, about 21 s for the whole inventory.

## Dependencies

**Requires:** uv (`uv tree --frozen --format json`, `uv export --locked`) · winget · PyPI · GitHub Releases API (tunnel-client, cloudflared, caddy, powershell-adapter-host) · Node.js and its bundled npm at `%PROGRAMFILES%\nodejs` (rows node, npm, git-mcp-server) · for `--inventory`: `pwsh` (Rust Verify), `git` (checkout revision), uv (world projection) · for captures: the bound DevInfra export (via `tools/lane-exec.ps1`) and the Assessment interpreter (Oracle, judge) · crates.io and `static.rust-lang.org` (Rust rows) · `packaging` and `PyYAML` in the lane's root `.venv`.

## Used By

- **Epoptis Observer collector** (`os_organism/Epoptis/observer/src/collector/`). Runs `<launcher_root>\.venv\Scripts\python.exe -m os_organism.Epoptis.dependency_reporting.report` directly (no PowerShell), reproducing the launcher: `collector/launcher.rs` holds the interpreter path, module, removed-variable list and set variable, and its test `collector::tests::the_direct_start_matches_the_launcher_script` reads `Invoke-DependencyReport.ps1`
  and fails on any difference. Its launcher identity hashes every `*.py`/`*.yaml`/`*.ps1` directly in this directory plus the `packaging`/`PyYAML` `RECORD`s. It parses `latest.json` against closed types (unknown keys and unknown values of `observation_status`, `comparison_declared`, `comparison_upstream`, world verdict, origin kind, cargo applicability and crate status are refused), so **any new key or enum value in `latest.json` breaks the Observer** until its types
  move too. `observer/src/change/layout.rs` mirrors the release-layout rule of `worlds.py`.
- **`tools/Invoke-EnvironmentProvision.ps1`** (contract: `tools/Invoke-EnvironmentProvision.FACT_SHEET.md`). One Python block on the lane's Root interpreter (`-I -B`, repo root first on `sys.path`) consumes exactly: `probes.child_envelope(cache_dir)`; `worlds.UvWorldObserver(origin_root=<RepoRoot>).observe(world_id, world_root)`; `WorldState.checks` and `.environment`; `WorldCheck.check`, `.verdict`, `.detail`;
  `worlds.CONFORMS`; `environment.evidence["projection_duplicates"]`. It refuses a world when any check is not `conforms`, or when that evidence key is non-empty under `conforms` (the refusal lives only in the tool). `tests/test_environment_provision_coupling.py` runs the tool's block against this observer, so renaming any of these parts fails a test.
- `latest.json` is the designated surface for any further consumer.

Not consumers: `tools/release/materialize.ps1`, `tools/release/release-common.ps1` and `os_organism/EC/bootstrap/facts.py` name this directory only for `Invoke-Observer.ps1`.

**Documentation is neither anchored nor a consumer.** No `declared_constraints` entry in `dependency_manifest.yaml` cites a Markdown file; the consumer scan reads only `consumers.SCANNED_SUFFIXES` (`.ps1 .cmd .bat .sh .py .js .mjs .cjs .toml .yaml .yml .json .vbs`) and the capability scan only `.py`. A document edit changes no consumer fact and no anchor verdict. The scan matches a row's names as plain text, not as calls: `node` also matches DOM nodes in UI `.js` files, so an edge says the name occurs in that file, not that the file starts the tool.

## Key concepts

- **Provenance anchor:** how a `declared_constraints` entry cites where a constraint is declared. Never a line number. `anchor: {key: "<dotted.path>"}` (TOML/JSON), `anchor: {text: "<verbatim>"}` (must match exactly one line; snippet excludes the declared value), `anchor: {whole_file: true}`, or no anchor when the fact is the file's existence. `expected_sha.provenance` is an anchor too, located by `artifact_name`.
- **Anchor verdicts:** `verified | unanchored | failed`. `unanchored` (whole-file citation or a source outside the repository) is not a failure; only `failed` is red.
- **observation_status:** `ok | source-unavailable | manager-failed | parse-failed`. A failed local probe leads, then the upstream status. `manager-failed`: the manager whose listing this lookup reads could not enumerate. Any `unknown` comparison MUST carry a non-ok status.
- **comparison_declared / comparison_upstream:** the two comparison axes, separate per row.
- **Constraint state** (`constraints.constraint_state`, per source and field): `exact-pin` (the only kind compared), `recorded-not-evaluated` (floor or range), `unresolved-anchor`, `whole-file-reference`. A row without constraints has none. Under `no-declaration`, `latest.md`, the inventory and `comparison_declared_reasons` name each one instead of a blanket "ranges only".
- **Declaration-capped row:** the latest published version does not satisfy the declared specifier; distinct from plain `behind`, where a lock refresh suffices.
- **`bundled`** (acquisition kind): delivered inside the installation of the row its `manager_ref` names; no upstream of its own (npm in Node.js).
- **unmanaged_reason:** required exactly when `manager_ref` is null — `os-delivered | external-manager-no-row | manual-vendor-drop | unmanaged-finding`.
- **`host-bootstrap-inventory`:** category for a manifest interpreter row that is not a governed runtime; its binary is compared against every governed interpreter, a match is a contradiction.
- **`runtime-bundled`:** management class for a capability nobody acquires; no upstream axis.
- **Declared floor:** the minimum capability version the consuming code enforces, extracted every run from its comparison against `*_version_info`; strictest binds. `contract_conformity` is `conforms | violates | unknown`.
- **Coverage block:** per-run statement of what was NOT observed — `covered_surfaces`, `explicitly_deferred`, `unresolved_discoveries`, `discovery_errors`, `conflicting_sources`.

### Watchlist
The manifest's second list. A `dependencies` row records what a thing IS; a `watchlist` entry records a condition somebody waits for that **no comparison axis can express** (a newest release still inside an advisory's range, an embedded component that has not moved, a transitive package nobody can retire by decision, a pin that needs an upstream publication, a maturity nobody may threshold yet).
- Required: `id` (kebab-case, unique), `subject` (a row id or `null` — never an invented row), `kind`, `condition`, `rationale`, `recorded`.
- `kind` ∈ `meta.watchlist_kinds`: `release-threshold | component-threshold | transitive-retirement | maturity`; undeclared → check `11-watchlist` refuses.
- No verdict: check 11 rejects `status`, `verdict`, `met`, `satisfied`, `triggered`, `action`, `due`, `priority`, `severity`.

## Extension procedure

Adding or changing a row, anchor or vocabulary. Read the header of `dependency_manifest.yaml` first; it is the field reference.

1. **Row:** add it under `dependencies:` with every required field (`id`, `class`, `manager_ref`, `acquisition_kind`, `install_location`, `declared_constraints`, `version_check`, `latest_source`, `version_scheme`, `prerequisite_notes`, `aliases`, `source_annotation`; `unmanaged_reason` iff `manager_ref` is null). Paths use the declared location tokens, never absolute paths (check `5-no-absolute-paths`). Use an absolute token path in `version_check.bin` wherever the identity
   depends on which copy answers (a bare name follows the launching shell's `PATH`). Never add package rows for a uv world: packages come from the projected lock.
2. **Anchor:** cite the declaring file with a `key`/`text`/`whole_file` anchor — never a line number (check `10-anchors`), never a copied value. A `text` snippet must occur exactly once and exclude the value.
3. **Prove:** `Invoke-DependencyReport.ps1 --verify-anchors` (no network, no writes) and the offline suite. **Anchors are executable:** `tests/test_manifest_loader.py::test_every_anchor_of_the_shipped_manifest_holds` verifies every anchor of the shipped manifest against the repository, so editing a cited file (renaming a key, rewording an anchored line, moving the file) fails that test; move the anchor in the same change.
4. **Watch kind:** add it to `meta.watchlist_kinds` **and** to `render.py` `_WATCH_KIND_LABEL` in one change (the renderer silently falls back to the raw value).
5. **Capability:** a runtime-bundled capability is a `capabilities.py` registry entry plus its evidence proof, never a manifest row.
6. **Escalate:** a new class, acquisition kind, scheme, strategy, token, origin kind, report key or enum value is a schema extension — ESCALATE, never an executor decision — and the Observer's closed `latest.json` types must move with it (*Used By*).
7. Rust toolchain renewal: *Rust rows*, *Renewal lockstep*.

## Gotchas

- **A duplicate mapping key is a parse failure, not last-wins.** Check `1-yaml-parse` uses a strict loader (a local copy); a key duplicated inside one row would otherwise collapse before `2-unique-ids` could see it.
- **A text anchor matching two lines fails**, never first-match.
- **A green report is not a green system.** It holds for the named surfaces at the named time, minus the coverage block's omissions.
- **The host `python` row is not the runtime.** It can report the same Python version and bundle a different SQLite. Never read a capability version, floor or world verdict off it.
- **A capability floor is only as current as its code.** A renamed constant or rewritten comparison turns `floor_status` into `version-dependent-usage-without-parsable-floor`.
- **`uv-world-device-agents` on the MainHost says nothing about the model host:** the installed set follows platform and interpreter, so a Linux target differs by construction.
- **A device-world lock refresh without a local sync reads `environment: violates`, honestly.** The device `.venv` on the build host is not the deployment. Shape: `missing: []`, `extraneous: []`, one mismatch per moved package with `expected` newer than `installed`; the upstream axis then reads `behind`. Non-empty `missing`/`extraneous` is a different, worse finding.

- **The tunnel drop is machine-local custody.** `tunnel-client` resolves through `%OS_ORGANISM_TOOLS_ROOT%/OpenAITunnelclient`, outside every repository and release; nothing restores it. Without `--tools-root` the row is `source-unavailable` by design. No declared constraint (an in-repo anchor would say nothing about the drop); its digest provenance is the vendor's `SHA256SUMS.txt`, reported `unanchored`. Only hashing the executable shows whether it is
  still the witnessed one. The `cloudflared.exe` inside that archive is not the `cloudflared` row.
- **`powershell-adapter-host` is not `powershell-7`.** It is the distribution `../language_adapters/powershell-host.json` pins for the PowerShell language adapter, read from the receipt of the release's own copy; nothing is started. In a lane, whose copy lies in the machine-local root, the row is `source-unavailable` by design; its constraint still names the pinned version.
- **`cloudflared` is a host install** (vendor MSI under `%PROGRAMFILES_X86%/cloudflared`, Windows service `Cloudflared`; `manual-vendor-drop`). `vendor_attested_digests` covers the installed executable; `expected_sha` names the MSI. The tunnel token and configuration are never read.
- **Bootstrap limit / self-observation.** The reporter's own runtime lives in the observed `uv-world-root`; a defect there is a crash, not a row, and a failed start is a failed observation, never proof of conformity.
- **`uv tree --preview-features json-output` is experimental.** A schema change degrades the environment check to `unknown`/`parse-failed`, never to an empty expected set; a uv upgrade is the trigger.
- **`latest.md` cannot know its own age.** Use `generated_at`; regenerate before acting.

## Invariants

- Missing evidence means `unknown` with a reason. Never infer observation from a declaration or origin from installed packages.
- Keep every observed-environment child inside the envelope. All uv calls require `worlds.assert_noninterfering` (`export` or `tree`, `--offline`, `--no-python-downloads`, `--frozen` or `--locked`).
- Keep outputs outside releases. Exclude `update_required`, `recommended_version` and `should_upgrade` from manifest and reports (`6-forbidden-terms`).
- Use authoritative machine-readable sources where available. Escalate schema and enum changes.

## Test/Smoke

```powershell
Set-Location D:\Os\Dev_Lane1
.\.venv\Scripts\python.exe -m pytest os_organism\Epoptis\dependency_reporting\tests
.\os_organism\Epoptis\dependency_reporting\Invoke-DependencyReport.ps1 --verify-anchors
.\os_organism\Epoptis\dependency_reporting\Invoke-DependencyReport.ps1 --print-md
```

The test suite runs offline on fixtures; it observes neither the real host's worlds nor the network. The smoke report run (last line) does go online (see *Network egress*). Non-interference is proven by the uv argv guard tests (`tests/test_world_state.py`), which refuse every reconciling verb and state-changing flag and show `run_uv` cannot bypass the guard. `tests/test_cargo_world.py` uses synthetic Cargo worlds and reads the two tracked Cargo projects (`os_organism/Epoptis/observer`,
`tools/rust/seed`) only for facts that survive a re-lock, checking they stay byte- and mtime-identical.

Tests marked `tier_b` run only at T3; T1/T2 plans deselect them.
