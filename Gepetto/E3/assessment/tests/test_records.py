"""AdoptionRuling: the one adoption value BL-157 keeps (bound to a run in the store).

BL-157 AP-2 retired `QualificationRecord`, its tiers, test depth and operator
input with the V1 store; their tests went with them.

Tests marked `tier_b` protect shape/format only; the marker is inert until the gates declare it (then they run at integration only).
"""

from __future__ import annotations

import pytest

from Gepetto.E3.assessment.contracts import ContractError
from Gepetto.E3.assessment.records import AdoptionRuling

SUBJECT_DIGEST = "sha256:" + "1" * 64


def ruling(**overrides) -> AdoptionRuling:
    values = {
        "subject_identity": SUBJECT_DIGEST,
        "ruled_on": "2026-09-12T09:30:00+00:00",
        "ruled_by": "Mirko Kubin",
        "rationale": "clears every dimension and the readiness block",
    }
    values.update(overrides)
    return AdoptionRuling.create(**values)


@pytest.mark.tier_b
def test_adoption_ruling_derives_and_verifies_its_identity():
    built = ruling()
    assert built.ruling_identity.startswith("sha256:")
    assert AdoptionRuling.from_dict(built.to_dict()) == built


@pytest.mark.tier_b
def test_adoption_ruling_identity_covers_every_field():
    varied = {
        "subject_identity": "sha256:" + "2" * 64,
        "ruled_on": "2026-09-12T09:30:01+00:00",
        "ruled_by": "Somebody Else",
        "rationale": "different reason",
    }
    # Every field of the ruling is varied, so none can drop out of the identity unnoticed.
    assert set(varied) == set(ruling().to_dict()) - {"ruling_identity"}
    for field, value in varied.items():
        assert ruling().ruling_identity != ruling(**{field: value}).ruling_identity, field


def test_adoption_ruling_refuses_a_tampered_identity():
    data = ruling().to_dict()
    data["ruled_by"] = "Somebody Else"
    with pytest.raises(ContractError, match="does not match the complete ruling"):
        AdoptionRuling.from_dict(data)


@pytest.mark.parametrize(
    "field",
    ["subject_identity", "ruled_on", "ruled_by", "rationale"],
)
@pytest.mark.tier_b
def test_every_adoption_ruling_field_is_mandatory_and_non_empty(field):
    with pytest.raises(ContractError):
        ruling(**{field: "   "})


@pytest.mark.parametrize(
    "moment",
    ["2026-09-12T09:30:00", "2026-09-12T09:30:00+02:00", "12.09.2026"],
)
@pytest.mark.tier_b
def test_adoption_ruling_requires_an_iso_utc_instant(moment):
    with pytest.raises(ContractError, match="ISO-8601"):
        ruling(ruled_on=moment)


@pytest.mark.tier_b
def test_adoption_ruling_accepts_the_zulu_spelling():
    assert ruling(ruled_on="2026-09-12T09:30:00Z").ruled_on == "2026-09-12T09:30:00Z"
