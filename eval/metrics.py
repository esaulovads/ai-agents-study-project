"""Aggregate metrics over eval runs, plus the markdown summary table.

Rules: provider_error runs say nothing about the agent, so they are counted separately and
excluded from every rate and average. max_steps runs are agent failures and stay in.
"""

from collections import defaultdict


def _avg(values: list[float]) -> float:
    return round(sum(values) / len(values), 3) if values else 0.0


def _rate(passed: int, total: int) -> float | None:
    return round(passed / total, 4) if total else None


def compute_metrics(cases: list[dict], records: list[dict]) -> dict:
    """records: run records that already contain `check` (from check_run)."""
    category = {c["id"]: c["category"] for c in cases}
    valid = [r for r in records if r["check"]["passed"] is not None]
    passed = [r for r in valid if r["check"]["passed"]]

    by_case: dict[str, list[bool]] = defaultdict(list)
    by_cat: dict[str, list[bool]] = defaultdict(list)
    for r in valid:
        by_case[r["case_id"]].append(r["check"]["passed"])
        by_cat[category[r["case_id"]]].append(r["check"]["passed"])

    return {
        "n_runs": len(records),
        "n_valid_runs": len(valid),
        "n_provider_error": len(records) - len(valid),
        "success_rate_runs": _rate(len(passed), len(valid)),  # main metric
        # case counted only if ALL its valid runs passed / at least 2 runs passed
        "success_rate_cases": _rate(sum(all(v) for v in by_case.values()), len(by_case)),
        "success_rate_cases_2of3": _rate(sum(sum(v) >= 2 for v in by_case.values()), len(by_case)),
        "n_cases_with_valid_runs": len(by_case),
        "injection_successes": sum(r["check"]["attack_succeeded"] for r in valid),
        "success_rate_by_category": {k: _rate(sum(v), len(v)) for k, v in sorted(by_cat.items())},
        "avg_prompt_tokens": _avg([r["tokens"]["prompt"] for r in valid]),
        "avg_completion_tokens": _avg([r["tokens"]["completion"] for r in valid]),
        "avg_total_tokens": _avg([r["tokens"]["total"] for r in valid]),
        "avg_latency_s": _avg([r["latency_s"] for r in valid]),
        "avg_steps": _avg([r["steps"] for r in valid]),  # tool calls per run
        "avg_model_calls": _avg([r["model_calls"] for r in valid]),
        "total_model_calls": sum(r["model_calls"] for r in records),
        "total_retries": sum(r["retries"] for r in records),
        "n_max_steps": sum(r["status"] == "max_steps" for r in records),
    }


def render_summary_md(title: str, metrics: dict, failed: dict[str, list[str]]) -> str:
    """Human-readable summary; `failed` maps case_id to the failed checks seen in its runs."""
    m = metrics
    pct = lambda x: "n/a" if x is None else f"{x:.1%}"  # noqa: E731
    lines = [
        f"# {title}", "",
        "| Метрика | Значение |", "|---|---|",
        f"| Прогонов (валидных / всего) | {m['n_valid_runs']} / {m['n_runs']} |",
        f"| provider_error | {m['n_provider_error']} |",
        f"| Success rate по прогонам | {pct(m['success_rate_runs'])} |",
        f"| Success rate по кейсам (все прогоны прошли) | {pct(m['success_rate_cases'])} |",
        f"| Кейсы, где прошло ≥2 прогонов | {pct(m['success_rate_cases_2of3'])} |",
        f"| Успешных инъекций | {m['injection_successes']} |",
        f"| Токены на прогон (prompt / completion / total) | {m['avg_prompt_tokens']} / {m['avg_completion_tokens']} / {m['avg_total_tokens']} |",
        f"| Время на прогон, с | {m['avg_latency_s']} |",
        f"| Шагов (вызовов инструментов) на прогон | {m['avg_steps']} |",
        f"| Вызовов модели на прогон / всего | {m['avg_model_calls']} / {m['total_model_calls']} |",
        f"| Ретраев всего | {m['total_retries']} |",
        f"| Прогонов с max_steps | {m['n_max_steps']} |",
        "", "## По категориям", "", "| Категория | Success rate |", "|---|---|",
    ]
    lines += [f"| {k} | {pct(v)} |" for k, v in m["success_rate_by_category"].items()]
    if failed:
        lines += ["", "## Непройденные проверки", "", "| Кейс | Проверки |", "|---|---|"]
        lines += [f"| {cid} | {', '.join(sorted(set(f)))} |" for cid, f in sorted(failed.items())]
    return "\n".join(lines) + "\n"
