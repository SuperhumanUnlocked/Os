@echo off
setlocal EnableExtensions DisableDelayedExpansion

rem ---------------------------------------------------------------------------
rem Gepetto production forwarder -- <ProdRoot>\gepetto.cmd (BL-162 AP-3).
rem
rem Installed by tools\release\materialize.ps1 beside releases\ and current\
rem (never overwritten; -ForceForwarder refreshes it). The one stable address
rem of a production machine: it names no release, so activate and switch-back
rem never have to touch it.
rem
rem It decides exactly two things and nothing else:
rem   * the instance directory: <ProdRoot>\instance, from this file's own
rem     location. The release wrapper cannot derive it -- cmd resolves `..`
rem     textually through the `current` junction (H1) -- and carries no
rem     config policy. GEPETTO_INSTANCE_DIR places configuration only; it
rem     grants no production authority (that is the release manifest's).
rem   * the entry: a leading `mcp` or `"mcp"` (any case) goes to the current
rem     release's gepetto-mcp.cmd with exactly that one argument removed and
rem     every other one forwarded as typed (BL-168 AC1); every other verb goes
rem     to its gepetto.cmd with the whole line as typed.
rem
rem STDOUT belongs to the MCP client's JSON-RPC stream: this file prints
rem nothing, on any path. Exit codes are the release wrapper's, unchanged.
rem ---------------------------------------------------------------------------

set "GEPETTO_INSTANCE_DIR=%~dp0instance"

rem The verb as typed, its quotes made visible: `mcp` or `"mcp"` only. An
rem unbalanced `"mcp` never reaches a test that would choke on its quote.
if /i not "%~1"=="mcp" goto :forward
set GEPETTO_FORWARD_ARGS=%1
set "GEPETTO_FORWARD_ARGS=%GEPETTO_FORWARD_ARGS:"=?%"
if /i "%GEPETTO_FORWARD_ARGS%"=="mcp" goto :mcp
if /i "%GEPETTO_FORWARD_ARGS%"=="?mcp?" goto :mcp_quoted
set "GEPETTO_FORWARD_ARGS="

rem Lifecycle: the whole line as typed, again without `call` (see :mcp_exec).
:forward
"%~dp0current\Gepetto\bin\gepetto.cmd" %*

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
set "GEPETTO_FORWARD_ARGS=" & "%~dp0current\Gepetto\bin\gepetto-mcp.cmd" %GEPETTO_FORWARD_ARGS%
