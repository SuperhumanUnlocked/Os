"""UI-facing DTOs for the S1 Observer control operator routes (BL-192 AP-6b).

One answer shape for both routes. HTTP success is not action success: the
body's ``status`` decides (as on the other operator routes):

- ``success``  the Observer accepted the action; ``outcome`` is ``QUEUED``,
  ``SCHEDULED`` or ``RECOVERED`` and ``targets`` its affected targets (200);
- ``refused``  the action did not run as asked; ``failure`` names why
  (``observer_busy``, ``observer_refused``, ``observer_unavailable``,
  ``observer_wrong_instance``, ``observer_request_invalid``), ``reason`` is the
  Observer's own reason when it gave one (200);
- ``denied``   the capability gate refused the caller (403; ``reason`` the
  gate's token, e.g. ``cluster_not_granted``);
- ``error``    the call was not executed: ``failure_class``
  ``unsupported_action`` when the grant's mode is not ``auto`` (409),
  ``s1_unavailable`` (503), anything else (500).
"""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict


class ObserverActionResponse(BaseModel):
    """The answer of ``POST /ops/observer/request-scan`` and
    ``POST /ops/observer/configure-schedule``."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success", "refused", "denied", "error"]
    outcome: Optional[Literal["QUEUED", "SCHEDULED", "RECOVERED"]] = None
    targets: List[Dict[str, Any]] = []
    instance: Optional[str] = None
    start_id: Optional[str] = None
    action_id: Optional[str] = None
    failure: Optional[str] = None
    reason: Optional[str] = None
    detail: Optional[str] = None
    failure_class: Optional[str] = None
