from evals.runners.multi_agent_comparison import _summarize


def test_comparison_metrics_use_scam_negatives_and_actual_bid_predictions():
    examples = [
        {"gold_decision": "bid", "is_scam": False, "gold_evidence_ids": []},
        {"gold_decision": "skip", "is_scam": False, "gold_evidence_ids": []},
        {"gold_decision": "skip", "is_scam": False, "gold_evidence_ids": []},
        {"gold_decision": "skip", "is_scam": False, "gold_evidence_ids": []},
    ]
    predictions = [
        {
            "decision": {"action": "bid"},
            "risk_report": {"is_scam": False},
            "claim_verification": {"can_submit": True},
            "compliance_verdict": {"compliant": True},
        },
        {
            "decision": {"action": "skip"},
            "risk_report": {"is_scam": True},
        },
        {
            "decision": {"action": "watch"},
            "risk_report": {"is_scam": False},
            "claim_verification": {"can_submit": False},
            "compliance_verdict": {"compliant": False},
        },
        {
            "decision": {"action": "skip"},
            "risk_report": {"is_scam": False},
        },
    ]

    metrics = _summarize(examples, predictions, [0.1] * 4)

    assert metrics["scam_false_positive_rate"] == 0.25
    assert metrics["grounded_compliant_bid_rate"] == 1.0
