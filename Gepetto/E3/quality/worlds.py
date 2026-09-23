# ---
# Header_Standard: "V1.4"
# Title: "Declared Dependency Worlds"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.E3.QualityWorlds"
# FilePath: "Gepetto/E3/quality/worlds.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "The one declaration of which test trees run in a dependency world other than the root venv, which provider carries that world, and how its interpreter identity is derived from the root one."
# DocID: "bl147-e3-quality-worlds-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityIdentity"]
# DependsOn: []
# ---

"""Declared dependency worlds (BL-147 AP-1b).

A world is a PROVIDER. The catalog already binds one `ExecutionContext` per
provider, and `pytest_elevated` is the precedent: the same kind of member, run
by a provider whose context overrides one field. A world overrides
`interpreter_identity` instead of `privilege`, so a plan batch declares its
interpreter without any new field -- the ExecutionContext, ProviderBatch and
EvidencePlan schemas are untouched.

The world interpreter is derived from the ROOT interpreter's location, never
from `worktree_identity`. Lane 2 owns no `.venv` (D23) and runs the primary's
root interpreter; deriving from that path binds it to the primary's world venv
the same way, instead of to a venv the lane is forbidden to own.
"""

from __future__ import annotations

from pathlib import Path

from .identity import ContractError

#: world -> the repository tree whose tests run in it. The ONLY enumeration.
WORLD_ROOTS: dict[str, str] = {"assessment": "Gepetto/E3/assessment"}

ASSESSMENT_PYTEST_PROVIDER = "pytest_assessment"
#: provider -> world. A provider not listed here runs in the root world.
WORLD_PROVIDERS: dict[str, str] = {ASSESSMENT_PYTEST_PROVIDER: "assessment"}
#: provider -> member-id prefix (without the trailing colon).
WORLD_MEMBER_PREFIXES: dict[str, str] = {ASSESSMENT_PYTEST_PROVIDER: "pytest-assessment"}

_VENV_INTERPRETERS = (
    (".venv", "Scripts", "python.exe"),
    (".venv", "bin", "python"),
    (".venv", "bin", "python3"),
)


def split_interpreter_identity(identity: str) -> tuple[Path, str]:
    """`<path>|<major.minor>` -> (path, version). Fail-closed on any other shape."""
    if not isinstance(identity, str) or identity.count("|") != 1:
        raise ContractError(f"interpreter identity {identity!r} is not '<path>|<major.minor>'")
    path, version = identity.split("|")
    if not path or not version:
        raise ContractError(f"interpreter identity {identity!r} is not '<path>|<major.minor>'")
    return Path(path), version


def world_interpreter(root_interpreter: Path, world: str) -> Path:
    """The world's venv interpreter beside the root venv that `root_interpreter` is.

    `<X>\\.venv\\Scripts\\python.exe` -> `<X>\\<world root>\\.venv\\Scripts\\python.exe`.
    Anything that is not a root-venv interpreter cannot be mapped and is refused:
    a world binding is derived or it does not exist.
    """
    root = WORLD_ROOTS.get(world)
    if root is None:
        raise ContractError(f"unknown dependency world {world!r}")
    tail = tuple(part.lower() for part in root_interpreter.parts[-3:])
    for shape in _VENV_INTERPRETERS:
        if tail == tuple(part.lower() for part in shape):
            return root_interpreter.parents[2].joinpath(*root.split("/"), *shape)
    raise ContractError(
        f"cannot derive the {world!r} world interpreter: {str(root_interpreter)!r} "
        "is not a root .venv interpreter"
    )


def world_interpreter_identity(root_identity: str, world: str) -> str:
    """Catalog-side derivation: same version label, world venv path.

    TOTAL on purpose. `ExecutionContext.interpreter_identity` is free text in the
    frozen contract, and building a catalog must not start refusing contexts it
    accepted before. An identity that is not a root-venv interpreter therefore
    yields an `unbound:` identity no interpreter can ever measure to, so a world
    batch planned from it fails closed at execution (`measure_world_identity`
    derives the path strictly and refuses), never at catalog construction.
    """
    if world not in WORLD_ROOTS:
        raise ContractError(f"unknown dependency world {world!r}")
    try:
        path, version = split_interpreter_identity(root_identity)
        return f"{world_interpreter(path, world)}|{version}"
    except ContractError:
        return f"unbound:{world}:{root_identity}"


def pytest_provider_for(selector: str) -> tuple[str, str]:
    """(provider, member prefix) that must run an ordinary pytest selector.

    For builders that place a caller's suite by path: a selector under a world
    root belongs to that world's provider, anything else to plain `pytest`.
    """
    world = world_of_selector(selector)
    if world is None:
        return "pytest", "pytest"
    provider = next(p for p, w in WORLD_PROVIDERS.items() if w == world)
    return provider, WORLD_MEMBER_PREFIXES[provider]


def world_of_selector(selector: str) -> str | None:
    """The world whose root holds this selector's path, or None for the root world."""
    path = selector.partition("::")[0].replace("\\", "/")
    for world, root in WORLD_ROOTS.items():
        if path == root or path.startswith(root + "/"):
            return world
    return None
