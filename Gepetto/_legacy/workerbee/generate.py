# ---
# Header_Standard: "V1.4"
# Title: "Worker Bee Prompt Builder"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.WorkerBee.Generate"
# FilePath: "Gepetto/WorkerBee/generate.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created: "2025-11-09"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Deterministic prompt builder: rag-lite (conversational) vs strict (numbered evidence). Truncates excerpts to 350 chars, top-3 only."
# Version: "1.0.0"
# DocID: "workergenerate00000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.WorkerBee.Types"
# DependsOn: []
# ---
"""
Worker Bee - Prompt Builder

Builds deterministic prompts for Ollama generation without leaking absolute paths.
Modes:
- rag-lite: conversational with inline citations
- strict:   numbered evidence, only use provided snippets
"""

from typing import List
from Gepetto.WorkerBee.types import ScoredSnippet, Mode

MAX_EXCERPT_LENGTH = 350
MAX_SNIPPETS = 3


def build_prompt(query: str, snippets: List[ScoredSnippet], mode: Mode) -> str:
    """
    Build deterministic prompt for Ollama.
    - Uses only top-3 snippets
    - Truncates excerpts to 350 chars
    - Uses repo-relative paths only
    """
    top = snippets[:MAX_SNIPPETS]
    if mode == Mode.STRICT:
        return _build_strict_prompt(query, top)
    return _build_rag_lite_prompt(query, top)


def _build_rag_lite_prompt(query: str, snippets: List[ScoredSnippet]) -> str:
    if not snippets:
        return (
            "You are a helpful assistant answering questions about the Gepetto project.\n\n"
            f"Question: {query}\n\n"
            "Note: No specific context available. Provide a general answer and indicate "
            "that you don't have specific project details."
        )

    lines = []
    for sn in snippets:
        excerpt = _truncate(sn.excerpt)
        fp = _fingerprint(sn)
        lines.append(f"- {excerpt} ({fp})")
    context = "\n".join(lines)

    return (
        "You are a helpful assistant answering questions about the Gepetto project using the provided context.\n\n"
        f"Context:\n{context}\n\n"
        f"Question: {query}\n\n"
        "Instructions: Answer concisely using the context above. Cite file paths inline when referencing "
        'specific information (e.g., "according to Gepetto/WorkerBee/types.py").'
    )


def _build_strict_prompt(query: str, snippets: List[ScoredSnippet]) -> str:
    if not snippets:
        return (
            "You are an assistant that ONLY answers based on provided evidence.\n\n"
            "Evidence: None provided.\n\n"
            f"Question: {query}\n\n"
            "Instructions: You have no evidence available. Clearly state that you cannot answer this question "
            "without relevant project documentation."
        )

    blocks = []
    for i, sn in enumerate(snippets, start=1):
        excerpt = _truncate(sn.excerpt)
        fp = _fingerprint(sn)
        blocks.append(f"[{i}] {excerpt}\n    Source: {fp}")
    evidence = "\n\n".join(blocks)

    return (
        "You are an assistant that ONLY answers based on provided evidence.\n\n"
        f"Evidence:\n{evidence}\n\n"
        f"Question: {query}\n\n"
        "Instructions: Answer using ONLY the evidence above. Reference evidence by number [1], [2], etc. "
        "If the evidence doesn't contain the answer, explicitly say so. Do not use external knowledge."
    )


def _truncate(text: str) -> str:
    if len(text) <= MAX_EXCERPT_LENGTH:
        return text
    return text[: MAX_EXCERPT_LENGTH - 3] + "..."


def _fingerprint(sn: ScoredSnippet) -> str:
    if sn.line_start and sn.line_end:
        return f"{sn.file_path}:{sn.line_start}-{sn.line_end}"
    if sn.line_start:
        return f"{sn.file_path}:{sn.line_start}"
    return sn.file_path
