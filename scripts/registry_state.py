"""Print Registry versions and aliases (used to document the Airflow runs): python scripts/registry_state.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mlflow  # noqa: E402

from app.config import get_settings  # noqa: E402
from pipeline.registry import MODEL_NAME  # noqa: E402

uri = get_settings().mlflow_tracking_uri
client = mlflow.MlflowClient(tracking_uri=uri, registry_uri=uri)
versions = client.search_model_versions(f"name='{MODEL_NAME}'")
print(f"versions: {sorted((int(v.version), v.tags.get('eval_run_id')) for v in versions)}")
for alias in ("champion", "previous"):
    try:
        print(f"{alias} -> {client.get_model_version_by_alias(MODEL_NAME, alias).version}")
    except Exception:
        print(f"{alias} -> (not set)")
