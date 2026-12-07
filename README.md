# Агент поддержки магазина онлайн-курсов

> Рабочий черновик: полный README (архитектура, воспроизводимость, пределы воспроизводимости) — этап 5.
> Здесь только то, что нужно, чтобы запустить сервис, pipeline, Airflow и тесты.

Python 3.12. Окружение: `python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt`.
Все команды ниже работают **без ключа и сети** (модель — `MODEL_ADAPTER=mock`, pipeline читает сохранённые прогоны).

## Тесты

```bash
MODEL_ADAPTER=mock .venv/bin/python -m pytest -q
```

## Сервис (FastAPI)

```bash
MODEL_ADAPTER=mock .venv/bin/uvicorn app.api:app --port 8000
```

| Эндпоинт | Что делает |
|---|---|
| `GET /health` | процесс жив, БД открывается (модель не вызывается) |
| `GET /version` | commit, `agent_version`, `prompt_version`, модель, версия в Registry, `source` (`registry` или `env`) |
| `POST /ask` `{session_id?, message}` | ответ агента; диалог хранится на сервере, клиент присылает только `session_id` и новое сообщение |
| `POST /confirm` `{session_id, confirmation_id}` | подтверждение возврата; выполняется кодом, модель не вызывается |

Возврат — два шага: `/ask` возвращает `status: pending_confirmation` и `confirmation_id`, деньги двигаются только после `/confirm`
(или после сообщения «да» в чате). Ошибки — всегда `{"error": {"code", "message", "request_id"}}`:
422 плохой ввод, 404 нет сессии или `confirmation_id`, 409 уже подтверждено или возврат не положен, 503 ошибка провайдера, 500 прочее.
Каждый ответ содержит заголовок `X-Request-ID`. Логи — одна JSON-строка на запрос в stdout и `logs/requests.jsonl`
(без текстов сообщений, email и номеров заказов).

Версию агента сервис берёт при старте из Registry (алиас `champion`); если Registry недоступен — из `AGENT_VERSION`.
Сессии лежат в памяти процесса: после перезапуска теряются, воркер один.

Настройки (переменные окружения): `MODEL_ADAPTER`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `AGENT_VERSION`, `DB_PATH`,
`MAX_INPUT_CHARS`, `SESSION_TTL_S`, `MAX_SESSIONS`, `MAX_HISTORY_MESSAGES`, `LOG_FILE`.

## Pipeline: prepare → evaluate → validate → publish

```bash
scripts/run_pipeline.sh 20261206-215345_loop_v2   # проходит: версия регистрируется, champion обновляется
scripts/run_pipeline.sh 20261206-203254_loop_v1   # validate даёт exit 1, publish не запускается
```

Каждый шаг — CLI с кодом возврата (`python -m pipeline.prepare|evaluate|validate|publish`).
`evaluate --from-saved` пересчитывает метрики в `artifacts/pipeline_runs/<id>/` и не трогает `artifacts/eval_runs/`.
`publish` повторно проверяет `validation.json` и идемпотентен: повтор не создаёт новую версию.
Порог — `pipeline/gate_config.yaml`. `mlflow.db` не хранится в git: на чистом клоне Registry пуст, первый `publish` его создаёт.

## Docker

```bash
touch .env mlflow.db                 # compose требует, чтобы эти файлы существовали (пустые — это нормально для mock)
docker compose up -d --build api     # http://localhost:8000
scripts/smoke_test.sh                # сборка, /health, /version, /ask, 422, проверки песочницы, --network none
```

Контейнер: непривилегированный пользователь, `read_only`, `cap_drop: ALL`, `no-new-privileges`, tmpfs для `/tmp` и `/data`,
`mlflow.db` смонтирован read-only. Результат проверок — `artifacts/sandbox_check.txt`.
Для `MODEL_ADAPTER=real` контейнеру нужна сеть до API провайдера и `LLM_*` в `.env`.

## Airflow

```bash
touch mlflow.db
docker compose --profile airflow up -d --build airflow     # UI: http://localhost:8080
```

Один DAG `agent_lifecycle` (параметры `eval_run_id`, `live=false`), без расписания. Зависимости проекта стоят в отдельном venv
внутри образа. Пароль UI генерируется при старте и лежит только в томе контейнера:
`docker compose --profile airflow exec airflow cat /opt/airflow/simple_auth_manager_passwords.json.generated`.
Запуск из CLI: `docker compose --profile airflow exec airflow airflow dags trigger agent_lifecycle --conf '{"eval_run_id": "20261206-203254_loop_v1"}'`.
Чтобы не трогать свой `mlflow.db`, можно указать другой файл: `MLFLOW_DB_FILE=./.airflow/mlflow_demo.db` (файл должен существовать).
Результаты трёх демонстрационных запусков — `artifacts/airflow/`.

## CI

`.github/workflows/ci.yml`: pytest на mock-модели; quality gate на сохранённых результатах
(loop_v2 → exit 0, loop_v1 → exit 1); отдельный job со сборкой образа и `scripts/smoke_test.sh`. Без секретов и сети к провайдеру.
