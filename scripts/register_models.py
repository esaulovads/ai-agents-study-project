"""Register agent v1 (baseline run) and v2 (candidate run) in the MLflow Model Registry.

  python scripts/register_models.py --baseline <run_id> --candidate <run_id>   register + aliases
  python scripts/register_models.py --verify                                   load @champion/@previous, predict (mock)

Aliases: previous -> baseline version; champion -> candidate ONLY if it passed the quality gate
(pipeline/gate_config.yaml), otherwise champion stays on the baseline. Safe to repeat.
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mlflow  # noqa: E402
import pandas as pd  # noqa: E402
import yaml  # noqa: E402

from app.config import get_settings  # noqa: E402
from pipeline.registry import (GATE_FILE, MODEL_NAME, choose_aliases, gate_passed, load_run,  # noqa: E402
                               register_version, set_aliases)


def register(baseline: str, candidate: str) -> int:
    client = mlflow.MlflowClient()
    gate = yaml.safe_load(GATE_FILE.read_text(encoding="utf-8"))
    v_base = register_version(client, baseline)
    v_cand = register_version(client, candidate)
    ok = gate_passed(load_run(candidate)[1], gate)
    aliases = choose_aliases(v_base, v_cand, ok)
    set_aliases(client, aliases)
    print(f"{MODEL_NAME}: baseline {baseline} -> версия {v_base}; кандидат {candidate} -> версия {v_cand}")
    print(f"Gate кандидата ({gate}): {'ПРОЙДЕН' if ok else 'НЕ ПРОЙДЕН'}")
    print(f"Алиасы: {aliases}")
    return 0 if ok else 1


def verify() -> int:
    """Load both aliases from the Registry and call predict without network or key."""
    os.environ["MODEL_ADAPTER"] = "mock"  # the empty mock answers with a controlled provider_error
    frame = pd.DataFrame({"question": ["Какая нагрузка у курса «Машинное обучение»?"]})
    for alias in ("champion", "previous"):
        model = mlflow.pyfunc.load_model(f"models:/{MODEL_NAME}@{alias}")
        print(alias, "->", model.predict(frame))
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--baseline")
    p.add_argument("--candidate")
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    mlflow.set_tracking_uri(get_settings().mlflow_tracking_uri)
    if args.verify:
        return verify()
    if not (args.baseline and args.candidate):
        p.error("нужны --baseline и --candidate (или --verify)")
    return register(args.baseline, args.candidate)


if __name__ == "__main__":
    sys.exit(main())
