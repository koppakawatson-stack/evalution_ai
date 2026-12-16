from src.orchestrator.rubric_12param import (
    PARAMETER_DEFINITIONS,
    build_12_parameter_evaluations,
    build_13_section_final_report,
)


def test_12_parameters_sum_to_100():
    assert len(PARAMETER_DEFINITIONS) == 12
    assert sum(p["max_marks"] for p in PARAMETER_DEFINITIONS) == 100.0


def test_12_param_not_verifiable_when_missing_perf_and_peers():
    manifest_files = [
        {"path": "README.md"},
        {"path": "src/api/main.py"},
        {"path": "tests/test_app.py"},
        {"path": "pyproject.toml"},
        {"path": "docker/Dockerfile"},
    ]
    findings = [
        {"category": "functionality", "status": "passed", "tool": "pytest", "file_path": "tests/test_app.py", "line_range": [1, 5]},
        {"category": "architecture_docs", "status": "passed", "tool": "manifest_analyzer"},
    ]
    evals = build_12_parameter_evaluations(
        findings=findings,
        manifest_files=manifest_files,
        could_run=True,
        could_not_run_reason=None,
        plagiarism_report=None,
    )
    assert len(evals) == 12
    perf = next(e for e in evals if e["parameter_name"].startswith("7."))
    assert perf["evaluation_status"] == "Not Verifiable"
    orig = next(e for e in evals if e["parameter_name"].startswith("11."))
    assert orig["evaluation_status"] == "Not Verifiable"


def test_13_section_report_escalates_security_hold():
    evals = build_12_parameter_evaluations(
        findings=[{"category": "security", "status": "failed", "explanation": "Hardcoded key", "evidence": "[REDACTED_SECRET]", "file_path": "config.py", "line_range": [2, 2]}],
        manifest_files=[{"path": "config.py"}],
        could_run=True,
        could_not_run_reason=None,
        plagiarism_report=None,
    )
    rep = build_13_section_final_report(
        student_id="s1",
        task_id="t1",
        submission_id="sub1",
        github_url="https://github.com/a/b",
        commit_hash="a" * 40,
        project_overview="Test",
        parameter_evaluations=evals,
        findings=[],
        has_critical_security_hold=True,
    )
    assert len(rep) == 13
    assert "HOLD FOR HUMAN REVIEW" in rep["13_final_recommendation"]
    assert rep["12_human_review_status"] == "Required"
