@echo off
setlocal EnableExtensions

rem ---------------------------------------------------------------------------
rem Gepetto operator entry -- the stable, layout-independent address (D1/D7).
rem
rem Owner:    Gepetto.EC.Bootstrap (location is not ownership -- D1).
rem Address:  <repo>\Gepetto\bin\gepetto.cmd -- callers bind to THIS path and
rem           never to an interpreter, a module path or a worktree letter.
rem Contract: this wrapper adds no verbs of its own (F4). Everything after the
rem           wrapper name is forwarded verbatim to the bootstrap module, and
rem           its exit code is returned unchanged.
rem
rem AC6(a) is the ONLY decision this file owns: is the entry mechanically
rem usable -- repo root resolvable, interpreter present and executable. No
rem lifecycle and no config policy is decided here (F2).
rem ---------------------------------------------------------------------------

rem Repo root = two levels up from this file. %~dp0 is absolute and ends in a
rem backslash, so the wrapper is correct from any CWD and any shell; %%~fI
rem normalises the ..\.. away so messages name a real path.
for %%I in ("%~dp0..\..") do set "GEPETTO_ROOT=%%~fI"

rem AC6(a).1 -- repo root resolvable. pyproject.toml is the root marker: it is
rem tracked, it is unique to the root, and it is what makes Gepetto.* importable.
if not exist "%GEPETTO_ROOT%\pyproject.toml" (
    >&2 echo gepetto: cannot resolve the Gepetto repository root.
    >&2 echo   expected root marker: "%GEPETTO_ROOT%\pyproject.toml"
    >&2 echo   resolved from wrapper: "%~f0"
    >&2 echo   the wrapper must stay at ^<repo^>\Gepetto\bin\ -- moving or copying it
    >&2 echo   elsewhere breaks the only thing it knows about its own location.
    exit /b 2
)

set "GEPETTO_PYTHON=%GEPETTO_ROOT%\.venv\Scripts\python.exe"

rem AC6(a).2 -- interpreter exists.
if not exist "%GEPETTO_PYTHON%" (
    >&2 echo gepetto: the Gepetto interpreter is missing.
    >&2 echo   expected: "%GEPETTO_PYTHON%"
    >&2 echo   the environment is not provisioned; create it from the repository root
    >&2 echo   with the project's uv-managed provisioning before starting Gepetto.
    exit /b 2
)

rem AC6(a).3 -- ...and is a file, not a directory. "if exist" alone answers yes
rem for a directory of that name; the trailing backslash is the Windows idiom
rem that separates the two.
if exist "%GEPETTO_PYTHON%\" (
    >&2 echo gepetto: the Gepetto interpreter path is a directory, not an executable.
    >&2 echo   expected an executable file at: "%GEPETTO_PYTHON%"
    exit /b 2
)

rem The entry is mechanically usable. Everything below is the bootstrap module's
rem decision, not the wrapper's.
set "PYTHONPATH=%GEPETTO_ROOT%"
"%GEPETTO_PYTHON%" -m Gepetto.EC.bootstrap %*
exit /b %ERRORLEVEL%
