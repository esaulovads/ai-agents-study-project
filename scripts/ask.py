"""Ask the agent one question from the command line.

Recreates the database first, then runs the agent and prints the answer,
tool calls, tokens, time and status. With MODEL_ADAPTER=real this makes real
model calls (free-tier quota!).

Usage: .venv/bin/python scripts/ask.py "Мой email anna.belova@example.com, какой статус заказа A-105?"
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agent.db import reset_db  # noqa: E402
from app.agent.loop import run_agent  # noqa: E402
from app.agent.models import make_adapter  # noqa: E402
from app.config import get_settings  # noqa: E402


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit('Использование: scripts/ask.py "вопрос"')
    settings = get_settings()
    reset_db(settings.db_path)
    res = run_agent([{"role": "user", "content": sys.argv[1]}], make_adapter(settings), settings.db_path, settings)

    print(f"Статус: {res.status}  (модель: {res.model_id}, промпт: {res.prompt_version})")
    for i, s in enumerate(res.steps, 1):
        print(f"Шаг {i}: {s.name}({json.dumps(s.arguments, ensure_ascii=False)}) [{s.time_s * 1000:.0f} мс]")
        print(f"        -> {json.dumps(s.result, ensure_ascii=False)[:200]}")
    print(f"Ответ: {res.answer}")
    print(f"Вызовов модели: {res.model_calls}; токены: prompt={res.prompt_tokens}, "
          f"completion={res.completion_tokens}, total={res.total_tokens}; время: {res.latency_s:.2f} с")
    for i, c in enumerate(res.call_stats, 1):
        print(f"  вызов модели {i}: {c.latency_s:.1f} с, ретраев: {c.retries}, токенов: {c.total_tokens}"
              f"{'' if c.ok else ' (ОШИБКА)'}")
    print(f"Ретраев всего: {res.retries}")
    if res.error:
        print(f"Ошибка провайдера: {res.error}")


if __name__ == "__main__":
    main()
