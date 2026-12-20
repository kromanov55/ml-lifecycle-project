import time
from collections import Counter

from pydantic import ValidationError
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score

from app.schema import LABELS, Ticket


def evaluate(model, cases: list[dict]) -> dict:
    rows = []
    actual, predicted = [], []
    invalid = rejected = 0

    for case in cases:
        row = {k: case[k] for k in ("id", "category", "expected")}
        started = time.perf_counter()
        try:
            ticket = Ticket.model_validate(case["payload"])
        except ValidationError:
            row.update(predicted=None, rejected=True,
                       correct=case["expected"] is None)
        else:
            label = str(model.predict([ticket.text])[0])
            row.update(predicted=label, rejected=False,
                       correct=case["expected"] == label)
        row["latency_ms"] = round((time.perf_counter() - started) * 1000, 3)
        rows.append(row)
        if case["expected"] is None:
            invalid += 1
            rejected += row["rejected"]
        else:
            actual.append(case["expected"])
            predicted.append(row["predicted"] or "rejected")

    all_labels = LABELS + (["rejected"] if "rejected" in predicted else [])
    categories = Counter(row["category"] for row in rows)
    return {
        "metrics": {
            "accuracy": float(accuracy_score(actual, predicted)),
            "f1_macro": float(f1_score(actual, predicted, labels=LABELS,
                                       average="macro", zero_division=0)),
            "invalid_rejection": rejected / invalid if invalid else 0.0,
            "mean_latency_ms": sum(row["latency_ms"] for row in rows) / len(rows),
        },
        "counts": {"valid": len(actual), "invalid": invalid,
                   "by_category": dict(categories)},
        "confusion_matrix": {
            "labels": all_labels,
            "values": confusion_matrix(actual, predicted, labels=all_labels).tolist(),
        },
        "cases": rows,
    }


def check_gate(report: dict, policy: dict) -> dict:
    metrics = report["metrics"]
    passed = (metrics["accuracy"] >= policy["min_accuracy"]
              and metrics["invalid_rejection"] >= policy["min_invalid_rejection"])
    return {"passed": passed, "policy": policy, "metrics": metrics}
