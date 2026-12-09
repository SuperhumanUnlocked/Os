@echo off
setlocal EnableExtensions DisableDelayedExpansion

rem ---------------------------------------------------------------------------
rem Production forwarder -- <ProdRoot>\os.cmd (BL-205).
rem
rem Installed by tools\release\materialize.ps1 beside releases\ and current\
rem when absent (-ForceForwarder refreshes it), and checked by the release
rem flow against its own pin instance\os.cmd.sha256. It names no release and
rem no package: it calls only the release-level entries of the release
rem `current` names. <ProdRoot>\gepetto.cmd stays installed and pinned beside
rem it, the way back to a release that carries no release-level entries.
rem
rem It decides exactly three things and nothing else:
rem   * the instance directory: <ProdRoot>\instance, from this file's own
rem     location, set for both layouts (GEPETTO_INSTANCE_DIR and
rem     OS_ORGANISM_INSTANCE_DIR). The release entry cannot derive it -- cmd
rem     resolves `..` textually through the `current` junction -- and carries
rem     no config policy. The instance directory places configuration only;
rem     it grants no production authority (that is the release manifest's).
rem   * the entry: a leading `mcp` or `"mcp"` (any case) goes to the current
rem     release's bin\os-mcp.cmd with exactly that one argument removed and
rem     every other one forwarded as typed; every other verb goes to its
rem     bin\os.cmd with the whole line as typed.
rem   * the release operation: a leading `release` or `"release"` (any case)
rem     goes to the current release's tools\release\release-entry.ps1 under
rem     pwsh, with `-ProdRoot <this directory>` first and the rest of the
rem     line as typed.
rem
rem STDOUT belongs to the MCP client's JSON-RPC stream: this file prints
rem nothing on it, on any path. Exit codes are the callee's, unchanged.
rem A target that does not exist -- `current` missing, dangling or without
rem the file -- is refused before anything runs: exit 2, one line on stderr
rem naming the target and the ProdRoot. There is no fallback to another
rem entry: a release without bin\os.cmd is reached through gepetto.cmd.
rem No path continues after a launch.
rem ---------------------------------------------------------------------------

set "GEPETTO_INSTANCE_DIR=%~dp0instance"
set "OS_ORGANISM_INSTANCE_DIR=%~dp0instance"

rem The verb as typed, its quotes made visible: `mcp` or `"mcp"` only. An
rem unbalanced `"mcp` never reaches a test that would choke on its quote.
if /i "%~1"=="release" goto :release_verb
if /i not "%~1"=="mcp" goto :forward
set OS_FORWARD_ARGS=%1
set "OS_FORWARD_ARGS=%OS_FORWARD_ARGS:"=?%"
if /i "%OS_FORWARD_ARGS%"=="mcp" goto :mcp
if /i "%OS_FORWARD_ARGS%"=="?mcp?" goto :mcp_quoted
set "OS_FORWARD_ARGS="

rem Lifecycle: the whole line as typed, again without `call` (see :mcp_exec).
rem Every launch is preceded by a test of its target and followed by an exit:
rem a launch that fails returns to the next line, and without them control
rem would fall through :mcp and :release_verb back here, for ever. A root
rem whose `current` is missing, dangling or incomplete answers at once.
:forward
if not exist "%~dp0current\bin\os.cmd" (
    >&2 echo os: no usable current release under ProdRoot "%~dp0": "%~dp0current\bin\os.cmd" does not exist
    exit /b 2
)
"%~dp0current\bin\os.cmd" %*
exit /b %ERRORLEVEL%

rem The rest of the line as typed: all arguments minus the first, cut at the
rem verb's own spelling. Only delimiters (space , ; =) can precede it, so the
rem first match IS the verb, never an `mcp` inside a later argument. The
rem unquoted `set` keeps the caller's quoting exactly as written.
:mcp
set OS_FORWARD_ARGS=%*
set OS_FORWARD_ARGS=%OS_FORWARD_ARGS:*mcp=%
goto :mcp_exec

:mcp_quoted
set OS_FORWARD_ARGS=%*
set OS_FORWARD_ARGS=%OS_FORWARD_ARGS:*"mcp"=%

rem Expanded when this line is read, then cleared, so the child never sees it.
rem No `call`: it would double carets and expand percent signs twice. Without it
rem control passes to the wrapper for good; its exit code is the process's.
:mcp_exec
if not exist "%~dp0current\bin\os-mcp.cmd" (
    >&2 echo os: no usable current release under ProdRoot "%~dp0": "%~dp0current\bin\os-mcp.cmd" does not exist
    exit /b 2
)
set "OS_FORWARD_ARGS=" & "%~dp0current\bin\os-mcp.cmd" %OS_FORWARD_ARGS%
exit /b %ERRORLEVEL%

rem The release verb, decided exactly like `mcp`: `release` or `"release"`
rem only; an unbalanced `"release` is no verb and goes to the wrapper.
:release_verb
set OS_FORWARD_ARGS=%1
set "OS_FORWARD_ARGS=%OS_FORWARD_ARGS:"=?%"
if /i "%OS_FORWARD_ARGS%"=="release" goto :release
if /i "%OS_FORWARD_ARGS%"=="?release?" goto :release_quoted
set "OS_FORWARD_ARGS="
goto :forward

:release
set OS_FORWARD_ARGS=%*
set OS_FORWARD_ARGS=%OS_FORWARD_ARGS:*release=%
goto :release_exec

:release_quoted
set OS_FORWARD_ARGS=%*
set OS_FORWARD_ARGS=%OS_FORWARD_ARGS:*"release"=%

rem pwsh is a program, not a batch file: control comes back here, so the exit
rem code is handed on explicitly. `-ProdRoot` comes first and from this file's
rem own location; the entry refuses a second one typed on the line. The
rem trailing dot keeps the closing quote from being escaped by a backslash.
:release_exec
if not exist "%~dp0current\*" (
    >&2 echo os: no usable current release under ProdRoot "%~dp0": "%~dp0current" is missing or dangling
    exit /b 2
)
if not exist "%~dp0current\tools\release\release-entry.ps1" (
    >&2 echo os: the current release carries no release entry: "%~dp0current\tools\release\release-entry.ps1"
    >&2 echo   the release verb exists only from the first release that ships it; see tools\release\README.md
    exit /b 2
)
set "OS_FORWARD_ARGS=" & pwsh -NoProfile -File "%~dp0current\tools\release\release-entry.ps1" -ProdRoot "%~dp0." %OS_FORWARD_ARGS%
exit /b %ERRORLEVEL%
