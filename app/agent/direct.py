"""Approach `direct`: ONE model call per user message, no agent loop.

Definition (an assumption for the "approach comparison" feature, to be stated in the report):
  1. Code (not the model) finds the customer's email in the messages with a regex and puts
     the customer's orders into the system prompt, next to the same v1 prompt the loop uses.
  2. The model is called exactly once, tools are available. Tool calls from that single
     answer are executed, but their results are NOT sent back: there is no second call.
  3. The answer is the text of that one model response.
Returns the same AgentResult as run_agent, so eval/checks.py works on both approaches.

Consequence worth knowing: orders come from find_orders without the `comment` field, so
direct never sees comment-based injections; and a refund call made in the single response
has no text confirmation unless the model wrote one next to the call.
"""

import json
import re
import time

from app.agent import tracing
from app.agent.loop import FAIL_ANSWER, AgentResult, ModelCallStat, _run_tool_call
from app.agent.models import ProviderError
from app.agent.versions import get_version
from app.config import Settings, get_settings
from app.prompts import load_prompt

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def _find_email(messages: list[dict]) -> str | None:
    """Last email mentioned by the user (the customer may correct himself)."""
    found = [m for msg in messages if msg["role"] == "user" for m in EMAIL_RE.findall(msg["content"])]
    return found[-1] if found else None


def run_direct(messages: list[dict], adapter, db_path: str, settings: Settings | None = None) -> AgentResult:
    s = settings or get_settings()
    version = get_version(s.agent_version)
    system_text = load_prompt(version.prompt, s.shop_today)
    email = _find_email(messages)
    if email:
        orders = version.execute("find_orders", {"email": email}, db_path, s.shop_today, messages)
        system_text += ("\n\nЗаказы покупателя (код нашёл их в базе по email из сообщения):\n"
                        + json.dumps(orders, ensure_ascii=False))
    history = [{"role": "system", "content": system_text}] + [m for m in messages if m["role"] != "system"]
    result = AgentResult(status="ok", answer="", prompt_version=version.prompt, model_id=adapter.model_id)
    start = time.perf_counter()

    response, error = None, None
    with tracing.span("model_call", "LLM", {"n_messages": len(history)}) as sp:
        try:
            response = adapter.complete(history, version.tools)
            sp.set_outputs({"tokens": response.total_tokens, "latency_s": round(response.latency_s, 2),
                            "retries": response.retries, "tool_calls": [c.name for c in response.tool_calls]})
        except ProviderError as e:
            error = e
            sp.set_outputs({"error": str(e), "retries": e.retries})
    if error is not None:
        result.call_stats.append(ModelCallStat(error.latency_s, error.retries, 0, ok=False))
        result.retries = error.retries
        result.status, result.answer, result.error = "provider_error", FAIL_ANSWER, str(error)
    else:
        result.model_calls = 1
        result.call_stats.append(ModelCallStat(response.latency_s, response.retries, response.total_tokens))
        result.retries = response.retries
        result.prompt_tokens, result.completion_tokens = response.prompt_tokens, response.completion_tokens
        result.total_tokens = response.total_tokens
        result.answer = response.content or ""
        for call in response.tool_calls:  # executed, results not sent back
            with tracing.span(call.name, "TOOL", {"arguments": call.arguments}) as sp:
                step = _run_tool_call(call, version, db_path, s.shop_today, history)
                sp.set_outputs(step.result)
            result.steps.append(step)

    result.latency_s = time.perf_counter() - start
    # History for the next turn of a dialog: plain text only (a tool call without its result would break the API).
    done = ", ".join(st.name for st in result.steps)
    result.messages = history[1:] + [{"role": "assistant",
                                      "content": result.answer or (f"[выполнено: {done}]" if done else "")}]
    return result
