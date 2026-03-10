"""
CORDIS Configuration
Paths, constants, and settings for Phase 1
"""
import os
from pathlib import Path

# Base paths
CORDIS_ROOT = Path(r"D:\ai\Gepetto\CORDIS")
DATA_DIR = CORDIS_ROOT / "data"
SOURCES_DIR = DATA_DIR / "sources"
DB_PATH = DATA_DIR / "cordis.db"

# Create directories if they don't exist
DATA_DIR.mkdir(parents=True, exist_ok=True)
SOURCES_DIR.mkdir(parents=True, exist_ok=True)

# Domain categories (for BeeHive)
VALID_DOMAINS = [
    "philosophy",
    "metaphysics",
    "science",
    "politics",
    "technology",
    "health",
    "economics",
    "law",
    "culture",
    "other"
]

# Source status
SOURCE_STATUS = ["valid", "invalid", "pending"]

# Relevance levels
RELEVANCE_LEVELS = ["primary", "supporting", "contextual"]

# Schema version
CURRENT_SCHEMA_VERSION = "1.0"

# Default TTL (1 year in days)
DEFAULT_TTL_DAYS = 365

# Default confidence
DEFAULT_CONFIDENCE = 1.0



# ---
# Header_Standard: "V1.3"
# Title: "config"
# DocType: "Code"
# CodeType: "Module"
# System: "CORDIS"
# Component: "CORDIS.Core.Config"
# FilePath: "Gepetto/CORDIS/src/config.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "d2b2143603a1633ab0834ee982e00624"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---