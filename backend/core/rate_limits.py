"""Wait when an LLM provider says to slow down, as free plans do after a few calls a minute."""

import logging
import time
from collections.abc import Callable
from typing import TypeVar

import litellm

logger = logging.getLogger("openeval")
T = TypeVar("T")

MAX_WAITS = 4
DEFAULT_WAIT_SECONDS = 15.0
# Per-minute limits clear within a minute. A longer wait means a daily quota: better to fail and say so.
LONGEST_WAIT_SECONDS = 60.0


def _seconds_to_wait(error: Exception) -> float:
    headers = getattr(error, "litellm_response_headers", None) or {}
    try:
        return max(float(headers.get("retry-after")), 1.0)
    except (TypeError, ValueError):
        return DEFAULT_WAIT_SECONDS


def wait_out_rate_limits(call: Callable[[], T]) -> T:
    """Run `call`, again after the wait the provider asks for each time it reports a rate limit.

    It blocks, so only the worker may use it, not the API.
    """
    for _ in range(MAX_WAITS):
        try:
            return call()
        except litellm.RateLimitError as error:
            seconds = _seconds_to_wait(error)
            if seconds > LONGEST_WAIT_SECONDS:
                raise
            logger.warning("The LLM provider's rate limit is reached, waiting %.0fs", seconds)
            time.sleep(seconds)
    return call()
