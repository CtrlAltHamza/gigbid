import json
import os

from fastapi import APIRouter
from mcp_servers.marketplace.server import engine

router = APIRouter(prefix="/api/analytics", tags=["analytics"])
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))


def _read_optional_json(path: str):
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as data_file:
        return json.load(data_file)


@router.get("")
def get_analytics():
    """Aggregate only outcomes and costs actually recorded by the simulator."""
    proposals = list(engine.proposals.values())
    statuses = [proposal.status.lower() for proposal in proposals]
    sent = len(proposals)
    replied = sum(status in {"replied", "interview", "hired"} for status in statuses)
    interviewed = sum(status in {"interview", "hired"} for status in statuses)
    hired = sum(status == "hired" for status in statuses)
    connects_spent = sum(proposal.connects_spent for proposal in proposals)
    outcomes = {
        "Hired": hired,
        "Interview": interviewed - hired,
        "Replied": replied - interviewed,
        "Viewed": sum(status == "viewed" for status in statuses),
        "Rejected": sum(status in {"rejected", "lost"} for status in statuses),
    }

    return {
        "proposals_sent": sent,
        "won_count": hired,
        "replied_count": replied,
        "interview_count": interviewed,
        "hired_count": hired,
        "reply_rate": round(replied / sent * 100, 1) if sent else 0.0,
        "hire_rate": round(hired / sent * 100, 1) if sent else 0.0,
        "connects_spent": connects_spent,
        "connects_roi": None,
        "total_revenue_usd": None,
        "avg_latency_seconds": None,
        "avg_cost_per_bid_usd": None,
        "outcomes_breakdown": outcomes,
        "data_source": "in-process GigSim proposal records",
        "unavailable_metrics": [
            "revenue and Connects ROI (no contract-value data recorded)",
            "pipeline latency and model cost (not instrumented)",
        ],
        "rag_benchmarks": _read_optional_json(
            os.path.join(BASE_DIR, "evals", "results", "rag_variant_comparison.json")
        ),
    }
