"""
Inline test of file_scanner.py
"""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from tools.file_scanner import scan_directory

rules = {
    "include": ["**/*.md"],
    "exclude": ["venv/", "__pycache__/"]
}

workspace = Path("D:/ai/workspace")
files = scan_directory(workspace, rules, limit=10)

print(f"Files found: {len(files)}")
for f in files:
    print(f"  - {f.name}")
