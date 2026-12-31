# PL-only companion to the existing cutover. No switch, service action or store transfer.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$ProdRoot,
    [Parameter(Mandatory)][ValidateSet('current','previous')][string]$Pointer,
    [Parameter(Mandatory)][string]$ReleaseId,
    [Parameter(Mandatory)][string]$Target,
    [Parameter(Mandatory)][string]$Archive,
    [Parameter(Mandatory)][string]$Digest,
    [Parameter(Mandatory)][string]$Payload,
    [Parameter(Mandatory)][string]$Bundle,
    [switch]$Live, [switch]$Retain, [switch]$PrepareLegacy
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'release-common.ps1')
$prod = Assert-ProdRootArgument $ProdRoot
$script:Uv = Resolve-Tool 'uv'
$current = Get-ReleaseJunction $prod 'current'
$id = Get-ReleaseJunction $prod $Pointer
if (-not $id -or $id -cne $ReleaseId -or ($Live -and $Pointer -ne 'current')) { throw 'wrong return target' }
$problem = Get-CutoverTargetProblem $prod $id $current -SwitchBack:($Pointer -eq 'previous')
if ($problem) { throw $problem }
$state = Get-StateRoot $prod
$problem = if ($Pointer -eq 'previous') {
    Get-StandaloneTargetProblem $prod $id
} else {
    Get-GenerationProblem $state (Join-Path $prod "releases\$id")
}
if ($problem) { throw $problem }
[void](Assert-CutoverPreconditions $prod $id)
$root = Get-ToolRoot
$options = @()
if ($Live) { $options += '--live' }
if ($Retain) { $options += '--retain' }
if ($PrepareLegacy) { $options += '--prepare-legacy' }
Push-Location $root
try {
    & (Join-Path $root '.venv\Scripts\python.exe') -B -m os_organism.E3.devtools.release_return --host (Join-Path $prod "releases\$id") --state $state --archive $Archive --digest $Digest --payload $Payload --bundle $Bundle --target $Target @options
    if ($LASTEXITCODE -ne 0 -or (Get-ReleaseJunction $prod $Pointer) -cne $id) { throw 'Device return unverified' }
} finally {
    Pop-Location
}
