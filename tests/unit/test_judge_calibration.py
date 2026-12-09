import json

from evals.runners import judge_calibration


def _observations():
    rows = []
    for index in range(10):
        rows.append({
            "example_id": f"supported-{index}",
            "model_status": "supported",
            "confidence": 0.9,
            "gold_supported": True,
        })
    for index in range(10):
        rows.append({
            "example_id": f"unsupported-{index}",
            "model_status": "supported",
            "confidence": 0.8,
            "gold_supported": False,
        })
    for index in range(10):
        rows.append({
            "example_id": f"rejected-{index}",
            "model_status": "unsupported",
            "confidence": 0.99,
            "gold_supported": False,
        })
    return rows


def test_calibration_selects_threshold_with_target_precision():
    rows = _observations()

    threshold = judge_calibration._choose_threshold(rows)
    metrics = judge_calibration._metrics(rows, threshold)

    assert threshold == 0.9
    assert metrics["precision"] == 1.0
    assert metrics["recall"] == 1.0


def test_calibration_does_not_select_threshold_that_accepts_nothing():
    rows = [
        {
            "example_id": f"example-{index}",
            "model_status": "supported",
            "confidence": 0.7,
            "gold_supported": index < 15,
        }
        for index in range(30)
    ]

    assert judge_calibration._choose_threshold(rows) is None


def test_calibration_runner_reports_measured_threshold_without_model_calls(
    tmp_path,
    monkeypatch,
):
    observations_file = tmp_path / "observations.jsonl"
    observations_file.write_text(
        "".join(json.dumps(row) + "\n" for row in _observations()),
        encoding="utf-8",
    )
    monkeypatch.setattr(judge_calibration, "RESULTS_DIR", str(tmp_path))

    report = judge_calibration.run_judge_calibration(str(observations_file))

    assert report["status"] == "calibrated_threshold"
    assert report["acceptance_threshold"] == 0.9
    assert report["model_calls"] == 0
    assert report["independent_human_labels"] is True
    assert (tmp_path / "judge_calibration.json").is_file()
