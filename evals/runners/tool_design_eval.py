"""Report tool-selection evaluation as unmeasured until model traces are collected."""

import csv
import json
import os

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RESULTS_DIR = os.path.join(BASE_DIR, "evals", "results")
os.makedirs(RESULTS_DIR, exist_ok=True)


def run_and_save():
    report = {
        "status": "not_measured",
        "reason": (
            "There are no captured model tool-selection traces or executed alternative tool "
            "schemas to compare. Previous randomized fixture scores were not empirical and "
            "have been removed."
        ),
    }

    json_path = os.path.join(RESULTS_DIR, "tool_design_results.json")
    with open(json_path, "w", encoding="utf-8") as result_file:
        json.dump(report, result_file, indent=2)

    csv_path = os.path.join(RESULTS_DIR, "tool_design_results.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as result_file:
        writer = csv.writer(result_file)
        writer.writerow(["Status", "Reason"])
        writer.writerow([report["status"], report["reason"]])

    print(f"Tool design evaluation not measured; status written to {json_path}")
    return report


if __name__ == "__main__":
    run_and_save()
