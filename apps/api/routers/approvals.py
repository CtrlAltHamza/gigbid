from fastapi import APIRouter, HTTPException
from typing import Any
from langgraph.types import Command
from apps.api.schemas.models import ProposalActionRequest
from apps.api.streaming import get_api_bid_graph
from apps.api.thread_store import get_thread, list_pending_threads, save_thread
from apps.api.routers.proposals import _pending_proposal

router = APIRouter(prefix="/api/approvals", tags=["approvals"])

@router.get("/pending")
def list_pending_approvals():
    """Lists all threads paused at human approval gate (persisted across page reloads)."""
    return [
        _pending_proposal(
            thread["thread_id"],
            thread.get("job_id") or "",
            thread.get("persona_id") or "ai_engineer",
        )
        for thread in list_pending_threads()
    ]

@router.post("/{thread_id}/resume")
def resume_approval(thread_id: str, action_req: ProposalActionRequest):
    """
    Resumes the interrupted LangGraph thread.
    - approve: submits proposal to marketplace
    - edit: diffs edits, saves to style memory, re-checks compliance, then submits
    - reject: archives thread with rejection reason
    """
    config = {"configurable": {"thread_id": thread_id}}
    api_bid_graph = get_api_bid_graph()
    if get_thread(thread_id) is None:
        raise HTTPException(status_code=404, detail="Approval thread not found")
    state_snapshot = api_bid_graph.get_state(config)
    if not state_snapshot.next:
        raise HTTPException(status_code=400, detail="Thread is not in an interrupted state")

    resume_payload = {
        "action": action_req.action,
        "approved": action_req.action in ["approve", "edit"],
        "user_edits": action_req.user_edits,
        "rejection_reason": action_req.rejection_reason
    }

    try:
        final_state = api_bid_graph.invoke(Command(resume=resume_payload), config=config)
        updated_snapshot = api_bid_graph.get_state(config)
        if updated_snapshot.next:
            interrupt_payload = (
                updated_snapshot.tasks[0].interrupts[0].value if updated_snapshot.tasks else {}
            )
            save_thread(
                thread_id,
                status="awaiting_approval",
                interrupt_payload=interrupt_payload,
                result=final_state,
            )
            return {
                "status": "awaiting_approval",
                "thread_id": thread_id,
                "approval_status": "pending",
                "submission_result": None,
                "payload": interrupt_payload,
            }

        save_thread(thread_id, status="completed", result=final_state)

        return {
            "status": "completed",
            "thread_id": thread_id,
            "approval_status": final_state.get("approval_status"),
            "submission_result": final_state.get("submission_result")
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to resume thread: {str(e)}")

