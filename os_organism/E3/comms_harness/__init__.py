"""E3 communication-budget measurement harness (BL-123 Phase A).

Four commands, each runnable as ``python -m os_organism.E3.comms_harness.<name>``:

  capture   assemble the real worker/MCP payloads via the live code paths
  measure   bytes per segment, one frozen serialization method
  tokenize  offline token counts per segment (needs a local HF tokenizer dir)
  diff      compare two measurements per channel, hazard rules enforced

Invariant: `capture` mirrors `worker_loop.py` assembly bit-identically. Any
change to that assembly invalidates every stored measurement. See README.md.
"""
