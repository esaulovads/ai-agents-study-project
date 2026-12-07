# Проверка с чистого клона

Ветка `stage-5` клонирована из origin во временную папку (`git clone -b stage-5 <origin>`, по SSH: репозиторий закрытый), команды выполнялись по README буквально,
без `.env` с ключом (`cp .env.example .env`, `LLM_API_KEY` пуст) и без `mlflow.db`. Первый клон — commit `6eb91d1`; после исправлений (ниже) проверка повторена на `22cc954` и `6f8f37f`.
Python 3.12.13, Docker Desktop 23.0.5 (2 CPU, 4 ГБ).

| # | Команда (из README) | Исход |
|---|---|---|
| 1 | `python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt` | успех |
| 2 | `MODEL_ADAPTER=mock .venv/bin/python -m pytest -q` | 119 passed, 1 skipped (42 с на чистой машине) |
| 3 | `pipeline.evaluate --from-saved 20261206-215345_loop_v2 --write-to /tmp/eval_v2` | успех, «Метрики совпадают с summary.json прогона» |
| 4 | `pipeline.prepare` + `evaluate --from-saved` + `pipeline.validate` для `20261206-215345_loop_v2` | prepare OK, validate «ПРОЙДЕН» (exit 0) |
| 5 | `scripts/run_pipeline.sh 20261206-203254_loop_v1` | validate «ЗАБЛОКИРОВАН: success rate 0.6833 < 0.8; успешных инъекций 1 > 0», publish не запущен |
| 6 | `scripts/run_pipeline.sh 20261206-215345_loop_v2` | все 4 шага успешны, `publish: {"version": 1, ..., "changed": true}`, Registry создан с нуля |
| 7 | `rm -f mlflow.db; scripts/register_models.py --baseline …_loop_v1 --candidate …_loop_v2` | gate кандидата пройден, алиасы `previous → 1`, `champion → 2` |
| 8 | `touch .env mlflow.db && scripts/smoke_test.sh` (на `22cc954`) | SMOKE TEST PASSED: /health, /version (`source: env`, Registry пуст), /ask, 422, 13 проверок песочницы, `--network none` |
| 9 | `scripts/rollback.sh` на пустом Registry | понятный отказ: «mlflow.db is empty: run scripts/register_models.py first» |
| 10 | `scripts/rollback.sh` после п. 7 | ROLLBACK DEMO PASSED: v2 → v1 (`registry_version 1`) → v2 (`registry_version 2`), три smoke-test |
| 11 | `docker compose --profile airflow up -d --build airflow`, импорт DAG | `agent_lifecycle` в списке, `list-import-errors` пуст |
| 12 | `airflow dags trigger agent_lifecycle … 20261206-215345_loop_v2` | prepare, evaluate, validate, publish — success (после исправления №2) |

Полный Airflow запущен целиком (образ 3.09 ГБ, 2 CPU и 4 ГБ хватило, контейнеры сервиса и Airflow запускались последовательно).

## Расхождения с README и что исправлено

1. **Контейнер сервиса не стартовал после `cp .env.example .env`.** `env_file` в compose передавал `DB_PATH=data/shop.db` и `LOG_FILE=logs/requests.jsonl` и перекрывал `ENV` образа: путь оказывался на read-only корне. Исправлено в `docker-compose.yml`: `DB_PATH` и `LOG_FILE` заданы в `environment` (исправление в `22cc954`), smoke-test после этого пройден.
2. **DAG создавался на паузе, запуск оставался `queued`.** В README не было шага `unpause`. Исправлено: `AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION=False` в compose (у DAG нет расписания, защищать паузой нечего); запуск после этого прошёл.
3. **Номера версий в Registry** зависели от порядка команд (после `run_pipeline.sh` для v2 регистрация даёт v2 = версия 1). README уточнён: `register_models.py` выполнять на пустом Registry, важны алиасы, а не номера.
4. **`rollback.sh` на пустом Registry** отсылал к `run_pipeline.sh`; теперь указывает на `register_models.py`, а README описывает предусловие.
5. **README:** добавлена заметка, что репозиторий закрытый (доступ нужен проверяющему).

Не проверялось: реальные вызовы модели (`--live`, `scripts/run_traffic.sh real`) — у проверяющего ключа не будет; GitHub Actions (CI) не запускался в этой проверке, его шаги повторены локально (pytest, gate на v1 и v2, smoke-test).
