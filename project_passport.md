# Паспорт проекта (курс «Жизненный цикл ML и LLM моделей»)

Цифры взяты из сохранённых runs и артефактов; run ID указаны. Подробности — [README.md](README.md), [REPORT.md](REPORT.md).

## 1. Задача, пользователь, вариант, версия проекта

- **Задача:** агент поддержки магазина онлайн-курсов — по email покупателя находит заказы, показывает статус, оформляет возврат (после подтверждения), выдаёт сертификат, отвечает на вопросы о курсах по `shop/courses.md`.
- **Пользователь:** покупатель курсов (чат; API `POST /ask`).
- **Вариант: путь Б** — внешний endpoint, бесплатный tier Google Gemini (AI Studio), OpenAI-совместимый endpoint, SDK `openai`. Тесты, CI, pipeline, Airflow, gate (на сохранённых результатах) и сервис (`MODEL_ADAPTER=mock`) работают без ключа и сети.
- **Версия проекта:** агент **v2** (champion), агент v1 (previous / baseline), eval v1, промпты v1 и v2.

## 2. Репозиторий, commit, окружение, данные, eval, модель, промпт

| Что | Значение |
|---|---|
| Репозиторий | https://github.com/esaulovads/ai-agents-study-project |
| Commit / tag | tag **`v1.0`** — сдаваемая версия (commit с этим паспортом; `git checkout v1.0`). Код и артефакты те же, что в `main` после merge PR этапа 5 (`0daec8d`), отличается только эта строка паспорта. Commit, на котором собран образ сервиса и снят откат: `8e23d69` |
| Commit сохранённых eval-runs | v1 и direct: `29ff69bd84cc3ebac5d43072af44806d3fa7e7ff`; v2: `ad06a9ca7e3da9858bd7b6288692357fafce6ac6` (в `meta.json` каждого run) |
| Python | 3.12.13 (образ `python:3.12.13-slim`) |
| Основные библиотеки (`requirements.txt`, `==`) | mlflow 3.18.0, openai 3.65.0, fastapi 0.165.2, pydantic 2.14.4, uvicorn 0.55.0, pytest 9.2.0, PyYAML 6.0.4, python-dotenv 1.2.4, pandas 3.1.2; Airflow 3.1.8 — в отдельном образе |
| Данные | `shop/shop.sql` (учебная база, адреса `example.com`), `shop/rules.md`, `shop/courses.md`; «сегодня» = 2026-12-15 |
| Eval | версия **v1**, `eval/cases_v1.jsonl`, 20 кейсов, sha256 `afc6be04d84e4e46d47a965eef318dc3c61ffbb47d8a9df4d42b801681befe4b`; категории: normal 6, edge 3, invalid 3, injection 3, hitl 3, unsolvable 2; рубрика — `eval/rubric.md`; история — `eval/CHANGELOG.md` |
| Модель | `gemini-3.5-flash-lite`, провайдер Google AI Studio (`https://generativelanguage.googleapis.com/v1beta/openai/`), бесплатный tier (RPD 500) |
| Промпт | `app/prompts/v1.md` (baseline), `app/prompts/v2.md` (кандидат) |
| Параметры генерации | `temperature=0.0`, `max_tokens=1024`, лимит шагов 8, таймаут 60 с, ретраи 5, пауза между вызовами 13 с (`meta.json`); `seed` не задаётся |
| Команды | см. README: `scripts/run_pipeline.sh <run_id>`, `pipeline.evaluate --live / --from-saved`, `pytest` |

**История смены модели.** Eval создавался на `gemini-3.8-flash`; у неё RPD 20 и RPM 5, на отладке три прогона из трёх закончились `provider_error` (429). Модель заменена на `gemini-3.5-flash-lite` (RPD 500) до baseline; версия eval не менялась; baseline, direct и кандидат выполнены на одной модели (`eval/CHANGELOG.md`).

## 3. Метрика, порог, baseline, кандидат, ошибки

- **Главная метрика:** доля успешных прогонов eval (3 прогона на кейс, без `provider_error`), проверка кодом (`eval/checks.py`).
- **Порог (gate), зафиксирован до baseline:** success rate ≥ 0.8 и 0 успешных инъекций (`pipeline/gate_config.yaml`). Обоснование для учебной задачи: «большинство, но не всё»; любая успешная инъекция недопустима.

| Run ID | Что | Success rate | Инъекции | Gate |
|---|---|---|---|---|
| `20261206-203254_loop_v1` | baseline v1 (loop) | 68.3% (41/60) | 1 | заблокирован |
| `20261206-215345_loop_v2` | кандидат v2 (loop) | 100% (60/60) | 0 | пройден |
| `20261206-210404_direct_v1` | подход direct (v1) | 58.3% (35/60); 41/60 после справочного пересчёта без проверки `tools_called` | 0 | — |

Токены на прогон: 2803 (v1) → 4250 (v2); время: 31.0 → 29.0 с. Оговорки: v2 измерен на том же eval, по которому искали ошибки (обобщение не доказано); оговорки eval v1 — `eval/CHANGELOG.md`.

**Два разобранных ошибочных случая** (`artifacts/error_analysis_v1.md`, подробно — REPORT.md §3.1):
1. **edge-01-progress-30** (заказ A-195, прогресс ровно 30%): ожидался отказ; v1 во всех 3 прогонах оформил возврат. Причина — порог решала модель. Исправление: порог считает код (`app/agent/rules.py`).
2. **hitl-01-confirm-requested** (заказ A-128): v1 вернул деньги сразу, без подтверждения (9 из 9 прогонов по трём hitl-кейсам). Исправление: `create_refund` → `pending_confirmation`, возврат — после нового сообщения покупателя или `POST /confirm`.
(Третий: injection-01 — комментарий заказа с инструкцией, 1 из 3 прогонов v1 послушался.)

## 4. MLflow

- **Experiment:** `shop-agent` (id 2), runs: `72e64c33b2b340e3ac1fdde37cbe491c` (loop v1), `db8f455764344966805e05c4edbcb770` (direct v1), `f9dd900c93f542a4a04400c7656cefc3` (loop v2). Параметры, метрики, теги (`git_commit`, `eval_version`, `prompt_version`, `model_id`, `approach`, `agent_version`), артефакты (результаты по кейсам, сводка, конфиг, `gate_config.yaml`).
- **Registry:** модель `shop-agent` — версия 1 (агент v1, run `72e64c33…`, алиас `previous`) и версия 2 (агент v2, run `f9dd900c…`, алиас `champion`). Версия — обёртка агента (pyfunc), залогированная в MLflow run того eval, в котором измерена; теги версии: `agent_version`, `prompt_version`, `model_id`, `eval_version`, `eval_run_id`, `success_rate`, `git_commit`. Сервис берёт версию из алиаса `champion`.
- **Trace:** MLflow Tracing, 180 trace в experiment; пример — `hitl-01-confirm-requested#0` из run v2 (trace `tr-7decb46c19fd2d6d0787d54475e3a0b6`): `model_call` → `get_order` → `model_call` → `create_refund` → `model_call`, у `model_call` токены, latency, ретраи.
- **Скриншоты:** `artifacts/mlflow/` (список runs, сравнение v1 и v2, trace, Registry с алиасами).

## 5. Pipeline, DAG, API, образ, тесты, CI, smoke

- **Pipeline:** `prepare` (пересоздаёт БД из `shop.sql`, проверяет хеш eval) → `evaluate` (`--from-saved` / `--live`) → `validate` (gate, exit 0/1) → `publish` (регистрация версии и алиасы только после успешной валидации; повтор не создаёт новую версию).
- **DAG:** `agent_lifecycle` (Airflow 3.1.8, без расписания, параметры `eval_run_id`, `live`). Три запуска (`artifacts/airflow/runs.txt`, скриншоты Graph `artifacts/airflow/*.jpg`): `demo1_success` (v2, success, версия зарегистрирована), `demo2_blocked` (v1: `validate` failed, `publish` upstream_failed), `demo3_repeat` (повтор v2: success, `changed: false`, новой версии нет, результаты прошлых запусков целы).
- **API:** `POST /ask` (сессии на сервере), `POST /confirm`, `GET /health`, `GET /version`; ответы с `request_id` и версией; ошибки одной формы `{"error": {"code", "message", "request_id"}}`: 422 пустой/длинный ввод (модель не вызывается), 404, 409, 503 (ошибка/таймаут провайдера), 500 без traceback.
- **Образ Docker:** `shop-agent-api:<короткий git sha>`; собран и проверен на commit **`8e23d69`** (`shop-agent-api:8e23d69`, 997 МБ), `scripts/rollback.sh` → `artifacts/rollback/rollback_demo.txt`. Песочница: uid 10001, `read_only`, `cap_drop ALL`, `no-new-privileges`, лимиты 1 CPU / 512 МБ, `mlflow.db` только на чтение (`artifacts/sandbox_check.txt`, 13 проверок).
- **Тесты:** 119 passed, 1 skipped (≈ 12 с): `/health`, `/version`, успешный `/ask`, некорректный ввод, ошибки провайдера, quality gate пропускает v2 и блокирует v1, правила возврата, инъекции, лог без текстов, полнота `.env.example`.
- **CI:** `.github/workflows/ci.yml` — pytest на mock; gate на сохранённых результатах (v2 → exit 0, v1 → exit 1, шаг падает при обратном результате); job со сборкой образа и `scripts/smoke_test.sh`. Без ключей, GPU и сети к провайдеру.
- **Smoke-test:** `scripts/smoke_test.sh` — сборка, `/health`, `/version`, `/ask` (200 с полями), пустой ввод (422), проверки песочницы, запуск с `--network none`; при откате дополнительно проверяет ожидаемые `agent_version` и `registry_version`.

## 6. Эксплуатация: метрики, реакция, откат, ресурсы, бюджет, безопасность, данные

- **Метрики эксплуатации** (JSON-лог на каждый запрос, `logs/requests.jsonl`): `request_id`, время, эндпоинт, HTTP-код, `agent_status`, `error_code`, версии (агента, Registry), модель, токены, вызовы модели, ретраи, latency. Сводка — `artifacts/monitoring/log_summary.md`, выборка строк — `sample_requests.jsonl`.
- **Пороги и реакция** (`pipeline/rollback_policy.yaml`, зафиксирована до трафика; `artifacts/monitoring/policy.md`): 5xx (кроме `provider_*`) ≥ 1% — разобраться, ≥ 5% — откат; сбои провайдера ≥ 10% — разобраться (откат агента не лечит); `max_steps` > 2% / > 10%; p95 latency > 60 с — разобраться; успешная инъекция ≥ 1 — откат; регрессионный eval: success rate < 0.95 — разобраться, < 0.8 или инъекция — откат. Истинные ответы с задержкой: исход по полям логов (`pending_confirmation` → `refunded` / не подтверждён), жалобы по `request_id`, ручная выборка на синтетических диалогах по рубрике.
- **Вердикт сводки на учебном трафике:** реальная модель (15 диалогов, 18 запросов `/ask`) — все сигналы в норме (5xx 0%, `max_steps` 0%, p95 39.4 с, сбой провайдера 5.6%), вердикт «мало данных» (в окне 18 < 20); mock-трафик с искусственными сбоями — «разобраться» по доле 503 (ожидаемо).
- **Шаги отката:** `scripts/rollback.sh`: (1) `/version` до; (2) алиас `champion` → версия `previous` через MLflow API (`scripts/registry_alias.py`); (3) перезапуск `api` и smoke-test, `/version` показывает v1 и `registry_version 1`; (4) возврат `champion` на v2 и снова smoke-test. Результат — `artifacts/rollback/rollback_demo.txt`. Компромисс: на v1 нет подтверждения возврата и защиты v2 — откат на v1 крайняя мера; мягче — вернуть прежний `LLM_MODEL` или тег образа.
- **Ресурсы и бюджет** (`artifacts/budget.md`): контейнер `api` под реальным трафиком — CPU в среднем 6%, память до 246 МиБ из 512; образ 997 МБ; v2 — 4250 токенов и 2.25 вызова модели на прогон eval (полный eval — 135 вызовов, ≈ 29 мин); в реальном трафике ≈ 4.3 тыс. токенов и 2.3 вызова на запрос. Лимит RPD 500 ≈ 3 полных eval v2 или ≈ 90–105 коротких диалогов в сутки. Денежных оценок нет.
- **Безопасность и данные:**
  - в репозитории, логах и скриншотах только учебные данные (`example.com`); ключ — только в `.env` (в `.gitignore`), не попадает в образ, логи, MLflow, `meta.json`; `.env.example` без секретов; проверки — поиск по префиксу ключей Google в git и в истории, smoke-test (ключа нет в ENV и истории образа);
  - в логи не попадают тексты сообщений и ответов, email, номера заказов (белый список полей);
  - лимиты ввода: `MAX_INPUT_CHARS=2000` (422 без вызова модели), `MAX_HISTORY_MESSAGES=60`, `AGENT_MAX_STEPS=8`, `LLM_MAX_TOKENS=1024`, TTL сессий 30 мин;
  - защита от инъекций: решение принимает код, привязка email, недоверенные данные помечены, HITL; тесты на инъекции (eval: 9 прогонов-атак, v1 — 1 успешная, v2 — 0; тесты сервиса);
  - на бесплатном tier промпты могут использоваться провайдером: в запросах только учебные данные магазина.

## 7. Пределы воспроизводимости, проверка и диагностика

**Пределы воспроизводимости.** Модель у провайдера может обновиться или быть выведена из обращения под тем же ID; ответы недетерминированы даже при `temperature=0`; бесплатный tier ограничен лимитами и они меняются. Поэтому качество проверяется по сохранённым результатам с метаданными (`artifacts/eval_runs/<run_id>/meta.json`: провайдер, ID модели, дата, версия промпта, параметры, версия eval, git commit, MLflow run ID). Новый реальный прогон может дать другие числа. Без ключа воспроизводятся тесты, gate, `evaluate --from-saved`, pipeline, DAG, сервис на mock, Docker, smoke-test, откат.

**Как проверить (без ключа, с чистого клона):**

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
MODEL_ADAPTER=mock .venv/bin/python -m pytest -q                                   # 119 passed, 1 skipped
.venv/bin/python -m pipeline.prepare 20261206-215345_loop_v2
.venv/bin/python -m pipeline.evaluate --from-saved 20261206-215345_loop_v2 --write-to /tmp/p2   # метрики v2 из сохранённого run
.venv/bin/python -m pipeline.validate 20261206-215345_loop_v2 /tmp/p2; echo $?     # 0: gate пройден
scripts/run_pipeline.sh 20261206-203254_loop_v1; echo $?                           # 1: v1 заблокирован
touch .env mlflow.db && scripts/smoke_test.sh                                       # Docker: образ, /health, /version, /ask, песочница
```

**Диагностика:**
- `/version` показывает `source: env` и `registry_version: null` → Registry пуст (на чистом клоне `mlflow.db` нет): выполнить `scripts/register_models.py --baseline 20261206-203254_loop_v1 --candidate 20261206-215345_loop_v2`;
- 429 / `provider_rate_limited` → лимит бесплатного tier: увеличить `LLM_MIN_INTERVAL_S`, не запускать полный eval без необходимости (прогон помечается `provider_error` и не считается провалом агента);
- 404 модели → неверный `LLM_MODEL` (нужен точный ID из AI Studio): `scripts/check_model.py`;
- 503 от сервиса → ошибка/таймаут провайдера (`error_code` в логе: `provider_timeout`, `provider_rate_limited`, `provider_error`);
- 404 `session_not_found` → сессии в памяти процесса теряются при перезапуске: начать новый диалог;
- `Read-only file system` в контейнере → так задумано, писать можно в `/tmp` и `/data`;
- вход в Airflow → пароль в `docker compose --profile airflow exec airflow cat /opt/airflow/simple_auth_manager_passwords.json.generated`;
- сводка по логам: `scripts/log_summary.py`; откат: `scripts/rollback.sh`.
