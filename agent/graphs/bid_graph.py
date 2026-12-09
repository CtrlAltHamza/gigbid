from typing import Any, Literal
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import interrupt

from agent.state import GigBidState
from agent.handoffs import BidDecision
from agent.nodes.scout import scout_node
from agent.nodes.analyst import analyst_node
from agent.nodes.risk_assessor import risk_assessor_node
from agent.nodes.fit_matcher import fit_matcher_node
from agent.nodes.pricing import pricing_node
from agent.nodes.writer import writer_node
from agent.nodes.verifier import verifier_node
from agent.nodes.critic import critic_node
from agent.nodes.compliance import compliance_node
from mcp_servers.marketplace.server import submit_proposal_tool
from agent.memory.promotion_rules import promote_user_edit_to_style_memory, promote_outcome_to_memory
from agent.memory.store import memory_store
from rag.verify import verify_claims

def decision_node(state: GigBidState) -> dict[str, Any]:
    """Decision node: Evaluates risk and fit reports to decide skip vs watch vs bid."""
    risk = state.get("risk_report", {})
    fit = state.get("fit_report", {})
    
    risk_score = risk.get("score", 0.0)
    fit_score = fit.get("score", 0.0)
    is_scam = risk.get("is_scam", False)

    reasons = []
    if is_scam or risk_score >= 0.70:
        action = "skip"
        reasons.append(f"High risk score ({risk_score:.2f}): {risk.get('explanation')}")
    elif fit_score < 0.35:
        action = "skip"
        reasons.append(f"Insufficient portfolio skill fit ({fit_score:.2f})")
    elif fit_score < 0.60:
        action = "watch"
        reasons.append(f"Moderate fit ({fit_score:.2f}); candidate for review")
    else:
        action = "bid"
        reasons.append(f"Strong fit ({fit_score:.2f}) and acceptable risk profile ({risk_score:.2f})")

    decision = BidDecision(
        action=action,
        confidence=round(fit_score if action == "bid" else risk_score, 2),
        reasons=reasons
    )

    return {
        "decision": decision.model_dump(),
        "step_count": 1
    }

def route_decision(state: GigBidState) -> Literal["pricing", "__end__"]:
    dec = state.get("decision", {})
    if dec.get("action") == "skip":
        return "__end__"
    return "pricing"

def route_critic(state: GigBidState) -> Literal["writer", "compliance"]:
    critique = state.get("critique", {})
    revision_count = state.get("revision_count", 0)
    if not critique.get("passed", True) and revision_count < 2:
        return "writer"
    return "compliance"

def route_verifier(state: GigBidState) -> Literal["critic", "__end__"]:
    verification = state.get("claim_verification", {})
    return "critic" if verification.get("can_submit", False) else "__end__"

def route_compliance(state: GigBidState) -> Literal["human_approval", "__end__"]:
    verdict = state.get("compliance_verdict", {})
    return "human_approval" if verdict.get("compliant", False) else "__end__"

def human_approval_node(state: GigBidState) -> dict[str, Any]:
    """
    Human Approval Gate:
    Uses native LangGraph interrupt() before spending Connects or submitting.
    Resumes with human approval decision, edit diffs, or rejection reason.
    """
    job = state.get("job", {})
    draft = state.get("proposal_draft", {})
    quote = state.get("price_quote", {})
    risk = state.get("risk_report", {})

    job_id = draft.get("job_id") or job.get("job_id")
    submission_key = state.get("submission_idempotency_key") or (
        f"proposal:{state.get('thread_id', job_id)}:{job_id}"
    )
    dry_run_preview = submit_proposal_tool(
        job_id=job_id,
        bid_amount_usd=quote.get("recommended_bid_usd", 400.0),
        estimated_duration_days=14,
        cover_letter=draft.get("cover_letter", ""),
        screening_answers=draft.get("screening_answers", []),
        evidence_ids=draft.get("evidence_ids", []),
        idempotency_key=f"preview:{submission_key}",
        dry_run=True,
    )

    approval_payload = {
        "job_id": job_id,
        "job_title": job.get("title"),
        "proposal_draft": draft,
        "evidence_items": state.get("evidence", []),
        "risk_report": risk,
        "price_quote": quote,
        "dry_run_preview": dry_run_preview,
        "instructions": "Approve, edit draft, or reject with reason.",
    }

    original_text = draft.get("cover_letter", "")
    candidate_text = original_text
    user_edits = None
    rejection_reason = None
    approved = False
    edit_verification = state.get("claim_verification", {})
    edit_compliance = state.get("compliance_verdict", {})

    for _ in range(3):
        approval_payload["proposal_draft"] = {**draft, "cover_letter": candidate_text}
        user_response = interrupt(approval_payload)
        approval_payload.pop("validation_error", None)
        approval_payload.pop("claim_verification", None)
        approval_payload.pop("compliance_verdict", None)
        if not isinstance(user_response, dict):
            user_response = {}

        action = user_response.get("action")
        approved = bool(user_response.get("approved", action == "approve"))
        user_edits = user_response.get("user_edits")
        rejection_reason = user_response.get("rejection_reason")
        if not approved:
            break

        if action == "reject":
            approved = False
            break

        if action == "edit" or (user_edits is not None and user_edits != candidate_text):
            candidate_text = user_edits or ""
            if not candidate_text.strip():
                approval_payload["validation_error"] = "The proposal cannot be empty."
                continue

            verification = verify_claims(candidate_text, state.get("evidence", []))
            edit_verification = verification
            if not verification["can_submit"] or verification["verified_draft"] != candidate_text:
                candidate_text = verification["verified_draft"]
                approval_payload["validation_error"] = (
                    "Unsupported or partly supported factual claims were removed. Review and approve "
                    "the resulting text before it can be submitted."
                )
                approval_payload["claim_verification"] = verification
                continue

            edited_state = {**state, "proposal_draft": {**draft, "cover_letter": candidate_text}}
            checked = compliance_node(edited_state)
            verdict = checked.get("compliance_verdict", {})
            edit_compliance = verdict
            sanitized = checked.get("proposal_draft", {}).get("cover_letter", candidate_text)
            if not verdict.get("compliant", False) or sanitized != candidate_text:
                candidate_text = sanitized
                approval_payload["validation_error"] = (
                    "The edited text violates a platform rule or was changed by the compliance guard. "
                    "Review the safe text and approve it explicitly."
                )
                approval_payload["compliance_verdict"] = verdict
                continue
        if len(candidate_text.strip()) < 20:
            approved = False
            rejection_reason = "Proposal must contain at least 20 non-whitespace characters."
            break
        break
    else:
        approved = False
        rejection_reason = "Approval validation limit reached; regenerate the draft for review."

    if approved:
        draft["cover_letter"] = candidate_text
        if candidate_text != original_text:
            promote_user_edit_to_style_memory(original_text, candidate_text)
    elif action == "reject" and rejection_reason and rejection_reason.strip():
        memory_store.add_style_rule(f"Rejected proposal feedback: {rejection_reason.strip()}")

    return {
        "approval_status": "approved" if approved else "rejected",
        "proposal_draft": draft,
        "claim_verification": edit_verification,
        "compliance_verdict": edit_compliance,
        "user_edits": user_edits,
        "rejection_reason": rejection_reason,
        "dry_run_preview": dry_run_preview,
        "step_count": 1
    }

def route_approval(state: GigBidState) -> Literal["marketplace_submit", "__end__"]:
    status = state.get("approval_status", "pending")
    if status == "approved":
        return "marketplace_submit"
    return "__end__"

def marketplace_submit_node(state: GigBidState) -> dict[str, Any]:
    """Submits approved proposal to Marketplace MCP using idempotency key."""
    if state.get("approval_status") != "approved":
        raise ValueError("Marketplace write blocked: proposal has no human approval.")
    if not state.get("claim_verification", {}).get("can_submit", False):
        raise ValueError("Marketplace write blocked: proposal claims are not grounded.")
    if not state.get("compliance_verdict", {}).get("compliant", False):
        raise ValueError("Marketplace write blocked: compliance checks did not pass.")

    draft = state.get("proposal_draft", {})
    quote = state.get("price_quote", {})
    idempotency_key = state.get("submission_idempotency_key") or (
        f"proposal:{state.get('thread_id', draft.get('job_id'))}:{draft.get('job_id')}"
    )

    result = submit_proposal_tool(
        job_id=draft.get("job_id"),
        bid_amount_usd=quote.get("recommended_bid_usd", 400.0),
        estimated_duration_days=14,
        cover_letter=draft.get("cover_letter", ""),
        screening_answers=draft.get("screening_answers", []),
        evidence_ids=draft.get("evidence_ids", []),
        idempotency_key=idempotency_key,
        dry_run=False
    )

    # Promote outcome to long-term memory
    category = state.get("job", {}).get("category", "machine-learning")
    promote_outcome_to_memory(category, result.get("status", "submitted"), draft.get("evidence_ids", []))

    return {
        "submission_result": result,
        "step_count": 1
    }

def build_bid_graph(checkpointer: Any | None = None):
    """Constructs the complete hand-written LangGraph StateGraph."""
    graph = StateGraph(GigBidState)

    # Register Nodes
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
    graph.add_node("human_approval", human_approval_node)
    graph.add_node("marketplace_submit", marketplace_submit_node)

    # Parallel Fan-Out: Scout -> [Analyst, Risk Assessor, Fit Matcher]
    graph.add_edge(START, "scout")
    graph.add_edge("scout", "analyst")
    graph.add_edge("scout", "risk_assessor")
    graph.add_edge("scout", "fit_matcher")

    # Fan-In: All three parallel branches merge into decision_node
    graph.add_edge("analyst", "decision_node")
    graph.add_edge("risk_assessor", "decision_node")
    graph.add_edge("fit_matcher", "decision_node")

    # Routing from decision
    graph.add_conditional_edges(
        "decision_node",
        route_decision,
        {"pricing": "pricing", "__end__": END}
    )

    # Sequential execution: Pricing -> Writer -> Verifier -> Critic
    graph.add_edge("pricing", "writer")
    graph.add_edge("writer", "verifier")
    graph.add_conditional_edges(
        "verifier",
        route_verifier,
        {"critic": "critic", "__end__": END}
    )

    # Bounded Critic Loop: Writer <-> Critic (max 2 revisions)
    graph.add_conditional_edges(
        "critic",
        route_critic,
        {"writer": "writer", "compliance": "compliance"}
    )

    # Compliance Guard -> Human Approval Gate -> Submit
    graph.add_conditional_edges(
        "compliance",
        route_compliance,
        {"human_approval": "human_approval", "__end__": END}
    )
    graph.add_conditional_edges(
        "human_approval",
        route_approval,
        {"marketplace_submit": "marketplace_submit", "__end__": END}
    )
    graph.add_edge("marketplace_submit", END)

    memory_checkpointer = checkpointer or MemorySaver()
    return graph.compile(checkpointer=memory_checkpointer)

# Default pre-compiled instance
bid_graph = build_bid_graph()
