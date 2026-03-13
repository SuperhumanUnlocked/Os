# MCP Tool Docstring Rules

**Audience:** LLMs creating or reviewing MCP tool functions  
**Applies to:** All `@mcp.tool()` decorated functions in Gepetto  
**Max length of this document:** 80 lines (strict)

---

## The Rule

Tool docstrings are **LLM tool-selection prompts**, not API documentation.

**Max 2 sentences. ASCII only. No Args/Returns blocks.**

---

## Allowed Content (exactly 3 types)

| Type | When needed | Example |
|------|------------|---------|
| **Disambiguation** | Tool name alone does not distinguish from siblings | "for a quick preview" (vs tail/range) |
| **Precondition** | Call will fail without this knowledge | "File must exist", "Lines are 1-based" |
| **Surprising behavior** | Result differs from what name implies | "Requires human approval before execution" |

If a sentence does not serve one of these three purposes, delete it.

---

## Forbidden Content

- `Args:` / `Returns:` blocks — redundant to JSON Schema (FastMCP generates schema from type hints)
- Security/implementation details — invisible to calling LLM, wastes tokens
- "Use this tool when..." — only if tool name is genuinely ambiguous
- Encoding/format details — irrelevant for tool selection
- JSON examples in docstring — risk of schema-parsing confusion
- Unicode/emoji — UTF-8 parsing bugs documented in MCP pipeline

---

## Parameter Documentation

Parameter details go in **type annotations**, not docstrings:

```python
# CORRECT: FastMCP extracts this into JSON Schema
def my_tool(
    path: Annotated[str, Field(description="Relative workspace path")],
    lines: int = 80,
) -> dict:
    """Read first N lines for a quick preview."""
```

```python
# WRONG: Args block is redundant, wastes tokens
def my_tool(path: str, lines: int = 80) -> dict:
    """Read first N lines.

    Args:
        path: Relative path to file
        lines: Number of lines

    Returns:
        Dictionary with content
    """
```

---

## ToolAnnotations (when supported)

Use MCP ToolAnnotations for behavioral metadata instead of docstring text:

| Annotation | Read tools | Write tools |
|-----------|-----------|-------------|
| `readOnlyHint` | `True` | `False` |
| `destructiveHint` | `False` | `True` (write) |
| `idempotentHint` | `True` | `True` (write) / `False` (append) |

---

## Checklist (before commit)

- [ ] Max 2 sentences?
- [ ] Every sentence serves Disambiguation, Precondition, or Surprising Behavior?
- [ ] No Args/Returns/Security blocks?
- [ ] ASCII only?
- [ ] Parameter descriptions in Annotated/Field, not docstring?

---

*Based on: MCP Spec (modelcontextprotocol.io), Anthropic Tool Use Guidance, arXiv 2602.14878 (MCP Tool Description Smells), FastMCP Issue #226, Community consensus (Reddit r/mcp, Merge Blog).*
