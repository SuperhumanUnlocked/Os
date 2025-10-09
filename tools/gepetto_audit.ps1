<# 
  gepetto_audit.ps1
  -----------------
  Diagnose-Skript für die Gepetto-Ordnerstruktur unter D:\ai
  - Prüft Binaries, Configs, Skriptpfade, Trust-Policy-Level, RAG-Theater-Ordner
  - Schreibt Report in die Konsole und zusätzlich als Datei nach D:\ai\logs\audit\
#>

[CmdletBinding()]
param(
  [string]$Root = "D:\ai",
  [int]$ShowFileLines = 6
)

# ------------------------
# Helper: Accumulator
# ------------------------
$lines = New-Object System.Collections.Generic.List[string]
function Add-Line {
  param([string]$Text)
  $script:lines.Add($Text)
}

# ------------------------
# Helper: Safe JSON parse
# ------------------------
function Read-JsonSafe {
  param([string]$Path)
  if (-not (Test-Path $Path)) {
    return @{ Ok = $false; Error = "File not found"; Obj = $null }
  }
  try {
    $txt = Get-Content -Raw -LiteralPath $Path -Encoding UTF8
    $obj = $txt | ConvertFrom-Json -ErrorAction Stop
    return @{ Ok = $true; Error = $null; Obj = $obj }
  }
  catch {
    return @{ Ok = $false; Error = $_.Exception.Message; Obj = $null }
  }
}

# ------------------------
# Helper: File SHA256
# ------------------------
function Get-FileSha256 {
  param([string]$Path)
  if (-not (Test-Path $Path)) { return "" }
  try {
    return (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash
  }
  catch { return "" }
}

# ------------------------
# Helper: Head of file
# ------------------------
function Get-FirstLines {
  param([string]$Path, [int]$Lines = 6)
  if (-not (Test-Path $Path)) { return @() }
  try {
    return Get-Content -LiteralPath $Path -TotalCount $Lines
  }
  catch { return @() }
}

# ------------------------
# Paths
# ------------------------
$GatewayDir = Join-Path $Root "gateway"
$ToolsDir   = Join-Path $Root "tools"
$LogsDir    = Join-Path $Root "logs\audit"
$SecConfig  = Join-Path $GatewayDir "security_config.json"
$TrustPol   = Join-Path $GatewayDir "trust_policy.json"

$StartPs1        = Join-Path $Root "start.ps1"
$StartSystemPs1  = Join-Path $Root "start_system.ps1"
$RagTheaterDir   = Join-Path $Root "rag_theater"

# ------------------------
# Report header
# ------------------------
Add-Line "=== Gepetto Diagnostics ==="
Add-Line ("Root........: {0}" -f $Root)
Add-Line ("GatewayDir..: {0}" -f $GatewayDir)
Add-Line ""

# ------------------------
# [0] Binaries on PATH
# ------------------------
Add-Line "[0] Binaries on PATH"
function Try-PathOf($name) {
  try {
    $c = Get-Command $name -ErrorAction Stop
    return ($c | Select-Object -First 1).Source
  } catch { return $null }
}
$pyPath  = Try-PathOf "python"
$pwsh    = Try-PathOf "powershell.exe"
Add-Line ("python  -> {0}" -f ($pyPath  ? $pyPath  : "<not found>"))
Add-Line ("pwsh    -> {0}" -f ($pwsh    ? $pwsh    : "<not found>"))
Add-Line ""

# ------------------------
# [1] Config files
# ------------------------
Add-Line "[1] Config files"
Add-Line ("config -> {0}" -f $SecConfig)
Add-Line ("policy -> {0}" -f $TrustPol)
Add-Line ""

# ------------------------
# [2] Effective script paths from security_config.json
# ------------------------
Add-Line "[2] Effective script paths from security_config.json"
$cfg = Read-JsonSafe -Path $SecConfig
if (-not $cfg.Ok) {
  Add-Line ("CONFIG ERROR: {0}" -f $cfg.Error)
} else {
  $aiStart = $cfg.Obj.ai_start_script
  $aiDebug = $cfg.Obj.ai_debug_script
  Add-Line ("ai_start_script : {0}" -f $aiStart)
  Add-Line ("ai_debug_script : {0}" -f $aiDebug)
  if ($aiStart -and $aiDebug -and ($aiStart -eq $aiDebug)) {
    Add-Line "CONFIG WARNING: start and debug paths are IDENTICAL."
  }

  foreach ($label in @("FULL script","DEBUG script")) {
    $p = if ($label -eq "FULL script") { $aiStart } else { $aiDebug }
    Add-Line ""
    Add-Line ("[{0}] {1}" -f $label, $p)
    if ($p -and (Test-Path $p)) {
      $fi = Get-Item -LiteralPath $p
      Add-Line ""
      Add-Line ($fi | Format-List FullName,Length,LastWriteTime | Out-String).TrimEnd()
      Add-Line ""
      Add-Line "First lines:"
      $head = Get-FirstLines -Path $p -Lines $ShowFileLines
      foreach ($ln in $head) { Add-Line ("  {0}" -f $ln) }
      Add-Line ""
      Add-Line "SHA256:"
      Add-Line ""
      Add-Line (Get-FileSha256 -Path $p)
      Add-Line ""
    } else {
      Add-Line "  (not found)"
    }
  }
}
Add-Line ""

# ------------------------
# [3] Scan start_system.ps1 for debug chaining
# ------------------------
Add-Line "[3] Scan start.ps1 / start_system.ps1"
function Show-Scan {
  param([string]$Path)
  if (-not (Test-Path $Path)) { return }
  $lines = Get-Content -LiteralPath $Path -Encoding UTF8
  $hits = @()
  for ($i=0; $i -lt [Math]::Min($lines.Count, 50); $i++) {
    $line = $lines[$i]
    if ($line -match "Debug" -or $line -match "Gepetto" -or $line -match "Write-Host") {
      $hits += ("  Line {0}: {1}" -f ($i+1), $line)
    }
  }
  if ($hits.Count -gt 0) {
    Add-Line ("File: {0}" -f $Path)
    foreach ($h in $hits) { Add-Line $h }
  }
}
if (Test-Path $StartPs1)       { Show-Scan -Path $StartPs1 }
if (Test-Path $StartSystemPs1) { Show-Scan -Path $StartSystemPs1 }
Add-Line ""

# ------------------------
# [4] Search for security_gateway.py duplicates
# ------------------------
Add-Line "[4] Search for security_gateway.py duplicates"
$gwMatches = @()
if (Test-Path $GatewayDir) {
  $gwMatches = Get-ChildItem -LiteralPath $GatewayDir -Filter "security_gateway.py" -Recurse -File -ErrorAction SilentlyContinue
}
if ($gwMatches.Count -le 0) {
  Add-Line "No gateway file found."
} elseif ($gwMatches.Count -eq 1) {
  Add-Line "Single gateway file:"
  Add-Line ""
  Add-Line ($gwMatches | Select-Object FullName, LastWriteTime | Format-Table -AutoSize | Out-String).TrimEnd()
} else {
  Add-Line "Multiple gateway files:"
  Add-Line ""
  Add-Line ($gwMatches | Select-Object FullName, LastWriteTime | Format-Table -AutoSize | Out-String).TrimEnd()
}
Add-Line ""

# ------------------------
# [5] Trust policy keys present
# ------------------------
Add-Line "[5] Trust policy keys present"
$pol = Read-JsonSafe -Path $TrustPol
if ($pol.Ok -and $pol.Obj) {
  # Versuch: Keys wie "1","2","3","4","5"
  $levels = @()
  try {
    $levels = $pol.Obj.PSObject.Properties | ForEach-Object { $_.Name }
  } catch { $levels = @() }
  Add-Line ("present: {0}" -f (($levels | Sort-Object) -join ", "))
  foreach ($need in @("1","2","3","4","5")) {
    if ($levels -notcontains $need) { Add-Line ("  - missing level {0}" -f $need) }
  }
} else {
  Add-Line ("POLICY ERROR: {0}" -f $pol.Error)
}
Add-Line ""

# ------------------------
# [6] RAG Theater quick scan
# ------------------------
Add-Line "[6] RAG Theater (quick scan)"
if (Test-Path $RagTheaterDir) {
  $raw    = Join-Path $RagTheaterDir "data\raw"
  $stage  = Join-Path $RagTheaterDir "data\stage"
  $chunks = Join-Path $RagTheaterDir "data\chunks"

  foreach ($p in @($raw, $stage, $chunks)) {
    if (Test-Path $p) {
      $cnt = (Get-ChildItem -LiteralPath $p -File -Recurse -ErrorAction SilentlyContinue | Measure-Object).Count
      Add-Line ("{0} -> {1} files" -f $p, $cnt)
    } else {
      Add-Line ("{0} -> (not found)" -f $p)
    }
  }

  $catalog = Join-Path $chunks "catalog.json"
  if (Test-Path $catalog) {
    try {
      $cat = Get-Content -Raw -LiteralPath $catalog -Encoding UTF8 | ConvertFrom-Json
      $c = if ($cat) { $cat.Count } else { 0 }
      Add-Line ("catalog.json entries: {0}" -f $c)
    } catch {
      Add-Line ("catalog.json parse error: {0}" -f $_.Exception.Message)
    }
  } else {
    Add-Line "catalog.json: (not found)"
  }
} else {
  Add-Line ("{0} -> (RAG theater dir not found)" -f $RagTheaterDir)
}
Add-Line ""

# ------------------------
# Emit + save
# ------------------------
$report = ($lines -join "`r`n")
Write-Host $report

try {
  $null = New-Item -ItemType Directory -Force -Path $LogsDir -ErrorAction SilentlyContinue
  $stamp = Get-Date -Format "yyyyMMdd_HHmmss"
  $outFile = Join-Path $LogsDir ("audit_{0}.txt" -f $stamp)
  $report | Out-File -LiteralPath $outFile -Encoding UTF8
  Write-Host ""
  Write-Host ("[Saved] {0}" -f $outFile)
} catch {
  Write-Warning ("Could not save report: {0}" -f $_.Exception.Message)
}
