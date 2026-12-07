"""Move a Model Registry alias: the only way rollback.sh changes which version the service runs.

    python scripts/registry_alias.py champion previous   # champion -> the version that `previous` points to
    python scripts/registry_alias.py champion 2          # champion -> version 2 (roll forward)

Prints the alias state before and after. It uses pipeline.registry.set_aliases, so the Registry is changed
through the MLflow API, never by editing mlflow.db by hand.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mlflow  # noqa: E402

from app.config import get_settings  # noqa: E402
from pipeline.registry import MODEL_NAME, set_aliases  # noqa: E402


def state(client) -> dict[str, int | None]:
    out = {}
    for alias in ("champion", "previous"):
        try:
            out[alias] = int(client.get_model_version_by_alias(MODEL_NAME, alias).version)
        except Exception:
            out[alias] = None
    return out


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    alias, target = sys.argv[1], sys.argv[2]
    uri = get_settings().mlflow_tracking_uri
    client = mlflow.MlflowClient(tracking_uri=uri, registry_uri=uri)
    before = state(client)
    version = before.get(target) if target in before else int(target)
    if version is None:
        print(f"alias {target!r} is not set", file=sys.stderr)
        return 1
    set_aliases(client, {alias: version})
    print(f"before: {before}\nafter:  {state(client)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
