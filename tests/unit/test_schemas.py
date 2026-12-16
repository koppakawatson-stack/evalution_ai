import json
from pathlib import Path
import pytest
from jsonschema import validate, ValidationError


@pytest.fixture
def finding_schema():
    schema_path = Path("src/common/schemas/finding.schema.json")
    with open(schema_path, "r", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def sandbox_schema():
    schema_path = Path("src/common/schemas/sandbox_report.schema.json")
    with open(schema_path, "r", encoding="utf-8") as f:
        return json.load(f)


def test_valid_finding_schema(finding_schema):
    valid_finding = {
        "criterion": "sec-no-hardcoded-secrets",
        "category": "security",
        "status": "failed",
        "explanation": "Hardcoded secret detected in repository configuration.",
        "evidence": "AWS_ACCESS_KEY_ID = 'AKIAIOSFODNN7EXAMPLE'",
        "file_path": "config.py",
        "line_range": [2, 2],
        "confidence": "certain",
        "recommended_action": "Remove the secret and load it from environment variables.",
        "tool": "semgrep",
        "tool_version": "1.78.0",
    }
    validate(instance=valid_finding, schema=finding_schema)


def test_invalid_finding_status_fails(finding_schema):
    invalid_finding = {
        "criterion": "sec-no-hardcoded-secrets",
        "category": "security",
        "status": "not_a_valid_status",  # invalid status
        "explanation": "Test explanation",
        "evidence": "Evidence snippet",
        "file_path": "config.py",
        "line_range": [1, 5],
        "confidence": "high",
        "recommended_action": "Fix",
        "tool": "semgrep",
        "tool_version": "1.78.0",
    }
    with pytest.raises(ValidationError):
        validate(instance=invalid_finding, schema=finding_schema)


def test_finding_with_null_filepath_valid(finding_schema):
    repo_wide_finding = {
        "criterion": "arch-readme-present",
        "category": "architecture_docs",
        "status": "passed",
        "explanation": "README file is present and readable.",
        "evidence": "Found README.md in repository root.",
        "file_path": None,
        "line_range": None,
        "confidence": "high",
        "recommended_action": "None required.",
        "tool": "manifest_validator",
        "tool_version": "1.0.0",
    }
    validate(instance=repo_wide_finding, schema=finding_schema)


def test_valid_sandbox_report(sandbox_schema):
    valid_report = {
        "job_id": "123e4567-e89b-12d3-a456-426614174000",
        "commit_hash": "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
        "execution_status": "success",
        "could_not_run_reason": None,
        "tool_metadata": {
            "pytest": "8.2.2",
            "semgrep": "1.78.0"
        },
        "test_suite_result": {
            "passed": 5,
            "failed": 0,
            "skipped": 0,
            "duration_seconds": 1.45,
            "raw_junit_xml": "<testsuites><testsuite tests='5' failures='0'/></testsuites>"
        },
        "security_scan_result": {
            "findings_count": 0,
            "raw_sarif": "{\"version\": \"2.1.0\", \"runs\": []}"
        },
        "dependency_scan_result": {
            "vulnerabilities_count": 0,
            "vulnerabilities": []
        },
        "resource_usage": {
            "cpu_time_seconds": 0.85,
            "max_memory_mb": 64.2,
            "exit_code": 0
        },
        "execution_timestamps": {
            "started_at": "2026-11-14T19:00:00Z",
            "finished_at": "2026-11-14T19:00:02Z"
        }
    }
    validate(instance=valid_report, schema=sandbox_schema)

