"""The endpoint provider: Inspect's OpenAI-compatible client against a URL.

LOCAL_ENDPOINT is the canonical target (a separately qualified local Subject;
its identity is the `revision` the caller states). CLOUD_API uses the same
client and is optional. Credentials come only from an environment variable
the caller names; there is no default name, and the key is always passed to
Inspect explicitly so its `<SERVICE>_API_KEY` lookup never runs. Sampling is
`temperature 0`, no retries, one bounded attempt. The used model id is the
one the endpoint answered with.
"""
from __future__ import annotations

import asyncio
import math
import os
import re
from importlib.metadata import version
from typing import Iterable

from ...contracts import canonical_json
from .identity import UNSPECIFIED, JudgeSubject, judgement_ref
from .outcome import (
    JUDGE_OUTPUT_INVALID,
    JUDGE_RUBRIC_INVALID,
    JUDGE_UNAVAILABLE,
    AssessedSubject,
    JudgeError,
    JudgeEvidence,
    JudgeFault,
    JudgeResponse,
    build_prompt,
    parse_json_object,
    parse_verdict,
    raw_ref,
)
from .rubric import Rubric

DEFAULT_TIMEOUT_SECONDS = 120.0
SAMPLING = {"temperature": 0}
#: Inspect's service segment; `base_url` and `api_key` are always explicit.
INSPECT_SERVICE = "gepetto-judge"
_NO_AUTH_KEY = "not-required"
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
ENDPOINT_CLASSES = ("LOCAL_ENDPOINT", "CLOUD_API")


class EndpointProvider:
    def __init__(self, url: str, model: str, *, assessed: AssessedSubject,
                 credential_env: str | None = None, revision: str = UNSPECIFIED,
                 provider_class: str = "LOCAL_ENDPOINT", timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            raise JudgeError("an endpoint judge needs an http(s) URL")
        if not isinstance(model, str) or not model.strip():
            raise JudgeError("an endpoint judge needs an explicit model")
        if not isinstance(assessed, AssessedSubject):
            raise JudgeError("an endpoint judge needs the assessed Subject")
        if credential_env is not None and not _ENV_NAME.fullmatch(credential_env):
            raise JudgeError("credential_env must name an environment variable")
        if provider_class not in ENDPOINT_CLASSES:
            raise JudgeError(f"an endpoint judge is one of {ENDPOINT_CLASSES}")
        self._url = url
        self._model = model
        self._assessed = assessed
        self._credential_env = credential_env
        self._revision = revision
        self._class = provider_class
        self._timeout = float(timeout)

    def _subject(self, rubric: Rubric, model: str) -> JudgeSubject:
        return JudgeSubject(self._class, f"inspect-openai-api/{version('inspect_ai')}", model,
                            self._revision, rubric.digest, SAMPLING,
                            judgement_ref(rubric.name, rubric.version))

    def _api_key(self) -> str | None:
        if self._credential_env is None:
            return _NO_AUTH_KEY
        return os.environ.get(self._credential_env) or None

    async def _generate(self, prompt: str, api_key: str):
        from inspect_ai.model import ChatMessageUser, GenerateConfig, get_model

        config = GenerateConfig(temperature=0, max_retries=0, timeout=math.ceil(self._timeout))
        # `max_retries` twice: Inspect's retry loop (config) and the OpenAI SDK client's
        # own (model arg, default 2), so an unreachable Judge is one attempt.
        model = get_model(f"openai-api/{INSPECT_SERVICE}/{self._model}", base_url=self._url,
                          api_key=api_key, config=config, client_timeout=self._timeout,
                          memoize=False, max_retries=0)
        return await model.generate([ChatMessageUser(content=prompt)], config=config)

    def judge(self, rubric: Rubric, evidence: Iterable[JudgeEvidence]) -> JudgeResponse | JudgeFault:
        evidence = tuple(evidence)
        self._assessed.refuse(model=self._model, endpoint=self._url)
        requested = self._subject(rubric, self._model)
        if rubric.defect is not None:
            return JudgeFault(JUDGE_RUBRIC_INVALID, rubric.defect, requested)
        api_key = self._api_key()
        if api_key is None:
            return JudgeFault(JUDGE_UNAVAILABLE, "CREDENTIAL_UNSET", requested)
        try:
            output = asyncio.run(self._generate(build_prompt(rubric, evidence), api_key))
        except Exception as error:  # every client failure is the Judge being unreachable
            return JudgeFault(JUDGE_UNAVAILABLE, f"CLIENT_{type(error).__name__}", requested)
        if output.error:
            return JudgeFault(JUDGE_UNAVAILABLE, "OUTPUT_ERROR", requested)
        used = output.model if isinstance(output.model, str) and output.model.strip() else self._model
        self._assessed.refuse(model=used)
        ran = self._subject(rubric, used)
        raw = canonical_json({"model": used, "completion": output.completion})
        ref = raw_ref(raw)
        fields = parse_verdict(parse_json_object(output.completion.strip()), rubric, evidence)
        if isinstance(fields, str):
            return JudgeFault(JUDGE_OUTPUT_INVALID, fields, ran, ref, raw)
        return JudgeResponse(ran, raw_ref=ref, raw=raw, **fields)
