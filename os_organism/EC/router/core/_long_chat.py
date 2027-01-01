"""Bounded, instance-owned chat. Never retain a request or raw completion in diagnostics."""

import asyncio
import hashlib
import json
import logging
import secrets
from contextlib import contextmanager

LIMIT = 4 << 20
INFERENCE = 1800
logger = logging.getLogger(__name__)


def extended(messages):
    sizes = [len(turn["content"]) if isinstance(turn.get("content"), str) else 0 for turn in messages]
    return max(sizes, default=0) > 32768 or sum(sizes) > 100000


def encode(payload):
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    if len(raw) > LIMIT:
        raise ValueError("Chat exceeds 4 MiB")
    return raw


def tokenizer(payload):
    return dict(model=payload["model"], messages=payload["messages"],
                add_generation_prompt=True, add_special_tokens=False)


class Episode:
    def __init__(self, target):
        self.target = target
        self.task = asyncio.current_task()
        self.done = asyncio.Event()
        self.cancelled = False
        self.interrupted = False
        self.start = asyncio.get_running_loop().time()
        self.evidence = dict(request=secrets.token_hex(16), instance=target[-1], generation=target[-2],
                             trimmed=False, finish=None, usage=None, digest=None, outcome="unknown")

    def budget(self, result, context, output):
        count = result["count"]
        if (type(context) is not int or context < 262144 or result.get("max_model_len") != context
                or type(count) is not int or count <= 0 or type(output) is not int
                or not 1 <= output <= 16384 or count + output > context):
            raise ValueError("Unverified context budget")
        self.evidence.update(rendered=count, allowance=output, context=context)

    def complete(self, data, model):
        self.evidence.update(outcome="missing")
        choice, = data["choices"]
        finish = choice["finish_reason"]
        if finish in ("stop", "length", "content_filter", "tool_calls"):
            self.evidence.update(finish=finish)
        usage = data["usage"]
        counts = [usage[k] for k in ("prompt_tokens", "completion_tokens", "total_tokens")]
        if not all(type(n) is int and 0 <= n <= 2**31 for n in counts):
            raise ValueError("Invalid token usage")
        self.evidence.update(usage=counts)
        text = choice["message"]["content"]
        if (self.cancelled or finish != "stop" or data["model"] != model
                or not isinstance(text, str) or not text.strip()
                or counts[0] != self.evidence["rendered"] or sum(counts[:2]) != counts[2]
                or not 0 < counts[1] <= self.evidence["allowance"]):
            raise ValueError("Incomplete or unverified reply")
        self.evidence.update(digest=hashlib.sha256(text.encode()).hexdigest(), outcome="complete")
        return text


@contextmanager
def track(manager, target):
    episode = Episode(target)
    manager._chat = episode
    try:
        yield episode
        if episode.cancelled:
            raise asyncio.CancelledError
    except TimeoutError:
        episode.evidence.update(outcome="timeout")
        raise
    except asyncio.CancelledError:
        episode.interrupted = True
        episode.evidence.update(outcome="cancelled", digest=None)
        raise
    finally:
        episode.evidence.update(elapsed=round(asyncio.get_running_loop().time() - episode.start, 3))
        manager._chat = None
        episode.done.set()
        logger.info("Chat result %s", json.dumps(episode.evidence))


async def interrupt(manager, target):
    episode = getattr(manager, "_chat", None)
    if not isinstance(episode, Episode):
        return False
    if episode.target != target or episode.cancelled:
        raise ValueError("Chat target changed")
    episode.cancelled = True
    # Keep competing operations out between the chat's slot release and
    # the stop coroutine resuming. Only the owner releases the actual lock.
    manager._chat_handoff = True
    episode.task.cancel()
    try:
        async with asyncio.timeout(5):
            await episode.done.wait()
        if not episode.interrupted:
            raise ValueError("Chat did not yield cleanly")
        return True
    except (TimeoutError, ValueError, asyncio.CancelledError):
        if target[0] == "trial":
            manager.trial.ready = None
        manager._unresolved("Chat cancellation unverified")
        raise
    finally:
        manager._chat_handoff = False
