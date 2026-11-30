"""``python -m Gepetto.Epoptis.database_reporting``: one observation of the own instance's stores.

Arguments (all required):
  --environment     the environment id the machine file binds to this code's root
  --machine-config  the machine file (``observer.local.json``) whose ``roots`` bind it
  --output-dir      where ``database-result.json`` is written, atomically

Exit codes (``result.EXIT``): 0 the stores were evaluated; 3 the binding was
refused (a REFUSED document was written); 4 a failure (a FAILED document was
written when the directory took one); 2 a usage error (argparse). Every
document is at most ``result.MAX_RESULT_BYTES``. Only the own instance: the
inventory refuses any other binding. The acquisition bounds are unchanged.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m Gepetto.Epoptis.database_reporting",
                                     description="Observe the own instance's declared databases, read-only.")
    parser.add_argument("--environment", required=True)
    parser.add_argument("--machine-config", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args(argv)

    document = result.collect(args.environment, args.machine_config)
    try:
        path = result.write(document, args.output_dir)
    except (OSError, result.ResultTooLarge) as error:
        print(f"database result not written: {type(error).__name__}: {error}", file=sys.stderr)
        try:
            result.write(result.failure_document(args.environment, type(error).__name__, str(error)),
                         args.output_dir)
        except (OSError, result.ResultTooLarge):
            pass
        return result.EXIT.FAILED
    status = document["status"]
    print(f"database result {status}: {path}")
    if status == result.EVALUATED:
        return result.EXIT.EVALUATED
    detail = document["refusal"] or document["failure"] or {}
    print(f"{status}: {detail.get('code')}: {detail.get('detail')}", file=sys.stderr)
    return result.EXIT.REFUSED if status == result.REFUSED else result.EXIT.FAILED


if __name__ == "__main__":
    sys.exit(main())
