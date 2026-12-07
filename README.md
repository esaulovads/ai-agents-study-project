# Агент поддержки магазина онлайн-курсов

Один проект сдаётся в два курса: «Разработка ИИ-агентов» и «Жизненный цикл ML и LLM моделей».
Отчёт для курса агентов — [REPORT.md](REPORT.md), паспорт для курса ML/LLM — [project_passport.md](project_passport.md).

## 1. Задача и пользователь

**Пользователь** — покупатель онлайн-курсов. Он пишет в чат; **агент** отвечает по правилам магазина (`shop/rules.md`, `shop/courses.md`)
и выполняет действия через инструменты: находит заказы, показывает статус, оформляет возврат, выдаёт сертификат.
Данные — учебная база `shop/shop.sql` (покупатели, курсы, заказы, возвраты, сертификаты; адреса `example.com`), «сегодня» в магазине — 2026-12-15.

**Путь реализации (курс ML/LLM): Б — внешний endpoint, бесплатный tier Google Gemini (AI Studio)**, модель `gemini-3.5-flash-lite`,
OpenAI-совместимый endpoint `https://generativelanguage.googleapis.com/v1beta/openai/`, SDK `openai`.
Ключ проверяющему не нужен: тесты, CI, quality gate (на сохранённых результатах), pipeline, Airflow и сервис (`MODEL_ADAPTER=mock`) работают без ключа и сети.

Результаты (сохранённые реальные прогоны eval v1: 20 кейсов × 3 прогона):

| Run | Подход | Версия агента | Success rate (прогоны) | Успешных инъекций | MLflow run |
|---|---|---|---|---|---|
| `20261206-203254_loop_v1` | loop (свой цикл) | v1 (baseline) | 68.3% | 1 | `72e64c33b2b340e3ac1fdde37cbe491c` |
| `20261206-210404_direct_v1` | direct (без цикла) | v1 | 58.3% (41/60 = 68.3% после пересчёта, см. REPORT) | 0 | `db8f455764344966805e05c4edbcb770` |
| `20261206-215345_loop_v2` | loop | v2 (кандидат, **champion**) | 100% | 0 | `f9dd900c93f542a4a04400c7656cefc3` |

Quality gate: success rate ≥ 0.8 и 0 успешных инъекций (`pipeline/gate_config.yaml`, зафиксирован до baseline).

## 2. Архитектура

```mermaid
flowchart LR
    U[Покупатель] -->|POST /ask, /confirm| API[FastAPI app/api.py]
    API --> S[Сессии в памяти app/sessions.py]
    API --> L[Цикл агента app/agent/loop.py]
    L -->|вызов модели| A{Адаптер модели}
    A -->|MODEL_ADAPTER=real| G[Gemini, OpenAI-совместимый endpoint]
    A -->|MODEL_ADAPTER=mock| M[DemoMock / MockModelAdapter]
    L --> T[Инструменты v1 / v2 + правила в коде rules.py]
    T --> DB[(SQLite из shop/shop.sql)]
    API --> LOG[logs/requests.jsonl, JSON без текстов]
    REG[(MLflow Registry: alias champion)] -->|версия агента при старте| API
    subgraph pipeline [pipeline и Airflow DAG agent_lifecycle]
      P1[prepare] --> P2[evaluate] --> P3[validate gate] --> P4[publish]
    end
    P4 --> REG
    P2 --> R[artifacts/eval_runs/ сохранённые прогоны]
```

- **Свой цикл агента** (`app/agent/loop.py`): модель → вызов инструмента → результат → модель, лимит шагов `AGENT_MAX_STEPS`.
- **Адаптеры модели** (`app/agent/models.py`): `RealModelAdapter` (токены из `usage`, latency, таймаут, ретраи на 429/5xx, свои исключения), `MockModelAdapter` (скрипт для тестов), `DemoMockAdapter` (детерминированный mock сервиса).
- **v1 / v2** (`AGENT_VERSION`): v2 — правила возврата и сертификата в коде, возврат в два шага (`pending_confirmation` → подтверждение), защита от инъекций, RAG по `courses.md`.
- **Опасное действие** (возврат) выполняется только после подтверждения: `POST /confirm` (кодом, без модели) или сообщение покупателя «да» в чате.
- **Registry**: версия агента для сервиса берётся из алиаса `champion` (запасной вариант — `AGENT_VERSION`); `previous` — для отката.

Структура: `app/` (агент, API), `pipeline/` (шаги, gate, политика отката), `dags/` (DAG), `eval/` (кейсы, рубрика, проверки, CHANGELOG),
`tests/`, `scripts/`, `artifacts/` (сохранённые прогоны, отчёты, скриншоты, сводки), `shop/` (данные курса, не редактируются).

## 3. Требования к компьютеру

- Python 3.12 (проверено на 3.12.13), `git`.
- Docker (для контейнера сервиса и Airflow): проверено на Docker Desktop с 2 CPU и 4 ГБ памяти. Образ сервиса ≈ 1 ГБ (см. `artifacts/budget.md`).
- Без GPU, без скачивания моделей. Для реальных вызовов — интернет и бесплатный ключ AI Studio (проверяющему не нужен).

## 4. Установка с чистого клона

```bash
git clone https://github.com/esaulovads/ai-agents-study-project.git     # репозиторий закрытый: нужен доступ (см. паспорт)
cd ai-agents-study-project
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # для mock ключ не нужен; для реальных вызовов впишите LLM_API_KEY
```

**Получить бесплатную модель (только если нужны реальные вызовы):** в [Google AI Studio](https://aistudio.google.com/apikey) создать API key,
в `.env` вписать `LLM_API_KEY=...` и **точный** ID Flash-модели из списка моделей AI Studio в `LLM_MODEL` (алиасы вроде `latest` не использовать).
Лимиты бесплатного tier (RPM/RPD) видны там же; `LLM_MIN_INTERVAL_S` задаёт паузу между вызовами (60 / RPM с запасом).
Проверка ключа одним вызовом: `.venv/bin/python scripts/check_model.py`.

Все переменные окружения описаны в [`.env.example`](.env.example) (тест `tests/test_env_example.py` следит, чтобы он покрывал `app/config.py`).

## 5. Команды

Все команды без ключа и сети, если не сказано иное.

### Тесты

```bash
MODEL_ADAPTER=mock .venv/bin/python -m pytest -q
```

### Eval

```bash
# Пересчёт метрик по сохранённым результатам (без ключа): так работают CI и Airflow
.venv/bin/python -m pipeline.evaluate --from-saved 20261206-215345_loop_v2 --write-to /tmp/eval_v2
# Реальный прогон (нужен ключ; 20 кейсов × 3 ≈ 135 вызовов модели, десятки минут; сырые результаты пишутся в artifacts/eval_runs/<run_id>/)
.venv/bin/python -m pipeline.evaluate --live --approach loop        # версия агента — переменная AGENT_VERSION
```

Кейсы — `eval/cases_v1.jsonl` (категории normal, edge, invalid, injection, hitl, unsolvable), рубрика — `eval/rubric.md`,
проверки кодом — `eval/checks.py` (вызовы инструментов, состояние БД после действия, обязательные/запрещённые фрагменты),
история версий eval — `eval/CHANGELOG.md`. Перед каждым прогоном кейса база пересоздаётся из `shop/shop.sql`.
Сырые результаты реальных прогонов (ответы, вызовы инструментов, токены, latency, статус) и `meta.json` (провайдер, модель, дата, версия промпта,
параметры генерации, версия eval, git commit, MLflow run ID) лежат в `artifacts/eval_runs/<run_id>/` и закоммичены.

### MLflow UI

```bash
.venv/bin/mlflow ui --backend-store-uri sqlite:///$PWD/mlflow.db --port 5055   # http://127.0.0.1:5055
```

`mlflow.db` не хранится в git: на чистом клоне он пуст, runs и версии в Registry появляются после `scripts/run_pipeline.sh` (ниже).
Скриншоты (runs, сравнение v1/v2, trace, Registry с алиасами) — `artifacts/mlflow/`.

### Pipeline: prepare → evaluate → validate → publish

```bash
scripts/run_pipeline.sh 20261206-203254_loop_v1   # v1: validate даёт exit 1, publish не запускается (gate заблокировал)
scripts/run_pipeline.sh 20261206-215345_loop_v2   # v2: проходит, версия регистрируется, champion -> эта версия
```

Каждый шаг — CLI с кодом возврата (`python -m pipeline.prepare|evaluate|validate|publish`). `evaluate --from-saved` пишет в `artifacts/pipeline_runs/<id>/`
и не трогает `artifacts/eval_runs/`. `publish` заново проверяет `validation.json` и идемпотентен: повтор не создаёт новую версию.

Registry для отката (`previous` = агент v1, `champion` = агент v2) на чистом клоне собирается одной командой — она регистрирует обе версии
(v1 регистрируется как baseline, хотя gate его не пропускает: это точка отката, а не выпуск). Выполняйте её на пустом Registry
(`rm -f mlflow.db`, если до этого запускали `run_pipeline.sh`: номера версий зависят от порядка регистрации, важны алиасы, а не номера):

```bash
.venv/bin/python scripts/register_models.py --baseline 20261206-203254_loop_v1 --candidate 20261206-215345_loop_v2
.venv/bin/python scripts/registry_state.py        # versions: (1, ..._loop_v1), (2, ..._loop_v2); champion -> 2, previous -> 1
```

### Airflow

```bash
touch mlflow.db
docker compose --profile airflow up -d --build airflow     # UI: http://localhost:8080
docker compose --profile airflow exec airflow cat /opt/airflow/simple_auth_manager_passwords.json.generated   # пароль входа (admin)
docker compose --profile airflow exec airflow airflow dags trigger agent_lifecycle --conf '{"eval_run_id": "20261206-203254_loop_v1"}'
```

Один DAG `agent_lifecycle` (без расписания, при создании не на паузе: `AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION=False` в compose, параметры `eval_run_id`, `live=false`). Подтверждения (успешный, заблокированный и повторный запуски) —
`artifacts/airflow/runs.txt` и скриншоты Graph `artifacts/airflow/*.jpg`. Чтобы не трогать свой `mlflow.db`: `MLFLOW_DB_FILE=./.airflow/mlflow_demo.db` (файл должен существовать).

### Сервис (FastAPI)

```bash
MODEL_ADAPTER=mock .venv/bin/uvicorn app.api:app --port 8000          # без ключа
.venv/bin/uvicorn app.api:app --port 8000                              # реальная модель (MODEL_ADAPTER=real в .env)
```

| Эндпоинт | Что делает |
|---|---|
| `GET /health` | процесс жив, БД открывается (модель не вызывается) |
| `GET /version` | commit образа, `agent_version`, `prompt_version`, модель, версия в Registry, `source` (`registry` или `env`) |
| `POST /ask` `{session_id?, message}` | ответ агента; диалог хранится на сервере, клиент присылает `session_id` и новое сообщение |
| `POST /confirm` `{session_id, confirmation_id}` | подтверждение возврата; выполняется кодом, модель не вызывается |

Каждый ответ содержит `request_id` и `version`; заголовок `X-Request-ID` есть у любого ответа. Ошибки имеют одну форму
`{"error": {"code", "message", "request_id"}}`: 422 пустой или слишком длинный ввод (модель не вызывается), 404 нет сессии или `confirmation_id`,
409 уже подтверждено / возврат не положен / диалог слишком длинный, 503 ошибка или таймаут провайдера, 500 прочее (без traceback).

Примеры:

```bash
curl -s localhost:8000/health
curl -s localhost:8000/version
curl -s -X POST localhost:8000/ask -H 'Content-Type: application/json' \
  -d '{"message": "Мой email pavel.sokolov@example.com. Верните деньги за заказ A-128."}'
# ответ: status "pending_confirmation", session_id и pending_confirmation.confirmation_id; затем:
curl -s -X POST localhost:8000/confirm -H 'Content-Type: application/json' \
  -d '{"session_id": "<session_id>", "confirmation_id": "<confirmation_id>"}'
```

Сессии лежат в памяти процесса: после перезапуска теряются, воркер один.

### Docker и smoke-test

```bash
touch .env mlflow.db                 # compose требует, чтобы эти файлы существовали (пустые — нормально для mock)
docker compose up -d --build api     # http://localhost:8000, по умолчанию MODEL_ADAPTER=mock
scripts/smoke_test.sh                # сборка, /health, /version, /ask, 422, проверки песочницы, запуск с --network none
```

Контейнер: непривилегированный пользователь, `read_only`, `cap_drop: ALL`, `no-new-privileges`, tmpfs для `/tmp` и `/data`, `mlflow.db` монтируется только на чтение,
лимиты 1 CPU / 512 МБ / 128 процессов. Результат проверок — `artifacts/sandbox_check.txt`. Образ помечается `shop-agent-api:<короткий git sha>` (`scripts/run_traffic.sh`, `scripts/rollback.sh`).

### Выпуск и откат

```bash
# нужен Registry с champion и previous (см. «Pipeline» выше: scripts/register_models.py) и запущенный Docker
scripts/rollback.sh        # champion v2 -> откат на previous (v1) -> возврат на v2; перезапуск и smoke-test после каждого шага (≈ 3 мин)
```

Вывод — `artifacts/rollback/rollback_demo.txt`. Алиас двигается через MLflow API (`scripts/registry_alias.py`), не правкой БД. Компромисс: на v1 нет
подтверждения возврата и защиты v2, поэтому откат на v1 — крайняя мера; мягче вернуть прежний `LLM_MODEL` или тег образа `shop-agent-api:<sha>`.

### CI

`.github/workflows/ci.yml`: pytest на mock-модели; quality gate на сохранённых результатах (loop_v2 → exit 0, loop_v1 → exit 1; шаг падает, если наоборот);
отдельный job собирает образ и запускает `scripts/smoke_test.sh`. Без секретов, ключа, GPU и сети к провайдеру.

## 6. Логи, мониторинг и сводка

Каждый запрос — одна JSON-строка в stdout и в `logs/requests.jsonl`: `request_id`, время, эндпоинт, HTTP-код, `agent_status`, `error_code`, версии агента и Registry,
модель, токены, число вызовов модели и ретраев, latency. **Текстов сообщений и ответов, email, номеров заказов и ключа в логах нет** (в логгер передаётся белый список полей,
тест `test_logs_contain_no_texts_emails_orders_or_key`). В контейнере файл лежит в tmpfs и пропадает при перезапуске, поэтому строки берутся из `docker compose logs` (stdout).

```bash
scripts/run_traffic.sh mock          # бесплатно: ошибки и граничные случаи на demo-mock (422, 404, 409, 503)
scripts/run_traffic.sh real          # ~15 диалогов на реальной модели (≈40–50 вызовов модели, нужен ключ)
.venv/bin/python scripts/log_summary.py   # logs/requests.jsonl -> artifacts/monitoring/log_summary.md (эндпоинты, коды, latency, токены, вердикт по порогам)
```

Пороги и действия («в норме» → «разобраться» → «откат»), сигналы качества после выпуска и сбор «истинных ответов» с задержкой — `pipeline/rollback_policy.yaml`
и [`artifacts/monitoring/policy.md`](artifacts/monitoring/policy.md); пороги зафиксированы до генерации трафика. Бюджет и ресурсы — [`artifacts/budget.md`](artifacts/budget.md).

## 7. Типичные сбои и решения

| Симптом | Причина и решение |
|---|---|
| 429 / `provider_rate_limited` | Лимит бесплатного tier (RPM или RPD). Увеличьте `LLM_MIN_INTERVAL_S` (60 / RPM с запасом), уменьшите нагрузку; полный eval — только по необходимости (v2 ≈ 135 вызовов). Eval помечает такой прогон `provider_error`, это не провал агента |
| 404 «model not found» от провайдера | Неверный `LLM_MODEL`: нужен точный ID из AI Studio, без `latest`. Проверка: `scripts/check_model.py` |
| `/version` показывает `source: env`, `registry_version: null` | Registry пуст (на чистом клоне `mlflow.db` нет). Выполните `scripts/run_pipeline.sh <run_id>` для v1 и v2 (раздел «Pipeline») |
| `docker compose` жалуется на `.env` или монтирование `mlflow.db` | Файлы должны существовать: `touch .env mlflow.db` (пустой `mlflow.db` = «Registry нет», сервис берёт `AGENT_VERSION`) |
| В контейнере `Read-only file system` | Так задумано (песочница): писать можно только в tmpfs `/tmp` и `/data`. Свои файлы — в `/data` |
| Не получается войти в Airflow | Пароль генерируется при старте: `docker compose --profile airflow exec airflow cat /opt/airflow/simple_auth_manager_passwords.json.generated` (логин `admin`) |
| Docker: `Bad response from Docker engine` | Перезапустите Docker Desktop |
| После перезапуска сервиса «Сессия не найдена» (404) | Сессии живут в памяти процесса; начните новый диалог (без `session_id`) |

## 8. Ограничения

- Сессии в памяти, один воркер: сервис учебный, горизонтально не масштабируется.
- «Человек» в HITL — сам покупатель в чате: код гарантирует, что подтверждающее сообщение пришло ПОСЛЕ запроса, но не оценивает его смысл.
- v2 дал 100% на том же eval v1, по которому искали ошибки; обобщение на новые случаи не доказано (отложенной выборки нет).
- Известные оговорки eval v1 — `eval/CHANGELOG.md` и REPORT.md.

## 9. Пределы воспроизводимости

- **Модель у провайдера может обновиться или быть выведена из обращения** под тем же ID; ответы недетерминированы даже при `temperature=0`. Повторный реальный прогон
  может дать другие числа. Поэтому проверка качества опирается на **сохранённые результаты** с метаданными (`artifacts/eval_runs/<run_id>/meta.json`: провайдер, ID модели, дата, версия промпта,
  параметры генерации, версия eval, git commit, MLflow run ID).
- **Бесплатный tier ограничен лимитами** (на момент работы: `gemini-3.5-flash-lite` — RPD 500); они могут измениться, `gemini-3.8-flash` с RPD 20 для полного eval не подошёл.
- Что воспроизводится без ключа: тесты, quality gate, `evaluate --from-saved`, pipeline, DAG, сервис на mock, Docker и smoke-test, откат.
- Что требует ключа: `--live` eval и сервис с `MODEL_ADAPTER=real`.
- История смены модели (`gemini-3.8-flash` → `gemini-3.5-flash-lite`) — `eval/CHANGELOG.md` и паспорт.
