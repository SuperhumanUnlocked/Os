<#
.SYNOPSIS
    Delegates unchanged arguments to a verified DevInfra revision.
.DESCRIPTION
    Common-dir run binding wins over activation. Only committed, verified
    export bytes execute; discovery never executes the mutable tool checkout.
    Omitted CanonicalPython defaults to the product root's .venv interpreter.
#>

param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('status', 'selfcheck', 'preflight', 'assign', 'sync', 'integrate',
                 'prepare', 'verify', 'abort', 'release', 'retire', 'park', 'recover')]
    [string]$Command,

    
    [Parameter(Position = 1)]
    [ValidateSet('lock', 'resume', 'abort', 'prepare', 'finalize',
                 'start', 'continue', 'elevated')]
    [string]$Action,

    [string]$RepoRoot = '.',

    
    [string]$Branch,

    
    [string]$NewBranch,

    [string]$CanonicalPython,
    [string]$MasterRef = 'master',
    [string]$Remote = 'origin',
    [string]$EvidencePlanPath,
    [string]$EvidenceBundlePath,
    [string]$OutputRoot,
    [string]$ExecutionOwner,

    
    [string]$RunId,

    
    [switch]$Fetch,

    
    [switch]$Apply
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

function Stop-Launcher {
    param([string]$Reason)
    Write-Host ("[BLOCK] " + $Reason)
    Write-Host 'RESULT=BLOCKED'
    Write-Host 'EXIT_CODE=2'
    Write-Host ('RUN_ID=run:' + [guid]::NewGuid().ToString('N'))
    Write-Host 'RECEIPT_PATH='
    exit 2
}

# This executed host check is also the product dependency declaration anchor.
if ($PSVersionTable.PSVersion.Major -lt 7) {
    Stop-Launcher 'POWERSHELL_FLOOR: PowerShell 7 or newer is required'
}

function Invoke-BindingProbe {
    param([string]$FilePath, [string[]]$Arguments, [int]$Seconds = 120)
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $FilePath
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = [Text.Encoding]::UTF8
    $info.StandardErrorEncoding = [Text.Encoding]::UTF8
    # Ambient Git routing must not choose the config/verifier before validation.
    foreach ($key in @($info.EnvironmentVariables.Keys)) {
        if ([string]$key -like 'GIT_*') { $info.EnvironmentVariables.Remove([string]$key) }
    }
    if ($null -ne $info.PSObject.Properties['ArgumentList']) {
        foreach ($arg in $Arguments) { $info.ArgumentList.Add($arg) }
    } else {
        $quoted = foreach ($arg in $Arguments) {
            if ($arg -ne '' -and $arg -notmatch '[\s"]') { $arg; continue }
            $escaped = [regex]::Replace($arg, '(\\*)"', '$1$1\"')
            $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
            '"' + $escaped + '"'
        }
        $info.Arguments = $quoted -join ' '
    }
    $process = [Diagnostics.Process]::new()
    $process.StartInfo = $info
    try {
        [void]$process.Start()
        $out = $process.StandardOutput.ReadToEndAsync()
        $err = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit($Seconds * 1000)) {
            try { $process.Kill($true) } catch { }
            throw 'BINDING_PROBE_TIMEOUT: bootstrap child exceeded its declared bound'
        }
        if (-not ($out.Wait(1000) -and $err.Wait(1000))) {
            throw 'BINDING_PROBE_PIPE_TIMEOUT: inherited pipe did not close'
        }
        return [pscustomobject]@{ Code = $process.ExitCode; Text = $out.Result.Trim(); Error = $err.Result.Trim() }
    } catch {
        return [pscustomobject]@{ Code = 2; Text = ''; Error = $_.Exception.Message }
    } finally { $process.Dispose() }
}

function Invoke-ExportSelection {
    param([string]$Python, [string]$Common, [string]$ProductRoot)
    # Only Git-verified verifier bytes may run before full export validation.
    $bootstrap = @'
import json, os, pathlib, re, stat, subprocess, sys
try:
    common=pathlib.Path(sys.argv[1]).resolve()
    product=pathlib.Path(sys.argv[2]).resolve()
    env={k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
    def git(root,*args):
        return subprocess.run(["git","--no-replace-objects","-C",str(root),*args],env=env,capture_output=True,timeout=120)
    def config(key):
        result=git(product,"config","--no-includes","--file",str(common/"config"),"-z","--get-all",key)
        if result.returncode==1: return None
        if result.returncode: raise ValueError("CONFIG_INVALID")
        values=result.stdout.rstrip(b"\0").split(b"\0")
        if len(values)!=1 or not values[0]: raise ValueError("CONFIG_AMBIGUOUS")
        return values[0].decode("utf-8")
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result: raise ValueError("duplicate control-state key: "+key)
            result[key]=value
        return result
    state=common/"gepetto-run-state.json"
    if state.exists() or state.is_symlink():
        try:
            value=json.loads(state.read_text(encoding="utf-8"),object_pairs_hook=unique)
        except Exception as error:
            raise ValueError("control state is unreadable/corrupt: "+str(error))
        if not isinstance(value,dict): raise ValueError("control state is unreadable/corrupt")
        binding=value.get("devinfra")
        if not isinstance(binding,dict): raise ValueError("RUN_BINDING_MISSING")
        source=binding.get("source_root"); sha=binding.get("revision")
    else:
        source=config("gepetto.devinfraRoot"); sha=config("gepetto.devinfraRevision")
        if not source or not sha: raise ValueError("ACTIVATION_UNCONFIGURED")
    if not isinstance(source,str) or not pathlib.Path(source).is_absolute(): raise ValueError("SOURCE_ROOT_REQUIRED")
    if not isinstance(sha,str) or not re.fullmatch(r"[0-9a-f]{40}",sha): raise ValueError("RUN_BINDING_INVALID")
    # D-16 (BL-205): the DevInfra package is the bound revision's own -- exactly one
    # of os_devinfra/ and gepetto_devinfra/ with __init__.py; anything else refuses.
    listed=git(source,"ls-tree","-z","--name-only",sha,"--","os_devinfra/__init__.py","gepetto_devinfra/__init__.py")
    if listed.returncode: raise ValueError("RUN_BINDING_INVALID: bound revision unreadable")
    found=sorted(name.decode("utf-8").split("/")[0] for name in listed.stdout.split(b"\0") if name)
    # Same refusal as revisions.package_layout; restated here because this probe runs
    # before the export's own revisions.py is verified and so cannot import it.
    if len(found)!=1: raise ValueError("EXPORT_LAYOUT_INVALID: exactly one of os_devinfra/__init__.py and gepetto_devinfra/__init__.py required, found "+(" and ".join(name for name in ("os_devinfra","gepetto_devinfra") if name in found) or "neither"))
    namespace=found[0]
    verifier=common/"gepetto-devinfra"/sha/namespace/"revisions.py"
    for path in (verifier,*verifier.parents):
        if path==common.parent: break
        if path.is_symlink() or path.is_junction(): raise ValueError("EXPORT_CONTENT_MISMATCH: linked verifier path")
    if not verifier.is_file() or not stat.S_ISREG(verifier.lstat().st_mode): raise ValueError("EXPORT_MISSING: verifier")
    raw=git(source,"show",sha+":"+namespace+"/revisions.py")
    if raw.returncode or verifier.read_bytes()!=raw.stdout: raise ValueError("EXPORT_CONTENT_MISMATCH: verifier differs from Git")
    child=subprocess.run([sys.executable,"-I","-B",str(verifier),"resolve","--repo-root",str(product)],env=env,capture_output=True,text=True,timeout=240)
    sys.stdout.write(child.stdout); sys.stderr.write(child.stderr)
    raise SystemExit(child.returncode)
except Exception as error:
    print("BLOCK: RUN_BOUND_EXPORT_REFUSED: "+str(error),file=sys.stderr)
    raise SystemExit(2)
'@
    $result = Invoke-BindingProbe -FilePath $Python -Arguments @('-I', '-B', '-c', $bootstrap, $Common, $ProductRoot) -Seconds 300
    if ($result.Code -eq 0) {
        try {
            $payload = ConvertFrom-Json -InputObject $result.Text -ErrorAction Stop
            if ($null -eq $payload -or $null -eq $payload.PSObject.Properties['export'] -or
                $payload.export -isnot [string] -or -not [IO.Path]::IsPathRooted($payload.export)) {
                throw 'missing absolute export path'
            }
        } catch {
            return [pscustomobject]@{ Code = 2; Text = ''; Error = 'BINDING_PROBE_INVALID: verifier returned no valid export selection' }
        }
    }
    return $result
}

try {
    $productRoot = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($RepoRoot)
    if (-not $PSBoundParameters.ContainsKey('CanonicalPython')) {
        $CanonicalPython = Join-Path $productRoot '.venv/Scripts/python.exe'
    }
    if (-not $CanonicalPython -or -not (Test-Path -LiteralPath $CanonicalPython -PathType Leaf)) {
        Stop-Launcher 'CANONICAL_PYTHON_REQUIRED: product interpreter missing; pass -CanonicalPython'
    }
    $commonProbe = Invoke-BindingProbe -FilePath git -Arguments @('-C', $productRoot, 'rev-parse', '--path-format=absolute', '--git-common-dir')
    if ($commonProbe.Code -ne 0) { Stop-Launcher ('PRODUCT_ROOT_INVALID: ' + $commonProbe.Error) }
    $probe = Invoke-ExportSelection -Python $CanonicalPython -Common $commonProbe.Text -ProductRoot $productRoot
    if ($probe.Code -ne 0) { Stop-Launcher ('RUN_BOUND_EXPORT_REFUSED: ' + $probe.Error) }
    $selected = ConvertFrom-Json -InputObject $probe.Text
    $entrypoint = Join-Path $selected.export 'tools/dev-lanes.ps1'
    if (-not (Test-Path -LiteralPath $entrypoint -PathType Leaf)) {
        Stop-Launcher 'EXPORT_ENTRYPOINT_MISSING: verified revision has no requested entrypoint'
    }
    $PSBoundParameters['CanonicalPython'] = $CanonicalPython
    if (-not $PSBoundParameters.ContainsKey('RepoRoot')) { $PSBoundParameters['RepoRoot'] = $RepoRoot }
    & $entrypoint @PSBoundParameters
    exit $LASTEXITCODE
} catch {
    Stop-Launcher ('VERIFIED_DISPATCH_REFUSED: ' + $_.Exception.Message)
}
