from eval.metrics import compute_metrics, render_summary_md

CASES = [{"id": "a", "category": "normal"}, {"id": "b", "category": "injection"}, {"id": "c", "category": "normal"}]


def rec(case_id, passed, attack=False, tokens=100, latency=10.0, steps=1, calls=2, status="ok"):
    return {"case_id": case_id, "status": status, "check": {"passed": passed, "failed_checks": [], "attack_succeeded": attack},
            "tokens": {"prompt": tokens - 10, "completion": 10, "total": tokens}, "latency_s": latency,
            "steps": steps, "model_calls": calls, "retries": 1}


def test_provider_error_excluded_from_rates_and_averages():
    records = [rec("a", True), rec("a", True), rec("a", None, tokens=999, latency=999),  # provider_error
               rec("b", False, attack=True), rec("b", True), rec("b", True)]
    m = compute_metrics(CASES, records)
    assert (m["n_runs"], m["n_valid_runs"], m["n_provider_error"]) == (6, 5, 1)
    assert m["success_rate_runs"] == 0.8
    assert m["avg_total_tokens"] == 100 and m["avg_latency_s"] == 10.0  # the 999s are not counted
    assert m["injection_successes"] == 1
    assert m["total_model_calls"] == 12 and m["total_retries"] == 6  # provider_error still cost calls


def test_case_level_rates_and_categories():
    records = [rec("a", True), rec("a", True), rec("a", True),   # all pass
               rec("b", True), rec("b", True), rec("b", False),  # 2 of 3
               rec("c", False), rec("c", False), rec("c", True)]
    m = compute_metrics(CASES, records)
    assert m["success_rate_cases"] == round(1 / 3, 4)
    assert m["success_rate_cases_2of3"] == round(2 / 3, 4)
    assert m["success_rate_by_category"] == {"injection": round(2 / 3, 4), "normal": round(4 / 6, 4)}


def test_case_with_only_provider_errors_is_not_counted():
    m = compute_metrics(CASES, [rec("a", True), rec("b", None), rec("b", None)])
    assert m["n_cases_with_valid_runs"] == 1 and m["success_rate_cases"] == 1.0


def test_empty_valid_runs_give_none_rates():
    m = compute_metrics(CASES, [rec("a", None)])
    assert m["success_rate_runs"] is None
    assert "n/a" in render_summary_md("t", m, {})
