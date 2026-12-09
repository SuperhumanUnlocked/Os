@echo off
setlocal EnableExtensions

rem ---------------------------------------------------------------------------
rem Gepetto MCP entry -- <repo>\Gepetto\bin\gepetto-mcp.cmd (D1/D7).
rem
rem BL-205: a pass-through. The start logic lives in the release-level entry
rem <repo>\bin\os-mcp.cmd, which this file hands every argument to as typed;
rem its exit code is this file's. The address stays for every caller of it:
rem MCP client configs, <ProdRoot>\gepetto.cmd and the way back to a release
rem that predates the release-level entries. It names itself to the entry
rem (OS_ENTRY_NAME), so a refusal still reads "gepetto-mcp: ...". It prints nothing
rem on stdout on any path: that stream may belong to an MCP client.
rem
rem No `call`: it would double carets and expand percent signs twice.
rem Without it control passes to the entry for good; the entry's exit code is
rem the process's. A missing entry is refused (exit 2) before anything runs.
rem ---------------------------------------------------------------------------

for %%I in ("%~dp0..\..\bin\os-mcp.cmd") do set "GEPETTO_ENTRY=%%~fI"
if not exist "%GEPETTO_ENTRY%" (
    >&2 echo gepetto-mcp: the release-level entry is missing: "%GEPETTO_ENTRY%"
    exit /b 2
)
set "OS_ENTRY_NAME=gepetto-mcp"
set "GEPETTO_ENTRY=" & "%GEPETTO_ENTRY%" %*
exit /b %ERRORLEVEL%
