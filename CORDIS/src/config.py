"""
CORDIS Configuration
Paths, constants, and settings for Phase 1
"""
import os
from pathlib import Path

# Base paths
CORDIS_ROOT = Path(r"D:\ai\cordis")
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