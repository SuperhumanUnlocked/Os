"""The explicit Judge identity (D11).

A Judge is identified by what judged, not by who asked: the provider class,
the tool and its version, the model id the provider exposed, its revision
where exposed, the rubric's content digest, the sampling and the judgement
reference (the prompt protocol and the rubric's name/version). Any change to
one of them is a new identity, so a model or rubric change forces a bounded
revalidation and never silently inherits an earlier Judge's standing.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Mapping

from ...contracts import ContractError, canonical_json

JUDGE_IDENTITY_DOMAIN = "gepetto-judge-identity-v1"
#: A fact the provider does not expose or the caller cannot control.
UNSPECIFIED = "UNSPECIFIED"
#: PL ruling 2026-10-08. CLOUD_API is optional and has no BL-158 provider.
PROVIDER_CLASSES = ("LOCAL_ENDPOINT", "AGENT_CLI", "CLOUD_API")
#: The prompt framing in `outcome.build_prompt`; a change to it is a new identity.
JUDGEMENT_PROTOCOL = "judge-prompt-v1"

_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
#: `<tool>/<version>`, e.g. `claude-code/2.1.292`.
_PROVIDER = re.compile(r"[a-z0-9][a-z0-9-]*/\S+")
_FIELDS = ("provider_class", "provider", "model", "revision", "rubric_digest", "sampling", "judgement_ref")


def _text(value: Any, *, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ContractError(f"judge.{name} must be a non-empty trimmed string")
    return value


def judgement_ref(rubric_name: str, rubric_version: str) -> str:
    return f"{JUDGEMENT_PROTOCOL}:{rubric_name}/{rubric_version}"


@dataclass(frozen=True, slots=True)
class JudgeSubject:
    """Who judged. `judge_identity` is derived, never supplied."""

    provider_class: str
    provider: str
    model: str
    revision: str
    rubric_digest: str
    sampling: Mapping[str, Any]
    judgement_ref: str
    judge_identity: str = field(init=False)

    def __post_init__(self) -> None:
        if self.provider_class not in PROVIDER_CLASSES:
            raise ContractError(f"judge.provider_class must be one of {PROVIDER_CLASSES}")
        if not _PROVIDER.fullmatch(_text(self.provider, name="provider")):
            raise ContractError("judge.provider must be '<tool>/<version>'")
        for name in ("model", "revision", "judgement_ref"):
            _text(getattr(self, name), name=name)
        if not isinstance(self.rubric_digest, str) or not _DIGEST.fullmatch(self.rubric_digest):
            raise ContractError("judge.rubric_digest must be a sha256 digest")
        if not isinstance(self.sampling, Mapping) or not self.sampling:
            raise ContractError("judge.sampling must be a non-empty object")
        sampling = dict(self.sampling)
        canonical_json(sampling)
        object.__setattr__(self, "sampling", sampling)
        framed = JUDGE_IDENTITY_DOMAIN.encode("ascii") + b"\0" + canonical_json(self.identity_payload())
        object.__setattr__(self, "judge_identity", f"sha256:{hashlib.sha256(framed).hexdigest()}")

    def identity_payload(self) -> dict[str, Any]:
        return {name: (dict(self.sampling) if name == "sampling" else getattr(self, name)) for name in _FIELDS}

    def to_dict(self) -> dict[str, Any]:
        return self.identity_payload() | {"judge_identity": self.judge_identity}

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "JudgeSubject":
        """The inverse of `to_dict`; a stated identity that does not recompute is refused."""
        if not isinstance(payload, Mapping) or set(payload) != {*_FIELDS, "judge_identity"}:
            raise ContractError(f"judge identity must hold exactly {(*_FIELDS, 'judge_identity')}")
        subject = cls(**{name: payload[name] for name in _FIELDS})
        if payload["judge_identity"] != subject.judge_identity:
            raise ContractError("judge identity does not recompute from its fields")
        return subject
