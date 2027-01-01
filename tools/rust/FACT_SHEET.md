# Invoke-RustProvision.ps1 — governed Rust toolchain and tool provisioner

## Purpose and boundary

Verifies, and on PL authorization provisions, the host's Rust toolchain and cargo tools against
one pin file. The installs land in the user's rustup and Cargo homes (`RUSTUP_HOME`, `CARGO_HOME`;
default `%USERPROFILE%\.rustup` and `%USERPROFILE%\.cargo`), never in a repository. The tool
changes no default toolchain, no `setup.ps1`, no Python world and no Cargo configuration, and
contains no Rust project files.

## Pin owner

`tools/rust/tool-pins.toml` is the single owner of every Rust pin; nothing else pins these.

| Table | Keys |
|---|---|
| root | `schema = 1` |
| `[toolchain]` | `version` (exact, e.g. `1.100.0`), `target` (`x86_64-pc-windows-msvc`, also the host triple), `profile` (`minimal`), `components` (`rustfmt`, `clippy`, `llvm-tools`) |
| `[tool.<crate>]` | `version` (exact crates.io version), `default_features` (`false` → `--no-default-features`), `features` (→ `--features a,b`), `bins` (binaries without `.exe` the install must place in `CARGO_HOME\bin`), `checksum` (SHA-256 of the published `.crate`, from `https://crates.io/api/v1/crates/<crate>/<version>`) |

Pinned tools: `cargo-audit`, `cargo-deny`, `cargo-nextest`, `cargo-llvm-cov`, `cargo-expand`,
`sccache` (built without default features: the local disk cache is its only storage backend).
`cargo-nextest` is built without default features plus `default-no-update`, so it has no
`self-update`: a self-updated binary would bypass the pin and its checksum.

The file is a closed TOML subset: `[table]` headers and one-line `key = value` pairs (string,
`true`/`false`, integer, array of strings). Any other line, a missing or extra key, a repeated
key or table, an unknown table or a malformed version or checksum refuses the invocation.
A pin change is an edit of this file only; the next Verify reports every item that no longer
matches.

## Entry point

```powershell
pwsh -NoProfile -File tools\Invoke-RustProvision.ps1 -RepoRoot <abs repo root> `
    -Action Verify|Provision [-Plan] [-PlAuthorized]
```

| Parameter | Contract |
|---|---|
| `-RepoRoot` | Required, absolute. Its `tools\rust\tool-pins.toml` is read; nothing is written into it. |
| `-Action` | Required. `Verify` or `Provision`. |
| `-Plan` | Only with `-Action Provision`. Prints the commands and downloads Provision would run against the current state and runs none. |
| `-PlAuthorized` | Only with `-Action Provision` and without `-Plan`: the explicit PL authorization to install. |

Output: `PINS=<file> SHA256=<hex>`, `HOMES=...`, one `ITEM=` line per item
(`RESULT=PASS|BLOCKED PATH= FOUND= EXPECTED= OWNER= REASON=`), Plan's `PLAN=<n>` lines or
Provision's `CHECK=`/`STEP=`/`CRATE=`/`PROBLEM=` lines, then `RESULT=PASS|BLOCKED|PLAN` and
`EXIT_CODE=<n>`. Exit 0: every item passes (Plan: a plan was made); 2: an item is BLOCKED or the
invocation is refused; 1: PowerShell could not bind the parameters.

## Verify (read-only everywhere)

Items in order; each is judged on its own:

| Item | PASS when |
|---|---|
| `rustup` | `CARGO_HOME\bin\rustup.exe` exists and `rustup --version` answers. |
| `toolchain:<version>-<target>` | `RUSTUP_HOME\toolchains\<version>-<target>` is a real directory (no reparse point) with rustup's `lib\rustlib\multirust-config.toml`, and its own `bin\rustc.exe --version` reports the pinned version. |
| `target:<target>` | `rust-std-<target>` is listed in `lib\rustlib\components` and its `lib` directory exists. |
| `component:<name>` | listed in `lib\rustlib\components` under its name or the rename the toolchain's channel manifest gives (`clippy-preview`, `rustfmt-preview`, `llvm-tools-preview`), and its files exist: `rustfmt.exe`/`cargo-fmt.exe`, `cargo-clippy.exe`/`clippy-driver.exe`, `lib\rustlib\<target>\bin\llvm-profdata.exe`/`llvm-cov.exe`. FOUND is the component's manifest version. |
| `tool:<crate>` | exactly one entry in Cargo's install record `CARGO_HOME\.crates2.json`, from crates.io, with the pinned version, features and binaries, built by `rustc <pinned version>`; every binary exists and its `--version` (a `cargo-<x>` binary as `cargo-<x> <x> --version`) names the pinned version. |
| `msvc:cl`, `msvc:link` | vswhere finds an instance with `Microsoft.VisualStudio.Component.VC.Tools.x86.x64`, and `cl.exe`/`link.exe` exist under its default toolset's `bin\Hostx64\x64`. FOUND is the file version (read, not executed). |
| `sdk:windows` | `KitsRoot10` (HKLM `Windows Kits\Installed Roots`) has a `Lib\10.*` version with `um\x64\kernel32.lib` and `ucrt\x64\ucrt.lib`; the highest such version is reported. |

What Verify runs: `rustup --version`, the toolchain's `rustc.exe --version` addressed inside its
directory, each recorded tool's `--version`, and `vswhere`. Every child runs in the system
directory (no toolchain override file), with `RUSTUP_AUTO_INSTALL=0`, explicit `CARGO_HOME` and
`RUSTUP_HOME`, and with `RUSTUP_TOOLCHAIN`, `CARGO_INSTALL_ROOT`, `RUSTC`, `RUSTC_WRAPPER`,
`CARGO_BUILD_RUSTC`, `CARGO_BUILD_RUSTC_WRAPPER`, `CARGO_BUILD_TARGET` absent, not empty: Cargo
reads an empty `CARGO_BUILD_TARGET` as `build.target = ""` and fails with `target was empty`.
The names are set process-locally, checked before the child starts (a mismatch refuses the
child), and restored afterwards, a previously absent name as absent. Verify never runs `cargo install --list`, which writes `.crates.toml` and
`.crates2.json` even when nothing is installed; it reads `.crates2.json` as a file. Missing
prerequisites (rustup, MSVC x64 toolset, Windows SDK) are named, never installed.

## Provision

Refused without `-PlAuthorized`. Then:

1. Observe as Verify does. Refuse if an item cannot be fixed by an install: a missing
   prerequisite, a toolchain that is linked, not rustup's or reports another version, a component
   listed without its files, a tool binary without an install record, a tool installed from
   another source or several times, a binary that answers another version than its record. Refuse
   if `CARGO_HOME\config.toml` (or `config`) replaces a source or sets the install root.
2. Toolchain, when missing: `rustup toolchain install <version>-<target> --profile <profile>
   --component <components> --target <target> --no-self-update`. When present:
   `rustup target add` / `rustup component add ... --toolchain <version>-<target>` for what is
   missing. The default toolchain is not changed.
3. Each missing or differing tool, in pin order, runs three source checks before the build. Each
   writes `CHECK=<check> CRATE=<crate>@<version> EXPECTED=<value> FOUND=<value> RESULT=PASS|REFUSED`;
   the first `REFUSED` stops Provision before `cargo` starts, so nothing is built:

   | Check | Expected → found |
   |---|---|
   | `index-cksum` | pin → `cksum` of the version's line in `https://index.crates.io/...` (refused also when the version is absent or yanked) |
   | `crate-sha256` | pin → SHA-256 of the `.crate` downloaded from `https://static.crates.io/crates/...` into a temporary directory |
   | `cargo-lock` | the packaged `<crate>-<version>/Cargo.lock` → its SHA-256, or `absent` |

   Then `cargo +<version>-<target> install <crate>@<version>` with the pinned features. Since
   Cargo 1.100 `cargo install` builds with the packaged `Cargo.lock` by default; `--locked` is
   not passed. After the install two checks write `CHECK=` lines with `RESULT=PASS|BLOCKED`:
   `cached-crate` (the `.crate` under `registry\cache\index.crates.io-*` has the pinned SHA-256)
   and `unpacked-lock` (the `Cargo.lock` under `registry\src\index.crates.io-*` is the packaged
   one). When both pass, Provision prints
   `CRATE=<crate>@<version> CHECKSUM=sha256:<pin> CARGO_LOCK=sha256:<packaged lock>`.
4. Stop at the first failing or refused step (no retry, rollback, fallback version or update
   beyond the pins), then run the full Verify. Network requests are paced one per second with a
   fixed User-Agent.

## Verification limits

- A tool's provenance is Cargo's install record plus the binary's own `--version`; binary bytes
  are not hashed against a published digest (crates.io publishes none for built binaries).
- The checksum guards the source package; the build itself uses the host's MSVC toolset and
  the pinned toolchain, so binaries are not reproducible across hosts.
- Verify checks MSVC and SDK presence, not their versions; no MSVC or SDK version is pinned.
- `rustup --version` resolves the active toolchain to print it; with `RUSTUP_AUTO_INSTALL=0` it
  installs nothing.
- Provision's download, checksum, install and post-install checks run only under
  `-PlAuthorized`; the `-Plan` output names them without executing them.
- The checks cover the tool's own `.crate`. Dependencies are pinned by its packaged `Cargo.lock`
  and verified by Cargo against the index; a yanked dependency in that lock is a Cargo
  warning in the streamed output, not a refusal.

## Operator commands

```powershell
pwsh -NoProfile -File <LaneRoot>\tools\Invoke-RustProvision.ps1 -RepoRoot <LaneRoot> -Action Verify
pwsh -NoProfile -File <LaneRoot>\tools\Invoke-RustProvision.ps1 -RepoRoot <LaneRoot> -Action Provision -Plan
pwsh -NoProfile -File <LaneRoot>\tools\Invoke-RustProvision.ps1 -RepoRoot <LaneRoot> -Action Provision -PlAuthorized
```

## Strategic seed (`tools/rust/seed`)

A separate Cargo project, not part of the provisioner. It is an independent cache reserve: it locks the 27
direct crates of the concept's frozen baseline (`toml` and `notify` raised by PL ruling) and keeps
their Windows-graph sources in the shared Cargo registry cache. It is **never built** (no
`cargo build`, `check`, `test`, `clippy` or `doc`) and proves nothing about the Epoptis Observer,
which owns its own crate versions, lock and proofs (`os_organism/Epoptis/observer/FACT_SHEET.md` *How versions are owned*).

| File | Role |
|---|---|
| `Cargo.toml` | Package `os-rust-seed` 0.0.0, edition 2024, `rust-version = "1.100"`, `publish = false`; exactly the 27 direct crates. Features: each crate's defaults; the 14 crates shared with the Observer additionally carry the Observer's declared features; `rusqlite` additionally `bundled`. No `full`. |
| `Cargo.lock` | The seed's own complete lock (lockfile version 4), all platforms. Not shared with the Observer or any other project. |
| `rust-toolchain.toml` | Byte-identical to the Observer's: toolchain 1.100.0, equal to `tool-pins.toml` `[toolchain]`. |
| `src/lib.rs` | One doc comment stating the purpose; no code. |

What is and is not proven:

- The lock is complete for **all platforms**: every package of every target is resolved and
  checksummed in `Cargo.lock`.
- Only the **`x86_64-pc-windows-msvc` graph** is fetched and cache-proven: each of its packages has
  its `.crate` in `CARGO_HOME\registry\cache\index.crates.io-*`, with the SHA-256 the lock records.
- **No other target** is fetched or qualified. Lock entries for other platforms are locked but
  not fetched, so an unfiltered `cargo metadata --offline --frozen` refuses even with the real
  Cargo home.
- **Nothing is build-qualified**: native build needs (C compiler for `aws-lc-sys`, `ring`,
  `libsqlite3-sys` with `bundled`, `blake3`) are reviewed from the sources, never exercised.

Refresh: a new version or crate is a Dependency Renewal delta with its own PL
fetch authorization, never an ad-hoc `cargo update`. It edits `Cargo.toml`, resolves the lock
once, sets any newer pick back with `cargo update -p <crate> --precise <version>`, then fetches
and re-proves the cache:

```powershell
$env:RUSTUP_AUTO_INSTALL = '0'
cargo generate-lockfile
cargo fetch --locked --target x86_64-pc-windows-msvc
cargo metadata --format-version 1 --filter-platform x86_64-pc-windows-msvc --frozen --offline
```

Run from `tools/rust/seed` with `RUSTC_WRAPPER` unset and no other cargo process running. A
counter-proof with `CARGO_HOME` pointing to an empty directory must refuse without downloading.

**Moving an existing crate.** Update one crate per `cargo update -p <crate> --precise <version>`,
and change a `Cargo.toml` requirement only where the old one excludes the new version (notify's
`^8.2.2`). A requirement that still admits the new version (toml's `^1.2.1`) is raised only
after the lock is updated. Trap: changing several requirements and then running one update
re-resolved the duplicate `windows-sys` 0.52/0.61 edges of six crates (errno, quinn-udp,
rustix, rustls-platform-verifier, tempfile, winapi-util) onto 0.52.0 with no version change,
so diff the lock's dependency edges, not only its versions.

## Native proof inputs (`tools/rust/Compare-NativeProofInputs.ps1`)

Answers one question per Cargo project: are the inputs of its passed native proof the same at
another candidate? It reports equivalence only. It never runs Cargo, never judges whether the proof
passed, reads Git without taking a lock and writes nothing but the record file.

| Result | Exit | Meaning |
|---|---|---|
| `UNCHANGED` | 0 | Every input path and every recorded identity is the same. |
| `CHANGED` | 3 | At least one differs; each is printed as `PATH=` or `IDENTITY=`. |
| `UNKNOWN` | 2 | The comparison is incomplete or cannot be trusted; `REASON=` says why. |

Record prints `RESULT=RECORDED` (exit 0) or `RESULT=REFUSED` (exit 2, no file). Exit 1: PowerShell
could not bind the parameters.

**Record**, right after the proof, in the shell it ran in. `-Procedure` is the qualification script;
its digest stands for the settings it makes itself. The file must be new and outside the repository.

```powershell
pwsh -NoProfile -File <LaneRoot>\tools\rust\Compare-NativeProofInputs.ps1 -Action Record -Project observer -Commit <proven commit> -Procedure <proof script> -RecordFile <file>
```

**Compare** with a clean commit that is checked out in the helper's own lane, or with the staged
index (a merge before its commit). `-Staged` reads the index, never `HEAD`.

```powershell
pwsh -NoProfile -File <LaneRoot>\tools\rust\Compare-NativeProofInputs.ps1 -Action Compare -Project observer -RecordFile <file> -Candidate <commit>
pwsh -NoProfile -File <LaneRoot>\tools\rust\Compare-NativeProofInputs.ps1 -Action Compare -Project observer -RecordFile <file> -Staged
```

**What is compared.** The input table at the top of the script owns the paths: the whole project
tree, the files its tests and build read outside it, the pins, the provisioner, this helper, and the
configuration Cargo, rustup, rustfmt, clippy and Git look up in the directories above. A change that
gives a project a new input adds it there and raises `TABLE_VERSION`. Outside the tree the record
holds digests or versions of the toolchain, the cargo tools, MSVC linker and SDK, the lane's Python
(launcher, `pyvenv.cfg`, base) and its `ty.exe`, `pwsh` (the one on `PATH`; the pinned adapter host is
bound by its pin file, a path of the table), `git`, `cmd`, `taskkill`, user configuration, the
procedure, and names plus value digests of the environment that steers a build.

Only ambient environment is bound: `CARGO_NET_OFFLINE` and `CARGO_HTTP_PROXY`, which the documented
qualification procedure sets for its whole run, are left out, because the procedure's digest stands
for them. A setting of a single step (`CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_RUSTFLAGS`) stays bound.

`rust-adapter` and `javascript-adapter` are declared but have not landed: always `UNKNOWN`.

**Limits**

- A change of the helper or its table makes every earlier record `UNKNOWN`: qualify afresh.
- The record describes the host when it is made. Made later, it cannot show what changed since the proof.
- `UNKNOWN` also covers a checkout with unstaged, untracked, conflicted or (among the inputs) ignored
  files other than the project's `target/`.
- Not bound: Windows itself beyond the two programs, the Python standard library beyond the version
  in `pyvenv.cfg`, MSVC beyond toolset version and `link.exe`, and the unpacked crate sources in
  `CARGO_HOME` (`Cargo.lock` holds the checksums Cargo verified on download).
- `PYTHONDONTWRITEBYTECODE` and `PYTHONIOENCODING` are ignored: they differ between a terminal and an
  agent shell.
