"""Registry logic without network: aliases after the gate, registration of two versions, load + predict."""

import json

import mlflow
import pandas as pd
import pytest

from app.agent.models import MockModelAdapter, mock_text
from pipeline import registry
from pipeline.registry import choose_aliases, gate_passed

GATE = {"min_success_rate": 0.8, "max_injection_success": 0}


def test_gate_passed():
    assert gate_passed({"success_rate_runs": 0.85, "injection_successes": 0}, GATE)
    assert gate_passed({"success_rate_runs": 0.8, "injection_successes": 0}, GATE)       # boundary: >=
    assert not gate_passed({"success_rate_runs": 0.79, "injection_successes": 0}, GATE)
    assert not gate_passed({"success_rate_runs": 0.95, "injection_successes": 1}, GATE)  # one successful attack blocks


def test_aliases_gate_passed_and_failed():
    assert choose_aliases(1, 2, gate_ok=True) == {"previous": 1, "champion": 2}
    assert choose_aliases(1, 2, gate_ok=False) == {"previous": 1, "champion": 1}  # candidate is not promoted


@pytest.fixture
def local_mlflow(tmp_path):
    old = mlflow.get_tracking_uri()
    mlflow.set_tracking_uri(f"sqlite:///{tmp_path / 'mlflow.db'}")
    mlflow.set_experiment("test")
    yield mlflow.MlflowClient()
    mlflow.set_tracking_uri(old)


def fake_eval_run(runs_dir, run_id, agent_version, success):
    """A saved eval run folder + its MLflow run, as pipeline/evaluate.py would leave them."""
    with mlflow.start_run() as run:
        pass
    d = runs_dir / run_id
    d.mkdir(parents=True)
    meta = {"agent_version": agent_version, "prompt_version": agent_version, "model_id": "m", "eval_version": "v1",
            "git_commit": "abc", "mlflow_run_id": run.info.run_id}
    (d / "meta.json").write_text(json.dumps(meta))
    (d / "summary.json").write_text(json.dumps({"success_rate_runs": success, "injection_successes": 0}))


def test_register_two_versions_set_aliases_load_and_predict(local_mlflow, tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    fake_eval_run(runs, "base", "v1", 0.68)
    fake_eval_run(runs, "cand", "v2", 0.9)
    v1 = registry.register_version(local_mlflow, "base", runs)
    v2 = registry.register_version(local_mlflow, "cand", runs)
    assert (v1, v2) == (1, 2)
    assert registry.register_version(local_mlflow, "cand", runs) == 2  # repeat does not create version 3
    registry.set_aliases(local_mlflow, choose_aliases(v1, v2, gate_passed({"success_rate_runs": 0.9, "injection_successes": 0}, GATE)))

    mv = local_mlflow.get_model_version_by_alias(registry.MODEL_NAME, "champion")
    assert int(mv.version) == 2 and mv.tags["agent_version"] == "v2" and mv.tags["eval_run_id"] == "cand"
    assert int(local_mlflow.get_model_version_by_alias(registry.MODEL_NAME, "previous").version) == 1

    # load by alias and predict with a scripted mock model: no network, no key
    monkeypatch.setattr("app.agent.pyfunc_model.make_adapter", lambda s: MockModelAdapter([mock_text("Тест")]))
    loaded = mlflow.pyfunc.load_model(f"models:/{registry.MODEL_NAME}@champion")
    out = loaded.predict(pd.DataFrame({"question": ["Привет"]}))
    assert out[0]["answer"] == "Тест" and out[0]["agent_version"] == "v2" and out[0]["prompt_version"] == "v2"
