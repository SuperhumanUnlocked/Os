"""The seeded generator of the Context minimum screen (WO-1-F6, `context-probe-generator-v1`).

`render(spec)` turns one frozen probe spec (`probes.json`) into its prompt, and
the same spec always gives the same bytes: every choice comes from one
`random.Random(spec["seed"])` and from the fixed vocabularies below. The
frozen fixture is the spec plus the sha256 of the rendered prompt; `items`
refuses a probe whose rendering moved.

The document is an operations log:
1. filler sentences until `target_characters` is reached;
2. distractor facts (`distractors.count`, the DISTRACTOR_DENSITY factor), the
   probe's own fact template filled with other entities and values, at seeded
   positions;
3. the required facts (REQUIRED_SPANS), each at its declared fraction of the
   log (POSITION).

SEMANTIC_DISTANCE is the gap between the question's wording and the fact's;
it lives in the spec's `question`, not here.
"""
from __future__ import annotations

import random
from typing import Any, Mapping

GENERATOR = "context-probe-generator-v1"
_PEOPLE = ("Avery", "Bruno", "Chiara", "Dmitri", "Elif", "Farah", "Goran", "Hana", "Ines", "Jonas", "Kemal", "Lena",
           "Marek", "Nadia", "Oskar", "Priya", "Quentin", "Rosa", "Sven", "Tamsin")
_OBJECTS = ("pallet jack", "label printer", "loading ramp", "forklift", "conveyor belt", "barcode scanner",
            "cold-room door", "dock light", "shrink wrapper", "weighing scale", "roller shutter", "dispatch tablet")
_STATES = ("working normally", "due for service", "cleaned", "recalibrated", "moved to bay four", "inspected",
           "left unchanged", "logged for review")
_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
_COLOURS = ("grey", "blue", "yellow", "green", "red", "white")
_FILLER = (
    "{person} checked the {colour} {object} on {day} and found it {state}.",
    "On {day} {person} wrote that the {object} near the east gate was {state}.",
    "The {object} in aisle {number} was {state} after {person} looked at it on {day}.",
    "{person} asked on {day} whether the {colour} {object} could be {state} before the next shift.",
    "Shift note from {day}: the {object} was {state}, according to {person}.",
    "{person} counted {number} cartons beside the {colour} {object} on {day}.",
)
#: Entities a distractor may name; a probe's own entities are never drawn.
ENTITIES = ("Harbor", "Quarry", "Ridge", "Delta", "Summit", "Lakeside", "Northgate", "Willow", "Granite", "Meadow",
            "Pinecrest", "Riverside", "Bayview", "Copper", "Falcon", "Ironwood", "Juniper", "Kestrel", "Linden",
            "Marlow", "Oakfield", "Pebble", "Redwood", "Saltmarsh", "Thistle", "Upland", "Vale", "Westbrook",
            "Elm Street", "Mill Lane", "Station Road", "Canal Row")
_LETTERS = "ABCDEFGHJKLMNPRSTUVWXYZ"


def _value(kind: str, rng: random.Random) -> str:
    if kind == "code":
        return f"{rng.choice(_LETTERS)}{rng.randint(1, 9)}-{rng.randint(1000, 9999)}"
    if kind == "time":
        return f"{rng.randint(5, 11):02d}:{rng.choice((0, 10, 20, 30, 40, 50)):02d}"
    if kind == "weight":
        return str(rng.randint(20, 160))
    raise ValueError(f"unknown distractor value kind {kind!r}")


def _filler(rng: random.Random) -> str:
    return rng.choice(_FILLER).format(person=rng.choice(_PEOPLE), colour=rng.choice(_COLOURS),
                                      object=rng.choice(_OBJECTS), state=rng.choice(_STATES),
                                      day=rng.choice(_DAYS), number=rng.randint(2, 48))


def document(spec: Mapping[str, Any]) -> str:
    """The log of one probe: filler, seeded distractors, the required facts at their positions."""
    rng = random.Random(spec["seed"])
    facts = list(spec["facts"])
    distractors = spec["distractors"]
    protected = set(spec["entities"])
    forbidden = {str(value) for value in spec["oracle"]["values"]}
    sentences: list[str] = []
    budget = spec["target_characters"] - sum(len(fact["text"]) + 1 for fact in facts)
    while sum(len(item) + 1 for item in sentences) < budget:
        sentences.append(_filler(rng))
    others = [name for name in ENTITIES if name not in protected]
    for _ in range(distractors["count"]):
        value = _value(distractors["kind"], rng)
        while value in forbidden:
            value = _value(distractors["kind"], rng)
        sentence = distractors["template"].format(entity=rng.choice(others), value=value, **distractors.get("fixed", {}))
        sentences.insert(rng.randint(0, len(sentences)), sentence)
    # The required facts last, at their fractions of the final log (earliest first keeps the indexes right).
    for fact in sorted(facts, key=lambda item: item["position"]):
        sentences.insert(round(fact["position"] * len(sentences)), fact["text"])
    paragraphs = [" ".join(sentences[i:i + 6]) for i in range(0, len(sentences), 6)]
    return "\n\n".join(paragraphs)


def render(spec: Mapping[str, Any]) -> str:
    """The whole prompt of one probe."""
    return ("Read the operations log below, then answer the question after it.\n\n"
            f"=== LOG START ===\n{document(spec)}\n=== LOG END ===\n\n"
            f"Question: {spec['question']}\n"
            "Answer from the log only. End your reply with one line of the form: ANSWER: <answer>")
