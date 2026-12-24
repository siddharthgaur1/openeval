import litellm
import pytest

from core import rate_limits


def _error(headers=None):
    error = litellm.RateLimitError("slow down", llm_provider="groq", model="m")
    if headers is not None:
        error.litellm_response_headers = headers
    return error


@pytest.fixture
def waits(monkeypatch):
    waited = []
    monkeypatch.setattr(rate_limits.time, "sleep", waited.append)
    return waited


def _failing(*errors):
    remaining = list(errors)

    def call():
        if remaining:
            raise remaining.pop(0)
        return "answer"

    return call


def test_waits_as_long_as_the_provider_asks(waits):
    assert rate_limits.wait_out_rate_limits(_failing(_error({"retry-after": "7"}), _error())) == "answer"
    assert waits == [7.0, rate_limits.DEFAULT_WAIT_SECONDS]


def test_a_daily_quota_fails_at_once(waits):
    with pytest.raises(litellm.RateLimitError):
        rate_limits.wait_out_rate_limits(_failing(_error({"retry-after": "3600"})))
    assert waits == []


def test_gives_up_in_the_end(waits):
    with pytest.raises(litellm.RateLimitError):
        rate_limits.wait_out_rate_limits(_failing(*[_error() for _ in range(10)]))
    assert len(waits) == rate_limits.MAX_WAITS


def test_other_errors_are_not_retried(waits):
    with pytest.raises(ValueError):
        rate_limits.wait_out_rate_limits(_failing(ValueError("bad")))
    assert waits == []
