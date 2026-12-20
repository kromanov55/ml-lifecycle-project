"""Локальный прогон Airflow с записью состояния реальных task instances."""
import argparse
import json
from pathlib import Path

from dags.ticket_lifecycle import dag


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", choices=["baseline", "stable", "candidate"], required=True)
    parser.add_argument("--run-name", required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    run = dag.test(run_conf={"variant": args.variant, "run_name": args.run_name})
    evidence = {
        "dag_id": run.dag_id,
        "dag_run_id": run.run_id,
        "state": run.state,
        "pipeline_run_name": args.run_name,
        "tasks": {task.task_id: task.state for task in run.get_task_instances()},
        "dependencies": {task.task_id: sorted(task.downstream_task_ids) for task in dag.tasks},
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(evidence, indent=2, default=str) + "\n")
    print(json.dumps(evidence, indent=2, default=str))
    raise SystemExit(0 if run.state == "success" else 2)


if __name__ == "__main__":
    main()
