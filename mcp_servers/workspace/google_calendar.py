import base64
import datetime
import hashlib
import os
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CALENDAR_SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.freebusy",
]


def _calendar_id() -> str:
    return os.environ.get("GOOGLE_CALENDAR_ID", "primary")


def _timezone() -> ZoneInfo:
    name = os.environ.get("GOOGLE_CALENDAR_TIMEZONE", "UTC")
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown GOOGLE_CALENDAR_TIMEZONE: {name}") from exc


def _default_path(env_name: str, filename: str) -> str:
    return os.environ.get(env_name, os.path.join(".secrets", filename))


def get_calendar_service():
    credentials_path = _default_path(
        "GOOGLE_CALENDAR_CLIENT_SECRET_FILE",
        "google-calendar-client.json",
    )
    token_path = _default_path(
        "GOOGLE_CALENDAR_TOKEN_FILE",
        "google-calendar-token.json",
    )
    if not os.path.isfile(credentials_path):
        raise RuntimeError(
            "Google Calendar OAuth client file is missing. Set "
            "GOOGLE_CALENDAR_CLIENT_SECRET_FILE and complete the local OAuth setup."
        )
    if not os.path.isfile(token_path):
        raise RuntimeError(
            "Google Calendar is not authorized. Run "
            "`python -m mcp_servers.workspace.google_auth` to authorize it locally."
        )

    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    credentials = Credentials.from_authorized_user_file(token_path, CALENDAR_SCOPES)
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
        with open(token_path, "w", encoding="utf-8") as token_file:
            token_file.write(credentials.to_json())
    if not credentials.valid:
        raise RuntimeError(
            "Google Calendar authorization is expired or invalid. Re-run the local OAuth setup."
        )

    return build("calendar", "v3", credentials=credentials, cache_discovery=False)


def _parse_datetime(value: str) -> datetime.datetime:
    parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Google Calendar returned a datetime without a timezone.")
    return parsed


def get_google_available_slots(
    days_ahead: int,
    slot_duration_minutes: int,
) -> list[dict[str, Any]]:
    service = get_calendar_service()
    timezone = _timezone()
    now = datetime.datetime.now(timezone)
    first_date = now.date() + datetime.timedelta(days=1)
    last_date = now.date() + datetime.timedelta(days=days_ahead)
    start_of_window = datetime.datetime.combine(first_date, datetime.time.min, timezone)
    end_of_window = datetime.datetime.combine(
        last_date + datetime.timedelta(days=1),
        datetime.time.min,
        timezone,
    )
    calendar_id = _calendar_id()
    availability = service.freebusy().query(
        body={
            "timeMin": start_of_window.astimezone(datetime.timezone.utc).isoformat(),
            "timeMax": end_of_window.astimezone(datetime.timezone.utc).isoformat(),
            "timeZone": timezone.key,
            "items": [{"id": calendar_id}],
        }
    ).execute()
    calendars = availability.get("calendars", {})
    if calendar_id not in calendars:
        raise RuntimeError("Google Calendar returned no availability for the selected calendar.")

    busy_ranges = [
        (_parse_datetime(item["start"]), _parse_datetime(item["end"]))
        for item in calendars[calendar_id].get("busy", [])
    ]
    slots = []
    for day_offset in range(1, days_ahead + 1):
        target_date = now.date() + datetime.timedelta(days=day_offset)
        if target_date.weekday() >= 5:
            continue
        for hour in (14, 16, 18):
            slot_start = datetime.datetime.combine(
                target_date,
                datetime.time(hour=hour),
                timezone,
            )
            slot_end = slot_start + datetime.timedelta(minutes=slot_duration_minutes)
            if slot_start <= now:
                continue
            overlaps = any(
                slot_start.astimezone(datetime.timezone.utc) < busy_end
                and slot_end.astimezone(datetime.timezone.utc) > busy_start
                for busy_start, busy_end in busy_ranges
            )
            if overlaps:
                continue
            slots.append({
                "slot_id": f"slot-{target_date.strftime('%Y%m%d')}-{hour}",
                "start_time": slot_start.isoformat(),
                "duration_minutes": slot_duration_minutes,
                "status": "available",
            })
    return slots[:6]


def create_google_interview_hold(
    *,
    slot_time: str,
    client_name: str,
    job_title: str,
    thread_id: str | None,
    duration_minutes: int = 30,
) -> dict[str, Any]:
    timezone = _timezone()
    start = _parse_datetime(slot_time).astimezone(timezone)
    if start <= datetime.datetime.now(timezone):
        raise ValueError("Selected calendar slot is in the past.")
    if start.weekday() >= 5 or start.hour not in (14, 16, 18):
        raise ValueError("Selected calendar slot is outside GigBid's offered availability.")
    if start.minute or start.second or start.microsecond:
        raise ValueError("Selected calendar slot has an invalid start time.")

    service = get_calendar_service()
    calendar_id = _calendar_id()
    stable_id = base64.b32hexencode(
        hashlib.sha256(
            f"{thread_id or ''}:{start.isoformat()}".encode("utf-8")
        ).digest()
    ).decode("ascii").rstrip("=").lower()
    private_properties = {
        "gigbidThreadId": thread_id or "",
        "gigbidSlot": start.isoformat(),
        "gigbidClientName": client_name,
        "gigbidJobTitle": job_title,
    }

    def validate_existing_event(existing: dict[str, Any]) -> None:
        private = existing.get("extendedProperties", {}).get("private", {})
        if (
            private.get("gigbidThreadId") != (thread_id or "")
            or private.get("gigbidSlot") != start.isoformat()
            or private.get("gigbidClientName") != client_name
            or private.get("gigbidJobTitle") != job_title
        ):
            raise ValueError("Calendar event ID conflicts with a different event.")

    def format_hold(existing: dict[str, Any]) -> dict[str, Any]:
        return {
            "hold_id": existing["id"],
            "slot_time": existing["start"]["dateTime"],
            "thread_id": thread_id,
            "client_name": client_name,
            "job_title": job_title,
            "status": "tentative_hold",
            "created_at": existing.get(
                "created",
                datetime.datetime.now(datetime.timezone.utc).isoformat(),
            ),
            "provider": "google_calendar",
            "external_event_id": existing["id"],
        }

    event = {
        "id": stable_id,
        "summary": f"GigBid tentative interview hold: {job_title}",
        "description": (
            f"Tentative interview hold for {client_name}.\n"
            "Created by GigBid after explicit user approval. No guest invitation was sent."
        ),
        "status": "tentative",
        "transparency": "opaque",
        "start": {
            "dateTime": start.isoformat(),
            "timeZone": _timezone().key,
        },
        "end": {
            "dateTime": (start + datetime.timedelta(minutes=duration_minutes)).isoformat(),
            "timeZone": _timezone().key,
        },
        "extendedProperties": {
            "private": private_properties
        },
    }

    from googleapiclient.errors import HttpError

    service = get_calendar_service()
    calendar_id = _calendar_id()
    try:
        existing = service.events().get(
            calendarId=calendar_id,
            eventId=stable_id,
        ).execute()
    except HttpError as exc:
        if exc.resp.status != 404:
            raise
    else:
        validate_existing_event(existing)
        return format_hold(existing)

    start_utc = start.astimezone(datetime.timezone.utc)
    end = start + datetime.timedelta(minutes=duration_minutes)
    availability = service.freebusy().query(
        body={
            "timeMin": start_utc.isoformat(),
            "timeMax": end.astimezone(datetime.timezone.utc).isoformat(),
            "timeZone": timezone.key,
            "items": [{"id": calendar_id}],
        }
    ).execute()
    calendars = availability.get("calendars", {})
    if calendar_id not in calendars:
        raise RuntimeError("Google Calendar returned no availability for the selected calendar.")
    for busy in calendars[calendar_id].get("busy", []):
        busy_start = _parse_datetime(busy["start"])
        busy_end = _parse_datetime(busy["end"])
        if start_utc < busy_end and end.astimezone(datetime.timezone.utc) > busy_start:
            raise ValueError("Selected calendar slot is no longer available.")

    try:
        result = service.events().insert(
            calendarId=calendar_id,
            body=event,
            sendUpdates="none",
        ).execute()
    except HttpError as exc:
        if exc.resp.status != 409:
            raise
        result = service.events().get(
            calendarId=calendar_id,
            eventId=stable_id,
        ).execute()
        try:
            validate_existing_event(result)
        except ValueError as validation_error:
            raise validation_error from exc

    return format_hold(result)
