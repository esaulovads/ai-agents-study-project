"""Which agent version does the service run?

Source of truth is the Model Registry: the version behind the `champion` alias carries the tag
`agent_version`. The service reads it ONCE at start and runs that code from this repository
(no pyfunc loading). If the Registry is unreachable, it falls back to AGENT_VERSION from the
environment. Rollback = move the alias in the Registry + restart.
"""

import dataclasses
from dataclasses import dataclass
from pathlib import Path

import mlflow

from app.config import Settings
from pipeline.registry import MODEL_NAME


@dataclass(frozen=True)
class Resolved:
    agent_version: str
    source: str                      # "registry" | "env"
    registry_version: int | None = None
    alias: str | None = None
    eval_run_id: str | None = None


def resolve(settings: Settings, alias: str = "champion") -> Resolved:
    env = Resolved(agent_version=settings.agent_version, source="env")
    uri = settings.mlflow_tracking_uri
    if uri.startswith("sqlite:///") and not Path(uri.removeprefix("sqlite:///")).exists():
        return env  # do not let MLflow create an empty database as a side effect
    try:
        mv = mlflow.MlflowClient(tracking_uri=uri, registry_uri=uri).get_model_version_by_alias(MODEL_NAME, alias)
        return Resolved(agent_version=mv.tags["agent_version"], source="registry", registry_version=int(mv.version),
                        alias=alias, eval_run_id=mv.tags.get("eval_run_id"))
    except Exception:  # any registry problem (no model, no alias, bad file, read-only DB) means "use env"
        return env


def with_agent_version(settings: Settings, resolved: Resolved) -> Settings:
    return dataclasses.replace(settings, agent_version=resolved.agent_version)
