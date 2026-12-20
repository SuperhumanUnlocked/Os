"""Private bounded projection for the EC deploy parent. No DB CLI lifecycle."""
import sys
from pathlib import Path

from .candidates import _select

if __name__ == "__main__":
    try:
        _, profile, expected_root = sys.argv
        sys.stdout.buffer.write(_select(profile, Path(expected_root)))
    except Exception:
        sys.exit(1)
