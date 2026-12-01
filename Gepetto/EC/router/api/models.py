"""Route-local Router API models: health, own release, profile token and errors.
"""

from typing import Any, Dict, Literal, Union

from pydantic import BaseModel, ConfigDict, Field


class OsReleaseResponse(BaseModel):
    """Read-only own-code identity; deliberately independent of runtime health."""

    model_config = ConfigDict(extra="forbid", strict=True)

    kind: Literal["release", "development", "unknown"]
    tag: str | None
    rehearsal: bool | None


class HealthResponse(BaseModel):
    """Response model for /api/health.

    degraded = some backends down but still usable; backend value None =
    not yet probed (cold start). "stopped" is benign: the operator
    deliberately stopped a lifecycle-managed backend, so the probe was skipped.
    It is downgrade-neutral — the aggregate reads "stopped" only when ALL
    required backends are stopped and nothing else is unhealthy/degraded.
    """
    status: Literal["starting", "healthy", "degraded", "unhealthy", "stopped"] = Field(
        ..., description="Service status"
    )
    backends: Dict[str, Union[bool, Literal["stopped"], None]] = Field(
        default_factory=dict,
        description="Backend health status (True/False/None, or 'stopped')",
    )


class ProfilesTokenResponse(BaseModel):
    """Response model for `GET /api/profiles/token`.

    The cheapest honest answer to "has the profile listing changed since I last
    looked" — and deliberately NOT a second listing. It reads the Registry and
    asks NO device, which is the entire reason it exists: `/api/profiles` costs
    one bounded agent read per device per request, so a UI that polled it for
    change detection would turn a listing into device polling nobody asked for.
    The operator surface had no "something changed" signal at
    all before this (F152-18/-19); this is that signal, at Registry cost.

    IT LIVES HERE AND NOT IN `dtos/ui`. That module is the UI's published
    contract surface; this is a route-local cache validator, in the same class
    as `HealthResponse` above — and it is read by exactly one consumer, which
    compares it with the last one and does nothing else with it.

    `token` IS OPAQUE. A consumer compares it for equality and MUST NOT parse
    it, derive a time from it or order two of them: its construction is this
    route's business and is free to change. Inequality means "fetch the listing
    again"; equality means "the rows this Router can see have not moved".

    `profile_count` is beside it for the operator and for diagnosis, never as a
    second change signal — a row swapped for another leaves it identical, which
    is exactly the case the digest exists to catch.
    """

    token: str = Field(
        ...,
        description=(
            "Opaque change token over the Registry's profile rows. Compare "
            "for equality only; never parse."
        ),
    )
    profile_count: int = Field(
        ..., description="How many rows the token was computed over.",
    )


class ErrorResponse(BaseModel):
    """Standard error response format.

    codes: ENGINE_NOT_FOUND, BACKEND_UNHEALTHY, TIMEOUT, INVALID_REQUEST.
    """
    status: str = Field(default="error", description="Status indicator")
    error: str = Field(..., description="Human-readable error message")
    code: str = Field(..., description="Machine-readable error code")
    details: Dict[str, Any] = Field(default_factory=dict, description="Additional context")
