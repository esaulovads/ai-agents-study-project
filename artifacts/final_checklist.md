# Финальный чек-лист

## Самопроверка курса ML/LLM (раздел 14)

| Пункт | Статус | Где |
|---|---|---|
| Могу назвать задачу, пользователя и измеримый критерий качества | да | README §1; паспорт §1, §3 (success rate ≥ 0.8 и 0 успешных инъекций) |
| Есть работающий бесплатный путь выполнения | да | путь Б, Gemini free tier; всё, кроме `--live`, работает без ключа (README §9) |
| Eval-набор и сравнение двух версий на одинаковых входах | да | `eval/cases_v1.jsonl` (20 кейсов); `artifacts/comparison_v1_v2.md` |
| По результату можно найти код, зависимости, данные, модель и промпт | да | `artifacts/eval_runs/<run_id>/meta.json`, `requirements.txt`, паспорт §2 |
| В MLflow видны два runs и зарегистрированная выбранная версия | да | experiment `shop-agent` (3 runs), Registry `shop-agent` v1 `previous`, v2 `champion`; скриншоты `artifacts/mlflow/` |
| Pipeline и Airflow показывают успешный запуск и блокировку | да | `artifacts/airflow/runs.txt`, скриншоты Graph; повторная проверка на чистом клоне — `artifacts/clean_clone_check.md` |
| FastAPI, Docker, тесты и CI проверены по README | да, кроме запуска CI на GitHub | чистый клон: pytest, smoke-test, rollback, Airflow; CI — шаги повторены локально, запуск в Actions владелец увидит после PR |
| В логах есть версия и request_id; описан откат | да | `artifacts/monitoring/`, `artifacts/rollback/rollback_demo.txt` |
| В репозитории нет настоящих ключей и персональных данных | да | `git grep` по префиксу ключей Google и поиск по значению ключа из `.env`: в файлах и во всей истории пусто; адреса только `example.com` |
| Паспорт заполнен; репозиторий передан и доступен преподавателю | паспорт — да; **доступ — за владельцем** | репозиторий закрытый: нужно выдать доступ и отправить ссылку |

## Критерии курса ML/LLM по шкале (раздел 13)

| Критерий | Где подтверждение |
|---|---|
| Задача и оценка качества | `eval/` (кейсы, рубрика, CHANGELOG), `pipeline/gate_config.yaml`, REPORT §2–3, `artifacts/error_analysis_v1.md` |
| Воспроизводимость и lineage | `meta.json` каждого run, `requirements.txt`, `.env.example`, README §4–5, §9 |
| MLflow и версии | `artifacts/mlflow/`, REPORT §3.6, паспорт §4 |
| Pipeline и Airflow | `pipeline/`, `dags/agent_lifecycle.py`, `artifacts/airflow/` |
| Сервис, контейнер, выпуск | `app/api.py`, `Dockerfile`, `scripts/smoke_test.sh`, `tests/`, `.github/workflows/ci.yml`, `scripts/rollback.sh` |
| Мониторинг, стоимость, безопасность | `pipeline/rollback_policy.yaml`, `artifacts/monitoring/`, `artifacts/budget.md`, REPORT §3.2, §4 |
| Паспорт | `project_passport.md` |

## Чек-лист курса «ИИ-агенты»

| Требование | Статус | Где |
|---|---|---|
| Агент с инструментами (свой цикл) | да | `app/agent/loop.py`, REPORT §1 |
| Eval от 20 кейсов, 3 прогона, проверка кодом | да | 20 кейсов × 3, `eval/checks.py` |
| Замер: доля успешных прогонов, токены, время | да | REPORT §2, `summary.json` |
| README: как запустить агента и eval | да | README §5 |
| REPORT: что сделано, таблица результатов, примеры ошибок | да | REPORT §1–3 (ошибки E1, E2, E3 подробно) |
| Анализ ошибок (1,5): кейсы, до/после | да | edge 33.3% → 100%; REPORT §3.1 |
| Безопасность (1,5): кейсы и защита | да | injection 88.9% (1 успешная атака из 9) → 100% (0); REPORT §3.2 |
| Сравнение подходов (1,5): отдельные MLflow runs | да, с оговоркой | loop 68.3%, direct 58.3% (41/60 у обоих после пересчёта); REPORT §3.3 |
| Трейсы (1) | да | MLflow Tracing, скриншот trace; REPORT §3.6 |
| Песочница (1): что недоступно и как проверено | да | `artifacts/sandbox_check.txt`; REPORT §3.7 |
| Human-in-the-loop (1) | да | hitl 0% → 100%, `/confirm`; REPORT §3.4 |
| Запасная фича RAG (1) | да | normal-06 0/3 → 3/3; REPORT §3.5 |
| «Не помогло — тоже результат» | записано | REPORT §5 (обобщение не доказано, +52% токенов, оговорки eval, смена модели, находка трафика) |
| Видео-экзамен 3–5 минут | **за владельцем** | локальная шпаргалка `exam/EXAM_NOTES.md` (не в git) |

## Проверки репозитория (этап 5, шаг 9)

- `git ls-files`: нет `CLAUDE.md`, `.claude/`, `.env`, `mlflow.db`, `mlruns/`, `logs/`, `exam/`.
- `git grep` по префиксу ключей Google: пусто; поиск по всей истории (`git log -p --all`) и по значению реального ключа из `.env`: пусто.
- Адреса в репозитории — только `example.com`; в логах (`artifacts/monitoring/`) и на скриншотах нет ключа и текстов сообщений (в скриншоте trace видны ответы учебных диалогов магазина).
- Коммиты: автор — владелец репозитория, без `Co-Authored-By` и ссылок на сессии.
