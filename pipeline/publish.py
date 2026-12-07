"""Pipeline step 4: publish = register the version and move the aliases in the Model Registry.

Safe by construction:
  * it re-reads validation.json itself and refuses to publish if the gate did not pass
    (protects against running this step by hand after a blocked validate);
  * idempotent: the version of an eval run is registered once (find_version), and when
    `champion` already points to it nothing changes, so `previous` is not overwritten by a repeat.

  python -m pipeline.publish <eval_run_id> <pipeline_run_dir>
"""

import argparse
import json
import sys
from pathlib import Path

import mlflow
from mlflow.exceptions import MlflowException

from app.config import get_settings
from pipeline.registry import MODEL_NAME, RUNS_DIR, register_version, set_aliases


def current_champion(client: mlflow.MlflowClient) -> int | None:
    try:
        return int(client.get_model_version_by_alias(MODEL_NAME, "champion").version)
    except MlflowException:  # no model or no alias yet
        return None


def publish(client: mlflow.MlflowClient, eval_run_id: str, pipeline_dir: Path, runs_dir: Path = RUNS_DIR) -> dict:
    """Returns {"version", "aliases_before", "aliases_after", "changed"}; raises PermissionError if the gate failed."""
    verdict_path = pipeline_dir / "validation.json"
    verdict = json.loads(verdict_path.read_text(encoding="utf-8")) if verdict_path.exists() else {}
    if verdict.get("eval_run_id") != eval_run_id or verdict.get("passed") is not True:
        raise PermissionError("publish отклонён: quality gate не пройден или validate не запускался")

    before = current_champion(client)
    version = register_version(client, eval_run_id, runs_dir)
    if before == version:  # a repeat: aliases already point to this version
        return {"version": version, "champion_before": before, "champion_after": version, "changed": False}
    aliases = {"champion": version}
    if before is not None:
        aliases["previous"] = before  # the old champion is the rollback target
    set_aliases(client, aliases)
    return {"version": version, "champion_before": before, "champion_after": version, "changed": True}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("eval_run_id")
    p.add_argument("pipeline_dir")
    args = p.parse_args(argv)
    mlflow.set_tracking_uri(get_settings().mlflow_tracking_uri)
    try:
        result = publish(mlflow.MlflowClient(), args.eval_run_id, Path(args.pipeline_dir))
    except PermissionError as e:
        print(f"publish: {e}", file=sys.stderr)
        return 1
    print(f"publish: {json.dumps(result)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
