# PROFILE_METADATA_SPEC

**Version:** 1.2
**Date:** 2026-04-18
**Parent:** `workspace/WP_BL-032.md` v1.2.1 §3 AP-b1
**Status:** Normative for AP-b1 (script headers) and AP-b2 (sync-parser)

---

## 1. Purpose & Scope

This spec defines the canonical `GEPETTO PROFILE METADATA` block injected at the head of each runtime start-script (`Spark/profiles/*_start.sh`). The block is machine-readable metadata, authored by the operator, consumed exclusively by the S0 Registry sync-parser (AP-b2) to keep `profiles`-table scraped fields in sync with deployment reality.

| Role | Who | Reads/Writes |
|---|---|---|
| Author | Operator (manual edit) | Writes |
| Consumer | `Gepetto/EC/registry/sync_parser.py` (AP-b2) | Reads |
| Body-executor | Bash (runtime agent launches script) | Ignores block (comment-only) |

### 1.1 Whitelist Definition

The parser distinguishes two script classes based on filename pattern, and applies different tolerance:

| Class | Pattern | Block expected? | Treatment under `--verify-all` |
|---|---|---|---|
| **Profile script** | `*_start.sh` under `Spark/profiles/` | Yes | Missing block = hard fail |
| **Helper / runtime utility** | any other `.sh` file under `Spark/profiles/` (e.g., `*_stop.sh`, `install_*.sh`) | No | Block absence expected |

**Rationale:** Helper scripts are runtime-shared, not profile-specific. They have no `profile_alias` to assert. Profile scripts must always carry the block once AP-b1 is complete — silent drop-off under `--verify-all` would hide real regressions.

### 1.2 Out of Scope

- Ollama engines (system-service-managed, no per-profile start-scripts)
- Non-profile bash scripts
- Consumer code (M², S5, Router, UI — covered by AP-c1/c2/c3)

---

## 2. Block Format

### 2.1 Delimiters (exact characters)

```
# ┌─ GEPETTO PROFILE METADATA ─
# <YAML content, one key per line, each line prefixed by "# ">
# └──
```

Rules:
- **Upper delimiter:** `# ┌─ GEPETTO PROFILE METADATA ─` — exact characters, single line, MUST start at column 0.
- **Content lines:** Each YAML line prefixed by `# ` (hash, single space, then YAML). Empty content lines permitted as `#` alone.
- **Lower delimiter:** `# └──` — exact characters, single line, MUST start at column 0.
- **Exactly one block per script.** Duplicates are detected and hard-fail (see §2.2 and §10 #10).

### 2.2 Parser Semantics

**Block-recognition regex:**

```regex
(?ms)^# ┌─ GEPETTO PROFILE METADATA ─\s*$(.*?)^# └──\s*$
```

- `(?m)` enables `^$` at line boundaries.
- `(?s)` makes `.` match newlines.
- Non-greedy `.*?` prevents multi-block swallowing in pathological cases.

**Duplicate-block detection (explicit, non-implicit):**
The parser MUST use `re.findall` (or equivalent multi-match method) and count occurrences. A single regex application with `re.search` is insufficient. Count > 1 = `duplicate_block` hard fail.

**Content stripping (precise):**
After extracting capture group 1, the parser strips **exactly** the two-character prefix `"# "` (hash + single space) from each line. It does NOT use `lstrip()` — that would destroy intentional indentation in nested YAML structures (forward-compat). Empty lines (`#` alone) are normalized to empty strings before YAML-loading.

**YAML loader:** `yaml.safe_load` (not `yaml.load`). No custom tags, no `!!python/...` constructors.

---

## 3. Mandatory Fields

All seven MUST be present. Absence of any field = sync-fail for this script (reported, skipped in apply).

| Field | Type | Regex / Constraint | Example |
|---|---|---|---|
| `profile_alias` | string | `^[a-z0-9]+\.[a-z]+\.[a-z0-9]+(\.[a-z0-9]+)?$` (WP §2.1a) | `local2.vllm.qwen332b` |
| `device_id` | string | `^[a-z0-9]+$`; must equal alias segment 1 | `local2` |
| `model_alias` | string | `^[a-z0-9]+$`; must equal alias segment 3 | `qwen332b` |
| `model_handle` | string | Free-form; HF-path or Ollama identifier. **Must equal** the body's `MODEL=` value (§7) | `nvidia/Qwen3-32B-NVFP4` |
| `runtime` | string | One of `vllm`, `trt`, `ollama`, `sglang`; must equal alias segment 2 | `vllm` |
| `container_image` | string | Free-form Docker reference | `nvcr.io/nvidia/vllm:26.03.post1-py3` |
| `port` | integer | `1024..65535`. **Must equal** the body's `PORT=` value (§7) | `8001` |

**Cross-field consistency (parser-enforced):**
The `profile_alias` decomposes as `{device_id}.{runtime}.{model_alias}[.{quant_suffix}]`. The parser verifies that `device_id`, `runtime`, and `model_alias` YAML values match the corresponding segments of `profile_alias`. Mismatch = hard fail (§10 #5).

---

## 4. Optional Fields

May be absent. When present, populates its target column. Unknown additional fields are silently ignored (forward-compat).

| Field | Type | Purpose |
|---|---|---|
| `notes` | string | Free-form operator annotation. **YAML-quoting reminder:** if the value contains `:`, `#`, `[`, `]`, `{`, `}`, `,`, `&`, `*`, `!`, `\|`, `>`, `'`, `"`, `%`, `@`, `` ` ``, wrap in double quotes. Not consumed by automation. |
| `last_updated` | string (ISO-8601 date, `YYYY-MM-DD`) | Operator-set date of last manual edit |
| `generated_from_s0` | boolean | Set `true` by future `admin generate-script` command (out of scope for AP-b1). Absent or `false` = manually authored |

---

## 5. Body Contract: `MODEL=`

The parser enforces the MODEL-contract in **two stages**. Both must pass.

### 5.1 Stage 1 — Candidate-line finder

```regex
^MODEL=
```

Applied to the script body via `re.findall` with `re.MULTILINE`. Counts candidate lines.

| Count | Verdict |
|---|---|
| 0 | `model_body_missing` |
| > 1 | `duplicate_body_assignment:MODEL` |
| 1 | proceed to Stage 2 with the full line |

**Parser honesty:** The scan is linear and bash-blind. A leading-whitespace `MODEL=` line (e.g., indented inside a function) is invisible to Stage 1 — neither counted nor checked. Operators MUST ensure the `MODEL=` line that actually executes at runtime is the single unindented assignment in the script. If an operator writes an unindented MODEL= inside a function body (shell-legal but confusing), Stage 1 catches it via count > 1.

### 5.2 Stage 2 — Full-line strict validation

The Stage-1 candidate line MUST match **exactly one** of these three full-line regexes. Each regex anchors both start (`^`) and end (`$`), so the check runs on the complete original line (not just the prefix).

| Form | Regex | Capture |
|---|---|---|
| Double-quoted | `^MODEL="([^"$` + `` ` `` + `\\]+)"\s*(#.*)?$` | Group 1 = value |
| Single-quoted | `^MODEL='([^'$` + `` ` `` + `\\]+)'\s*(#.*)?$` | Group 1 = value |
| Unquoted | `^MODEL=([^\s"'$` + `` ` `` + `\\#]+)\s*(#.*)?$` | Group 1 = value |

(Character-class members: `$` dollar, `` ` `` backtick, `\\` literal backslash, `#` hash.)

No match by any of the three → `model_body_invalid`.

### 5.3 What the strict regexes collectively forbid

| Forbidden | Mechanism |
|---|---|
| Leading whitespace | `^MODEL=` anchor (Stage 1 doesn't even see it) |
| Keyword prefix (`export`, `declare`, `readonly`, `local`) | Same — `^MODEL=` requires `M` at column 0 |
| Variable expansion `${...}` | `$` excluded from value character class |
| Command substitution `$(...)` | Same |
| Command substitution `` `...` `` | Backtick excluded from value character class |
| Backslash escapes `\x` | `\` excluded from value character class |
| Line continuation `\` at EOL | `\` excluded + line-end anchor `$` |
| Mid-line shell constructs (`&&`, `||`, `;`, pipes) | End pattern `\s*(#.*)?$` permits only whitespace + optional comment |
| Multiple assignments on one line | Same |

**Trailing comment handling (for AP-b2 implementer):** The end pattern `\s*(#.*)?$` accepts three alternatives: (a) end-of-line directly, (b) whitespace then end-of-line, (c) optional whitespace then `#` followed by arbitrary content to end-of-line. Examples like `MODEL="foo" # with comment` and `MODEL=deepseek-r1:32b # my comment` both validate cleanly.

### 5.4 Examples

| Line | Verdict | Reason |
|---|---|---|
| `MODEL="nvidia/Qwen3-32B-NVFP4"` | ✓ | Double-quoted regex matches |
| `MODEL='qwen2.5:72b-instruct'` | ✓ | Single-quoted regex matches |
| `MODEL=deepseek-r1:32b` | ✓ | Unquoted regex matches |
| `MODEL="foo"  # with comment` | ✓ | Trailing `\s*(#.*)?$` accepts comment |
| `MODEL=deepseek-r1:32b # my comment` | ✓ | Trailing `\s*(#.*)?$` accepts comment (unquoted form) |
| `export MODEL="..."` | ✗ | Fails Stage 1 (not at column 0) |
| `  MODEL="..."` | ✗ | Fails Stage 1 (leading whitespace) |
| `MODEL="foo-${SUFFIX}"` | ✗ | `$` excluded from value |
| `MODEL="$(echo foo)"` | ✗ | `$` excluded |
| `` MODEL="`hostname`" `` | ✗ | backtick excluded |
| `MODEL="foo" \` | ✗ | trailing `\` fails end pattern |
| `MODEL="foo" && echo done` | ✗ | `&` fails end pattern |
| `MODEL="foo"; PORT=8001` | ✗ | `;` fails end pattern |

---

## 6. Body Contract: `PORT=`

Structurally identical to §5. Two-stage, same rationale.

### 6.1 Stage 1 — Candidate-line finder

```regex
^PORT=
```

Count semantics identical to §5.1:
- 0 → `port_body_missing`
- \> 1 → `duplicate_body_assignment:PORT`
- 1 → proceed to Stage 2.

### 6.2 Stage 2 — Full-line strict validation

The candidate line MUST match exactly one of:

| Form | Regex | Capture |
|---|---|---|
| Double-quoted | `^PORT="(\d+)"\s*(#.*)?$` | Group 1 = digits |
| Single-quoted | `^PORT='(\d+)'\s*(#.*)?$` | Group 1 = digits |
| Unquoted | `^PORT=(\d+)\s*(#.*)?$` | Group 1 = digits |

No match → `port_body_invalid`.

### 6.3 Value validation

Captured integer MUST fall in `1024..65535`. Otherwise `port_body_invalid`.

### 6.4 Why PORT-parity is enforced

Symmetry with `MODEL=`: if the parser verifies model identity against the body, it verifies port identity too. The alternative (PORT-only in header, docker-command uses hardcoded literal) creates a silent drift channel. Cheap to enforce, robust against future port-renumbering.

---

## 7. Body-Header Consistency Validation

After extracting header values and body values, the parser verifies TWO invariants:

| # | Invariant | Failure mode |
|---|---|---|
| 1 | `header.model_handle == body.MODEL_value` | `body_header_mismatch:model_handle` (report both values) |
| 2 | `header.port == int(body.PORT_value)` | `body_header_mismatch:port` (report both values) |

Either mismatch = hard fail for this script. This is the **core invariant** AP-b1 establishes: the metadata block is not an isolated assertion; it is verified against the script's runtime behavior.

---

## 8. Placement in Script

The block MUST appear:
- **After** the shebang (`#!/bin/bash`).
- **Before** any non-comment statement (including `source ~/.config/gepetto/secrets.env`, variable assignments, `set -e`, etc.).
- Pre-existing comment banners (`# ===...===`, `# DRIFT GUARD: ...`) MAY remain adjacent. Placement relative to the block is operator's choice; the parser is agnostic to surrounding comments.

**Illustrative layout (non-normative):**

```bash
#!/bin/bash
# ============================================================================
# vllm_qwen32b_start.sh — legacy file banner (optional, may remain)
# ============================================================================

# ┌─ GEPETTO PROFILE METADATA ─
# profile_alias: local2.vllm.qwen332b
# device_id: local2
# model_alias: qwen332b
# model_handle: nvidia/Qwen3-32B-NVFP4
# runtime: vllm
# container_image: nvcr.io/nvidia/vllm:26.03.post1-py3
# port: 8001
# └──

# Load HuggingFace token
source ~/.config/gepetto/secrets.env

CONTAINER_NAME="vllm_qwen32b"
MODEL="nvidia/Qwen3-32B-NVFP4"
PORT=8001
# ... rest of script unchanged
```

---

## 9. Complete Example Block

Canonical block for `local2.vllm.qwen332b` including one optional field:

```
# ┌─ GEPETTO PROFILE METADATA ─
# profile_alias: local2.vllm.qwen332b
# device_id: local2
# model_alias: qwen332b
# model_handle: nvidia/Qwen3-32B-NVFP4
# runtime: vllm
# container_image: nvcr.io/nvidia/vllm:26.03.post1-py3
# port: 8001
# last_updated: 2026-04-18
# └──
```

---

## 10. Error Matrix

Parser behavior per defect class. "Skip (silent)" = non-blocking, no report entry. "Hard-fail" = reported in sync output, script excluded from apply, non-zero exit on `--verify-all`.

| # | Condition | Mode | Severity | Report code |
|---|---|---|---|---|
| 1 | No block found (any script) | `--dry-run`, `--apply` | skip (silent) | — |
| 1' | No block found (`*_start.sh`) | `--verify-all` | hard-fail | `missing_profile_block` |
| 1" | No block found (helper) | `--verify-all` | skip (silent, expected) | — |
| 2 | Block present but YAML invalid | any | hard-fail | `yaml_parse_error` (with line number) |
| 3 | Mandatory field missing | any | hard-fail | `missing_field:<field_name>` |
| 4 | Field regex/constraint violated | any | hard-fail | `field_invalid:<field_name>` |
| 5 | Alias segment ≠ field value (device_id/runtime/model_alias) | any | hard-fail | `alias_segment_mismatch:<which>` |
| 6 | `MODEL=` missing from body | any | hard-fail | `model_body_missing` |
| 7 | `MODEL=` violates strict rule (§5.2) | any | hard-fail | `model_body_invalid` |
| 8 | `PORT=` missing from body | any | hard-fail | `port_body_missing` |
| 9 | `PORT=` violates strict rule (§6.2) or range (§6.3) | any | hard-fail | `port_body_invalid` |
| 10 | Multiple blocks in one script | any | hard-fail | `duplicate_block` |
| 11 | Multiple top-level `MODEL=` or `PORT=` lines | any | hard-fail | `duplicate_body_assignment:<var>` |
| 12 | `header.model_handle` ≠ body `MODEL=` | any | hard-fail | `body_header_mismatch:model_handle` |
| 13 | `header.port` ≠ body `PORT=` | any | hard-fail | `body_header_mismatch:port` |
| 14 | Unknown additional field in block | any | ignore | — (pass-through, forward-compat) |

**Operator response flow:** Hard-fails are reported by `admin sync-profiles --dry-run` and `--verify-all`. Operator edits script, re-runs. Sync is idempotent — re-running after fix proceeds cleanly.

---

## Change Log

| Version | Date | Change |
|---|---|---|
| 1.0 | 2026-04-18 | Initial draft. |
| 1.1 | 2026-04-18 | Review integration (ChatGPT + Gemini). Added: (a) three-stage body contracts for MODEL= and PORT= with explicit forbidden-pattern list, (b) PORT-parity invariant, (c) whitelist-based missing-block handling under `--verify-all`, (d) explicit duplicate-block counting semantics, (e) precise `"# "` prefix stripping (not `lstrip`), (f) YAML-quoting reminder for `notes`, (g) `unknown additional field` terminology correction. |
| 1.2 | 2026-04-18 | Second review integration. Replaced §5/§6 three-stage forbidden-pattern lists with two-stage full-line strict regexes (one regex per quote-form). Eliminates: (a) Markdown-regex escape bug (`\|` → `|` moot), (b) ambiguity of "trailing content after value", (c) implementation drift risk from 7 separate checks. Added "parser honesty" language about bash-blind scanning. |
