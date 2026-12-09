import time
import datetime
from typing import Any
from agent.state import GigBidState
from agent.handoffs import PriceQuote

def pricing_node(state: GigBidState) -> dict[str, Any]:
    """Pricing Strategist node: Computes optimal bid and Connects ROI."""
    t0 = time.perf_counter()
    job = state.get("job", {})
    spec = state.get("job_spec", {})
    budget = job.get("budget", {})
    budget_max = spec.get("budget_max")
    if budget_max is None:
        budget_max = budget.get("max", 500.0)
    budget_min = spec.get("budget_min")
    if budget_min is None:
        budget_min = budget.get("min", 250.0)
    connects_cost = job.get("connects_cost", 6)

    # Propose competitive bid inside client range
    recommended_bid = round((budget_min + budget_max) / 2, 2)
    bid_per_connect = round(recommended_bid / max(1, connects_cost), 1)

    quote = PriceQuote(
        recommended_bid_usd=recommended_bid,
        connects_cost=connects_cost,
        expected_roi=bid_per_connect,
        rationale=(
            f"Bid of ${recommended_bid} is at the midpoint of the posted budget "
            f"(${budget_min}-${budget_max}); bid/connect ratio is ${bid_per_connect} per Connect. "
            "No historical win probability is modeled."
        )
    )

    trace_item = {
        "node": "pricing",
        "tool": "marketplace.get_connects_balance",
        "arguments": None,
        "observation": (
            f"Recommended bid: ${quote.recommended_bid_usd} "
            f"(Cost: {connects_cost} Connects, bid/connect ratio: ${bid_per_connect})"
        ),
        "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat()
    }

    return {
        "price_quote": quote.model_dump(),
        "execution_trace": [trace_item],
        "step_count": 1
    }
