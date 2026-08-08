# ---
# Header_Standard: "V1.4"
# Title: "E3 Comms Harness Tokenize"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.E3.CommsHarness.Tokenize"
# FilePath: "Gepetto/E3/comms_harness/tokenize.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Offline per-segment token counts against a local HF tokenizer directory
#   (the same model dirs the Spark vLLM runtime serves). transformers and
#   tokenizers are imported lazily inside the command, so importing this module
#   never requires them -- Windows runs capture/measure, Spark runs tokenize.
# DocID: "gepetto-e3-commsharness-tokenize-v1"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.E3.CommsHarness.Capture"
#   - "Gepetto.E3.CommsHarness.Measure"
# DependsOn: []
# ---

"""Offline token counting for the BL-123 communication budget.

Tier-2 metric (D1): static prompt tokens per gating model. Bytes are the
model-independent regression ceiling; tokens are the cost the model pays, so a
byte cut that raises the BPE count is visible here and only here.

Tokenizer source (D3): a local directory of HF tokenizer files, loaded from the
same model directory vLLM serves. No download, no network, no new canonical
dependency -- the library already exists in the Spark vLLM runtime env. This
module therefore imports `transformers`/`tokenizers` LAZILY, inside
`load_tokenizer`. Importing the module (and collecting its tests) works on
Windows, where neither library is installed and only capture/measure run.

Structured segments are tokenized over the SAME frozen canonical serialization
`measure` counts bytes on, so both tiers describe one identical string and a
bytes-per-token ratio is meaningful.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from Gepetto.E3.comms_harness.capture import (
    KIND_JSON,
    KIND_PROSE,
    KIND_PROSE_LIST,
)
from Gepetto.E3.comms_harness.measure import canonical_json

TOKENS_SCHEMA_VERSION = 1


class TokenizerUnavailable(Exception):
    """The tokenizer libraries or the tokenizer directory are not usable here."""


def load_tokenizer(tokenizer_dir: Path) -> Any:
    """Load a tokenizer from a local HF tokenizer directory.

    The `transformers` import lives here, not at module scope: this command is
    a Spark-side step, and the module must stay importable on the Windows lane
    where the library is absent.
    """
    if not tokenizer_dir.is_dir():
        raise TokenizerUnavailable(f"not a directory: {tokenizer_dir}")
    try:
        from transformers import AutoTokenizer  # noqa: PLC0415 -- lazy by design
    except ImportError as exc:  # pragma: no cover -- absent on the Windows lane
        raise TokenizerUnavailable(
            "transformers is not importable here. Run tokenize on Spark, inside "
            "the vLLM runtime env that already provides it (concept D3)."
        ) from exc
    return AutoTokenizer.from_pretrained(str(tokenizer_dir), local_files_only=True)


def count_tokens(tokenizer: Any, text: str) -> int:
    """Tokens in one string, without special tokens.

    Special tokens belong to the chat template, not to a segment; counting them
    per segment would charge the same wrapper once per segment.
    """
    return len(tokenizer.encode(text, add_special_tokens=False))


def segment_text(segment: dict[str, Any]) -> str:
    """The exact string a segment contributes, by its declared kind.

    A prose list is joined with nothing: the strings are separate content
    sources, and any separator would be tokens no channel actually sends.
    """
    kind, content = segment["kind"], segment["content"]
    if kind == KIND_PROSE:
        return content
    if kind == KIND_PROSE_LIST:
        return "".join(content)
    if kind == KIND_JSON:
        return canonical_json(content)
    raise ValueError(f"unknown segment kind: {kind!r}")


def tokenize_segments(
    capture_payload: dict[str, Any],
    tokenizer: Any,
    tokenizer_id: str,
) -> dict[str, Any]:
    """Per-segment token counts for one tokenizer."""
    return {
        "meta": {
            **capture_payload.get("meta", {}),
            "tokens_schema_version": TOKENS_SCHEMA_VERSION,
            "tokenizer": tokenizer_id,
            "serialization": "frozen canonical JSON for structured segments (see measure.py)",
        },
        "segments": [
            {
                "channel": seg["channel"],
                "segment": seg["segment"],
                "kind": seg["kind"],
                "tokens": count_tokens(tokenizer, segment_text(seg)),
            }
            for seg in capture_payload["segments"]
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m Gepetto.E3.comms_harness.tokenize",
        description="Offline per-segment token counts (run on Spark).",
    )
    parser.add_argument(
        "--segments",
        type=Path,
        required=True,
        help="segments JSON produced by capture",
    )
    parser.add_argument(
        "--tokenizer-dir",
        type=Path,
        required=True,
        help="local HF tokenizer directory (the model dir vLLM serves)",
    )
    parser.add_argument(
        "--tokenizer-id",
        help="label for this tokenizer in the output (default: the dir name)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="write the token JSON here (default: stdout)",
    )
    args = parser.parse_args(argv)

    try:
        tokenizer = load_tokenizer(args.tokenizer_dir)
    except TokenizerUnavailable as exc:
        sys.stderr.write(f"STOP -- tokenizer unavailable: {exc}\n")
        return 2

    capture_payload = json.loads(args.segments.read_text(encoding="utf-8"))
    payload = tokenize_segments(
        capture_payload,
        tokenizer,
        args.tokenizer_id or args.tokenizer_dir.name,
    )

    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
