# ============================================================================
# CORDIS v2.0 → v2.1 Migration Script
# ============================================================================
# Purpose: Fresh start with WP-2 production requirements
# Date: 2025-11-03
# Tweaks: sqlite3 check, LiteralPath, quoted paths
# ============================================================================

$ErrorActionPreference = "Stop"

$DB_PATH = "D:\ai\Gepetto\CORDIS\data\cordis.db"
$BACKUP_PATH = "D:\ai\Gepetto\CORDIS\data\cordis_v2.0_backup_$(Get-Date -Format 'yyyyMMdd_HHmmss').db"
$SCHEMA_PATH = "D:\ai\Gepetto\CORDIS\schema_v2_1.sql"

Write-Host "============================================" -ForegroundColor Cyan
Write-Host "CORDIS v2.1 Migration - Fresh Start" -ForegroundColor Cyan
Write-Host "============================================`n" -ForegroundColor Cyan

# Tweak #6a: Check sqlite3 availability
Write-Host "[0/5] Checking prerequisites..." -ForegroundColor Yellow
$sqlite3 = Get-Command sqlite3 -ErrorAction SilentlyContinue
if (-not $sqlite3) {
    Write-Host "      ERROR: sqlite3 not found in PATH!" -ForegroundColor Red
    Write-Host "      Install SQLite CLI tools: https://www.sqlite.org/download.html" -ForegroundColor Yellow
    exit 1
}
Write-Host "      ✓ sqlite3 found: $($sqlite3.Source)`n" -ForegroundColor Green

# Step 1: Backup
Write-Host "[1/5] Backing up current database..." -ForegroundColor Yellow
if (Test-Path -LiteralPath $DB_PATH) {  # Tweak #6c: LiteralPath
    Copy-Item -LiteralPath $DB_PATH -Destination $BACKUP_PATH
    Write-Host "      Backup saved: $BACKUP_PATH`n" -ForegroundColor Green
} else {
    Write-Host "      No existing database found (fresh install)`n" -ForegroundColor Yellow
}

# Step 2: Drop old database
Write-Host "[2/5] Removing old database..." -ForegroundColor Yellow
if (Test-Path -LiteralPath $DB_PATH) {
    Remove-Item -LiteralPath $DB_PATH -Force  # Tweak #6c: LiteralPath
    Write-Host "      Old database removed`n" -ForegroundColor Green
} else {
    Write-Host "      Skipped (no database to remove)`n" -ForegroundColor Yellow
}

# Step 3: Create new database with v2.1 schema
Write-Host "[3/5] Creating v2.1 schema..." -ForegroundColor Yellow
# Tweak #6b: Quoted paths for spaces
& sqlite3 "$DB_PATH" ".read `"$SCHEMA_PATH`""
if ($LASTEXITCODE -ne 0) {
    Write-Host "      ERROR: Schema creation failed!" -ForegroundColor Red
    if (Test-Path -LiteralPath $BACKUP_PATH) {
        Write-Host "      Restoring backup..." -ForegroundColor Yellow
        Copy-Item -LiteralPath $BACKUP_PATH -Destination $DB_PATH -Force
    }
    exit 1
}
Write-Host "      Schema v2.1 created successfully`n" -ForegroundColor Green

# Step 4: Verify schema
Write-Host "[4/5] Verifying schema..." -ForegroundColor Yellow

$version = & sqlite3 "$DB_PATH" "PRAGMA user_version;"
Write-Host "      Schema version: $version" -ForegroundColor Cyan
if ($version -ne 3) {
    Write-Host "      ✗ Expected version 3, got $version" -ForegroundColor Red
    exit 1
}

$indexes = & sqlite3 "$DB_PATH" "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='sources';"
Write-Host "      Indexes on sources table:" -ForegroundColor Cyan
$indexes -split "`n" | Where-Object { $_ } | ForEach-Object { Write-Host "        - $_" -ForegroundColor Gray }

# Check for UNIQUE constraint
$sources_sql = & sqlite3 "$DB_PATH" "SELECT sql FROM sqlite_master WHERE type='table' AND name='sources';"
if ($sources_sql -match "UNIQUE\(node_id, file_path\)") {
    Write-Host "      ✓ UNIQUE(node_id, file_path) constraint present" -ForegroundColor Green
} else {
    Write-Host "      ✗ UNIQUE constraint MISSING!" -ForegroundColor Red
    exit 1
}

# Check for metadata_json column
if ($sources_sql -match "metadata_json") {
    Write-Host "      ✓ metadata_json column present" -ForegroundColor Green
} else {
    Write-Host "      ✗ metadata_json column MISSING!" -ForegroundColor Red
    exit 1
}

# Check FTS linkage
$fts_sql = & sqlite3 "$DB_PATH" "SELECT sql FROM sqlite_master WHERE name='fts_docs';"
if ($fts_sql -match "content_rowid='sdoc'") {
    Write-Host "      ✓ FTS5 content_rowid='sdoc' correct" -ForegroundColor Green
} else {
    Write-Host "      ✗ FTS5 linkage incorrect!" -ForegroundColor Red
    exit 1
}

# Check node trigger (Tweak #4)
$node_trigger = & sqlite3 "$DB_PATH" "SELECT name FROM sqlite_master WHERE type='trigger' AND name='trg_nodes_au';"
if ($node_trigger) {
    Write-Host "      ✓ Node title/summary FTS trigger present`n" -ForegroundColor Green
} else {
    Write-Host "      ⚠ Node FTS trigger missing (optional)`n" -ForegroundColor Yellow
}

# Step 5: Success summary
Write-Host "[5/5] Migration completed successfully!`n" -ForegroundColor Green

Write-Host "============================================" -ForegroundColor Cyan
Write-Host "Next Steps:" -ForegroundColor Cyan
Write-Host "  1. Run trigger smoke test:" -ForegroundColor White
Write-Host "     python tools/ingest_gepetto.py --validate-db" -ForegroundColor Gray
Write-Host "`n  2. Test dry-run ingestion:" -ForegroundColor White
Write-Host "     python tools/ingest_gepetto.py --root D:/ai/workspace --dry-run" -ForegroundColor Gray
Write-Host "============================================`n" -ForegroundColor Cyan
