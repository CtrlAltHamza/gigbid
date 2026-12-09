import datetime
import re
import pytest
import uuid
from mcp_servers.portfolio.tools import search_evidence, get_case_study, list_skills
from mcp_servers.marketplace.server import search_jobs_tool, get_job_tool, submit_proposal_tool, create_proposal_draft_tool
from mcp_servers.workspace.server import (
    create_interview_hold_tool,
    get_calendar_availability_tool,
    get_calendar_status_tool,
    list_interview_holds_tool,
)
from agent.mcp_client import MCPClientManager, AGENT_TOOL_ALLOWLISTS

def test_portfolio_search_evidence():
    evidence = search_evidence("Python classification scikit-learn", k=3)
    assert len(evidence) > 0
    assert "evidence_id" in evidence[0]
    assert "outcome" in evidence[0]
    assert evidence[0]["type"] in ["case_study", "repository", "past_proposal"]

def test_portfolio_get_case_study():
    case = get_case_study("cs-ai-01")
    assert "content" in case
    assert "Executive Summary" in case["content"]

def test_portfolio_list_skills():
    skills = list_skills("ai_engineer")
    assert "Python" in skills
    assert "scikit-learn" in skills or "PyTorch" in skills

def test_marketplace_read_job():
    jobs = search_jobs_tool(query="churn", limit=5)
    assert len(jobs) > 0
    first_job_id = jobs[0]["job_id"]
    job = get_job_tool(first_job_id)
    assert job["job_id"] == first_job_id
    assert "connects_cost" in job

def test_marketplace_idempotency_and_dry_run():
    jobs = search_jobs_tool(limit=1)
    target_job = jobs[0]
    idempotency_key = f"test-key-{uuid.uuid4().hex}"

    # Dry run
    dry_result = submit_proposal_tool(
        job_id=target_job["job_id"],
        bid_amount_usd=target_job["budget"]["max"],
        estimated_duration_days=14,
        cover_letter="This is an evidence-grounded proposal for testing dry-run verification.",
        evidence_ids=["cs-ai-01"],
        idempotency_key=idempotency_key,
        dry_run=True
    )
    assert dry_result["dry_run"] is True
    assert "connects_cost" in dry_result

    # Real submission
    real_result1 = submit_proposal_tool(
        job_id=target_job["job_id"],
        bid_amount_usd=target_job["budget"]["max"],
        estimated_duration_days=14,
        cover_letter="This is an evidence-grounded proposal for testing dry-run verification.",
        evidence_ids=["cs-ai-01"],
        idempotency_key=idempotency_key,
        dry_run=False
    )
    assert "proposal_id" in real_result1
    assert real_result1["connects_spent"] > 0

    # Retried submission with same idempotency key must return exact same result without spending Connects twice
    real_result2 = submit_proposal_tool(
        job_id=target_job["job_id"],
        bid_amount_usd=target_job["budget"]["max"],
        estimated_duration_days=14,
        cover_letter="This is an evidence-grounded proposal for testing dry-run verification.",
        evidence_ids=["cs-ai-01"],
        idempotency_key=idempotency_key,
        dry_run=False
    )
    assert real_result2["proposal_id"] == real_result1["proposal_id"]
    assert real_result2["remaining_connects"] == real_result1["remaining_connects"]

def test_workspace_availability_and_hold(tmp_path, monkeypatch):
    monkeypatch.setenv("GIGBID_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("WORKSPACE_CALENDAR_PROVIDER", "simulator")
    slots = get_calendar_availability_tool(days_ahead=3)
    assert len(slots) > 0
    assert "start_time" in slots[0]

    hold = create_interview_hold_tool(
        slots[0]["start_time"],
        "Alex Client",
        "ML Project",
        thread_id="thread-test",
    )
    assert hold["status"] == "tentative_hold"
    assert hold["client_name"] == "Alex Client"
    assert hold["thread_id"] == "thread-test"
    assert hold in list_interview_holds_tool("thread-test")
    assert slots[0]["start_time"] not in {
        slot["start_time"] for slot in get_calendar_availability_tool(days_ahead=3)
    }

    with pytest.raises(ValueError, match="already been held"):
        create_interview_hold_tool(slots[0]["start_time"], "Another Client", "Another Project")


def test_google_calendar_status_without_credentials_stays_unavailable(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("WORKSPACE_CALENDAR_PROVIDER", "google")
    monkeypatch.setenv(
        "GOOGLE_CALENDAR_CLIENT_SECRET_FILE",
        str(tmp_path / "missing-client.json"),
    )
    monkeypatch.setenv(
        "GOOGLE_CALENDAR_TOKEN_FILE",
        str(tmp_path / "missing-token.json"),
    )

    status = get_calendar_status_tool()

    assert status["provider"] == "google"
    assert status["authorized"] is False
    assert "client file is missing" in status["message"]


def test_google_calendar_provider_checks_live_availability_without_network(
    monkeypatch,
):
    from mcp_servers.workspace import google_calendar

    class FakeRequest:
        def __init__(self, value):
            self.value = value

        def execute(self):
            return self.value

    class FakeFreeBusy:
        busy = []

        def query(self, body):
            self.body = body
            return FakeRequest({
                "calendars": {
                    "primary": {"busy": self.busy},
                },
            })

    class FakeService:
        def __init__(self):
            self.freebusy_api = FakeFreeBusy()

        def freebusy(self):
            return self.freebusy_api

    service = FakeService()
    monkeypatch.setattr(google_calendar, "get_calendar_service", lambda: service)
    monkeypatch.setenv("GOOGLE_CALENDAR_TIMEZONE", "UTC")

    slots = google_calendar.get_google_available_slots(5, 30)
    assert slots
    assert service.freebusy_api.body["items"] == [{"id": "primary"}]
    assert all(slot["duration_minutes"] == 30 for slot in slots)

    first_slot = slots[0]
    slot_start = datetime.datetime.fromisoformat(first_slot["start_time"])
    service.freebusy_api.busy = [{
        "start": slot_start.isoformat(),
        "end": (slot_start + datetime.timedelta(minutes=30)).isoformat(),
    }]
    remaining = google_calendar.get_google_available_slots(5, 30)
    assert first_slot["start_time"] not in {slot["start_time"] for slot in remaining}


def test_google_calendar_hold_is_tentative_and_sends_no_invitation(monkeypatch):
    from mcp_servers.workspace import google_calendar
    from googleapiclient.errors import HttpError
    from httplib2 import Response

    weekday = datetime.date.today() + datetime.timedelta(days=1)
    while weekday.weekday() >= 5:
        weekday += datetime.timedelta(days=1)
    slot = datetime.datetime.combine(
        weekday,
        datetime.time(hour=14),
        datetime.timezone.utc,
    )
    saved_events = {}
    freebusy_queries = []

    def missing_event():
        return HttpError(Response({"status": "404"}), b"not found")

    class FakeRequest:
        def __init__(self, value):
            self.value = value

        def execute(self):
            return self.value

    class FakeEvents:
        def insert(self, *, calendarId, body, sendUpdates):
            assert calendarId == "primary"
            assert sendUpdates == "none"
            assert body["status"] == "tentative"
            private = body["extendedProperties"]["private"]
            assert private["gigbidThreadId"] == "thread-1"
            assert private["gigbidClientName"] == "Test Client"
            assert private["gigbidJobTitle"] == "Test Project"
            assert re.fullmatch(r"[a-v0-9]{52}", body["id"])
            saved_events[body["id"]] = {
                **body,
                "created": "2026-11-01T10:00:00Z",
            }
            return FakeRequest(saved_events[body["id"]])

        def get(self, *, calendarId, eventId):
            if eventId not in saved_events:
                raise missing_event()
            return FakeRequest(saved_events[eventId])

    class FakeFreeBusy:
        def query(self, *, body):
            freebusy_queries.append(body)
            return FakeRequest({"calendars": {"primary": {"busy": []}}})

    class FakeService:
        def events(self):
            return FakeEvents()

        def freebusy(self):
            return FakeFreeBusy()

    service = FakeService()
    monkeypatch.setattr(google_calendar, "get_calendar_service", lambda: service)
    monkeypatch.setenv("GOOGLE_CALENDAR_TIMEZONE", "UTC")

    result = google_calendar.create_google_interview_hold(
        slot_time=slot.isoformat(),
        client_name="Test Client",
        job_title="Test Project",
        thread_id="thread-1",
    )
    assert result["provider"] == "google_calendar"
    assert result["status"] == "tentative_hold"
    assert result["external_event_id"] == result["hold_id"]
    assert len(freebusy_queries) == 1

    retried = google_calendar.create_google_interview_hold(
        slot_time=slot.isoformat(),
        client_name="Test Client",
        job_title="Test Project",
        thread_id="thread-1",
    )
    assert retried["hold_id"] == result["hold_id"]
    assert len(freebusy_queries) == 1


def test_google_calendar_hold_rechecks_live_busy_periods(monkeypatch):
    from googleapiclient.errors import HttpError
    from httplib2 import Response
    from mcp_servers.workspace import google_calendar

    day = datetime.date.today() + datetime.timedelta(days=1)
    while day.weekday() >= 5:
        day += datetime.timedelta(days=1)
    slot = datetime.datetime.combine(
        day,
        datetime.time(hour=14),
        datetime.timezone.utc,
    )

    class FakeRequest:
        def execute(self):
            return {
                "calendars": {
                    "primary": {
                        "busy": [{
                            "start": slot.isoformat(),
                            "end": (slot + datetime.timedelta(minutes=30)).isoformat(),
                        }],
                    },
                },
            }

    class FakeEvents:
        def get(self, *, calendarId, eventId):
            raise HttpError(Response({"status": "404"}), b"not found")

        def insert(self, **kwargs):
            pytest.fail("A busy calendar slot must not be inserted.")

    class FakeService:
        def events(self):
            return FakeEvents()

        def freebusy(self):
            return self

        def query(self, *, body):
            return FakeRequest()

    monkeypatch.setattr(
        google_calendar,
        "get_calendar_service",
        lambda: FakeService(),
    )
    monkeypatch.setenv("GOOGLE_CALENDAR_TIMEZONE", "UTC")

    with pytest.raises(ValueError, match="no longer available"):
        google_calendar.create_google_interview_hold(
            slot_time=slot.isoformat(),
            client_name="Test Client",
            job_title="Test Project",
            thread_id="thread-2",
        )


def test_google_calendar_concurrent_duplicate_returns_existing_hold(monkeypatch):
    from googleapiclient.errors import HttpError
    from httplib2 import Response
    from mcp_servers.workspace import google_calendar

    day = datetime.date.today() + datetime.timedelta(days=1)
    while day.weekday() >= 5:
        day += datetime.timedelta(days=1)
    slot = datetime.datetime.combine(
        day,
        datetime.time(hour=14),
        datetime.timezone.utc,
    )
    saved_events = {}
    get_count = 0

    class FakeRequest:
        def __init__(self, value):
            self.value = value

        def execute(self):
            return self.value

    class FakeEvents:
        def get(self, *, calendarId, eventId):
            nonlocal get_count
            get_count += 1
            if get_count == 1:
                raise HttpError(Response({"status": "404"}), b"not found")
            return FakeRequest(saved_events[eventId])

        def insert(self, *, calendarId, body, sendUpdates):
            assert sendUpdates == "none"
            saved_events[body["id"]] = {
                **body,
                "created": "2026-11-01T10:00:00Z",
            }
            raise HttpError(Response({"status": "409"}), b"duplicate")

    class FakeService:
        def events(self):
            return FakeEvents()

        def freebusy(self):
            return self

        def query(self, *, body):
            return FakeRequest({"calendars": {"primary": {"busy": []}}})

    monkeypatch.setattr(
        google_calendar,
        "get_calendar_service",
        lambda: FakeService(),
    )
    monkeypatch.setenv("GOOGLE_CALENDAR_TIMEZONE", "UTC")

    hold = google_calendar.create_google_interview_hold(
        slot_time=slot.isoformat(),
        client_name="Test Client",
        job_title="Test Project",
        thread_id="thread-race",
    )

    assert hold["status"] == "tentative_hold"
    assert hold["hold_id"] in saved_events
    assert get_count == 2

@pytest.mark.asyncio
async def test_agent_tool_allowlist_enforcement():
    mgr = MCPClientManager()
    # Scout is allowed to search jobs
    assert mgr.is_tool_allowed("scout", "search_jobs") is True
    # Scout is NOT allowed to submit proposal
    assert mgr.is_tool_allowed("scout", "submit_proposal") is False

    with pytest.raises(PermissionError):
        await mgr.execute_tool("scout", "submit_proposal", {"job_id": "test"})

