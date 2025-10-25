"""
GepettoOS Tier-0 Bootstrap - Minimal inline version
"""
import os
import sys
from pathlib import Path

_MARKER = ".project_root"

def _find_root():
    p = Path(__file__).resolve().parent
    while True:
        if (p / _MARKER).exists():
            return p
        if p.parent == p:
            raise FileNotFoundError(f"{_MARKER} not found")
        p = p.parent

ROOT = Path(os.environ.get("GEPPETTO_ROOT") or _find_root()).resolve()

def prime_sys_path():
    """Add project root to sys.path (idempotent)."""
    rp = str(ROOT)
    if rp not in sys.path:
        sys.path.insert(0, rp)

def path_to(*parts):
    """Construct path relative to project root."""
    return str(ROOT.joinpath(*parts))

def _ensure_dir(p: str) -> str:
    Path(p).mkdir(parents=True, exist_ok=True)
    return p

def log_dir():
    """Log directory (auto-creates, sibling to product root)."""
    # Changed: Use ROOT.parent to get D:\ai, then add runtime/logs
    # This works whether we're at D:\ai or D:\ai\gepetto_os
    runtime_base = ROOT.parent if ROOT.name != "ai" else ROOT
    p = os.environ.get("GEPPETTO_LOGS") or str(
        (runtime_base / "runtime" / "logs").resolve()
    )
    return _ensure_dir(p)

def data_dir():
    """Data directory (auto-creates, sibling to product root)."""
    runtime_base = ROOT.parent if ROOT.name != "ai" else ROOT
    p = os.environ.get("GEPPETTO_DATA") or str(
        (runtime_base / "runtime" / "data").resolve()
    )
    return _ensure_dir(p)

if __name__ == "__main__":
    print(f"ROOT: {ROOT}")
    print(f"LOGS: {log_dir()}")
    print(f"DATA: {data_dir()}")
