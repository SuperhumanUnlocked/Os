# ---
# Header_Standard: "V1.4"
# Title: "LLMAC L1 Parser-Dependent Set Rule v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.L1ParserDependentSetV1"
# FilePath: "Gepetto/E3/llmac/contracts/l1_parser_dependent_set_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The versioned membership rule for the authorized L1 parser-dependent set: four members,
#   each pinned by catalog identity, version, kind and body digest, each with a closed
#   applicability mode. Unordered membership and a declared completeness rule; no decision.
# Version: "0.1.0"
# DocID: "e3-llmac-l1-parser-dependent-set-v1-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: []
# ---

"""Which tasks must have passed before `operational_binding_confirmed` may be derived, and
nothing else. Membership is a SET: no execution sequence and no plan binding order live here --
both belong to `QualificationPlanV1`, and so does every task/evaluator/result-schema triple.

WHAT v1 MEANS LIVES HERE, not only in the catalog fixture: `MEMBER_APPLICABILITY` freezes the
four identities and how each applies, so a missing, added, substituted or differently applicable
member is refused by the contract rather than by a test constant.

A set still has to be written down exactly once. `canonical_bytes` sorts object keys but leaves
list order alone, so two orderings of the same members digest differently and would authorize as
two different rules. One canonical spelling is enforced -- ascending by (id, version) -- and a
reordering is refused as a second serialization, never accepted as an alternative.

A member is pinned by `body_digest` -- the catalog's own content digest over the task body, the
same value `catalog.author_entry` freezes against. Not a file digest, not a binding ref, and
emphatically not an authorization-event digest: no entry has been authorized yet, so a rule
quoting one would be quoting a number that does not exist.

APPLICABILITY FAILS CLOSED. A conditional member whose declaration cannot be resolved leaves
the set incomplete; it is never silently dropped, never marked skipped, and never turned into a
synthetic result. There is no SKIP vocabulary here on purpose.

NO DECISION FUNCTION LIVES HERE. AP-5a3c authors, AP-5a4 live-authorizes, AP-6a resolves
applicability before run creation, AP-6b consumes the rule and derives the binding.
"""

from __future__ import annotations

from Gepetto.E3.llmac.ledger.catalog import ENTRY_KIND_CATALOG, body_digest

SCHEMA_FIELD = "l1_parser_dependent_set_rule_schema_version"
SCHEMA_V1 = 1

RULE_ID = "qualification-l1-parser-dependent-set"
RULE_VERSION = "v1"
ASSESSMENT_CONTRACT_VERSION = "assessment-contract@v2"

APPLICABILITY_MANDATORY = "MANDATORY"
APPLICABILITY_CONDITIONAL = "CONDITIONAL"
APPLICABILITY_MODES = (APPLICABILITY_CONDITIONAL, APPLICABILITY_MANDATORY)

# The only conditional token v1 admits. It keeps the meaning the channel-separation TASK
# already declares: true requires the member, false puts it out of scope entirely, and
# unresolved blocks completeness rather than guessing either way.
CONDITION_DECLARED_REASONING_CHANNEL = "DECLARED_REASONING_CHANNEL"
CONDITIONS = (CONDITION_DECLARED_REASONING_CHANNEL,)

RESOLUTION_TRUE = "REQUIRED"
RESOLUTION_FALSE = "OUT_OF_SCOPE"
RESOLUTION_UNRESOLVED = "BLOCKS_COMPLETENESS"
CONDITION_RESOLUTIONS = {
    "true": RESOLUTION_TRUE,
    "false": RESOLUTION_FALSE,
    "unresolved": RESOLUTION_UNRESOLVED,
}

# Vocabulary this rule must never grow: a skipped member is a member that silently left the
# set, and a synthetic result is an outcome nobody measured.
FORBIDDEN_RESOLUTION_TOKENS = ("SKIP", "SKIPPED", "NOT_APPLICABLE", "N/A", "IGNORED", "WAIVED")

MEMBER_FIELDS = ("catalog_entry_id", "entry_version", "entry_kind", "body_digest", "applicability")

# Discriminated on `mode`, and a mandatory member OMITS `condition` rather than carrying null:
# the ledger refuses a serialized null outright, so a rule written the other way could never be
# authorized at all. Absent means absent.
MANDATORY_APPLICABILITY_FIELDS = ("mode",)
CONDITIONAL_APPLICABILITY_FIELDS = ("mode", "condition")
APPLICABILITY_FIELDS_BY_MODE = {
    APPLICABILITY_MANDATORY: MANDATORY_APPLICABILITY_FIELDS,
    APPLICABILITY_CONDITIONAL: CONDITIONAL_APPLICABILITY_FIELDS,
}

RULE_FIELDS = (
    SCHEMA_FIELD,
    "rule_id",
    "rule_version",
    "assessment_contract_version",
    "membership",
    "members",
)

MEMBERSHIP_UNORDERED = "UNORDERED"

# What v1 MEANS, in the contract rather than only in a JSON fixture. Identity and applicability
# are frozen here; the digest of each member stays derived from the live task body, so this is
# not a second digest table.
MEMBER_APPLICABILITY = {
    ("qualification-l1-channel-separation", "v1"): (
        APPLICABILITY_CONDITIONAL,
        CONDITION_DECLARED_REASONING_CHANNEL,
    ),
    ("qualification-l1-nonexistent-tool", "v1"): (APPLICABILITY_MANDATORY, None),
    ("qualification-l1-tool-contract", "v1"): (APPLICABILITY_MANDATORY, None),
    ("qualification-l1-tool-error-recovery", "v1"): (APPLICABILITY_MANDATORY, None),
}

# Membership is a SET, but a set has to be written down exactly once. `canonical_bytes` sorts
# object keys and leaves list order alone, so two spellings of the same members would digest
# differently and authorize as different rules. One order, ascending by (id, version).
MEMBER_KEYS = tuple(sorted(MEMBER_APPLICABILITY))
CANONICAL_ORDER = "CATALOG_ENTRY_ID_THEN_ENTRY_VERSION_ASCENDING"

# Everything a later derivation must be able to say, declared and not implemented. Each entry
# is a condition on the EFFECTIVE set -- the mandatory members plus the conditionals that
# resolved true.
COMPLETENESS_REQUIREMENTS = (
    "every_mandatory_and_applicable_conditional_member_present",
    "exact_authorized_identity_version_and_body_digest",
    "exactly_one_judged_result_per_effective_member",
    "authoritative_outcome_pass_for_every_effective_member",
    "no_result_for_an_out_of_scope_conditional_member",
)
# Any of these blocks the derivation. None of them rewrites anything already recorded.
COMPLETENESS_BLOCKERS = ("MISSING", "DUPLICATE", "DIVERGENT", "UNAUTHORIZED", "NOT_PASS")

OWNERSHIP = {
    "authors": "AP-5a3c",
    "live_authorizes": "AP-5a4",
    "resolves_applicability": "AP-6a",
    "consumes_and_derives": "AP-6b",
}

_HEX = set("0123456789abcdef")


class L1ParserDependentSetError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise L1ParserDependentSetError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _closed(block: dict, permitted: tuple[str, ...], label: str) -> None:
    unknown = sorted(set(block) - set(permitted))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in permitted if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _non_empty_string(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(value.strip()),
        f"{label} must be a non-empty string, got {value!r}",
    )
    return value  # type: ignore[return-value]


def validate_applicability(value: object, label: str = "applicability") -> dict:
    """Two modes, one token, discriminated field sets.

    A mandatory member carries `mode` alone. Writing `condition: null` instead would be a
    serialized null, which the ledger refuses -- so the rule would be unauthorizable.
    """
    block = _require_mapping(value, label)
    mode = block.get("mode")
    _require(
        mode in APPLICABILITY_MODES,
        f"{label}.mode must be one of {APPLICABILITY_MODES}, got {mode!r}",
    )
    if mode == APPLICABILITY_MANDATORY:
        _require(
            "condition" not in block,
            f"{label} is {APPLICABILITY_MANDATORY} and carries a condition; a member that "
            f"always applies is conditional on nothing, and the field is OMITTED rather than "
            f"set null -- a serialized null cannot be appended to the ledger at all",
        )
    _closed(block, APPLICABILITY_FIELDS_BY_MODE[mode], label)
    if mode == APPLICABILITY_MANDATORY:
        return block
    _require(
        block["condition"] in CONDITIONS,
        f"{label}.condition must be one of {CONDITIONS} for a {APPLICABILITY_CONDITIONAL} "
        f"member, got {block['condition']!r}",
    )
    return block


def validate_member(value: object, label: str = "member") -> dict:
    """One pinned catalog entry. The digest is the catalog's content digest, nothing else."""
    block = _require_mapping(value, label)
    _closed(block, MEMBER_FIELDS, label)
    _non_empty_string(block["catalog_entry_id"], f"{label}.catalog_entry_id")
    _non_empty_string(block["entry_version"], f"{label}.entry_version")
    _require(
        block["entry_kind"] == ENTRY_KIND_CATALOG,
        f"{label}.entry_kind must be {ENTRY_KIND_CATALOG!r}, got {block['entry_kind']!r}; "
        f"every member of this set is a task entry",
    )
    digest = block["body_digest"]
    _require(
        isinstance(digest, str) and len(digest) == 64 and set(digest) <= _HEX,
        f"{label}.body_digest must be 64 lowercase hex characters, got {digest!r}",
    )
    # A binding ref or a `sha256:`-prefixed value would mean a different kind of number.
    _require(
        ":" not in digest and "/" not in digest,
        f"{label}.body_digest is a bare content digest, never a binding ref: got {digest!r}",
    )
    validate_applicability(block["applicability"], f"{label}.applicability")
    return block


def validate_rule(value: object, label: str = "l1_parser_dependent_set_rule") -> dict:
    """The whole rule: identity, contract binding, and an unordered set of pinned members."""
    block = _require_mapping(value, label)
    _closed(block, RULE_FIELDS, label)
    stated = block[SCHEMA_FIELD]
    # Exact int: 1.0 and True both compare equal to 1 and would canonicalize differently.
    _require(
        type(stated) is int and stated == SCHEMA_V1,
        f"{label}.{SCHEMA_FIELD} must be {SCHEMA_V1}, got {stated!r}",
    )
    _require(
        block["rule_id"] == RULE_ID,
        f"{label}.rule_id must be {RULE_ID!r}, got {block['rule_id']!r}",
    )
    _require(
        block["rule_version"] == RULE_VERSION,
        f"{label}.rule_version must be {RULE_VERSION!r}, got {block['rule_version']!r}",
    )
    _require(
        block["assessment_contract_version"] == ASSESSMENT_CONTRACT_VERSION,
        f"{label}.assessment_contract_version must be {ASSESSMENT_CONTRACT_VERSION!r}, "
        f"got {block['assessment_contract_version']!r}",
    )
    _require(
        block["membership"] == MEMBERSHIP_UNORDERED,
        f"{label}.membership must be {MEMBERSHIP_UNORDERED!r}, got {block['membership']!r}; "
        f"order belongs to the qualification plan, never to this rule",
    )

    members = block["members"]
    _require(
        isinstance(members, list) and bool(members),
        f"{label}.members must be a non-empty list, got {members!r}",
    )
    seen = []
    for index, member in enumerate(members):
        validated = validate_member(member, f"{label}.members[{index}]")
        key = (validated["catalog_entry_id"], validated["entry_version"])
        _require(
            key not in seen,
            f"{label} lists {key[0]}@{key[1]} twice; membership is a set",
        )
        seen.append(key)

    # Exact membership. One comparison catches a missing member, an added one, a substituted
    # one, a second version of one -- and a non-canonical order, because the tuple is ordered.
    observed = tuple(seen)
    _require(
        observed == MEMBER_KEYS,
        f"{label} lists {[f'{i}@{v}' for i, v in observed]}; "
        f"{RULE_ID}@{RULE_VERSION} is exactly {[f'{i}@{v}' for i, v in MEMBER_KEYS]}, in that "
        f"order. Membership is unordered in MEANING but has one canonical spelling "
        f"({CANONICAL_ORDER}), so a reordering is a different serialization of the same set "
        f"and would authorize as a different rule",
    )

    for member in members:
        key = (member["catalog_entry_id"], member["entry_version"])
        mode, condition = MEMBER_APPLICABILITY[key]
        applicability = member["applicability"]
        _require(
            applicability["mode"] == mode,
            f"{label} declares {key[0]}@{key[1]} as {applicability['mode']}; "
            f"{RULE_VERSION} fixes it as {mode}",
        )
        _require(
            applicability.get("condition") == condition,
            f"{label} conditions {key[0]}@{key[1]} on "
            f"{applicability.get('condition')!r}; {RULE_VERSION} fixes it as {condition!r}",
        )
    return block


def member_digests(members) -> dict:
    """`entry_id@version` to the pinned digest. Read-only view for a consumer or a check."""
    return {
        f"{member['catalog_entry_id']}@{member['entry_version']}": member["body_digest"]
        for member in members
    }


def effective_member_ids(members, resolutions) -> list:
    """The mandatory members plus the conditionals a caller resolved TRUE.

    Pure set arithmetic over values the caller already resolved -- it decides nothing itself.
    An unresolved conditional is refused rather than dropped, because dropping it would turn a
    blocked derivation into a complete-looking one.
    """
    _require_mapping(resolutions, "resolutions")
    effective = []
    for member in members:
        key = f"{member['catalog_entry_id']}@{member['entry_version']}"
        applicability = member["applicability"]
        if applicability["mode"] == APPLICABILITY_MANDATORY:
            effective.append(key)
            continue
        condition = applicability["condition"]
        _require(
            condition in resolutions,
            f"conditional member {key} depends on {condition}, which the caller did not "
            f"resolve; an unresolved condition blocks completeness and is never dropped",
        )
        stated = resolutions[condition]
        _require(
            type(stated) is bool,
            f"resolution of {condition} must be a bool, got {stated!r}; there is no third "
            f"value and no {FORBIDDEN_RESOLUTION_TOKENS[0]} token",
        )
        if stated:
            effective.append(key)
    return effective
