import argparse
import csv
import hashlib
import importlib.metadata
import json
import platform
import shutil
import subprocess
from pathlib import Path

import joblib
import mlflow
import mlflow.sklearn
from mlflow.models import infer_signature

from app.schema import LABELS, Ticket
from pipeline.models import CONFIGS, SEED, build_model
from pipeline.quality import check_gate, evaluate as score
from pipeline.storage import (ROOT, activate, read_json, release_dir, runtime_dir,
                              safe_name, sha256, write_json)

EXPERIMENT = "support-ticket-routing"
REGISTERED_MODEL = "support-ticket-router"
SOURCES = {"train.csv": ROOT / "data/train.csv",
           "cases.jsonl": ROOT / "eval/cases.jsonl",
           "policy.json": ROOT / "eval/policy.json"}


class GateBlocked(Exception):
    pass


def git_info() -> dict:
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    dirty = bool(subprocess.check_output(
        ["git", "status", "--porcelain", "--untracked-files=normal"], cwd=ROOT, text=True).strip())
    return {"git_commit": commit, "git_dirty": dirty}


def source_hash() -> str:
    paths = sorted([*ROOT.glob("app/*.py"), *ROOT.glob("pipeline/*.py"),
                    *ROOT.glob("dags/*.py"), ROOT / "requirements.lock.txt"])
    return hashlib.sha256("".join(
        f"{p.relative_to(ROOT)}:{sha256(p)}\n" for p in paths).encode()).hexdigest()


def run_path(name: str) -> Path:
    return runtime_dir() / "runs" / safe_name(name)


def prepare(name: str, variant: str) -> None:
    path = run_path(name)
    hashes = {key: sha256(value) for key, value in SOURCES.items()}
    snapshot = path / "input"
    existing = path / "prepare.json"
    if existing.exists():
        previous = read_json(existing)
        if (previous["variant"] != variant or previous["input_hashes"] != hashes
                or previous["source_sha256"] != source_hash()
                or previous["config"] != CONFIGS[variant]):
            raise ValueError("run already exists with different inputs; use another run name")
        print(f"prepare: using existing snapshot ({name})")
        return
    snapshot.mkdir(parents=True, exist_ok=True)
    for key, source in SOURCES.items():
        shutil.copyfile(source, snapshot / key)

    packages = ("numpy", "pandas", "scikit-learn", "scipy", "joblib", "mlflow",
                "fastapi", "pydantic", "uvicorn", "threadpoolctl")
    info = {
        **git_info(), "run_name": name, "variant": variant,
        "source_sha256": source_hash(), "python": platform.python_version(),
        "packages": {pkg: importlib.metadata.version(pkg) for pkg in packages},
        "requirements_sha256": sha256(ROOT / "requirements.lock.txt"),
        "input_hashes": hashes, "data_version": "1.0", "eval_version": "1.0",
        "data_source": "synthetic, manually prepared; 88 labeled tickets",
        "model_id": "sklearn:LogisticRegression", "seed": SEED,
        "config": CONFIGS[variant],
        "command": f"python -m pipeline.cli run --variant {variant} --run-name {name}",
    }
    write_json(existing, info)
    print(f"prepare: saved input snapshot ({name})")


def tracking() -> str:
    import os
    root = runtime_dir()
    root.mkdir(parents=True, exist_ok=True)
    uri = os.getenv("MLFLOW_TRACKING_URI", f"sqlite:///{root / 'mlflow.db'}")
    mlflow.set_tracking_uri(uri)
    mlflow.set_registry_uri(uri)
    exp = mlflow.get_experiment_by_name(EXPERIMENT)
    if exp is None:
        artifact_path = root / "mlflow_artifacts"
        artifact_path.mkdir(exist_ok=True)
        return mlflow.create_experiment(EXPERIMENT, artifact_location=artifact_path.as_uri())
    return exp.experiment_id


def prepared(path: Path) -> dict:
    info = read_json(path / "prepare.json")
    if info["source_sha256"] != source_hash():
        raise ValueError("code has changed since prepare")
    for key, expected in info["input_hashes"].items():
        if sha256(path / "input" / key) != expected:
            raise ValueError(f"snapshot checksum mismatch: {key}")
    return info


def evaluated(path: Path) -> dict:
    result = read_json(path / "evaluate.json")
    for filename, key in [("report.json", "report_sha256"), ("model.joblib", "model_sha256")]:
        if sha256(path / filename) != result[key]:
            raise ValueError(f"evaluation artifact checksum mismatch: {filename}")
    return result


def evaluate(name: str) -> None:
    path = run_path(name)
    info = prepared(path)
    if (path / "evaluate.json").exists():
        result = evaluated(path)
        print(f"evaluate: using existing MLflow run {result['mlflow_run_id']}")
        return
    with (path / "input" / "train.csv").open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    cases = [json.loads(line) for line in (path / "input" / "cases.jsonl").read_text(
        encoding="utf-8").splitlines()]
    assert len({row["id"] for row in rows}) == len(rows)
    assert set(row["label"] for row in rows) == set(LABELS)
    assert len({case["id"] for case in cases}) == len(cases)
    train_texts = [Ticket(text=row["text"]).text for row in rows]
    valid_eval = [case["payload"]["text"] for case in cases if case["expected"] is not None]
    assert not set(train_texts) & set(valid_eval), "train/eval overlap"
    model = build_model(info["variant"])
    model.fit(train_texts, [row["label"] for row in rows])
    report = score(model, cases)
    write_json(path / "report.json", report)
    joblib.dump(model, path / "model.joblib", compress=3)

    experiment = tracking()
    with mlflow.start_run(experiment_id=experiment, run_name=name) as run:
        mlflow.log_params({**info["config"], "seed": SEED, "train_size": len(rows),
                           "python": info["python"]})
        mlflow.set_tags({
            "git_commit": info["git_commit"], "git_dirty": str(info["git_dirty"]),
            "eval_version": info["eval_version"], "data_version": info["data_version"],
            "eval_sha256": info["input_hashes"]["cases.jsonl"],
            "train_sha256": info["input_hashes"]["train.csv"],
            "source_sha256": info["source_sha256"],
            "variant": info["variant"], "command": info["command"],
        })
        mlflow.log_metrics(report["metrics"])
        mlflow.log_artifact(str(path / "report.json"), artifact_path="evaluation")
        mlflow.log_artifact(str(path / "prepare.json"), artifact_path="lineage")
        mlflow.log_artifacts(str(path / "input"), artifact_path="input")
        example = train_texts[:2]
        mlflow.sklearn.log_model(
            model, artifact_path="model",
            signature=infer_signature(example, model.predict(example)),
            pip_requirements=[f"scikit-learn=={info['packages']['scikit-learn']}",
                              f"numpy=={info['packages']['numpy']}",
                              f"scipy=={info['packages']['scipy']}"],
        )
        result = {"mlflow_experiment_id": experiment, "mlflow_run_id": run.info.run_id,
                  "report_sha256": sha256(path / "report.json"),
                  "model_sha256": sha256(path / "model.joblib")}
    write_json(path / "evaluate.json", result)
    print(f"evaluate: {report['metrics']} (run {result['mlflow_run_id']})")


def validate(name: str) -> None:
    path = run_path(name)
    prepared(path)
    result = evaluated(path)
    gate = check_gate(read_json(path / "report.json"), read_json(path / "input/policy.json"))
    gate["report_sha256"] = result["report_sha256"]
    gate["model_sha256"] = result["model_sha256"]
    write_json(path / "gate.json", gate)
    tracking()
    with mlflow.start_run(run_id=result["mlflow_run_id"]):
        mlflow.set_tag("quality_gate", "passed" if gate["passed"] else "blocked")
        mlflow.log_artifact(str(path / "gate.json"), artifact_path="evaluation")
    print(f"validate: {'passed' if gate['passed'] else 'BLOCKED'}")
    if not gate["passed"]:
        raise GateBlocked(f"run {name} did not meet release policy")


def publish(name: str) -> None:
    path = run_path(name)
    prep = prepared(path)
    result = evaluated(path)
    gate = read_json(path / "gate.json")
    recomputed = check_gate(read_json(path / "report.json"), read_json(path / "input/policy.json"))
    if (not gate["passed"] or not recomputed["passed"]
            or gate["report_sha256"] != result["report_sha256"]
            or gate["model_sha256"] != result["model_sha256"]):
        raise GateBlocked("publish is forbidden: gate not passed or result changed")
    if (path / "publish.json").exists():
        receipt = read_json(path / "publish.json")
        print(f"publish: already released {receipt['version']}; active pointer unchanged")
        return

    tracking()
    # Повтор после сбоя регистрации не создает вторую версию для того же run.
    client = mlflow.MlflowClient()
    previous = client.search_model_versions(f"name='{REGISTERED_MODEL}'")
    registered = next((v for v in previous if v.run_id == result["mlflow_run_id"]), None)
    if registered is None:
        registered = mlflow.register_model(
            f"runs:/{result['mlflow_run_id']}/model", REGISTERED_MODEL)
    version = f"{prep['variant']}-{result['mlflow_run_id'][:10]}"
    out = release_dir(version)
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path / "model.joblib", out / "model.joblib")
    manifest = {
        "version": version, "variant": prep["variant"], "git_commit": prep["git_commit"],
        "eval_sha256": prep["input_hashes"]["cases.jsonl"],
        "source_sha256": prep["source_sha256"], "features": prep["config"]["features"],
        "mlflow_experiment_id": result["mlflow_experiment_id"],
        "mlflow_run_id": result["mlflow_run_id"],
        "registry_model": REGISTERED_MODEL, "registry_version": int(registered.version),
        "model_sha256": result["model_sha256"], "metrics": gate["metrics"],
    }
    write_json(out / "manifest.json", manifest)
    activate(version)
    write_json(path / "publish.json", manifest)
    print(f"publish: active={version}; Registry version={registered.version}")


def main():
    parser = argparse.ArgumentParser(description="Support router lifecycle")
    commands = parser.add_subparsers(dest="step", required=True)
    for step in ("run", "prepare", "evaluate", "validate", "publish"):
        p = commands.add_parser(step)
        p.add_argument("--run-name", required=True)
        if step in {"run", "prepare"}:
            p.add_argument("--variant", choices=CONFIGS, required=True)
    p = commands.add_parser("activate")
    p.add_argument("--version", required=True)
    args = parser.parse_args()
    try:
        if args.step == "run":
            prepare(args.run_name, args.variant)
            evaluate(args.run_name)
            validate(args.run_name)
            publish(args.run_name)
        elif args.step == "prepare":
            prepare(args.run_name, args.variant)
        elif args.step == "activate":
            activate(args.version)
            print(f"active={args.version}")
        else:
            {"evaluate": evaluate, "validate": validate, "publish": publish}[args.step](args.run_name)
    except GateBlocked as exc:
        print(f"quality gate: {exc}")
        raise SystemExit(2) from exc


if __name__ == "__main__":
    main()
