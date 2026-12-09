from fastapi import APIRouter, HTTPException
from typing import Any
from agent.nodes.risk_assessor import risk_assessor_node
from mcp_servers.marketplace.server import search_jobs_tool, get_job_tool
from mcp_servers.marketplace.server import engine

router = APIRouter(prefix="/api/jobs", tags=["jobs"])

@router.get("")
def get_jobs(query: str = "", category: str | None = None, limit: int = 30, persona_id: str = "ai_engineer"):
    """Returns ranked jobs with computed fit scores and risk badges formatted for the UI."""
    raw_jobs = search_jobs_tool(query=query, category=category, limit=limit)

    ranked_jobs = []
    persona_core_skills = {
        "ai_engineer": {"python", "fastapi", "langgraph", "docker", "llm", "rag", "pytorch", "nlp", "machine-learning"},
        "fullstack_dev": {"react", "next.js", "node.js", "postgresql", "docker", "typescript", "tailwind", "rest"},
        "data_analyst": {"sql", "dbt", "python", "pandas", "tableau", "bigquery", "statistics", "snowflake"}
    }.get(persona_id, {"python", "fastapi", "docker"})

    for j in raw_jobs:
        raw_job = dict(j)
        job_id = j.get("job_id") or j.get("id") or "job-unknown"
        title = j.get("title", "Untitled Opportunity")
        desc = j.get("description", "")
        skills = j.get("required_skills") or j.get("skills") or ["Python"]
        warning_signals = j.get("warning_signals") or j.get("red_flags") or []
        budget = j.get("budget", {}) if isinstance(j.get("budget"), dict) else {}
        b_min = float(budget.get("min", 500))
        b_max = float(budget.get("max", 1500))
        b_type = budget.get("type", "fixed")

        risk_report = risk_assessor_node({"job": raw_job})["risk_report"]
        is_scam = risk_report["is_scam"]
        risk_score = risk_report["score"]
        risk_level = "scam" if is_scam else ("medium" if risk_score >= 0.4 else "safe")

        job_skill_set = {s.lower() for s in skills}
        overlap = len(job_skill_set.intersection(persona_core_skills))
        fit_score = round(100 * overlap / len(job_skill_set)) if job_skill_set else 0

        status = "scam_blocked" if is_scam else "new"
        client_record = engine.get_client(j.get("client_id", ""))
        client_label = client_record.name if client_record else f"Client {j.get('client_id', 'unknown')}"

        ranked_jobs.append({
            "id": job_id,
            "job_id": job_id,
            "title": title,
            "client": client_label,
            "platform": "GigSim",
            "budget_type": b_type,
            "budget_min": b_min,
            "budget_max": b_max,
            "hourly_rate": b_min if b_type == "hourly" else None,
            "fit_score": fit_score,
            "risk_level": risk_level,
            "scam_score": risk_score,
            "scam_reasoning": risk_report["explanation"] if risk_report["flags"] else None,
            "red_flags": warning_signals,
            "status": status,
            "recommended_action": "skip" if is_scam else ("bid" if fit_score >= 70 else "watch"),
            "description": desc,
            "deliverables": j.get("deliverables", []),
            "scope": desc,
            "skills": skills,
            "pricing_rationale": "No personalized price quote has been run for this job yet.",
            "requirement_matches": [],
            "created_at": j.get("posted_at", ""),
            "connects_cost": int(j.get("connects_cost", 16))
        })

    # Rank by fit score descending
    ranked_jobs.sort(key=lambda x: x["fit_score"], reverse=True)
    return ranked_jobs


@router.post("/scout")
def scout_jobs(query: str = "", limit: int = 30, persona_id: str = "ai_engineer"):
    jobs = get_jobs(query=query, limit=limit, persona_id=persona_id)
    return {"status": "completed", "new_jobs": len(jobs), "scanned_jobs": len(jobs)}

@router.get("/{job_id}")
def get_job_detail(job_id: str, persona_id: str = "ai_engineer"):
    """
    Returns full job detail with:
    - JobSpec
    - Risk report
    - Requirement-to-evidence matrix
    - Pricing rationale
    """
    job = get_job_tool(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    title = job.get("title", "Project Specification")
    desc = job.get("description", "")
    skills = job.get("required_skills") or ["Python"]
    warning_signals = job.get("warning_signals", [])
    budget = job.get("budget", {}) if isinstance(job.get("budget"), dict) else {}
    b_min = float(budget.get("min", 500))
    b_max = float(budget.get("max", 1500))

    risk_report = risk_assessor_node({"job": job})["risk_report"]
    is_scam = risk_report["is_scam"]
    scam_score = risk_report["score"]
    risk_level = "scam" if is_scam else ("medium" if scam_score >= 0.4 else "safe")
    warning_signals = list(dict.fromkeys([*warning_signals, *risk_report["flags"]]))

    # Retrieve real grounded evidence for the single inspected job
    from rag.retriever import GigBidRetriever
    retriever = GigBidRetriever(persona_id=persona_id)
    raw_evidence = retriever.retrieve_evidence(f"{title} {' '.join(skills)}", k=3)

    req_matrix = []
    for ev_item in raw_evidence[:3]:
        req_matrix.append({
            "requirement": "Relevant portfolio evidence",
            "evidence_id": ev_item.get("chunk_id") or ev_item.get("evidence_id"),
            "evidence_title": ev_item.get("metadata", {}).get("title"),
            "similarity_score": round(float(ev_item["score"]), 2) if "score" in ev_item else None,
            "key_quote": ev_item.get("text", "")[:150]
        })

    from agent.nodes.pricing import pricing_node
    price_quote = (
        pricing_node({
            "job": job,
            "job_spec": {"budget_min": b_min, "budget_max": b_max},
        })["price_quote"]
        if max(b_min, b_max) > 0
        else None
    )
    client = engine.get_client(job.get("client_id", ""))

    return {
        "job_id": job_id,
        "id": job_id,
        "client_payment_verified": client.payment_verified if client else None,
        "job_spec": {
            "title": title,
            "description": desc,
            "required_skills": skills,
            "skills": skills,
            "budget": budget,
            "deliverables": job.get("deliverables", [])
        },
        "risk_report": {
            "scam_score": scam_score,
            "risk_level": risk_level,
            "warning_signals": warning_signals,
            "explanation": risk_report["explanation"],
            "recommendation": (
                "Reject bidding based on the detected marketplace risk rules."
                if is_scam
                else "Review the listing carefully; deterministic warning signals were detected."
                if risk_level == "medium"
                else "No blocking deterministic risk rule was triggered; review the listing before bidding."
            )
        },
        "requirement_matrix": req_matrix,
        "pricing_quote": price_quote
    }
