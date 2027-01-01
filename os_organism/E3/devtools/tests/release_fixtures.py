"""Shared fixtures for the release-tooling tests (`dev.release_tooling`).

A scratch repository the materializer can turn into a release (a copy of
`tools/release`, a fixture `caddy.lock`, a uv project -- dependency-free or
pinning real packages as this repository locks them -- and a lightweight
tag), the runners that drive the real scripts under PowerShell 7, the
documented unseal, and the independent Python oracle for the tree and venv
listings (materialize step 7).

Nothing here touches the network: the fixture lock's `url` is a `file:///` URI
to a deterministic ZIP built below. The release tools have no default root
(BL-203): every caller passes a scratch ProdRoot, and nothing here names a
production root of the host, and no instance/root variable of the shell that
started the tests reaches them or their children (`isolated_instance_roots`,
`child_env`). `rehearsal_target_root` builds the isolated
production-like roots the rehearsal guard is proven on; `tree_state` is the
oracle that a refusal left such a root unchanged.
"""

from __future__ import annotations

import functools
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tomllib
import zipfile
from collections.abc import Mapping
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
TOOLS = REPO_ROOT / "tools" / "release"
# The store-generation capability file: committed, so every release
# materialized from this code is capable; a fixture repo carries it only when
# `build_repo(capable=True)` asks for it.
CAPABILITY_FILE = "store-generations.v1"

PWSH = shutil.which("pwsh")
GIT = shutil.which("git")
UV = shutil.which("uv")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

EXIT_OK, EXIT_FAILED, EXIT_REFUSED = 0, 1, 2
TAG = "v1.0.0"
CADDY_VERSION = "2.11.4"

SKIP_UNLESS_TOOLING = [
    pytest.mark.skipif(os.name != "nt", reason="the release tools are Windows tools"),
    pytest.mark.skipif(PWSH is None, reason="PowerShell 7 (pwsh) not available"),
    pytest.mark.skipif(GIT is None or UV is None, reason="git and uv are required"),
]


def _fixture_zip() -> tuple[bytes, bytes]:
    """A stand-in for the upstream archive: same layout, deterministic bytes."""
    exe = b"MZ fixture caddy " + CADDY_VERSION.encode() + b"\n"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in (("LICENSE", b"license\n"), ("README.md", b"readme\n"), ("caddy.exe", exe)):
            archive.writestr(zipfile.ZipInfo(name, date_time=(2026, 6, 2, 22, 32, 0)), data)
    return buffer.getvalue(), exe


FIXTURE_ZIP, FIXTURE_EXE = _fixture_zip()
ZIP_SHA = hashlib.sha256(FIXTURE_ZIP).hexdigest()
EXE_SHA = hashlib.sha256(FIXTURE_EXE).hexdigest()

_PYPROJECT = """\
[project]
name = "%s"
version = "0.0.0"
requires-python = ">=3.14,<3.15"
dependencies = [%s]

[tool.uv]
package = false
"""

ASSESSMENT = "os_organism/E3/assessment"
# Wheel-only, dependency-free, and locked at one version in both worlds, so the
# fixture's Assessment venv installs offline from the wheels either sync cached.
ASSESSMENT_DEPENDENCIES = ("pyyaml",)


def _pinned_lock(names: tuple[str, ...], *, source: Path = REPO_ROOT / "uv.lock",
                 project: str = "release-fixture") -> tuple[str, str]:
    """The pyproject dependency list pinning `names` to the `source` lock of
    this repository, and the uv.lock for the virtual `project`: the entries of
    their closure, copied.

    `uv lock --offline` cannot write it (uv has no cached index pages here),
    but `uv sync --frozen` installs pinned wheels from uv's cache without the
    network -- the wheels this worktree's own sync put there. An optional
    extra would name a package outside the closure, so extras are dropped."""
    text = source.read_text(encoding="utf-8")
    blocks = {tomllib.loads(block)["name"]: block.split("\n[package.optional-dependencies]\n")[0].rstrip("\n")
              for block in text.split("\n[[package]]\n")[1:]}
    closure, pending = set(), list(names)
    while pending:
        name = pending.pop()
        if name not in closure:
            closure.add(name)
            pending += [dep["name"] for dep in tomllib.loads(blocks[name]).get("dependencies", [])]
    pins = {name: tomllib.loads(blocks[name])["version"] for name in sorted(names)}
    blocks = {name: blocks[name] for name in closure} | {project: (
        f'name = "{project}"\nversion = "0.0.0"\nsource = {{ virtual = "." }}\ndependencies = [\n'
        + "".join(f'    {{ name = "{name}" }},\n' for name in pins)
        + "]\n\n[package.metadata]\nrequires-dist = [\n"
        + "".join(f'    {{ name = "{name}", specifier = "=={version}" }},\n' for name, version in pins.items())
        + "]")}
    lock = 'version = 1\nrevision = 3\nrequires-python = "==3.14.*"\n' + "".join(
        f"\n[[package]]\n{blocks[name]}\n" for name in sorted(blocks))
    return ", ".join(f'"{name}=={version}"' for name, version in pins.items()), lock


# --------------------------------------------------------------------------- #
# Scratch repository
# --------------------------------------------------------------------------- #


def git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        [GIT, "-C", str(repo), "-c", "core.autocrlf=false",
         "-c", f"core.hooksPath={repo / '.no-hooks'}", *args],
        capture_output=True, text=True, check=True, creationflags=NO_WINDOW,
    )
    return completed.stdout.strip()


#: The variables that bind code to an installation: the two the config loader
#: resolves -- the `DIRECT_ENV_REGISTRY` entries of reason SOURCE_OVERRIDE in
#: `config/env_registry.py` -- and their pre-rename spellings, which the code of
#: a v1-layout release still reads. Inherited from the shell that started the
#: tests, any of them points a release test's children at a real installation.
#: Literal because these helpers import no Product module (a fixture module's
#: import is a consumer-map provider edge); `TestAmbientInstanceIsolation`
#: holds the tuple to the registry.
INSTANCE_ROOT_VARIABLES = ("OS_ORGANISM_ROOT", "OS_ORGANISM_INSTANCE_DIR", "GEPETTO_ROOT", "GEPETTO_INSTANCE_DIR")


def without_instance_roots(env: Mapping[str, str]) -> dict[str, str]:
    """`env` without any `INSTANCE_ROOT_VARIABLES` name. Windows names are
    case-insensitive, so the match is too. A caller that needs one of them
    adds it explicitly afterwards."""
    return {key: value for key, value in env.items() if key.upper() not in INSTANCE_ROOT_VARIABLES}


@pytest.fixture(autouse=True, scope="module")
def isolated_instance_roots():
    """No `INSTANCE_ROOT_VARIABLES` name in this process for the module's whole
    fixture lifecycle: module-scoped set-up and teardown included (an autouse
    fixture is set up before, and torn down after, the module's other
    module-scoped fixtures), and every child that inherits the environment
    implicitly (`git`, `operator_sid`, `unseal`, any `subprocess` call without
    `env=`). Imported into each release test module so it applies there
    (autouse by name).

    Its scope must be at least that of every builder it protects: a builder of
    a wider scope (session) is set up before it and would see the shell's
    values. `TestAmbientInstanceIsolation` proves it on a module-scoped builder.
    """
    with pytest.MonkeyPatch.context() as patch:
        for name in INSTANCE_ROOT_VARIABLES:
            patch.delenv(name, raising=False)
        yield


def child_env(temp: Path, **extra: str) -> dict[str, str]:
    """A release tool's environment: this process's, without the instance/root
    variables (whatever the caller inherited), with `extra` -- explicit values,
    those variables included -- on top."""
    env = without_instance_roots(os.environ)
    for name in ("VIRTUAL_ENV", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(name, None)
    env["UV_OFFLINE"] = "1"  # every step must work without the network
    env["TEMP"] = env["TMP"] = str(temp)
    env.update(extra)
    return env


def write(path: Path, data: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)


def commit(repo: Path, message: str, tag: str | None = None) -> None:
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgsign=false", "commit", "-q", "-m", message)
    if tag:
        git(repo, "tag", tag)  # lightweight


def mirror_zip(base: Path) -> Path:
    """The fixture archive where the lock's file:/// URL points."""
    path = base / "mirror" / f"caddy_{CADDY_VERSION}_windows_amd64.zip"
    write(path, FIXTURE_ZIP)
    return path


# Stands in for an entry module (`-m` target of a wrapper) inside a fixture
# release: reports what it was started with and exits as told. The parents
# index climbs from the module file to the release root. `release_lock` is
# the text of `<ProdRoot>\release.lock` at that moment (`None` when absent):
# the lock a release flow holds while it stops and starts.
_ENTRY_STUB = """\
import json
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[%d]
lock = root.parent.parent / "release.lock"
report = {
    "entry": %r,
    "argv": sys.argv[1:],
    "env": {key: os.environ.get(key) for key in (
        "GEPETTO_INSTANCE_DIR", "PYTHONDONTWRITEBYTECODE", "PYTHONPATH",
        "OS_ORGANISM_ROOT", "OS_ORGANISM_REPO", "GEPETTO_FORWARD_ARGS",
        "OS_ORGANISM_INSTANCE_DIR", "OS_FORWARD_ARGS", "OS_ENTRY_NAME", "OS_ENTRY",
    )},
    "dont_write_bytecode": sys.flags.dont_write_bytecode,
    "code_root": str(root),
    "release_lock": lock.read_text(encoding="utf-8") if lock.exists() else None,
}
Path(os.environ["OS_ORGANISM_FIXTURE_REPORT"]).write_text(json.dumps(report), encoding="utf-8")
sys.stdout.buffer.write(os.environ.get("OS_ORGANISM_FIXTURE_STDOUT", "").encode("utf-8"))  # bytes, no newline translation
sys.stdout.buffer.flush()
raise SystemExit(int(os.environ.get("OS_ORGANISM_FIXTURE_EXIT", "0")))
"""


def entry_files() -> dict[str, str | bytes]:
    """The real release-level entries `bin/os[-mcp].cmd` (BL-205) and stub
    entry modules, for a fixture release started through `<ProdRoot>\\os.cmd`.
    The v1-layout pass-throughs are `v1_wrapper_files`."""
    files: dict[str, str | bytes] = {
        f"{folder}/{name}": (REPO_ROOT / folder / name).read_bytes()
        for folder, name in (("bin", "os.cmd"), ("bin", "os-mcp.cmd"))
    }
    for package in ("os_organism/EC", "os_organism/EC/bootstrap", "os_organism/EC/file_service",
                    "os_organism/EC/file_service/adapters"):
        files[f"{package}/__init__.py"] = ""
    files["os_organism/EC/bootstrap/__main__.py"] = _ENTRY_STUB % (3, "bootstrap")
    files["os_organism/EC/file_service/adapters/mcp_adapter.py"] = _ENTRY_STUB % (4, "mcp")
    return files


# The package-level pass-throughs of a release that predates the rename
# (BL-205 O-1): `Gepetto\bin\gepetto[-mcp].cmd`, which the retired forwarder
# `<ProdRoot>\gepetto.cmd` reached (WO-R-1: no longer installed). Their
# working lines are those of the last tree that carried them (a4bafac7): each
# hands every argument to the release-level entry `bin\os[-mcp].cmd` beside
# the package, naming itself in OS_ENTRY_NAME.
_V1_PASS_THROUGH = r"""@echo off
setlocal EnableExtensions
rem Fixture: the v1-layout pass-through Gepetto\bin\{name}.cmd (BL-205 O-1).
for %%I in ("%~dp0..\..\bin\{entry}.cmd") do set "GEPETTO_ENTRY=%%~fI"
if not exist "%GEPETTO_ENTRY%" (
    >&2 echo {name}: the release-level entry is missing: "%GEPETTO_ENTRY%"
    exit /b 2
)
set "OS_ENTRY_NAME={name}"
set "GEPETTO_ENTRY=" & "%GEPETTO_ENTRY%" %*
exit /b %ERRORLEVEL%
"""
#: The v1-layout package directory of the pass-throughs.
V1_WRAPPER_DIR = "Gepetto/bin"


def v1_wrapper_files() -> dict[str, str | bytes]:
    """The v1-layout pass-throughs `Gepetto/bin/gepetto[-mcp].cmd` (CRLF) of a
    fixture release that models a tree predating the rename."""
    return {
        f"{V1_WRAPPER_DIR}/{name}.cmd":
            _V1_PASS_THROUGH.format(name=name, entry=entry).replace("\n", "\r\n").encode("ascii")
        for name, entry in (("gepetto", "os"), ("gepetto-mcp", "os-mcp"))
    }


# Materialize step 6c runs the tag's own Observer lane command from the release
# directory. A fixture tag carries this stand-in at that path
# (no toolchain, no real build in a fixture): it answers the release
# build form the way the real command does -- binary and schema-1 receipt
# placed in the tree, the receipt naming the given commit and that binary.
# It prints the `-HostCache` it was given, which it gets only for a tag that
# pins a host (`HOST_PIN`).
OBSERVER_LANE_COMMAND = "os_organism/Epoptis/dependency_reporting/Invoke-Observer.ps1"
HOST_PIN = "os_organism/Epoptis/language_adapters/fixture-host.json"
OBSERVER_BIN = "os_organism/Epoptis/observer/bin"
OBSERVER_FILES = (f"{OBSERVER_BIN}/epoptis-observer.exe", f"{OBSERVER_BIN}/epoptis-observer.receipt.json")
#
# It also answers the release fence's `probe <port>` as the test sets
# it: the answer is the content of `observer-probe.answer` in the caller's TEMP
# (run_script gives every tool its own TEMP) -- `not-running` when there is no
# such file, else `running`, `cannot-tell` or `refused` -- with the real
# command's exit codes 4 / 0 / 5 / 2. Each call is recorded in
# `observer-probe.calls` there (port, the stand-in's root and, only when the
# caller named one, ` config=<-Config>`).
OBSERVER_PROBE_ANSWER = "observer-probe.answer"
OBSERVER_PROBE_CALLS = "observer-probe.calls"
OBSERVER_STAND_IN = r"""param([Parameter(Position = 0)][string]$Verb, [Parameter(Position = 1)][string]$Port,
    [string]$ReleaseCommit, [string]$HostCache, [string]$Commit = '', [Parameter(Position = 2)][string]$Config)
$ErrorActionPreference = 'Stop'
$root = (Get-Item -LiteralPath $PSScriptRoot).Parent.Parent.Parent.FullName
if ($Verb -eq 'probe') {
    $temp = [System.IO.Path]::GetTempPath()
    $named = if ($PSBoundParameters.ContainsKey('Config')) { " config=$Config" } else { '' }
    [System.IO.File]::AppendAllText((Join-Path $temp 'observer-probe.calls'), "probe $Port root=$root$named`n")
    $file = Join-Path $temp 'observer-probe.answer'
    $answer = if (Test-Path -LiteralPath $file) { (Get-Content -LiteralPath $file -Raw).Trim() } else { 'not-running' }
    $codes = @{ 'not-running' = 4; 'running' = 0; 'cannot-tell' = 5; 'refused' = 2 }
    if ($answer -eq 'refused') {
        Write-Host "[BLOCKED] port ${Port}: no instance in the stand-in machine file has this port"
    } else {
        Write-Host "[probe] instance=stand-in port=$Port ${answer}: as the test set it"
    }
    exit $codes[$answer]
}
if ($Verb -ne 'build' -or $ReleaseCommit -notmatch '^[0-9a-f]{40}$') {
    Write-Host "[BLOCKED] stand-in: build -ReleaseCommit <sha> only, got $Verb $ReleaseCommit"
    exit 2
}
$bin = Join-Path $root 'os_organism\Epoptis\observer\bin'
[void][System.IO.Directory]::CreateDirectory($bin)
$exe = Join-Path $bin 'epoptis-observer.exe'
[System.IO.File]::WriteAllText($exe, "stand-in observer`n")
$named = if ($Commit) { $Commit } else { $ReleaseCommit }
$receipt = [ordered]@{
    schema = 1; crate = 'epoptis-observer'; version = 'epoptis-observer 0.0.0'; commit = $named
    dirty = $false; cargo_lock_sha256 = ('0' * 64)
    binary_sha256 = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    toolchain = [ordered]@{ rustc = 'stand-in'; cargo = 'stand-in' }; target = 'x86_64-pc-windows-msvc'
    profile = 'release'; lane_root = $root; built_at = '2026-01-01T00:00:00Z'
}
$json = (($receipt | ConvertTo-Json -Depth 3) -replace "`r`n", "`n") + "`n"
[System.IO.File]::WriteAllText((Join-Path $bin 'epoptis-observer.receipt.json'), $json)
Write-Host "[OK] stand-in observer placed in $bin, hosts from '$HostCache'"
exit 0
"""


def observer_stand_in(*, fail: str = "", commit: str = "") -> str:
    """The stand-in, failing with `fail` as its last line, or writing a receipt
    that names `commit` instead of the given one."""
    if fail:
        return f"Write-Host '{fail}'\nexit 1\n"
    if commit:
        return OBSERVER_STAND_IN.replace("[string]$Commit = ''", f"[string]$Commit = '{commit}'")
    return OBSERVER_STAND_IN


def host_pin(base: Path, **fields: str) -> str:
    """A pin of an adapter host whose ZIP is the fixture archive."""
    return json.dumps({"version": "1.0.0", "url": mirror_zip(base).as_uri(), "zip_sha256": ZIP_SHA, **fields})


def build_repo(
    base: Path, *, caddy_lock: bool = True, lock: dict | None = None,
    python_pin: bytes | None = None, extra: dict[str, str | bytes] | None = None,
    dependencies: tuple[str, ...] = (), assessment_pin: bytes | None = None,
    capable: bool = False,
) -> Path:
    """A minimal repository the materializer can turn into a release.

    Carries a copy of every file in `tools/release` but `caddy.lock` (the
    materializer dot-sources `release-common.ps1` and installs the forwarder
    template `os.cmd`) and the capability file `CAPABILITY_FILE`, which
    only `capable=True` copies: its releases are then capable of store
    generations, else pre-generation. `lock` overrides fields of the fixture caddy.lock;
    `python_pin` replaces the `.python-version` copied from this repository;
    `extra` adds files by repository-relative path (the Observer stand-in at
    `OBSERVER_LANE_COMMAND` is always there; `extra` may replace it); `dependencies` are real
    packages its releases install, pinned as this repository locks them. The
    Assessment project pins `ASSESSMENT_DEPENDENCIES` as the Assessment lock
    does; `assessment_pin` replaces the `.python-version` copied beside it.
    """
    repo = base / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "master")
    write(repo / ".gitattributes", (REPO_ROOT / ".gitattributes").read_bytes())
    write(repo / ".python-version", python_pin or (REPO_ROOT / ".python-version").read_bytes())
    pins, uv_lock = _pinned_lock(dependencies) if dependencies else ("", None)
    write(repo / "pyproject.toml", _PYPROJECT % ("release-fixture", pins))
    assessment = repo / ASSESSMENT
    assessment_pins, assessment_lock = _pinned_lock(
        ASSESSMENT_DEPENDENCIES, source=REPO_ROOT / ASSESSMENT / "uv.lock", project="release-fixture-assessment")
    write(assessment / "pyproject.toml", _PYPROJECT % ("release-fixture-assessment", assessment_pins))
    write(assessment / "uv.lock", assessment_lock)
    write(assessment / ".python-version",
          assessment_pin or (REPO_ROOT / ASSESSMENT / ".python-version").read_bytes())
    write(repo / "os_organism" / "__init__.py", "")
    write(repo / "os_organism" / "core.py", "VALUE = 1\n")
    write(repo / "os_organism" / "bin" / "run.cmd", "@echo off\nexit /b 0\n")
    write(repo / "docs" / "with space.txt", "a path with a space\n")
    for tool in TOOLS.iterdir():
        if tool.is_file() and tool.name != "caddy.lock" and (capable or tool.name != CAPABILITY_FILE):
            write(repo / "tools" / "release" / tool.name, tool.read_bytes())
    write(repo / OBSERVER_LANE_COMMAND, OBSERVER_STAND_IN)
    for relative, data in (extra or {}).items():
        write(repo / relative, data)
    if caddy_lock:
        fields = {
            "version": CADDY_VERSION, "url": mirror_zip(base).as_uri(),
            "zip_sha256": ZIP_SHA, "exe_sha256": EXE_SHA,
        }
        fields.update(lock or {})
        write(repo / "tools" / "release" / "caddy.lock", json.dumps(fields, indent=2) + "\n")
    if uv_lock is not None:
        write(repo / "uv.lock", uv_lock)
    # --check: a copied lock must be exactly the one uv resolves for the pins.
    for project, copied in ((repo, uv_lock is not None), (assessment, True)):
        subprocess.run(
            [UV, "lock", "--offline", *(["--check"] if copied else []), "--project", str(project)], cwd=project,
            env=child_env(base), capture_output=True, text=True, check=True, creationflags=NO_WINDOW,
        )
    commit(repo, "fixture", tag=TAG)
    return repo


# --------------------------------------------------------------------------- #
# Runners
# --------------------------------------------------------------------------- #


def run_script(script: Path, temp: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    temp.mkdir(parents=True, exist_ok=True)
    return subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script), *args],
        capture_output=True, text=True, env=child_env(temp, **env), timeout=600,
        creationflags=NO_WINDOW,
    )


def materialize(repo: Path, temp: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    """The scratch repository's own copy: the materializer archives its repo.
    `env` adds variables to the child's environment (`run_script`)."""
    return run_script(repo / "tools" / "release" / "materialize.ps1", temp, *args, **env)


# --------------------------------------------------------------------------- #
# Seal
# --------------------------------------------------------------------------- #


@functools.cache
def operator_sid() -> str:
    """The SID the script seals for: the account running these tests. Asked
    once per process: every case's teardown unseals with it."""
    out = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True,
                         text=True, check=True, creationflags=NO_WINDOW).stdout
    return out.strip().rsplit(",", 1)[-1].strip('"')


def unseal(release: Path) -> subprocess.CompletedProcess:
    """The documented unseal (materialize.ps1 header), verbatim."""
    return subprocess.run(
        ["icacls", str(release), "/remove:d", f"*{operator_sid()}", "/t", "/c", "/q"],
        capture_output=True, text=True, creationflags=NO_WINDOW,
    )


@pytest.fixture(autouse=True)
def unseal_scratch_releases(tmp_path):
    """Every release a case left sealed is unsealed, or pytest cannot remove it.

    Imported into each test module so it applies there (autouse by name).
    """
    yield
    for release in tmp_path.glob("prod/releases/*"):
        unseal(release)


# --------------------------------------------------------------------------- #
# Independent oracle for step 7
# --------------------------------------------------------------------------- #


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _listing(base: Path, paths: list[str]) -> str:
    return "".join(f"{sha(base / p)}  {p}\n" for p in sorted(paths))


def expected_tree_listing(release: Path) -> str:
    """Materialize step 7, restated independently of the script."""
    # caddy.exe lies under the release's package: either layout's (BL-205).
    excluded = {"os_organism/EC/caddy/runtime/caddy.exe", "Gepetto/EC/caddy/runtime/caddy.exe",
                "release.json", "release.files.sha256"}
    paths = []
    for file in release.rglob("*"):
        if not file.is_file():
            continue
        rel = file.relative_to(release).as_posix()
        if rel.startswith(".venv/") or "__pycache__" in rel.split("/") or rel in excluded:
            continue
        paths.append(rel)
    return _listing(release, paths)


#: Text files of a package whose self-references follow its layout.
_V1_TEXT_SUFFIXES = (".py", ".json", ".yaml", ".yml", ".toml")
#: A line naming both layouts (a layout table, a both-layout test) stays as it is.
_BOTH_LAYOUTS = re.compile(r"(?=.*(?:\bGepetto\b|GEPETTO_))(?=.*(?:\bos_organism\b|OS_ORGANISM_))")
#: The fixture harness's own variables (`_ENTRY_STUB`) are not the product's.
_V1_ENV = re.compile(r"OS_ORGANISM_(?!FIXTURE_)")


#: The last tree of the Gepetto layout (BL-205): its release-level entries
#: `bin/os[-mcp].cmd` name `Gepetto` literally, as every v1 release's do.
V1_TREE = "a4bafac7bfe895bc18125d8713991cb7d16899f9"


def as_v1_release(release: Path) -> None:
    """Model ``release`` (a materialized layout-``os_organism`` fixture release)
    as the release of a tree that predates the rename: layout ``Gepetto``.

    All four facts agree afterwards: the package directory is ``Gepetto/``;
    the package's code names itself ``Gepetto`` and reads ``GEPETTO_*``
    (imports, ``-m`` targets, package literals; a line naming both layouts is
    a layout table and stays); ``release.json`` is manifest v1 (no
    ``package``); and ``release.files.sha256`` and ``tree_digest`` list the
    tree as it now is. The release-level entries ``bin/os[-mcp].cmd`` are
    those of `V1_TREE` (CRLF, as materialized), which start ``-m
    Gepetto.EC.bootstrap``; the v1 pass-throughs under ``Gepetto/bin``
    (`v1_wrapper_files`) stay. ``__pycache__`` of the moved package is
    dropped (it named the other package); the root ``.venv`` and
    ``venv_digest`` are untouched.
    """
    source, target = release / "os_organism", release / "Gepetto"
    for file in sorted(p for p in source.rglob("*") if p.is_file()):
        rel = file.relative_to(source)
        if "__pycache__" in rel.parts:
            continue
        data = file.read_bytes()
        if file.suffix in _V1_TEXT_SUFFIXES:
            lines = data.decode("utf-8").splitlines(keepends=True)
            data = "".join(
                line if _BOTH_LAYOUTS.search(line)
                else _V1_ENV.sub("GEPETTO_", re.sub(r"\bos_organism\b", "Gepetto", line))
                for line in lines).encode("utf-8")
        write(target / rel, data)
    shutil.rmtree(source)
    for name in ("os.cmd", "os-mcp.cmd"):
        if (release / "bin" / name).is_file():
            blob = subprocess.run([GIT, "-C", str(REPO_ROOT), "show", f"{V1_TREE}:bin/{name}"],
                                  capture_output=True, check=True, creationflags=NO_WINDOW).stdout
            write(release / "bin" / name, blob.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    manifest = release / "release.json"
    doc = json.loads(manifest.read_text(encoding="utf-8"))
    doc.pop("package", None)
    doc["schema_version"] = 1
    listing = release / "release.files.sha256"
    listing.write_bytes(expected_tree_listing(release).encode("utf-8"))
    doc["tree_digest"] = "sha256:" + sha(listing)
    manifest.write_bytes((json.dumps(doc, indent=2) + "\n").encode("utf-8"))


def expected_venv_listing(release: Path) -> str:
    venv = release / ".venv"
    paths = []
    for sub in ("Lib/site-packages", "Scripts"):
        for file in (venv / sub).rglob("*"):
            rel = file.relative_to(venv).as_posix()
            if file.is_file() and "__pycache__" not in rel.split("/"):
                paths.append(rel)
    return _listing(venv, paths)


def expected_assessment_venv_paths(release: Path) -> list[str]:
    """The Assessment venv's files as the tree listing must carry them: only the
    root `.venv/` has its own digest, so a nested venv is tree content."""
    venv = release / ASSESSMENT / ".venv"
    return sorted(
        rel for file in venv.rglob("*")
        if file.is_file() and "__pycache__" not in (rel := file.relative_to(release).as_posix()).split("/")
    )


def venv_home(venv: Path) -> Path:
    lines = (venv / "pyvenv.cfg").read_text(encoding="utf-8").splitlines()
    return Path(next(line.split("=", 1)[1].strip() for line in lines if line.split("=", 1)[0].strip() == "home"))


def digest_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# The rehearsal guard's target roots (BL-203)
# --------------------------------------------------------------------------- #

PRODUCTIVE_MARKER = "gepetto-productive-state-root.json"


def junction(link: Path, target: Path) -> None:
    """A directory junction, made the way the release tools make theirs."""
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                   check=True, capture_output=True, creationflags=NO_WINDOW)


def tree_state(base: Path) -> tuple:
    """Every entry under `base` (itself included) with its kind and bytes:
    files by content, junctions by their target (never followed), directories
    by name. Taken before and after a refusal, it proves nothing was created,
    removed or changed -- listing and bytes."""
    entries = []
    if not os.path.lexists(base):
        return ()
    stack = [base]
    while stack:
        path = stack.pop()
        rel = path.relative_to(base).as_posix()
        if path.is_junction() or path.is_symlink():
            entries.append((rel, "link", os.readlink(path)))
        elif path.is_dir():
            entries.append((rel, "dir", ""))
            stack.extend(sorted(path.iterdir()))
        else:
            entries.append((rel, "file", hashlib.sha256(path.read_bytes()).hexdigest()))
    return tuple(sorted(entries))


def _rehearsal_manifest(rid: str, rehearsal: object = True) -> str:
    return json.dumps({"schema": 1, "tag": TAG, "release_id": rid, "rehearsal": rehearsal}) + "\n"


# Each case: what the root shows (WO MUST 2 a-f) or an allowed shape. The
# base shape -- releases r1 and r2 (rehearsal manifests), `previous` -> r2 and
# an instance binding an unmarked state root -- is itself allowed.
REHEARSAL_TARGET_CASES = {
    "a-production-release": "a",
    "b-current-production": "b",
    "b-current-outside-releases": "b",
    "b-previous-dangling": "b",
    "b-current-not-a-junction": "b",
    "c-manifest-missing": "c",
    "c-manifest-unreadable": "c",
    "c-manifest-without-rehearsal": "c",
    "c-rehearsal-not-a-boolean": "c",
    "d-marker-on-the-state-root": "d",
    "d-marker-damaged": "d",
    "d-marker-a-directory": "d",
    "d-marker-on-an-ancestor": "d",
    "d-state-root-behind-a-junction": "d",
    "d-state-root-below-a-junction": "d",
    "e-config-not-json": "e",
    "e-config-not-an-object": "e",
    "e-config-without-data-dir": "e",
    "e-data-dir-relative": "e",
    "f-journal-without-releases": "f",
    "f-handover-without-releases": "f",
    "f-journal-with-empty-releases": "f",
    "allowed-absent-root": None,
    "allowed-empty-root": None,
    "allowed-rehearsals-only": None,
    "allowed-rehearsals-current-and-previous": None,
}


def rehearsal_target_root(base: Path, case: str) -> Path:
    """An isolated production-like ProdRoot under `base` showing `case`
    (`REHEARSAL_TARGET_CASES`); the state root and any alias live beside it,
    under `base`, so `tree_state(base)` covers everything a tool could touch."""
    root, state = base / "prod", base / "state"
    if case == "allowed-absent-root":
        base.mkdir(parents=True, exist_ok=True)
        return root
    root.mkdir(parents=True)
    if case == "allowed-empty-root":
        return root
    if case.startswith("f-"):
        if case == "f-journal-with-empty-releases":
            (root / "releases").mkdir()
        if case in ("f-journal-without-releases", "f-journal-with-empty-releases"):
            write(root / "activation.json", json.dumps({"op": "activate", "target": "r1", "old_current": "",
                                                        "step": "intent", "started_at": "", "updated_at": ""}))
        else:
            (root / "release-ops" / "handover").mkdir(parents=True)
        return root
    for rid in ("r1", "r2"):
        write(root / "releases" / rid / "release.json", _rehearsal_manifest(rid))
    junction(root / "previous", root / "releases" / "r2")
    data_dir = state
    state.mkdir()
    if case == "allowed-rehearsals-current-and-previous":
        junction(root / "current", root / "releases" / "r1")
    elif case == "a-production-release":
        write(root / "releases" / "p1" / "release.json", _rehearsal_manifest("p1", False))
    elif case == "b-current-production":
        # A production release `current` names, kept outside `releases\` so
        # only the pointer shows it (case a would see it first otherwise).
        write(base / "elsewhere" / "p1" / "release.json", _rehearsal_manifest("p1", False))
        junction(root / "current", base / "elsewhere" / "p1")
    elif case == "b-current-outside-releases":
        (base / "elsewhere").mkdir()
        junction(root / "current", base / "elsewhere")
    elif case == "b-previous-dangling":
        os.rmdir(root / "previous")
        (root / "releases" / "gone").mkdir()
        junction(root / "previous", root / "releases" / "gone")
        os.rmdir(root / "releases" / "gone")
    elif case == "b-current-not-a-junction":
        (root / "current").mkdir()
    elif case == "c-manifest-missing":
        (root / "releases" / "r3").mkdir()
    elif case == "c-manifest-unreadable":
        write(root / "releases" / "r3" / "release.json", "{broken")
    elif case == "c-manifest-without-rehearsal":
        write(root / "releases" / "r3" / "release.json", json.dumps({"schema": 1, "tag": TAG}))
    elif case == "c-rehearsal-not-a-boolean":
        write(root / "releases" / "r3" / "release.json", _rehearsal_manifest("r3", "true"))
    elif case == "d-marker-on-the-state-root":
        write(state / PRODUCTIVE_MARKER, json.dumps({"schema": 1}))
    elif case == "d-marker-damaged":
        write(state / PRODUCTIVE_MARKER, b"\x00not json")
    elif case == "d-marker-a-directory":
        (state / PRODUCTIVE_MARKER).mkdir()
    elif case == "d-marker-on-an-ancestor":
        data_dir = state / "below"
        data_dir.mkdir()
        write(state / PRODUCTIVE_MARKER, json.dumps({"schema": 1}))
    elif case in ("d-state-root-behind-a-junction", "d-state-root-below-a-junction"):
        # data_dir spells an alias of hall/state; the marker sits on hall, an
        # ancestor only of the physical path, so the spelled walk misses it.
        hall = base / "hall"
        write(hall / PRODUCTIVE_MARKER, json.dumps({"schema": 1}))
        (hall / "state").mkdir()
        junction(base / "alias", hall / "state")
        data_dir = base / "alias"
        if case == "d-state-root-below-a-junction":
            data_dir = data_dir / "not-yet"   # absent: its deepest existing component is resolved
    config = {"paths": {"data_dir": data_dir.as_posix()}}
    if case == "e-config-not-json":
        config = "{broken"
    elif case == "e-config-not-an-object":
        config = "[]"
    elif case == "e-config-without-data-dir":
        config = {"paths": {}}
    elif case == "e-data-dir-relative":
        config = {"paths": {"data_dir": "state"}}
    write(root / "instance" / "runtime.local.json", config if isinstance(config, str) else json.dumps(config))
    return root


VALID_MARKER = json.dumps({"kind": "gepetto.productive-state-root", "schema_version": 1})

# The other direction (WO-3-E MUST 1): a NEW production release at a root
# showing a, b or c is refused; the allowed shapes include the damaged
# production root (production evidence beside an unclassifiable release).
PRODUCTION_TARGET_CASES = {
    "a-rehearsal-beside-production": "a",
    "a-rehearsals-only": "a",
    "a-rehearsal-behind-a-junction": "a",
    "a-rehearsal-behind-a-releases-junction": "a",
    "b-current-rehearsal": "b",
    "b-previous-rehearsal": "b",
    "b-current-a-rehearsal-folder": "b",
    "c-manifest-missing": "c",
    "c-manifest-unreadable": "c",
    "c-rehearsal-not-a-boolean": "c",
    "c-release-a-file": "c",
    "c-release-a-junction": "c",
    "c-releases-a-file": "c",
    "c-releases-a-junction": "c",
    "c-marker-damaged": "c",
    "c-marker-on-an-ancestor": "c",
    "c-config-unreadable": "c",
    "c-current-dangling": "c",
    "c-current-outside-the-root": "c",
    "c-previous-a-folder": "c",
    "allowed-absent-root": None,
    "allowed-empty-root": None,
    "allowed-production-only": None,
    "allowed-production-beside-damaged": None,
    "allowed-marker-beside-damaged": None,
    "allowed-marker-beside-a-broken-pointer": None,
}


def production_target_root(base: Path, case: str) -> Path:
    """An isolated ProdRoot under `base` showing `case` (`PRODUCTION_TARGET_CASES`):
    production releases p1/p2 (`current` -> p1), rehearsals r1/r2, an
    unclassifiable release `x`, and an instance binding `base\\state`, as each
    case needs; the state root and any outside release live beside it, under
    `base`, so `tree_state(base)` covers everything a tool could touch."""
    root, state = base / "prod", base / "state"
    if case == "allowed-absent-root":
        base.mkdir(parents=True, exist_ok=True)
        return root
    root.mkdir(parents=True)
    if case == "allowed-empty-root":
        return root
    releases = root / "releases"
    production = case in ("a-rehearsal-beside-production", "a-rehearsal-behind-a-junction", "b-current-rehearsal",
                          "b-previous-rehearsal", "b-current-a-rehearsal-folder", "allowed-production-only",
                          "allowed-production-beside-damaged")
    if production:
        for rid in ("p1", "p2"):
            write(releases / rid / "release.json", _rehearsal_manifest(rid, False))
        junction(root / "current", releases / "p1")
    if case in ("a-rehearsal-beside-production", "a-rehearsals-only"):
        for rid in ("r1", "r2"):
            write(releases / rid / "release.json", _rehearsal_manifest(rid))
    elif case == "a-rehearsal-behind-a-junction":
        # Production evidence beside it would excuse an unclassifiable entry;
        # a rehearsal read through the junction is no such entry.
        write(base / "elsewhere" / "r9" / "release.json", _rehearsal_manifest("r9"))
        junction(releases / "x", base / "elsewhere" / "r9")
    elif case == "b-current-a-rehearsal-folder":
        os.rmdir(root / "current")
        write(root / "current" / "release.json", _rehearsal_manifest("r9"))
    elif case in ("c-releases-a-junction", "a-rehearsal-behind-a-releases-junction"):
        # releases\ is another root's: a production release behind it is no
        # evidence of this root; a rehearsal behind it refuses even beside a
        # valid marker.
        rid, rehearsal = ("p1", False) if case == "c-releases-a-junction" else ("r1", True)
        write(base / "other" / "releases" / rid / "release.json", _rehearsal_manifest(rid, rehearsal))
        junction(releases, base / "other" / "releases")
    elif case in ("b-current-rehearsal", "b-previous-rehearsal"):
        # A rehearsal only a pointer names, kept outside releases\ (case a
        # would see it first otherwise).
        write(base / "elsewhere" / "r9" / "release.json", _rehearsal_manifest("r9"))
        name = "current" if case == "b-current-rehearsal" else "previous"
        if os.path.lexists(root / name):
            os.rmdir(root / name)
        junction(root / name, base / "elsewhere" / "r9")
    elif case in ("c-manifest-missing", "allowed-production-beside-damaged", "allowed-marker-beside-damaged",
                  "c-marker-damaged", "c-marker-on-an-ancestor", "c-config-unreadable"):
        (releases / "x").mkdir(parents=True)
    elif case == "c-manifest-unreadable":
        write(releases / "x" / "release.json", "{broken")
    elif case == "c-rehearsal-not-a-boolean":
        write(releases / "x" / "release.json", _rehearsal_manifest("x", "false"))
    elif case == "c-release-a-file":
        write(releases / "x", "not a release\n")
    elif case == "c-release-a-junction":
        write(base / "elsewhere" / "x" / "release.json", _rehearsal_manifest("x", False))
        releases.mkdir()
        junction(releases / "x", base / "elsewhere" / "x")
    elif case == "c-releases-a-file":
        write(releases, "not a folder\n")
    elif case in ("c-current-dangling", "allowed-marker-beside-a-broken-pointer"):
        # F85: a pointer that names no release of this root is no empty root.
        (releases / "gone").mkdir(parents=True)
        junction(root / "current", releases / "gone")
        os.rmdir(releases / "gone")
    elif case == "c-current-outside-the-root":
        # Its manifest says rehearsal: false, but it is not this root's
        # release: no evidence, and unclassifiable.
        write(base / "elsewhere" / "p9" / "release.json", _rehearsal_manifest("p9", False))
        junction(root / "current", base / "elsewhere" / "p9")
    elif case == "c-previous-a-folder":
        (root / "previous").mkdir()
    data_dir = state
    state.mkdir()
    if case in ("allowed-marker-beside-damaged", "a-rehearsal-behind-a-releases-junction",
                "allowed-marker-beside-a-broken-pointer"):
        write(state / PRODUCTIVE_MARKER, VALID_MARKER)
    elif case == "c-marker-damaged":
        write(state / PRODUCTIVE_MARKER, b"\x00not json")
    elif case == "c-marker-on-an-ancestor":
        data_dir = state / "below"
        data_dir.mkdir()
        write(state / PRODUCTIVE_MARKER, VALID_MARKER)
    config = "{broken" if case == "c-config-unreadable" else json.dumps({"paths": {"data_dir": data_dir.as_posix()}})
    if case == "c-config-unreadable":
        write(state / PRODUCTIVE_MARKER, VALID_MARKER)
    write(root / "instance" / "runtime.local.json", config)
    return root
