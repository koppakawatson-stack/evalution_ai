"""SARIF and dependency vulnerability parser.

Converts Semgrep SARIF JSON and Trivy/dependency vulnerability reports into
normalized Finding records matching finding.schema.json with redacted evidence.
"""

import json
from typing import List, Dict, Any
from src.common.security.secret_redactor import redact_secrets


def _map_sarif_level_to_status(level: str) -> str:
    lvl = (level or "warning").lower()
    if lvl in ("error", "critical", "high"):
        return "failed"
    if lvl in ("warning", "note"):
        return "warning"
    return "needs_manual_review"


def _map_rule_to_category(rule_id: str) -> str:
    rid = (rule_id or "").lower()
    if any(k in rid for k in ("security", "secret", "sqli", "xss", "traversal", "exec", "eval", "injection")):
        return "security"
    return "code_quality"


def parse_sarif(
    sarif_content: str,
    default_tool_version: str = "1.78.0",
) -> List[Dict[str, Any]]:
    """Parses SARIF 2.1.0 output into normalized Finding dicts."""
    findings: List[Dict[str, Any]] = []
    if not sarif_content or not sarif_content.strip():
        return findings

    try:
        data = json.loads(sarif_content)
    except json.JSONDecodeError as exc:
        return [{
            "criterion": "qual-sarif-parse",
            "category": "code_quality",
            "status": "needs_manual_review",
            "explanation": "Security/quality scanner produced malformed SARIF JSON.",
            "evidence": redact_secrets(str(exc)),
            "file_path": None,
            "line_range": None,
            "confidence": "low",
            "recommended_action": "Review raw scanner logs manually.",
            "tool": "semgrep",
            "tool_version": default_tool_version,
        }]

    for run in data.get("runs", []):
        driver = run.get("tool", {}).get("driver", {})
        tool_name = driver.get("name", "semgrep").lower()
        tool_version = driver.get("semanticVersion") or driver.get("version") or default_tool_version

        for result in run.get("results", []):
            rule_id = result.get("ruleId", "static-analysis-rule")
            level = result.get("level", "warning")
            message = result.get("message", {}).get("text", "Static analysis finding detected.")

            file_path = None
            line_range = None
            snippet = message
            locations = result.get("locations", [])
            if locations:
                phys = locations[0].get("physicalLocation", {})
                uri = phys.get("artifactLocation", {}).get("uri")
                if uri:
                    file_path = uri.lstrip("./")
                region = phys.get("region", {})
                start_line = region.get("startLine")
                end_line = region.get("endLine", start_line)
                if isinstance(start_line, int) and start_line >= 1:
                    line_range = [start_line, max(start_line, int(end_line or start_line))]
                reg_snippet = region.get("snippet", {}).get("text")
                if reg_snippet:
                    snippet = f"{message} | {reg_snippet}"

            findings.append({
                "criterion": rule_id[:128],
                "category": _map_rule_to_category(rule_id),
                "status": _map_sarif_level_to_status(level),
                "explanation": redact_secrets(message),
                "evidence": redact_secrets(snippet[:600]),
                "file_path": file_path,
                "line_range": line_range,
                "confidence": "high",
                "recommended_action": f"Address static analysis rule '{rule_id}' at the cited location.",
                "tool": tool_name,
                "tool_version": str(tool_version),
            })

    return findings


def parse_dependency_vulnerabilities(
    vulnerabilities: List[Dict[str, Any]],
    tool_name: str = "trivy",
    tool_version: str = "0.52.0",
) -> List[Dict[str, Any]]:
    """Converts dependency scan vulnerabilities into normalized security Finding dicts."""
    findings: List[Dict[str, Any]] = []
    for vuln in vulnerabilities:
        severity = vuln.get("severity", "MEDIUM").upper()
        pkg = vuln.get("package_name", "unknown")
        ver = vuln.get("installed_version", "unknown")
        adv = vuln.get("advisory_id", "UNKNOWN-CVE")
        status = "failed" if severity in ("CRITICAL", "HIGH") else "warning"

        findings.append({
            "criterion": f"sec-dep-{adv}"[:128],
            "category": "security",
            "status": status,
            "explanation": f"{severity} vulnerability {adv} found in dependency '{pkg}' ({ver}).",
            "evidence": redact_secrets(f"Package {pkg}=={ver} affected by {adv} (severity={severity})"),
            "file_path": None,
            "line_range": None,
            "confidence": "certain",
            "recommended_action": f"Upgrade '{pkg}' to a patched version resolving {adv}.",
            "tool": tool_name,
            "tool_version": tool_version,
        })
    return findings
