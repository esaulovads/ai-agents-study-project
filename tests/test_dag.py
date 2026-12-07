"""The DAG file: parses without errors, one DAG, four tasks in a chain, no schedule."""

import pytest

pytest.importorskip("airflow", reason="Airflow is not installed here (it runs in its own container, see docker-compose.yml)")

from dags.agent_lifecycle import dag  # noqa: E402


def test_dag_structure():
    assert dag.dag_id == "agent_lifecycle" and dag.schedule is None and dag.catchup is False
    assert [t.task_id for t in dag.topological_sort()] == ["prepare", "evaluate", "validate", "publish"]
    assert dag.get_task("publish").upstream_task_ids == {"validate"}
    assert dag.get_task("publish").trigger_rule == "all_success"  # publish never runs after a failed validate
    assert dag.params["live"] is False or dag.params["live"].value is False
