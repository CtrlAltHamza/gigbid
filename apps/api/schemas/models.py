from typing import Any, Literal
from pydantic import BaseModel, Field

class LoginRequest(BaseModel):
    username: str
    password: str | None = None
    persona_id: str = "ai_engineer"

class UserProfile(BaseModel):
    username: str
    persona_id: str
    display_name: str
    hourly_rate_usd: float
    min_project_budget_usd: float
    weekly_connects_budget: int
    connected_marketplace: str = "gigsim"
    autonomy_level: Literal["scout_only", "draft_and_ask", "full_auto"] = "draft_and_ask"

class ProposalActionRequest(BaseModel):
    thread_id: str
    action: Literal["approve", "reject", "edit"]
    user_edits: str | None = None
    rejection_reason: str | None = None

class MessageActionRequest(BaseModel):
    thread_id: str
    action: Literal["approve", "reject", "edit"]
    edited_reply: str | None = None
    idempotency_key: str | None = None

class SettingsUpdateRequest(BaseModel):
    max_daily_connects: int | None = None
    hourly_rate_floor: float | None = None
    autonomy_level: Literal["scout_only", "draft_and_ask", "full_auto"] | None = None
    minimum_fit_score: float | None = None
    maximum_risk_score: float | None = None


class InterviewHoldRequest(BaseModel):
    slot: str
    action: Literal["approve", "reject"]

