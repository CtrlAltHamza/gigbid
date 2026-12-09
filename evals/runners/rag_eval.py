"""Reproducible offline retrieval evaluation on the labeled development set."""

import csv
import datetime
import json
import math
import os
import time
from typing import Any

from rag.ingest.loaders import load_persona_corpus
from rag.retriever import VARIANT_REGISTRY

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEV_SET_PATH = os.path.join(BASE_DIR, "evals", "datasets", "dev_set.json")
RESULTS_DIR = os.path.join(BASE_DIR, "evals", "results")
os.makedirs(RESULTS_DIR, exist_ok=True)

VARIANTS = [
    ("V0", "v0_naive", "Naive TF-IDF cosine baseline"),
    ("V1", "v1_decomposition", "Requirement decomposition + RRF"),
    ("V2", "v2_hybrid", "BM25 + TF-IDF cosine RRF"),
    ("V3", "v3_lexical_rerank", "Hybrid retrieval + lexical heuristic reranking"),
    ("V4", "v4_outcome_aware", "Hybrid retrieval + outcome-aware ranking"),
    ("V8", "v8_corrective", "Corrective retrieval with query expansion"),
]


def compute_ndcg_at_k(retrieved_ids: list[str], gold_ids: set[str], k: int = 10) -> float:
    """Compute binary-relevance normalized discounted cumulative gain."""
    if not gold_ids:
        return 0.0
    dcg = sum(
        1.0 / math.log2(rank + 2)
        for rank, chunk_id in enumerate(retrieved_ids[:k])
        if chunk_id in gold_ids
    )
    ideal_hits = min(k, len(gold_ids))
    idcg = sum(1.0 / math.log2(rank + 2) for rank in range(ideal_hits))
    return round(dcg / idcg, 4) if idcg else 0.0


def compute_mrr(retrieved_ids: list[str], gold_ids: set[str]) -> float:
    """Compute reciprocal rank of the first exactly matching gold evidence ID."""
    for rank, chunk_id in enumerate(retrieved_ids, start=1):
        if chunk_id in gold_ids:
            return round(1.0 / rank, 4)
    return 0.0


def run_evaluation(
    variant_filter: list[str] | None = None,
    output_stem: str = "rag_variant_comparison",
) -> dict[str, Any]:
    print(f"Loading development dataset from {DEV_SET_PATH}...")
    with open(DEV_SET_PATH, "r", encoding="utf-8") as dataset_file:
        dev_jobs = json.load(dataset_file)

    eval_jobs = [
        job for job in dev_jobs
        if job.get("gold_decision") == "bid" and job.get("gold_evidence_ids")
    ][:60]
    if not eval_jobs:
        raise ValueError("The evaluation dataset contains no labeled bid examples.")

    variants = [
        variant for variant in VARIANTS
        if variant_filter is None or variant[1] in variant_filter
    ]
    if not variants:
        raise ValueError("No matching retrieval variants were selected.")

    persona_corpora = {
        persona: load_persona_corpus(persona)
        for persona in sorted({job["persona_id"] for job in eval_jobs})
    }
    results: dict[str, dict[str, Any]] = {}

    for variant_id, variant_key, description in variants:
        retrieve = VARIANT_REGISTRY[variant_key]
        recalls: list[float] = []
        ndcgs: list[float] = []
        reciprocal_ranks: list[float] = []
        latencies: list[float] = []

        print(f"Evaluating {variant_id}: {description}...")
        for job in eval_jobs:
            chunks = persona_corpora[job["persona_id"]]
            gold_ids = set(job["gold_evidence_ids"])
            query = f"{job['title']}. {job['description']}"

            started_at = time.perf_counter()
            retrieved = retrieve(query=query, chunks=chunks, k=5)
            latencies.append(time.perf_counter() - started_at)
            retrieved_ids = [item["chunk_id"] for item in retrieved]

            hits = sum(chunk_id in gold_ids for chunk_id in retrieved_ids[:5])
            recalls.append(hits / len(gold_ids))
            ndcgs.append(compute_ndcg_at_k(retrieved_ids, gold_ids, k=10))
            reciprocal_ranks.append(compute_mrr(retrieved_ids, gold_ids))

        latencies.sort()
        p95_index = max(0, math.ceil(0.95 * len(latencies)) - 1)
        results[variant_id] = {
            "variant_id": variant_id,
            "variant_key": variant_key,
            "description": description,
            "evidence_recall_at_5": round(sum(recalls) / len(recalls), 4),
            "ndcg_at_10": round(sum(ndcgs) / len(ndcgs), 4),
            "mrr": round(sum(reciprocal_ranks) / len(reciprocal_ranks), 4),
            "p95_latency_s": round(latencies[p95_index], 4),
            "evaluated_jobs": len(eval_jobs),
            "latency_scope": "local retrieval execution only",
        }

    output = {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "dataset": os.path.relpath(DEV_SET_PATH, BASE_DIR),
        "evaluation_type": "offline retrieval benchmark",
        "variants": results,
        "not_measured": [
            "LLM judge score",
            "GigSim reply or hire rate",
            "model token usage and cost",
            "proposal claim verification quality",
        ],
    }
    json_path = os.path.join(RESULTS_DIR, f"{output_stem}.json")
    csv_path = os.path.join(RESULTS_DIR, f"{output_stem}.csv")

    with open(json_path, "w", encoding="utf-8") as output_file:
        json.dump(output, output_file, indent=2)
    with open(csv_path, "w", newline="", encoding="utf-8") as output_file:
        writer = csv.writer(output_file)
        writer.writerow([
            "Variant", "Variant Key", "Description", "Recall@5", "nDCG@10",
            "MRR", "p95 Latency (s)", "Evaluated Jobs", "Latency Scope",
        ])
        for result in results.values():
            writer.writerow([
                result["variant_id"], result["variant_key"], result["description"],
                result["evidence_recall_at_5"], result["ndcg_at_10"], result["mrr"],
                result["p95_latency_s"], result["evaluated_jobs"], result["latency_scope"],
            ])

    print(f"RAG evaluation complete: JSON={json_path}; CSV={csv_path}")
    return output


if __name__ == "__main__":
    run_evaluation()
