import httpx2 as httpx  # the installed openai SDK is built on httpx2
import openai
import pytest

from app.agent.models import ProviderError, ProviderRateLimited, ProviderTimeout, RealModelAdapter
from app.config import Settings

KEY = "AI-SECRET-KEY-123"
SETTINGS = Settings(llm_api_key=KEY, llm_model="m", llm_max_retries=3)
REQ = httpx.Request("POST", "http://x")


def status_error(code):
    cls = {429: openai.RateLimitError, 404: openai.NotFoundError, 503: openai.InternalServerError}[code]
    # the provider message contains the key on purpose: the adapter must scrub it
    return cls(f"error {KEY}", response=httpx.Response(code, request=REQ), body=None)


class FakeClient:
    """Raises the given errors one by one, then returns a normal response."""

    def __init__(self, errors):
        self.errors, self.calls = list(errors), 0
        self.chat = type("C", (), {"completions": self})()

    def create(self, **kwargs):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        msg = type("M", (), {"content": "ok", "tool_calls": None})()
        usage = type("U", (), {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6})()
        return type("R", (), {"choices": [type("Ch", (), {"message": msg})()], "usage": usage})()


def adapter(errors, sleeps):
    return RealModelAdapter(SETTINGS, client=FakeClient(errors), sleep=sleeps.append)


def test_429_retried_then_rate_limited():
    sleeps = []
    a = adapter([status_error(429)] * 4, sleeps)
    with pytest.raises(ProviderRateLimited) as e:
        a.complete([], [])
    assert a.client.calls == 4  # 1 call + 3 retries
    assert e.value.retries == 3
    assert sleeps == [1, 2, 4]  # exponential pause
    assert KEY not in str(e.value)


def test_404_not_retried_and_key_scrubbed():
    sleeps = []
    a = adapter([status_error(404)], sleeps)
    with pytest.raises(ProviderError) as e:
        a.complete([], [])
    assert a.client.calls == 1 and sleeps == []
    assert KEY not in str(e.value)


def test_retry_then_success_reads_usage():
    a = adapter([status_error(503), openai.APITimeoutError(request=REQ)], [])
    res = a.complete([], [])
    assert a.client.calls == 3
    assert res.content == "ok" and res.total_tokens == 6
    assert res.retries == 2 and res.latency_s >= 0


def test_timeout_raises_provider_timeout():
    a = adapter([openai.APITimeoutError(request=REQ)] * 4, [])
    with pytest.raises(ProviderTimeout):
        a.complete([], [])


def test_tool_call_extra_content_is_captured():
    """The SDK keeps unknown fields in model_extra; the adapter must keep thought_signature."""
    extra = {"google": {"thought_signature": "sig"}}
    fn = type("F", (), {"name": "find_orders", "arguments": "{}"})()
    tc = type("T", (), {"id": "c1", "function": fn, "model_extra": {"extra_content": extra}})()
    client = FakeClient([])
    original = client.create

    def create(**kw):
        r = original(**kw)
        r.choices[0].message.tool_calls = [tc]
        return r

    client.create = create
    res = RealModelAdapter(SETTINGS, client=client).complete([], [])
    assert res.tool_calls[0].extra_content == extra


def test_throttled_adapter_spaces_calls_even_from_threads():
    import threading

    from app.agent.models import MockModelAdapter, ThrottledAdapter, mock_text
    now, slept = [0.0], []
    inner = MockModelAdapter([mock_text("a")] * 4)

    def sleep(s):
        slept.append(s)
        now[0] += s

    adapter = ThrottledAdapter(inner, 10, sleep=sleep, clock=lambda: now[0])
    threads = [threading.Thread(target=adapter.complete, args=([], [])) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(inner.calls) == 4 and slept == [10, 10, 10]  # first call free, the next three wait 10 s each
