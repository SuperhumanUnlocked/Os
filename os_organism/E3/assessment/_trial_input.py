"""Private bounded projection for the EC deploy parent. No DB CLI lifecycle."""
import sys
from pathlib import Path

from .assessment_db_cli import _select_trial

if __name__ == "__main__":
    try:
        _, profile, expected_root = sys.argv
        sys.stdout.buffer.write(_select_trial(profile, Path(expected_root)))
    except Exception:
        sys.exit(1)
