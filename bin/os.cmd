@echo off
setlocal EnableExtensions

rem ---------------------------------------------------------------------------
rem Release-level operator entry -- <release>\bin\os.cmd (BL-205).
rem
rem The start logic of a release. Each release carries its own entries at its
rem root and they name that release's values literally: from M2 on the package
rem `os_organism`, its OS_ORGANISM_ROOT and `-m os_organism.EC.bootstrap`. The release
rem tools' evidence derivation reads these literals (release-level `bin/*` is
rem a product declarer), so they are never assembled from a variable.
rem
rem Callers: <ProdRoot>\os.cmd (tools\release\os.cmd) and the operator. A
rem caller may name itself in OS_ENTRY_NAME so a refusal still reads as the
rem entry the operator typed (the package-level pass-throughs of M1 are gone).
rem Contract: this entry adds no verbs of its own (F4). Everything after the
rem entry name is forwarded verbatim to the lifecycle CLI, and its exit code
rem is returned unchanged. No lifecycle decision is taken here.
rem
rem AC6(a) is the ONLY decision this file owns: is the entry mechanically
rem usable -- release root resolvable, interpreter present and executable. No
rem lifecycle and no config policy is decided here (F2).
rem ---------------------------------------------------------------------------

rem The name a refusal is reported under: this entry's own, or the one the
rem caller that started it names. Read once and cleared at once, so no
rem child inherits it.
set "OS_ENTRY=os"
if defined OS_ENTRY_NAME set "OS_ENTRY=%OS_ENTRY_NAME%"
set "OS_ENTRY_NAME="

rem Release root = one level up from this file. %~dp0 is absolute and ends in a
rem backslash, so the entry is correct from any CWD and any shell; %%~fI
rem normalises the .. away so messages name a real path.
for %%I in ("%~dp0..") do set "OS_ORGANISM_REPO=%%~fI"

rem Release binding (BL-195): the process runs from the PHYSICAL tree this file
rem lies in. Started as <ProdRoot>\current\bin\..., the textual root
rem keeps the `current` junction, and every later import would follow it to
rem whatever release it names after a switch. So the directory of this file is
rem walked up first; only if a component is a reparse point (attribute `l`)
rem does Windows PowerShell resolve every junction and directory symlink on
rem it. A path without one -- a dev checkout, a releases\<id> path -- is used
rem exactly as before, at no cost. A resolution that fails refuses (exit 2):
rem the textual root is never the fallback.
set "OS_ORGANISM_WALK=%~dp0."
set "OS_ORGANISM_LINKED="
set "OS_ORGANISM_DEPTH=0"
:os_organism_walk
set /a OS_ORGANISM_DEPTH+=1
if %OS_ORGANISM_DEPTH% gtr 128 goto :os_organism_unresolved
for %%I in ("%OS_ORGANISM_WALK%") do set "OS_ORGANISM_ATTR=-%%~aI"
if not "%OS_ORGANISM_ATTR%"=="%OS_ORGANISM_ATTR:l=%" set "OS_ORGANISM_LINKED=1"
for %%I in ("%OS_ORGANISM_WALK%\..") do set "OS_ORGANISM_UP=%%~fI"
if not defined OS_ORGANISM_LINKED if /i not "%OS_ORGANISM_UP%"=="%OS_ORGANISM_WALK%" (
    set "OS_ORGANISM_WALK=%OS_ORGANISM_UP%"
    goto :os_organism_walk
)
if not defined OS_ORGANISM_LINKED goto :os_organism_bound
rem One query, stdin from NUL (stdin may be a client's stream) and its stdout
rem captured: the only thing it prints is the resolved directory. A link is a
rem junction or a directory symlink; any other reparse point (a cloud file)
rem is an ordinary directory. Every failure prints nothing to stdout.
set "OS_ORGANISM_LINK_PATH=%~dp0."
set "OS_ORGANISM_RESOLVER=$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';try{$p=[IO.Path]::GetFullPath($env:OS_ORGANISM_LINK_PATH).TrimEnd('\');for($n=0;;$n++){if($n -ge 64){throw 'more than 64 links on the path'};$parts=$p.Split('\');$q=$parts[0];$hit=$false;for($i=1;$i -lt $parts.Count;$i++){$q=$q+'\'+$parts[$i];$d=[IO.DirectoryInfo]$q;if(-not $d.Exists){throw ('not a directory: '+$q)};if($d.LinkType -eq 'Junction' -or $d.LinkType -eq 'SymbolicLink'){$t=@($d.Target)[0];if(-not $t){throw ('unreadable link: '+$q)};if(-not [IO.Path]::IsPathRooted($t)){$t=[IO.Path]::Combine($d.Parent.FullName,$t)};$t=[IO.Path]::GetFullPath($t).TrimEnd('\');if($t -notmatch '^[A-Za-z]:(\\|$)'){throw ('link target is not a drive path: '+$q+' -> '+$t)};$p=$t+$p.Substring($q.Length);$hit=$true;break}};if(-not $hit){break}};[Console]::Out.Write($p)}catch{[Console]::Error.WriteLine('resolution failed: '+$_.Exception.Message);exit 1}"
set "OS_ORGANISM_BIN="
for /f "usebackq delims=" %%P in (`%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoLogo -NoProfile -NonInteractive -Command iex $env:OS_ORGANISM_RESOLVER ^<NUL`) do set "OS_ORGANISM_BIN=%%P"
if not defined OS_ORGANISM_BIN goto :os_organism_unresolved
for %%I in ("%OS_ORGANISM_BIN%\..") do set "OS_ORGANISM_REPO=%%~fI"
goto :os_organism_bound
:os_organism_unresolved
>&2 echo %OS_ENTRY%: cannot resolve the physical directory of this entry.
>&2 echo   resolved from entry: "%~f0"
>&2 echo   a junction or directory symlink on that path could not be resolved; the
>&2 echo   textual path is never used instead, because it would follow the link.
exit /b 2
:os_organism_bound
rem Internal only; the child has no consumer for them and must not inherit them.
for %%V in (WALK LINKED DEPTH ATTR UP LINK_PATH RESOLVER BIN) do set "OS_ORGANISM_%%V="

rem AC6(a).1 -- repo root resolvable. pyproject.toml is the root marker: it is
rem tracked, it is unique to the root, and it is what makes os_organism.* importable.
if not exist "%OS_ORGANISM_REPO%\pyproject.toml" (
    >&2 echo %OS_ENTRY%: cannot resolve the Gepetto repository root.
    >&2 echo   expected root marker: "%OS_ORGANISM_REPO%\pyproject.toml"
    >&2 echo   resolved from entry: "%~f0"
    >&2 echo   the entry must stay at ^<release^>\bin\ -- moving or copying it
    >&2 echo   elsewhere breaks the only thing it knows about its own location.
    exit /b 2
)

set "OS_ORGANISM_PYTHON=%OS_ORGANISM_REPO%\.venv\Scripts\python.exe"

rem AC6(a).2 -- interpreter exists.
if not exist "%OS_ORGANISM_PYTHON%" (
    >&2 echo %OS_ENTRY%: the Gepetto interpreter is missing.
    >&2 echo   expected: "%OS_ORGANISM_PYTHON%"
    >&2 echo   the environment is not provisioned; create it from the repository root
    >&2 echo   with the project's uv-managed provisioning before starting Gepetto.
    exit /b 2
)

rem AC6(a).3 -- ...and is a file, not a directory. Asked of its attributes:
rem the trailing-backslash idiom (if exist "<path>\") also answers yes for a
rem FILE reached through a junction, which refused every start through
rem <ProdRoot>\current. %%~aI starts with "d" for a directory.
for %%I in ("%OS_ORGANISM_PYTHON%") do set "OS_ORGANISM_PYTHON_ATTR=%%~aI"
if /i "%OS_ORGANISM_PYTHON_ATTR:~0,1%"=="d" (
    >&2 echo %OS_ENTRY%: the Gepetto interpreter path is a directory, not an executable.
    >&2 echo   expected an executable file at: "%OS_ORGANISM_PYTHON%"
    exit /b 2
)
set "OS_ORGANISM_PYTHON_ATTR="

rem The entry is mechanically usable. Everything below is the lifecycle CLI's
rem decision, not the wrapper's.
rem PYTHONPATH is the REPO root: imports are `os_organism.<subpackage>`.
rem OS_ORGANISM_ROOT is the BUNDLE root, and they are NOT the same directory.
rem The config loader treats OS_ORGANISM_ROOT as an override for its marker walk
rem and requires `config\runtime.json` directly inside it (see
rem os_organism/config/FACT_SHEET.md). Exporting the repo root here makes the
rem loader raise: config fails to load, the logs directory falls back to a
rem relative path, and the resulting unwritable lock is reported to the
rem operator as a lock conflict.
set "PYTHONPATH=%OS_ORGANISM_REPO%"
set "OS_ORGANISM_ROOT=%OS_ORGANISM_REPO%\os_organism"
rem Internal only; the child has no consumer for them and must not inherit them.
set "OS_ORGANISM_REPO="
set "OS_ENTRY="
rem No bytecode is written: a release root is sealed, and a
rem dev checkout gains nothing from a second, unsealed copy of it.
set "PYTHONDONTWRITEBYTECODE=1"
rem -P: `-m` puts the CWD ahead of PYTHONPATH, so a CWD holding an os_organism
rem package would otherwise run instead of this root's code.
"%OS_ORGANISM_PYTHON%" -P -m os_organism.EC.bootstrap %*
exit /b %ERRORLEVEL%
