@echo off
setlocal EnableExtensions

rem ---------------------------------------------------------------------------
rem Gepetto operator entry -- the stable, layout-independent address (D1/D7).
rem
rem Owner:    Gepetto.EC.Bootstrap entry (location is not ownership -- D1).
rem Address:  <repo>\Gepetto\bin\gepetto.cmd -- callers bind to THIS path and
rem           never to an interpreter, a module path or a worktree letter.
rem Contract: this wrapper adds no verbs of its own (F4). Everything after the
rem           wrapper name is forwarded verbatim to the lifecycle CLI, and
rem           its exit code is returned unchanged. No lifecycle decision is
rem           taken here.
rem
rem AC6(a) is the ONLY decision this file owns: is the entry mechanically
rem usable -- repo root resolvable, interpreter present and executable. No
rem lifecycle and no config policy is decided here (F2).
rem ---------------------------------------------------------------------------

rem Repo root = two levels up from this file. %~dp0 is absolute and ends in a
rem backslash, so the wrapper is correct from any CWD and any shell; %%~fI
rem normalises the ..\.. away so messages name a real path.
for %%I in ("%~dp0..\..") do set "GEPETTO_REPO=%%~fI"

rem AC6(a).1 -- repo root resolvable. pyproject.toml is the root marker: it is
rem tracked, it is unique to the root, and it is what makes Gepetto.* importable.
if not exist "%GEPETTO_REPO%\pyproject.toml" (
    >&2 echo gepetto: cannot resolve the Gepetto repository root.
    >&2 echo   expected root marker: "%GEPETTO_REPO%\pyproject.toml"
    >&2 echo   resolved from wrapper: "%~f0"
    >&2 echo   the wrapper must stay at ^<repo^>\Gepetto\bin\ -- moving or copying it
    >&2 echo   elsewhere breaks the only thing it knows about its own location.
    exit /b 2
)

set "GEPETTO_PYTHON=%GEPETTO_REPO%\.venv\Scripts\python.exe"

rem AC6(a).2 -- interpreter exists.
if not exist "%GEPETTO_PYTHON%" (
    >&2 echo gepetto: the Gepetto interpreter is missing.
    >&2 echo   expected: "%GEPETTO_PYTHON%"
    >&2 echo   the environment is not provisioned; create it from the repository root
    >&2 echo   with the project's uv-managed provisioning before starting Gepetto.
    exit /b 2
)

rem AC6(a).3 -- ...and is a file, not a directory. Asked of its attributes:
rem the trailing-backslash idiom (if exist "<path>\") also answers yes for a
rem FILE reached through a junction, which refused every start through
rem <ProdRoot>\current (BL-162 AP-3). %%~aI starts with "d" for a directory.
for %%I in ("%GEPETTO_PYTHON%") do set "GEPETTO_PYTHON_ATTR=%%~aI"
if /i "%GEPETTO_PYTHON_ATTR:~0,1%"=="d" (
    >&2 echo gepetto: the Gepetto interpreter path is a directory, not an executable.
    >&2 echo   expected an executable file at: "%GEPETTO_PYTHON%"
    exit /b 2
)
set "GEPETTO_PYTHON_ATTR="

rem The entry is mechanically usable. Everything below is the lifecycle CLI's
rem decision, not the wrapper's.
rem PYTHONPATH is the REPO root: imports are `Gepetto.<subpackage>`.
rem GEPETTO_ROOT is the BUNDLE root, and they are NOT the same directory.
rem The config loader treats GEPETTO_ROOT as an override for its marker walk
rem and requires `config\runtime.json` directly inside it (see
rem Gepetto/config/FACT_SHEET.md). Exporting the repo root here made the
rem loader raise and cost the AP-4 smoke a whole campaign: config failed to
rem load, the logs directory fell back to a relative path, and the resulting
rem unwritable lock was reported to the operator as a lock conflict.
set "PYTHONPATH=%GEPETTO_REPO%"
set "GEPETTO_ROOT=%GEPETTO_REPO%\Gepetto"
rem Internal only; the child has no consumer for it and must not inherit it.
set "GEPETTO_REPO="
rem No bytecode is written: a release root is sealed (BL-162 AP-3), and a
rem dev checkout gains nothing from a second, unsealed copy of it.
set "PYTHONDONTWRITEBYTECODE=1"
"%GEPETTO_PYTHON%" -m Gepetto.EC.bootstrap %*
exit /b %ERRORLEVEL%
