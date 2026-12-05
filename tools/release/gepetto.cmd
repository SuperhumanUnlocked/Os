@echo off
setlocal EnableExtensions DisableDelayedExpansion

rem ---------------------------------------------------------------------------
rem Gepetto production forwarder -- <ProdRoot>\gepetto.cmd.
rem
rem Installed by tools\release\materialize.ps1 beside releases\ and current\
rem (never overwritten; -ForceForwarder refreshes it). The one stable address
rem of a production machine: it names no release, so activate and switch-back
rem never have to touch it.
rem
rem It decides exactly three things and nothing else:
rem   * the instance directory: <ProdRoot>\instance, from this file's own
rem     location. The release wrapper cannot derive it -- cmd resolves `..`
rem     textually through the `current` junction -- and carries no
rem     config policy. GEPETTO_INSTANCE_DIR places configuration only; it
rem     grants no production authority (that is the release manifest's).
rem   * the entry: a leading `mcp` or `"mcp"` (any case) goes to the current
rem     release's gepetto-mcp.cmd with exactly that one argument removed and
rem     every other one forwarded as typed; every other verb goes
rem     to its gepetto.cmd with the whole line as typed.
rem   * the release operation: a leading `release` or `"release"` (any case)
rem     goes to the current release's tools\release\release-entry.ps1 under
rem     pwsh, with `-ProdRoot <this directory>` first and the rest of the
rem     line as typed. A current release without that entry is refused
rem     (exit 2) before anything runs.
rem
rem STDOUT belongs to the MCP client's JSON-RPC stream: this file prints
rem nothing on it, on any path. Exit codes are the callee's, unchanged.
rem A target that does not exist -- `current` missing, dangling or without
rem the file -- is refused before anything runs: exit 2, one line on stderr
rem naming the target and the ProdRoot. No path continues after a launch.
rem ---------------------------------------------------------------------------

set "GEPETTO_INSTANCE_DIR=%~dp0instance"

rem The verb as typed, its quotes made visible: `mcp` or `"mcp"` only. An
rem unbalanced `"mcp` never reaches a test that would choke on its quote.
if /i "%~1"=="release" goto :release_verb
if /i not "%~1"=="mcp" goto :forward
set GEPETTO_FORWARD_ARGS=%1
set "GEPETTO_FORWARD_ARGS=%GEPETTO_FORWARD_ARGS:"=?%"
if /i "%GEPETTO_FORWARD_ARGS%"=="mcp" goto :mcp
if /i "%GEPETTO_FORWARD_ARGS%"=="?mcp?" goto :mcp_quoted
set "GEPETTO_FORWARD_ARGS="

rem Lifecycle: the whole line as typed, again without `call` (see :mcp_exec).
rem Every launch is preceded by a test of its target and followed by an exit:
rem a launch that fails returns to the next line, and without them control
rem would fall through :mcp and :release_verb back here, for ever. A root
rem whose `current` is missing, dangling or incomplete answers at once.
:forward
if not exist "%~dp0current\Gepetto\bin\gepetto.cmd" (
    >&2 echo gepetto: no usable current release under ProdRoot "%~dp0": "%~dp0current\Gepetto\bin\gepetto.cmd" does not exist
    exit /b 2
)
"%~dp0current\Gepetto\bin\gepetto.cmd" %*
exit /b %ERRORLEVEL%

rem The rest of the line as typed: all arguments minus the first, cut at the
rem verb's own spelling. Only delimiters (space , ; =) can precede it, so the
rem first match IS the verb, never an `mcp` inside a later argument. The
rem unquoted `set` keeps the caller's quoting exactly as written.
:mcp
set GEPETTO_FORWARD_ARGS=%*
set GEPETTO_FORWARD_ARGS=%GEPETTO_FORWARD_ARGS:*mcp=%
goto :mcp_exec

:mcp_quoted
set GEPETTO_FORWARD_ARGS=%*
set GEPETTO_FORWARD_ARGS=%GEPETTO_FORWARD_ARGS:*"mcp"=%

rem Expanded when this line is read, then cleared, so the child never sees it.
rem No `call`: it would double carets and expand percent signs twice. Without it
rem control passes to the wrapper for good; its exit code is the process's.
:mcp_exec
if not exist "%~dp0current\Gepetto\bin\gepetto-mcp.cmd" (
    >&2 echo gepetto: no usable current release under ProdRoot "%~dp0": "%~dp0current\Gepetto\bin\gepetto-mcp.cmd" does not exist
    exit /b 2
)
set "GEPETTO_FORWARD_ARGS=" & "%~dp0current\Gepetto\bin\gepetto-mcp.cmd" %GEPETTO_FORWARD_ARGS%
exit /b %ERRORLEVEL%

rem The release verb, decided exactly like `mcp`: `release` or `"release"`
rem only; an unbalanced `"release` is no verb and goes to the wrapper.
:release_verb
set GEPETTO_FORWARD_ARGS=%1
set "GEPETTO_FORWARD_ARGS=%GEPETTO_FORWARD_ARGS:"=?%"
if /i "%GEPETTO_FORWARD_ARGS%"=="release" goto :release
if /i "%GEPETTO_FORWARD_ARGS%"=="?release?" goto :release_quoted
set "GEPETTO_FORWARD_ARGS="
goto :forward

:release
set GEPETTO_FORWARD_ARGS=%*
set GEPETTO_FORWARD_ARGS=%GEPETTO_FORWARD_ARGS:*release=%
goto :release_exec

:release_quoted
set GEPETTO_FORWARD_ARGS=%*
set GEPETTO_FORWARD_ARGS=%GEPETTO_FORWARD_ARGS:*"release"=%

rem pwsh is a program, not a batch file: control comes back here, so the exit
rem code is handed on explicitly. `-ProdRoot` comes first and from this file's
rem own location; the entry refuses a second one typed on the line. The
rem trailing dot keeps the closing quote from being escaped by a backslash.
:release_exec
if not exist "%~dp0current\*" (
    >&2 echo gepetto: no usable current release under ProdRoot "%~dp0": "%~dp0current" is missing or dangling
    exit /b 2
)
if not exist "%~dp0current\tools\release\release-entry.ps1" (
    >&2 echo gepetto: the current release carries no release entry: "%~dp0current\tools\release\release-entry.ps1"
    >&2 echo   the release verb exists only from the first release that ships it; see tools\release\README.md
    exit /b 2
)
set "GEPETTO_FORWARD_ARGS=" & pwsh -NoProfile -File "%~dp0current\tools\release\release-entry.ps1" -ProdRoot "%~dp0." %GEPETTO_FORWARD_ARGS%
exit /b %ERRORLEVEL%
