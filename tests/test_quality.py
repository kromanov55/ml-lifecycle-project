import json
from pathlib import Path

from pipeline.quality import check_gate

POLICY = json.loads((Path(__file__).parents[1] / "eval/policy.json").read_text())


def test_boundary_passes():
    report = {"metrics": {"accuracy": .75, "invalid_rejection": 1.0}}
    assert check_gate(report, POLICY)["passed"]


def test_bad_accuracy_blocked():
    report = {"metrics": {"accuracy": .625, "invalid_rejection": 1.0}}
    assert not check_gate(report, POLICY)["passed"]


def test_invalid_input_regression_blocked():
    report = {"metrics": {"accuracy": 1.0, "invalid_rejection": .75}}
    assert not check_gate(report, POLICY)["passed"]
