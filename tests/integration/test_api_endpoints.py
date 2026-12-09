import pytest
from fastapi.testclient import TestClient
from apps.api.main import app

client = TestClient(app)

def test_api_health():
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "healthy"

def test_api_auth_and_personas():
    res = client.get("/api/auth/personas")
    assert res.status_code == 200
    personas = res.json()
    assert len(personas) == 3
    assert any(p["persona_id"] == "ai_engineer" for p in personas)

    login_res = client.post("/api/auth/login", json={"username": "reviewer", "persona_id": "ai_engineer"})
    assert login_res.status_code == 200
    assert login_res.json()["username"] == "reviewer"

def test_api_jobs_inbox_and_detail():
    res = client.get("/api/jobs")
    assert res.status_code == 200
    jobs = res.json()
    assert len(jobs) > 0
    assert "fit_score" in jobs[0]
    assert "recommended_action" in jobs[0]

    job_id = jobs[0]["job_id"]
    detail_res = client.get(f"/api/jobs/{job_id}")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert "requirement_matrix" in detail
    assert "pricing_quote" in detail
    assert "client_payment_verified" in detail
    assert detail["pricing_quote"]["recommended_bid_usd"] > 0

    zero_budget_job = next((job for job in jobs if job["budget_max"] <= 0), None)
    if zero_budget_job:
        zero_budget_detail = client.get(f"/api/jobs/{zero_budget_job['job_id']}")
        assert zero_budget_detail.status_code == 200
        assert zero_budget_detail.json()["pricing_quote"] is None

def test_api_approvals_and_proposals():
    pending_res = client.get("/api/approvals/pending")
    assert pending_res.status_code == 200
    assert isinstance(pending_res.json(), list)

    props_res = client.get("/api/proposals")
    assert props_res.status_code == 200
    assert isinstance(props_res.json(), list)

def test_api_analytics_and_settings_memory():
    analytics_res = client.get("/api/analytics")
    assert analytics_res.status_code == 200
    data = analytics_res.json()
    assert data["data_source"] == "in-process GigSim proposal records"
    assert "connects_roi" in data
    assert data["total_revenue_usd"] is None

    memory_res = client.get("/api/settings/memory")
    assert memory_res.status_code == 200
    mem_data = memory_res.json()
    assert "style_memory_rules" in mem_data
    assert len(mem_data["style_memory_rules"]) > 0

def test_proposal_generation_and_approval_contract():
    job = client.get("/api/jobs").json()[0]
    generated = client.post(
        "/api/proposals/generate",
        json={"job_id": job["job_id"], "persona_id": "ai_engineer"},
    )
    assert generated.status_code == 200
    proposal = generated.json()
    assert proposal["status"] == "drafted"
    assert proposal["draft_content"]

    resumed = client.post(
        f"/api/approvals/{proposal['id']}/resume",
        json={"thread_id": proposal["id"], "action": "approve"},
    )
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "completed"


def test_proposal_generation_rejects_unverified_draft(monkeypatch):
    class Snapshot:
        next = ()
        values = {
            "decision": {"action": "bid"},
            "claim_verification": {"can_submit": False},
        }

    class Graph:
        def invoke(self, *_args, **_kwargs):
            return {}

        def get_state(self, *_args, **_kwargs):
            return Snapshot()

    monkeypatch.setattr(
        "apps.api.routers.proposals.get_api_bid_graph",
        lambda: Graph(),
    )
    job = client.get("/api/jobs").json()[0]
    response = client.post(
        "/api/proposals/generate",
        json={"job_id": job["job_id"], "persona_id": "ai_engineer"},
    )
    assert response.status_code == 422
    assert "not sufficiently grounded" in response.json()["detail"]

