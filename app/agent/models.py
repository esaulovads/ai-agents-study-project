"""Model adapters: one interface, two implementations (real provider and mock).

The agent loop only knows `adapter.complete(messages, tools) -> ModelResponse`,
so switching the provider (Gemini -> Groq) is a change of environment variables,
and tests/CI run on the mock without network or key.
"""

import threading
import time
from dataclasses import dataclass, field

import openai

from app.config import Settings, get_settings


# ---------- provider errors (no key in messages) ----------

class ProviderError(Exception):
    """Any provider failure that is not a timeout or rate limit."""

    # Filled in by RealModelAdapter so that failed calls are visible in the stats too.
    retries: int = 0
    latency_s: float = 0.0


class ProviderTimeout(ProviderError):
    """The provider did not answer in LLM_TIMEOUT_S."""


class ProviderRateLimited(ProviderError):
    """HTTP 429: free-tier limit exceeded."""


# ---------- response types ----------

@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # raw JSON string as the model returned it; the loop parses it
    # Provider-specific payload that must be sent back unchanged. Gemini 3 puts its
    # thought_signature here; without it the next request fails with HTTP 400.
    extra_content: dict | None = None


@dataclass
class ModelResponse:
    content: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_s: float = 0.0  # whole call including retry pauses
    retries: int = 0  # how many times the request was repeated (429/5xx/timeout)


# ---------- real adapter ----------

class RealModelAdapter:
    """OpenAI-compatible client (Gemini by default) with our own retry loop."""

    def __init__(self, settings: Settings, client=None, sleep=time.sleep):
        self.settings = settings
        self.model_id = settings.llm_model
        # max_retries=0: SDK must not retry silently, otherwise we lose count of calls and quota.
        self.client = client or openai.OpenAI(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            timeout=settings.llm_timeout_s,
            max_retries=0,
        )
        self._sleep = sleep  # injectable so tests do not really wait

    def _scrub(self, text: str) -> str:
        key = self.settings.llm_api_key
        return text.replace(key, "***") if key else text

    def _request(self, messages, tools):
        """One request; translate SDK exceptions into ours. Returns (response, retryable_error)."""
        s = self.settings
        try:
            return self.client.chat.completions.create(
                model=s.llm_model, messages=messages, tools=tools, tool_choice="auto",
                temperature=s.llm_temperature, max_tokens=s.llm_max_tokens,
            ), None
        except openai.APITimeoutError:  # must precede APIConnectionError (it is a subclass)
            return None, ProviderTimeout(f"Провайдер не ответил за {s.llm_timeout_s:.0f} с")
        except openai.APIConnectionError:
            return None, ProviderError("Нет соединения с провайдером")
        except openai.RateLimitError:
            return None, ProviderRateLimited("Превышен лимит запросов провайдера (429)")
        except openai.APIStatusError as e:
            # The provider's own message helps to see why a request was rejected; truncated and scrubbed.
            err = ProviderError(self._scrub(f"Ошибка провайдера: HTTP {e.status_code}: {str(e.body or e.message)[:400]}"))
            if e.status_code >= 500:
                return None, err
            raise err from None  # 400/401/403/404: retrying cannot help

    def complete(self, messages: list[dict], tools: list[dict]) -> ModelResponse:
        start = time.perf_counter()
        attempt = 0
        while True:
            response, error = self._request(messages, tools)
            if error is None:
                break
            if attempt >= self.settings.llm_max_retries:
                error.retries, error.latency_s = attempt, time.perf_counter() - start
                raise error
            self._sleep(2 ** attempt)  # 1, 2, 4... seconds
            attempt += 1
        latency = time.perf_counter() - start

        message = response.choices[0].message
        calls = [
            ToolCall(id=c.id or f"call_{i}", name=c.function.name, arguments=c.function.arguments or "{}",
                     extra_content=(getattr(c, "model_extra", None) or {}).get("extra_content"))
            for i, c in enumerate(message.tool_calls or [])
        ]
        u = response.usage
        return ModelResponse(
            content=message.content, tool_calls=calls,
            prompt_tokens=getattr(u, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(u, "completion_tokens", 0) or 0,
            total_tokens=getattr(u, "total_tokens", 0) or 0,
            latency_s=latency,  # includes retry pauses: it is what the user actually waits
            retries=attempt,
        )


class ThrottledAdapter:
    """Wraps any adapter and keeps at least `min_interval_s` between the starts of model calls.

    Protects the free-tier RPM limit during eval. Wrapping (instead of a sleep inside
    RealModelAdapter) keeps the real adapter simple and works for any adapter.
    """

    def __init__(self, inner, min_interval_s: float, sleep=time.sleep, clock=time.monotonic):
        self.inner, self.min_interval_s = inner, min_interval_s
        self.model_id = inner.model_id
        self._sleep, self._clock = sleep, clock
        self._last_start: float | None = None
        self._lock = threading.Lock()  # the HTTP service calls from several threads: starts must stay spaced

    def complete(self, messages: list[dict], tools: list[dict]) -> ModelResponse:
        with self._lock:  # only the START of a call is serialized, the call itself runs outside the lock
            if self._last_start is not None:
                wait = self.min_interval_s - (self._clock() - self._last_start)
                if wait > 0:
                    self._sleep(wait)
            self._last_start = self._clock()
        return self.inner.complete(messages, tools)


# ---------- mock adapter ----------

class MockModelAdapter:
    """Returns pre-defined responses in order. Used by tests and CI.

    Queue items: ModelResponse, or an Exception instance (raised to simulate a provider failure).
    """

    model_id = "mock"

    def __init__(self, responses: list):
        self.queue = list(responses)
        self.calls: list[list[dict]] = []  # messages seen on each call, for assertions

    def complete(self, messages: list[dict], tools: list[dict]) -> ModelResponse:
        self.calls.append([dict(m) for m in messages])
        if not self.queue:
            raise ProviderError("Mock: очередь ответов пуста")
        item = self.queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def mock_text(content: str) -> ModelResponse:
    """Helper: a plain text answer with fake usage."""
    return ModelResponse(content=content, prompt_tokens=10, completion_tokens=5, total_tokens=15)


def mock_call(name: str, arguments: str = "{}", call_id: str = "call_1") -> ModelResponse:
    """Helper: an answer with one tool call (arguments is a raw JSON string)."""
    return ModelResponse(tool_calls=[ToolCall(call_id, name, arguments)],
                         prompt_tokens=10, completion_tokens=5, total_tokens=15)


def make_adapter(settings: Settings | None = None):
    """Pick the adapter by MODEL_ADAPTER."""
    settings = settings or get_settings()
    if settings.model_adapter == "mock":
        return MockModelAdapter([])
    if settings.model_adapter == "real":
        return RealModelAdapter(settings)
    raise ValueError(f"MODEL_ADAPTER должен быть 'real' или 'mock', а не {settings.model_adapter!r}")
