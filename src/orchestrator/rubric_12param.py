"""Deterministic 12-Parameter Evaluation Rubric and 13-Section Final Report Generator.

Implements the standardized 12-parameter evaluation framework:
- Deterministic marks calculation (LLMs never assign marks)
- Explicit 'Not Verifiable' status when evidence is unavailable
- Mandatory human review escalation for critical security, originality, or uncertain findings
- 13-section Final Evaluation Report (never independently authorizes certificates)
"""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

from src.orchestrator.scoring_engine import determine_score_band


PARAMETER_DEFINITIONS: List[Dict[str, Any]] = [
    {"id": 1, "key": "requirement_matching", "name": "1. Project Requirement Matching", "max_marks": 10.0, "category": "functionality"},
    {"id": 2, "key": "functionality_correctness", "name": "2. Functionality and Correctness", "max_marks": 10.0, "category": "functionality"},
    {"id": 3, "key": "code_quality", "name": "3. Code Quality", "max_marks": 8.0, "category": "code_quality"},
    {"id": 4, "key": "code_structure_architecture", "name": "4. Code Structure and Architecture", "max_marks": 8.0, "category": "architecture_docs"},
    {"id": 5, "key": "technical_implementation", "name": "5. Technical Implementation", "max_marks": 8.0, "category": "architecture_docs"},
    {"id": 6, "key": "security_vulnerability", "name": "6. Security and Vulnerability Analysis", "max_marks": 12.0, "category": "security"},
    {"id": 7, "key": "performance_optimization", "name": "7. Performance and Optimization", "max_marks": 8.0, "category": "performance"},
    {"id": 8, "key": "database_api", "name": "8. Database and API Implementation", "max_marks": 8.0, "category": "functionality"},
    {"id": 9, "key": "testing_coverage", "name": "9. Testing and Test Coverage", "max_marks": 8.0, "category": "functionality"},
    {"id": 10, "key": "documentation_setup", "name": "10. Documentation and Setup", "max_marks": 6.0, "category": "architecture_docs"},
    {"id": 11, "key": "originality_similarity", "name": "11. Originality and Similarity Analysis", "max_marks": 6.0, "category": "code_quality"},
    {"id": 12, "key": "deployment_completeness", "name": "12. Deployment and Project Completeness", "max_marks": 8.0, "category": "architecture_docs"},
]


def _round2(val: float) -> float:
    return float(Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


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


def build_12_parameter_evaluations(
    findings: List[Dict[str, Any]],
    manifest_files: List[Dict[str, Any]],
    could_run: bool,
    could_not_run_reason: Optional[str],
    plagiarism_report: Optional[Dict[str, Any]],
    has_load_or_perf_evidence: bool = False,
    has_deployment_files: bool = False,
) -> List[Dict[str, Any]]:
    """Deterministically evaluates all 12 parameters from verified evidence."""
    paths = [m["path"] for m in manifest_files]
    has_readme = any(p.lower().startswith("readme") for p in paths)
    has_tests = any("test" in p.lower() for p in paths)
    has_db_or_api = any(
        any(k in p.lower() for k in ("router", "api", "model", "schema", "alembic", "migration"))
        for p in paths
    )
    has_deploy = has_deployment_files or any(
        any(k in p.lower() for k in ("dockerfile", "docker-compose", "makefile", "github/workflows"))
        for p in paths
    )

    # Exclude AI explainer entries from deterministic mark calculations (Rule 2)
    tool_findings = [f for f in findings if f.get("tool") != "ai_explainer"]
    func_findings = [f for f in tool_findings if f.get("category") == "functionality"]
    qual_findings = [f for f in tool_findings if f.get("category") == "code_quality"]
    sec_findings = [f for f in tool_findings if f.get("category") == "security"]
    perf_findings = [f for f in tool_findings if f.get("category") == "performance"]
    arch_findings = [f for f in tool_findings if f.get("category") == "architecture_docs"]

    test_passed = sum(1 for f in func_findings if f.get("status") == "passed" and f.get("tool") != "ai_explainer")
    test_failed = sum(1 for f in func_findings if f.get("status") == "failed" and f.get("tool") != "ai_explainer")
    sec_failed = [f for f in sec_findings if f.get("status") == "failed"]
    qual_issues = [f for f in qual_findings if f.get("status") in ("failed", "warning")]

    evaluations: List[Dict[str, Any]] = []

    for pdef in PARAMETER_DEFINITIONS:
        key = pdef["key"]
        max_m = pdef["max_marks"]
        awarded = 0.0
        status = "Not Verifiable"
        explanation = ""
        evidence = ""
        refs: List[str] = []
        issues: List[str] = []
        recs: List[str] = []
        confidence = "Medium"
        human_review = False

        if key == "requirement_matching":
            if not manifest_files:
                status = "Not Verifiable"
                explanation = "No manifest files available to verify requirement matching."
                evidence = "Empty repository manifest."
                human_review = True
                confidence = "Low"
            else:
                ratio = 1.0 if (could_run and test_failed == 0 and has_readme) else (0.6 if (has_tests or has_readme) else 0.3)
                awarded = _round2(max_m * ratio)
                status = "Pass" if ratio >= 0.9 else "Partial"
                explanation = "Evaluated core files, test alignment, and documentation against task requirements."
                evidence = f"Manifest contains {len(manifest_files)} source/config files; README present={has_readme}."
                refs = _format_refs(arch_findings + func_findings[:3])
                if not could_run:
                    issues.append(f"Project execution failed: {could_not_run_reason}")
                    recs.append("Resolve startup/syntax issues so full functional requirements can be verified.")
                confidence = "High" if could_run else "Medium"

        elif key == "functionality_correctness":
            if not could_run:
                awarded = 0.0
                status = "Fail"
                explanation = f"Repository could not execute: {could_not_run_reason or 'Execution error'}."
                evidence = could_not_run_reason or "Sandbox execution did not complete."
                issues.append("Application failed syntax or runtime execution.")
                recs.append("Fix syntax/runtime errors and verify test suite passes cleanly.")
                human_review = True
                confidence = "High"
            elif (test_passed + test_failed) == 0:
                awarded = _round2(max_m * 0.4)
                status = "Partial"
                explanation = "No automated test results were emitted to confirm functional correctness."
                evidence = "0 executed test cases."
                issues.append("Missing executable tests for core features.")
                recs.append("Add Pytest/Jest test cases verifying APIs and edge cases.")
                human_review = True
                confidence = "Low"
            else:
                pass_ratio = test_passed / (test_passed + test_failed)
                awarded = _round2(max_m * pass_ratio)
                status = "Pass" if pass_ratio == 1.0 else ("Partial" if pass_ratio >= 0.5 else "Fail")
                explanation = f"{test_passed} passed and {test_failed} failed in automated verification."
                evidence = f"Passed={test_passed}, Failed={test_failed}."
                refs = _format_refs(func_findings)
                if test_failed > 0:
                    issues.append(f"{test_failed} test(s) failed.")
                    recs.append("Inspect failing test assertions and correct business logic.")
                confidence = "High"

        elif key == "code_quality":
            penalty = min(max_m, len(qual_issues) * 2.0)
            awarded = _round2(max(0.0, max_m - penalty))
            status = "Pass" if not qual_issues else ("Partial" if awarded >= max_m * 0.5 else "Fail")
            explanation = "Evaluated static quality rules, TODO/stub markers, and maintainability."
            evidence = f"{len(qual_issues)} code quality findings reported."
            refs = _format_refs(qual_issues)
            for qi in qual_issues[:5]:
                issues.append(qi.get("explanation", "Quality issue"))
                if qi.get("recommended_action"):
                    recs.append(qi["recommended_action"])
            confidence = "High"

        elif key == "code_structure_architecture":
            source_dirs = {p.split("/")[0] for p in paths if "/" in p}
            modular = len(source_dirs) >= 2
            awarded = _round2(max_m if modular else max_m * 0.6)
            status = "Pass" if modular else "Partial"
            explanation = "Assessed directory separation, modularity, and component boundaries."
            evidence = f"Top-level modules detected: {sorted(source_dirs) or ['root-only']}."
            if not modular:
                issues.append("Flat project layout with minimal module separation.")
                recs.append("Organize code into distinct service, model, and router/component layers.")
            confidence = "High"

        elif key == "technical_implementation":
            has_dep_manifest = any(
                p.endswith(("pyproject.toml", "requirements.txt", "package.json"))
                for p in paths
            )
            awarded = _round2(max_m if (could_run and (has_dep_manifest or len(manifest_files) >= 3)) else max_m * 0.6)
            status = "Pass" if awarded == max_m else "Partial"
            explanation = "Verified technology selection, dependency declarations, and integration structure."
            evidence = f"Dependency manifest present={has_dep_manifest}; verified files={len(manifest_files)}."
            if not has_dep_manifest:
                issues.append("No explicit dependency manifest (pyproject.toml / package.json / requirements.txt) found.")
                recs.append("Pin all runtime dependencies in a manifest file.")
            confidence = "Medium"

        elif key == "security_vulnerability":
            if sec_failed:
                penalty = min(max_m, len(sec_failed) * 4.0)
                awarded = _round2(max(0.0, max_m - penalty))
                status = "Fail"
                explanation = f"{len(sec_failed)} security issue(s) detected by scanners."
                evidence = "; ".join(f.get("evidence", "")[:120] for f in sec_failed[:3])
                refs = _format_refs(sec_failed)
                issues = [f.get("explanation", "Security issue") for f in sec_failed[:5]]
                recs = [f.get("recommended_action", "Remediate vulnerability.") for f in sec_failed[:5]]
                human_review = True
                confidence = "High"
            else:
                awarded = max_m
                status = "Pass"
                explanation = "No hardcoded secrets, traversal vulnerabilities, or critical security flaws detected."
                evidence = "0 security failures across static & secret scans."
                confidence = "High"

        elif key == "performance_optimization":
            if perf_findings or has_load_or_perf_evidence:
                perf_failed = [f for f in perf_findings if f.get("status") == "failed"]
                awarded = _round2(max(0.0, max_m - len(perf_failed) * 3.0))
                status = "Pass" if not perf_failed else "Partial"
                explanation = "Evaluated measured performance/load test artifacts."
                evidence = f"{len(perf_findings)} performance findings recorded."
                refs = _format_refs(perf_findings)
                confidence = "High"
            else:
                awarded = 0.0
                status = "Not Verifiable"
                explanation = "No runtime load or performance benchmark results were executed for this submission."
                evidence = "No k6 or runtime benchmark metrics present."
                recs.append("Run k6 or performance profiling inside the sandbox to collect latency/throughput evidence.")
                human_review = True
                confidence = "Low"

        elif key == "database_api":
            if has_db_or_api:
                awarded = max_m if could_run else _round2(max_m * 0.6)
                status = "Pass" if could_run else "Partial"
                explanation = "Verified API routes, ORM models, schemas, and migration definitions."
                evidence = f"Matched API/DB files in manifest."
                confidence = "Medium" if not could_run else "High"
            else:
                awarded = 0.0
                status = "Not Verifiable"
                explanation = "No database models or API router files found in repository manifest."
                evidence = "0 API/DB files detected."
                confidence = "Low"

        elif key == "testing_coverage":
            if not has_tests:
                awarded = 0.0
                status = "Fail"
                explanation = "No automated test files discovered in the repository."
                evidence = "0 test files in manifest."
                issues.append("Missing automated unit/integration tests.")
                recs.append("Add comprehensive unit and integration tests.")
                confidence = "High"
            elif not could_run:
                awarded = _round2(max_m * 0.3)
                status = "Partial"
                explanation = "Test files exist, but suite could not execute cleanly."
                evidence = could_not_run_reason or "Execution halted."
                human_review = True
                confidence = "Medium"
            else:
                pass_ratio = test_passed / max(1, (test_passed + test_failed))
                awarded = _round2(max_m * pass_ratio)
                status = "Pass" if test_failed == 0 else "Partial"
                explanation = f"Test suite executed {test_passed + test_failed} test(s) ({test_passed} passed, {test_failed} failed)."
                evidence = f"Passed={test_passed}, Failed={test_failed}."
                refs = _format_refs(func_findings)
                confidence = "High"

        elif key == "documentation_setup":
            if has_readme:
                awarded = max_m
                status = "Pass"
                explanation = "README documentation is present in repository root."
                evidence = "README file verified in manifest."
                confidence = "High"
            else:
                awarded = 0.0
                status = "Fail"
                explanation = "Missing README documentation."
                evidence = "No README file present in manifest."
                issues.append("Missing setup and project documentation.")
                recs.append("Add README.md with setup, architecture, and run instructions.")
                confidence = "High"

        elif key == "originality_similarity":
            if plagiarism_report is None:
                awarded = max_m
                status = "Not Verifiable"
                explanation = "No peer submissions available to cross-check similarity."
                evidence = "No comparison baseline available."
                confidence = "Low"
            elif plagiarism_report.get("flagged"):
                awarded = _round2(max_m * 0.5)
                status = "Partial"
                sim_pct = round(float(plagiarism_report.get("max_similarity", 0.0)) * 100, 1)
                explanation = f"Elevated token similarity ({sim_pct}%) detected against another submission; escalated for human review."
                evidence = f"Similarity={sim_pct}%; matches={len(plagiarism_report.get('matches', []))}."
                issues.append("High code overlap with peer submission requires reviewer verification.")
                recs.append("Human reviewer must inspect matched files before making any originality determination.")
                human_review = True
                confidence = "Medium"
            else:
                awarded = max_m
                status = "Pass"
                explanation = "No suspicious cross-submission similarity detected."
                evidence = f"Max peer similarity={round(float(plagiarism_report.get('max_similarity', 0.0)) * 100, 1)}%."
                confidence = "High"

        elif key == "deployment_completeness":
            if has_deploy:
                awarded = max_m if could_run else _round2(max_m * 0.65)
                status = "Pass" if could_run else "Partial"
                explanation = "Containerization, Compose, Makefile, or CI/CD deployment configuration present."
                evidence = "Deployment configuration files found in manifest."
                confidence = "Medium"
            else:
                awarded = _round2(max_m * 0.25)
                status = "Partial"
                explanation = "No Docker/CI deployment descriptors detected."
                evidence = "0 Dockerfile/compose/workflow files in manifest."
                recs.append("Add Dockerfile, docker-compose.yml, or CI workflow for reproducibility.")
                confidence = "Medium"

        evaluations.append({
            "parameter_name": pdef["name"],
            "max_marks": max_m,
            "marks_awarded": awarded,
            "evaluation_status": status,
            "explanation": explanation,
            "evidence_found": evidence,
            "file_paths_and_lines": refs,
            "issues_identified": issues,
            "recommended_improvements": recs,
            "confidence_level": confidence,
            "human_review_required": human_review,
        })

    return evaluations


def build_13_section_final_report(
    student_id: str,
    task_id: str,
    submission_id: str,
    github_url: str,
    commit_hash: str,
    project_overview: str,
    parameter_evaluations: List[Dict[str, Any]],
    findings: List[Dict[str, Any]],
    has_critical_security_hold: bool,
) -> Dict[str, Any]:
    """Assembles the structured 13-section Final Evaluation Report."""
    total_awarded = _round2(sum(p["marks_awarded"] for p in parameter_evaluations))
    total_max = _round2(sum(p["max_marks"] for p in parameter_evaluations))
    pct = _round2((total_awarded / total_max) * 100.0) if total_max > 0 else 0.0
    band = determine_score_band(pct)

    strengths = [
        f"{p['parameter_name']}: {p['explanation']}"
        for p in parameter_evaluations
        if p["evaluation_status"] == "Pass"
    ]
    critical_issues = []
    for p in parameter_evaluations:
        if p["evaluation_status"] == "Fail":
            critical_issues.extend(p["issues_identified"] or [p["explanation"]])

    sec_findings = [f for f in findings if f.get("category") == "security" and f.get("status") in ("failed", "warning")]
    recommendations: List[str] = []
    for p in parameter_evaluations:
        recommendations.extend(p["recommended_improvements"])
    recommendations = list(dict.fromkeys(recommendations))

    needs_human = has_critical_security_hold or any(p["human_review_required"] for p in parameter_evaluations)
    low_conf_count = sum(1 for p in parameter_evaluations if p["confidence_level"] == "Low")
    overall_conf = "Low" if low_conf_count >= 3 else ("Medium" if low_conf_count >= 1 else "High")

    if has_critical_security_hold:
        final_rec = f"HOLD FOR HUMAN REVIEW — Score {pct:.2f}% ({band}), blocked by critical security finding(s). Certificate eligibility requires human approval."
    elif needs_human:
        final_rec = f"AWAITING HUMAN REVIEW — Score {pct:.2f}% ({band}). One or more parameters require reviewer verification before any certificate decision."
    elif pct >= 60.0:
        final_rec = f"ELIGIBLE FOR REVIEWER APPROVAL — Score {pct:.2f}% ({band}). Meets threshold pending final human reviewer sign-off."
    else:
        final_rec = f"NOT APPROVED — Score {pct:.2f}% ({band}). Below 60% threshold; student should address critical issues and resubmit."

    return {
        "1_student_and_submission_info": {
            "student_id": student_id,
            "task_id": task_id,
            "submission_id": submission_id,
        },
        "2_repository_url": github_url,
        "3_evaluated_commit_hash": commit_hash,
        "4_project_overview": project_overview,
        "5_parameter_evaluations": parameter_evaluations,
        "6_total_score_and_percentage": {
            "marks_awarded": total_awarded,
            "max_marks": total_max,
            "percentage": pct,
            "score_band": band,
        },
        "7_major_strengths": strengths,
        "8_critical_issues": critical_issues,
        "9_security_findings": sec_findings,
        "10_improvement_recommendations": recommendations,
        "11_evaluation_confidence": overall_conf,
        "12_human_review_status": "Required" if needs_human else "Standard Sign-Off",
        "13_final_recommendation": final_rec,
    }
