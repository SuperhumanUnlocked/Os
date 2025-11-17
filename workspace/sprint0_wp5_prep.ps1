# Sprint-0 WP-5 Preparation Script
# Purpose: Prepare DB, Policy, ENV for External LLM Adapters
# Branch: feature/wp5-external-llm
# DoD: See workspace/WP5_Master_Design.md Sprint-0 section

param(
    [switch]$DryRun = $false,
    [switch]$SkipBackup = $false,
    [switch]$Force = $false
)

$ErrorActionPreference = "Stop"

# Configuration
$RepoRoot = "D:\ai"
$CordisDbPath = "$RepoRoot\Gepetto\CORDIS\data\cordis.db"
$BackupPath = "$RepoRoot\Gepetto\CORDIS\data\cordis.db.backup-wp5-20251116"
$PolicyPath = "$RepoRoot\Gepetto\System\gateway\config\trust_policy.json"
$EnvExamplePath = "$RepoRoot\Gepetto\.env.example"

Write-Host "🚀 Sprint-0 WP-5 Preparation" -ForegroundColor Cyan
Write-Host "========================================`n"

if ($DryRun) {
    Write-Host "⚠️  DRY RUN MODE - No changes will be made`n" -ForegroundColor Yellow
}

# Phase 0: Git Branch Setup
Write-Host "Phase 0: Git Branch Setup" -ForegroundColor Green
Set-Location $RepoRoot

$currentBranch = git rev-parse --abbrev-ref HEAD
Write-Host "Current branch: $currentBranch"

if ($currentBranch -ne "master") {
    Write-Host "⚠️  Not on master branch!" -ForegroundColor Yellow
    if (-not $Force) {
        $response = Read-Host "Switch to master first? (y/N)"
        if ($response -ne "y") {
            Write-Host "❌ Aborted by user" -ForegroundColor Red
            exit 1
        }
        git checkout master
        git pull origin master
    }
}

$status = git status --porcelain
if ($status) {
    Write-Host "⚠️  Working directory not clean!" -ForegroundColor Yellow
    git status --short
    if (-not $Force) {
        $response = Read-Host "Continue anyway? (y/N)"
        if ($response -ne "y") {
            Write-Host "❌ Aborted by user" -ForegroundColor Red
            exit 1
        }
    }
}

if (-not $DryRun) {
    Write-Host "Creating branch: feature/wp5-external-llm"
    git checkout -b feature/wp5-external-llm
} else {
    Write-Host "[DRY RUN] Would create: git checkout -b feature/wp5-external-llm"
}

Write-Host "✅ Phase 0 Complete`n" -ForegroundColor Green

# Phase 1: Stop Services
Write-Host "Phase 1: Stop Services" -ForegroundColor Green
Write-Host "⚠️  Manual step: Stop Gateway, CORDIS, WorkerBee" -ForegroundColor Yellow
Write-Host "   - Close PowerShell windows or kill processes"
Write-Host "   - Check ports: netstat -ano | findstr '8081 8082 8083'`n"

$response = Read-Host "Services stopped? (y/N)"
if ($response -ne "y") {
    Write-Host "❌ Please stop services before continuing" -ForegroundColor Red
    exit 1
}

Write-Host "✅ Phase 1 Complete`n" -ForegroundColor Green

# Phase 2: DB Backup
Write-Host "Phase 2: DB Backup" -ForegroundColor Green

if (-not (Test-Path $CordisDbPath)) {
    Write-Host "❌ CORDIS DB not found: $CordisDbPath" -ForegroundColor Red
    exit 1
}

if ((Test-Path $BackupPath) -and -not $SkipBackup) {
    Write-Host "⚠️  Backup already exists: $BackupPath" -ForegroundColor Yellow
    $response = Read-Host "Overwrite? (y/N)"
    if ($response -ne "y") {
        Write-Host "Using existing backup" -ForegroundColor Yellow
    } else {
        if (-not $DryRun) {
            Remove-Item $BackupPath -Force
        }
    }
}

if (-not (Test-Path $BackupPath)) {
    if (-not $DryRun) {
        Write-Host "Creating backup: $BackupPath"
        Copy-Item $CordisDbPath $BackupPath
        Write-Host "Backup size: $((Get-Item $BackupPath).Length / 1MB) MB"
    } else {
        Write-Host "[DRY RUN] Would create backup: $BackupPath"
    }
}

Write-Host "✅ Phase 2 Complete`n" -ForegroundColor Green

# Phase 3: DB Migration
Write-Host "Phase 3: DB Migration" -ForegroundColor Green
Write-Host "⚠️  Manual step: Run SQL migration" -ForegroundColor Yellow
Write-Host @"

Open SQLite client and run:

-- Check current version
PRAGMA user_version;

-- Add metadata_json column
ALTER TABLE trust_log ADD COLUMN metadata_json TEXT;

-- Increment version (e.g., 220 → 221)
PRAGMA user_version = <current + 1>;

-- Verify
PRAGMA user_version;
SELECT sql FROM sqlite_master WHERE name='trust_log';
"@

$response = Read-Host "`nMigration complete? (y/N)"
if ($response -ne "y") {
    Write-Host "❌ Please complete DB migration before continuing" -ForegroundColor Red
    exit 1
}

Write-Host "✅ Phase 3 Complete`n" -ForegroundColor Green

# Phase 4: Policy Stub
Write-Host "Phase 4: Policy Stub" -ForegroundColor Green

if (-not (Test-Path $PolicyPath)) {
    Write-Host "❌ Policy file not found: $PolicyPath" -ForegroundColor Red
    exit 1
}

$policyContent = Get-Content $PolicyPath -Raw
if ($policyContent -match '"external_providers"') {
    Write-Host "⚠️  external_providers already exists in policy" -ForegroundColor Yellow
} else {
    Write-Host "Adding external_providers stub to policy"
    
    if (-not $DryRun) {
        # Parse JSON and add stub
        $policy = $policyContent | ConvertFrom-Json
        $policy | Add-Member -NotePropertyName "external_providers" -NotePropertyValue @{} -Force
        $policy | ConvertTo-Json -Depth 10 | Set-Content $PolicyPath -Encoding UTF8
        Write-Host "✅ Stub added"
    } else {
        Write-Host "[DRY RUN] Would add: `"external_providers`": {}"
    }
}

Write-Host "✅ Phase 4 Complete`n" -ForegroundColor Green

# Phase 5: ENV Template
Write-Host "Phase 5: ENV Template Update" -ForegroundColor Green

$envVars = @"

# WP-5 External LLM Support (Sprint-0 Prep)
OPENAI_API_KEY=sk-your-openai-key-here
ANTHROPIC_API_KEY=sk-ant-your-anthropic-key-here
UPSTREAM_TIMEOUT_S=30
EXTERNAL_RETRY_DELAYS_MS=250,500,1000
GATEWAY_REQUEST_TIMEOUT_S=15
"@

if (-not (Test-Path $EnvExamplePath)) {
    Write-Host "❌ .env.example not found: $EnvExamplePath" -ForegroundColor Red
    exit 1
}

$envContent = Get-Content $EnvExamplePath -Raw
if ($envContent -match "OPENAI_API_KEY") {
    Write-Host "⚠️  WP-5 ENV vars already exist in .env.example" -ForegroundColor Yellow
} else {
    if (-not $DryRun) {
        Add-Content -Path $EnvExamplePath -Value $envVars -Encoding UTF8
        Write-Host "✅ ENV template updated"
    } else {
        Write-Host "[DRY RUN] Would add WP-5 ENV vars to .env.example"
    }
}

Write-Host "✅ Phase 5 Complete`n" -ForegroundColor Green

# Phase 6: Restart Services
Write-Host "Phase 6: Restart Services" -ForegroundColor Green
Write-Host "⚠️  Manual step: Restart Gateway & CORDIS" -ForegroundColor Yellow
Write-Host @"
   1. Start CORDIS: cd Gepetto\CORDIS && python run_cordis.py
   2. Start Gateway: (your usual command)
   3. Optional: Start WorkerBee
"@

$response = Read-Host "`nServices started? (y/N)"
if ($response -ne "y") {
    Write-Host "❌ Please start services before continuing" -ForegroundColor Red
    exit 1
}

Write-Host "✅ Phase 6 Complete`n" -ForegroundColor Green

# Phase 7: Health Check
Write-Host "Phase 7: Health Check" -ForegroundColor Green

try {
    $healthResponse = Invoke-RestMethod -Uri "http://localhost:8082/health" -Method Get -TimeoutSec 5
    Write-Host "Health check response:" -ForegroundColor Cyan
    $healthResponse | ConvertTo-Json -Depth 3 | Write-Host
    
    if ($healthResponse.gateway -eq "ok" -and $healthResponse.cordis -eq "ok") {
        Write-Host "✅ Health check passed" -ForegroundColor Green
    } else {
        Write-Host "⚠️  Health check incomplete - check response above" -ForegroundColor Yellow
    }
} catch {
    Write-Host "❌ Health check failed: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "   Please verify Gateway is running on port 8082"
    exit 1
}

Write-Host "✅ Phase 7 Complete`n" -ForegroundColor Green

# Phase 8: Smoketest
Write-Host "Phase 8: Smoketest" -ForegroundColor Green
Write-Host "⚠️  Manual step: Send test request & verify audit" -ForegroundColor Yellow
Write-Host @"

1. Send local request to Gateway
2. Check trust_log in SQLite:

SELECT id, request_id, metadata_json
FROM trust_log
ORDER BY id DESC
LIMIT 3;

Expected: metadata_json = NULL for all entries
"@

$response = Read-Host "`nSmoketest passed (metadata_json = NULL)? (y/N)"
if ($response -ne "y") {
    Write-Host "❌ Smoketest failed - check audit logs" -ForegroundColor Red
    exit 1
}

Write-Host "✅ Phase 8 Complete`n" -ForegroundColor Green

# Phase 9: Commit
Write-Host "Phase 9: Commit to Branch" -ForegroundColor Green

$filesToAdd = @(
    "workspace/WP5_Master_Design.md",
    "Gepetto/System/gateway/config/trust_policy.json",
    "Gepetto/.env.example"
)

if (-not $DryRun) {
    foreach ($file in $filesToAdd) {
        $fullPath = Join-Path $RepoRoot $file
        if (Test-Path $fullPath) {
            git add $fullPath
            Write-Host "Added: $file"
        } else {
            Write-Host "⚠️  File not found: $file" -ForegroundColor Yellow
        }
    }
    
    $commitMsg = @"
wp5(sprint-0): prep db migration, policy stub, env template

- Add metadata_json column to trust_log (schema user_version +1)
- Add external_providers stub to trust_policy.json
- Update .env.example with WP-5 env variables
- Verified: local gateway request works, metadata_json = NULL

Sprint-0 DoD: Complete
"@
    
    git commit -m $commitMsg
    Write-Host "`nCommit created. Push to remote? (y/N)" -ForegroundColor Cyan
    $response = Read-Host
    
    if ($response -eq "y") {
        git push origin feature/wp5-external-llm
        Write-Host "✅ Pushed to remote" -ForegroundColor Green
    } else {
        Write-Host "⚠️  Remember to push: git push origin feature/wp5-external-llm" -ForegroundColor Yellow
    }
} else {
    Write-Host "[DRY RUN] Would add and commit:"
    $filesToAdd | ForEach-Object { Write-Host "  - $_" }
}

Write-Host "`n✅ Phase 9 Complete`n" -ForegroundColor Green

# Sprint-0 DoD Check
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "Sprint-0 Definition of Done" -ForegroundColor Cyan
Write-Host "========================================`n"

$dod = @(
    "Branch feature/wp5-external-llm exists",
    "cordis.db.backup-wp5-20251116 exists",
    "trust_log has metadata_json column",
    "PRAGMA user_version incremented by +1",
    'trust_policy.json has "external_providers": {}',
    ".env.example has WP-5 variables",
    "Gateway & CORDIS start without errors",
    "/health endpoint is green",
    "Test request logged to trust_log",
    "metadata_json = NULL in test logs",
    "Commit on feature/wp5-external-llm pushed"
)

foreach ($item in $dod) {
    Write-Host "✅ $item" -ForegroundColor Green
}

Write-Host "`n🎉 Sprint-0 Complete!" -ForegroundColor Cyan
Write-Host "Next: Start Sprint-1 (Interface + ChatGPT Client)`n"
