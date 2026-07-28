# ---
# Header_Standard: "V1.4"
# Title: "E3 Gate Runner"
# DocType: "Code"
# CodeType: "Script"
# System: "E3"
# Component: "E3.Llmac.GateRunner"
# FilePath: "tools/e3-gates.ps1"
# Layer: "Tooling"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Runs one, several or all LLMAC test gates, or the gates affected by a changed-file
#   list. Every path comes from tests/e3/gates.py; this script holds no mapping of its own.
# Version: "0.1.0"
# DocID: "2b7f1e94c05a8d36b2e0f7a41d95c83e6a0b2d4f8c1e7a93b5d0f286c4a19e0d"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

<#
.SYNOPSIS
  Run LLMAC test gates from the canonical mapping.
.EXAMPLE
  .\tools\e3-gates.ps1 -Gate CONTRACT
  .\tools\e3-gates.ps1 -Gate CONTRACT,WORKFLOW
  .\tools\e3-gates.ps1 -All
  .\tools\e3-gates.ps1 -Changed Gepetto/E3/llmac/contracts/profile_v1.py
  .\tools\e3-gates.ps1 -All -BaseTemp D:\Temp\pytest-gepetto     # elevated operator only
#>
[CmdletBinding()]
param(
    [ValidateSet('CORE', 'RUNTIME', 'CONTRACT', 'WORKFLOW', 'LEGACY', 'STAGE_CLOSE')]
    [string[]] $Gate = @(),
    [switch] $All,
    [string[]] $Changed = @(),
    [string] $BaseTemp = 'D:\Temp\pytest-scoped',
    [switch] $CollectOnly,
    [string[]] $PytestArgs = @('-q')
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$mapping = Join-Path $repo 'tests\e3\gates.py'
$env:PYTHONPATH = $repo

function Invoke-Mapping {
    param([string[]] $MappingArgs)
    Push-Location $repo
    try {
        $out = & uv run --locked python $mapping @MappingArgs
        if ($LASTEXITCODE -ne 0) { throw "gate mapping failed: $out" }
        return @($out | Where-Object { $_ -and $_.Trim() })
    }
    finally { Pop-Location }
}

# Resolve the gate selection, then the paths — both from the one mapping.
if ($Changed.Count -gt 0) {
    $args = @(); foreach ($c in $Changed) { $args += @('--changed', $c) }
    $names = @((Invoke-Mapping $args) -split '\s+' | Where-Object { $_ })
    if (-not $names) { Write-Host 'no LLMAC gate affected by the changed files'; exit 0 }
    Write-Host "affected gates: $($names -join ', ')"
    $sel = @(); foreach ($n in $names) { $sel += @('--gate', $n) }
}
elseif ($All -or $Gate.Count -eq 0) {
    $sel = @('--all')
}
else {
    $sel = @(); foreach ($g in $Gate) { $sel += @('--gate', $g) }
}

# Re-wrapped: PowerShell unrolls a one-element array on return, and splatting the
# resulting string passes it one character at a time.
$paths = @(Invoke-Mapping $sel)
if (-not $paths) { Write-Host 'no test paths selected'; exit 0 }

# The basetemp is a privilege boundary: pytest-gepetto is the elevated operator's alone.
if (Test-Path $BaseTemp) { Remove-Item -Recurse -Force $BaseTemp -ErrorAction Stop }

$flags = @($PytestArgs)
if ($CollectOnly) { $flags += '--collect-only' }

Push-Location $repo
try {
    & uv run --locked python -m pytest @paths @flags "--basetemp=$BaseTemp"
    exit $LASTEXITCODE
}
finally { Pop-Location }
