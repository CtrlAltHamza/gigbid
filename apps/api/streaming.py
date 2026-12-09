import json
import asyncio
from typing import AsyncGenerator, Any
from agent.graphs.bid_graph import build_bid_graph
from langgraph.checkpoint.memory import MemorySaver
from apps.api.thread_store import save_thread


api_bid_graph = build_bid_graph(checkpointer=MemorySaver())


def configure_checkpointer(checkpointer: Any) -> None:
    global api_bid_graph
    api_bid_graph = build_bid_graph(checkpointer=checkpointer)


def get_api_bid_graph() -> Any:
    return api_bid_graph

async def stream_job_analysis(job: dict[str, Any], persona_id: str, thread_id: str) -> AsyncGenerator[str, None]:
    """
    Streams LangGraph multi-agent execution events to UI over Server-Sent Events (SSE).
    User never stares at a blank spinner during multi-second runs.
    """
    config = {"configurable": {"thread_id": thread_id}}
    initial_state = {
        "job": job,
        "persona_id": persona_id,
        "thread_id": thread_id,
        "submission_idempotency_key": f"proposal:{thread_id}:{job.get('job_id')}",
    }

    save_thread(
        thread_id,
        job_id=job.get("job_id"),
        persona_id=persona_id,
        status="running",
    )

    try:
        # Stream chunks from graph execution
        for chunk in api_bid_graph.stream(initial_state, config=config, stream_mode="updates"):
            for node_name, node_update in chunk.items():
                event_data = {
                    "node": node_name,
                    "update": node_update,
                    "thread_id": thread_id
                }
                yield f"event: node_update\ndata: {json.dumps(event_data)}\n\n"
                await asyncio.sleep(0.05) # Yield to event loop

        # Check if graph halted at interrupt
        state_snapshot = api_bid_graph.get_state(config)
        if state_snapshot.next and "human_approval" in state_snapshot.next:
            interrupt_payload = state_snapshot.tasks[0].interrupts[0].value if state_snapshot.tasks else {}
            save_thread(
                thread_id,
                status="awaiting_approval",
                interrupt_payload=interrupt_payload,
            )
            yield f"event: interrupt\ndata: {json.dumps({'thread_id': thread_id, 'payload': interrupt_payload})}\n\n"
        else:
            save_thread(thread_id, status="completed", result=state_snapshot.values)
            yield f"event: complete\ndata: {json.dumps({'thread_id': thread_id, 'result': state_snapshot.values})}\n\n"

    except Exception as e:
        save_thread(thread_id, status="error", error=str(e))
        yield f"event: error\ndata: {json.dumps({'thread_id': thread_id, 'error': str(e)})}\n\n"

