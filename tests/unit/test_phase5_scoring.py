import pytest
from src.orchestrator.scoring_engine import (
    determine_score_band,
    calculate_report_scores,
    DEFAULT_WEIGHTS,
)


@pytest.mark.parametrize(
    "score,expected_band",
    [
        (100.0, "Excellent"),
        (90.0, "Excellent"),
        (89.99, "Good"),
        (75.0, "Good"),
        (74.99, "Needs improvement"),
        (60.0, "Needs improvement"),
        (59.99, "Not approved"),
        (59.0, "Not approved"),
        (0.0, "Not approved"),
    ],
)
def test_score_band_boundaries(score, expected_band):
    assert determine_score_band(score) == expected_band


def test_deterministic_identical_inputs():
    findings = [
        {"category": "functionality", "status": "passed", "confidence": "certain"},
        {"category": "functionality", "status": "passed", "confidence": "certain"},
        {"category": "code_quality", "status": "warning", "confidence": "high"},
        {"category": "architecture_docs", "status": "passed", "confidence": "certain"},
    ]
    res1 = calculate_report_scores(findings, commit_hash="abc123", rubric_version_tag="v1.0.0")
    res2 = calculate_report_scores(findings, commit_hash="abc123", rubric_version_tag="v1.0.0")

    assert res1 == res2
    # Functionality=100, Code Quality=90, Security=100, Performance=100, Arch=100 -> 98.0
    assert res1["score_total"] == 98.0
    assert res1["score_band"] == "Excellent"
    assert res1["triage_queue"] == "clear_pass"


def test_critical_security_hold_overrides_high_score():
    findings = [
        {"category": "functionality", "status": "passed", "confidence": "certain"},
        {"category": "security", "status": "failed", "confidence": "high"},
    ]
    res = calculate_report_scores(findings, commit_hash="def456")
    # Security=65 -> weighted total = (100*0.8 + 65*0.2) = 93.0 (Excellent), YET hold must trigger!
    assert res["score_total"] == 93.0
    assert res["has_critical_security_hold"] is True
    assert res["triage_queue"] == "needs_review"


def test_could_not_run_scores_functionality_zero():
    res = calculate_report_scores(
        findings=[],
        could_run=False,
        could_not_run_reason="SyntaxError in main.py",
    )
    assert res["category_scores"]["functionality"] == 0.0
    assert res["could_run"] is False
    assert res["triage_queue"] == "needs_review"


def test_weights_must_sum_to_one():
    with pytest.raises(ValueError):
        calculate_report_scores(findings=[], weights={"functionality": 0.5, "code_quality": 0.1, "security": 0.1, "performance": 0.1, "architecture_docs": 0.1})
