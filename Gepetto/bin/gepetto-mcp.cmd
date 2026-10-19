@echo off
setlocal EnableExtensions

rem ---------------------------------------------------------------------------
rem Gepetto MCP entry -- the stable, layout-independent address (D1/D7) for the
rem file-service MCP stdio adapter.
rem
rem Owner:    Gepetto.EC.Bootstrap owns this FILE (D1: location is not
rem           ownership). It does NOT own the adapter's lifecycle.
rem Scope:    the adapter is UNMANAGED (P7/D6). Stabilising its address must not
rem           pull it into the managed five-service scope, so this wrapper
rem           starts nothing, supervises nothing and reports nothing to the
rem           campaign. It resolves an address and execs. That is all.
rem Identity: ACCESS_CLIENT_ID is deliberately NOT set here. It is a per-client
rem           binding owned by the MCP client's own server config, and baking one
rem           client's slot into the shared address would make this wrapper a
rem           config-policy decision -- which AC6(a) forbids (F2). The adapter
rem           already fails explicitly on stderr when it is unset.
rem
rem STDIO DISCIPLINE (F3). stdout belongs to the MCP client: it carries the
rem JSON-RPC stream and nothing else. This file therefore prints NOTHING to
rem stdout on any path -- no banner, no echo, no progress. Every AC6(a) failure
rem message below is explicitly redirected to stderr, where a client logs it
rem instead of choking on it.
rem ---------------------------------------------------------------------------

rem Repo root = two levels up from this file; correct from any CWD, any shell.
for %%I in ("%~dp0..\..") do set "GEPETTO_REPO=%%~fI"

rem AC6(a).1 -- repo root resolvable.
if not exist "%GEPETTO_REPO%\pyproject.toml" (
    >&2 echo gepetto-mcp: cannot resolve the Gepetto repository root.
    >&2 echo   expected root marker: "%GEPETTO_REPO%\pyproject.toml"
    >&2 echo   resolved from wrapper: "%~f0"
    >&2 echo   the wrapper must stay at ^<repo^>\Gepetto\bin\ -- moving or copying it
    >&2 echo   elsewhere breaks the only thing it knows about its own location.
    exit /b 2
)

set "GEPETTO_PYTHON=%GEPETTO_REPO%\.venv\Scripts\python.exe"

rem AC6(a).2 -- interpreter exists.
if not exist "%GEPETTO_PYTHON%" (
    >&2 echo gepetto-mcp: the Gepetto interpreter is missing.
    >&2 echo   expected: "%GEPETTO_PYTHON%"
    >&2 echo   the environment is not provisioned; create it from the repository root
    >&2 echo   with the project's uv-managed provisioning before starting the adapter.
    exit /b 2
)

rem AC6(a).3 -- ...and is a file, not a directory. Asked of its attributes:
rem the trailing-backslash idiom (if exist "<path>\") also answers yes for a
rem FILE reached through a junction, which refused every start through
rem <ProdRoot>\current. %%~aI starts with "d" for a directory.
for %%I in ("%GEPETTO_PYTHON%") do set "GEPETTO_PYTHON_ATTR=%%~aI"
if /i "%GEPETTO_PYTHON_ATTR:~0,1%"=="d" (
    >&2 echo gepetto-mcp: the Gepetto interpreter path is a directory, not an executable.
    >&2 echo   expected an executable file at: "%GEPETTO_PYTHON%"
    exit /b 2
)
set "GEPETTO_PYTHON_ATTR="

rem PYTHONPATH is the REPO root: imports are `Gepetto.<subpackage>`.
rem GEPETTO_ROOT is the BUNDLE root, and they are NOT the same directory.
rem The config loader treats GEPETTO_ROOT as an override for its marker walk
rem and requires `config\runtime.json` directly inside it (see
rem Gepetto/config/FACT_SHEET.md). Exporting the repo root here makes the
rem loader raise: config fails to load, the logs directory falls back to a
rem relative path, and the resulting unwritable lock is reported to the
rem operator as a lock conflict.
set "PYTHONPATH=%GEPETTO_REPO%"
set "GEPETTO_ROOT=%GEPETTO_REPO%\Gepetto"
rem Internal only; the child has no consumer for it and must not inherit it.
set "GEPETTO_REPO="
rem No bytecode is written: a release root is sealed, and a
rem dev checkout gains nothing from a second, unsealed copy of it.
set "PYTHONDONTWRITEBYTECODE=1"
rem -P: `-m` puts the CWD ahead of PYTHONPATH, so a CWD holding a Gepetto
rem package would otherwise run instead of this root's code.
"%GEPETTO_PYTHON%" -P -m Gepetto.EC.file_service.adapters.mcp_adapter %*
exit /b %ERRORLEVEL%
