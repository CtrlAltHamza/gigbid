import os
import hashlib
import base64
import os
from typing import Any
from cryptography.fernet import Fernet, InvalidToken


def _cipher() -> Fernet:
    secret = os.environ.get("APP_SECRET_KEY")
    if not secret:
        raise RuntimeError("APP_SECRET_KEY must be configured before storing marketplace tokens.")
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())
    return Fernet(key)


def encrypt_token(plain_token: str) -> str:
    """Encrypt a marketplace token using authenticated Fernet encryption."""
    if not plain_token:
        return ""
    return _cipher().encrypt(plain_token.encode("utf-8")).decode("ascii")

def decrypt_token(encrypted_token: str) -> str:
    """Decrypt a marketplace token, rejecting tampered or incorrectly keyed values."""
    if not encrypted_token:
        return ""
    try:
        return _cipher().decrypt(encrypted_token.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Stored marketplace token failed authentication.") from exc

class UserStore:
    def __init__(self):
        self.users: dict[str, dict[str, Any]] = {
            "reviewer": {
                "username": "reviewer",
                "persona_id": "ai_engineer",
                "display_name": "Reviewer Account (Alex Rivera Persona)",
                "hourly_rate_usd": 65.0,
                "min_project_budget_usd": 400.0,
                "weekly_connects_budget": 80,
                "connected_marketplace": "gigsim",
                "autonomy_level": "draft_and_ask",
                "hourly_rate_floor": 75.0,
                "max_daily_connects": 40,
                "min_client_rating": 4.5,
                "auto_submit_confidence_threshold": 0.95,
            }
        }

    def get_user(self, username: str) -> dict[str, Any] | None:
        return self.users.get(username)

    def set_user(self, username: str, data: dict[str, Any]):
        self.users[username] = data

user_store = UserStore()

