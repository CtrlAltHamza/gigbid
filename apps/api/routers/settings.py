from fastapi import APIRouter, HTTPException
from apps.api.schemas.models import SettingsUpdateRequest
from agent.memory.store import memory_store
from apps.api.auth.store import user_store
from mcp_servers.marketplace.server import engine

router = APIRouter(prefix="/api/settings", tags=["settings"])

@router.get("")
def get_settings(username: str = "reviewer"):
    user = user_store.get_user(username) or {}
    return {
        "persona": user.get("persona_id", "ai_engineer"),
        "autonomy_level": user.get("autonomy_level", "draft_and_ask"),
        "hourly_rate_floor": user.get("hourly_rate_floor", 75.0),
        "max_daily_connects": user.get("max_daily_connects", 40),
        "connects_balance": engine.get_connects_balance(username),
        "degraded_mode_simulated": False,
        "min_client_rating": user.get("min_client_rating", 4.5),
        "auto_submit_confidence_threshold": user.get("auto_submit_confidence_threshold", 0.95),
        "minimum_fit_score": user.get("minimum_fit_score", 0.60),
        "maximum_risk_score": user.get("maximum_risk_score", 0.70),
        "connected_marketplace": user.get("connected_marketplace", "gigsim"),
    }

@router.patch("")
@router.post("")
def update_settings(req: SettingsUpdateRequest, username: str = "reviewer"):
    user = user_store.get_user(username)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    for field in (
        "max_daily_connects",
        "hourly_rate_floor",
        "autonomy_level",
        "minimum_fit_score",
        "maximum_risk_score",
    ):
        value = getattr(req, field)
        if value is not None:
            user[field] = value
    user_store.set_user(username, user)
    return get_settings(username)

@router.get("/memory")
def get_learned_memory():
    """Memory Viewer: Displays learned style rules and category outcomes."""
    return {
        "style_memory_rules": memory_store.get_style_rules(),
        "outcome_memory": memory_store.memory.get("outcome_memory", {})
    }

@router.delete("/memory/style/{index}")
def delete_learned_style_rule(index: int):
    """Allows user to inspect and delete a learned style rule (Viva Requirement 6)."""
    success = memory_store.delete_style_rule(index)
    if not success:
        raise HTTPException(status_code=404, detail="Rule index not found")
    return {"status": "rule_deleted", "remaining_rules": memory_store.get_style_rules()}


@router.get("/memory-rules")
def get_memory_rules():
    custom_rules = memory_store.memory["style_memory"]["custom_user_rules"]
    return [
        {
            "id": f"style-{index}",
            "source_proposal_id": "user feedback",
            "rule_text": rule,
            "confidence": None,
            "created_at": "recorded",
            "category": "tone",
        }
        for index, rule in enumerate(custom_rules)
    ]


@router.delete("/memory-rules/{rule_id}")
def delete_memory_rule(rule_id: str):
    try:
        prefix, index_text = rule_id.rsplit("-", 1)
        index = int(index_text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid memory rule ID") from exc
    if prefix != "style" or not memory_store.delete_style_rule(index):
        raise HTTPException(status_code=404, detail="Memory rule not found")
    return {"success": True}

