# Dependency Reporting - Fact Sheet

**Component:** Gepetto.Epoptis.dependency_reporting
**Fact Sheet Version:** v1.6.1
**Describes Code Version:** `7d9eb78f`
**Last Updated:** 2026-11-24
**Maintainer:** Mirko Kubin
**Status:** Production-Ready

Observation only. This component reports dependency state; it never installs, upgrades, resolves, repairs or recommends.

---

## Interface

### Entrypoints
| Entrypoint | Use |
|---|---|
| `Invoke-DependencyReport.ps1` | Canonical. Resolves its own lane root's `.venv\Scripts\python.exe` (from the script location, never from `--repo-root`) and runs the module directly. No uv in the startup path. |
| `Invoke-Observer.ps1` | Not a reporter entrypoint: the Epoptis Observer's lane command (`build`, and `check` / `start` / `stop` / `rebuild-state` by `-Instance <id>` or by port; `check` starts nothing and answers `[OK] check: …` exit 0 or the start refusal, exit 2, and MainHost runs it before opening the Observer pane), hosted in this package for its bounded test routing; documented in `Gepetto/Epoptis/observer/FACT_SHEET.md`, its release form and release mode (BL-192 AP-9) under "Observer lane command in a release" below. |
| `python -m Gepetto.Epoptis.dependency_reporting.report` | Direct module call. Requires the canonical interpreter and the lane root importable (cwd at the lane root, or `PYTHONPATH=<lane root>`): `Gepetto` is not installed in the venv. |

### Observer lane command in a release (BL-192 AP-9)

`Invoke-Observer.ps1` has two modes, decided by its root (three levels above the script):

| | Lane (no `release.json` at the root) | Release (`release.json` at the root) |
|---|---|---|
| Binary and receipt | `<lane drive>\Temp\epoptis-observer\<12 hex>\x86_64-pc-windows-msvc\release\` (unchanged) | `<release>\Gepetto\Epoptis\observer\bin\epoptis-observer.exe` and `epoptis-observer.receipt.json`, ordinary tree files listed in `release.files.sha256` |
| `build` | builds (below) | refused, exit 2: a sealed release never builds |
| `check` / `start` / `stop` / `rebuild-state` | today's receipt checks: key set, `cargo_lock_sha256` = the crate's `Cargo.lock`, `binary_sha256` = the binary | the same, plus the receipt's `commit` = `release.json`'s `commit`; a refusal names "materialize it again", never `run: build` |

- **Every build** (lane and release) runs with `CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_RUSTFLAGS=-Clink-arg=/Brepro`
  (PL ruling H1, 2026-11-24). The variable is target-specific, so the cleared `RUSTFLAGS` stays unset.
  `RUSTFLAGS` and `RUSTC_WRAPPER` are removed from the build environment, not set to an empty value:
  cargo prefers an empty `RUSTFLAGS` to the target-specific flags, which silently dropped `/Brepro`
  before WO-9-C's correction.
  It is set for the build and restored afterwards like the others; no path remapping. Two clean
  builds of one commit on this host are byte-identical; the crate's own source paths are relative, so
  the source location does not matter. Dependency paths under `CARGO_HOME` are embedded.
- **`build -ReleaseCommit <40 hex>`** is the release build form; materialize step 6c runs it on the
  extracted release tree before the inventory (`tools/release/README.md`).
  - It builds the tree's own sources with the same cargo arguments and environment, without git.
  - It refuses on a git checkout (`.git` at the root), on a malformed commit, and with any verb other
    than `build`.
  - It places the binary and a schema-1 receipt in the tree: `commit` = the given commit, `dirty` =
    false, `lane_root` = the release directory (PL R2).
  - It then removes its target directory, which belongs to that release root alone.
- **`probe <port>` / `probe -Instance <id>`** (BL-192 AP-9 WO-9-D) is the release fence's
  absence proof. It is read-only: it starts, builds, signals and writes nothing, and it works in
  lane and release mode. It has the same instance selection and refusals as `start` (exit 2: no
  instance entry for the port, binary or receipt missing or mismatching). It then answers:

  | Exit | Answer | Evidence |
  |---|---|---|
  | 0 | running | the binary's `control --action status` answered over the instance's control pipe (an Observer without its listener included), or there is no pipe but the instance's stop event exists (starting or shutting down) |
  | 4 | not running | no control pipe AND no stop event, or no state directory: the evidence on which `stop` reports "not running" |
  | 5 | cannot tell | no `state_dir` for the instance in the machine file, `control` failed otherwise, or the event cannot be looked up |

  - The stop event is opened for `SYNCHRONIZE` only, never set, under the Observer's own name for it.
    The name is `Local\epoptis-observer-stop-` plus the 16-hex FNV-1a 64 of the canonical
    (`\\?\`-prefixed final path), lowercased state directory, as in `observer/src/stop.rs` and
    `state/lock.rs`.
  - The script restates that rule. The tests compute the name independently, and the WO-9-D real
    link showed it equal to the one the Observer prints at start.
- Tests: `tests/test_world_state.py` (`TestLaneCommand*`, beside the materialize contract pin) runs the real script from a scratch root with a stand-in binary
  and a stand-in `cargo` on PATH; nothing builds, and the machine file is never read.

### Quick Example (a dev lane observing itself)
```powershell
cd <lane root>
.\Gepetto\Epoptis\dependency_reporting\Invoke-DependencyReport.ps1
```

### Production Form
Production is observed by the **MainHost-managed Epoptis Observer** of the active release (BL-192): `D:\Gepetto_Prod\gepetto.cmd start` starts it with the five services as the optional sixth service `epoptis`, on port 8900 (Caddy + 820), from the release's own sealed binary, for the machine-file instance `production` (`D:\Gepetto_Local\machine-config\observer.local.json`: `launcher_root` `D:\Gepetto_Prod\current`, `state_dir` `D:\Gepetto_State\epoptis\observer`, `scratch_dir` `D:\Temp\epoptis-observer\production\collector`). Its collector runs this Reporter from `launcher_root` with that root's `.venv` and writes reports and cache only to `scratch_dir`; the state is the Observer's own. `stop` ends it, and the release fence proves it absent before every switch (`tools/release/README.md`, Fence). Start, status, stop and the refusals: `Gepetto/EC/bootstrap/FACT_SHEET.md`; the Observer itself: `Gepetto/Epoptis/observer/FACT_SHEET.md`.

A one-off report by hand stays possible: observe the release, the machine-local tools and the instance explicitly; write only under the state root:
```powershell
.\Gepetto\Epoptis\dependency_reporting\Invoke-DependencyReport.ps1 `
    --repo-root D:\Gepetto_Prod\current `
    -ToolsRoot D:\Gepetto_Prod\tools -InstanceRoot D:\Gepetto_Prod\instance `
    -ReportsDir D:\Gepetto_State\epoptis\reports -CacheDir D:\Gepetto_State\epoptis\cache
```
By hand it runs from a lane root (`cd <lane root>`). The interpreter is always the launcher's own root `.venv` (the Observer's collector: `launcher_root`'s); `--repo-root` names only what is observed. Every child listed under **Subprocesses** runs inside the **Child Envelope** the reporter enforces itself, from any entry point. The CLI (launcher or `python -m`) refuses any output directory inside a release (exit 4); a library caller of `generate_report()` must pass a cache directory outside any release itself, because the library does not check it.

### CLI Flags
| Flag | Default | Effect |
|---|---|---|
| `--manifest` | module `dependency_manifest.yaml` | Manifest path |
| `--repo-root` | derived from module location | Observation target behind `%GEPETTO_OS_ROOT%`; its `release.json` / `.git` selects each world's projection. Never switches the executing interpreter. Drives all fixture-based tests. No `-RepoRoot` alias |
| `--tools-root` (`-ToolsRoot`) | none | Machine-local tools root behind `%GEPETTO_TOOLS_ROOT%` (production `D:\Gepetto_Prod\tools`). Unset: rows under it stay unexpanded and `source-unavailable` |
| `--instance-root` (`-InstanceRoot`) | none | Instance root behind `%GEPETTO_INSTANCE_ROOT%` (production `D:\Gepetto_Prod\instance`). Observed by file presence only (`runtime.local.json`, `client_topology.local.json`), never by content |
| `--reports-dir` (`-ReportsDir`) | module `reports/` | Output directory (production `D:\Gepetto_State\epoptis\reports`). Refused inside a release root |
| `--cache-dir` (`-CacheDir`) | module `.upstream_cache/` | Upstream response cache (production `D:\Gepetto_State\epoptis\cache`). Refused inside a release root |
| `--print-md` | off | Also render the markdown view to stdout |
| `--verify-anchors` | off | Prove every provenance anchor still holds, then exit. Writes no report, makes no network call. Exit 1 if any anchor failed. |

### Exit Codes
| Code | Meaning |
|---|---|
| 0 | Report written (or, with `--verify-anchors`, every anchor held) |
| 1 | `--verify-anchors`: an anchor failed; otherwise an uncaught crash |
| 2 | Manifest rejected (also under `--verify-anchors`), or an argparse usage error; no report written |
| 3 | Observation invariant broken; no report written (the upstream cache and the envelope directories may already have been written) |
| 4 | A reports or cache directory — given or defaulted — lies at or below a directory carrying `release.json`; refused before anything runs or is written (CLI only) |
| 64 | (launcher) Canonical `.venv` absent |
| 65 | (launcher) Interpreter absent |
| 66 | (launcher) Module not importable (checked before the reporter runs) |

Version drift is NOT an exit condition. The launcher starts, the reporter records the drift.

---

## State

**Manifest:** `dependency_manifest.yaml` — 22 observation rows. It identifies observation subjects and stores facts only where no machine-readable authoritative source exists. Declared values (including `runtime.json` keys) are resolved live through durable anchors; the reporter observes them and never becomes their runtime authority.

**Output:** both replaced atomically per run (temp file, then rename). `reports/` is gitignored. Production writes to `D:\Gepetto_State\epoptis\reports`, passed explicitly; no output directory may lie inside a release (exit 4).
| File | Role |
|---|---|
| `reports/latest.json` | Primary artifact, machine-readable, complete |
| `reports/latest.md` | Rendered view. Lossy and self-declared as such. Carries absolute `generated_at`. |

**Cache:** `.upstream_cache/` — one file per upstream response, ≥24 h, gitignored. Doubles as the offline path. Production: `D:\Gepetto_State\epoptis\cache`, passed explicitly. Also holds the child envelope's `child-cwd\` (kept empty) and `uv-cache\`.

**Run block (additive):** `run.observed_roots` names the path and source (`--repo-root` / `module location` / `--tools-root` / `--instance-root` / `not given`) and existence behind each of the three Gepetto tokens, plus the instance files' presence; `run.world_origins` maps each uv world to its evidenced origin; `run.child_envelope` states the envelope.

### Configuration and Host Boundary

Dependency Reporting has observation inputs, not Gepetto runtime authority:

| Input | Classification | Behavior |
|---|---|---|
| `--manifest`, `--repo-root`, `--tools-root`, `--instance-root`, `--reports-dir`, `--cache-dir` | host/invocation boundary | Selects observation catalog, subject roots and output locations for this run. No environment variable supplies the tools or instance root: Epoptis imports neither persistence nor config |
| `release.json` / `.git` at the observed root | observed origin evidence | Selects each world's expected projection; read, never written |
| `GITHUB_TOKEN` | host/process boundary | Optional GitHub API authentication; empty/whitespace is unset and token values are never reported |
| `WINGET_DISABLE_INTERACTIVITY` | host integration | Temporarily forced for the Winget subprocess and restored exactly afterward |
| `GEPETTO_PM_HOME`, `USERPROFILE`, `ProgramFiles`, `SystemRoot` | host-root boundary | Resolves declared portable location tokens from the environment (no CLI override; the library `probes.default_roots(pm_root=…)` overrides `GEPETTO_PM_HOME`); unset `USERPROFILE`, `ProgramFiles`, `SystemRoot` fall back to the home directory, `C:\Program Files`, `C:\Windows` |
| `ProgramFiles(x86)` | host-root boundary | Resolves `%PROGRAMFILES_X86%` (the 32-bit program root a 64-bit Windows sets). No default: when the variable is unset the token is not defined, and a row under it stays unexpanded and `source-unavailable` |
| `runtime.json`, TOML and other cited declarations | derived/observed | Values are read live by key/text/whole-file anchors; the reporter neither supplies nor defaults them |

The Caddy observation row locates the installed artifact and independently
anchors `paths.caddy_bin` in `runtime.json` as the location contract. This is a
conformance observation, not a second source used by Bootstrap or Caddy. It also
anchors the `"version":` line of `tools/release/caddy.lock` (JSON under a `.lock`
suffix, which the key reader would parse as TOML, so located by text).

---

## Observation Axes

| Axis | Scope | Network |
|---|---|---|
| Declared | Installed value vs the system's own declaration, read live through a durable anchor | no |
| Upstream | Installed value vs latest observable stable release | yes |
| Integrity | SHA match where a digest is published | yes |
| Liveness | Last release date, recent release dates, deprecation signals | yes |

### uv World Checks (per world, independent verdicts)
| Check | Question |
|---|---|
| Lock currency | Is `uv.lock` current for `pyproject.toml`? |
| Environment | Do installed packages match the uv-native projection of the frozen lock? |
| Interpreter conformity | Does `.python-version` match the interpreter the environment actually runs? `pyvenv.cfg` corroborates; a contradiction between the two is reported. |

### Environment Origin (`world_state.environment_origin`)
The environment check's expected set follows how the environment was MADE, as evidenced at the observed root — never what is installed. Lock currency and interpreter conformity do not depend on it.

| Evidence at the observed root | Origin | Projection |
|---|---|---|
| `.git` (dir or worktree file) at or above, no `release.json` | `dev-checkout` | default groups (`dev` included) |
| `release.json` at the observed root with the closed manifest-v1 key set, `schema_version` 1, a well-formed `lock_digest`, a non-empty `tag`/`materializer_version` and a boolean `rehearsal`; no `.git` at or above; `lock_digest` = sha256 of the observed `uv.lock`; root world | `materialized-release` | `--no-dev` — the sync contract of `tools/release/materialize.ps1` step 4, pinned by `test_world_state.py::TestReleaseSyncContractPin` |
| the world `Gepetto/E3/assessment` under a root that classifies as `materialized-release` above; `release.files.sha256` readable and its sha256 = the manifest's `tree_digest`; it lists `Gepetto/E3/assessment/{uv.lock,.python-version,.venv/pyvenv.cfg,.venv/Scripts/python.exe}`; those four files exist | `materialized-release` | `--no-dev` — materialize step 5b syncs the Assessment world with step 4's flags |
| both markers; `release.json` not v1 or unreadable; `lock_digest` naming another lock; any other non-root world under a release, or the Assessment world without the evidence above; no marker at all | `unknown` | none taken: environment `unknown` / `source-unavailable` with the reason |

**Nested Assessment world, UNKNOWN reasons.** Each names its cause:
- another nested world: "evidences only the root world's environment". `uv-world-device-agents` is never provisioned by the materializer.
- inventory absent or not UTF-8: "release inventory … is missing or unreadable".
- inventory sha256 ≠ `tree_digest`: "contradictory: the release inventory digest … differs from release.json tree_digest".
- markers neither listed nor present, the shape of a release without the Assessment world (v1.1.0 and earlier): "the Assessment venv is missing from this release".
- markers present but not listed: "Assessment markers not listed in release.files.sha256".
- markers listed but absent: "Assessment markers listed in release.files.sha256 but missing on disk".

Consumers branch on `kind` only, never on the reason text. The evidence of a nested release origin adds `tree_digest`, `observed_tree_digest`, `inventory_entries` and `assessment_markers`.

**Non-goal: no integrity verification.** The only file hashed is `release.files.sha256` itself. No listed file is hashed and nothing is compared with its listed sha256: that is the release tools' `Get-ReleaseIntegrityProblem`. The nested classification, like the root one, selects a projection and grants no install, sync or update authority; the Assessment `pyproject.toml` (its default groups) is not read.

The manifest-v1 reading is a deliberate local copy of the closed key set with a subset of its value checks (Epoptis has no cross-domain import edges); `persistence.state_root` remains the only authority on what a release is. **`materialized-release` is release projection evidence, not a fully validated release identity:** it selects which dependency projection to expect from a structural manifest read and a `lock_digest` match; it does not verify the `commit`, `tree_digest`/`venv_digest`, the seal or that `current` points at the root (that is `persistence release-identity` / `is_production_root()`), and Epoptis is no second manifest authority.

**The declarations axis uses the same origin.** `observe_row` hands each world's origin — the observer's, or the same `classify_origin` when no observer classified one — to `observe_declarations`. A declaration in a group the origin's projection flags exclude (`--no-dev` → `dev`) carries `expected_installed: false` (status `source-unavailable`): it is not asked upstream, not reported missing and not a discovery error; the markdown lists it as "not installed by this environment's origin". A dev checkout is unchanged; under `unknown` nothing is excluded and a missing declaration names the origin reason. Every declaration carries `environment_origin`. The installed population never sets the expectation.

### Child Envelope (`run.child_envelope`)
Every child the reporter starts through a row probe or against an observed environment — the uv calls, the world interpreter's `-c` probes (version, runtime identity, sqlite3), and every row `version_check` — runs inside one envelope, enforced in `probes.run_argv` and bound by `generate_report` to the run's `--cache-dir`. It therefore holds for any entry point: the launcher, `python -m`, or a library call (`generate_report(cache_dir=None)` binds the module-local `.upstream_cache`; a probe called outside `generate_report` falls back to `%TEMP%\epoptis-child-envelope`).

| Property | Value |
|---|---|
| cwd | `<cache-dir>\child-cwd`, created empty; a non-empty one **refuses** the spawn (never cleaned — the reporter does not delete) |
| set | `PYTHONDONTWRITEBYTECODE=1`, `UV_CACHE_DIR=<cache-dir>\uv-cache` (a pre-set value is replaced) |
| removed (never emptied) | `PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `VIRTUAL_ENV`, every `UV_PROJECT*` (names matched case-insensitively) |

An envelope that cannot be prepared is reported like a missing binary (`source-unavailable`). Only the two adapter calls in `adapters.py` — `winget upgrade` and `npm view` — keep the parent environment. The launcher removes `PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `VIRTUAL_ENV`, `UV_PROJECT` and `UV_PROJECT_ENVIRONMENT` from the reporter process (removed, never set empty: uv reads an empty `UV_PROJECT` as `--project` without a value), sets `PYTHONDONTWRITEBYTECODE=1`, and restores the caller's values on exit; its `Push-Location` serves only the `-m` import and is never a child's cwd.

### Subprocesses Against an Observed Root
Everything else the reporter does there is a file read (`rglob` consumer and capability scans, anchors, dist-info `METADATA`, `release.json`, `pyvenv.cfg`).

| Subprocess | When |
|---|---|
| `uv export --locked --offline --no-python-downloads --project <world> [--python <world .venv python>] --format requirements.txt --no-hashes --no-header --no-annotate --no-emit-project` | per uv world whose root exists |
| `uv tree --frozen --offline --no-python-downloads --project <world> [--python …] [--no-dev] --preview-features json-output --format json` | per uv world with an evidenced origin |
| `<world>\.venv\Scripts\python.exe -c "import platform;print(platform.python_version())"` | interpreter conformity, per world with a venv |
| `<world>\.venv\Scripts\python.exe -c <identity probe>` (`runtimes.py`) and `-c <sqlite3 probe>` (`capabilities.py`) | governed runtime / capability, per world with a venv |
| `version_check` of every row: `<world>\.venv\Scripts\python.exe --version` ×3, `%GEPETTO_OS_ROOT%\Gepetto\EC\caddy\runtime\caddy.exe version`, `%GEPETTO_TOOLS_ROOT%\OpenAITunnelclient\tunnel-client.exe --version` | per row |

Not against the observed root, but still inside the envelope as row `version_check`s: `uv/pwsh/git/winget --version`, `%PROGRAMFILES_X86%\cloudflared\cloudflared.exe --version`, the user-profile `python.exe --version`, `npm ls -g --depth=0`, `powershell.exe -NoProfile -Command (Get-AppxPackage …)`. Outside the envelope, with the parent environment: `winget upgrade --include-unknown --disable-interactivity`, `npm view <pkg> --json`, and HTTP to GitHub, PyPI and npm. uv itself may run the `--python` interpreter to query it, under the envelope's environment, with its cache redirected to `<cache-dir>\uv-cache`.

### Runtime Context (`runtime_context` in `latest.json`)
| Block | What it holds | Read from |
|---|---|---|
| `governed_runtimes` | one per uv world: the interpreter that world's environment actually runs, plus key-addressed declaration provenance | the interpreter itself; `.python-version` (whole file), `pyproject.toml` `project.requires-python` and `tool.uv.required-version`, `.venv/pyvenv.cfg` `version` |
| `host_inventory` | manifest interpreter rows restated as bootstrap inventory, each verified against the governed set | the row's existing observation — no second probe |
| `embedded_capabilities` | `runtime-bundled` capabilities, gated on positive repository evidence; SQLite is the registered case | the module inside each governed interpreter (`sqlite3.sqlite_version`); the floor from the consuming code's own comparison |

A capability with no consumer import edge is **not probed at all** and carries `probe_performed: false`. Absence is `none-found`, never `unused`.

### Upstream Scope
| Population | Upstream observed |
|---|---|
| Every direct declaration of every uv world (counted per run in the report; every device-world name is also declared at root, and the Assessment world re-declares the root runtime names and some root `dev` names beside its own) | yes, via PyPI PEP 691 JSON simple API |
| Transitive packages | no — resolved, not independently upgradable |
| Toolchain rows | yes, per row adapter |

### Rust Rows
Nine ordinary rows on the existing mechanism, no second one. Vocabulary added by the approved concept and nothing else: classes `cargo-world`, `cargo-tool`; acquisition kinds `rustup`, `cargo`.

| Row | Class / kind | Installed reading | Declared constraints |
|---|---|---|---|
| `rust-toolchain` | `toolchain` / `rustup`; `manager_ref` null, `external-manager-no-row` (rustup, driven by `tools/Invoke-RustProvision.ps1`) | `rustc --version` at `%USERPROFILE%/.rustup/toolchains/<pin>-x86_64-pc-windows-msvc/bin/rustc.exe`, never the rustup proxy (which resolves a toolchain from the caller's cwd) | `tools/rust/tool-pins.toml` `toolchain.version`; both `rust-toolchain.toml` `toolchain.channel` |
| `cargo-audit`, `cargo-deny`, `cargo-nextest`, `cargo-llvm-cov`, `cargo-expand`, `sccache` | `cargo-tool` / `cargo`; `manager_ref: rust-toolchain` | `%USERPROFILE%/.cargo/bin/<tool>.exe <sub> --version` (`cargo-<x> <x> --version`, the form cargo and the provisioner use; `cargo-llvm-cov` refuses a bare `--version`); `sccache --version` | `tools/rust/tool-pins.toml` `tool.<crate>.version` |
| `cargo-world-observer`, `cargo-world-seed` | `cargo-world` / `cargo`; `manager_ref: rust-toolchain`; scheme `none` | the same toolchain rustc (the reading the world's pin names) | the world's `Cargo.toml` (whole block), `Cargo.lock` `version`, `rust-toolchain.toml` `toolchain.channel` |

`rust-toolchain` is the third manager hub (8 edges). All seven binaries answer with `.cargo\bin` removed from `PATH`, so no probe needs the proxy.

**Renewal.** The toolchain directory names the pinned version, so `tools/rust/tool-pins.toml`, both `rust-toolchain.toml` files and the toolchain directory in the manifest (`rust-toolchain` `install_location` and the three `rustc.exe` paths) move in one change. A path left behind reads the old toolchain, and the pin anchors report `violates`, or the probe reports `binary not found`.

**Upstream.** Sources and client rules, as verified against the live services on 2026-11-21:

| `latest_source` | Adapter | Source | Client rules |
|---|---|---|---|
| `rust-dist:stable` | `RustDistAdapter` | `https://static.rust-lang.org/dist/channel-rust-stable.toml` (the manifest rustup reads for `stable`), `[pkg.rust] version` → `<semver> (<hash> <date>)`, plus `date` | static file, no stated limit; cached |
| `crates-io:<crate>` | `CratesIoAdapter` | version list and every version's `yanked` from the **sparse index** `https://index.crates.io/<path>` (newline JSON; path `1/`, `2/`, `3/<c>/`, then two-and-two); `license` of one version from **`https://crates.io/api/v1/crates/<name>/<version>`** (`{"version": {"license": …}}`; build metadata URL-encoded) | crates.io/data-access: the index needs no rate limit; the API allows "a maximum of 1 request per second" and requires an identifying User-Agent (a request without one gets HTTP 403). The index is used first, as the policy asks; API calls are paced to ≥ 1 s across the run (`CRATES_IO_API_INTERVAL_SEC`). User-Agent `gepetto-dependency-reporter/1 (Epoptis dependency observation)`: identifies the application and carries no personal contact |

- **Latest:** the highest SemVer core among versions that are neither prerelease nor yanked. Prereleases at or above it go to `prereleases_seen`; nothing else is compared. Build metadata never orders (SemVer §10). `1.2.1+spec-1.1.0` < `1.2.2+spec-1.1.0`, and 0.x orders numerically (`0.10.0` > `0.9.152`).
- **Cache** (the run's `ResponseCache`, 24 h minimum TTL, keys versioned like the PyPI ones):
  - `crates-io:index:<name>:v1`: the slim list of `{vers, yanked}`;
  - `crates-io:api:version:<name>:<version>:v1`: `{license}`;
  - `rust-dist:channel:stable:v1`: `{version, date}`.
  A repeat run inside the TTL makes no request.
- **Tool rows: `Observation.crate_facts`** (None on every other row) is `{version, license, yanked, reason}` for the **installed** version. `yanked` comes from the index; `license` comes from the API. `reason` says why a fact is missing: the version is not in the index, or the API failed.
- **License and yanked are value-neutral** (PL ruling). They change no `observation_status`, comparison, coverage entry or refusal. A failed license call leaves the version answer intact.

A `cargo-world` row answers like a uv world: no channel by design, `manager-delegated`. Its direct crates are looked up inside `cargo_state.crates`; the seed's are not.

**Markdown view.** The section "Cargo worlds and Rust rows" follows the uv world section; the drift table keeps its sort order. It has:
- one subsection per Cargo world: package line, then
  - for the Observer, a table of crate, kind, requirement, locked, latest, vs upstream, license, yanked;
  - for the seed, one cache line "N in cache, M not in cache", with the note that the cache holds the Windows graph only and the seed is never compared with upstream;
- a table of the toolchain and tool rows: installed, latest, vs upstream, license, yanked.

License and yanked are printed as stated (`?` when unknown). `latest.json` stays authoritative.

**`cargo_state`** (present only on `cargo-world` rows, `None` elsewhere; `world_state` is not reused):

| Key | Content |
|---|---|
| `applicability` | `not-applicable` when the project directory is absent in the observed root (a release built before it existed); else `applicable` |
| `reason` | why not applicable, or the fault text; `None` when read |
| `fault` | `{file, reason}` from `CargoWorldError` when a file is missing, unreadable or malformed; the row is also a discovery error. Never an empty world |
| `state` | `CargoWorldState.to_dict()` (below); origin = the observed root's own identity from `worlds.classify_origin(root, root)` (`kind`, its `reason` and evidence) |
| `crates` | every read cargo-world row except the seed (`observe.SEED_ROWS`; None there, because the seed is never compared with upstream and makes no request). One entry per direct dependency (`direct_crate_upstream`): `name`, `alias`, `kind`, `target`, `requirement`, `locked`, `locked_all`, `latest`, `comparison`, `distance`, `license`, `yanked`, `prereleases_seen`, `status`, `reason`. `status` is `ok`; `not-applicable` for a path, git or workspace dependency or another registry; or `unknown` with the reason when it is not locked or its lookup failed. A failed lookup is a discovery error for that entry only. `locked` is the crates.io lock entry of that name; a name locked several times is represented by the **highest** version, with all of them in `locked_all` (which entry the direct edge selects needs Cargo's resolver). `comparison` and `distance` come from `compare_upstream` under the manifest's `semver` caps |
| `cache_population` | seed row only (`observe.SEED_ROWS`): for each locked crates.io package, whether `<name>-<version>.crate` exists in `%USERPROFILE%/.cargo/registry/cache/index.crates.io-*`. `status` `observed` with `present`, `absent`, `absent_packages`, `locked_crates_io`, `not_looked_up` (other sources); `unknown` with the reason when no such cache directory exists. File existence only: no hashing, no verdict. Other platforms' packages are locked but not fetched, so they are `absent`; `CARGO_HOME` is not consulted |

### Cargo World Declarations (`cargo_world.py`)
`cargo_world.observe(root, origin)` reads the three declaration files of a Cargo project and returns what they declare. `observe.cargo_state` calls it for every `cargo-world` row.

| Field of `CargoWorldState` | Content |
|---|---|
| `root`, `origin` | the root as passed; `CargoOrigin(kind, evidence)` carried through unchanged (evidence frozen), never classified here |
| `package_name` | `[package] name` of `Cargo.toml` |
| `toolchain_declared`, `toolchain_sha256` | `rust-toolchain.toml` `[toolchain]`: `channel`, `profile` (`None` when absent), `components`, `targets` |
| `manifest_sha256` | sha256 of the `Cargo.toml` bytes that were parsed |
| `lock_sha256`, `lock_version` | sha256 of the `Cargo.lock` bytes; its top-level integer `version` |
| `direct` | one `DirectDependency` per declaration in `[dependencies]`, `[dev-dependencies]`, `[build-dependencies]` (underscore spellings too) and each `[target.<spec>.*]` table: `name` (the `package` when renamed), `alias` (the declared key when renamed, else `None`), `requirement` (verbatim, `None` for path/git/workspace without `version`), `kind` (`normal`/`dev`/`build`), `features`, `default_features` (Cargo's default `true`), `optional`, `target` (the spec, `None` for all targets), `source_kind` (`registry`/`path`/`git`/`workspace`), `source_location`, `git_reference` |
| `locked` | one `LockedPackage(name, version, source, checksum, source_kind)` per `[[package]]`, in lock order. The identity is the whole tuple: one name in several versions or from several sources stays several entries. The root package and path dependencies have `source` and `checksum` `None` and `source_kind` `local`; git entries have a source and no checksum |

`to_dict()` gives the JSON-ready form. Versions and requirements are verbatim strings (`1.2.1+spec-1.1.0` stays so); nothing is parsed as PEP 440 or SemVer.

**Faults.** A missing or unreadable file, bytes that are not UTF-8, invalid TOML, or a wrong shape (no `[package]` name, no `[toolchain]` table, no integer lock `version`, a non-string version, a non-array `features`, a registry dependency without `version`, a lock checksum without source, a duplicate lock identity, …) raises `CargoWorldError(file, reason)`, checked in the order manifest, lock, toolchain. There is no empty or partial state.

**Does not claim.** Lock currency for the manifest, the target-selected graph, feature resolution, what is fetched, built or installed, or whether a declared version is current upstream: all of that needs Cargo's resolver, and this module runs none. It reads three files with `Path.read_bytes` and parses them with `tomllib`; it starts no process, opens nothing for writing and uses no network.

---

## Dependencies

**Requires:** uv (`uv tree --frozen --format json` for the world projection; `uv export --locked` for lock currency) · winget (manager-native enumeration) · PyPI · GitHub Releases API (tunnel-client, cloudflared) · npm registry (git-mcp-server) · `packaging` (PEP 440 comparison)

**Used By:**
- `tools/Invoke-EnvironmentProvision.ps1` (its contract: `tools/Invoke-EnvironmentProvision.FACT_SHEET.md`). It runs one Python block on the lane's Root interpreter (`-I -B`, repo root first on `sys.path`). That block consumes exactly these parts of this package: `probes.child_envelope(cache_dir)`; `worlds.UvWorldObserver(origin_root=<RepoRoot>).observe(world_id, world_root)`; `WorldState.checks` and `.environment`; `WorldCheck.check`, `.verdict`, `.detail`; `worlds.CONFORMS`; and `environment.evidence["projection_duplicates"]`. It refuses a world when any check is not `conforms`, and also when that evidence key is non-empty under a `conforms` verdict. That refusal exists only in the tool. `tests/test_environment_provision_coupling.py` runs the tool's own block against this observer, so renaming any of these parts fails a test instead of silently removing the refusal.
- No other code consumer. `latest.json` is the designated consumer surface for any future UI tab or local-model consumer.

---

## Key Concepts

- **Provenance anchor:** how a `declared_constraints` entry cites where a constraint is declared. Never a line number. One of `anchor: {key: "<dotted.path>"}` (TOML/JSON), `anchor: {text: "<verbatim>"}` (must match exactly one line), `anchor: {whole_file: true}`, or no anchor at all when the fact is the file's existence. `expected_sha.provenance` is an anchor too, located by `artifact_name`.
- **Anchor verdicts:** `verified | unanchored | failed`. `unanchored` is not a failure — it marks a whole-file citation or a source outside this repository, neither of which this check can prove. Only `failed` is red.
- **observation_status:** `ok | source-unavailable | manager-failed | parse-failed`. Any `unknown` comparison MUST carry a non-ok status.
- **comparison_declared / comparison_upstream:** the two comparison axes, reported separately per row.
- **Declaration-capped row:** the latest published version does not satisfy the declared specifier. Distinct from a plain `behind`, where a lock refresh suffices.
- **world_state:** per-uv-world container for the three world checks.
- **upstream_liveness:** `latest_release_date`, `recent_release_dates[]`, `deprecation_signals[]`.
- **unmanaged_reason:** typed reason for `manager_ref: null` — `os-delivered | external-manager-no-row | manual-vendor-drop | unmanaged-finding`.
- **runtime_context:** additive top-level block — `governed_runtimes`, `host_inventory`, `embedded_capabilities`. It changes no other shape: `observations` holds exactly the manifest's rows.
- **Governed runtime:** the uv-world interpreter code in that world executes under. Authoritative, and the only context a bundled capability is read from.
- **`host-bootstrap-inventory`:** category for a manifest interpreter row that is not a governed runtime. Verified, not asserted: the row's probe binary is resolved and compared against every governed interpreter, and a match is reported as a contradiction.
- **`runtime-bundled`:** management class for a capability nobody acquires — it moves only when its runtime moves. No upstream axis by design.
- **Declared floor:** the minimum capability version the consuming code itself enforces, extracted from its comparison against the capability's `*_version_info`. The strictest floor found binds. `contract_conformity` is `conforms | violates | unknown`.
- **Coverage block:** per-run statement of what was NOT observed — `covered_surfaces`, `explicitly_deferred`, `unresolved_discoveries`, `discovery_errors`, `conflicting_sources`.

---

## Watchlist

The manifest's second list. A `dependencies` row records what a thing IS; a
`watchlist` entry records a condition somebody is waiting for that **no
comparison axis can express**. Three entries.

- **Required fields:** `id` (kebab-case, unique), `subject`, `kind`, `condition`, `rationale`, `recorded`. `subject` is either a `dependencies` row id or `null` — a watch about something that is not a row (a transitive package, an alternative we do not use) is legitimate and must say `null` rather than invent a row.
- **`kind` is a closed vocabulary declared in `meta.watchlist_kinds`:** `release-threshold | component-threshold | transitive-retirement | maturity`. An undeclared kind refuses the manifest (check `11-watchlist`). The loader enforces **membership only** — it reads whatever the manifest declares and never names a kind itself — but the manifest is not the vocabulary's only home: `render.py` keeps a parallel label map, `_WATCH_KIND_LABEL`, that turns each value into the prose the rendered table shows. A kind added to the manifest alone therefore loads, validates and renders, with the raw value in the `kind` column, because the label lookup falls back to the value it was handed instead of failing. **Add a kind in both places, in one change.**
- **An entry may not carry a verdict.** Check 11 rejects `status`, `verdict`, `met`, `satisfied`, `triggered`, `action`, `due`, `priority`, `severity` outright. The entry says what is being watched for; whether it happened is not this instrument's judgement to make, and a field for it could not be maintained honestly.
- **Why a watch exists at all:** the upstream axis answers "is the installed version the newest published one". Several real conditions are invisible to that question — a newest release that is still inside an advisory's affected range (`release-threshold`), a version that moves while its embedded component does not (`component-threshold`), a package nobody can retire by decision (`httpx-transitive-retirement`), a pin that can only be strengthened once upstream publishes at all (`ifbench-pypi-release`), or a maturity nobody may threshold yet (`httpxr-maturity`).

---

## Gotchas

- **A mapping key written twice is a parse failure, not a last-wins resolution.** Check `1-yaml-parse` loads the manifest through a strict loader, so a duplicate refuses the whole file. It matters here beyond the general reason: check `2-unique-ids` compares ids across the dependencies *list*, so a key duplicated inside one row would collapse before that check could see the collision. The loader is a deliberate local copy rather than an import — Epoptis observes the rest of the system and has no cross-domain edges at all, and one small duplicated loader is cheaper than the first such edge.
- **A line number into a foreign file is banned, and the loader enforces it.** Check 10 rejects any `source` or `expected_sha.provenance` ending in a position: a wrong line number does not break, it points confidently at unrelated text.
- **A text anchor must match exactly one line.** Two matches is a failure, never a first-match — "the first of several" is the same quiet wrong answer a line number gives. Anchor snippets deliberately exclude the declared value, so the manifest still stores no constraint text.
- **`version_check.bin` is absolute wherever the row's identity depends on which copy answers.** A bare name is resolved through PATH, so the reading follows the launching shell: the same bare `python` row reads the root world's uv interpreter under `lane-exec` and the Winget one under the reporter's own launcher.
- **A green report is not a green system.** It holds for the named surfaces at the named time, minus the coverage block's omissions.
- **The host `python` row is not the runtime.** It can report the same Python version as the governed interpreters and still bundle a different SQLite. Never read a capability version, floor comparison or world verdict off it.
- **A capability floor is only as current as the code it was read from.** It is re-extracted every run, so a renamed constant or a rewritten comparison changes `floor_status` to `version-dependent-usage-without-parsable-floor` rather than silently keeping the old number.
- **The capability registry is code, not manifest.** A runtime-bundled capability has no acquisition kind and no upstream channel, so it does not fit a manifest row without a governed schema extension. Adding one is a `capabilities.py` registry entry plus its evidence proof — never a special case in the mechanism.
- **`uv-world-device-agents` observed on ProArt says nothing about Spark.** `uv.lock` resolves universally; the installed set follows from the projection for platform and interpreter, so a Linux target differs by construction.
- **A device-world lock refresh without a local sync reports `environment: violates`, and that is the honest reading.** The device `.venv` on the build host is not the deployment; a dependency wave that refreshes `Gepetto/EC/device_agents/uv.lock` and verifies it with `uv lock --check` alone leaves that venv behind its own lock, while the target syncs from the bundle during activation. The verdict then comes out `violates` with `missing: []`, `extraneous: []` and one mismatch per moved package — expected count equal to installed count, every version pair `expected` newer than `installed`. Read the mismatch shape before treating a `violates` here as drift: `missing`/`extraneous` non-empty is a different and worse finding. The same cause also shows on the upstream axis — a direct declaration whose installed version is stale reads `behind` even though the lock is current.
- **The tunnel drop is machine-local custody.** `tunnel-client` resolves through `%GEPETTO_TOOLS_ROOT%/OpenAITunnelclient` (production `D:\Gepetto_Prod\tools\OpenAITunnelclient`), outside every repository and release; no clone, materialize or `setup.ps1` restores it. Without `--tools-root` the row is `source-unavailable` by design. It carries no declared constraint: an in-repository anchor would verify while saying nothing about the drop. Its digest provenance is the vendor's release `SHA256SUMS.txt`, which `--verify-anchors` reports `unanchored` (external). The manifest's archive digest and executable witness are recorded facts; only hashing the executable under the tools root shows whether the file there is still the witnessed one. The `cloudflared.exe` inside that archive is not installed and is not the `cloudflared` row.
- **`cloudflared` is a host install, not a drop.** The vendor MSI places it under `%PROGRAMFILES_X86%/cloudflared` and runs it as the Windows service `Cloudflared` for the MCP HTTP route; winget lists it by its installer entry but never acquired it (`manual-vendor-drop`). Unlike caddy and tunnel-client, the vendor publishes a digest of the bare executable, so `vendor_attested_digests` covers the installed file; `expected_sha` names the MSI and does not. The tunnel token and the remotely managed tunnel configuration are never read.
- **In a release only the root and Assessment worlds have an evidenced environment.** The materializer syncs both (steps 4 and 5b). `uv-world-device-agents` under a release, and `uv-world-assessment` under a release without the inventory evidence (above), read `environment: unknown` with their reason, not `violates`.
- **A dev lane needs its `.git`.** A scratch fixture without `.git` or `release.json` is an unknown origin; a synthetic fixture creates an empty `.git` directory for that reason.
- **Bootstrap limit.** Environment observation holds only while the reporter's own runtime prerequisites remain executable. A failed start is a failed observation, never proof of conformity.
- **The reporter cannot observe itself.** Its runtime dependencies live in the observed `uv-world-root`; a defect in them appears as a crash, not as a row.
- **`uv tree --preview-features json-output` is an experimental interface.** A schema change degrades the environment check to `unknown`/`parse-failed`, never to an empty expected set. A uv upgrade is the triggering event.
- **`latest.md` cannot know its own age when read.** Use the absolute `generated_at`; regenerate before acting.
- **Lock currency verdict is the exit code, not the prose.** `uv export --locked --offline` may blame a missing registry rather than the changed requirement.
- **The launcher is not a guard.** It makes the safe path canonical; direct invocation remains possible.
- **A bare `uv run` against this module reconciles the canonical `.venv` before Python starts**, deleting what the lock does not hold — the reason the launcher exists and starts no uv.

---

## Invariants

- Running dependency reporting MUST NOT install, remove, upgrade, synchronize, rewrite locks or otherwise reconcile the state it observes.
- Every uv subprocess MUST use the read-only verb allowlist with mandatory `--frozen`/`--locked` and `--offline`.
- Reports MUST NOT contain `update_required`, `recommended_version` or `should_upgrade`.
- A value read from a declaration source MUST NOT be reported as that row's observed value.
- A missing observation MUST be reported as `unknown` with a reason, never as `conforms`.
- The reporter MUST NOT delete any file.
- The reporter MUST NOT write inside a release root; its outputs go to explicit directories outside it (production `D:\Gepetto_State\epoptis`).
- A world's expected projection MUST be selected by evidenced origin, never by its installed population; an unevidenced or contradictory origin is `unknown`. The declarations axis MUST use the same origin.
- Every child run against an observed environment MUST run inside the child envelope (empty neutral cwd, `PYTHONDONTWRITEBYTECODE=1`, listed variables removed, uv cache under `--cache-dir`).
- Manifest rows MUST NOT be hand-maintained where a machine-readable authoritative source exists.
- Schema and enum extensions are ESCALATE, never executor decisions.

---

## Test/Smoke

```powershell
cd <lane root>
.\.venv\Scripts\python.exe -m pytest Gepetto\Epoptis\dependency_reporting\tests
.\Gepetto\Epoptis\dependency_reporting\Invoke-DependencyReport.ps1 --print-md
```

Every test runs offline on fixtures; none observes the real host's worlds or the network. Non-interference is proven by the uv argv guard (`tests/test_world_state.py`), which refuses every reconciling verb and every flag that can change the observed state, and cannot be bypassed by `run_uv`. `tests/test_cargo_world.py` uses synthetic Cargo worlds for the declaration shapes and faults, and reads the two tracked Cargo projects (`Gepetto/Epoptis/observer`, `tools/rust/seed`) only for facts that survive a re-lock, checking that their files are byte- and mtime-identical afterwards.

Tests marked `tier_b` run only at T3; T1/T2 plans deselect them.
