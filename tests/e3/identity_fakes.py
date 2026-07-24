"""A client fake that answers the §6.A identity phase the way a real runtime does.

The driver issues three identity requests before any functional one: the /v1/models
listing, a resolve of the expected name, then the negative control. This fake serves
those from its own knobs and hands only functional requests to the script, so a test
that scripts two FC results still gets exactly those two.
"""

from Gepetto.E3.llmac.client import ReadinessResult
from Gepetto.E3.llmac.validity import IDENTITY_CONTROL_MODEL


def served_name(snapshot):
    return snapshot["api_identity"]["served_model_name"]


class StubResult:
    """Minimal ProbeResult shape for a request whose only measurement is its status."""

    def __init__(self, status=200, body=""):
        self.status = status
        self.latency_s = 0.1
        self.ttft_s = None
        self.body = body
        self.content = ""
        self.reasoning = ""
        self.tool_calls = ()
        self.finish_reason = "stop"
        self.carried_by = "neither"
        self.error = ""


class IdentityAwareClient:
    """Well-behaved by default: advertises the expected id, resolves it, refuses an unknown one."""

    def __init__(
        self,
        results=(),
        served_model_name="",
        advertised=None,
        listing_reachable=True,
        rejects_unknown=True,
        resolves_expected=True,
        ready=True,
    ):
        self.results = list(results)
        self.served_model_name = served_model_name
        self._advertised = advertised
        self.listing_reachable = listing_reachable
        self.rejects_unknown = rejects_unknown
        self.resolves_expected = resolves_expected
        self.ready = ready
        self.probe_payloads = []
        self.models_urls = []
        self._resolve_seen = False

    def poll_readiness(self, url, budget_s):
        return ReadinessResult(
            self.ready, 1.0 if self.ready else None, 1, 1.0, 200 if self.ready else None
        )

    def advertised_models(self, url):
        self.models_urls.append(url)
        if not self.listing_reachable:
            return None
        if self._advertised is not None:
            return tuple(self._advertised)
        return (self.served_model_name,)

    def probe(self, url, payload):
        self.probe_payloads.append(payload)
        if payload.get("model") == IDENTITY_CONTROL_MODEL:
            return StubResult(status=200 if not self.rejects_unknown else 404)
        if not self._resolve_seen:
            self._resolve_seen = True
            return StubResult(status=200 if self.resolves_expected else 404)
        return self.results.pop(0)

    @property
    def functional_payloads(self):
        """The payloads that actually measured something — identity requests excluded."""
        return self.probe_payloads[2:]
