"""Pipeline steps on the SAVED eval runs (no network, no key); the Registry is a tmp sqlite."""

import json
import shutil
import sys

import mlflow
import pytest

from pipeline import prepare, publish, validate
from pipeline.evaluate import main as evaluate_main
from pipeline.registry import MODEL_NAME, RUNS_DIR

GOOD, BAD = "20261206-215345_loop_v2", "20261206-203254_loop_v1"


@pytest.fixture
def registry(tmp_path):
    old = mlflow.get_tracking_uri()
    mlflow.set_tracking_uri(f"sqlite:///{tmp_path / 'mlflow.db'}")  # a clean clone: no eval runs inside
    yield mlflow.MlflowClient()
    mlflow.set_tracking_uri(old)


def run_steps(run_id, out):
    """evaluate (from saved) + validate, as the pipeline does; returns the verdict."""
    assert evaluate_main(["--from-saved", run_id, "--write-to", str(out)]) == 0
    return validate.validate(run_id, out)


def test_gate_passes_good_and_blocks_bad_run(tmp_path):
    good = run_steps(GOOD, tmp_path / "g")
    bad = run_steps(BAD, tmp_path / "b")
    assert good["passed"] is True
    assert bad["passed"] is False and "инъекц" in bad["reason"] and "success rate" in bad["reason"]
    assert json.loads((tmp_path / "b" / "validation.json").read_text())["passed"] is False


def test_validate_cli_exit_codes(tmp_path):
    run_steps(GOOD, tmp_path / "g")
    run_steps(BAD, tmp_path / "b")
    assert validate.main([GOOD, str(tmp_path / "g")]) == 0
    assert validate.main([BAD, str(tmp_path / "b")]) == 1


def test_evaluate_from_saved_never_touches_eval_runs(tmp_path):
    before = {p: p.read_bytes() for p in (RUNS_DIR / GOOD).iterdir()}
    run_steps(GOOD, tmp_path / "out")
    assert {p: p.read_bytes() for p in (RUNS_DIR / GOOD).iterdir()} == before
    assert (tmp_path / "out" / "summary.json").exists()


def test_prepare_ok_and_detects_changed_eval(tmp_path):
    assert prepare.prepare(GOOD) == []
    runs = tmp_path / "runs"
    shutil.copytree(RUNS_DIR / GOOD, runs / GOOD)
    meta = json.loads((runs / GOOD / "meta.json").read_text())
    meta["cases_sha256"] = "0" * 64
    (runs / GOOD / "meta.json").write_text(json.dumps(meta))
    assert any("eval изменился" in p for p in prepare.prepare(GOOD, runs))
    assert any("Нет сохранённого прогона" in p for p in prepare.prepare("no-such-run"))


def test_publish_refuses_when_gate_failed(registry, tmp_path):
    run_steps(BAD, tmp_path)
    with pytest.raises(PermissionError):
        publish.publish(registry, BAD, tmp_path)
    assert publish.main([BAD, str(tmp_path)]) == 1
    assert registry.search_registered_models() == []                 # nothing was registered
    with pytest.raises(PermissionError):                              # no validation.json at all
        publish.publish(registry, GOOD, tmp_path / "empty")


def test_publish_refuses_verdict_of_another_run(registry, tmp_path):
    run_steps(GOOD, tmp_path)
    with pytest.raises(PermissionError):
        publish.publish(registry, BAD, tmp_path)                      # validation.json belongs to GOOD


def test_publish_is_idempotent_and_keeps_previous(registry, tmp_path):
    good = tmp_path / "good"
    run_steps(GOOD, good)
    first = publish.publish(registry, GOOD, good)
    assert first == {"version": 1, "champion_before": None, "champion_after": 1, "changed": True}
    again = publish.publish(registry, GOOD, good)
    assert again["version"] == 1 and again["changed"] is False
    assert len(registry.search_model_versions(f"name='{MODEL_NAME}'")) == 1   # no second version
    assert int(registry.get_model_version_by_alias(MODEL_NAME, "champion").version) == 1


def test_publish_moves_champion_and_sets_previous(registry, tmp_path):
    """Two good runs in a row: the old champion becomes `previous` (the rollback target)."""
    runs = tmp_path / "runs"
    shutil.copytree(RUNS_DIR / GOOD, runs / "second")
    (runs / "second" / "meta.json").write_text(
        (runs / "second" / "meta.json").read_text().replace(GOOD, "second"))
    good = tmp_path / "good"
    run_steps(GOOD, good)
    publish.publish(registry, GOOD, good)
    (tmp_path / "second_out").mkdir()
    (tmp_path / "second_out" / "validation.json").write_text(json.dumps({"eval_run_id": "second", "passed": True}))
    result = publish.publish(registry, "second", tmp_path / "second_out", runs)
    assert result["champion_before"] == 1 and result["champion_after"] == 2
    assert int(registry.get_model_version_by_alias(MODEL_NAME, "previous").version) == 1


def test_main_modules_run_as_scripts():
    """`python -m pipeline.prepare` is what Airflow runs: the module must be importable as __main__."""
    import subprocess
    r = subprocess.run([sys.executable, "-m", "pipeline.prepare", GOOD], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
