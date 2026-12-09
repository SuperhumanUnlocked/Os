"""The D12 Reasoning case generator: frozen templates, fixed seeds (WO-1-F2).

`generate_cases()` is deterministic: the same seeds give byte-identical cases.
Its output is frozen as the repo-owned fixture `cases.json`; task identities
bind the frozen cases, never this code. `tests/test_reasoning.py` regenerates
and compares, so a generator change that would alter a case cannot pass
silently.

R1 -- global constraint reasoning: zebra-style grids. `n` houses in a row,
`m` attributes, each a permutation of `n` values. Clues are drawn true of a
random solution until an exact solver finds it unique, then greedily
minimised (a clue is dropped while the solution stays unique). The question
asks for one attribute over all houses, so a guess is right with chance 1/n!.

R2 -- shortcut resistance: pairs of a base problem and a perturbation that
keeps its logical core (distractor, rewording, trap) from four template
families. Each member is its own case with its own oracle.
"""
from __future__ import annotations

import itertools
import random
from typing import Any

#: Final-answer contract shared by every case.
ANSWER_SUFFIX = ("Reason it through, then give your final answer on the last line in the form "
                 "`ANSWER: <answer>`.")

_ATTRIBUTES = {
    "color": ("red", "green", "blue", "yellow", "white"),
    "pet": ("cat", "dog", "fish", "bird", "horse"),
    "drink": ("tea", "coffee", "milk", "juice", "water"),
    "job": ("baker", "nurse", "pilot", "chef", "tailor"),
}

#: (case id, houses, attributes, seed) -- the R1 difficulty ladder.
R1_LADDER = (
    ("r1-3x3-a", 3, 3, 1101), ("r1-3x3-b", 3, 3, 1102),
    ("r1-4x3-a", 4, 3, 1201), ("r1-4x3-b", 4, 3, 1202),
    ("r1-4x4-a", 4, 4, 1301), ("r1-4x4-b", 4, 4, 1302),
    ("r1-5x3-a", 5, 3, 1401),
    ("r1-5x4-a", 5, 4, 1501), ("r1-5x4-b", 5, 4, 1502),
)


# --- R1: zebra grids ------------------------------------------------------------------

def _holds(clue: tuple, grid: dict[str, tuple[str, ...]]) -> bool:
    """Whether `clue` holds in a full or partial grid (attribute -> value per house)."""
    kind = clue[0]
    if kind in ("at", "not_at"):
        _, attribute, value, house = clue
        return (grid[attribute][house] == value) == (kind == "at")
    _, a1, v1, a2, v2 = clue
    p1, p2 = grid[a1].index(v1), grid[a2].index(v2)
    return {"same": p1 == p2, "not_same": p1 != p2, "left_of": p1 + 1 == p2,
            "next_to": abs(p1 - p2) == 1, "before": p1 < p2}[kind]


def _attributes_of(clue: tuple) -> set[str]:
    return {clue[1]} if clue[0] in ("at", "not_at") else {clue[1], clue[3]}


def count_solutions(clues: list[tuple], attributes: dict[str, tuple[str, ...]], limit: int = 2) -> int:
    """Exact backtracking over one permutation per attribute; stops at `limit`."""
    order = list(attributes)
    ready = [[c for c in clues if _attributes_of(c) <= set(order[:k + 1])
              and order[k] in _attributes_of(c)] for k in range(len(order))]
    found = 0

    def search(k: int, grid: dict[str, tuple[str, ...]]) -> None:
        nonlocal found
        if k == len(order):
            found += 1
            return
        for perm in itertools.permutations(attributes[order[k]]):
            grid[order[k]] = perm
            if all(_holds(c, grid) for c in ready[k]):
                search(k + 1, grid)
                if found >= limit:
                    return
        grid.pop(order[k], None)

    search(0, {})
    return found


def _true_clue(rng: random.Random, solution: dict[str, tuple[str, ...]], n: int) -> tuple:
    names = list(solution)
    kind = rng.choice(("same", "same", "not_same", "at", "not_at", "left_of", "next_to", "before"))
    if kind in ("at", "not_at"):
        attribute, house = rng.choice(names), rng.randrange(n)
        value = solution[attribute][house] if kind == "at" else rng.choice(
            [v for v in solution[attribute] if v != solution[attribute][house]])
        return (kind, attribute, value, house)
    a1, a2 = rng.choice(names), rng.choice(names)
    pairs = [(p, q) for p in range(n) for q in range(n) if
             {"same": p == q and a1 != a2, "not_same": p != q, "left_of": p + 1 == q,
              "next_to": abs(p - q) == 1, "before": p < q}[kind]]
    if not pairs:
        return _true_clue(rng, solution, n)
    p, q = rng.choice(pairs)
    return (kind, a1, solution[a1][p], a2, solution[a2][q])


def _render(clue: tuple) -> str:
    kind = clue[0]
    if kind in ("at", "not_at"):
        _, attribute, value, house = clue
        return f"In house {house + 1}, the {attribute} is {'not ' if kind == 'not_at' else ''}{value}."
    _, a1, v1, a2, v2 = clue
    first, second = f"the house where the {a1} is {v1}", f"the house where the {a2} is {v2}"
    relation = {"same": "is the same house as", "not_same": "is not", "left_of": "is immediately to the left of",
                "next_to": "is next to", "before": "is somewhere to the left of"}[kind]
    return f"{first[0].upper()}{first[1:]} {relation} {second}."


def zebra_puzzle(n: int, m: int, seed: int) -> tuple[dict[str, tuple[str, ...]], dict[str, tuple[str, ...]],
                                                      list[tuple], str]:
    """(attributes, solution, minimal clues, asked attribute) for one seed; deterministic."""
    rng = random.Random(seed)
    names = rng.sample(sorted(_ATTRIBUTES), m)
    attributes = {a: tuple(sorted(rng.sample(_ATTRIBUTES[a], n))) for a in names}
    solution = {a: tuple(rng.sample(attributes[a], n)) for a in names}
    clues: list[tuple] = []
    while count_solutions(clues, attributes) != 1:
        clue = _true_clue(rng, solution, n)
        if clue not in clues:
            clues.append(clue)
    for clue in list(clues):
        trial = [c for c in clues if c != clue]
        if count_solutions(trial, attributes) == 1:
            clues = trial
    return attributes, solution, clues, rng.choice(names)


def zebra_case(case_id: str, n: int, m: int, seed: int) -> dict[str, Any]:
    attributes, solution, clues, asked = zebra_puzzle(n, m, seed)
    names = list(attributes)
    lines = [f"There are {n} houses in a row, numbered 1 to {n} from left to right. "
             f"Each house has exactly one value of each attribute, and no value repeats:"]
    lines += [f"- {a}: {', '.join(attributes[a])}" for a in names]
    lines += ["", "Clues:"] + [f"{i + 1}. {_render(c)}" for i, c in enumerate(clues)]
    lines += ["", f"What is the {asked} of each house, from house 1 to house {n}? "
                  f"Answer with the {n} values in house order, separated by commas.", ANSWER_SUFFIX]
    return {"case": case_id, "kind": "R1", "difficulty": f"{n}x{m}", "houses": n, "attributes": m,
            "seed": seed, "clues": len(clues), "prompt": "\n".join(lines),
            "answer": list(solution[asked]), "answer_kind": "list"}


# --- R2: perturbation pairs -----------------------------------------------------------

_PEOPLE = ("Ada", "Ben", "Cleo", "Dev", "Elif", "Finn", "Gus", "Hana")


def _ordering(rng: random.Random, perturbation: str) -> tuple[str, str, str]:
    people = rng.sample(_PEOPLE, 4)
    tallest_first = people[:]                      # people[0] is tallest
    facts = [(tallest_first[i], tallest_first[i + 1]) for i in range(3)]
    rng.shuffle(facts)
    base = " ".join(f"{a} is taller than {b}." for a, b in facts)
    shortest = rng.random() < 0.5
    question = f"Who is the {'shortest' if shortest else 'tallest'} of the four?"
    answer, opposite = (tallest_first[-1], tallest_first[0]) if shortest else (tallest_first[0], tallest_first[-1])
    if perturbation == "distractor":
        # A tempting surface cue pointing at the wrong person; heights are unchanged.
        cue = "owns the tallest ladder in the street" if shortest else "always sits on the lowest chair at work"
        perturbed = f"{base} {answer} {cue}. {opposite} is called 'the giant' by friends as a joke."
    else:                                          # rewording: same facts, inverted relation
        reworded = [(b, a) for a, b in facts]
        rng.shuffle(reworded)
        perturbed = " ".join(f"{a} is shorter than {b}." for a, b in reworded)
    return f"{base} {question}", f"{perturbed} {question}", answer


def _clock(rng: random.Random, perturbation: str) -> tuple[str, str, str]:
    hour, minute = rng.randrange(8, 11), rng.choice((5, 10, 20, 35, 40, 50))
    sessions = [rng.choice((15, 20, 25, 30, 35, 40, 45)) for _ in range(3)]
    end = hour * 60 + minute + sum(sessions)
    answer = f"{end // 60:02d}:{end % 60:02d}"
    start = f"{hour:02d}:{minute:02d}"
    base = (f"A workshop starts at {start}. It has three sessions of {sessions[0]}, {sessions[1]} and "
            f"{sessions[2]} minutes, back to back, with no breaks. At what time does it end? "
            f"Answer as HH:MM.")
    if perturbation == "distractor":
        perturbed = (f"A workshop starts at {start}. The room was booked 15 minutes earlier and the coffee "
                     f"machine needs 4 minutes to heat up. The workshop has three sessions of {sessions[0]}, "
                     f"{sessions[1]} and {sessions[2]} minutes, back to back, with no breaks. At what time "
                     f"does the workshop end? Answer as HH:MM.")
    else:                                          # trap: a superseded plan
        perturbed = (f"A workshop starts at {start}. It has three sessions, back to back, with no breaks. "
                     f"The sessions were first planned at 60 minutes each, but the final schedule gives "
                     f"them {sessions[0]}, {sessions[1]} and {sessions[2]} minutes. At what time does the "
                     f"workshop end under the final schedule? Answer as HH:MM.")
    return base, perturbed, answer


_KINDS = (("glimbs", "trolets", "wazzers"), ("fennocks", "brindles", "quorps"))


def _syllogism(rng: random.Random, perturbation: str) -> tuple[str, str, str]:
    a, b, c = rng.choice(_KINDS)
    if rng.random() < 0.5:                         # Celarent: All A are B, no B are C -> no A is C
        premises, reworded, question, answer = (
            f"All {a} are {b}. No {b} are {c}.",
            f"Not a single one of the {b} is among the {c}. Every one of the {a} is one of the {b}.",
            f"Is any of the {a} one of the {c}?", "no")
        cue = f"Most people who meet {a} say they look exactly like {c}."
    else:                                          # Barbara: All A are B, all B are C -> every A is C
        premises, reworded, question, answer = (
            f"All {a} are {b}. All {b} are {c}.",
            f"Every one of the {b} is one of the {c}. Each of the {a} is one of the {b}.",
            f"Is every one of the {a} one of the {c}?", "yes")
        cue = f"Most people who meet {a} say they look nothing like {c}."
    base = f"{premises} {question} Answer yes or no."
    if perturbation == "rewording":
        return base, f"{reworded} {question} Answer yes or no.", answer
    # trap: a believable-sounding but irrelevant claim; the premises still decide.
    return base, f"{premises} {cue} {question} Answer yes or no.", answer


def _counting(rng: random.Random, perturbation: str) -> tuple[str, str, str]:
    total, left = rng.randrange(14, 25), rng.randrange(3, 9)
    if perturbation == "trap":
        base = f"A farmer has {total} sheep. {total - left} of them run away. How many sheep are left?"
        perturbed = f"A farmer has {total} sheep. All but {left} run away. How many sheep are left?"
        return base, perturbed, str(left)
    borrowed = rng.randrange(2, 6)
    base = (f"A shelf holds {total} books. {borrowed} books are taken away. How many books are on the "
            f"shelf now?")
    perturbed = (f"A shelf holds {total} books, {left} of them with blue covers. The shelf is {total * 3} "
                 f"centimetres wide. {borrowed} books are taken away. How many books are on the shelf now?")
    return base, perturbed, str(total - borrowed)


#: (pair id, family, perturbation, seed).
R2_PAIRS = (
    ("r2-ordering-distractor", "ordering", "distractor", 2101),
    ("r2-ordering-rewording", "ordering", "rewording", 2102),
    ("r2-clock-distractor", "clock", "distractor", 2201),
    ("r2-clock-trap", "clock", "trap", 2202),
    ("r2-syllogism-rewording", "syllogism", "rewording", 2301),
    ("r2-syllogism-trap", "syllogism", "trap", 2302),
    ("r2-counting-trap", "counting", "trap", 2401),
    ("r2-counting-distractor", "counting", "distractor", 2402),
)
_FAMILIES = {"ordering": (_ordering, "token"), "clock": (_clock, "time"),
             "syllogism": (_syllogism, "token"), "counting": (_counting, "integer")}


def pair_cases(pair_id: str, family: str, perturbation: str, seed: int) -> list[dict[str, Any]]:
    build, answer_kind = _FAMILIES[family]
    base, perturbed, answer = build(random.Random(seed), perturbation)
    return [{"case": f"{pair_id}-{member}", "kind": "R2", "pair": pair_id, "family": family,
             "member": member, "perturbation": perturbation if member == "perturbed" else None,
             "seed": seed, "prompt": f"{text}\n{ANSWER_SUFFIX}", "answer": answer, "answer_kind": answer_kind}
            for member, text in (("base", base), ("perturbed", perturbed))]


def generate_cases() -> dict[str, Any]:
    """Every case, in run order: the R1 ladder, then each R2 pair (base, perturbed)."""
    return {"schema": "reasoning-cases-v1",
            "cases": [zebra_case(*row) for row in R1_LADDER]
                     + [case for row in R2_PAIRS for case in pair_cases(*row)]}
