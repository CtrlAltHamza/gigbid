"""Calibrate a Gemini claim-acceptance threshold from reviewed, saved judgments."""

import datetime
import json
import os
from typing import Any

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RESULTS_DIR = os.path.join(BASE_DIR, "evals", "results")
INPUT_PATH = os.path.join(
    BASE_DIR,
    "evals",
    "private",
    "gemini_calibration_observations.jsonl",
)
os.makedirs(RESULTS_DIR, exist_ok=True)

MIN_EXAMPLES = 30
MIN_PER_CLASS = 5
FOLDS = 5
TARGET_PRECISION = 0.95


def compute_cohens_kappa(human_labels: list[int], judge_labels: list[int]) -> float:
    """Compute unweighted Cohen's kappa for equal, non-empty ordinal label sequences."""
    if not human_labels or len(human_labels) != len(judge_labels):
        raise ValueError("Cohen's kappa requires equally sized, non-empty label sequences.")
    categories = sorted(set(human_labels + judge_labels))
    category_indexes = {label: index for index, label in enumerate(categories)}
    matrix = [[0] * len(categories) for _ in categories]
    for human, judge in zip(human_labels, judge_labels):
        matrix[category_indexes[human]][category_indexes[judge]] += 1

    count = len(human_labels)
    observed_agreement = sum(matrix[index][index] for index in range(len(categories))) / count
    expected_agreement = sum(
        sum(matrix[index]) * sum(matrix[row][index] for row in range(len(categories)))
        for index in range(len(categories))
    ) / (count * count)
    if expected_agreement == 1:
        return 1.0 if observed_agreement == 1 else 0.0
    return round((observed_agreement - expected_agreement) / (1 - expected_agreement), 4)


def _read_observations(path: str) -> list[dict[str, Any]]:
    observations = []
    seen_ids = set()
    with open(path, "r", encoding="utf-8") as observations_file:
        for line_number, line in enumerate(observations_file, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON on line {line_number} of {path}.") from exc
            if not isinstance(row, dict):
                raise ValueError(f"Line {line_number} must contain a JSON object.")
            required = {"example_id", "model_status", "confidence", "gold_supported"}
            missing = required - row.keys()
            if missing:
                raise ValueError(f"Line {line_number} is missing fields: {sorted(missing)}.")
            if (
                not isinstance(row["example_id"], str)
                or not row["example_id"].strip()
            ):
                raise ValueError(f"Line {line_number} has an invalid example_id.")
            if row["example_id"] in seen_ids:
                raise ValueError(f"Duplicate example_id on line {line_number}.")
            seen_ids.add(row["example_id"])
            if (
                not isinstance(row["model_status"], str)
                or row["model_status"] not in {"supported", "partly_supported", "unsupported"}
            ):
                raise ValueError(f"Line {line_number} has an invalid model_status.")
            confidence = row["confidence"]
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
                raise ValueError(f"Line {line_number} confidence must be a number from 0 to 1.")
            if not 0 <= confidence <= 1:
                raise ValueError(f"Line {line_number} confidence must be a number from 0 to 1.")
            if not isinstance(row["gold_supported"], bool):
                raise ValueError(f"Line {line_number} gold_supported must be true or false.")
            observations.append(row)
    return observations


def _report_input_path(path: str) -> str:
    try:
        return os.path.relpath(path, BASE_DIR)
    except ValueError:
        return os.path.abspath(path)


def _predict(row: dict[str, Any], threshold: float) -> bool:
    return row["model_status"] == "supported" and row["confidence"] >= threshold


def _metrics(
    rows: list[dict[str, Any]],
    threshold: float,
) -> dict[str, float | int | None]:
    true_positive = sum(row["gold_supported"] and _predict(row, threshold) for row in rows)
    false_positive = sum(not row["gold_supported"] and _predict(row, threshold) for row in rows)
    false_negative = sum(row["gold_supported"] and not _predict(row, threshold) for row in rows)
    true_negative = sum(not row["gold_supported"] and not _predict(row, threshold) for row in rows)
    predicted_positive = true_positive + false_positive
    precision = true_positive / predicted_positive if predicted_positive else None
    recall = true_positive / max(1, true_positive + false_negative)
    return {
        "examples": len(rows),
        "precision": round(precision, 4) if precision is not None else None,
        "recall": round(recall, 4),
        "false_accepts": false_positive,
        "false_rejects": false_negative,
        "true_rejects": true_negative,
    }


def _choose_threshold(
    rows: list[dict[str, Any]],
    target_precision: float = TARGET_PRECISION,
) -> float | None:
    if not 0 <= target_precision <= 1:
        raise ValueError("target_precision must be between 0 and 1.")
    thresholds = sorted({float(row["confidence"]) for row in rows} | {1.0})
    qualifying = []
    for threshold in thresholds:
        precision = _metrics(rows, threshold)["precision"]
        if precision is not None and precision >= target_precision:
            qualifying.append(threshold)
    if not qualifying:
        return None
    return max(qualifying, key=lambda threshold: (_metrics(rows, threshold)["recall"], threshold))


def _cross_validate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    positives = [row for row in rows if row["gold_supported"]]
    negatives = [row for row in rows if not row["gold_supported"]]
    folds: list[list[dict[str, Any]]] = [[] for _ in range(FOLDS)]
    for index, row in enumerate(positives):
        folds[index % FOLDS].append(row)
    for index, row in enumerate(negatives):
        folds[index % FOLDS].append(row)

    fold_results = []
    all_predictions = []
    for fold_index, test_rows in enumerate(folds):
        train_rows = [
            row
            for other_index, fold in enumerate(folds)
            if other_index != fold_index
            for row in fold
        ]
        threshold = _choose_threshold(train_rows)
        test_metrics = (
            _metrics(test_rows, threshold)
            if threshold is not None
            else {
                "examples": len(test_rows),
                "precision": None,
                "recall": 0.0,
                "false_accepts": 0,
                "false_rejects": sum(row["gold_supported"] for row in test_rows),
                "true_rejects": sum(not row["gold_supported"] for row in test_rows),
            }
        )
        fold_results.append({
            "fold": fold_index + 1,
            "selected_threshold": round(threshold, 4) if threshold is not None else None,
            **test_metrics,
        })
        all_predictions.extend(
            {
                **row,
                "predicted_supported": (
                    threshold is not None and _predict(row, threshold)
                ),
            }
            for row in test_rows
        )

    true_positive = sum(
        row["gold_supported"] and row["predicted_supported"]
        for row in all_predictions
    )
    false_positive = sum(
        not row["gold_supported"] and row["predicted_supported"]
        for row in all_predictions
    )
    false_negative = sum(
        row["gold_supported"] and not row["predicted_supported"]
        for row in all_predictions
    )
    predicted_positive = true_positive + false_positive
    precision = true_positive / predicted_positive if predicted_positive else None
    recall = true_positive / max(1, true_positive + false_negative)
    return {
        "folds": fold_results,
        "out_of_fold_precision": round(precision, 4),
        "out_of_fold_recall": round(recall, 4),
        "target_precision": TARGET_PRECISION,
    }


def run_judge_calibration(input_path: str = INPUT_PATH) -> dict[str, Any]:
    if not os.path.isfile(input_path):
        report = {
            "status": "not_measured",
            "reason": (
                "No manually reviewed in-app Gemini judgments are available. The runner makes "
                "no model calls; add observations captured from normal app verification runs."
            ),
            "input_path": _report_input_path(input_path),
            "required_fields": [
                "example_id",
                "model_status",
                "confidence",
                "gold_supported",
            ],
            "model_calls": 0,
        }
    else:
        rows = _read_observations(input_path)
        positive_count = sum(row["gold_supported"] for row in rows)
        negative_count = len(rows) - positive_count
        if len(rows) < MIN_EXAMPLES or min(positive_count, negative_count) < MIN_PER_CLASS:
            report = {
                "status": "not_measured",
                "reason": (
                    f"Need at least {MIN_EXAMPLES} reviewed observations and at least "
                    f"{MIN_PER_CLASS} examples of each class; found {len(rows)} total, "
                    f"{positive_count} supported, {negative_count} unsupported."
                ),
                "input_path": _report_input_path(input_path),
                "model_calls": 0,
            }
        else:
            threshold = _choose_threshold(rows)
            if threshold is None:
                report = {
                    "status": "not_measured",
                    "reason": (
                        "No acceptance threshold met the target precision while accepting "
                        "at least one claim; collect more reviewed examples."
                    ),
                    "input_path": _report_input_path(input_path),
                    "sample_size": len(rows),
                    "class_counts": {
                        "supported": positive_count,
                        "unsupported": negative_count,
                    },
                    "model_calls": 0,
                }
            else:
                report = {
                    "status": "calibrated_threshold",
                    "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    "method": (
                        "Five-fold cross-validated threshold selection at a target precision of "
                        f"{TARGET_PRECISION:.0%}; confidence is model-reported, not a calibrated probability."
                    ),
                    "input_path": _report_input_path(input_path),
                    "sample_size": len(rows),
                    "class_counts": {
                        "supported": positive_count,
                        "unsupported": negative_count,
                    },
                    "acceptance_threshold": round(threshold, 4),
                    "threshold_selection_metrics": _metrics(rows, threshold),
                    "cross_validation": _cross_validate(rows),
                    "model_calls": 0,
                    "independent_human_labels": True,
                }

    output_path = os.path.join(RESULTS_DIR, "judge_calibration.json")
    with open(output_path, "w", encoding="utf-8") as result_file:
        json.dump(report, result_file, indent=2)
    print(f"Judge calibration status={report['status']}: {output_path}")
    return report


if __name__ == "__main__":
    run_judge_calibration()
