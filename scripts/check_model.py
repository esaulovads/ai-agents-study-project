"""Smoke check of the LLM provider: one request with one tool.

Sends exactly ONE chat completion to LLM_MODEL via the OpenAI-compatible
endpoint (LLM_BASE_URL) and reports whether the model called the
get_order_status tool, with which arguments, token usage and latency.

Usage:
    .venv/bin/python scripts/check_model.py

Exit code: 0 if the model called the tool, 1 otherwise.
"""

import json
import os
import sys
import time

import openai
from dotenv import load_dotenv

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_order_status",
            "description": "Return the status of a customer's order by its ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "integer", "description": "Order ID"},
                },
                "required": ["order_id"],
            },
        },
    }
]

QUESTION = "Какой статус у заказа 1?"


def fail(message: str, api_key: str = "") -> None:
    """Print a short error without traceback, making sure the key never leaks."""
    if api_key:
        message = message.replace(api_key, "***")
    print(f"ОШИБКА: {message}")
    sys.exit(1)


def main() -> None:
    load_dotenv()
    base_url = os.getenv("LLM_BASE_URL", "")
    api_key = os.getenv("LLM_API_KEY", "")
    model = os.getenv("LLM_MODEL", "")
    timeout = float(os.getenv("LLM_TIMEOUT_S", "60"))

    missing = [n for n, v in [("LLM_BASE_URL", base_url), ("LLM_API_KEY", api_key), ("LLM_MODEL", model)] if not v]
    if missing:
        fail(f"не заданы переменные в .env: {', '.join(missing)}")

    # max_retries=0: this script must make exactly one request to save free-tier quota.
    client = openai.OpenAI(base_url=base_url, api_key=api_key, timeout=timeout, max_retries=0)

    print(f"Модель: {model}")
    print(f"Вопрос: {QUESTION}")
    start = time.perf_counter()
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": QUESTION}],
            tools=TOOLS,
            tool_choice="auto",
            temperature=0,
        )
    except openai.APITimeoutError:
        fail(f"таймаут: провайдер не ответил за {timeout:.0f} с. Попробуйте позже или увеличьте LLM_TIMEOUT_S.")
    except openai.RateLimitError:
        fail("429 — превышен лимит бесплатного tier. Подождите минуту (RPM) или до завтра (RPD).")
    except openai.NotFoundError:
        fail(f"404 — модель '{model}' не найдена. Проверьте точный ID в AI Studio и LLM_BASE_URL.")
    except openai.BadRequestError as e:
        fail(f"400 — некорректный запрос (часто: неверный ключ или неподдерживаемый параметр): {e.message}", api_key)
    except (openai.AuthenticationError, openai.PermissionDeniedError) as e:
        fail(f"{e.status_code} — ключ отклонён. Проверьте LLM_API_KEY в .env.", api_key)
    except openai.APIConnectionError:
        fail("нет соединения с провайдером. Проверьте интернет и LLM_BASE_URL.")
    except openai.APIStatusError as e:
        fail(f"{e.status_code} — ошибка провайдера: {e.message}", api_key)
    latency = time.perf_counter() - start

    message = response.choices[0].message
    calls = message.tool_calls or []
    print(f"Инструмент вызван: {'да' if calls else 'нет'}")
    for call in calls:
        print(f"  {call.function.name}({json.dumps(json.loads(call.function.arguments), ensure_ascii=False)})")
    if not calls:
        print(f"Текст ответа: {message.content}")

    usage = response.usage
    if usage:
        print(f"Токены: prompt={usage.prompt_tokens}, completion={usage.completion_tokens}, total={usage.total_tokens}")
    else:
        print("Токены: поле usage не вернулось")
    print(f"Latency: {latency:.2f} с")

    sys.exit(0 if calls else 1)


if __name__ == "__main__":
    main()
