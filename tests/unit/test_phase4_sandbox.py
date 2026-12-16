import uuid
from pathlib import Path
import pytest

from src.common.security.secret_redactor import redact_secrets, scan_text_for_secrets, REDACTED_PLACEHOLDER
from src.orchestrator.parsers.junit_parser import parse_junit_xml
from src.orchestrator.parsers.sarif_parser import parse_sarif, parse_dependency_vulnerabilities
from src.orchestrator.sandbox_driver import SandboxDriver, SandboxValidationError
from src.orchestrator.manifest_generator import generate_manifest


def test_secret_redactor_masks_aws_and_github_tokens():
    sample = (
        'AWS_ACCESS_KEY_ID = "AKIAIOSFODNN7EXAMPLE"\n'
        'GITHUB_TOKEN = "ghp_1234567890abcdefghijklmnopqrstuvwxyzAB"'
    )
    redacted = redact_secrets(sample)
    assert "AKIAIOSFODNN7EXAMPLE" not in redacted
    assert "ghp_1234567890abcdefghijklmnopqrstuvwxyzAB" not in redacted
    assert REDACTED_PLACEHOLDER in redacted

    findings = scan_text_for_secrets(sample, file_path="config.py")
    assert len(findings) == 2
    assert all(REDACTED_PLACEHOLDER in f["evidence"] for f in findings)


def test_docker_command_enforces_hardened_flags():
    driver = SandboxDriver(runtime="runsc")
    cmd = driver.build_docker_command(
        repo_dir=Path("samples/perfect-repo"),
        out_dir=Path("samples"),
        job_id="123e4567-e89b-12d3-a456-426614174000",
        commit_hash="a" * 40,
    )
    cmd_str = " ".join(cmd)
    assert "--rm" in cmd
    assert "--network none" in cmd_str
    assert "--read-only" in cmd
    assert "--user 10001:10001" in cmd_str
    assert "--cap-drop ALL" in cmd_str
    assert "--runtime runsc" in cmd_str


def test_broken_wont_run_repo_produces_could_not_run():
    driver = SandboxDriver()
    job_id = str(uuid.uuid4())
    commit_hash = "b" * 40
    repo_dir = Path("samples/broken-wont-run-repo").resolve()
    manifest = generate_manifest(repo_dir)

    report = driver.run_static_local_sample_check(repo_dir, job_id, commit_hash, manifest["files"])
    assert report["execution_status"] == "could_not_run"
    assert "syntax error" in report["could_not_run_reason"].lower()

    findings = driver.normalize_findings(report, repo_dir=repo_dir, manifest_files=manifest["files"])
    assert any(f["criterion"] == "func-project-runnable" and f["status"] == "needs_manual_review" for f in findings)


def test_leaked_secret_repo_redacts_secrets_in_findings():
    driver = SandboxDriver()
    job_id = str(uuid.uuid4())
    commit_hash = "c" * 40
    repo_dir = Path("samples/leaked-secret-repo").resolve()
    manifest = generate_manifest(repo_dir)

    report = driver.run_static_local_sample_check(repo_dir, job_id, commit_hash, manifest["files"])
    findings = driver.normalize_findings(report, repo_dir=repo_dir, manifest_files=manifest["files"])

    secret_findings = [f for f in findings if f["criterion"] == "sec-no-hardcoded-secrets"]
    assert len(secret_findings) >= 2
    for sf in secret_findings:
        assert "AKIAIOSFODNN7EXAMPLE" not in sf["evidence"]
        assert "ghp_1234567890" not in sf["evidence"]


def test_junit_and_sarif_parsers():
    junit_xml = """
    <testsuites>
      <testsuite name="suite" tests="2" failures="1">
        <testcase classname="test_app" name="test_ok" time="0.01"/>
        <testcase classname="test_app" name="test_fail" file="test_app.py" line="10" time="0.02">
          <failure message="assert 1 == 2">AssertionError: 1 != 2</failure>
        </testcase>
      </testsuite>
    </testsuites>
    """
    junit_findings = parse_junit_xml(junit_xml)
    assert len(junit_findings) == 2
    assert junit_findings[0]["status"] == "passed"
    assert junit_findings[1]["status"] == "failed"
    assert junit_findings[1]["line_range"] == [10, 10]

    dep_findings = parse_dependency_vulnerabilities([
        {"package_name": "urllib3", "installed_version": "1.26.0", "severity": "CRITICAL", "advisory_id": "CVE-2023-43804"}
    ])
    assert dep_findings[0]["status"] == "failed"
    assert dep_findings[0]["category"] == "security"
