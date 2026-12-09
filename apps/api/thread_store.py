import json
import os
import sqlite3
from contextlib import closing
from typing import Any


def _database_path() -> str:
    data_dir = os.environ.get(
        "GIGBID_DATA_DIR",
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data", "processed")),
    )
    os.makedirs(data_dir, exist_ok=True)
    return os.path.join(data_dir, "api_threads.sqlite3")


def _connect() -> sqlite3.Connection:
    connection = sqlite3.connect(_database_path(), timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS api_threads (
            thread_id TEXT PRIMARY KEY,
            job_id TEXT,
            persona_id TEXT,
            status TEXT NOT NULL,
            interrupt_payload TEXT,
            result TEXT,
            error TEXT,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    return connection


def save_thread(thread_id: str, **fields: Any) -> None:
    allowed = {"job_id", "persona_id", "status", "interrupt_payload", "result", "error"}
    values = {key: value for key, value in fields.items() if key in allowed}
    with closing(_connect()) as connection:
        with connection:
            existing = connection.execute(
                "SELECT thread_id FROM api_threads WHERE thread_id = ?", (thread_id,)
            ).fetchone()
            if existing:
                assignments = ", ".join(f"{key} = ?" for key in values)
                connection.execute(
                    f"UPDATE api_threads SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE thread_id = ?",
                    [
                        json.dumps(value, default=str)
                        if key in {"interrupt_payload", "result"}
                        else value
                        for key, value in values.items()
                    ]
                    + [thread_id],
                )
            else:
                columns = ["thread_id", *values.keys()]
                placeholders = ", ".join("?" for _ in columns)
                connection.execute(
                    f"INSERT INTO api_threads ({', '.join(columns)}) VALUES ({placeholders})",
                    [
                        thread_id,
                        *[
                            json.dumps(value, default=str)
                            if key in {"interrupt_payload", "result"}
                            else value
                            for key, value in values.items()
                        ],
                    ],
                )


def get_thread(thread_id: str) -> dict[str, Any] | None:
    with closing(_connect()) as connection:
        row = connection.execute(
            "SELECT * FROM api_threads WHERE thread_id = ?", (thread_id,)
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    for key in ("interrupt_payload", "result"):
        if result[key]:
            result[key] = json.loads(result[key])
    return result


def list_pending_threads() -> list[dict[str, Any]]:
    with closing(_connect()) as connection:
        rows = connection.execute(
            """
            SELECT thread_id, job_id, persona_id, status, interrupt_payload
            FROM api_threads WHERE status = 'awaiting_approval'
            ORDER BY updated_at DESC
            """
        ).fetchall()
    return [
        {
            **dict(row),
            "interrupt_payload": json.loads(row["interrupt_payload"])
            if row["interrupt_payload"]
            else None,
        }
        for row in rows
    ]


def list_threads() -> list[dict[str, Any]]:
    with closing(_connect()) as connection:
        rows = connection.execute(
            "SELECT * FROM api_threads ORDER BY updated_at DESC"
        ).fetchall()
    threads = []
    for row in rows:
        thread = dict(row)
        for key in ("interrupt_payload", "result"):
            if thread[key]:
                thread[key] = json.loads(thread[key])
        threads.append(thread)
    return threads
