# BL-052A-S1 — Window Mechanics (historical operator reference)

**STATUS: S1 CLOSED.** These commands reconstruct historical MANUAL_PRP windows only. Framework v1.4/I12–I13 forbids their use for new PRPs, startup-only runs, mechanism tests, or capability gates. W5-R4/S2/S3 may use the historical captures as replay inputs, but replay/fixtures alone do not prove operational capability; the first new live start must use the W8 qualification path.

Persisted 2026-07-21 (was chat-artifact knowledge only — gap found when a fresh context could not reconstruct it). AI-optimized; commands copy-paste runnable.

## Terminals
WIN-CMD = PowerShell in `D:\Lab` (gate commands) · WIN-TUNNEL = PowerShell (tunnel only) · SPARK = SSH `gepetto@spark-509a`.

## Window open/close (SPARK)
Open: `cd ~/gate-capture/ap2b && touch WINDOW_OPEN` (file flag; wrapper preflight aborts without it).
Close: `rm ~/gate-capture/ap2b/WINDOW_OPEN` then `docker ps` (expect empty).

## Per run (established sequence)
1. WIN-CMD: `.\tools\llmac-run.ps1 new Gepetto\E3\llmac\snapshots\prp\<snapshot>.json` → note UUID from banner.
2. SPARK: `cd ~/gate-capture/ap2b/bin && LAUNCH_ONLY=1 ./run-<subject>.sh` → load streams live (`docker logs -f | tee` background job on same TTY; Ctrl+C = graceful abort via trap) → wait for `READY FOR GATE: <wrapper-id> <init-log> <device-state>`; container KEEPS serving; post-readiness capture continues in background (stream may continue over the prompt after script exit — harmless, Enter returns prompt).
3. WIN-TUNNEL (before ingest, leave open): `ssh -N -L 8001:127.0.0.1:8001 gepetto@spark-509a`.
4. WIN-CMD: `.\tools\llmac-run.ps1 ingest <UUID> <wrapper-id>` → scp both evidence files → attach → execute (poll ticks + per-probe lines) → status; verdict printed; bundle in `D:\Lab.evidence\gate\completed\...`.
5. SPARK: `cd ~/gate-capture/ap2b/bin && ./stop-run.sh gate-prp-<wrapper-id>` (container name = `gate-prp-` + wrapper-id; graceful stop, log finalize, sha256, port-freed verify, never remove).

## Failure semantics
- Failed attach: run stays AWAITING_MANUAL_LAUNCH, same ingest command retryable (evidence files persist in `D:\Lab.evidence\incoming\llmac`). *(upd. 2026-07-25: wrapper landing default moved out of the working tree; `workspace\transfer\w2` no longer used. Override with `LLMAC_TRANSFER_DIR`.)*
- INVALID at attach = identity/telemetry gate; CLI prints invalid_reasons; bundle → aborted/. Diagnose before relaunch (log already local).
- CLI exit 0 = command completed (incl. recorded FAIL verdicts); run truth = STATE + manifest, never script completion.
- Stranded runs: `uv run -m Gepetto.E3.llmac abort <UUID>` (pre-RUNNING only). `status` lists all.

## Invariants
Serial only (wrapper refuses if any `gate-prp-*` container runs). Registry instances OFF. Port 8001 loopback both sides (tunnel bridges). Device-agent `:8000/health` is liveness only; runtime readiness uses the descriptor endpoint from PRP Launch Procedures §1. Evidence root env `GEPETTO_LLMAC_EVIDENCE_ROOT=D:\Lab.evidence\gate` (persistent via setx; new terminal after setx). Helper env overrides: LLMAC_REMOTE_HOST/LLMAC_REMOTE_DIR/LLMAC_TRANSFER_DIR (defaults correct since AP-10).
