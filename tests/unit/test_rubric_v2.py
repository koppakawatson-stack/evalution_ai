import json
import uuid
import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from src.database.session import Base, get_db
from src.database.models import RubricVersion, Task, Submission, Job, Report
from src.api.main import app
from src.orchestrator.rubric_v2 import (
    RUBRIC_V2_PARAMETERS,
    CODE_QUALITY_SUBPARAMETERS,
    RubricV2EvaluationSchema,
    calculate_rubric_v2_evaluation,
)
from src.orchestrator.pipeline import run_evaluation_job
from src.orchestrator.scoring_engine import DEFAULT_WEIGHTS
from src.ai_service.llm_client import AIExplanationService


def test_rubric_v2_weights_and_subparameters_sum():
    assert len(RUBRIC_V2_PARAMETERS) == 10
    assert sum(p["max_score"] for p in RUBRIC_V2_PARAMETERS) == 100.0
    assert len(CODE_QUALITY_SUBPARAMETERS) == 4
    assert sum(s["max_score"] for s in CODE_QUALITY_SUBPARAMETERS) == 20.0


def test_rubric_v2_rejects_out_of_range_and_extra_parameters():
    valid_payload = calculate_rubric_v2_evaluation(
        findings=[{"category": "functionality", "status": "passed", "tool": "pytest"}],
        manifest_files=[{"path": "README.md"}, {"path": "src/main.py"}, {"path": "tests/test_main.py"}],
        could_run=True,
        could_not_run_reason=None,
        plagiarism_report={"flagged": False, "max_similarity": 0.05},
        readme_quality_lines=10,
    )["final_report"]

    # Valid contract passes
    schema = RubricV2EvaluationSchema.model_validate(valid_payload)
    assert schema.total_parameters == 10
    assert len(schema.parameters[2].sub_parameters) == 4

    # Parameter 6 (Performance) has no runtime benchmarks -> NOT_VERIFIABLE + human review
    perf = schema.parameters[5]
    assert perf.id == 6
    assert perf.status == "NOT_VERIFIABLE"
    assert perf.human_review_required is True

    # Reject out-of-range score
    bad_score = json.loads(json.dumps(valid_payload))
    bad_score["parameters"][0]["score"] = 99.0
    with pytest.raises(ValidationError):
        RubricV2EvaluationSchema.model_validate(bad_score)

    # Reject mismatched Code Quality sub-parameter sum
    bad_sub_sum = json.loads(json.dumps(valid_payload))
    bad_sub_sum["parameters"][2]["sub_parameters"][0]["score"] = 0.0
    with pytest.raises(ValidationError):
        RubricV2EvaluationSchema.model_validate(bad_sub_sum)

    # Reject extra parameter (e.g. old 12-parameter attempt)
    extra_param = json.loads(json.dumps(valid_payload))
    extra_param["parameters"].append({"id": 11, "name": "Extra", "score": 0, "max_score": 5, "status": "FAIL", "confidence": "LOW"})
    with pytest.raises(ValidationError):
        RubricV2EvaluationSchema.model_validate(extra_param)

    # Reject LLM attempting certificate approval
    cert_override = json.loads(json.dumps(valid_payload))
    cert_override["certificate_eligible"] = True
    with pytest.raises(ValidationError):
        RubricV2EvaluationSchema.model_validate(cert_override)


def test_llm_rubric_v2_response_validation(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    baseline = calculate_rubric_v2_evaluation(
        findings=[{"category": "functionality", "status": "passed", "tool": "pytest"}],
        manifest_files=[{"path": "README.md"}, {"path": "main.py"}],
        could_run=True,
        could_not_run_reason=None,
        plagiarism_report=None,
    )["final_report"]

    # Mock LLM returning valid v2.0 JSON (even if trying to set certificate_eligible=True, client forces False)
    class FakeResp:
        status_code = 200

        def __init__(self, body):
            self._body = body

        def json(self):
            return {"message": {"content": json.dumps(self._body)}}

    class ValidFakeClient:
        def post(self, *args, **kwargs):
            return FakeResp(baseline)

    svc = AIExplanationService(http_client=ValidFakeClient())
    parsed = svc.evaluate_rubric_v2(
        tool_summary="1 passed",
        retrieved_chunks=[],
        manifest_files=[{"path": "README.md"}, {"path": "main.py"}],
    )
    assert parsed is not None
    assert parsed.total_parameters == 10
    assert len(parsed.parameters[2].sub_parameters) == 4
    assert parsed.certificate_eligible is False

    # Invalid 12-parameter LLM JSON must be safely rejected (returns None)
    class InvalidFakeClient:
        def post(self, *args, **kwargs):
            return FakeResp({"evaluation_version": "1.0", "total_parameters": 12, "parameters": []})

    svc_bad = AIExplanationService(http_client=InvalidFakeClient())
    assert svc_bad.evaluate_rubric_v2("summary", [], [{"path": "main.py"}]) is None


def test_historical_v1_report_preserved_alongside_new_v2_reports():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = Session()

    r_v1 = RubricVersion(
        id=uuid.uuid4(),
        version_tag="v1.0.0",
        title="Legacy Rubric v1.0",
        weights_json=DEFAULT_WEIGHTS,
        criteria_rules_json={},
        is_active=False,
    )
    r_v2 = RubricVersion(
        id=uuid.uuid4(),
        version_tag="v2.0.0",
        title="Rubric v2.0",
        weights_json=DEFAULT_WEIGHTS,
        criteria_rules_json={},
        is_active=True,
    )
    db.add_all([r_v1, r_v2])
    db.flush()

    t_v2 = Task(
        id="task-v2",
        title="Task v2",
        description="desc",
        rubric_version_id=r_v2.id,
        allowed_languages=["Python"],
    )
    db.add(t_v2)
    db.flush()

    # Historical v1.0 submission + job + report (12 params)
    sub_v1 = Submission(
        student_id="hist-student",
        task_id="task-v2",
        github_url="https://github.com/samples/perfect-repo",
        repository_owner="samples",
        repository_name="perfect-repo",
        branch="main",
        commit_hash="a" * 40,
    )
    db.add(sub_v1)
    db.flush()
    job_v1 = Job(submission_id=sub_v1.id, commit_hash="a" * 40, state="Completed")
    db.add(job_v1)
    db.flush()
    historical_12 = [{"parameter_name": f"{i}. Param", "max_marks": 8.0, "marks_awarded": 8.0, "evaluation_status": "Pass"} for i in range(1, 13)]
    rep_v1 = Report(
        job_id=job_v1.id,
        rubric_version_id=r_v1.id,
        commit_hash="a" * 40,
        tool_versions_json={"pytest": "8.2.2"},
        score_total=96.0,
        category_scores_json={"functionality": 100.0},
        score_band="Excellent",
        parameter_evaluations_json=historical_12,
        final_report_json={"13_final_recommendation": "Historical v1.0"},
        summary="Historical v1.0 report",
    )
    db.add(rep_v1)

    # New v2.0 submission + job
    sub_v2 = Submission(
        student_id="hist-student",
        task_id="task-v2",
        github_url="https://github.com/samples/perfect-repo",
        repository_owner="samples",
        repository_name="perfect-repo",
        branch="main",
        commit_hash="b" * 40,
    )
    db.add(sub_v2)
    db.flush()
    job_v2 = Job(submission_id=sub_v2.id, commit_hash="b" * 40, state="PENDING")
    db.add(job_v2)
    db.commit()

    run_evaluation_job(str(job_v2.id), db=db)

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    headers = {"X-Student-Id": "hist-student", "X-User-Role": "student"}

    # Historical v1.0 report remains untouched with 12 params
    old_resp = client.get(f"/api/v1/reports/{job_v1.id}", headers=headers).json()
    assert old_resp["evaluation_version"] == "1.0"
    assert len(old_resp["parameter_evaluations"]) == 12
    assert old_resp["score_total"] == 96.0

    # New v2.0 report uses 10 main params + 4 sub-params
    new_resp = client.get(f"/api/v1/reports/{job_v2.id}", headers=headers).json()
    assert new_resp["evaluation_version"] == "2.0"
    assert len(new_resp["parameter_evaluations"]) == 10
    assert len(new_resp["parameter_evaluations"][2]["sub_parameters"]) == 4

    app.dependency_overrides.clear()
    db.close()


def test_optional_problem_statement_matching():
    """Provided problem_statement feeds Parameter 1 matching and prompt fencing cleanly."""
    from src.ai_service.prompt_templates import build_rubric_v2_evaluation_prompt

    manifest = [{"path": "README.md"}, {"path": "src/calculator.py"}, {"path": "tests/test_calculator.py"}]
    findings = [
        {
            "criterion": "unit-tests",
            "category": "functionality",
            "status": "passed",
            "explanation": "Calculator addition tests passed",
            "evidence": "2 passed",
            "file_path": "tests/test_calculator.py",
            "line_range": [1, 10],
            "confidence": "high",
            "recommended_action": "None",
            "tool": "pytest",
            "tool_version": "8.2.2",
        }
    ]
    matched_res = calculate_rubric_v2_evaluation(
        findings=findings,
        manifest_files=manifest,
        could_run=True,
        could_not_run_reason=None,
        plagiarism_report={"flagged": False, "max_similarity": 0.05, "matches": []},
        problem_statement="Implement a Python calculator module with automated unit tests.",
    )
    p1_match = matched_res["parameter_evaluations"][0]
    assert p1_match["score"] == 8.0
    assert any("Submitted Problem Statement" in ev for ev in p1_match["evidence"])

    mismatch_res = calculate_rubric_v2_evaluation(
        findings=findings,
        manifest_files=manifest,
        could_run=True,
        could_not_run_reason=None,
        plagiarism_report={"flagged": False, "max_similarity": 0.05, "matches": []},
        problem_statement="Kubernetes blockchain telemetry orchestrator in Rust",
    )
    p1_miss = mismatch_res["parameter_evaluations"][0]
    assert p1_miss["score"] <= 4.0
    assert p1_miss["human_review_required"] is True

    prompt = build_rubric_v2_evaluation_prompt(
        "tests passed",
        ["README.md"],
        [],
        problem_statement="Build a Python calculator",
    )
    assert "<<<UNTRUSTED_PROBLEM_STATEMENT>>>" in prompt
    assert "Build a Python calculator" in prompt
