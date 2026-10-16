# Dependency Reporting - Fact Sheet

**Component:** Gepetto.Epoptis.dependency_reporting
**Fact Sheet Version:** v1.4.0
**Describes Code Version:** BL-168 AP-3 WO-3-C (on `1ab0943a`)
**Last Updated:** 2026-10-16
**Maintainer:** Mirko Kubin
**Status:** Production-Ready

Observation only. This component reports dependency state; it never installs, upgrades, resolves, repairs or recommends.

---

## Interface

### Entrypoints
| Entrypoint | Use |
|---|---|
| `Invoke-DependencyReport.ps1` | Canonical. Resolves `<repo-root>\.venv\Scripts\python.exe` and runs the module directly. No uv in the startup path. |
| `python -m Gepetto.Epoptis.dependency_reporting.report` | Direct module call. Requires the canonical interpreter and `PYTHONPATH=<lane root>`. |

### Quick Example (a dev lane observing itself)
```powershell
cd <lane root>
.\Gepetto\Epoptis\dependency_reporting\Invoke-DependencyReport.ps1
```

### Production Form (BL-168 AP-3)
Observe the release, the machine-local tools and the instance explicitly; write only under the state root:
```powershell
.\Gepetto\Epoptis\dependency_reporting\Invoke-DependencyReport.ps1 `
    --repo-root D:\Gepetto_Prod\current `
    -ToolsRoot D:\Gepetto_Prod\tools -InstanceRoot D:\Gepetto_Prod\instance `
    -ReportsDir D:\Gepetto_State\epoptis\reports -CacheDir D:\Gepetto_State\epoptis\cache
```
Run from a lane root (`cd <lane root>`). The interpreter is always the launcher's own worktree `.venv`; `--repo-root` names only what is observed — Epoptis observes production, it never runs from the release. Any entry point is safe against a sealed release: every child listed under **Subprocesses** runs inside the **Child Envelope** the reporter enforces itself, and no output may lie inside a release (exit 4).

### CLI Flags
| Flag | Default | Effect |
|---|---|---|
| `--manifest` | module `dependency_manifest.yaml` | Manifest path |
| `--repo-root` | derived from module location | Observation target behind `%GEPETTO_OS_ROOT%`; its `release.json` / `.git` selects each world's projection. Never switches the executing interpreter. Drives all fixture-based tests |
| `--tools-root` (`-ToolsRoot`) | none | Machine-local tools root behind `%GEPETTO_TOOLS_ROOT%` (production `D:\Gepetto_Prod\tools`). Unset: rows under it stay unexpanded and `source-unavailable` |
| `--instance-root` (`-InstanceRoot`) | none | Instance root behind `%GEPETTO_INSTANCE_ROOT%` (production `D:\Gepetto_Prod\instance`). Observed by file presence only (`runtime.local.json`, `client_topology.local.json`), never by content |
| `--reports-dir` (`-ReportsDir`) | module `reports/` | Output directory (production `D:\Gepetto_State\epoptis\reports`). Refused inside a release root |
| `--cache-dir` (`-CacheDir`) | module `.upstream_cache/` | Upstream response cache (production `D:\Gepetto_State\epoptis\cache`). Refused inside a release root |
| `--print-md` | off | Also render the markdown view to stdout |
| `--verify-anchors` | off | Prove every provenance anchor still holds, then exit. Writes no report, makes no network call. Non-zero if any anchor failed. |

### Exit Codes
| Code | Meaning |
|---|---|
| 2 | Manifest rejected; nothing written |
| 3 | Observation invariant broken; nothing written |
| 4 | A reports or cache directory — given or defaulted — lies at or below a directory carrying `release.json`; refused before anything runs or is written |
| 64 | (launcher) Canonical `.venv` absent |
| 65 | (launcher) Interpreter absent |
| 66 | (launcher) Module not importable |

Version drift is NOT an exit condition. The launcher starts, the reporter records the drift.

---

## State

**Manifest:** `dependency_manifest.yaml` — 11 observation rows. It identifies observation subjects and stores facts only where no machine-readable authoritative source exists. Declared values (including `runtime.json` keys) are resolved live through durable anchors; the reporter observes them and never becomes their runtime authority.

**Output:** both replaced atomically per run (temp file, then rename). `reports/` is gitignored. Production writes to `D:\Gepetto_State\epoptis\reports`, passed explicitly; no output directory may lie inside a release (exit 4), so a reporter executing from a release must be given both directories.
| File | Role |
|---|---|
| `reports/latest.json` | Primary artifact, machine-readable, complete |
| `reports/latest.md` | Rendered view. Lossy and self-declared as such. Carries absolute `generated_at`. |

**Cache:** `.upstream_cache/` — one file per upstream response, ≥24 h, gitignored. Doubles as the offline path. Production: `D:\Gepetto_State\epoptis\cache`, passed explicitly. Also holds the child envelope's `child-cwd\` (kept empty) and `uv-cache\`.

**Run block (additive, BL-168 AP-3):** `run.observed_roots` names the path and source (`--repo-root` / `module location` / `--tools-root` / `--instance-root` / `not given`) and existence behind each of the three Gepetto tokens, plus the instance files' presence; `run.world_origins` maps each uv world to its evidenced origin.

### Configuration and Host Boundary

Dependency Reporting has observation inputs, not Gepetto runtime authority:

| Input | Classification | Behavior |
|---|---|---|
| `--manifest`, `--repo-root`, `--tools-root`, `--instance-root`, `--reports-dir`, `--cache-dir` | host/invocation boundary | Selects observation catalog, subject roots and output locations for this run. No environment variable supplies the tools or instance root (P7: Epoptis imports neither persistence nor config) |
| `release.json` / `.git` at the observed root | observed origin evidence | Selects each world's expected projection; read, never written |
| `GITHUB_TOKEN` | host/process boundary | Optional GitHub API authentication; empty/whitespace is unset and token values are never reported |
| `WINGET_DISABLE_INTERACTIVITY` | host integration | Temporarily forced for the Winget subprocess and restored exactly afterward |
| `GEPETTO_PM_HOME`, `USERPROFILE`, `ProgramFiles`, `SystemRoot` | host-root boundary | Resolves declared portable location tokens; explicit arguments win where provided |
| `runtime.json`, TOML and other cited declarations | derived/observed | Values are read live by key/text/whole-file anchors; the reporter neither supplies nor defaults them |

The Caddy observation row locates the installed artifact and independently
anchors `paths.caddy_bin` in `runtime.json` as the location contract. This is a
conformance observation, not a second source used by Bootstrap or Caddy.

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

### Environment Origin (BL-168 AP-3, `world_state.environment_origin`)
The environment check's expected set follows how the environment was MADE, as evidenced at the observed root — never what is installed. Lock currency and interpreter conformity do not depend on it.

| Evidence at the observed root | Origin | Projection |
|---|---|---|
| `.git` (dir or worktree file) at or above, no `release.json` | `dev-checkout` | default groups (`dev` included) |
| `release.json` structurally manifest v1, no `.git`, `lock_digest` = sha256 of the observed `uv.lock`, root world | `materialized-release` | `--no-dev` — the sync contract of `tools/release/materialize.ps1` step 4 since manifest v1 (`5276ab79`), pinned by `test_world_state.py::TestReleaseSyncContractPin` |
| both markers; `release.json` not v1 or unreadable; `lock_digest` naming another lock; a non-root world under a release; no marker at all | `unknown` | none taken: environment `unknown` / `source-unavailable` with the reason |

The manifest-v1 reading is a deliberate local copy of the closed key set (P7); `persistence.state_root` remains the only authority on what a release is. **`materialized-release` is release projection evidence, not a fully validated release identity** (PL wording ruling, BL-168 WO-3-A): it selects which dependency projection to expect from a structural manifest read and a `lock_digest` match; it does not verify `tree_digest`/`venv_digest`, the seal or that `current` points at the root (that is `persistence release-identity` / `is_production_root()`), and Epoptis is no second manifest authority.

**The declarations axis uses the same origin (WO-3-C).** `observe_row` hands each world's origin — the observer's, or the same `classify_origin` when no observer classified one — to `observe_declarations`. A declaration in a group the origin's projection flags exclude (`--no-dev` → `dev`) carries `expected_installed: false`: it is not asked upstream, not reported missing and not a discovery error; the markdown lists it as "not installed by this environment's origin". A dev checkout is unchanged; under `unknown` nothing is excluded and a missing declaration names the origin reason. Every declaration carries `environment_origin`. The installed population never sets the expectation.

### Child Envelope (WO-3-C, `run.child_envelope`)
Every child the reporter starts against an observed environment — the uv calls, the world interpreter's `-c` probes (version, runtime identity, sqlite3), and every row `version_check` — runs inside one envelope, enforced in `probes.run_argv` and bound by `generate_report` to the run's `--cache-dir`. It therefore holds for any entry point: the launcher, `python -m`, or a library call (which falls back to `%TEMP%\epoptis-child-envelope`).

| Property | Value |
|---|---|
| cwd | `<cache-dir>\child-cwd`, created empty; a non-empty one **refuses** the spawn (never cleaned — the reporter does not delete) |
| set | `PYTHONDONTWRITEBYTECODE=1`, `UV_CACHE_DIR=<cache-dir>\uv-cache` |
| removed (never emptied) | `PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `VIRTUAL_ENV`, every `UV_PROJECT*` |

Host-side calls (the winget and npm enumerations in `adapters.py`) keep the parent environment. The launcher applies the same removal to the reporter process and restores the caller's variables on exit; its `Push-Location` serves only the `-m` import and is never a child's cwd.

### Subprocesses Against an Observed Root
Everything else the reporter does there is a file read (`rglob` consumer and capability scans, anchors, dist-info `METADATA`, `release.json`, `pyvenv.cfg`).

| Subprocess | When |
|---|---|
| `uv export --locked --offline --no-python-downloads --project <world> [--python <world .venv python>] --format requirements.txt --no-hashes --no-header --no-annotate --no-emit-project` | per uv world whose root exists |
| `uv tree --frozen --offline --no-python-downloads --project <world> [--python …] [--no-dev] --preview-features json-output --format json` | per uv world with an evidenced origin |
| `<world>\.venv\Scripts\python.exe -c "import platform;print(platform.python_version())"` | interpreter conformity, per world with a venv |
| `<world>\.venv\Scripts\python.exe -c <identity probe>` (`runtimes.py`) and `-c <sqlite3 probe>` (`capabilities.py`) | governed runtime / capability, per world with a venv |
| `version_check` of every row: `<world>\.venv\Scripts\python.exe --version` ×3, `%GEPETTO_OS_ROOT%\Gepetto\EC\caddy\runtime\caddy.exe version`, `%GEPETTO_TOOLS_ROOT%\OpenAITunnelclient\tunnel-client.exe --version` | per row |

Host-side (not against the observed root): `uv/pwsh/git/winget --version`, the user-profile `python.exe --version`, `npm ls -g --depth=0`, `npm view <pkg> --json`, `winget upgrade --include-unknown --disable-interactivity`, `powershell.exe -NoProfile -Command (Get-AppxPackage …)`; HTTP to GitHub, PyPI and npm. uv itself may run the `--python` interpreter to query it, under the envelope's environment, writing only `<cache-dir>\uv-cache`. Every row above runs inside the child envelope. WO-3-B observed the live release (`D:\Gepetto_Prod\current`) this way: release and `tools` unchanged, origin `materialized-release`, environment 72/72.

### Runtime Context (BL-133 AP-1, `runtime_context` in `latest.json`)
| Block | What it holds | Read from |
|---|---|---|
| `governed_runtimes` | one per uv world: the interpreter that world's environment actually runs, plus key-addressed declaration provenance | the interpreter itself; `.python-version` (whole file), `pyproject.toml` `project.requires-python` and `tool.uv.required-version`, `.venv/pyvenv.cfg` `version` |
| `host_inventory` | manifest interpreter rows restated as bootstrap inventory, each verified against the governed set | the row's existing observation — no second probe |
| `embedded_capabilities` | `runtime-bundled` capabilities, gated on positive repository evidence; SQLite is the first registered case | the module inside each governed interpreter (`sqlite3.sqlite_version`); the floor from the consuming code's own comparison |

A capability with no consumer import edge is **not probed at all** and carries `probe_performed: false`. Absence is `none-found`, never `unused`.

### Upstream Scope
| Population | Upstream observed |
|---|---|
| Every direct declaration of every uv world (45 today: 20 root + 7 device-agent + 18 assessment, 27 distinct package names — every device name is also declared at root, and the assessment world re-declares the 8 root runtime names plus 3 of the root `dev` names beside its own 7) | yes, via PyPI PEP 691 JSON simple API |
| Transitive packages | no — resolved, not independently upgradable |
| Toolchain rows | yes, per row adapter |

---

## Dependencies

**Requires:** uv (`uv tree --frozen --format json` for the world projection; `uv export --locked` for lock currency) · winget (manager-native enumeration) · PyPI · GitHub Releases API (tunnel-client) · npm registry (git-mcp-server) · `packaging` (PEP 440 comparison)

**Used By:** none today. `latest.json` is the designated consumer surface for any future UI tab or local-model consumer.

---

## Key Concepts

- **Provenance anchor (BL-133 AP-2, OD3):** how a `declared_constraints` entry cites where a constraint is declared. Never a line number. One of `anchor: {key: "<dotted.path>"}` (TOML/JSON), `anchor: {text: "<verbatim>"}` (must match exactly one line), `anchor: {whole_file: true}`, or no anchor at all when the fact is the file's existence. `expected_sha.provenance` is an anchor too, located by `artifact_name`.
- **Anchor verdicts:** `verified | unanchored | failed`. `unanchored` is not a failure — it marks a whole-file citation or a source outside this repository, neither of which this check can prove. Only `failed` is red.
- **observation_status:** `ok | source-unavailable | manager-failed | parse-failed`. Any `unknown` comparison MUST carry a non-ok status.
- **comparison_declared / comparison_upstream:** the two comparison axes, reported separately per row.
- **Declaration-capped row:** the latest published version does not satisfy the declared specifier. Distinct from a plain `behind`, where a lock refresh suffices.
- **world_state:** per-uv-world container for the three world checks.
- **upstream_liveness:** `latest_release_date`, `recent_release_dates[]`, `deprecation_signals[]`.
- **unmanaged_reason:** typed reason for `manager_ref: null` — `os-delivered | external-manager-no-row | manual-vendor-drop | unmanaged-finding`.
- **runtime_context:** additive top-level block — `governed_runtimes`, `host_inventory`, `embedded_capabilities`. Nothing above it changed shape; `observations` still holds exactly the manifest's rows.
- **Governed runtime:** the uv-world interpreter code in that world executes under. Authoritative per BL-132 AP-4, and the only context a bundled capability is read from.
- **`host-bootstrap-inventory`:** category for a manifest interpreter row that is not a governed runtime. Verified, not asserted: the row's probe binary is resolved and compared against every governed interpreter, and a match is reported as a contradiction.
- **`runtime-bundled`:** management class for a capability nobody acquires — it moves only when its runtime moves. No upstream axis by design.
- **Declared floor:** the minimum capability version the consuming code itself enforces, extracted from its comparison against the capability's `*_version_info`. The strictest floor found binds. `contract_conformity` is `conforms | violates | unknown`.
- **Coverage block:** per-run statement of what was NOT observed — `covered_surfaces`, `explicitly_deferred`, `unresolved_discoveries`, `discovery_errors`, `conflicting_sources`.

---

## Watchlist

The manifest's second list. A `dependencies` row records what a thing IS; a
`watchlist` entry records a condition somebody is waiting for that **no
comparison axis can express**. Six entries today.

- **Required fields:** `id` (kebab-case, unique), `subject`, `kind`, `condition`, `rationale`, `recorded`. `subject` is either a `dependencies` row id or `null` — a watch about something that is not a row (a transitive package, an alternative we do not use) is legitimate and must say `null` rather than invent a row.
- **`kind` is a closed vocabulary declared in `meta.watchlist_kinds`:** `release-threshold | component-threshold | transitive-retirement | maturity`. An undeclared kind refuses the manifest (check `11-watchlist`). The loader enforces **membership only** — it reads whatever the manifest declares and never names a kind itself — but the manifest is not the vocabulary's only home: `render.py` keeps a parallel label map, `_WATCH_KIND_LABEL`, that turns each value into the prose the rendered table shows. A kind added to the manifest alone therefore loads, validates and renders, with the raw value in the `kind` column, because the label lookup falls back to the value it was handed instead of failing. **Add a kind in both places, in one change.**
- **An entry may not carry a verdict.** Check 11 rejects `status`, `verdict`, `met`, `satisfied`, `triggered`, `action`, `due`, `priority`, `severity` outright. The entry says what is being watched for; whether it happened is not this instrument's judgement to make, and a field for it could not be maintained honestly.
- **Why a watch exists at all:** the upstream axis answers "is the installed version the newest published one". Several real conditions are invisible to that question — a newest release that is still inside an advisory's affected range (`caddy-2-11-5`, `nltk-pathsec-fix-release`), a version that moves while its embedded component does not (`tunnel-client-x-net-0-55-0`), a package nobody can retire by decision (`httpx-transitive-retirement`), a pin that can only be strengthened once upstream publishes at all (`ifbench-pypi-release`), or a maturity nobody may threshold yet (`httpxr-maturity`).

---

## Gotchas

- **A mapping key written twice is a parse failure, not a last-wins resolution.** Check `1-yaml-parse` loads the manifest through a strict loader, so a duplicate refuses the whole file. It matters here beyond the general reason: check `2-unique-ids` compares ids across the dependencies *list*, so a key duplicated inside one row would collapse before that check could see the collision. The loader is a deliberate local copy rather than an import — Epoptis observes the rest of the system and has no cross-domain edges at all, and one small duplicated loader is cheaper than the first such edge.
- **A line number into a foreign file is banned, and the loader enforces it.** Check 10 rejects any `source` or `expected_sha.provenance` ending in a position. The form was false in five of twenty-one entries when BL-132 audited it: a wrong line number does not break, it points confidently at unrelated text.
- **A text anchor must match exactly one line.** Two matches is a failure, never a first-match — "the first of several" is the same quiet wrong answer the line numbers gave. Anchor snippets deliberately exclude the declared value, so the manifest still stores no constraint text.
- **`version_check.bin` is absolute wherever the row's identity depends on which copy answers.** A bare name is resolved through PATH, so the reading follows the launching shell: that is how the `python` row reported the root world's uv interpreter under `lane-exec` and the Winget one under the reporter's own launcher (BL-133 AP-1 F1, repaired in AP-2).
- **A green report is not a green system.** It holds for the named surfaces at the named time, minus the coverage block's omissions.
- **The host `python` row is not the runtime.** It can report the same Python version as the governed interpreters and still bundle a different SQLite; on this host it does. Never read a capability version, floor comparison or world verdict off it.
- **A capability floor is only as current as the code it was read from.** It is re-extracted every run, so a renamed constant or a rewritten comparison changes `floor_status` to `version-dependent-usage-without-parsable-floor` rather than silently keeping the old number.
- **The capability registry is code, not manifest.** A runtime-bundled capability has no acquisition kind and no upstream channel, so it does not fit a manifest row without a governed schema extension. Adding one is a `capabilities.py` registry entry plus its evidence proof — never a special case in the mechanism.
- **`uv-world-device-agents` observed on ProArt says nothing about Spark.** `uv.lock` resolves universally; the installed set follows from the projection for platform and interpreter, so a Linux target differs by construction.
- **A device-world lock refresh without a local sync reports `environment: violates`, and that is the honest reading.** The device `.venv` on the build host is not the deployment; a dependency wave that refreshes `Gepetto/EC/device_agents/uv.lock` and verifies it with `uv lock --check` alone leaves that venv behind its own lock. The verdict then comes out `violates` with `missing: []`, `extraneous: []` and one mismatch per moved package — expected count equal to installed count, every version pair `expected` newer than `installed`. BL-161 AP-2 produced exactly that state on purpose (14 mismatches) and Spark was healthy throughout, because the target syncs from the bundle during activation. Read the mismatch shape before treating a `violates` here as drift: `missing`/`extraneous` non-empty is a different and worse finding. The same cause also shows on the upstream axis — a direct declaration whose installed version is stale reads `behind` even though the lock is current (AP-2: `uvicorn`, `httpx2`).
- **The tunnel drop is machine-local custody (BL-168 AP-3).** `tunnel-client` resolves through `%GEPETTO_TOOLS_ROOT%/OpenAITunnelclient` (production `D:\Gepetto_Prod\tools\OpenAITunnelclient`), outside every repository and release; no clone, materialize or `setup.ps1` restores it. Without `--tools-root` the row is `source-unavailable` by design. It carries no declared constraint: the former `.gitignore` anchor named the empty in-repository path and verified while saying nothing about the drop. Its digest provenance is the vendor's release `SHA256SUMS.txt`, which `--verify-anchors` reports `unanchored` (external). The archive digest and the 2026-09-14 executable witness are kept unchanged; only hashing the executable under the tools root shows whether the moved file is still the witnessed one.
- **In a release only the root world has an evidenced environment.** The materializer syncs the root world; `uv-world-device-agents` and `uv-world-assessment` under a release read `environment: unknown` with that reason, not `violates`.
- **A dev lane needs its `.git`.** A scratch fixture without `.git` or `release.json` is an unknown origin; the live drift fixture creates an empty `.git` directory for that reason.
- **Bootstrap limit.** Environment observation holds only while the reporter's own runtime prerequisites remain executable. A failed start is a failed observation, never proof of conformity.
- **The reporter cannot observe itself.** Its runtime dependencies live in the observed `uv-world-root`; a defect in them appears as a crash, not as a row.
- **`uv tree --preview-features json-output` is an experimental interface.** A schema change degrades the environment check to `unknown`/`parse-failed`, never to an empty expected set. A uv upgrade is the triggering event.
- **`latest.md` cannot know its own age when read.** Use the absolute `generated_at`; regenerate before acting.
- **Lock currency verdict is the exit code, not the prose.** `uv export --locked --offline` may blame a missing registry rather than the changed requirement.
- **The launcher is not a guard.** It makes the safe path canonical; direct invocation remains possible.
- **A bare `uv run` against this module reproduces incident E-1.** It auto-syncs before Python starts and rebuilds the canonical `.venv`.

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
cd D:\Gepetto_Os
.\.venv\Scripts\python.exe -m pytest Gepetto\Epoptis\dependency_reporting\tests
.\Gepetto\Epoptis\dependency_reporting\Invoke-DependencyReport.ps1 --print-md
```

Non-interference is proven by a fixture whose pin and environment interpreter deliberately differ: a full observation run leaves all 14 fingerprinted surfaces byte-identical.
