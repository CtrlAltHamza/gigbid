import uuid

from fastapi import APIRouter, HTTPException

from apps.api.schemas.models import InterviewHoldRequest, MessageActionRequest
from mcp_servers.marketplace.idempotency import execute_idempotently
from mcp_servers.marketplace.server import engine
from mcp_servers.workspace.server import (
    create_interview_hold_tool,
    get_calendar_availability_tool,
    get_calendar_status_tool,
    list_interview_holds_tool,
)

router = APIRouter(prefix="/api/messages", tags=["messages"])


@router.get("")
def get_message_threads(thread_id: str | None = None):
    messages = engine.get_messages(thread_id)
    grouped: dict[str, list] = {}
    for message in messages:
        grouped.setdefault(message.thread_id, []).append(message)

    calendar_status = get_calendar_status_tool()
    slots = get_calendar_availability_tool() if calendar_status["authorized"] else []
    holds = list_interview_holds_tool()
    threads = []
    for current_thread_id, thread_messages in grouped.items():
        job_id = current_thread_id.removeprefix("thread-")
        job = engine.get_job(job_id)
        client = engine.get_client(job.client_id) if job else None
        last_intent = next(
            (message.intent for message in reversed(thread_messages) if message.intent),
            None,
        )
        intent = {
            "interview_request": "interview_invite",
            "question": "scope_question",
            "price_negotiation": "price_negotiation",
            "off_platform_contact": "scam_offplatform",
        }.get(last_intent, "scope_question")
        thread_hold = next(
            (hold for hold in holds if hold.get("thread_id") == current_thread_id),
            None,
        )
        available_slots = [slot["start_time"] for slot in slots]
        if thread_hold and thread_hold["slot_time"] not in available_slots:
            available_slots.append(thread_hold["slot_time"])
        threads.append(
            {
                "id": current_thread_id,
                "job_id": job_id,
                "job_title": job.title if job else "Unknown job",
                "client_name": client.name if client else "Unknown client",
                "intent": intent,
                "unread": False,
                "messages": [
                    {
                        "id": message.message_id,
                        "sender": (
                            "client"
                            if message.sender_type == "client"
                            else "user"
                            if message.sender_type == "freelancer"
                            else "agent"
                        ),
                        "text": message.content,
                        "timestamp": message.timestamp,
                    }
                    for message in thread_messages
                ],
                "suggested_reply": "",
                "available_slots": available_slots,
                "booked_slot": thread_hold["slot_time"] if thread_hold else None,
            }
        )
    return threads


@router.get("/calendar-status")
def get_calendar_status():
    return get_calendar_status_tool()


@router.post("/{thread_id}/reply")
def reply_to_thread(thread_id: str, req: MessageActionRequest):
    if req.action == "reject":
        return {"status": "rejected", "thread_id": thread_id}
    if not req.edited_reply or not req.edited_reply.strip():
        raise HTTPException(status_code=422, detail="A non-empty reply is required.")

    key = req.idempotency_key or f"reply:{thread_id}:{uuid.uuid4().hex}"
    result = execute_idempotently(
        key=key,
        operation="send_message",
        user_id="freelancer",
        request={"thread_id": thread_id, "content": req.edited_reply},
        execute=lambda: engine.send_message(
            thread_id=thread_id,
            sender_id="freelancer",
            recipient_id="client",
            content=req.edited_reply,
        ).model_dump(),
    )
    return {"status": "sent", "message": result}


@router.post("/{thread_id}/book-slot")
def book_interview_slot(thread_id: str, req: InterviewHoldRequest):
    if req.action == "reject":
        return {"status": "rejected", "thread_id": thread_id}

    job_id = thread_id.removeprefix("thread-")
    job = engine.get_job(job_id)
    client = engine.get_client(job.client_id) if job else None
    hold_key = f"calendar-hold:{thread_id}:{req.slot}"
    try:
        hold = execute_idempotently(
            key=hold_key,
            operation="create_interview_hold",
            user_id="freelancer",
            request={"thread_id": thread_id, "slot": req.slot},
            execute=lambda: create_interview_hold_tool(
                slot_time=req.slot,
                client_name=client.name if client else "Unknown client",
                job_title=job.title if job else "Unknown job",
                thread_id=thread_id,
            ),
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"success": True, **hold}
