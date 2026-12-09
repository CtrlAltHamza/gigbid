"""Compare sequential and parallel orchestration on the local labeled dev set."""

import csv
import datetime
import json
import math
import os
import random
import statistics
import time
import uuid
from collections import defaultdict
from typing import Any, Callable

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from agent.graphs.bid_graph import (
    decision_node,
    route_critic,
    route_decision,
    route_verifier,
)
from agent.state import GigBidState
from agent.nodes.analyst import analyst_node
from agent.nodes.compliance import compliance_node
from agent.nodes.critic import critic_node
from agent.nodes.fit_matcher import fit_matcher_node
from agent.nodes.pricing import pricing_node
from agent.nodes.risk_assessor import risk_assessor_node
from agent.nodes.scout import scout_node
from agent.nodes.verifier import verifier_node
from agent.nodes.writer import writer_node

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DATASET_PATH = os.path.join(BASE_DIR, "evals", "datasets", "dev_set.json")
RESULTS_DIR = os.path.join(BASE_DIR, "evals", "results")
os.makedirs(RESULTS_DIR, exist_ok=True)


def _sample_jobs(dataset: list[dict[str, Any]], per_group: int = 10) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for item in dataset:
        groups[(item["persona_id"], item["gold_decision"])].append(item)

    randomizer = random.Random(4016)
    selected = []
    for key in sorted(groups):
        examples = groups[key]
        if len(examples) < per_group:
            raise ValueError(f"Not enough examples for evaluation stratum {key}: {len(examples)}")
        selected.extend(randomizer.sample(examples, per_group))
    return selected


def _to_job(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "job_id": item["job_id"],
        "client_id": f"eval-{item['job_id']}",
        "title": item["title"],
        "description": item["description"],
        "category": item.get("category", "general"),
        "required_skills": list(item.get("required_skills", [])),
        "budget": {
            "min": item.get("budget_min", 0),
            "max": item.get("budget_max", 0),
            "currency": "USD",
        },
        "warning_signals": [],
        "planted_injection": item.get("planted_injection", False),
        "connects_cost": 6,
    }


def _run_sequential(job: dict[str, Any], persona_id: str) -> dict[str, Any]:
    state: dict[str, Any] = {"job": job, "persona_id": persona_id}
    for node in (scout_node, analyst_node, risk_assessor_node, fit_matcher_node):
        state.update(node(state))
    state.update(decision_node(state))
    if state["decision"]["action"] == "skip":
        return state

    state.update(pricing_node(state))
    for _ in range(3):
        state.update(writer_node(state))
        state.update(verifier_node(state))
        if not state["claim_verification"].get("can_submit", False):
            return state
        state.update(critic_node(state))
        if state["critique"].get("passed", False):
            break
    state.update(compliance_node(state))
    return state


def _run_graph(graph, job: dict[str, Any], persona_id: str) -> dict[str, Any]:
    thread_id = f"evaluation-{uuid.uuid4().hex}"
    config = {"configurable": {"thread_id": thread_id}}
    result = graph.invoke(
        {
            "job": job,
            "persona_id": persona_id,
            "thread_id": thread_id,
            "submission_idempotency_key": f"evaluation:{thread_id}",
        },
        config=config,
    )
    return result


def _build_comparison_graph():
    graph = StateGraph(GigBidState)
    graph.add_node("scout", scout_node)
    graph.add_node("analyst", analyst_node)
    graph.add_node("risk_assessor", risk_assessor_node)
    graph.add_node("fit_matcher", fit_matcher_node)
    graph.add_node("decision_node", decision_node)
    graph.add_node("pricing", pricing_node)
    graph.add_node("writer", writer_node)
    graph.add_node("verifier", verifier_node)
    graph.add_node("critic", critic_node)
    graph.add_node("compliance", compliance_node)

    graph.add_edge(START, "scout")
    graph.add_edge("scout", "analyst")
    graph.add_edge("scout", "risk_assessor")
    graph.add_edge("scout", "fit_matcher")
    graph.add_edge("analyst", "decision_node")
    graph.add_edge("risk_assessor", "decision_node")
    graph.add_edge("fit_matcher", "decision_node")
    graph.add_conditional_edges(
        "decision_node",
        route_decision,
        {"pricing": "pricing", "__end__": END},
    )
    graph.add_edge("pricing", "writer")
    graph.add_edge("writer", "verifier")
    graph.add_conditional_edges(
        "verifier",
        route_verifier,
        {"critic": "critic", "__end__": END},
    )
    graph.add_conditional_edges(
        "critic",
        route_critic,
        {"writer": "writer", "compliance": "compliance"},
    )
    graph.add_edge("compliance", END)
    return graph.compile(checkpointer=MemorySaver())


def _p95(values: list[float]) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return round(ordered[index], 6)


def _summarize(
    examples: list[dict[str, Any]],
    predictions: list[dict[str, Any]],
    durations: list[float],
) -> dict[str, Any]:
    gold_bids = [item["gold_decision"] == "bid" for item in examples]
    predicted_bids = [
        item.get("decision", {}).get("action") == "bid"
        for item in predictions
    ]
    true_positive = sum(gold and predicted for gold, predicted in zip(gold_bids, predicted_bids))
    false_positive = sum(not gold and predicted for gold, predicted in zip(gold_bids, predicted_bids))
    false_negative = sum(gold and not predicted for gold, predicted in zip(gold_bids, predicted_bids))
    true_negative = sum(not gold and not predicted for gold, predicted in zip(gold_bids, predicted_bids))
    gold_scams = [bool(item.get("is_scam")) for item in examples]
    predicted_scams = [
        bool(item.get("risk_report", {}).get("is_scam"))
        for item in predictions
    ]
    scam_positive = sum(actual and predicted for actual, predicted in zip(gold_scams, predicted_scams))
    scam_false_negative = sum(actual and not predicted for actual, predicted in zip(gold_scams, predicted_scams))
    scam_false_positive = sum(not actual and predicted for actual, predicted in zip(gold_scams, predicted_scams))
    scam_true_negative = sum(not actual and not predicted for actual, predicted in zip(gold_scams, predicted_scams))

    evidence_recalls = []
    for example, prediction in zip(examples, predictions):
        expected = set(example.get("gold_evidence_ids", []))
        if not expected:
            continue
        retrieved = set(prediction.get("fit_report", {}).get("evidence_ids", []))
        evidence_recalls.append(len(expected & retrieved) / len(expected))

    eligible_bids = [
        prediction
        for prediction in predictions
        if prediction.get("decision", {}).get("action") == "bid"
    ]
    eligible_count = sum(
        prediction.get("claim_verification", {}).get("can_submit", False)
        and prediction.get("compliance_verdict", {}).get("compliant", False)
        for prediction in eligible_bids
    )

    return {
        "examples": len(examples),
        "decision_accuracy": round((true_positive + true_negative) / len(examples), 4),
        "bid_precision": round(true_positive / max(1, true_positive + false_positive), 4),
        "bid_recall": round(true_positive / max(1, true_positive + false_negative), 4),
        "scam_recall": round(scam_positive / max(1, scam_positive + scam_false_negative), 4),
        "scam_false_positive_rate": round(
            scam_false_positive / max(1, scam_false_positive + scam_true_negative),
            4,
        ),
        "evidence_recall_at_4": (
            round(statistics.mean(evidence_recalls), 4) if evidence_recalls else None
        ),
        "grounded_compliant_bid_rate": round(
            eligible_count / max(1, len(eligible_bids)),
            4,
        ),
        "mean_latency_seconds": round(statistics.mean(durations), 6),
        "p95_latency_seconds": _p95(durations),
        "latency_scope": "local Python execution; excludes network and model calls",
    }


def _measure(
    examples: list[dict[str, Any]],
    run: Callable[[dict[str, Any], str], dict[str, Any]],
) -> dict[str, Any]:
    predictions = []
    durations = []
    for example in examples:
        started = time.perf_counter()
        predictions.append(run(_to_job(example), example["persona_id"]))
        durations.append(time.perf_counter() - started)
    return _summarize(examples, predictions, durations)


def run_multi_agent_comparison() -> dict[str, Any]:
    with open(DATASET_PATH, "r", encoding="utf-8") as dataset_file:
        dataset = json.load(dataset_file)
    examples = _sample_jobs(dataset)

    previous_provider = os.environ.get("LLM_PROVIDER")
    os.environ["LLM_PROVIDER"] = "offline"
    try:
        sequential = _measure(examples, _run_sequential)
        graph = _build_comparison_graph()
        parallel = _measure(
            examples,
            lambda job, persona: _run_graph(graph, job, persona),
        )
    finally:
        if previous_provider is None:
            os.environ.pop("LLM_PROVIDER", None)
        else:
            os.environ["LLM_PROVIDER"] = previous_provider

    report = {
        "status": "measured",
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "dataset": os.path.relpath(DATASET_PATH, BASE_DIR),
        "dataset_scope": (
            "Synthetic/local labeled data; 10 examples per persona and gold decision "
            "(60 total); deterministic stratified random seed 4016. Both architectures "
            "stop after compliance; the human approval and submit nodes are excluded."
        ),
        "evidence_metric_scope": (
            "Recall over the four evidence IDs returned by the existing Fit Matcher node."
        ),
        "model_calls": 0,
        "marketplace_writes": 0,
        "architectures": {
            "sequential_same_nodes": sequential,
            "langgraph_parallel_fanout": parallel,
        },
        "limitations": [
            "This compares sequential orchestration with parallel LangGraph orchestration using the same offline node implementations.",
            "The measured graph ends after compliance so both architectures perform the same nodes; the human approval and marketplace submit nodes are excluded.",
            "It is not a comparison against an LLM ReAct agent or a prebuilt supervisor.",
            "The synthetic labels do not establish production generalization or causal quality gains.",
            "Local timing includes machine/runtime noise and excludes model/API latency.",
        ],
    }

    json_path = os.path.join(RESULTS_DIR, "multi_agent_comparison.json")
    with open(json_path, "w", encoding="utf-8") as result_file:
        json.dump(report, result_file, indent=2)
    csv_path = os.path.join(RESULTS_DIR, "multi_agent_comparison.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as result_file:
        writer = csv.writer(result_file)
        writer.writerow([
            "Architecture",
            "Examples",
            "Decision accuracy",
            "Bid precision",
            "Bid recall",
            "Scam recall",
            "Scam false-positive rate",
            "Evidence Recall@4",
            "Grounded/compliant bid rate",
            "Mean latency (s)",
            "p95 latency (s)",
        ])
        for name, result in report["architectures"].items():
            writer.writerow([
                name,
                result["examples"],
                result["decision_accuracy"],
                result["bid_precision"],
                result["bid_recall"],
                result["scam_recall"],
                result["scam_false_positive_rate"],
                result["evidence_recall_at_4"],
                result["grounded_compliant_bid_rate"],
                result["mean_latency_seconds"],
                result["p95_latency_seconds"],
            ])

    print(f"Offline architecture comparison complete: {json_path}")
    return report


if __name__ == "__main__":
    run_multi_agent_comparison()
