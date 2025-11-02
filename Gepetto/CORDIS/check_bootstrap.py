"""
CORDIS Micro-Checks - Verify Bootstrap
Tests that sys.path bootstrap works correctly
"""
import sys
import pathlib

# Bootstrap (same as run_cordis.py)
ROOT = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [
    str(ROOT / "src"),
    str(ROOT / "planner"),
    str(ROOT / "adapters"),
    str(ROOT)
]

print("="*60)
print("CORDIS MICRO-CHECKS")
print("="*60)

# Check 1: sys.path configured
print("\n[1/4] Checking sys.path configuration...")
has_src = any('src' in str(p) and 'CORDIS' in str(p) for p in sys.path)
has_planner = any('planner' in str(p) and 'CORDIS' in str(p) for p in sys.path)
has_adapters = any('adapters' in str(p) and 'CORDIS' in str(p) for p in sys.path)

if has_src and has_planner and has_adapters:
    print("  ✓ sys.path configured correctly")
else:
    print("  ✗ sys.path missing directories")
    print(f"    src: {has_src}, planner: {has_planner}, adapters: {has_adapters}")
    sys.exit(1)

# Check 2: Import database (src/)
print("\n[2/4] Testing src/ imports...")
try:
    from database import CordisDB
    from config import DB_PATH
    from knowledge_node import KnowledgeNode
    print("  ✓ src/ imports OK")
except ImportError as e:
    print(f"  ✗ src/ import failed: {e}")
    sys.exit(1)

# Check 3: Import orchestrator (planner/)
print("\n[3/4] Testing planner/ imports...")
try:
    from query_orchestrator import handle_query
    print("  ✓ planner/ imports OK")
except ImportError as e:
    print(f"  ✗ planner/ import failed: {e}")
    sys.exit(1)

# Check 4: Import adapters
print("\n[4/4] Testing adapters/ imports...")
try:
    from contracts import CrawlerResult
    from relevance import is_relevant
    print("  ✓ adapters/ imports OK")
except ImportError as e:
    print(f"  ✗ adapters/ import failed: {e}")
    sys.exit(1)

print("\n" + "="*60)
print("✅ ALL CHECKS PASSED!")
print("="*60)
print("\nReady to start API service:")
print("  python run_cordis.py")
