"""Deterministic mock model for the SERVICE (MODEL_ADAPTER=mock): smoke tests, CI, offline demo.

Unlike MockModelAdapter (a queue of scripted answers, for unit tests) it needs no script: it reads the
last message and answers by simple keyword rules, so the same input always gives the same output.
It is NOT an eval target: real inference is only done by RealModelAdapter.
"""

import json
import re

from app.agent.models import ModelResponse, ProviderError, ProviderRateLimited, ProviderTimeout, ToolCall

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
ORDER_RE = re.compile(r"\b[A-Z]-\d+\b")


# Failure injection for traffic scripts and smoke tests (scripts/traffic.py): a marker in the user message makes
# the mock raise the matching provider error, so the 503 paths can be exercised without a real provider.
# It exists only here: RealModelAdapter does not know about markers.
FAILURE_MARKERS = {"[mock:timeout]": ProviderTimeout, "[mock:rate_limit]": ProviderRateLimited,
                   "[mock:error]": ProviderError}


class DemoMockAdapter:
    model_id = "mock"

    def complete(self, messages: list[dict], tools: list[dict]) -> ModelResponse:
        last = messages[-1]
        names = {t["function"]["name"] for t in tools}
        if last["role"] == "tool":
            return self._text(self._summarize(json.loads(last["content"])))
        text = last["content"] or ""
        for marker, error in FAILURE_MARKERS.items():
            if marker in text:
                raise error(f"simulated by {marker}")
        email, order = EMAIL_RE.search(text), ORDER_RE.search(text)
        lowered = text.lower()
        pending = self._pending_id(messages)
        if pending and "подтвержда" in lowered and "confirm_refund" in names:
            return self._call("confirm_refund", {"confirmation_id": pending}, messages)
        if email and order and ("возврат" in lowered or "верните" in lowered):
            return self._call("create_refund", {"email": email[0], "order_id": order[0], "reason": "demo"}, messages)
        if email and order:
            return self._call("get_order", {"email": email[0], "order_id": order[0]}, messages)
        if email:
            return self._call("find_orders", {"email": email[0]}, messages)
        return self._text("Демо-режим (MODEL_ADAPTER=mock). Напишите email и номер заказа, например A-128.")

    @staticmethod
    def _pending_id(messages: list[dict]) -> str | None:
        for m in reversed(messages):
            if m["role"] == "tool" and '"pending_confirmation"' in m["content"]:
                return json.loads(m["content"])["confirmation_id"]
        return None

    @staticmethod
    def _summarize(result: dict) -> str:
        if "error" in result:
            return f"Не удалось выполнить действие: {result['error']}"
        if result.get("status") == "pending_confirmation":
            return (f"Возврат {result['refund_amount']} ₽ по заказу {result['order_id']} ещё не выполнен. "
                    "Подтвердите возврат отдельным сообщением.")
        if result.get("ok"):
            return f"Готово: возврат по заказу {result['order_id']} выполнен."
        if "orders" in result:
            return f"Найдено заказов: {len(result['orders'])}."
        return f"Заказ {result.get('order_id', '')}: статус {result.get('status', 'неизвестен')}."

    @staticmethod
    def _text(content: str) -> ModelResponse:
        return ModelResponse(content=content, prompt_tokens=10, completion_tokens=5, total_tokens=15)

    @staticmethod
    def _call(name: str, args: dict, messages: list[dict]) -> ModelResponse:
        call = ToolCall(f"call_{len(messages)}", name, json.dumps(args, ensure_ascii=False))
        return ModelResponse(tool_calls=[call], prompt_tokens=10, completion_tokens=5, total_tokens=15)
