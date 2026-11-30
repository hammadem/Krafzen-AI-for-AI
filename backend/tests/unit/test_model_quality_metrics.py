"""Regression tests for class-selective geometry promotion gates."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from model_quality_metrics import selective_class_metrics, selective_class_gate


def test_majority_only_predictions_cannot_pass():
    truth = ["WALL"] * 90 + ["DOOR"] * 10
    predicted = ["WALL"] * 100
    accepted = [True] * 90 + [False] * 10
    result = selective_class_metrics(truth, predicted, accepted, ["WALL", "DOOR"])
    assert result["WALL"]["accepted_accuracy"] == 1
    assert result["DOOR"]["coverage"] == 0
    assert not selective_class_gate(result)


def test_per_class_accuracy_rejects_wrong_minority_predictions():
    result = selective_class_metrics(
        ["WALL"] * 100 + ["DOOR"] * 2,
        ["WALL"] * 101 + ["DOOR"],
        [True] * 102, ["WALL", "DOOR"],
    )
    assert result["DOOR"]["accepted_accuracy"] == 0.5
    assert not selective_class_gate(result)


def test_exact_boundary_is_eligible():
    truth = ["WALL"] * 100 + ["DOOR"] * 100
    predicted = ["DOOR"] + ["WALL"] * 99 + ["WALL"] + ["DOOR"] * 99
    selected = ([True] * 50 + [False] * 50) * 2
    result = selective_class_metrics(truth, predicted, selected, ["WALL", "DOOR"])
    assert selective_class_gate(result)


def test_absent_class_and_empty_metrics_fail():
    assert not selective_class_gate({})
    assert not selective_class_gate(selective_class_metrics(
        ["WALL"], ["WALL"], [True], ["WALL", "DOOR"]
    ))


@pytest.mark.parametrize("truth,pred,accepted,classes", [
    (["WALL"], [], [True], ["WALL"]),
    (["WALL"], ["OTHER"], [True], ["WALL"]),
    ([], [], [], []),
    ([], [], [], ["WALL", "WALL"]),
])
def test_invalid_inputs_raise(truth, pred, accepted, classes):
    with pytest.raises(ValueError):
        selective_class_metrics(truth, pred, accepted, classes)
