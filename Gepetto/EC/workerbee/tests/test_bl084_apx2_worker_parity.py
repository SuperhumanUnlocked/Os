# ---
# Header_Standard: "V1.4"
# Title: "S5 Worker-Channel Parity for Stale-Safe Edits"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.Bl084Apx2WorkerParity"
# FilePath: "Gepetto/EC/workerbee/tests/test_bl084_apx2_worker_parity.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   BL-084 AP-X-2. The Worker channel must serve access_edit_range exactly as
#   MCP does: read results hand the model file_sha256 (the operand of the next
#   call), the three typed refusals render their OWN remediation rather than the
#   generic class text, and the tools block names where base_sha256 comes from.
# DocID: "bl084-apx2-worker-parity-v1"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ToolResultProjection"
#   - "Gepetto.EC.WorkerBee.ToolDecode"
#   - "Gepetto.EC.WorkerBee.ToolSchema"
# DependsOn:
#   - "pip:pytest"
# ---

"""Worker-channel parity for the stale-safe edit surface.

Written against a live Worker smoke (2026-09-16, Qwen3-32B-NVFP4) in which the
model called access_read, then access_edit_range with
``base_sha256=e3b0c442...b855`` -- sha256("") -- and was refused. It held no sha
because the read projection never handed it one, and the refusal it then read
told it to "rebuild the call against the file's current content", which names no
argument. Both halves are asserted here, plus the tools-block text that tells it
where the value comes from in the first place.
"""

from __future__ import annotations

import json

import pytest

from Gepetto.E3.comms_harness import measure as measure_mod
from Gepetto.EC.contracts import tool_failure_contract as _failure
from Gepetto.EC.contracts.domains import fileops as _fileops
from Gepetto.EC.file_service.file_ops import ClientLimits, FileOperations
from Gepetto.EC.file_service.path_resolver import resolve
from Gepetto.EC.workerbee.tool_decode import decode_tool_failure
from Gepetto.EC.workerbee.tool_result_projection import (
    envelope_to_result,
    llm_tool_content,
    success_envelope_from_200,
)
from Gepetto.EC.workerbee.tool_schema import format_openai_tools

# The three typed refusals access_edit_range answers with (BL-084 AP-1).
EDIT_TOKENS: tuple[str, ...] = tuple(r.name for r in _fileops.EDIT_FAILURE_REASONS)

# The producer puts file_sha256 on these reads; read_preview/read_tail leave it
# None (FileOperations at BL-128 AP-6), which is the "absent" case below.
RANGE_READ_TOOLS: tuple[str, ...] = ("access_read", "access_read_range")
NO_SHA_READ_TOOLS: tuple[str, ...] = ("access_read_preview", "access_read_tail")

_OPS = FileOperations()
_OPEN = ClientLimits(max_lines=0, max_bytes=0)


def _s1_read_body(root, tool: str, content: str = "one\ntwo\nthree\n") -> str:
    """A real S1 single-file read body (FileOperations output flattened as the
    HTTP projection does, BL-128 AP-6)."""
    f = root / "f.txt"
    f.write_text(content, encoding="utf-8", newline="\n")
    rp = resolve(root, f.name)
    n = content.count("\n") or 1
    if tool == "access_read":
        result = _OPS.read_file(rp, _OPEN)
    elif tool == "access_read_range":
        result = _OPS.read_range(rp, 1, n, _OPEN)
    elif tool == "access_read_preview":
        result = _OPS.read_preview(rp, n, _OPEN)
    else:
        result = _OPS.read_tail(rp, n, _OPEN)
    return json.dumps({"status": "success", **result.to_dict()})


def _model_sees(body_text: str, tool: str, max_chars: int = 10_000) -> dict:
    """What lands in the LLM messages array for this S1 response."""
    envelope = success_envelope_from_200(body_text, tool, "toolcall-0001", max_chars)
    return llm_tool_content(envelope_to_result(envelope))


# ============================================================================
# M2 -- the read hands over the operand of the next call
# ============================================================================


class TestWorkerReadCarriesFileSha256:
    """The value access_edit_range takes as base_sha256 has to reach the model.

    S1 has put `file_sha256` on both read surfaces since WO-1-B M5, but only MCP
    and HTTP consumed it: the worker projection lifted the LINE metadata out of
    the payload and dropped the sha, so the one value the model cannot compute
    was the one value it never saw.
    """

    @pytest.mark.parametrize("tool", RANGE_READ_TOOLS)
    def test_the_model_sees_the_sha(self, tool: str, tmp_path) -> None:
        body = _s1_read_body(tmp_path, tool)
        sha = json.loads(body)["file_sha256"]
        assert len(sha) == 64
        assert _model_sees(body, tool)["file_sha256"] == sha

    @pytest.mark.parametrize("tool", RANGE_READ_TOOLS)
    def test_a_char_cut_cannot_eat_it(self, tool: str, tmp_path) -> None:
        """Why it is an envelope field and not left inside `content`: the worker
        cuts content to the result budget, and a sha carried in the cut region
        would vanish exactly on the large files an edit most needs it for."""
        body = _s1_read_body(tmp_path, tool, content="x" * 5000 + "\n")
        seen = _model_sees(body, tool, max_chars=64)
        assert seen["file_sha256"] == json.loads(body)["file_sha256"]
        assert seen["content_char_truncated"] is True

    @pytest.mark.parametrize("tool", NO_SHA_READ_TOOLS)
    def test_a_read_without_a_sha_omits_the_key(self, tool: str, tmp_path) -> None:
        """Absent, not null: a key whose value is None reads to a model as a
        value it may pass on, and sha256(None) is the failure this AP fixes.
        The producer's preview/tail bodies carry file_sha256 = None."""
        body = _s1_read_body(tmp_path, tool)
        assert json.loads(body)["file_sha256"] is None
        assert "file_sha256" not in _model_sees(body, tool)

    def test_a_non_read_tool_is_untouched(self, tmp_path) -> None:
        (tmp_path / "x.txt").write_text("abc", encoding="utf-8")
        body = json.dumps({"status": "success", **_OPS.stat(resolve(tmp_path, "x.txt"))})
        assert "file_sha256" not in _model_sees(body, "access_stat")


# ============================================================================
# M2 -- the three refusals read the same on both channels
# ============================================================================


def _worker_refusal(token: str) -> dict:
    """Decode the wire body the Router emits for a typed refusal. The Router
    puts the TOKEN on the wire as `failure_class` (tool_decode._FAILURE_CLASS_MAP
    is what folds it onto a taxonomy member)."""
    decoded = decode_tool_failure(
        422, {"status": "error", "failure_class": token, "reason": f"{token}: detail"}
    )
    return {
        "remediation": decoded.remediation,
        "failure_class": decoded.failure_class,
    }


class TestRefusalParityWithMcp:
    """Byte-identical remediation on both channels.

    The allowed channel difference is `issue.code`, which the worker projection
    declines by policy (`_FAILURE_EMISSION_POLICY[WORKER_PROJECTION]`: the worker
    keys budgets on failure_class and a second identifier it does not consume
    would be surface without a consumer). Remediation is not in that set.
    """

    @pytest.mark.parametrize("token", EDIT_TOKENS)
    def test_the_remediation_is_byte_identical(self, token: str) -> None:
        mcp = _failure.remediation_for(_failure.MCP_PROJECTION, token)
        worker = _worker_refusal(token)["remediation"]
        assert worker == mcp
        assert worker.encode("utf-8") == mcp.encode("utf-8")

    @pytest.mark.parametrize("token", EDIT_TOKENS)
    def test_it_is_not_the_generic_class_text(self, token: str) -> None:
        """The observed defect, pinned. Each token's text names the argument to
        correct; the class text it replaced named none of them."""
        worker = _worker_refusal(token)
        generic = _failure.canonical_remediation(worker["failure_class"])
        assert worker["remediation"] != generic

    def test_stale_base_names_the_sha_and_the_reread(self) -> None:
        """The exact sentence the smoke should have shown."""
        text = _worker_refusal(_fileops.STALE_BASE.name)["remediation"]
        assert "base_sha256" in text
        assert "Read the file again" in text

    @pytest.mark.parametrize("token", EDIT_TOKENS)
    def test_the_budget_key_is_still_the_taxonomy_member(self, token: str) -> None:
        """Remediation moved; the control-flow field did NOT. The loop budget is
        keyed on failure_class, so a token leaking into it would silently change
        retry policy -- which this AP is explicitly not doing."""
        fc = _worker_refusal(token)["failure_class"]
        assert fc in {c.value for c in _failure.FailureClass}
        assert fc != token

    def test_a_class_only_failure_keeps_the_class_text(self) -> None:
        """No token on the wire -> nothing to prefer, so the class text stands."""
        decoded = decode_tool_failure(
            422, {"status": "error", "failure_class": "write_integrity_error"}
        )
        assert decoded.remediation == _failure.canonical_remediation(
            "write_integrity_error"
        )

    def test_an_unrelated_token_is_unaffected(self) -> None:
        """edit_invalid is a Hub token with no fileops declaration, so it keeps
        resolving through its class exactly as before."""
        decoded = decode_tool_failure(
            422, {"status": "error", "failure_class": "edit_invalid"}
        )
        assert decoded.remediation == _failure.canonical_remediation(
            decoded.failure_class
        )

    def test_every_declared_token_has_authored_prose(self) -> None:
        """The preference is only safe because this holds: an unregistered token
        would fall through to the class rather than to the UNKNOWN sentinel, and
        this pins that none of them needs that fallback today."""
        for reason in _fileops.FAILURE_REASONS:
            assert _failure.has_canonical_remediation(reason.name), reason.name


# ============================================================================
# M2 + M4 -- the tools block, and what it costs
# ============================================================================


def _worker_tool(name: str) -> dict:
    return next(
        t["function"] for t in format_openai_tools() if t["function"]["name"] == name
    )


class TestWorkerToolsBlockNamesTheShaSource:
    def test_base_sha256_names_where_the_value_comes_from(self) -> None:
        """A model that is told the parameter exists but not where to get it
        invents one; the smoke invented sha256("")."""
        described = _worker_tool("access_edit_range")["parameters"]["properties"][
            "base_sha256"
        ]["description"]
        assert "file_sha256 from your last read" in described

    @pytest.mark.parametrize("token", EDIT_TOKENS)
    def test_the_refusal_tokens_are_named(self, token: str) -> None:
        """Naming them is what lets a model map a refusal back to the argument
        it must change."""
        described = _worker_tool("access_edit_range")["parameters"]["properties"][
            "base_sha256"
        ]["description"]
        assert token in described

    def test_the_channel_ceiling_still_holds(self) -> None:
        """AP-X-2 changed no catalog text, so this is a no-movement receipt.
        Rebased at BL-128 AP-4: +28 B, the file_pattern case-policy sentence."""
        block = measure_mod.json_bytes(format_openai_tools())
        assert block == 8427
        assert block <= 8738


# ============================================================================
# BL-128 AP-2 -- a producer's reduction reaches the Worker unchanged
# ============================================================================


def _s1_search_body(root, matches: int) -> str:
    """A real access_search_content body cut at `matches` (N+1 present), so it
    carries the producer's own result_limit reduction."""
    (root / "hits.txt").write_text(("needle " * 8 + "\n") * (matches + 1),
                                   encoding="utf-8", newline="\n")
    result = _OPS.search_content(resolve(root, "."), "needle", max_results=matches)
    return json.dumps({"status": "success", **result})


class TestWorkerCarriesToolReduction:
    """Channel parity for the new fact: what MCP and HTTP hand over, the Worker
    receives intact -- as the head of its reduction chain, consumed rather
    than forwarded (BL-128 AP-3). When its own budget cuts, its event follows
    the tool's; the model sees the guidance, never the `reduction` object."""

    @pytest.mark.parametrize("max_chars,worker_cut", [(100_000, False), (1_500, True)])
    def test_the_tool_event_heads_the_chain(
        self, max_chars: int, worker_cut: bool, tmp_path,
    ) -> None:
        body = _s1_search_body(tmp_path, 20)
        envelope = success_envelope_from_200(
            body, "access_search_content", "toolcall-0001", max_chars,
        )
        tool_event = json.loads(body)["reduction"]["events"][0]
        assert envelope.reduction_events[0] == tool_event
        stages = [e["stage"] for e in envelope.reduction_events]
        assert stages == (["tool", "worker"] if worker_cut else ["tool"])
        assert "reduction" not in json.loads(envelope.data)
        seen = llm_tool_content(envelope_to_result(envelope))
        assert "reduction" not in seen
        assert "reduction" not in json.loads(seen["data"])
        assert seen["continuation_hint"].startswith(
            "Returned 20 matches" if worker_cut else "Showing 20 matches"
        )
