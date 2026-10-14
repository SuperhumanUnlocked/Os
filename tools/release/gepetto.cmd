@echo off
setlocal EnableExtensions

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
rem   * the entry: verb `mcp` goes to the current release's gepetto-mcp.cmd
rem     with the verb removed; every other verb goes to its gepetto.cmd as is.
rem
rem STDOUT belongs to the MCP client's JSON-RPC stream: this file prints
rem nothing, on any path. Exit codes are the release wrapper's, unchanged.
rem ---------------------------------------------------------------------------

set "GEPETTO_INSTANCE_DIR=%~dp0instance"

if /i [%1]==[mcp] goto :mcp
call "%~dp0current\Gepetto\bin\gepetto.cmd" %*
exit /b %ERRORLEVEL%

:mcp
rem Everything after the verb, as typed: the first `mcp` is cut from %*.
set "GEPETTO_FORWARD_ARGS=%*"
call set "GEPETTO_FORWARD_ARGS=%%GEPETTO_FORWARD_ARGS:*mcp=%%"
rem Expanded when this line is read, then cleared, so the child never sees it.
set "GEPETTO_FORWARD_ARGS=" & call "%~dp0current\Gepetto\bin\gepetto-mcp.cmd" %GEPETTO_FORWARD_ARGS%
exit /b %ERRORLEVEL%
