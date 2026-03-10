"""
Quick test of file_scanner.py on workspace directory.
"""

import sys
from pathlib import Path

# Add CORDIS to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from tools.file_scanner import scan_directory, match_rules, normalize_text, calc_sha1

# Test rules (simple)
rules = {
    "include": ["**/*.md"],
    "exclude": ["venv/", "__pycache__/", "*.log"]
}

# Scan workspace
workspace = Path("D:/ai/workspace")
print(f"Scanning: {workspace}\n")

files = scan_directory(workspace, rules, limit=20)

print(f"Found {len(files)} files:\n")

for f in files[:10]:  # Show first 10
    # Test match_rules
    should_process, reason = match_rules(f, rules)
    
    # Read and normalize
    raw = f.read_bytes()
    text, meta = normalize_text(raw)
    
    # Calculate hashes
    sha1_norm, sha1_raw = calc_sha1(text, raw)
    
    print(f"✓ {f.name}")
    print(f"  Reason: {reason}")
    print(f"  Encoding: {meta['encoding']}, CRLF: {meta['crlf_count']}, Binary: {meta['binary']}")
    print(f"  SHA1 (norm): {sha1_norm[:16]}...")
    print(f"  Text length: {len(text)} chars")
    print()

print("\nTest complete!")
