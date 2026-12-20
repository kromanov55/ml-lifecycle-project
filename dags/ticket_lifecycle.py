import os
import subprocess
from pathlib import Path

import pendulum
from airflow import DAG
from airflow.operators.python import PythonOperator

ROOT = Path(__file__).resolve().parents[1]


def pipeline_step(step, **context):
    conf = context["dag_run"].conf or {}
    name = conf["run_name"]
    variant = conf["variant"]
    python = os.environ.get("PROJECT_PYTHON", str(ROOT / ".venv/bin/python"))
    command = [python, "-m", "pipeline.cli", step, "--run-name", name]
    if step == "prepare":
        command += ["--variant", variant]
    subprocess.run(command, cwd=ROOT, check=True)


with DAG(
    dag_id="ticket_lifecycle", start_date=pendulum.datetime(2025, 1, 1, tz="UTC"),
    schedule=None, catchup=False, max_active_runs=1,
    default_args={"retries": 0},
    tags=["ml-lifecycle"],
) as dag:
    prepare = PythonOperator(task_id="prepare", python_callable=pipeline_step,
                             op_kwargs={"step": "prepare"})
    evaluate = PythonOperator(task_id="evaluate", python_callable=pipeline_step,
                              op_kwargs={"step": "evaluate"})
    validate = PythonOperator(task_id="validate", python_callable=pipeline_step,
                              op_kwargs={"step": "validate"})
    publish = PythonOperator(task_id="publish", python_callable=pipeline_step,
                             op_kwargs={"step": "publish"})
    prepare >> evaluate >> validate >> publish
