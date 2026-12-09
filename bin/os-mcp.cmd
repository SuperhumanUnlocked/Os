@echo off
setlocal EnableExtensions

rem ---------------------------------------------------------------------------
rem Release-level MCP entry -- <release>\bin\os-mcp.cmd (BL-205) -- for the
rem file-service MCP stdio adapter.
rem
rem The start logic of the adapter for this release. It names the release's
rem values literally: in M1 the package `Gepetto`, its GEPETTO_ROOT and
rem `-m Gepetto.EC.file_service.adapters.mcp_adapter`. Release-level `bin/*`
rem is a product declarer, so these literals are never assembled.
rem
rem Callers: `<ProdRoot>\os.cmd mcp` and the pass-through
rem <release>\Gepetto\bin\gepetto-mcp.cmd (which names itself in OS_ENTRY_NAME).
rem Scope:    the adapter is UNMANAGED (P7/D6). This entry starts nothing,
rem           supervises nothing and reports nothing to the campaign. It
rem           resolves an address and execs. That is all.
rem Identity: ACCESS_CLIENT_ID is deliberately NOT set here. It is a per-client
rem           binding owned by the MCP client's own server config; baking one
rem           client's slot into the shared address would be a config-policy
rem           decision, which AC6(a) forbids (F2). The adapter already fails
rem           explicitly on stderr when it is unset.
rem
rem STDIO DISCIPLINE (F3). stdout belongs to the MCP client: it carries the
rem JSON-RPC stream and nothing else. This file therefore prints NOTHING to
rem stdout on any path -- no banner, no echo, no progress. Every AC6(a) failure
rem message below is explicitly redirected to stderr.
rem ---------------------------------------------------------------------------

rem The name a refusal is reported under: this entry's own, or the one the
rem pass-through that started it names. Read once and cleared at once, so no
rem child inherits it.
set "OS_ENTRY=os-mcp"
if defined OS_ENTRY_NAME set "OS_ENTRY=%OS_ENTRY_NAME%"
set "OS_ENTRY_NAME="

rem Release root = one level up from this file; correct from any CWD, any shell.
for %%I in ("%~dp0..") do set "GEPETTO_REPO=%%~fI"

rem Release binding (BL-195): the process runs from the PHYSICAL tree this file
rem lies in. Started as <ProdRoot>\current\bin\..., the textual root
rem keeps the `current` junction, and every later import would follow it to
rem whatever release it names after a switch. So the directory of this file is
rem walked up first; only if a component is a reparse point (attribute `l`)
rem does Windows PowerShell resolve every junction and directory symlink on
rem it. A path without one -- a dev checkout, a releases\<id> path -- is used
rem exactly as before, at no cost. A resolution that fails refuses (exit 2):
rem the textual root is never the fallback.
set "GEPETTO_WALK=%~dp0."
set "GEPETTO_LINKED="
set "GEPETTO_DEPTH=0"
:gepetto_walk
set /a GEPETTO_DEPTH+=1
if %GEPETTO_DEPTH% gtr 128 goto :gepetto_unresolved
for %%I in ("%GEPETTO_WALK%") do set "GEPETTO_ATTR=-%%~aI"
if not "%GEPETTO_ATTR%"=="%GEPETTO_ATTR:l=%" set "GEPETTO_LINKED=1"
for %%I in ("%GEPETTO_WALK%\..") do set "GEPETTO_UP=%%~fI"
if not defined GEPETTO_LINKED if /i not "%GEPETTO_UP%"=="%GEPETTO_WALK%" (
    set "GEPETTO_WALK=%GEPETTO_UP%"
    goto :gepetto_walk
)
if not defined GEPETTO_LINKED goto :gepetto_bound
rem One query, stdin from NUL (stdin may be a client's stream) and its stdout
rem captured: the only thing it prints is the resolved directory. A link is a
rem junction or a directory symlink; any other reparse point (a cloud file)
rem is an ordinary directory. Every failure prints nothing to stdout.
set "GEPETTO_LINK_PATH=%~dp0."
set "GEPETTO_RESOLVER=$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';try{$p=[IO.Path]::GetFullPath($env:GEPETTO_LINK_PATH).TrimEnd('\');for($n=0;;$n++){if($n -ge 64){throw 'more than 64 links on the path'};$parts=$p.Split('\');$q=$parts[0];$hit=$false;for($i=1;$i -lt $parts.Count;$i++){$q=$q+'\'+$parts[$i];$d=[IO.DirectoryInfo]$q;if(-not $d.Exists){throw ('not a directory: '+$q)};if($d.LinkType -eq 'Junction' -or $d.LinkType -eq 'SymbolicLink'){$t=@($d.Target)[0];if(-not $t){throw ('unreadable link: '+$q)};if(-not [IO.Path]::IsPathRooted($t)){$t=[IO.Path]::Combine($d.Parent.FullName,$t)};$t=[IO.Path]::GetFullPath($t).TrimEnd('\');if($t -notmatch '^[A-Za-z]:(\\|$)'){throw ('link target is not a drive path: '+$q+' -> '+$t)};$p=$t+$p.Substring($q.Length);$hit=$true;break}};if(-not $hit){break}};[Console]::Out.Write($p)}catch{[Console]::Error.WriteLine('resolution failed: '+$_.Exception.Message);exit 1}"
set "GEPETTO_BIN="
for /f "usebackq delims=" %%P in (`%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoLogo -NoProfile -NonInteractive -Command iex $env:GEPETTO_RESOLVER ^<NUL`) do set "GEPETTO_BIN=%%P"
if not defined GEPETTO_BIN goto :gepetto_unresolved
for %%I in ("%GEPETTO_BIN%\..") do set "GEPETTO_REPO=%%~fI"
goto :gepetto_bound
:gepetto_unresolved
>&2 echo %OS_ENTRY%: cannot resolve the physical directory of this entry.
>&2 echo   resolved from entry: "%~f0"
>&2 echo   a junction or directory symlink on that path could not be resolved; the
>&2 echo   textual path is never used instead, because it would follow the link.
exit /b 2
:gepetto_bound
rem Internal only; the child has no consumer for them and must not inherit them.
for %%V in (WALK LINKED DEPTH ATTR UP LINK_PATH RESOLVER BIN) do set "GEPETTO_%%V="

rem AC6(a).1 -- repo root resolvable.
if not exist "%GEPETTO_REPO%\pyproject.toml" (
    >&2 echo %OS_ENTRY%: cannot resolve the Gepetto repository root.
    >&2 echo   expected root marker: "%GEPETTO_REPO%\pyproject.toml"
    >&2 echo   resolved from entry: "%~f0"
    >&2 echo   the entry must stay at ^<release^>\bin\ -- moving or copying it
    >&2 echo   elsewhere breaks the only thing it knows about its own location.
    exit /b 2
)

set "GEPETTO_PYTHON=%GEPETTO_REPO%\.venv\Scripts\python.exe"

rem AC6(a).2 -- interpreter exists.
if not exist "%GEPETTO_PYTHON%" (
    >&2 echo %OS_ENTRY%: the Gepetto interpreter is missing.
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
    >&2 echo %OS_ENTRY%: the Gepetto interpreter path is a directory, not an executable.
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
rem Internal only; the child has no consumer for them and must not inherit them.
set "GEPETTO_REPO="
set "OS_ENTRY="
rem No bytecode is written: a release root is sealed, and a
rem dev checkout gains nothing from a second, unsealed copy of it.
set "PYTHONDONTWRITEBYTECODE=1"
rem -P: `-m` puts the CWD ahead of PYTHONPATH, so a CWD holding a Gepetto
rem package would otherwise run instead of this root's code.
"%GEPETTO_PYTHON%" -P -m Gepetto.EC.file_service.adapters.mcp_adapter %*
exit /b %ERRORLEVEL%
