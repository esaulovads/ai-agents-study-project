"""Optional MLflow Tracing around the agent.

The agent code calls `span(...)` unconditionally. Tracing is OFF by default (tests, API without
MLflow): `span` then returns a do-nothing object and the agent works exactly as before.
The eval runner calls `enable()` after it has configured MLflow.

What goes into spans: tool names, arguments and results, token counts, latency. Never the
API key or request headers: spans are built from our own data, not from the HTTP layer.
"""

from contextlib import contextmanager

_enabled = False


def enable(flag: bool = True) -> None:
    global _enabled
    _enabled = flag


class _NullSpan:
    def set_inputs(self, *_): ...
    def set_outputs(self, *_): ...
    def set_attributes(self, *_): ...


@contextmanager
def span(name: str, span_type: str = "CHAIN", inputs: dict | None = None):
    """Context manager yielding an object with set_inputs / set_outputs / set_attributes."""
    if not _enabled:
        yield _NullSpan()
        return
    import mlflow  # imported lazily: the API/tests do not need MLflow
    with mlflow.start_span(name=name, span_type=span_type) as sp:
        if inputs is not None:
            sp.set_inputs(inputs)
        yield sp
