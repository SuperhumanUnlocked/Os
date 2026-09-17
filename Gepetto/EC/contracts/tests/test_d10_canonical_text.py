# ---
# Header_Standard: "V1.4"
# Title: "D10 Canonical Tool Text Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.Tests.D10CanonicalText"
# FilePath: "Gepetto/EC/contracts/tests/test_d10_canonical_text.py"
# Layer: "Contract"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Makes BL-123 D10/D5 binding instead of documented: worker_description is the
#   single authored tool text and mcp_docstring must be a verbatim, in-order
#   sentence subset of it. Also enforces the MCP docstring house rules (<=2
#   sentences, ASCII) that the catalog header has always stated but nothing
#   checked, and pins the root-agnostic property AP-4a established.
# DocID: "gepetto-contracts-test-d10-canonical-v1"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Contracts.ToolCatalog"
# DependsOn:
#   - "pip:pytest"
# ---

"""D10: one canonical tool text, reduction-only projections.

Before AP-4a the two channels were dual-authored: `worker_description` and
`mcp_docstring` were written separately per tool, so they could and did drift in
claim, not merely in length. D10 unifies the SOURCE — worker_description is the
canonical text — and D5 allows the MCP projection to differ only by mechanical
or justified *reduction*.

"Reduction" is given a checkable meaning here: every sentence of the MCP
docstring must appear verbatim, and in the same order, in the canonical text.
That admits dropping a sentence (the usual case, to honour the <=2-sentence
rule) and forbids rewording, adding a claim, or contradicting one — which is
exactly the drift D10 exists to stop.
"""

from __future__ import annotations

import pytest

from Gepetto.EC.contracts.tool_catalog import _CATALOG

# Paths a task gives are resolved against a governance root that is NOT fixed
# (it is `d:\` today). Tool text that hardcodes a prefix teaches a root that may
# not exist -- the R1/R2 defect AP-4a removed from the system prompt, and which
# must not creep back in through the catalog.
_ROOT_ASSUMING_FRAGMENTS = (
    "Gepetto/",
    "workspace root",
    "relative to workspace",
)


def _sentences(text: str) -> list[str]:
    """Split on sentence boundaries. Deliberately simple: the catalog's house
    style has no abbreviations, and a splitter that cannot be reasoned about
    would make the parity assertion below unreadable."""
    out, current = [], []
    for part in text.replace("\n", " ").split(". "):
        current.append(part)
        out.append(". ".join(current).strip())
        current = []
    return [s if s.endswith(".") else s + "." for s in out if s]


def _both_channel_tools() -> list[str]:
    return [
        name for name, spec in _CATALOG.items()
        if spec.get("worker_description") and spec.get("mcp_docstring")
    ]


class TestReductionOnly:
    @pytest.mark.parametrize("tool", _both_channel_tools())
    def test_mcp_docstring_is_a_verbatim_subset_of_the_canonical(self, tool: str) -> None:
        spec = _CATALOG[tool]
        if spec.get("mcp_brevity_exempt"):
            pytest.skip("brevity-exempt: the docstring documents a protocol")

        canonical = _sentences(spec["worker_description"])
        projected = _sentences(spec["mcp_docstring"])

        # In-order subset: walk the canonical once, consuming matches.
        remaining = list(canonical)
        for sentence in projected:
            assert sentence in remaining, (
                f"{tool}: MCP sentence is not in the canonical text verbatim.\n"
                f"  mcp:       {sentence!r}\n"
                f"  canonical: {spec['worker_description']!r}\n"
                "D10/D5: the MCP docstring may DROP sentences, never reword or "
                "add one -- that is second authoring, which is the drift D10 ends."
            )
            remaining = remaining[remaining.index(sentence) + 1:]

    def test_every_worker_tool_is_covered(self) -> None:
        # 16 worker tools since BL-084 AP-3 (PL R7 granted both new verbs);
        # access_poll is MCP-only and has no canonical twin.
        assert len(_both_channel_tools()) == 16


class TestMcpHouseRules:
    """The catalog header has stated these since BL-122; nothing enforced them."""

    @pytest.mark.parametrize("tool", sorted(_CATALOG))
    def test_docstring_is_ascii(self, tool: str) -> None:
        doc = _CATALOG[tool].get("mcp_docstring")
        if doc:
            assert doc.isascii(), f"{tool}: non-ASCII in mcp_docstring"

    @pytest.mark.parametrize("tool", sorted(_CATALOG))
    def test_docstring_is_at_most_two_sentences(self, tool: str) -> None:
        spec = _CATALOG[tool]
        doc = spec.get("mcp_docstring")
        if not doc or spec.get("mcp_brevity_exempt"):
            return
        assert len(_sentences(doc)) <= 2, (
            f"{tool}: mcp_docstring is {len(_sentences(doc))} sentences; the rule "
            "is <=2 (disambiguation / precondition / surprising behaviour only)"
        )


class TestRootAgnostic:
    """AP-4a removed the pre-move world from the prompt; it must not return via
    the catalog. The governance root is not fixed, so no tool text may assume
    one."""

    @pytest.mark.parametrize("tool", sorted(_CATALOG))
    def test_no_tool_text_assumes_a_root(self, tool: str) -> None:
        spec = _CATALOG[tool]
        for key in ("worker_description", "mcp_docstring"):
            text = spec.get(key)
            if not text or spec.get("mcp_brevity_exempt"):
                continue
            for fragment in _ROOT_ASSUMING_FRAGMENTS:
                assert fragment not in text, (
                    f"{tool}.{key} assumes a workspace root ({fragment!r}). "
                    "Path form is taught once in the system prompt; repeating it "
                    "per tool costs bytes on every turn and goes stale when the "
                    "root changes."
                )

    @pytest.mark.parametrize("tool", sorted(_CATALOG))
    def test_no_param_description_assumes_a_root(self, tool: str) -> None:
        for bucket in ("parameters", "mcp_extra_params"):
            for param, schema in _CATALOG[tool].get(bucket, {}).items():
                text = schema.get("description", "")
                assert "Gepetto/" not in text, (
                    f"{tool}.{param} description hardcodes a 'Gepetto/' prefix"
                )
