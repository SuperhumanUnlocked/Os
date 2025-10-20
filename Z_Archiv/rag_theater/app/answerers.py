from __future__ import annotations
from dataclasses import dataclass

from app.ollama_client import generate

DEFAULT_SYSTEM = (
    "You are a concise, precise assistant. "
    "Use only the provided CONTEXT to answer. "
    "If the context is insufficient, say so briefly."
)

def _build_prompt(context_text: str, question: str) -> str:
    return (
        "CONTEXT:\n"
        + context_text.strip()
        + "\n\nQUESTION:\n"
        + question.strip()
        + "\n\nINSTRUCTIONS:\n"
        "• Answer directly, 3–6 sentences.\n"
        "• Cite nothing outside the context.\n"
        "• If context is insufficient, say 'Insufficient context.'"
    )

@dataclass
class LocalAnswerer:
    model: str = "qwen2.5:7b-instruct"  # passe an (z.B. llama3.2:11b)
    system: str = DEFAULT_SYSTEM
    timeout: float = 60.0

    def answer(self, context_text: str, question: str) -> str:
        prompt = _build_prompt(context_text, question)
        return generate(self.model, prompt, system=self.system, timeout=self.timeout)
