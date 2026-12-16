"""Pure deterministic scoring engine.

Applies fixed rubric weights (20% per category) to verified tool findings.
Never uses an LLM to assign scores or authorize certificates (Non-Negotiable Rule 2).
Identical inputs are guaranteed to produce identical floating-point & rounded outputs.
"""

from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Any, List, Optional

DEFAULT_WEIGHTS: Dict[str, float] = {
    "functionality": 0.20,
    "code_quality": 0.20,
    "security": 0.20,
    "performance": 0.20,
    "architecture_docs": 0.20,
}

CATEGORIES = tuple(DEFAULT_WEIGHTS.keys())


def determine_score_band(score_total: float) -> str:
    """Maps numeric score [0, 100] to fixed rubric bands."""
    if score_total >= 90.0:
        return "Excellent"
    if score_total >= 75.0:
        return "Good"
    if score_total >= 60.0:
        return "Needs improvement"
    return "Not approved"


def classify_triage_queue(
    score_total: float,
    has_critical_security_hold: bool,
    findings: List[Dict[str, Any]],
    could_run: bool,
) -> str:
    """Assigns submission to reviewer triage queue: clear_pass, needs_review, or clear_fail."""
    has_manual_flag = any(f.get("status") == "needs_manual_review" for f in findings)
    if has_critical_security_hold or has_manual_flag or not could_run:
        return "needs_review"
    if score_total >= 75.0:
        return "clear_pass"
    if score_total < 60.0:
        return "clear_fail"
    return "needs_review"


def _round2(val: float) -> float:
    return float(Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _score_category(
    category: str,
    cat_findings: List[Dict[str, Any]],
    could_run: bool,
    rules: Optional[Dict[str, Any]] = None,
) -> float:
    """Deterministic category scoring function."""
    rules = rules or {}
    fail_penalty = float(rules.get("fail_penalty", 25.0))
    warn_penalty = float(rules.get("warn_penalty", 10.0))
    manual_penalty = float(rules.get("manual_penalty", 15.0))

    if category == "functionality":
        if not could_run:
            return 0.0
        test_passed = sum(1 for f in cat_findings if f.get("status") == "passed")
        test_failed = sum(1 for f in cat_findings if f.get("status") == "failed")
        test_warn = sum(1 for f in cat_findings if f.get("status") == "warning")
        total_tests = test_passed + test_failed + test_warn
        if total_tests == 0:
            return 50.0  # Partial baseline if no tests present without explicit failure
        base = (test_passed / total_tests) * 100.0
        base -= test_warn * 5.0
        return _round2(max(0.0, min(100.0, base)))

    score = 100.0
    for f in cat_findings:
        st = f.get("status")
        if st == "failed":
            # Security failures carry steeper penalty
            penalty = 35.0 if category == "security" else fail_penalty
            score -= penalty
        elif st == "warning":
            score -= warn_penalty
        elif st == "needs_manual_review":
            score -= manual_penalty

    return _round2(max(0.0, min(100.0, score)))


def calculate_report_scores(
    findings: List[Dict[str, Any]],
    weights: Optional[Dict[str, float]] = None,
    criteria_rules: Optional[Dict[str, Any]] = None,
    could_run: bool = True,
    could_not_run_reason: Optional[str] = None,
    rubric_version_tag: str = "v1.0.0",
    commit_hash: str = "",
    tool_versions: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Computes deterministic weighted report scores from verified findings."""
    active_weights = weights or DEFAULT_WEIGHTS
    # Verify weights sum to ~1.0
    weight_sum = sum(active_weights.get(c, 0.0) for c in CATEGORIES)
    if abs(weight_sum - 1.0) > 0.001:
        raise ValueError(f"Rubric category weights must sum to 1.0 (got {weight_sum})")

    grouped: Dict[str, List[Dict[str, Any]]] = {c: [] for c in CATEGORIES}
    for f in findings:
        # AI explanations NEVER affect numeric rubric scores (Rule 2)
        if f.get("tool") == "ai_explainer":
            continue
        cat = f.get("category")
        if cat in grouped:
            grouped[cat].append(f)

    category_scores: Dict[str, float] = {}
    weighted_total = 0.0

    for cat in CATEGORIES:
        cat_score = _score_category(
            cat,
            grouped[cat],
            could_run=could_run,
            rules=(criteria_rules or {}).get(cat),
        )
        category_scores[cat] = cat_score
        weighted_total += cat_score * active_weights[cat]

    score_total = _round2(max(0.0, min(100.0, weighted_total)))

    # Critical security hold check: any high/certain failed security finding
    has_critical_security_hold = any(
        f.get("category") == "security"
        and f.get("status") == "failed"
        and f.get("confidence") in ("high", "certain")
        for f in findings
    )

    score_band = determine_score_band(score_total)
    triage_queue = classify_triage_queue(
        score_total=score_total,
        has_critical_security_hold=has_critical_security_hold,
        findings=findings,
        could_run=could_run,
    )

    summary_parts = [
        f"Overall Score: {score_total:.2f}/100 ({score_band}).",
        f"Rubric: {rubric_version_tag}.",
    ]
    if not could_run:
        summary_parts.append(f"Project could not run: {could_not_run_reason or 'Execution error'}.")
    if has_critical_security_hold:
        summary_parts.append("HOLD: Critical security finding requires human reviewer clearance.")

    return {
        "rubric_version": rubric_version_tag,
        "commit_hash": commit_hash,
        "tool_versions": tool_versions or {},
        "score_total": score_total,
        "category_scores": category_scores,
        "score_band": score_band,
        "has_critical_security_hold": has_critical_security_hold,
        "triage_queue": triage_queue,
        "could_run": could_run,
        "could_not_run_reason": could_not_run_reason,
        "summary": " ".join(summary_parts),
    }
