"""Selective classification diagnostics shared by geometry experiments.

An aggregate accepted accuracy can hide a classifier that rejects minority
classes. Require coverage and accuracy conditional on every true class.
No external dependencies; this module does not fit models or select data.
"""
def selective_class_metrics(expected, predicted, accepted, classes):
    expected, predicted, accepted = list(expected), list(predicted), list(accepted)
    classes = tuple(classes)
    if not (len(expected) == len(predicted) == len(accepted)):
        raise ValueError("Mismatched prediction lengths")
    if not classes or len(set(classes)) != len(classes):
        raise ValueError("Invalid class register")
    if not set(expected).union(predicted).issubset(classes):
        raise ValueError("Unknown class")
    result = {}
    for label in classes:
        indices = [i for i, value in enumerate(expected) if value == label]
        selected = [i for i in indices if accepted[i]]
        correct = sum(predicted[i] == label for i in selected)
        result[label] = {
            "support": len(indices), "accepted": len(selected),
            "accepted_correct": correct,
            "coverage": len(selected) / len(indices) if indices else 0.0,
            "accepted_accuracy": correct / len(selected) if selected else 0.0,
        }
    return result


def selective_class_gate(metrics, *, min_coverage=0.5, min_accuracy=0.98):
    """A missing or entirely rejected class must not count as a pass."""
    return bool(metrics) and all(
        row["support"] > 0 and row["accepted"] > 0
        and row["coverage"] >= min_coverage
        and row["accepted_accuracy"] >= min_accuracy
        for row in metrics.values()
    )
