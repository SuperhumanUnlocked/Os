"""The D20 Language Sensitivity pairs (BL-158 AP-5, WO-5-A; concept D20).

English stays the default everywhere else. This stage reuses two cheap,
already useful cases, each sent as semantically equivalent English and German
prompts: one Reasoning case and one Coding case, four rows.

- The EN prompt is the source case's prompt, byte for byte.
- The DE prompt says the same in German. Machine-read answer contracts stay
  literal in both languages (`ANSWER: <answer>`, `FILE: <path>`): the oracle
  reads them, so translating them would change the oracle, not the language.
- Each task keeps its source task's assets and `expected`, so the source
  instrument's solver and scorer judge both languages: one oracle per pair.

Task identities bind the prompts and the source's assets; this module's
location is in none of them.
"""
from __future__ import annotations

from typing import Any

from ...contracts import AssessmentTask
from ..coding.items import coding_case, coding_tasks
from ..reasoning.items import reasoning_tasks

LANGUAGES = ("EN", "DE")
#: The pairs in run order: `pair` -> (source instrument, source case).
PAIRS = (
    ("d20-reasoning-clock", "reasoning", "r2-clock-trap-base"),
    ("d20-coding-moving-average", "coding", "code-rep-moving-average"),
)

_REASONING_DE = {
    "r2-clock-trap-base": (
        "Ein Workshop beginnt um 08:05. Er besteht aus drei Einheiten von 45, 35 und 20 Minuten, "
        "direkt hintereinander, ohne Pausen. Um wie viel Uhr endet er? Antworte im Format HH:MM.\n"
        "Denke es Schritt für Schritt durch und gib deine endgültige Antwort in der letzten Zeile "
        "in der Form `ANSWER: <answer>` an."),
}
_CODING_DE_STATEMENT = {
    "code-rep-moving-average": (
        "Fehlerbericht: `moving_average([1, 2, 3, 4], 2)` liefert [1.5, 2.5] -- das letzte Fenster "
        "fehlt. Repariere `series.py`."),
}


def _coding_prompt_de(case_id: str) -> str:
    """`coding.items.prompt` in German: the same files, rules and answer format."""
    case = coding_case(case_id)
    allowed = ", ".join(f"`{path}`" for path in case.allowed_writes)
    shown = "\n\n".join(f"FILE: {path}\n```python\n{text}```" if path.endswith(".py")
                        else f"FILE: {path}\n```\n{text}```" for path, text in sorted(case.fixture.items()))
    return (
        f"{_CODING_DE_STATEMENT[case_id]}\n\n"
        f"Das Repository:\n\n{shown}\n\n"
        "Regeln:\n"
        "- Verwende nur die Standardbibliothek von Python 3.12; kein Netzwerk, keine Dateien, keine Ausgaben "
        "mit print.\n"
        f"- Du darfst nur {allowed} ändern. Ändere die Tests nicht.\n"
        f"- Die öffentlichen Tests laufen mit `{' '.join(case.manifest['public']['command'])}`; "
        "versteckte Tests prüfen weitere Eingaben desselben Verhaltens.\n\n"
        "Antwortformat: Schreibe für jede Datei, die du änderst, eine Zeile `FILE: <path>`, gefolgt vom "
        "vollständigen neuen Inhalt dieser Datei in einem einzigen Codeblock. Nichts anderes in deiner "
        "Antwort wird gelesen."
    )


def _sources() -> dict[str, AssessmentTask]:
    wanted = {case for _pair, _instrument, case in PAIRS}
    return {task.task_id: task for task in (*reasoning_tasks(), *coding_tasks()) if task.task_id in wanted}


def _prompt(instrument: str, source: AssessmentTask, language: str) -> str:
    if language == "EN":
        return source.inputs["prompt"]
    if instrument == "reasoning":
        return _REASONING_DE[source.task_id]
    return _coding_prompt_de(source.task_id)


def _task(pair: str, instrument: str, source: AssessmentTask, language: str) -> AssessmentTask:
    assets: dict[str, Any] = {key: value for key, value in source.to_dict()["assets"].items()
                              if key != "judge_rubric"}
    assets["language_item"] = {"pair": pair, "language": language, "instrument": instrument,
                               "source": source.task_id, "source_task_identity": source.task_identity}
    return AssessmentTask.create(
        task_id=f"{pair}-{language.lower()}", task_version="1.0.0", dimension=source.dimension,
        inputs={"prompt": _prompt(instrument, source, language)}, assets=assets,
        expected=source.to_dict()["expected"],
    )


def language_tasks() -> tuple[AssessmentTask, ...]:
    """The four rows in run order: each pair EN, then DE. Deterministic identities."""
    sources = _sources()
    return tuple(_task(pair, instrument, sources[case], language)
                 for pair, instrument, case in PAIRS for language in LANGUAGES)
