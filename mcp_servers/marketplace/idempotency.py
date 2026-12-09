import hashlib
import json
import os
import sqlite3
from collections.abc import Callable
from typing import Any


def _database_path() -> str:
    data_dir = os.environ.get(
        "GIGBID_DATA_DIR",
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data", "processed")),
    )
    os.makedirs(data_dir, exist_ok=True)
    return os.path.join(data_dir, "marketplace_writes.sqlite3")


def execute_idempotently(
    *,
    key: str,
    operation: str,
    user_id: str,
    request: dict[str, Any],
    execute: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """Persist successful marketplace writes and reject key reuse with different input."""
    if not key.strip():
        raise ValueError("An idempotency key is required for marketplace writes.")

    canonical_request = json.dumps(request, sort_keys=True, separators=(",", ":"), default=str)
    request_hash = hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()
    scoped_key = f"{user_id}:{operation}:{key}"

    with sqlite3.connect(_database_path(), timeout=30) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS marketplace_idempotency (
                idempotency_key TEXT PRIMARY KEY,
                operation TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                response_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            """
            SELECT operation, request_hash, response_json
            FROM marketplace_idempotency WHERE idempotency_key = ?
            """,
            (scoped_key,),
        ).fetchone()
        if existing:
            saved_operation, saved_hash, saved_response = existing
            if saved_operation != operation or saved_hash != request_hash:
                raise ValueError("Idempotency key was already used with a different request.")
            return json.loads(saved_response)

        result = execute()
        connection.execute(
            """
            INSERT INTO marketplace_idempotency
                (idempotency_key, operation, request_hash, response_json)
            VALUES (?, ?, ?, ?)
            """,
            (scoped_key, operation, request_hash, json.dumps(result, default=str)),
        )
        return result
