"""Governance value vocabularies.

Three closed, code-produced value-sets for the diagnostic fields that record
the rationale of each access decision. Plain ``Enum`` string-valued members:

- The value IS the wire literal (``ApprovalOutcome.DENIED.value == "denied"``),
  so projection re-emits the exact current strings — no wire change.
- Plain ``Enum`` (not ``str, Enum`` / ``StrEnum``) is deliberate:
  ``ApprovalOutcome.DENIED == "denied"`` is ``False``. The four
  ``approval_outcome`` tokens collide by string with several unrelated
  vocabularies (overall ``DecisionStatus``, worker ``Outcome``, poll/routed
  ``outcome``, confirmation/session ``status``); False-on-string-compare makes
  cross-axis contamination impossible and fails loud on a forgotten ``.value``.

``None`` is NOT a member of any set. ``ApprovalMode.NONE`` (the literal
``"none"`` = "no approval logic applicable") is a distinct concept from Python
``None`` (field absent) -- do not conflate them. Live production emits
``None`` only for ``requested_path_kind`` on identity-only failures (resolver
never ran); the approval fields always carry an enum member -- identity-only
denials set ``NONE``/``DENIED``, not ``None``.
"""
from __future__ import annotations

from enum import Enum


class ApprovalMode(Enum):
    """HOW an allow/deny was reached (orthogonal to overall status)."""

    NONE = "none"          # denied before any approval logic ran
    AUTO = "auto"          # auto-approve flag skipped the gate
    SESSION = "session"    # satisfied by an active session
    WORKFLOW = "workflow"  # went through the approval workflow


class ApprovalOutcome(Enum):
    """The approval-step verdict recorded on the decision."""

    APPROVED = "approved"
    DENIED = "denied"
    PENDING = "pending"
    REJECTED = "rejected"  # ConfirmationHub-only (set by the MCP adapter)


class RequestedPathKind(Enum):
    """Shape of the path the caller presented, as the resolver saw it."""

    ABSOLUTE = "absolute"
    RELATIVE = "relative"
