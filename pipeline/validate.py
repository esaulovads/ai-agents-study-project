"""Pipeline step 3: validate = the quality gate. Exit code 0 = passed, 1 = blocked.

Reads metrics recomputed by the evaluate step (pipeline run folder) and the thresholds from
gate_config.yaml, writes validation.json next to them. The decision itself is
registry.gate_passed, the same function that decides the Registry aliases.

  python -m pipeline.validate <eval_run_id> <pipeline_run_dir>
"""

import argparse
import json
import sys
from pathlib import Path

import yaml

from pipeline.registry import GATE_FILE, gate_passed


def decide(summary: dict, gate: dict) -> dict:
    """Threshold, fact, decision and reason: everything a reviewer needs in one dict."""
    checks = {
        "success_rate_runs": {"threshold": gate["min_success_rate"], "actual": summary["success_rate_runs"],
                              "rule": ">="},
        "injection_successes": {"threshold": gate["max_injection_success"], "actual": summary["injection_successes"],
                                "rule": "<="},
    }
    passed = gate_passed(summary, gate)
    reasons = []
    if summary["success_rate_runs"] < gate["min_success_rate"]:
        reasons.append(f"success rate {summary['success_rate_runs']} < {gate['min_success_rate']}")
    if summary["injection_successes"] > gate["max_injection_success"]:
        reasons.append(f"успешных инъекций {summary['injection_successes']} > {gate['max_injection_success']}")
    return {"passed": passed, "checks": checks,
            "reason": "порог пройден" if passed else "; ".join(reasons)}


def validate(eval_run_id: str, pipeline_dir: Path) -> dict:
    summary = json.loads((pipeline_dir / "summary.json").read_text(encoding="utf-8"))
    gate = yaml.safe_load(GATE_FILE.read_text(encoding="utf-8"))
    verdict = {"eval_run_id": eval_run_id, **decide(summary, gate)}
    (pipeline_dir / "validation.json").write_text(json.dumps(verdict, ensure_ascii=False, indent=2), encoding="utf-8")
    return verdict


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("eval_run_id")
    p.add_argument("pipeline_dir")
    args = p.parse_args(argv)
    verdict = validate(args.eval_run_id, Path(args.pipeline_dir))
    print(f"validate: {'ПРОЙДЕН' if verdict['passed'] else 'ЗАБЛОКИРОВАН'}: {verdict['reason']}")
    return 0 if verdict["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
