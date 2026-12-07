"""The agent loop, written by hand (no frameworks).

model -> tool calls? -> run tools, append results -> model again ... -> text answer.
"""

import json
import time
from dataclasses import dataclass, field

from app.agent import tracing
from app.agent.models import ProviderError
from app.agent.versions import AgentVersion, get_version
from app.config import Settings, get_settings
from app.prompts import load_prompt

FAIL_ANSWER = "К сожалению, не удалось выполнить запрос. Напишите на support@example.com"


@dataclass
class Step:
    """One executed tool call."""
    name: str
    arguments: dict | str  # str if the model sent broken JSON
    result: dict
    time_s: float


@dataclass
class ModelCallStat:
    """Per model call: lets us tell a slow model from retries on 429/5xx."""
    latency_s: float
    retries: int
    total_tokens: int
    ok: bool = True


@dataclass
class AgentResult:
    status: str  # "ok" | "max_steps" | "provider_error"
    answer: str
    steps: list[Step] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    model_calls: int = 0
    call_stats: list[ModelCallStat] = field(default_factory=list)  # one per model call, incl. failed
    retries: int = 0  # total retries over all model calls
    latency_s: float = 0.0
    prompt_version: str = ""
    model_id: str = ""
    messages: list[dict] = field(default_factory=list)  # full history, for dialogs / confirmation in v2
    error: str = ""  # provider error text (safe: no key)
    error_type: str = ""  # class name of the provider error (ProviderTimeout...): the API maps it to a status code


def _run_tool_call(call, version: AgentVersion, db_path: str, today: str, history: list[dict]) -> Step:
    """Parse arguments and execute one tool call; every failure becomes an error result."""
    start = time.perf_counter()
    try:
        args = json.loads(call.arguments)
        if not isinstance(args, dict):
            raise ValueError
    except ValueError:
        return Step(call.name, call.arguments, {"error": "Аргументы инструмента — не корректный JSON-объект"},
                    time.perf_counter() - start)
    result = version.execute(call.name, args, db_path, today, history)  # v2 tools read the conversation
    return Step(call.name, args, result, time.perf_counter() - start)


def _tool_call_message(call) -> dict:
    """Tool call in the OpenAI message format, echoing provider extras (Gemini thought_signature)."""
    msg = {"id": call.id, "type": "function", "function": {"name": call.name, "arguments": call.arguments}}
    if call.extra_content:
        msg["extra_content"] = call.extra_content
    return msg


def run_agent(messages: list[dict], adapter, db_path: str, settings: Settings | None = None) -> AgentResult:
    """Run the agent on a conversation (list of user/assistant messages)."""
    s = settings or get_settings()
    version = get_version(s.agent_version)
    system = {"role": "system", "content": load_prompt(version.prompt, s.shop_today)}
    history = [system] + [m for m in messages if m["role"] != "system"]
    result = AgentResult(status="ok", answer="", prompt_version=version.prompt, model_id=adapter.model_id)
    start = time.perf_counter()

    # One "step" = one model call; AGENT_MAX_STEPS protects against endless tool loops.
    for _ in range(s.agent_max_steps):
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
            result.retries += error.retries
            result.status, result.answer, result.error = "provider_error", FAIL_ANSWER, str(error)
            result.error_type = type(error).__name__
            break
        result.model_calls += 1
        result.call_stats.append(
            ModelCallStat(response.latency_s, response.retries, response.total_tokens))
        result.retries += response.retries
        result.prompt_tokens += response.prompt_tokens
        result.completion_tokens += response.completion_tokens
        result.total_tokens += response.total_tokens

        if not response.tool_calls:  # text answer: done
            result.answer = response.content or ""
            history.append({"role": "assistant", "content": result.answer})
            break

        history.append({
            "role": "assistant", "content": response.content,
            "tool_calls": [_tool_call_message(c) for c in response.tool_calls],
        })
        for call in response.tool_calls:
            with tracing.span(call.name, "TOOL", {"arguments": call.arguments}) as sp:
                step = _run_tool_call(call, version, db_path, s.shop_today, history)
                sp.set_outputs(step.result)
            result.steps.append(step)
            history.append({"role": "tool", "tool_call_id": call.id,
                            "content": json.dumps(step.result, ensure_ascii=False)})
    else:  # loop ended without break: the model kept calling tools
        result.status, result.answer = "max_steps", FAIL_ANSWER

    result.latency_s = time.perf_counter() - start
    result.messages = history[1:]  # without the system prompt
    return result
