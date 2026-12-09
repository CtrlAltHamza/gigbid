import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from agent.state import GigBidState
from apps.api.streaming import get_api_bid_graph
from apps.api.thread_store import list_pending_threads, save_thread
from mcp_servers.marketplace.server import engine, get_job_tool

router = APIRouter(prefix="/api/proposals", tags=["proposals"])


class GenerateProposalRequest(BaseModel):
    job_id: str
    persona_id: str = "ai_engineer"


def _evidence_for_ui(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "id": item.get("chunk_id") or item.get("evidence_id", ""),
            "source": item.get("metadata", {}).get("source", ""),
            "title": item.get("metadata", {}).get("title", item.get("chunk_id", "")),
            "excerpt": item.get("text", item.get("snippet", "")),
            "metrics": [],
            "similarity_score": item.get("score", 0.0),
        }
        for item in evidence
    ]


def _serialize_proposal(
    proposal_id: str,
    job_id: str,
    status: str,
    draft: dict[str, Any],
    *,
    job: dict[str, Any] | None = None,
    state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    state = state or {}
    job = job or {}
    quote = state.get("price_quote", {})
    critique = state.get("critique", {})
    compliance = state.get("compliance_verdict", {})
    report = state.get("claim_verification", {})
    score = critique.get("score")
    violations = compliance.get("violations", [])
    return {
        "id": proposal_id,
        "job_id": job_id,
        "job_title": job.get("title", "Unknown job"),
        "client": job.get("client_id", "Unknown client"),
        "persona": state.get("persona_id", "ai_engineer"),
        "draft_content": draft.get("cover_letter", ""),
        "initial_draft": draft.get("cover_letter", ""),
        "revised_draft": draft.get("cover_letter", ""),
        "bid_amount": quote.get("recommended_bid_usd", draft.get("bid_amount_usd", 0)),
        "estimated_hours": None,
        "turnaround_days": job.get("duration_days", 14),
        "critic_review": {
            "specificity_score": critique.get("specificity_score"),
            "evidence_groundedness_score": critique.get("evidence_groundedness_score"),
            "client_alignment_score": critique.get("client_alignment_score"),
            "overall_score": round(score * 10, 1) if score is not None else None,
            "comments": critique.get("revision_reasons", []),
            "suggestions": [critique["suggested_edits"]]
            if critique.get("suggested_edits")
            else [],
        },
        "compliance_check": {
            "passed": compliance.get("compliant"),
            "violations": violations,
            "no_off_platform_contact": (
                not any("contact" in violation.lower() for violation in violations)
                if compliance
                else None
            ),
            "no_unpaid_free_work": None,
            "no_credential_sharing": None,
        },
        "claim_verification": report,
        "cited_evidence": _evidence_for_ui(state.get("evidence", [])),
        "status": status,
        "connects_used": quote.get("connects_cost", 0),
        "created_at": state.get("created_at", ""),
        "updated_at": state.get("updated_at", ""),
    }


def _pending_proposal(thread_id: str, job_id: str, persona_id: str) -> dict[str, Any]:
    graph = get_api_bid_graph()
    snapshot = graph.get_state({"configurable": {"thread_id": thread_id}})
    if not snapshot.values:
        raise HTTPException(status_code=404, detail="Proposal state not found.")
    state: GigBidState = snapshot.values
    job = state.get("job", {})
    return _serialize_proposal(
        thread_id,
        job_id,
        "drafted",
        state.get("proposal_draft", {}),
        job=job,
        state={**state, "persona_id": persona_id},
    )


@router.get("")
def list_pipeline_proposals():
    """Return simulator submissions and drafts paused for human approval."""
    submitted = []
    for record in engine.proposals.values():
        job = engine.get_job(record.job_id)
        submitted.append(
            _serialize_proposal(
                record.proposal_id,
                record.job_id,
                "lost" if record.status == "rejected" else record.status,
                {
                    "cover_letter": record.cover_letter,
                    "bid_amount_usd": record.bid_amount_usd,
                },
                job=job.model_dump() if job else {},
                state={
                    "persona_id": record.freelancer_id,
                    "created_at": record.submitted_at,
                    "price_quote": {"connects_cost": record.connects_spent},
                    "evidence": [],
                },
            )
        )
    pending = [
        _pending_proposal(
            thread["thread_id"],
            thread.get("job_id") or "",
            thread.get("persona_id") or "ai_engineer",
        )
        for thread in list_pending_threads()
    ]
    return [*pending, *submitted]


@router.post("/generate")
def generate_proposal(req: GenerateProposalRequest):
    job = get_job_tool(req.job_id)
    thread_id = f"proposal-{uuid.uuid4().hex}"
    initial_state = {
        "job": job,
        "persona_id": req.persona_id,
        "thread_id": thread_id,
        "submission_idempotency_key": f"proposal:{thread_id}:{req.job_id}",
    }
    config = {"configurable": {"thread_id": thread_id}}
    graph = get_api_bid_graph()
    try:
        graph.invoke(initial_state, config=config)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Proposal generation failed: {exc}") from exc

    snapshot = graph.get_state(config)
    if snapshot.next and "human_approval" in snapshot.next:
        interrupt_payload = (
            snapshot.tasks[0].interrupts[0].value if snapshot.tasks else {}
        )
        save_thread(
            thread_id,
            job_id=req.job_id,
            persona_id=req.persona_id,
            status="awaiting_approval",
            interrupt_payload=interrupt_payload,
        )
        return _pending_proposal(thread_id, req.job_id, req.persona_id)

    values = snapshot.values
    if values.get("decision", {}).get("action") == "skip":
        return _serialize_proposal(
            thread_id,
            req.job_id,
            "lost",
            values.get("proposal_draft", {}),
            job=job,
            state=values,
        )
    if not values.get("claim_verification", {}).get("can_submit", False):
        raise HTTPException(
            status_code=422,
            detail="Proposal generation was blocked because its claims were not sufficiently grounded.",
        )
    if not values.get("compliance_verdict", {}).get("compliant", False):
        raise HTTPException(
            status_code=422,
            detail="Proposal generation was blocked by the marketplace compliance checks.",
        )

    return _serialize_proposal(
        thread_id,
        req.job_id,
        "drafted",
        values.get("proposal_draft", {}),
        job=job,
        state=values,
    )


@router.get("/{proposal_id}")
def get_proposal_detail(proposal_id: str):
    for proposal in list_pipeline_proposals():
        if proposal["id"] == proposal_id:
            return proposal
    raise HTTPException(status_code=404, detail="Proposal not found")
