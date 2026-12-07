"""The policy verdict is computed in code, so it is tested: the thresholds must produce each level."""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import log_summary as ls  # noqa: E402

POLICY = yaml.safe_load((ROOT / "pipeline" / "rollback_policy.yaml").read_text(encoding="utf-8"))


def rec(status=200, code=None, agent="ok", latency=100, endpoint="/ask"):
    return {"endpoint": endpoint, "http_status": status, "error_code": code, "agent_status": agent, "latency_ms": latency,
            "tokens": {"total": 10}, "model_calls": 1, "retries": 0, "model_id": "m"}


def verdict_of(records):
    return ls.verdict(ls.evaluate(records, POLICY))


def test_percentile_nearest_rank():
    assert ls.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.95) == 10 and ls.percentile([5], 0.5) == 5


def test_healthy_window_is_ok():
    assert verdict_of([rec() for _ in range(30)]) == "в норме"


def test_too_few_requests_is_not_judged():
    assert verdict_of([rec(500, "internal_error") for _ in range(5)]) == "мало данных"


def test_server_errors_trigger_rollback():
    assert verdict_of([rec() for _ in range(28)] + [rec(500, "internal_error")] * 2) == "откат"  # 2/30 = 6.7% >= 5%


def test_provider_errors_never_roll_back():
    # 50% provider failures: investigate (a provider problem), but not a rollback of the agent version
    res = [rec() for _ in range(15)] + [rec(503, "provider_timeout") for _ in range(15)]
    assert verdict_of(res) == "разобраться"


def test_max_steps_rate_levels():
    base = [rec() for _ in range(29)]
    assert verdict_of(base + [rec(agent="max_steps")]) == "разобраться"            # 1/30 = 3.3% >= 2%
    assert verdict_of([rec() for _ in range(26)] + [rec(agent="max_steps")] * 4) == "откат"  # 13% >= 10%
