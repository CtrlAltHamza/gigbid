import pytest
import json
from rag.ingest.loaders import load_persona_corpus, reindex_incremental
from rag.retriever import GigBidRetriever
from rag.verify import split_into_claims, check_claim_support, verify_claims
import rag.verify as verify_module
from rag.verify import ClaimAssessment, ClaimAssessmentBatch


def test_claim_assessment_rejects_noncanonical_status():
    with pytest.raises(ValueError):
        ClaimAssessment(
            claim="I built a dashboard.",
            status="entailed",
            confidence=1.0,
            rationale="The supplied evidence entails the claim.",
        )


def test_ingestion_corpus_load():
    chunks = load_persona_corpus("ai_engineer")
    assert len(chunks) >= 50
    types = {c.metadata["type"] for c in chunks}
    assert "case_study" in types
    assert "cv" in types
    assert "past_proposal" in types
    assert "client_review" in types

def test_rag_variants_execution():
    retriever_v0 = GigBidRetriever(variant="v0_naive", persona_id="ai_engineer")
    res_v0 = retriever_v0.retrieve_evidence("customer churn prediction", k=3)
    assert len(res_v0) == 3

    retriever_v2 = GigBidRetriever(variant="v2_hybrid", persona_id="ai_engineer")
    res_v2 = retriever_v2.retrieve_evidence("customer churn prediction", k=3)
    assert len(res_v2) == 3

    retriever_v8 = GigBidRetriever(variant="v8_corrective", persona_id="ai_engineer")
    res_v8 = retriever_v8.retrieve_evidence("customer churn prediction", k=3)
    assert len(res_v8) == 3
    assert "corrective_decision" in res_v8[0]

def test_claim_verification_filtering():
    retriever = GigBidRetriever(variant="v2_hybrid", persona_id="ai_engineer")
    evidence = retriever.retrieve_evidence("scikit-learn classification", k=3)

    # Draft with 1 supported claim and 1 ungrounded hallucinated claim
    draft = "In my past project CS-AI-01, I built a customer churn model using scikit-learn. I also won an Olympic gold medal in rocket engineering."
    result = verify_claims(draft, evidence)

    assert result["total_claims"] == 2
    assert result["unsupported_count"] >= 1
    assert result["unsupported_rate_before"] > 0.0
    assert result["unsupported_rate_after"] is None
    assert result["can_submit"] is False
    assert "Olympic gold medal" not in result["verified_draft"]


def test_gemini_verification_uses_reviewed_threshold_without_cloud_call(
    tmp_path,
    monkeypatch,
):
    calibration_file = tmp_path / "calibration.json"
    calibration_file.write_text(
        json.dumps({
            "status": "calibrated_threshold",
            "acceptance_threshold": 0.9,
        }),
        encoding="utf-8",
    )
    claim = "I built a customer churn model."
    assessment = ClaimAssessmentBatch(claims=[
        ClaimAssessment(
            claim=claim,
            status="supported",
            confidence=0.8,
            supporting_evidence_id="evidence-1",
            rationale="The supplied evidence supports this claim.",
        ),
    ])
    monkeypatch.setenv("GEMINI_VERIFIER_CALIBRATION_FILE", str(calibration_file))
    monkeypatch.setattr(verify_module, "gemini_enabled", lambda: True)
    monkeypatch.setattr(
        verify_module,
        "generate_json",
        lambda *args, **kwargs: assessment,
    )

    result = verify_claims(
        claim,
        [{"evidence_id": "evidence-1", "text": "Customer churn model project."}],
    )

    assert result["verification_method"] == "gemini_llm_entailment"
    assert result["acceptance_threshold"] == 0.9
    assert result["threshold_source"] == "reviewed_dataset_threshold"
    assert result["claims"][0]["status"] == "partly_supported"
    assert result["verified_draft"] == ""


def test_calibration_threshold_rejects_invalid_report(monkeypatch, tmp_path):
    calibration_file = tmp_path / "calibration.json"
    calibration_file.write_text(
        json.dumps({
            "status": "calibrated_threshold",
            "acceptance_threshold": 1.1,
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("GEMINI_VERIFIER_CALIBRATION_FILE", str(calibration_file))
    monkeypatch.setattr(verify_module, "gemini_enabled", lambda: True)

    with pytest.raises(ValueError, match="between 0 and 1"):
        verify_claims("I built a customer churn model.", [])


def test_incremental_reindexing():
    new_item = {
        "id": "new-case-study-99",
        "title": "Autonomous Agentic RAG Optimization",
        "text": "Engineered real-time LangGraph multi-agent RAG system with sub-100ms latency.",
        "skills": ["LangGraph", "Python"]
    }
    chunk = reindex_incremental(new_item, persona_id="ai_engineer")
    assert chunk.chunk_id == "new-case-study-99"

