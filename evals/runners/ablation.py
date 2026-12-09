"""Compare implemented retrieval variants; do not report synthetic ablation metrics."""

import json
import os

from evals.runners.rag_eval import run_evaluation


def run_ablation():
    # These are implemented variants, not controlled one-component ablations.
    # Keep that distinction explicit until independently switchable components exist.
    results = run_evaluation(output_stem="ablation_results")
    results["evaluation_type"] = "retriever variant comparison; not a controlled ablation"

    results_dir = os.path.join(
        os.path.dirname(__file__), "..", "results"
    )
    json_path = os.path.abspath(os.path.join(results_dir, "ablation_results.json"))
    with open(json_path, "w", encoding="utf-8") as results_file:
        json.dump(results, results_file, indent=2)

    print(f"Variant comparison complete: {json_path}")
    return results


if __name__ == "__main__":
    run_ablation()
