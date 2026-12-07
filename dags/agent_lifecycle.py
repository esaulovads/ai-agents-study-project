"""The one Airflow DAG of the project: prepare -> evaluate -> validate -> publish.

Every task is a CLI from pipeline/ with an exit code; Airflow only orders them and shows the result:
  * `validate` exits 1 when the quality gate fails -> the task fails -> `publish` becomes
    `upstream_failed` and never runs (default trigger rule). The gate cannot be bypassed from here.
  * Each DAG run writes into its OWN folder artifacts/pipeline_runs/<run_id>/, so a repeated run
    cannot spoil results of an earlier one; saved eval runs (artifacts/eval_runs/) are read-only.
  * Re-running a successful eval_run_id does not create a new Registry version (publish is idempotent).

Params (Trigger DAG with config):
  eval_run_id  which saved eval run to validate and publish (default: the v2 candidate)
  live         false by default. true = first complete the run with REAL model calls
               (`evaluate --live --run-id`); needs LLM_* in the Airflow container and free-tier quota.
Commands run with the project's own virtualenv (PY), separate from Airflow's pinned packages.
"""

import os

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, Param

PROJECT = os.environ.get("PROJECT_DIR", "/opt/project")
PY = os.environ.get("PROJECT_PYTHON", "/opt/project-venv/bin/python")
# run_id looks like manual__2026-12-07T08:50:00+00:00: make it safe as a folder name
PIPELINE_DIR = "artifacts/pipeline_runs/{{ run_id | replace(':', '-') | replace('+', '_') }}"
RUN = "{{ params.eval_run_id }}"

with DAG(
    dag_id="agent_lifecycle",
    description="prepare -> evaluate -> validate -> publish for a saved eval run",
    schedule=None,
    catchup=False,
    params={
        "eval_run_id": Param("20261206-215345_loop_v2", type="string", pattern=r"^[A-Za-z0-9_-]+$",
                             description="Saved run in artifacts/eval_runs/"),
        "live": Param(False, type="boolean", description="Complete the run with real model calls first"),
    },
    tags=["shop-agent"],
) as dag:
    def step(task_id: str, command: str) -> BashOperator:
        return BashOperator(task_id=task_id, cwd=PROJECT, bash_command=f"{PY} {command}")

    prepare = step("prepare", f"-m pipeline.prepare {RUN}")
    evaluate = BashOperator(
        task_id="evaluate", cwd=PROJECT,
        bash_command=("{% if params.live %}" + f"{PY} -m pipeline.evaluate --live --run-id {RUN} && " + "{% endif %}"
                      + f"{PY} -m pipeline.evaluate --from-saved {RUN} --write-to {PIPELINE_DIR}"))
    validate = step("validate", f"-m pipeline.validate {RUN} {PIPELINE_DIR}")
    publish = step("publish", f"-m pipeline.publish {RUN} {PIPELINE_DIR}")

    prepare >> evaluate >> validate >> publish
