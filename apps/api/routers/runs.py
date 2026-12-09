import uuid
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from mcp_servers.marketplace.server import get_job_tool
from apps.api.streaming import stream_job_analysis, get_api_bid_graph
from apps.api.thread_store import get_thread, list_threads

router = APIRouter(prefix="/api/runs", tags=["runs"])

def _serialize_run(thread_id: str, info: dict) -> dict:
    config = {"configurable": {"thread_id": thread_id}}
    state = get_api_bid_graph().get_state(config)
    values = state.values
    status = info.get("status", "unknown")
    if status == "awaiting_approval":
        status = "interrupted"
    elif status == "error":
        status = "failed"
    job = values.get("job", {})
    trace = values.get("execution_trace", [])
    nodes = [
        {
            "node_name": item.get("node", "unknown"),
            "status": "completed",
            "started_at": item.get("timestamp", info.get("updated_at", "")),
            "completed_at": item.get("timestamp"),
            "latency_ms": item.get("latency_ms"),
            "output_summary": {"observation": item.get("observation")},
        }
        for item in trace
    ]
    if state.next and "human_approval" in state.next:
        nodes.append(
            {
                "node_name": "human_approval",
                "status": "interrupted",
                "started_at": info.get("updated_at", ""),
            }
        )
    return {
        "run_id": thread_id,
        "job_id": info.get("job_id", job.get("job_id", "")),
        "job_title": job.get("title", "Unknown job"),
        "started_at": info.get("updated_at", ""),
        "status": status,
        "nodes": nodes,
        "current_node": state.next[0] if state.next else None,
        "trace_id": thread_id,
    }


@router.get("")
def list_runs():
    return [_serialize_run(thread["thread_id"], thread) for thread in list_threads()]


@router.get("/stream/{job_id}")
async def stream_job_run(job_id: str, persona_id: str = "ai_engineer"):
    """Server-Sent Events endpoint streaming live LangGraph node-by-node execution."""
    job = get_job_tool(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    thread_id = f"thread-job-{job_id}-{uuid.uuid4().hex[:6]}"

    return StreamingResponse(
        stream_job_analysis(job=job, persona_id=persona_id, thread_id=thread_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Thread-ID": thread_id
        }
    )

@router.get("/{thread_id}")
def get_run_details(thread_id: str):
    info = get_thread(thread_id)
    if info is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return _serialize_run(thread_id, info)

