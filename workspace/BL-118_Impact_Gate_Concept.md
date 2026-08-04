# BL-118 — Deterministic Test Impact Gate — Concept

**Status:** INVALIDATED — RECONCEPTION REQUIRED
**Date:** 2026-08-04

## Why this document is a stub

The v1.0 concept was built on the BL-052 test topology. The BL-052 abort removed
`Gepetto/E3`, `tests/e3`, `tools/llmac-run.ps1`, the PRP snapshot store, and the
file-to-gate mapping. Every path, sentinel, AP, and coverage estimate in v1.0 referenced
surfaces that no longer exist, so the document could not be corrected in place — it is
replaced rather than amended. The prior content remains in git history.

## Retained objective

Deterministic, fail-closed test-impact selection: derive the affected test set from a
changed-file set, and escalate to the full suite whenever impact cannot be classified.
The objective is unchanged; only its evidence base is gone.

## Retained facts

- The current T0/T1/T2/T3 gate policy in `workspace/master.md` §2 stands unchanged.
- There is no automated impact selection today. The Architecture Lead declares T1/T2 per
  Work Order and selection fails closed to T3.
- Reducing full-suite cost remains the motivation. `pytest-xdist` with `-n auto` is
  already locked and canonical (`workspace/master.md` §3), which lowers but does not
  remove the pressure.
- The current baseline and the canonical T3 command are owned by `workspace/master.md`
  §3 and §6.

## Prohibition

Do not implement anything from v1.0: no v1.0 paths, sentinel tables, gate mapping, APs,
or tests. Treat any v1.0 artifact found in history as historical record, never as a
specification.

## Next step

A new read-only IST against the post-abort tree, then a fresh concept. Activation is
operator-selected — after BL-119, or at another point the operator names. BL-118 remains
downstream of BL-119.
