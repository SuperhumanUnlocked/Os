# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Hypothesis History v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.HypothesisHistoryV1"
# FilePath: "Gepetto/E3/llmac/contracts/hypothesis_history_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The pure collection view over one cell: append-only Hypothesis and Authorization
#   lineages, the reading effective at each run, retry lineage and eligibility, and the
#   derived three-hash budget. Stores nothing — every answer is recomputed.
# Version: "0.3.0"
# DocID: "51b0f1d695103b9f23eca00754c33a97fb497a2e50e22e598247c5a2bf62226c"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.CampaignCellContentV1", "E3.LlmacContracts.CampaignCellV1", "E3.LlmacContracts.HypothesisAttemptV1", "E3.LlmacContracts.HypothesisV1", "E3.LlmacContracts.ProfileV1"]
# DependsOn: []
# ---

"""No record answers "may this hypothesis run"; a history does. This module is that history
and nothing else: it holds no state, emits no record, and derives budget rather than storing
it, so replaying the same records always yields the same answer.

A history is a set of authorized readings *and* the events over them, not events alone. An
ordinal may carry a reading that was authorized and then replaced before anything ran, and
only the reading set can show that. Hypotheses and their Authorizations are both append-only,
so each is read as one linear supersedes lineage, and a run answers to whichever reading and
grant were effective at the instant it happened — not to whichever is newest.

Every record is re-certified through its own owner before history reads it, including before
events are ordered: an ordering built on unvalidated records would order fiction.
"""

from __future__ import annotations

from datetime import datetime

from Gepetto.E3.llmac.contracts import campaign_cell_content_v1 as content
from Gepetto.E3.llmac.contracts import campaign_cell_v1 as cc
from Gepetto.E3.llmac.contracts import hypothesis_attempt_v1 as ha
from Gepetto.E3.llmac.contracts import hypothesis_v1 as hy
from Gepetto.E3.llmac.contracts import profile_v1 as pf


class HypothesisHistoryError(ValueError):
    pass


MAX_CAUSAL_HASHES = 3

# The collection classes, plus the seven a cell is certified against. `attempt_events` and the
# pending trio are positional, so they are not listed here.
HISTORY_DEPENDENCY_KINDS = (
    "authorizations",
    "candidate",
    "cell",
    "column",
    "completion",
    "evidence_records",
    "hypotheses",
    "issue_sweep",
    "manifests",
    "profiles",
    "steps",
)

SUMMARY_FIELDS = ("cell_id", "causal_hashes", "budget_consumed", "budget_remaining")
NEXT_SUMMARY_FIELDS = SUMMARY_FIELDS + ("eligible_hypothesis_id", "eligible_hypothesis_ref")

# The one route names an option the cell already carries; the other names evidence the cell
# already certified. Nothing here judges evidence — that happened during preparation.
ELIGIBILITY_RETRY_OPTION = "retry_option_set"
ELIGIBILITY_EVIDENCE_BOUND = "evidence_bound"
ELIGIBILITY_ROUTES = (ELIGIBILITY_RETRY_OPTION, ELIGIBILITY_EVIDENCE_BOUND)

_PARAMETER_ROOT = content.PARAMETER_PATH_PREFIX.rstrip(".")
_EVENT_ORDER_FIELDS = ("occurred_at", "run_event_id")
_UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HypothesisHistoryError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_sequence(value: object, label: str) -> list:
    _require(
        isinstance(value, (list, tuple)),
        f"{label} must be a list, got {type(value).__name__}",
    )
    return list(value)  # type: ignore[arg-type]


def _require_fields(block: dict, fields: tuple, label: str) -> None:
    missing = [name for name in fields if name not in block]
    _require(not missing, f"{label} has no {', '.join(missing)}")


def _instant(stamp: str) -> datetime:
    """Every stamp reaching here was already validated by its owner contract, so this only
    turns it into the instant history compares. Chronology is never compared as strings."""
    return datetime.strptime(stamp, _UTC_FORMAT)


# ----------------------------------------------------------------- indexing
def _index(records: list, key_field: str, label: str) -> dict:
    """Indexed by the exact reading, so a ref resolves to one record or to none."""
    index: dict = {}
    for position, block in enumerate(records):
        _require_fields(block, (key_field,), f"{label}[{position}]")
        key = block[key_field]
        _require(
            key not in index,
            f"{label} supplies {key_field} {key!r} more than once; a reading resolves to one "
            "record or to none",
        )
        index[key] = block
    return index


def _mappings(records: object, label: str) -> list:
    return [
        _require_mapping(record, f"{label}[{position}]")
        for position, record in enumerate(_require_sequence(records, label))
    ]


def _resolve(index: dict, key: object, label: str, source: str) -> dict:
    _require(key in index, f"{source} names {label} {key!r}, which was not supplied")
    return index[key]


# ----------------------------------------------------------------- canonical diff
def _config_paths(config: dict) -> set:
    """Every AP-3 path in one technical_config. A parameter key is one segment; an empty
    mapping is a leaf, so adding a key into it reads as a changed path."""
    paths: set = set()

    def walk(node: dict, prefix: str) -> None:
        for key, value in node.items():
            path = prefix + key
            if prefix == "" and key == _PARAMETER_ROOT:
                paths.update(f"{content.PARAMETER_PATH_PREFIX}{name}" for name in value)
            elif isinstance(value, dict) and value:
                walk(value, path + ".")
            else:
                paths.add(path)

    walk(config, "")
    return paths


def _changed_paths(before: dict, after: dict) -> list:
    """Both sides are read through the one path reader a load_bearing_change is written in,
    so a diff can never name a path the change grammar cannot express."""
    return sorted(
        path
        for path in _config_paths(before) | _config_paths(after)
        if content.resolve_config_path(before, path) != content.resolve_config_path(after, path)
    )


# ----------------------------------------------------------------- eligibility
def _option_route(retry: dict, cell: dict, change: dict) -> bool:
    for option in cell["retry_option_set"]:
        if option["load_bearing_change"] != change:
            continue
        if set(option["evidence_record_ids"]) <= set(retry["evidence_record_ids"]):
            return True
    return False


def _evidence_route(retry: dict, evidence: dict, path: str) -> bool:
    return bool(retry["evidence_record_ids"]) and all(
        record_id in evidence and content.evidence_targets_path(evidence[record_id], path)
        for record_id in retry["evidence_record_ids"]
    )


def _certify_retry_lineage(
    retry: dict, ran: dict, predecessor: object, profiles: dict, cell: dict, evidence: dict
) -> str:
    """One causal failure, one named change, one route that already existed before the window.

    The predecessor is an Attempt Event, not a hypothesis: what a retry answers to is a run
    that actually happened, and only the event says a run happened.
    """
    ordinal = retry["ordinal"]
    _require(
        predecessor is not None,
        f"ordinal {ordinal} answers a causal failure, but no {ha.CAUSAL_ATTEMPT} precedes it",
    )
    _require(
        retry["observed_problem_ref"] == predecessor[ha.RECORD_DIGEST_FIELD],
        f"observed_problem_ref {retry['observed_problem_ref']!r} is not the latest earlier "
        f"{ha.CAUSAL_ATTEMPT} {predecessor[ha.RECORD_DIGEST_FIELD]!r}",
    )
    _require(
        predecessor["failure_class"] is not None,
        f"the {ha.CAUSAL_ATTEMPT} this retry answers carries no failure_class, so there is "
        "nothing for it to address",
    )
    _require(
        retry["failure_class"] == predecessor["failure_class"],
        f"failure_class {retry['failure_class']!r} does not match the {ha.CAUSAL_ATTEMPT} it "
        f"answers {predecessor['failure_class']!r}",
    )

    before = profiles[predecessor["profile_record_id"]]["technical_config"]
    after = ran["technical_config"]
    changed = _changed_paths(before, after)
    change = retry["load_bearing_change"]
    claimed = next(iter(change))
    _require(
        changed == [claimed],
        f"the predecessor configuration and this retry differ on {changed}, but the retry "
        f"claims exactly {[claimed]}",
    )
    _require(
        content.resolve_config_path(after, claimed)[1] == change[claimed],
        f"load_bearing_change sets {claimed!r} to {change[claimed]!r}, which is not what the "
        "retry configuration carries",
    )

    if _option_route(retry, cell, change):
        return ELIGIBILITY_RETRY_OPTION
    if _evidence_route(retry, evidence, claimed):
        return ELIGIBILITY_EVIDENCE_BOUND
    raise HypothesisHistoryError(
        f"the change to {claimed!r} is neither a certified retry_option_set entry with its "
        "evidence carried, nor bound by evidence the cell certified for that path"
    )


# ----------------------------------------------------------------- lineages
def _lineage(records: list, label: str) -> list:
    """One append-only line of readings. A second root, a fork or a predecessor outside the
    group would leave two live readings and nothing able to say which one is current.

    A `supersedes` that resolves nowhere in the group is refused rather than read as a root:
    treating it as one is how a cross-lineage or missing predecessor silently becomes a
    second head.
    """
    by_digest = {record[hy.RECORD_DIGEST_FIELD]: record for record in records}
    successor: dict = {}
    roots = []
    for record in records:
        reading = record[hy.RECORD_DIGEST_FIELD]
        previous = record["supersedes"]
        if previous is None:
            roots.append(record)
            continue
        # Raised rather than _require'd: these messages read a key the guarded branch lacks.
        if previous not in by_digest:
            raise HypothesisHistoryError(
                f"{label} reading {reading!r} supersedes {previous!r}, which is not a supplied "
                "reading of the same lineage"
            )
        if previous in successor:
            raise HypothesisHistoryError(
                f"{label} forks: readings {successor[previous][hy.RECORD_DIGEST_FIELD]!r} and "
                f"{reading!r} both supersede {previous!r}"
            )
        successor[previous] = record
    _require(
        len(roots) == 1,
        f"{label} carries {len(roots)} reading(s) that supersede nothing; a lineage has exactly "
        "one root",
    )
    chain = [roots[0]]
    while True:
        nxt = successor.get(chain[-1][hy.RECORD_DIGEST_FIELD])
        if nxt is None:
            break
        chain.append(nxt)
    _require(
        len(chain) == len(records),
        f"{label} carries reading(s) outside its supersedes chain: "
        f"{sorted(set(by_digest) - {record[hy.RECORD_DIGEST_FIELD] for record in chain})}",
    )
    return chain


def _require_nondecreasing(chain: list, times: dict, label: str) -> None:
    """A successor cannot have been authorized before the reading it replaces."""
    for previous, record in zip(chain, chain[1:]):
        before = times[previous[hy.RECORD_DIGEST_FIELD]]
        after = times[record[hy.RECORD_DIGEST_FIELD]]
        _require(
            before <= after,
            f"{label} reading {record[hy.RECORD_DIGEST_FIELD]!r} was authorized before the "
            f"reading it supersedes {previous[hy.RECORD_DIGEST_FIELD]!r}",
        )


def _effective_at(chain: list, times: dict, moment) -> object:
    """The last reading in lineage order that was already authorized. Equal seconds resolve
    to the successor: the predecessor was replaced, and a replaced reading never runs."""
    effective = None
    for record in chain:
        if times[record[hy.RECORD_DIGEST_FIELD]] <= moment:
            effective = record
    return effective


class _Ordinal:
    """Per-ordinal history. Not a record: it exists only for the length of one derivation."""

    __slots__ = ("chain", "predecessor", "causal_reading")

    def __init__(self, chain: list, predecessor: object) -> None:
        self.chain = chain
        self.predecessor = predecessor
        self.causal_reading: object = None

    @property
    def terminal(self) -> dict:
        return self.chain[-1]


class _History:
    """Everything derived in one pass. Every attribute is recomputed per call."""

    __slots__ = (
        "cell", "profiles", "by_hash", "evidence", "lineages", "granted_at",
        "causal_hashes", "ordinals", "top", "last_causal",
    )

    def __init__(
        self,
        cell: dict,
        profiles: dict,
        by_hash: dict,
        evidence: dict,
        lineages: dict,
        granted_at: dict,
    ) -> None:
        self.cell = cell
        self.profiles = profiles
        self.by_hash = by_hash
        self.evidence = evidence
        self.lineages = lineages
        self.granted_at = granted_at
        self.causal_hashes: list = []
        self.ordinals: dict = {}
        self.top = 0
        self.last_causal: object = None

    def profile_of(self, hypothesis: dict) -> dict:
        return self.by_hash[hypothesis["startup_profile_hash"]]

    def lineage_of(self, reading: dict) -> list:
        """Readings of one hypothesis identity share an authorization identity, so the grant
        lineage is found from the reading rather than from any one grant."""
        return self.lineages[
            hy.compute_authorization_id(
                {
                    hy.HYPOTHESIS_ID_FIELD: reading[hy.HYPOTHESIS_ID_FIELD],
                    "authorization_schema_version": hy.AUTHORIZATION_SCHEMA_VERSION,
                }
            )
        ]

    def check_effective(self, state, event: dict, authorized: dict, ordinal: int) -> None:
        """A run names the reading and the grant that were effective when it happened. Events
        that predate a successor stay valid; a run on a reading already replaced does not."""
        moment = _instant(event["occurred_at"])
        reading = _effective_at(state.chain, authorized, moment)
        _require(
            reading is not None,
            f"no reading of ordinal {ordinal} was authorized at {event['occurred_at']}",
        )
        _require(
            event["hypothesis_ref"] == reading[hy.RECORD_DIGEST_FIELD],
            f"the event at {event['occurred_at']} names reading {event['hypothesis_ref']!r}, but "
            f"{reading[hy.RECORD_DIGEST_FIELD]!r} was the effective reading of ordinal {ordinal} "
            "then",
        )
        grant = _effective_at(self.lineage_of(reading), self.granted_at, moment)
        _require(
            grant is not None
            and grant["hypothesis_ref"] == reading[hy.RECORD_DIGEST_FIELD]
            and event["hypothesis_authorization_ref"] == grant[hy.RECORD_DIGEST_FIELD],
            f"the event at {event['occurred_at']} names authorization "
            f"{event['hypothesis_authorization_ref']!r}, which was not the effective grant for "
            "the effective reading then",
        )

    def spend(self, event: dict) -> None:
        if event["startup_profile_hash"] in self.causal_hashes:
            return
        self.causal_hashes.append(event["startup_profile_hash"])
        _require(
            len(self.causal_hashes) <= MAX_CAUSAL_HASHES,
            f"a {MAX_CAUSAL_HASHES + 1}th distinct causal startup_profile_hash is refused; the "
            f"cell budget is {MAX_CAUSAL_HASHES}",
        )

    def summary(self) -> dict:
        consumed = len(self.causal_hashes)
        return {
            "cell_id": self.cell[cc.CELL_ID_FIELD],
            "causal_hashes": list(self.causal_hashes),
            "budget_consumed": consumed,
            "budget_remaining": MAX_CAUSAL_HASHES - consumed,
        }


# ----------------------------------------------------------------- certification
def _cell_dependencies(supplied: dict) -> dict:
    return {name: supplied[name] for name in ha.ATTEMPT_DEPENDENCY_KINDS if name in supplied}


def _certify_cell(supplied: dict) -> dict:
    """An empty history is still a claim about a cell, so the cell and its seven dependency
    classes are certified before any event or reading is read."""
    try:
        return cc.validate_campaign_cell(
            supplied["cell"], **{name: supplied[name] for name in cc.CELL_DEPENDENCY_KINDS}
        )
    except cc.CampaignCellError as exc:
        raise HypothesisHistoryError(f"campaign_cell is invalid: {exc}") from exc


def _certify_profiles(supplied: dict) -> tuple:
    profiles: dict = {}
    by_hash: dict = {}
    for position, record in enumerate(_mappings(supplied["profiles"], "profiles")):
        try:
            certified = pf.validate_profile(record, records=supplied["evidence_records"])
        except pf.ProfileContractError as exc:
            raise HypothesisHistoryError(f"profiles[{position}] is invalid: {exc}") from exc
        record_id = certified[pf.PROFILE_RECORD_ID_FIELD]
        _require(
            record_id not in profiles,
            f"profiles supplies {pf.PROFILE_RECORD_ID_FIELD} {record_id!r} more than once",
        )
        startup = certified[pf.STARTUP_HASH_FIELD]
        _require(
            startup not in by_hash,
            f"profiles supplies two records for {pf.STARTUP_HASH_FIELD} {startup!r}; a "
            "hypothesis names the hash, so which record ran would be ambiguous",
        )
        profiles[record_id] = certified
        by_hash[startup] = certified
    return profiles, by_hash


def _certify_readings(supplied: dict, by_hash: dict) -> tuple:
    """Every supplied reading is a real, operator-authorized hypothesis of this cell — whether
    or not anything ever ran on it. A reading with no event is how an ordinal shows that it
    was authorized and then replaced before anything ran."""
    block = _cell_dependencies(supplied)
    readings = _index(
        _mappings(supplied["hypotheses"], "hypotheses"), hy.RECORD_DIGEST_FIELD, "hypotheses"
    )
    for position, record in enumerate(readings.values()):
        _require_fields(record, ("startup_profile_hash", "ordinal", "supersedes"), f"hypotheses[{position}]")
        startup = record["startup_profile_hash"]
        _require(
            startup in by_hash,
            f"hypotheses[{position}] names startup_profile_hash {startup!r}, for which no "
            "Profile Record was supplied",
        )
        try:
            hy.validate_hypothesis(record, profile=by_hash[startup], **block)
        except hy.HypothesisError as exc:
            raise HypothesisHistoryError(f"hypotheses[{position}] is invalid: {exc}") from exc

    named = {record["startup_profile_hash"] for record in readings.values()}
    unused = sorted(
        record[pf.PROFILE_RECORD_ID_FIELD]
        for startup, record in by_hash.items()
        if startup not in named
    )
    _require(
        not unused,
        f"profiles supplies record(s) no supplied hypothesis names: {', '.join(unused)}",
    )
    return readings


def _certify_grants(supplied: dict, readings: dict, by_hash: dict) -> tuple:
    """An Authorization is append-only too: a corrected grant is a successor reading, not a
    second live grant. Readings of one hypothesis identity share an authorization identity, so
    the lineage is where a replacement grant is declared."""
    block = _cell_dependencies(supplied)
    grants = _index(
        _mappings(supplied["authorizations"], "authorizations"),
        hy.RECORD_DIGEST_FIELD,
        "authorizations",
    )
    granted: dict = {}
    groups: dict = {}
    for position, record in enumerate(grants.values()):
        label = f"authorizations[{position}]"
        _require_fields(
            record,
            (hy.AUTHORIZATION_ID_FIELD, "hypothesis_ref", "supersedes", "authorized_at"),
            label,
        )
        subject = _resolve(readings, record["hypothesis_ref"], "hypothesis_ref", label)
        try:
            hy.validate_hypothesis_authorization(
                record,
                hypothesis=subject,
                profile=by_hash[subject["startup_profile_hash"]],
                **block,
            )
        except hy.HypothesisError as exc:
            raise HypothesisHistoryError(f"{label} is invalid: {exc}") from exc
        granted.setdefault(subject[hy.RECORD_DIGEST_FIELD], []).append(record)
        groups.setdefault(record[hy.AUTHORIZATION_ID_FIELD], []).append(record)

    lineages = {}
    times = {
        record[hy.RECORD_DIGEST_FIELD]: _instant(record["authorized_at"])
        for record in grants.values()
    }
    for authorization_id, members in groups.items():
        label = f"authorization lineage {authorization_id}"
        chain = _lineage(members, label)
        _require_nondecreasing(chain, times, label)
        lineages[authorization_id] = chain

    orphans = sorted(set(readings) - set(granted))
    _require(
        not orphans,
        f"hypotheses supplies reading(s) no supplied authorization grants: {', '.join(orphans)}",
    )
    return grants, granted, lineages, times


def _certify_events(
    attempt_events: object, supplied: dict, readings: dict, grants: dict, profiles: dict
) -> list:
    events = _mappings(attempt_events, "attempt_events")
    block = _cell_dependencies(supplied)
    certified = []
    seen_runs: set = set()
    seen_events: set = set()
    for position, event in enumerate(events):
        label = f"attempt_events[{position}]"
        _require_fields(
            event,
            ("hypothesis_ref", "hypothesis_authorization_ref", pf.PROFILE_RECORD_ID_FIELD),
            label,
        )
        hypothesis = _resolve(readings, event["hypothesis_ref"], "hypothesis_ref", label)
        authorization = _resolve(
            grants,
            event["hypothesis_authorization_ref"],
            "hypothesis_authorization_ref",
            label,
        )
        profile = _resolve(
            profiles, event[pf.PROFILE_RECORD_ID_FIELD], pf.PROFILE_RECORD_ID_FIELD, label
        )
        try:
            record = ha.validate_hypothesis_attempt(
                event,
                hypothesis=hypothesis,
                authorization=authorization,
                profile=profile,
                **block,
            )
        except ha.HypothesisAttemptError as exc:
            raise HypothesisHistoryError(f"{label} is invalid: {exc}") from exc
        for key, seen, field in (
            (record["run_event_id"], seen_runs, "run_event_id"),
            (record[ha.ATTEMPT_EVENT_ID_FIELD], seen_events, ha.ATTEMPT_EVENT_ID_FIELD),
        ):
            _require(key not in seen, f"attempt_events repeats {field} {key!r}")
            seen.add(key)
        certified.append(record)

    # Ordered only after every event has been certified: the sort key is two fields whose
    # grammar the Attempt contract owns, and an uncertified value would sort as fiction.
    order = [(_instant(record["occurred_at"]), record["run_event_id"]) for record in certified]
    _require(
        order == sorted(order),
        f"attempt_events must already be in canonical {_EVENT_ORDER_FIELDS} order, got "
        f"{[(record['occurred_at'], record['run_event_id']) for record in certified]}",
    )
    return certified


# ----------------------------------------------------------------- derivation
def _derive(attempt_events: object, supplied: dict) -> _History:
    absent = [name for name in HISTORY_DEPENDENCY_KINDS if supplied.get(name) is None]
    _require(
        not absent,
        f"attempt history cannot be certified without the dependency class(es): "
        f"{', '.join(absent)}",
    )
    cell = _certify_cell(supplied)
    profiles, by_hash = _certify_profiles(supplied)
    readings = _certify_readings(supplied, by_hash)
    ordinals = sorted({record["ordinal"] for record in readings.values()})
    grouped = {
        ordinal: _lineage(
            [record for record in readings.values() if record["ordinal"] == ordinal],
            f"ordinal {ordinal}",
        )
        for ordinal in ordinals
    }
    grants, granted, lineages, granted_at = _certify_grants(supplied, readings, by_hash)
    events = _certify_events(attempt_events, supplied, readings, grants, profiles)

    try:
        evidence = content.index_evidence(supplied["evidence_records"])
    except content.CampaignCellContentError as exc:
        raise HypothesisHistoryError(f"evidence_records is invalid: {exc}") from exc
    history = _History(cell, profiles, by_hash, evidence, lineages, granted_at)

    # A reading becomes runnable when it is first granted; that is what decides which reading
    # of an ordinal was effective when a run happened.
    authorized = {
        reading: min(granted_at[record[hy.RECORD_DIGEST_FIELD]] for record in grants_for)
        for reading, grants_for in granted.items()
    }
    for ordinal, chain in grouped.items():
        _require_nondecreasing(chain, authorized, f"ordinal {ordinal}")
    events_at = {ordinal: [] for ordinal in ordinals}
    for event in events:
        _require(
            event["ordinal"] >= history.top,
            f"ordinal {event['ordinal']} follows ordinal {history.top}; history never returns "
            "to a lower ordinal",
        )
        history.top = event["ordinal"]
        events_at[event["ordinal"]].append(event)

    last_causal: object = None
    for ordinal in ordinals:
        _require(
            len(history.causal_hashes) == ordinal - 1,
            f"ordinal {ordinal} requires exactly {ordinal - 1} prior distinct causal startup "
            f"hash(es), history has {len(history.causal_hashes)}",
        )
        state = _Ordinal(grouped[ordinal], last_causal)
        history.ordinals[ordinal] = state
        if ordinal in hy.RETRY_ORDINALS:
            for record in state.chain:
                _certify_retry_lineage(
                    record,
                    history.profile_of(record),
                    state.predecessor,
                    profiles,
                    cell,
                    history.evidence,
                )
        for event in events_at[ordinal]:
            if state.causal_reading is not None:
                _require(
                    event["hypothesis_ref"] == state.causal_reading,
                    f"ordinal {ordinal} was already causally attempted as reading "
                    f"{state.causal_reading!r}; a later event may name only that reading",
                )
            if event["disposition"] == ha.CAUSAL_ATTEMPT:
                _require(
                    event["hypothesis_ref"] == state.terminal[hy.RECORD_DIGEST_FIELD],
                    f"ordinal {ordinal} was causally attempted as reading "
                    f"{event['hypothesis_ref']!r}, which a later reading supersedes; a reading "
                    "that ran is never replaced",
                )
            history.check_effective(state, event, authorized, ordinal)
            if event["disposition"] != ha.CAUSAL_ATTEMPT:
                continue
            state.causal_reading = event["hypothesis_ref"]
            last_causal = event
            history.last_causal = event
            history.spend(event)
    return history


# ----------------------------------------------------------------- entry points
def validate_attempt_history(
    attempt_events,
    *,
    hypotheses=None,
    authorizations=None,
    profiles=None,
    cell=None,
    column=None,
    candidate=None,
    completion=None,
    steps=None,
    evidence_records=None,
    manifests=None,
    issue_sweep=None,
) -> dict:
    """Everything one cell's authorized readings and terminal runs amount to, never stored."""
    return _derive(
        attempt_events,
        dict(
            authorizations=authorizations,
            candidate=candidate,
            cell=cell,
            column=column,
            completion=completion,
            evidence_records=evidence_records,
            hypotheses=hypotheses,
            issue_sweep=issue_sweep,
            manifests=manifests,
            profiles=profiles,
            steps=steps,
        ),
    ).summary()


def _check_pending_grant(history: _History, pending: dict, authorization: dict) -> None:
    """The pending grant continues the lineage it belongs to: it is either the reading already
    terminal there, or a declared successor of it. A grant that starts a second root would
    leave two live grants for one hypothesis identity."""
    grant = _require_mapping(authorization, "hypothesis_authorization")
    _require_fields(grant, (hy.RECORD_DIGEST_FIELD, "supersedes"), "hypothesis_authorization")
    chain = history.lineages.get(
        hy.compute_authorization_id(
            {
                hy.HYPOTHESIS_ID_FIELD: pending[hy.HYPOTHESIS_ID_FIELD],
                "authorization_schema_version": hy.AUTHORIZATION_SCHEMA_VERSION,
            }
        )
    )
    if chain is None:
        _require(
            grant["supersedes"] is None,
            f"the pending authorization supersedes {grant['supersedes']!r}, which no supplied "
            "authorization lineage carries",
        )
        return
    terminal = chain[-1]
    if grant[hy.RECORD_DIGEST_FIELD] == terminal[hy.RECORD_DIGEST_FIELD]:
        return
    _require(
        grant["supersedes"] == terminal[hy.RECORD_DIGEST_FIELD],
        f"the authorization lineage already carries reading "
        f"{terminal[hy.RECORD_DIGEST_FIELD]!r}; a replacement grant must supersede it, got "
        f"{grant['supersedes']!r}",
    )
    _require_fields(grant, ("authorized_at",), "hypothesis_authorization")
    _require(
        _instant(terminal["authorized_at"]) <= _instant(grant["authorized_at"]),
        f"the pending authorization was issued at {grant['authorized_at']}, before the reading "
        f"it supersedes at {terminal['authorized_at']}",
    )


def validate_next_hypothesis(
    hypothesis,
    authorization,
    profile,
    *,
    attempt_events=None,
    hypotheses=None,
    authorizations=None,
    profiles=None,
    cell=None,
    column=None,
    candidate=None,
    completion=None,
    steps=None,
    evidence_records=None,
    manifests=None,
    issue_sweep=None,
) -> dict:
    """May this authorized hypothesis run next? Answering consumes nothing: budget is spent by
    a causal attempt, and no attempt has happened yet.

    The pending trio may already sit in the history collections — then it must be the terminal
    reading of its ordinal — or be new, in which case it must supersede that terminal reading.
    """
    supplied = dict(
        authorizations=authorizations,
        candidate=candidate,
        cell=cell,
        column=column,
        completion=completion,
        evidence_records=evidence_records,
        hypotheses=hypotheses,
        issue_sweep=issue_sweep,
        manifests=manifests,
        profiles=profiles,
        steps=steps,
    )
    history = _derive([] if attempt_events is None else attempt_events, supplied)

    block = _cell_dependencies(supplied)
    try:
        pending = hy.validate_hypothesis(hypothesis, profile=profile, **block)
        hy.validate_hypothesis_authorization(
            authorization, hypothesis=pending, profile=profile, **block
        )
    except hy.HypothesisError as exc:
        raise HypothesisHistoryError(f"the pending hypothesis is invalid: {exc}") from exc
    try:
        ran = pf.validate_profile(profile, records=evidence_records)
    except pf.ProfileContractError as exc:
        raise HypothesisHistoryError(f"the pending profile is invalid: {exc}") from exc
    _require(
        pending["startup_profile_hash"] == ran[pf.STARTUP_HASH_FIELD],
        f"the pending hypothesis names startup_profile_hash "
        f"{pending['startup_profile_hash']!r}, but the supplied Profile Record derives "
        f"{ran[pf.STARTUP_HASH_FIELD]!r}",
    )

    ordinal = pending["ordinal"]
    reading = pending[hy.RECORD_DIGEST_FIELD]
    _require(
        ordinal >= history.top,
        f"ordinal {ordinal} follows ordinal {history.top}; history never returns to a lower "
        "ordinal",
    )
    state = history.ordinals.get(ordinal)
    if state is None:
        _require(
            len(history.causal_hashes) == ordinal - 1,
            f"ordinal {ordinal} requires exactly {ordinal - 1} prior distinct causal startup "
            f"hash(es), history has {len(history.causal_hashes)}",
        )
        predecessor = history.last_causal
    else:
        predecessor = state.predecessor
        terminal = state.terminal[hy.RECORD_DIGEST_FIELD]
        if reading != terminal:
            _require(
                state.causal_reading is None,
                f"ordinal {ordinal} was already causally attempted as reading "
                f"{state.causal_reading!r}; a different reading at the same ordinal is refused",
            )
            _require(
                pending["supersedes"] == terminal,
                f"ordinal {ordinal} already carries reading {terminal!r}; replacing an "
                f"unattempted ordinal requires supersedes to name it, got "
                f"{pending['supersedes']!r}",
            )
    _check_pending_grant(history, pending, authorization)
    if ordinal in hy.RETRY_ORDINALS and (
        state is None or reading != state.terminal[hy.RECORD_DIGEST_FIELD]
    ):
        _certify_retry_lineage(
            pending, ran, predecessor, history.profiles, history.cell, history.evidence
        )
    _require(
        pending["startup_profile_hash"] in history.causal_hashes
        or len(history.causal_hashes) < MAX_CAUSAL_HASHES,
        f"the cell has spent its {MAX_CAUSAL_HASHES} causal startup hashes, so a run on a new "
        "configuration is refused regardless of ordinal",
    )

    summary = history.summary()
    summary["eligible_hypothesis_id"] = pending[hy.HYPOTHESIS_ID_FIELD]
    summary["eligible_hypothesis_ref"] = reading
    return summary
