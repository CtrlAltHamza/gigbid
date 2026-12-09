import json
import os
from typing import TypeVar
from urllib.parse import quote

import httpx
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


def _provider() -> str:
    provider = os.environ.get("LLM_PROVIDER", "offline").lower()
    if provider not in {"offline", "gemini"}:
        raise ValueError(f"Unsupported LLM_PROVIDER: {provider}")
    return provider


def gemini_enabled() -> bool:
    return _provider() == "gemini"


def generate_json(system_prompt: str, user_prompt: str, response_model: type[T]) -> T:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("LLM_PROVIDER=gemini requires GEMINI_API_KEY.")

    model = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{quote(model, safe='')}:generateContent"
    )
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseJsonSchema": response_model.model_json_schema(),
        },
    }

    with httpx.Client(timeout=45.0) as client:
        response = client.post(
            url,
            headers={"x-goog-api-key": api_key},
            json=payload,
        )
    response.raise_for_status()
    body = response.json()
    candidates = body.get("candidates", [])
    if not candidates:
        raise ValueError("Gemini returned no candidate response.")
    parts = candidates[0].get("content", {}).get("parts", [])
    response_text = "".join(part.get("text", "") for part in parts)
    if not response_text:
        raise ValueError("Gemini returned an empty structured response.")
    try:
        return response_model.model_validate(json.loads(response_text))
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValueError("Gemini returned JSON that did not match the requested schema.") from exc
