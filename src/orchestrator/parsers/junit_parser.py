"""JUnit XML parser converting test suite outputs into normalized Finding dictionaries.

Uses defusedxml to prevent XML External Entity (XXE) attacks on untrusted test output.
"""

from typing import List, Dict, Any
import defusedxml.ElementTree as ET
from src.common.security.secret_redactor import redact_secrets


def parse_junit_xml(
    xml_content: str,
    tool_name: str = "pytest",
    tool_version: str = "8.2.2",
) -> List[Dict[str, Any]]:
    """Parses JUnit XML output into normalized Finding dictionaries."""
    findings: List[Dict[str, Any]] = []
    if not xml_content or not xml_content.strip():
        return findings

    try:
        root = ET.fromstring(xml_content)
    except ET.ParseError as exc:
        return [{
            "criterion": "func-test-execution",
            "category": "functionality",
            "status": "needs_manual_review",
            "explanation": "Test runner produced malformed JUnit XML output.",
            "evidence": redact_secrets(str(exc)),
            "file_path": None,
            "line_range": None,
            "confidence": "low",
            "recommended_action": "Ensure test runner exits cleanly and emits valid JUnit XML.",
            "tool": tool_name,
            "tool_version": tool_version,
        }]

    testcases = list(root.iter("testcase"))
    if not testcases:
        return [{
            "criterion": "func-tests-present",
            "category": "functionality",
            "status": "failed",
            "explanation": "No test cases were discovered or executed.",
            "evidence": "0 test cases in JUnit report.",
            "file_path": None,
            "line_range": None,
            "confidence": "certain",
            "recommended_action": "Add automated unit and integration tests covering core requirements.",
            "tool": tool_name,
            "tool_version": tool_version,
        }]

    for tc in testcases:
        name = tc.attrib.get("name", "unknown_test")
        classname = tc.attrib.get("classname", "")
        file_hint = tc.attrib.get("file")
        line_str = tc.attrib.get("line")
        line_range = [int(line_str), int(line_str)] if line_str and line_str.isdigit() else None

        failure = tc.find("failure")
        error = tc.find("error")
        skipped = tc.find("skipped")

        if failure is not None or error is not None:
            node = failure if failure is not None else error
            msg = node.attrib.get("message", "Test failed")
            detail = (node.text or msg).strip()
            findings.append({
                "criterion": f"func-test-{name}"[:128],
                "category": "functionality",
                "status": "failed",
                "explanation": f"Test '{classname}.{name}' failed during execution.",
                "evidence": redact_secrets(detail[:600] or msg),
                "file_path": file_hint,
                "line_range": line_range,
                "confidence": "certain",
                "recommended_action": f"Inspect and fix failing test '{name}'.",
                "tool": tool_name,
                "tool_version": tool_version,
            })
        elif skipped is not None:
            findings.append({
                "criterion": f"func-test-{name}"[:128],
                "category": "functionality",
                "status": "warning",
                "explanation": f"Test '{classname}.{name}' was skipped.",
                "evidence": redact_secrets(skipped.attrib.get("message", "Skipped")),
                "file_path": file_hint,
                "line_range": line_range,
                "confidence": "high",
                "recommended_action": "Enable and verify skipped test case.",
                "tool": tool_name,
                "tool_version": tool_version,
            })
        else:
            findings.append({
                "criterion": f"func-test-{name}"[:128],
                "category": "functionality",
                "status": "passed",
                "explanation": f"Test '{classname}.{name}' passed.",
                "evidence": f"Passed in {tc.attrib.get('time', '0')}s",
                "file_path": file_hint,
                "line_range": line_range,
                "confidence": "certain",
                "recommended_action": "None required.",
                "tool": tool_name,
                "tool_version": tool_version,
            })

    return findings
