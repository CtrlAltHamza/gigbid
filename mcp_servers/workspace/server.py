import uuid
import datetime
import os
import sqlite3
from contextlib import closing
from typing import Any
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("gigbid-workspace-server")

# Email drafts are simulator-only; calendar holds are persisted locally.
email_drafts: list[dict[str, Any]] = []


def _calendar_connection() -> sqlite3.Connection:
    data_dir = os.environ.get(
        "GIGBID_DATA_DIR",
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data", "processed")),
    )
    os.makedirs(data_dir, exist_ok=True)
    connection = sqlite3.connect(os.path.join(data_dir, "workspace_calendar.sqlite3"), timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS interview_holds (
            hold_id TEXT PRIMARY KEY,
            slot_time TEXT NOT NULL UNIQUE,
            thread_id TEXT,
            client_name TEXT NOT NULL,
            job_title TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            provider TEXT NOT NULL DEFAULT 'simulator',
            external_event_id TEXT
        )
        """
    )
    existing_columns = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(interview_holds)").fetchall()
    }
    if "provider" not in existing_columns:
        connection.execute(
            "ALTER TABLE interview_holds ADD COLUMN provider TEXT NOT NULL DEFAULT 'simulator'"
        )
    if "external_event_id" not in existing_columns:
        connection.execute(
            "ALTER TABLE interview_holds ADD COLUMN external_event_id TEXT"
        )
    return connection


def _calendar_provider() -> str:
    provider = os.environ.get("WORKSPACE_CALENDAR_PROVIDER", "simulator").lower()
    if provider not in {"simulator", "google"}:
        raise ValueError(f"Unsupported WORKSPACE_CALENDAR_PROVIDER: {provider}")
    return provider


def get_calendar_status_tool() -> dict[str, Any]:
    provider = _calendar_provider()
    if provider == "simulator":
        return {
            "provider": provider,
            "authorized": True,
            "message": "Using the local calendar simulator; no external calendar is accessed.",
        }

    client_secret = os.environ.get(
        "GOOGLE_CALENDAR_CLIENT_SECRET_FILE",
        os.path.join(".secrets", "google-calendar-client.json"),
    )
    token_file = os.environ.get(
        "GOOGLE_CALENDAR_TOKEN_FILE",
        os.path.join(".secrets", "google-calendar-token.json"),
    )
    if not os.path.isfile(client_secret):
        return {
            "provider": provider,
            "authorized": False,
            "message": (
                "Google Calendar OAuth client file is missing. Configure "
                "GOOGLE_CALENDAR_CLIENT_SECRET_FILE."
            ),
        }
    if not os.path.isfile(token_file):
        return {
            "provider": provider,
            "authorized": False,
            "message": (
                "Google Calendar is not authorized. Run "
                "`python -m mcp_servers.workspace.google_auth` on this machine."
            ),
        }
    return {
        "provider": provider,
        "authorized": True,
        "message": "Google Calendar OAuth files are present; live availability will be checked on request.",
    }


def list_interview_holds_tool(thread_id: str | None = None) -> list[dict[str, Any]]:
    with closing(_calendar_connection()) as connection:
        if thread_id:
            rows = connection.execute(
                "SELECT * FROM interview_holds WHERE thread_id = ? ORDER BY created_at",
                (thread_id,),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM interview_holds ORDER BY created_at"
            ).fetchall()
    return [dict(row) for row in rows]


@mcp.tool(
    name="get_calendar_availability",
    description="Find available interview slots in the freelancer's calendar for client meetings."
)
def get_calendar_availability_tool(
    days_ahead: int = 5,
    slot_duration_minutes: int = 30
) -> list[dict[str, Any]]:
    """Return free interview slots from the selected calendar provider."""
    provider = _calendar_provider()
    if provider == "google":
        from mcp_servers.workspace.google_calendar import get_google_available_slots

        return get_google_available_slots(days_ahead, slot_duration_minutes)

    held_slots = {hold["slot_time"] for hold in list_interview_holds_tool()}
    slots = []
    base_date = datetime.date.today()
    for day_offset in range(1, days_ahead + 1):
        target_date = base_date + datetime.timedelta(days=day_offset)
        # Skip weekends (Saturday=5, Sunday=6)
        if target_date.weekday() >= 5:
            continue
        for hour in [14, 16, 18]: # 2 PM, 4 PM, 6 PM UTC
            slot_iso = datetime.datetime(target_date.year, target_date.month, target_date.day, hour, 0, tzinfo=datetime.timezone.utc).isoformat()
            if slot_iso in held_slots:
                continue
            slots.append({
                "slot_id": f"slot-{target_date.strftime('%Y%m%d')}-{hour}",
                "start_time": slot_iso,
                "duration_minutes": slot_duration_minutes,
                "status": "available",
                "provider": provider,
            })
    return slots[:6]

@mcp.tool(
    name="create_interview_hold",
    description="Place a tentative interview hold on the calendar for a client conversation."
)
def create_interview_hold_tool(
    slot_time: str,
    client_name: str,
    job_title: str,
    thread_id: str | None = None,
) -> dict[str, Any]:
    """Create an approved tentative hold in the selected calendar provider."""
    provider = _calendar_provider()
    if any(hold["slot_time"] == slot_time for hold in list_interview_holds_tool()):
        raise ValueError("Selected calendar slot has already been held.")

    if provider == "google":
        from mcp_servers.workspace.google_calendar import create_google_interview_hold

        hold = create_google_interview_hold(
            slot_time=slot_time,
            client_name=client_name,
            job_title=job_title,
            thread_id=thread_id,
        )
    else:
        all_slots = get_calendar_availability_tool(days_ahead=30)
        if not any(slot["start_time"] == slot_time for slot in all_slots):
            raise ValueError("Selected calendar slot is no longer available.")
        hold_id = f"hold-{uuid.uuid4().hex[:8]}"
        hold = {
            "hold_id": hold_id,
            "slot_time": slot_time,
            "thread_id": thread_id,
            "client_name": client_name,
            "job_title": job_title,
            "status": "tentative_hold",
            "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "provider": provider,
            "external_event_id": None,
        }
    try:
        with closing(_calendar_connection()) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO interview_holds
                        (hold_id, slot_time, thread_id, client_name, job_title, status, created_at,
                         provider, external_event_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        hold["hold_id"],
                        hold["slot_time"],
                        hold["thread_id"],
                        hold["client_name"],
                        hold["job_title"],
                        hold["status"],
                        hold["created_at"],
                        hold["provider"],
                        hold["external_event_id"],
                    ),
                )
    except sqlite3.IntegrityError as exc:
        raise ValueError("Selected calendar slot has already been held.") from exc
    return hold

@mcp.tool(
    name="create_email_draft",
    description="Create an email draft in Gmail / workspace client for client correspondence."
)
def create_email_draft_tool(
    recipient: str,
    subject: str,
    body: str
) -> dict[str, Any]:
    """Draft an email."""
    draft_id = f"email-draft-{uuid.uuid4().hex[:8]}"
    draft = {
        "draft_id": draft_id,
        "recipient": recipient,
        "subject": subject,
        "body": body,
        "status": "draft_created",
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat()
    }
    email_drafts.append(draft)
    return draft

if __name__ == "__main__":
    mcp.run()
