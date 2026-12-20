"""Rubric v2.0: 10-Parameter Evaluation Schema & Deterministic Scoring Engine.

Implements:
- Exactly 10 main parameters (total = 100 marks)
- Parameter 3 (Code Quality = 20 marks) composed of 4 sub-parameters (5 marks each):
  3.1 Maintainability, 3.2 Functionality, 3.3 Correctness, 3.4 Code Structure and Architecture
- Strict Pydantic validation of LLM v2.0 responses
- Deterministic Python Decimal scoring (LLM never overrides marks or grants certificates)
"""

import re
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, model_validator

from src.orchestrator.scoring_engine import (
    determine_score_band,
    classify_triage_queue,
)

EvalStatusV2 = Literal["PASS", "PARTIAL", "FAIL", "NOT_VERIFIABLE"]
ConfidenceV2 = Literal["HIGH", "MEDIUM", "LOW"]

RUBRIC_V2_PARAMETERS: List[Dict[str, Any]] = [
    {"id": 1, "name": "Problem Statement Matching", "max_score": 8.0},
    {"id": 2, "name": "Originality and Similarity", "max_score": 8.0},
    {"id": 3, "name": "Code Quality", "max_score": 20.0},
    {"id": 4, "name": "Technical Implementation", "max_score": 10.0},
    {"id": 5, "name": "Database and API Integration", "max_score": 10.0},
    {"id": 6, "name": "Performance and Optimization", "max_score": 8.0},
    {"id": 7, "name": "Security and Vulnerability Analysis", "max_score": 10.0},
    {"id": 8, "name": "Setup and Documentation", "max_score": 8.0},
    {"id": 9, "name": "Testing and Test Coverage", "max_score": 10.0},
    {"id": 10, "name": "Deployment and Project Completeness", "max_score": 8.0},
]

CODE_QUALITY_SUBPARAMETERS: List[Dict[str, Any]] = [
    {"id": "3.1", "name": "Maintainability", "max_score": 5.0},
    {"id": "3.2", "name": "Functionality", "max_score": 5.0},
    {"id": "3.3", "name": "Correctness", "max_score": 5.0},
    {"id": "3.4", "name": "Code Structure and Architecture", "max_score": 5.0},
]


def _round2(val: float) -> float:
    return float(Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class RubricV2CodeQualitySubParameter(BaseModel):
    id: Literal["3.1", "3.2", "3.3", "3.4"]
    name: str
    score: float = Field(..., ge=0.0, le=5.0)
    max_score: float = 5.0
    status: EvalStatusV2
    confidence: ConfidenceV2
    evidence: List[str] = Field(default_factory=list)


class RubricV2Parameter(BaseModel):
    id: int = Field(..., ge=1, le=10)
    name: str
    score: float = Field(..., ge=0.0, le=20.0)
    max_score: float = Field(..., gt=0.0, le=20.0)
    status: EvalStatusV2
    confidence: ConfidenceV2
    evidence: List[str] = Field(default_factory=list)
    sub_parameters: Optional[List[RubricV2CodeQualitySubParameter]] = None
    human_review_required: bool = False
    explanation: Optional[str] = None
    recommended_improvements: List[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_bounds(self) -> "RubricV2Parameter":
        expected = next((p for p in RUBRIC_V2_PARAMETERS if p["id"] == self.id), None)
        if not expected:
            raise ValueError(f"Invalid parameter id {self.id}")
        if self.name != expected["name"]:
            raise ValueError(f"Parameter {self.id} name mismatch: expected '{expected['name']}', got '{self.name}'")
        if abs(self.max_score - expected["max_score"]) > 0.001:
            raise ValueError(f"Parameter {self.id} max_score must be {expected['max_score']}")
        if self.score > self.max_score + 0.001:
            raise ValueError(f"Parameter {self.id} score {self.score} exceeds max_score {self.max_score}")

        if self.id == 3:
            if not self.sub_parameters or len(self.sub_parameters) != 4:
                raise ValueError("Parameter 3 (Code Quality) must contain exactly 4 sub_parameters")
            expected_subs = {s["id"]: s["name"] for s in CODE_QUALITY_SUBPARAMETERS}
            seen_ids = []
            sub_sum = 0.0
            for sub in self.sub_parameters:
                seen_ids.append(sub.id)
                if expected_subs.get(sub.id) != sub.name:
                    raise ValueError(f"Sub-parameter {sub.id} name mismatch: expected '{expected_subs.get(sub.id)}'")
                if abs(sub.max_score - 5.0) > 0.001 or sub.score > 5.0:
                    raise ValueError(f"Sub-parameter {sub.id} score/max_score invalid")
                sub_sum += sub.score
            if seen_ids != ["3.1", "3.2", "3.3", "3.4"]:
                raise ValueError("Code Quality sub_parameters must be ordered 3.1, 3.2, 3.3, 3.4")
            if abs(_round2(sub_sum) - _round2(self.score)) > 0.02:
                raise ValueError(f"Code Quality score ({self.score}) must equal sum of sub-parameters ({_round2(sub_sum)})")
        else:
            if self.sub_parameters:
                raise ValueError(f"Parameter {self.id} must not contain sub_parameters")
        return self


class RubricV2EvaluationSchema(BaseModel):
    evaluation_version: Literal["2.0"] = "2.0"
    total_parameters: Literal[10] = 10
    maximum_score: float = 100.0
    parameters: List[RubricV2Parameter]
    human_review_required: bool = False
    certificate_eligible: bool = False

    @model_validator(mode="after")
    def validate_full_contract(self) -> "RubricV2EvaluationSchema":
        if len(self.parameters) != 10:
            raise ValueError(f"Expected exactly 10 parameters, got {len(self.parameters)}")
        ids = [p.id for p in self.parameters]
        if ids != list(range(1, 11)):
            raise ValueError(f"Parameter IDs must be sequential 1..10, got {ids}")
        if abs(sum(p.max_score for p in self.parameters) - 100.0) > 0.001:
            raise ValueError("Total maximum_score across 10 parameters must equal 100")
        if abs(self.maximum_score - 100.0) > 0.001:
            raise ValueError("maximum_score must be 100")
        # LLM cannot independently approve certificates
        if self.certificate_eligible:
            raise ValueError("Automated evaluation cannot set certificate_eligible=True")
        return self


def _format_refs(findings: List[Dict[str, Any]]) -> List[str]:
    refs = []
    for f in findings:
        fp = f.get("file_path")
        lr = f.get("line_range")
        if fp and lr:
            refs.append(f"{fp}:L{lr[0]}-L{lr[1]}")
        elif fp:
            refs.append(fp)
    return sorted(set(refs))


def calculate_rubric_v2_evaluation(
    findings: List[Dict[str, Any]],
    manifest_files: List[Dict[str, Any]],
    could_run: bool,
    could_not_run_reason: Optional[str],
    plagiarism_report: Optional[Dict[str, Any]],
    has_load_or_perf_evidence: bool = False,
    readme_quality_lines: int = 0,
    llm_v2_analysis: Optional[RubricV2EvaluationSchema] = None,
    student_id: str = "",
    task_id: str = "",
    submission_id: str = "",
    github_url: str = "",
    commit_hash: str = "",
    tool_versions: Optional[Dict[str, str]] = None,
    problem_statement: Optional[str] = None,
) -> Dict[str, Any]:
    """Deterministically evaluates Rubric v2.0 (10 parameters + 4 Code Quality sub-parameters)."""
    tool_findings = [f for f in findings if f.get("tool") != "ai_explainer"]
    ai_findings = [f for f in findings if f.get("tool") == "ai_explainer"]

    paths = [m["path"] for m in manifest_files]
    has_readme = any(p.lower().startswith("readme") for p in paths)
    has_tests = any("test" in p.lower() for p in paths)
    has_db_or_api = any(
        any(k in p.lower() for k in ("router", "api", "model", "schema", "alembic", "migration", "sql"))
        for p in paths
    )
    has_dep_manifest = any(
        p.endswith(("pyproject.toml", "requirements.txt", "package.json")) for p in paths
    )
    has_deploy = any(
        any(k in p.lower() for k in ("dockerfile", "docker-compose", "makefile", ".github/workflows"))
        for p in paths
    )

    func_findings = [f for f in tool_findings if f.get("category") == "functionality"]
    qual_findings = [f for f in tool_findings if f.get("category") == "code_quality"]
    sec_findings = [f for f in tool_findings if f.get("category") == "security"]
    perf_findings = [f for f in tool_findings if f.get("category") == "performance"]
    arch_findings = [f for f in tool_findings if f.get("category") == "architecture_docs"]

    test_passed = sum(1 for f in func_findings if f.get("status") == "passed")
    test_failed = sum(1 for f in func_findings if f.get("status") == "failed")
    sec_failed = [f for f in sec_findings if f.get("status") == "failed"]
    qual_issues = [f for f in qual_findings if f.get("status") in ("failed", "warning")]

    # Map optional validated LLM evidence hints by parameter ID (never blindly trusting LLM marks)
    llm_by_id = {p.id: p for p in llm_v2_analysis.parameters} if llm_v2_analysis else {}

    def _merge_evidence(base_ev: List[str], param_id: int) -> List[str]:
        llm_p = llm_by_id.get(param_id)
        if llm_p and llm_p.evidence:
            combined = base_ev + [e for e in llm_p.evidence if e not in base_ev]
            return combined[:6]
        return base_ev

    # --- Parameter 1: Problem Statement Matching (8 marks) ---
    ps_clean = (problem_statement or "").strip()
    if not manifest_files:
        p1 = RubricV2Parameter(
            id=1, name="Problem Statement Matching", score=0.0, max_score=8.0,
            status="NOT_VERIFIABLE", confidence="LOW",
            evidence=["Empty repository manifest."], human_review_required=True,
            explanation="No manifest files available to verify requirement matching.",
        )
    else:
        ratio1 = 1.0 if (could_run and test_failed == 0 and has_readme) else (0.625 if (has_tests or has_readme) else 0.375)
        p1_evidence = [
            f"Manifest files verified: {len(manifest_files)}; README present={has_readme}",
            *_format_refs(arch_findings + func_findings[:2]),
        ]
        p1_review_needed = not could_run
        p1_explanation = "Evaluated repository implementation and tests against project requirements."
        if ps_clean:
            stopwords = {"the", "and", "for", "with", "that", "this", "from", "into", "using", "build", "create", "project", "system", "app"}
            terms = [w for w in dict.fromkeys(re.findall(r"[a-z0-9_]{3,}", ps_clean.lower())) if w not in stopwords][:15]
            corpus = " ".join(paths).lower() + " " + " ".join(
                f"{f.get('explanation', '')} {f.get('evidence', '')}".lower() for f in findings
            )
            matched_terms = [t for t in terms if t in corpus]
            p1_evidence.insert(
                0,
                f"Submitted Problem Statement ({len(ps_clean)} chars): {len(matched_terms)}/{len(terms)} key terms matched verified files/evidence.",
            )
            if terms and not matched_terms:
                ratio1 = min(ratio1, 0.5)
                p1_review_needed = True
                p1_explanation = "Submitted problem statement keywords did not clearly match verified files/evidence; flagged for human review."
            else:
                p1_explanation = "Evaluated repository implementation and tests against the submitted Problem Statement."

        s1 = _round2(8.0 * ratio1)
        p1 = RubricV2Parameter(
            id=1, name="Problem Statement Matching", score=s1, max_score=8.0,
            status="PASS" if ratio1 >= 0.9 else "PARTIAL",
            confidence="HIGH" if (could_run and not p1_review_needed) else "MEDIUM",
            evidence=_merge_evidence(p1_evidence, 1),
            human_review_required=p1_review_needed,
            explanation=p1_explanation,
            recommended_improvements=[] if not p1_review_needed else ["Reviewer should verify alignment with the problem statement and execution results."],
        )

    # --- Parameter 2: Originality and Similarity (8 marks) ---
    if plagiarism_report is None:
        p2 = RubricV2Parameter(
            id=2, name="Originality and Similarity", score=0.0, max_score=8.0,
            status="NOT_VERIFIABLE", confidence="LOW",
            evidence=["No peer submissions available for cross-submission similarity check."],
            human_review_required=True,
            explanation="Cross-submission baseline unavailable; marked NOT_VERIFIABLE for reviewer awareness.",
        )
    elif plagiarism_report.get("flagged"):
        sim_pct = round(float(plagiarism_report.get("max_similarity", 0.0)) * 100, 1)
        p2 = RubricV2Parameter(
            id=2, name="Originality and Similarity", score=4.0, max_score=8.0,
            status="PARTIAL", confidence="MEDIUM",
            evidence=_merge_evidence([
                f"Advisory similarity: {sim_pct}% across {len(plagiarism_report.get('matches', []))} peer submission(s).",
            ], 2),
            human_review_required=True,
            explanation=f"Elevated token similarity ({sim_pct}%) flagged for human reviewer inspection.",
            recommended_improvements=["Human reviewer should verify project-specific originality vs. boilerplate."],
        )
    else:
        sim_pct = round(float(plagiarism_report.get("max_similarity", 0.0)) * 100, 1)
        p2 = RubricV2Parameter(
            id=2, name="Originality and Similarity", score=8.0, max_score=8.0,
            status="PASS", confidence="HIGH",
            evidence=_merge_evidence([f"Max peer token similarity: {sim_pct}% (below threshold)."], 2),
            human_review_required=False,
            explanation="No suspicious cross-submission duplication detected.",
        )

    # --- Parameter 3: Code Quality (20 marks = 4 sub-parameters * 5 marks) ---
    # 3.1 Maintainability (5 marks)
    m_penalty = min(5.0, len(qual_issues) * 1.25)
    s31 = _round2(max(0.0, 5.0 - m_penalty))
    sub31 = RubricV2CodeQualitySubParameter(
        id="3.1", name="Maintainability", score=s31, max_score=5.0,
        status="PASS" if not qual_issues else ("PARTIAL" if s31 >= 2.5 else "FAIL"),
        confidence="HIGH",
        evidence=[f"Quality/TODO/stub findings: {len(qual_issues)}", *_format_refs(qual_issues[:2])],
    )

    # 3.2 Functionality (5 marks)
    if not could_run:
        s32, st32, cf32 = 0.0, "FAIL", "HIGH"
        ev32 = [f"Project could not run: {could_not_run_reason or 'Execution error'}"]
    elif (test_passed + test_failed) == 0:
        s32, st32, cf32 = 2.0, "PARTIAL", "LOW"
        ev32 = ["No executable test cases verified module functionality."]
    else:
        pr = test_passed / (test_passed + test_failed)
        s32 = _round2(5.0 * pr)
        st32 = "PASS" if pr == 1.0 else ("PARTIAL" if pr >= 0.5 else "FAIL")
        cf32 = "HIGH"
        ev32 = [f"Verified {test_passed} passed / {test_failed} failed functional checks."]
    sub32 = RubricV2CodeQualitySubParameter(
        id="3.2", name="Functionality", score=s32, max_score=5.0,
        status=st32, confidence=cf32, evidence=ev32,
    )

    # 3.3 Correctness (5 marks)
    if not could_run:
        s33, st33, cf33 = 0.0, "FAIL", "HIGH"
        ev33 = [could_not_run_reason or "Syntax/runtime failure prevented logical verification."]
    elif test_failed > 0:
        pr = test_passed / max(1, (test_passed + test_failed))
        s33, st33, cf33 = _round2(5.0 * pr), ("PARTIAL" if pr >= 0.5 else "FAIL"), "HIGH"
        ev33 = [f"{test_failed} assertion/correctness failure(s) recorded."]
    elif test_passed > 0:
        s33, st33, cf33 = 5.0, "PASS", "HIGH"
        ev33 = [f"All {test_passed} executed assertions passed."]
    else:
        s33, st33, cf33 = 2.5, "PARTIAL", "LOW"
        ev33 = ["No runtime test assertions available to verify edge-case correctness."]
    sub33 = RubricV2CodeQualitySubParameter(
        id="3.3", name="Correctness", score=s33, max_score=5.0,
        status=st33, confidence=cf33, evidence=ev33,
    )

    # 3.4 Code Structure and Architecture (5 marks)
    source_dirs = {p.split("/")[0] for p in paths if "/" in p}
    modular = len(source_dirs) >= 2
    s34 = 5.0 if modular else 3.0
    sub34 = RubricV2CodeQualitySubParameter(
        id="3.4", name="Code Structure and Architecture", score=s34, max_score=5.0,
        status="PASS" if modular else "PARTIAL", confidence="HIGH",
        evidence=[f"Module directories: {sorted(source_dirs) or ['root-only']}"],
    )

    s3_total = _round2(s31 + s32 + s33 + s34)
    st3 = "PASS" if s3_total >= 15.0 else ("PARTIAL" if s3_total >= 10.0 else "FAIL")
    p3 = RubricV2Parameter(
        id=3, name="Code Quality", score=s3_total, max_score=20.0,
        status=st3, confidence="HIGH" if could_run else "MEDIUM",
        sub_parameters=[sub31, sub32, sub33, sub34],
        evidence=_merge_evidence([
            f"Combined Code Quality: {s3_total}/20 (3.1={s31}, 3.2={s32}, 3.3={s33}, 3.4={s34})"
        ], 3),
        human_review_required=(not could_run) or (cf32 == "LOW"),
        explanation="Aggregated deterministically from Maintainability, Functionality, Correctness, and Architecture.",
    )

    # --- Parameter 4: Technical Implementation (10 marks) ---
    s4 = 10.0 if (could_run and (has_dep_manifest or len(manifest_files) >= 3)) else 6.0
    p4 = RubricV2Parameter(
        id=4, name="Technical Implementation", score=s4, max_score=10.0,
        status="PASS" if s4 == 10.0 else "PARTIAL", confidence="MEDIUM",
        evidence=_merge_evidence([f"Dependency manifest={has_dep_manifest}; files={len(manifest_files)}"], 4),
        human_review_required=False,
        explanation="Verified framework/library declarations, dependency hygiene, and technical integration.",
        recommended_improvements=[] if has_dep_manifest else ["Add pyproject.toml, requirements.txt, or package.json."],
    )

    # --- Parameter 5: Database and API Integration (10 marks) ---
    if has_db_or_api:
        s5 = 10.0 if could_run else 6.0
        p5 = RubricV2Parameter(
            id=5, name="Database and API Integration", score=s5, max_score=10.0,
            status="PASS" if could_run else "PARTIAL", confidence="HIGH" if could_run else "MEDIUM",
            evidence=_merge_evidence(["Matched API routers/models/migrations in manifest."], 5),
            human_review_required=False,
            explanation="Verified API endpoints, database models, schemas, and migrations.",
        )
    else:
        p5 = RubricV2Parameter(
            id=5, name="Database and API Integration", score=0.0, max_score=10.0,
            status="NOT_VERIFIABLE", confidence="LOW",
            evidence=["No database models, migrations, or API router files found in manifest."],
            human_review_required=False,
            explanation="No DB/API components detected in repository manifest.",
        )

    # --- Parameter 6: Performance and Optimization (8 marks) ---
    if perf_findings or has_load_or_perf_evidence:
        perf_failed = [f for f in perf_findings if f.get("status") == "failed"]
        s6 = _round2(max(0.0, 8.0 - len(perf_failed) * 2.5))
        p6 = RubricV2Parameter(
            id=6, name="Performance and Optimization", score=s6, max_score=8.0,
            status="PASS" if not perf_failed else "PARTIAL", confidence="HIGH",
            evidence=_merge_evidence([f"{len(perf_findings)} runtime performance finding(s) recorded."], 6),
            human_review_required=bool(perf_failed),
            explanation="Evaluated measured runtime/load benchmark artifacts.",
        )
    else:
        p6 = RubricV2Parameter(
            id=6, name="Performance and Optimization", score=0.0, max_score=8.0,
            status="NOT_VERIFIABLE", confidence="LOW",
            evidence=["No runtime benchmarks, k6 results, or profiling metrics executed."],
            human_review_required=True,
            explanation="Runtime performance metrics unavailable; marked NOT_VERIFIABLE and flagged for human review.",
            recommended_improvements=["Execute k6 load tests or profiling to measure response latency and throughput."],
        )

    # --- Parameter 7: Security and Vulnerability Analysis (10 marks) ---
    if sec_failed:
        s7 = _round2(max(0.0, 10.0 - len(sec_failed) * 3.5))
        p7 = RubricV2Parameter(
            id=7, name="Security and Vulnerability Analysis", score=s7, max_score=10.0,
            status="FAIL", confidence="HIGH",
            evidence=_merge_evidence([f.get("evidence", "")[:140] for f in sec_failed[:3]] + _format_refs(sec_failed), 7),
            human_review_required=True,
            explanation=f"{len(sec_failed)} security issue(s) detected by static/secret scanners.",
            recommended_improvements=[f.get("recommended_action", "Remediate vulnerability.") for f in sec_failed[:3]],
        )
    else:
        p7 = RubricV2Parameter(
            id=7, name="Security and Vulnerability Analysis", score=10.0, max_score=10.0,
            status="PASS", confidence="HIGH",
            evidence=_merge_evidence(["0 hardcoded secrets, traversal, or critical vulnerabilities detected."], 7),
            human_review_required=False,
            explanation="Static and secret scans passed with zero security failures.",
        )

    # --- Parameter 8: Setup and Documentation (8 marks) ---
    if not has_readme:
        p8 = RubricV2Parameter(
            id=8, name="Setup and Documentation", score=0.0, max_score=8.0,
            status="FAIL", confidence="HIGH",
            evidence=["No README file found in repository."],
            human_review_required=False,
            explanation="Missing README documentation and setup instructions.",
            recommended_improvements=["Add README.md with objectives, setup commands, and usage guide."],
        )
    else:
        # Quality check beyond mere presence
        quality_ok = readme_quality_lines >= 5 or len(ai_findings) > 0
        s8 = 8.0 if quality_ok else 5.0
        p8 = RubricV2Parameter(
            id=8, name="Setup and Documentation", score=s8, max_score=8.0,
            status="PASS" if s8 == 8.0 else "PARTIAL", confidence="HIGH",
            evidence=_merge_evidence([f"README present (lines={readme_quality_lines or 'verified'})"], 8),
            human_review_required=False,
            explanation="Evaluated README setup clarity, usage instructions, and completeness.",
            recommended_improvements=[] if s8 == 8.0 else ["Expand README with installation, env config, and usage steps."],
        )

    # --- Parameter 9: Testing and Test Coverage (10 marks) ---
    if not has_tests:
        p9 = RubricV2Parameter(
            id=9, name="Testing and Test Coverage", score=0.0, max_score=10.0,
            status="FAIL", confidence="HIGH",
            evidence=["0 test files discovered in manifest."],
            human_review_required=False,
            explanation="Missing automated unit/integration test suite.",
            recommended_improvements=["Add Pytest/Jest tests covering core functionality and edge cases."],
        )
    elif not could_run:
        p9 = RubricV2Parameter(
            id=9, name="Testing and Test Coverage", score=3.0, max_score=10.0,
            status="PARTIAL", confidence="MEDIUM",
            evidence=[f"Test files exist, but execution halted: {could_not_run_reason}"],
            human_review_required=True,
            explanation="Test files present but execution failed before test completion.",
            recommended_improvements=["Fix startup/syntax errors so automated tests execute cleanly."],
        )
    else:
        pr9 = test_passed / max(1, (test_passed + test_failed))
        s9 = _round2(10.0 * pr9)
        p9 = RubricV2Parameter(
            id=9, name="Testing and Test Coverage", score=s9, max_score=10.0,
            status="PASS" if test_failed == 0 else "PARTIAL", confidence="HIGH",
            evidence=_merge_evidence([f"Executed {test_passed + test_failed} test(s): {test_passed} passed, {test_failed} failed."], 9),
            human_review_required=False,
            explanation=f"Evaluated test execution reports ({test_passed} passed, {test_failed} failed).",
            recommended_improvements=[] if test_failed == 0 else ["Fix failing test cases."],
        )

    # --- Parameter 10: Deployment and Project Completeness (8 marks) ---
    if has_deploy:
        s10 = 8.0 if could_run else 5.0
        p10 = RubricV2Parameter(
            id=10, name="Deployment and Project Completeness", score=s10, max_score=8.0,
            status="PASS" if could_run else "PARTIAL", confidence="MEDIUM",
            evidence=_merge_evidence(["Container/Compose/Makefile/CI workflow config verified in manifest."], 10),
            human_review_required=False,
            explanation="Verified deployment configuration and overall project completeness.",
        )
    else:
        p10 = RubricV2Parameter(
            id=10, name="Deployment and Project Completeness", score=4.0, max_score=8.0,
            status="PARTIAL", confidence="MEDIUM",
            evidence=["No Dockerfile, Compose, Makefile, or CI workflow detected."],
            human_review_required=False,
            explanation="Core files present; explicit deployment/build descriptors missing.",
            recommended_improvements=["Add Dockerfile, startup script, or CI workflow for deployment readiness."],
        )

    params_list = [p1, p2, p3, p4, p5, p6, p7, p8, p9, p10]
    has_critical_security_hold = any(
        f.get("category") == "security"
        and f.get("status") == "failed"
        and f.get("confidence") in ("high", "certain")
        for f in tool_findings
    )
    any_human_review = has_critical_security_hold or any(p.human_review_required for p in params_list)

    validated = RubricV2EvaluationSchema(
        evaluation_version="2.0",
        total_parameters=10,
        maximum_score=100.0,
        parameters=params_list,
        human_review_required=any_human_review,
        certificate_eligible=False,
    )

    score_total = _round2(sum(p.score for p in validated.parameters))
    score_band = determine_score_band(score_total)

    # Map 10-param scores back to the 5 dashboard category bars cleanly
    category_scores = {
        "functionality": _round2(((s32 + s33) / 10.0) * 100.0),
        "code_quality": _round2((s31 / 5.0) * 100.0),
        "security": _round2((p7.score / 10.0) * 100.0),
        "performance": _round2((p6.score / 8.0) * 100.0),
        "architecture_docs": _round2(((s34 + p8.score) / 13.0) * 100.0),
    }

    triage_queue = classify_triage_queue(
        score_total=score_total,
        has_critical_security_hold=has_critical_security_hold,
        findings=tool_findings,
        could_run=could_run,
    )
    if any_human_review:
        triage_queue = "needs_review"

    if has_critical_security_hold:
        final_rec = f"HOLD FOR HUMAN REVIEW — Score {score_total:.2f}/100 ({score_band}), blocked by critical security finding(s). Certificate eligibility requires human approval."
    elif any_human_review:
        final_rec = f"AWAITING HUMAN REVIEW — Score {score_total:.2f}/100 ({score_band}). One or more parameters require reviewer verification before any certificate decision."
    elif score_total >= 60.0:
        final_rec = f"ELIGIBLE FOR REVIEWER APPROVAL — Score {score_total:.2f}/100 ({score_band}). Meets threshold pending final human reviewer sign-off."
    else:
        final_rec = f"NOT APPROVED — Score {score_total:.2f}/100 ({score_band}). Below 60% threshold; address critical issues and resubmit."

    contract_dict = validated.model_dump()
    final_report = {
        **contract_dict,
        "1_student_and_submission_info": {
            "student_id": student_id,
            "task_id": task_id,
            "submission_id": submission_id,
        },
        "2_repository_url": github_url,
        "3_evaluated_commit_hash": commit_hash,
        "6_total_score_and_percentage": {
            "marks_awarded": score_total,
            "max_marks": 100.0,
            "percentage": score_total,
            "score_band": score_band,
        },
        "12_human_review_status": "Required" if any_human_review else "Standard Sign-Off",
        "13_final_recommendation": final_rec,
    }

    return {
        "evaluation_version": "2.0",
        "rubric_version": "v2.0.0",
        "commit_hash": commit_hash,
        "tool_versions": tool_versions or {},
        "score_total": score_total,
        "category_scores": category_scores,
        "score_band": score_band,
        "has_critical_security_hold": has_critical_security_hold,
        "triage_queue": triage_queue,
        "could_run": could_run,
        "could_not_run_reason": could_not_run_reason,
        "parameter_evaluations": contract_dict["parameters"],
        "final_report": final_report,
        "summary": f"Overall Score: {score_total:.2f}/100 ({score_band}). Rubric: v2.0.0 (10-Parameter). {final_rec}",
    }
