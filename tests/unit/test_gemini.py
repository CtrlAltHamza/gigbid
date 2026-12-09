import json

from pydantic import BaseModel

from agent.llm import gemini


class SampleResponse(BaseModel):
    message: str


def test_generate_json_requests_schema_and_uses_current_default_model(monkeypatch):
    request = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "candidates": [{
                    "content": {
                        "parts": [{"text": json.dumps({"message": "ok"})}],
                    },
                }],
            }

    class FakeClient:
        def __init__(self, timeout):
            assert timeout == 45.0

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def post(self, url, headers, json):
            request.update(url=url, headers=headers, payload=json)
            return FakeResponse()

    monkeypatch.setattr(gemini.httpx, "Client", FakeClient)
    monkeypatch.setenv("GEMINI_API_KEY", "unit-test-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)

    result = gemini.generate_json("system", "user", SampleResponse)

    assert result.message == "ok"
    assert request["url"].endswith("/models/gemini-3.5-flash-lite:generateContent")
    assert request["headers"]["x-goog-api-key"] == "unit-test-key"
    assert request["payload"]["generationConfig"]["responseJsonSchema"] == (
        SampleResponse.model_json_schema()
    )
