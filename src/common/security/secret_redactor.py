"""Secret detection and redaction engine.

Scans repository source code, logs, findings, and evidence to redact credentials
before storing in the database or transmitting to an LLM (Non-Negotiable Rule 4).
"""

import re
from typing import List, Dict, Any, Tuple

SECRET_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("aws_access_key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("aws_secret_key", re.compile(r"(?i)(aws_secret_access_key|aws_secret_key)\s*[:=]\s*['\"]?([A-Za-z0-9/+=]{40})['\"]?")),
    ("github_token", re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b")),
    ("github_fine_grained_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")),
    ("bearer_jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("generic_api_secret", re.compile(r"(?i)(api_key|apikey|secret_key|password|passwd|auth_token|access_token)\s*[:=]\s*['\"]([^'\"]{8,})['\"]")),
]

REDACTED_PLACEHOLDER = "[REDACTED_SECRET]"


def redact_secrets(text: str) -> str:
    """Replaces detected credentials/secrets in text with [REDACTED_SECRET]."""
    if not text:
        return text

    redacted = text
    for name, pattern in SECRET_PATTERNS:
        if name in ("aws_secret_key", "generic_api_secret"):
            def _mask_group(match: re.Match) -> str:
                key_part = match.group(1)
                return f"{key_part} = '{REDACTED_PLACEHOLDER}'"
            redacted = pattern.sub(_mask_group, redacted)
        else:
            redacted = pattern.sub(REDACTED_PLACEHOLDER, redacted)
    return redacted


def scan_text_for_secrets(text: str, file_path: str = "<unknown>") -> List[Dict[str, Any]]:
    """Scans text line-by-line and returns normalized secret findings with redacted evidence."""
    findings: List[Dict[str, Any]] = []
    if not text:
        return findings

    lines = text.splitlines()
    for line_no, line in enumerate(lines, start=1):
        for secret_type, pattern in SECRET_PATTERNS:
            if pattern.search(line):
                findings.append({
                    "criterion": "sec-no-hardcoded-secrets",
                    "category": "security",
                    "status": "failed",
                    "explanation": f"Detected potential hardcoded secret ({secret_type}) in repository source.",
                    "evidence": redact_secrets(line.strip())[:300],
                    "file_path": file_path,
                    "line_range": [line_no, line_no],
                    "confidence": "high",
                    "recommended_action": "Remove hardcoded credentials immediately, rotate compromised keys, and load secrets via environment variables or a secret manager.",
                    "tool": "secret_scanner",
                    "tool_version": "1.0.0",
                })
                break
    return findings
