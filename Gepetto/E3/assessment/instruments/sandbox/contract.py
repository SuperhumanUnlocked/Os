"""The Coding sandbox case contract (BL-158 WO-1-F3a-1, concept D13).

A case is a directory with one `case.json` manifest:

| Key | Rule |
|---|---|
| `schema` | `gepetto.sandbox_case/1` |
| `id` | `[a-z0-9][a-z0-9-]{0,63}` |
| `image` | `<repo>@sha256:<64 hex>`; equal to the `image:` of the one sandbox profile (`compose.yaml`) |
| `fixture` | `{root, files}`: the candidate's repository, an explicit sorted file list under `root` (never globbed) |
| `allowed_writes` | sorted subset of `fixture.files` the candidate may change; any other change is `fixture_or_protected_file_changed` |
| `public` | `{command}`: the public test argv, run in `/workspace` |
| `hidden` | `{kind: "program", root, program, input, expected}` (stdout JSON must equal `expected`) or `{kind: "tests", root, files, command}` (hidden files written after the public stage; exit 0 passes) |
| `limits` | `{exec_timeout_seconds, driver_wall_seconds}`; the host timeout is the wall plus `HOST_MARGIN_SECONDS` |

The case identity is a sha256 over the manifest and exactly the listed files'
contents, so an untracked file or a `__pycache__` beside them never enters it
(F158-16). Every path is a plain relative POSIX path. The driver restates
`case_identity` without a Gepetto import; a test holds the two equal.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

SANDBOX_DIR = Path(__file__).parent
#: The one sandbox security profile; never edited per case.
COMPOSE_FILE = SANDBOX_DIR / "compose.yaml"
DRIVER_FILE = SANDBOX_DIR / "driver.py"
MANIFEST_NAME = "case.json"
CASE_SCHEMA = "gepetto.sandbox_case/1"
MAX_FILE_CHARS = 65536
#: The host waits this much longer than the driver wall before giving up.
HOST_MARGIN_SECONDS = 30

#: F158-19: three distinct timeouts. Only EXEC_TIMEOUT is the candidate's.
EXEC_TIMEOUT = "EXEC_TIMEOUT"
DRIVER_WALL = "DRIVER_WALL"
HOST_TIMEOUT = "HOST_TIMEOUT"
#: Oracle `reason`s; every one but the first two is a harness defect (GEPETTO).
PROTECTED_CHANGE = "fixture_or_protected_file_changed"
NONTERMINATION = "nontermination"
SANDBOX_TIMEOUT = "sandbox_timeout"
DRIVER_WALL_TIMEOUT = "driver_wall_timeout"
HOST_TIMEOUT_REASON = "host_timeout"
PROFILE_MISMATCH = "sandbox_profile_mismatch"
CASE_MISMATCH = "case_identity_mismatch"

_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_IMAGE = re.compile(r"^[a-z0-9][a-z0-9._/-]*@sha256:[0-9a-f]{64}$")
_KEYS = {"schema", "id", "image", "fixture", "allowed_writes", "public", "hidden", "limits"}
_HIDDEN_KEYS = {"program": {"kind", "root", "program", "input", "expected"},
                "tests": {"kind", "root", "files", "command"}}


class SandboxCaseError(ValueError):
    """A case manifest or its listed material violates the contract."""


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def case_identity(manifest: Mapping[str, Any], fixture: Mapping[str, str], hidden: Mapping[str, str]) -> str:
    """sha256 over the manifest and exactly the files it lists."""
    material = {"manifest": dict(manifest), "fixture": dict(fixture), "hidden": dict(hidden)}
    return "sha256:" + hashlib.sha256(b"gepetto-sandbox-case\0" + canonical(material)).hexdigest()


def profile_image(text: str | None = None) -> str | None:
    """The `image:` of the sandbox profile."""
    text = COMPOSE_FILE.read_text(encoding="utf-8") if text is None else text
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("image:"):
            return stripped.split(":", 1)[1].strip()
    return None


def _relpath(value: Any, field: str) -> str:
    parts = value.split("/") if isinstance(value, str) else []
    if (not parts or any(p in ("", ".", "..") for p in parts) or "\\" in value
            or "__pycache__" in parts or value.endswith((".pyc", ".pyo"))):
        raise SandboxCaseError(f"{field} must be a plain relative POSIX path, not {value!r}")
    return value


def _paths(value: Any, field: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise SandboxCaseError(f"{field} must be a non-empty list")
    paths = [_relpath(item, field) for item in value]
    if paths != sorted(set(paths)):
        raise SandboxCaseError(f"{field} must be sorted and unique")
    return paths


def _argv(value: Any, field: str) -> list[str]:
    if not isinstance(value, list) or not value or not all(isinstance(a, str) and a for a in value):
        raise SandboxCaseError(f"{field} must be a non-empty argv of strings")
    return value


def _seconds(value: Any, field: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise SandboxCaseError(f"{field} must be an integer in [{low}, {high}]")
    return value


def validate_manifest(manifest: Any) -> dict[str, Any]:
    """The manifest if it satisfies the contract, else `SandboxCaseError`."""
    if not isinstance(manifest, dict) or set(manifest) != _KEYS:
        raise SandboxCaseError(f"a case manifest has exactly the keys {sorted(_KEYS)}")
    if manifest["schema"] != CASE_SCHEMA:
        raise SandboxCaseError(f"schema must be {CASE_SCHEMA!r}")
    if not isinstance(manifest["id"], str) or not _ID.fullmatch(manifest["id"]):
        raise SandboxCaseError("id must match [a-z0-9][a-z0-9-]{0,63}")
    if not isinstance(manifest["image"], str) or not _IMAGE.fullmatch(manifest["image"]):
        raise SandboxCaseError("image must be pinned by digest: <repo>@sha256:<64 hex>")
    fixture = manifest["fixture"]
    if not isinstance(fixture, dict) or set(fixture) != {"root", "files"}:
        raise SandboxCaseError("fixture must be {root, files}")
    _relpath(fixture["root"], "fixture.root")
    files = _paths(fixture["files"], "fixture.files")
    writes = _paths(manifest["allowed_writes"], "allowed_writes")
    if not set(writes) <= set(files):
        raise SandboxCaseError("allowed_writes must be fixture files")
    public = manifest["public"]
    if not isinstance(public, dict) or set(public) != {"command"}:
        raise SandboxCaseError("public must be {command}")
    _argv(public["command"], "public.command")
    hidden = manifest["hidden"]
    kind = hidden.get("kind") if isinstance(hidden, dict) else None
    if kind not in _HIDDEN_KEYS or set(hidden) != _HIDDEN_KEYS[kind]:
        raise SandboxCaseError("hidden must be {kind: program, root, program, input, expected} "
                               "or {kind: tests, root, files, command}")
    _relpath(hidden["root"], "hidden.root")
    roots = sorted((hidden["root"], fixture["root"]))
    if roots[0] == roots[1] or roots[1].startswith(roots[0] + "/"):
        raise SandboxCaseError("hidden material must not live in the candidate's repository")
    if kind == "program":
        names = [_relpath(hidden[key], f"hidden.{key}") for key in ("program", "input", "expected")]
        if len(set(names)) != 3:
            raise SandboxCaseError("hidden program, input and expected must be distinct files")
    else:
        if set(_paths(hidden["files"], "hidden.files")) & set(files):
            raise SandboxCaseError("hidden test files must not overwrite fixture files")
        _argv(hidden["command"], "hidden.command")
    limits = manifest["limits"]
    if not isinstance(limits, dict) or set(limits) != {"exec_timeout_seconds", "driver_wall_seconds"}:
        raise SandboxCaseError("limits must be {exec_timeout_seconds, driver_wall_seconds}")
    exec_seconds = _seconds(limits["exec_timeout_seconds"], "limits.exec_timeout_seconds", 1, 60)
    wall = _seconds(limits["driver_wall_seconds"], "limits.driver_wall_seconds", 10, 600)
    if wall <= 2 * exec_seconds:
        raise SandboxCaseError("driver_wall_seconds must exceed both stages' exec timeouts")
    return manifest


def hidden_files(manifest: Mapping[str, Any]) -> list[str]:
    spec = manifest["hidden"]
    if spec["kind"] == "program":
        return sorted((spec["program"], spec["input"], spec["expected"]))
    return list(spec["files"])


def _read(directory: Path, root: str, names: list[str]) -> dict[str, str]:
    material = {}
    for name in names:
        path = directory / root / name
        if not path.is_file():
            raise SandboxCaseError(f"listed file {root}/{name} is missing")
        text = path.read_text(encoding="utf-8")
        if len(text) > MAX_FILE_CHARS:
            raise SandboxCaseError(f"listed file {root}/{name} exceeds {MAX_FILE_CHARS} characters")
        material[name] = text
    return material


@dataclass(frozen=True, slots=True)
class SandboxCase:
    """One loaded, validated case: its manifest and exactly its listed files."""

    manifest: dict[str, Any]
    fixture: dict[str, str]
    hidden: dict[str, str]

    @property
    def case_id(self) -> str:
        return self.manifest["id"]

    @property
    def identity(self) -> str:
        return case_identity(self.manifest, self.fixture, self.hidden)

    @property
    def allowed_writes(self) -> tuple[str, ...]:
        return tuple(self.manifest["allowed_writes"])

    @property
    def exec_timeout_seconds(self) -> int:
        return self.manifest["limits"]["exec_timeout_seconds"]

    @property
    def driver_wall_seconds(self) -> int:
        return self.manifest["limits"]["driver_wall_seconds"]

    @property
    def host_timeout_seconds(self) -> int:
        return self.driver_wall_seconds + HOST_MARGIN_SECONDS

    def payload(self, files: Mapping[str, str]) -> dict[str, Any]:
        """The driver's stdin: contents only, never a host path."""
        return {"manifest": self.manifest, "fixture": dict(self.fixture),
                "hidden": dict(self.hidden), "files": dict(files)}


def load_case(directory: Path) -> SandboxCase:
    """Read `<directory>/case.json` and exactly the files it lists."""
    directory = Path(directory)
    try:
        manifest = json.loads((directory / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SandboxCaseError(f"{directory / MANIFEST_NAME}: {error}") from error
    validate_manifest(manifest)
    if manifest["image"] != profile_image():
        raise SandboxCaseError(f"image {manifest['image']} is not the sandbox profile's {profile_image()}")
    fixture = _read(directory, manifest["fixture"]["root"], manifest["fixture"]["files"])
    hidden = _read(directory, manifest["hidden"]["root"], hidden_files(manifest))
    if manifest["hidden"]["kind"] == "program":
        for key in ("input", "expected"):
            try:
                json.loads(hidden[manifest["hidden"][key]])
            except ValueError as error:
                raise SandboxCaseError(f"hidden {key} is not JSON: {error}") from error
    return SandboxCase(manifest=manifest, fixture=fixture, hidden=hidden)


def oracle_identity(case: SandboxCase) -> str:
    """What a task binds: the driver, the sandbox profile and the case identity."""
    material = (DRIVER_FILE.read_text(encoding="utf-8") + COMPOSE_FILE.read_text(encoding="utf-8")
                + case.identity)
    return "sha256:" + hashlib.sha256(b"gepetto-sandbox-oracle\0" + material.encode("utf-8")).hexdigest()
