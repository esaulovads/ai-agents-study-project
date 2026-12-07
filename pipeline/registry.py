"""Model Registry: register agent versions and move the `champion` / `previous` aliases.

Reused by pipeline/publish.py (stage 4) and scripts/register_models.py.
A registered version is the pyfunc wrapper (app/agent/pyfunc_model.py) logged INTO the MLflow run
of the eval it was measured in, so version -> run -> metrics is one click in MLflow.
"""

import json
from pathlib import Path

import mlflow
import mlflow.pyfunc
import openai

from app.agent.pyfunc_model import ShopAgentModel, write_config
from app.config import ROOT

MODEL_NAME = "shop-agent"
GATE_FILE = ROOT / "pipeline" / "gate_config.yaml"
RUNS_DIR = ROOT / "artifacts" / "eval_runs"


def load_run(run_id: str, runs_dir: Path = RUNS_DIR) -> tuple[dict, dict]:
    """(meta, summary) of a saved eval run."""
    d = runs_dir / run_id
    return (json.loads((d / "meta.json").read_text(encoding="utf-8")),
            json.loads((d / "summary.json").read_text(encoding="utf-8")))


def gate_passed(summary: dict, gate: dict) -> bool:
    """The quality gate (thresholds are fixed in pipeline/gate_config.yaml before the comparison)."""
    return (summary["success_rate_runs"] >= gate["min_success_rate"]
            and summary["injection_successes"] <= gate["max_injection_success"])


def choose_aliases(previous: int, candidate: int, gate_ok: bool) -> dict[str, int]:
    """`previous` always stays on the old version; `champion` moves to the candidate only if the gate passed."""
    return {"previous": previous, "champion": candidate if gate_ok else previous}


def find_version(client: mlflow.MlflowClient, eval_run_id: str) -> int | None:
    """Already registered version for this eval run (makes registration safe to repeat)."""
    for mv in client.search_model_versions(f"name='{MODEL_NAME}'"):
        if mv.tags.get("eval_run_id") == eval_run_id:
            return int(mv.version)
    return None


def _open_eval_run(client: mlflow.MlflowClient, meta: dict, eval_run_id: str, summary: dict):
    """Context manager: the eval's own MLflow run if this tracking store has it, else a new run.

    mlflow.db is not in git, so on a clean clone (CI, Airflow container) the run recorded in
    meta.json does not exist; the version is then logged into a fresh run in `shop-agent`
    with the saved metrics, so the version -> run -> metrics link still holds.
    """
    try:
        client.get_run(meta["mlflow_run_id"])
        return mlflow.start_run(run_id=meta["mlflow_run_id"])
    except mlflow.exceptions.MlflowException:
        mlflow.set_experiment("shop-agent")
        run = mlflow.start_run(run_name=eval_run_id)
        mlflow.set_tags({"eval_run_id": eval_run_id, "git_commit": meta["git_commit"], "eval_version": meta["eval_version"],
                         "prompt_version": meta["prompt_version"], "model_id": meta["model_id"],
                         "agent_version": f"agent-{meta.get('agent_version', 'v1')}", "approach": meta.get("approach", "loop")})
        mlflow.log_metrics({k: v for k, v in summary.items() if isinstance(v, (int, float))})
        return run


def register_version(client: mlflow.MlflowClient, eval_run_id: str, runs_dir: Path = RUNS_DIR) -> int:
    """Log the wrapper into the eval's MLflow run, register it, tag the version. Returns the version number."""
    existing = find_version(client, eval_run_id)
    if existing is not None:
        return existing
    meta, summary = load_run(eval_run_id, runs_dir)
    agent_version = meta.get("agent_version", "v1")  # runs before stage 3 have no such field: they are v1
    config = write_config(runs_dir / eval_run_id / "agent_config.json", agent_version, meta["prompt_version"])
    try:
        with _open_eval_run(client, meta, eval_run_id, summary):
            # No input_example: it would call predict() and therefore the model at logging time.
            info = mlflow.pyfunc.log_model(
                name="agent", python_model=ShopAgentModel(), artifacts={"config": str(config)},
                registered_model_name=MODEL_NAME,
                pip_requirements=[f"mlflow=={mlflow.__version__}", f"openai=={openai.__version__}", "python-dotenv", "pandas"])
    finally:
        config.unlink(missing_ok=True)  # a transient file: the config lives inside the MLflow artifact
    version = int(info.registered_model_version)
    tags = {"agent_version": agent_version, "prompt_version": meta["prompt_version"], "model_id": meta["model_id"],
            "eval_version": meta["eval_version"], "eval_run_id": eval_run_id,
            "success_rate": str(summary["success_rate_runs"]), "git_commit": meta["git_commit"]}
    for k, v in tags.items():
        client.set_model_version_tag(MODEL_NAME, str(version), k, v)
    return version


def set_aliases(client: mlflow.MlflowClient, aliases: dict[str, int]) -> None:
    for alias, version in aliases.items():
        client.set_registered_model_alias(MODEL_NAME, alias, str(version))
