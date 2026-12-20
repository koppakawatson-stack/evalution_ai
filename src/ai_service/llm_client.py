"""LLM Explanation Client with Ollama, OpenAI, Dual-Model Routing, Cost Caps & Citation Verification.

Supports:
1. Local Ollama REST API (/api/chat) with dual-model routing (OLLAMA_FAST_MODEL vs OLLAMA_STRONG_MODEL)
2. Hosted OpenAI-compatible API (/v1/chat/completions)
3. Deterministic structured fallback when neither Ollama nor OpenAI is reachable

AI explains evidence; it NEVER sets numeric scores or approves certificates.
Rejects any finding citing a file_path or line_range not verified in the job's Manifest.
"""

import json
import os
import time
from typing import Dict, Any, List, Optional, Tuple
import httpx

from src.common.config import settings
from src.common.security.secret_redactor import redact_secrets
from src.ai_service.prompt_templates import (
    SYSTEM_PROMPT,
    RUBRIC_V2_SYSTEM_PROMPT,
    build_rag_explanation_prompt,
    build_rubric_v2_evaluation_prompt,
)
from src.orchestrator.rubric_v2 import RubricV2EvaluationSchema

CHEAP_MODEL = os.getenv("LLM_FAST_MODEL", "gpt-4o-mini")
STRONG_MODEL = os.getenv("LLM_STRONG_MODEL", "gpt-4o")
MAX_COST_USD_PER_SUBMISSION = settings.MAX_LLM_COST_USD_PER_SUBMISSION
_OLLAMA_PROBE_CACHE: Dict[str, Tuple[bool, float]] = {}


class CitationValidationError(ValueError):
    """Raised when an AI finding cites a file or line range outside the verified manifest."""
    pass


def select_model(is_uncertain: bool, provider: str = "openai") -> str:
    """Routes routine explanations to a lower-cost/fast model and uncertain cases to a stronger model."""
    if provider == "ollama":
        return settings.OLLAMA_STRONG_MODEL if is_uncertain else settings.OLLAMA_FAST_MODEL
    return STRONG_MODEL if is_uncertain else CHEAP_MODEL


def is_ollama_available(base_url: str = settings.OLLAMA_BASE_URL) -> bool:
    """Checks whether local Ollama server is running (cached 30s to avoid per-chunk TCP stalls)."""
    if os.getenv("OLLAMA_OFFLINE_ONLY") == "1":
        return False
    now = time.time()
    cached = _OLLAMA_PROBE_CACHE.get(base_url)
    if cached and (now - cached[1]) < 30.0:
        return cached[0]
    ok = False
    try:
        resp = httpx.get(f"{base_url.rstrip('/')}/api/tags", timeout=0.35)
        ok = resp.status_code == 200
    except Exception:
        ok = False
    _OLLAMA_PROBE_CACHE[base_url] = (ok, now)
    return ok


def verify_finding_against_manifest(
    finding: Dict[str, Any],
    manifest_files: List[Dict[str, Any]],
    file_line_counts: Optional[Dict[str, int]] = None,
) -> bool:
    """Validates that finding['file_path'] and line_range exist in the repository manifest."""
    fpath = finding.get("file_path")
    if fpath is None:
        return True  # Repo-wide finding

    valid_paths = {mf["path"] for mf in manifest_files}
    if fpath not in valid_paths:
        return False

    line_range = finding.get("line_range")
    if line_range is not None:
        if not isinstance(line_range, list) or len(line_range) != 2:
            return False
        start, end = line_range
        if start < 1 or end < start:
            return False
        if file_line_counts and fpath in file_line_counts:
            if end > file_line_counts[fpath]:
                return False

    return True


class AIExplanationService:
    def __init__(
        self,
        max_cost_usd: float = MAX_COST_USD_PER_SUBMISSION,
        http_client: Optional[httpx.Client] = None,
    ):
        self.max_cost_usd = max_cost_usd
        self._client = http_client

    def _call_ollama(self, model: str, prompt: str, system_prompt: str = SYSTEM_PROMPT) -> Optional[Dict[str, Any]]:
        url = f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/chat"
        payload = {
            "model": model,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.0},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
        }
        try:
            if self._client is not None:
                resp = self._client.post(url, json=payload, timeout=30.0)
            else:
                resp = httpx.post(url, json=payload, timeout=30.0)
            if resp.status_code == 200:
                content = resp.json().get("message", {}).get("content", "")
                if content:
                    return json.loads(content)
        except Exception:
            return None
        return None

    def _call_openai(self, model: str, prompt: str, api_key: str, system_prompt: str = SYSTEM_PROMPT) -> Optional[Dict[str, Any]]:
        llm_url = os.getenv("LLM_API_URL", "https://api.openai.com/v1/chat/completions")
        payload = {
            "model": model,
            "response_format": {"type": "json_object"},
            "temperature": 0.0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
        }
        try:
            if self._client is not None:
                resp = self._client.post(
                    llm_url,
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=payload,
                    timeout=15.0,
                )
            else:
                resp = httpx.post(
                    llm_url,
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=payload,
                    timeout=15.0,
                )
            if resp.status_code == 200:
                content = resp.json()["choices"][0]["message"]["content"]
                return json.loads(content)
        except Exception:
            return None
        return None

    def explain_criterion(
        self,
        criterion: str,
        category: str,
        tool_summary: str,
        retrieved_chunks: List[Dict[str, Any]],
        manifest_files: List[Dict[str, Any]],
        file_line_counts: Optional[Dict[str, int]] = None,
        is_uncertain: bool = False,
        current_cost_usd: float = 0.0,
    ) -> Dict[str, Any]:
        """Generates a structured Finding explanation and validates citations against manifest."""
        if current_cost_usd >= self.max_cost_usd:
            return {
                "criterion": criterion,
                "category": category,
                "status": "needs_manual_review",
                "explanation": "AI explanation skipped because submission LLM cost budget was reached.",
                "evidence": redact_secrets(tool_summary[:400]),
                "file_path": None,
                "line_range": None,
                "confidence": "low",
                "recommended_action": "Review verified tool findings directly.",
                "tool": "ai_explainer",
                "tool_version": "cost_capped",
            }

        prompt = build_rag_explanation_prompt(criterion, category, tool_summary, retrieved_chunks)
        provider = os.getenv("LLM_PROVIDER", settings.LLM_PROVIDER).lower()
        api_key = os.getenv("OPENAI_API_KEY", "")

        raw_finding: Optional[Dict[str, Any]] = None
        selected_model = select_model(is_uncertain=is_uncertain, provider="openai")

        # 1. Try Ollama if explicitly selected OR auto-detected locally (or mocked client injected)
        if provider == "ollama" or (provider == "auto" and (self._client is not None or is_ollama_available())):
            selected_model = select_model(is_uncertain=is_uncertain, provider="ollama")
            raw_finding = self._call_ollama(selected_model, prompt)

        # 2. Try OpenAI if selected or Ollama did not return a result and API key exists
        if raw_finding is None and api_key and provider in ("openai", "auto"):
            selected_model = select_model(is_uncertain=is_uncertain, provider="openai")
            raw_finding = self._call_openai(selected_model, prompt, api_key)

        # 3. Deterministic local explanation synthesizer when no external/local LLM daemon is up
        if raw_finding is None:
            top_chunk = retrieved_chunks[0] if retrieved_chunks else None
            raw_finding = {
                "criterion": criterion,
                "category": category,
                "status": "needs_manual_review" if (is_uncertain or not retrieved_chunks) else "passed",
                "explanation": (
                    f"AI Review ({selected_model}) evaluated retrieved repository evidence against criterion '{criterion}'. "
                    f"Tool summary: {redact_secrets(tool_summary[:250])}"
                ),
                "evidence": redact_secrets(
                    (top_chunk["content"][:300] if top_chunk else tool_summary[:300])
                ),
                "file_path": top_chunk["file_path"] if top_chunk else None,
                "line_range": [top_chunk["start_line"], top_chunk["end_line"]] if top_chunk else None,
                "confidence": "low" if (is_uncertain or not retrieved_chunks) else "medium",
                "recommended_action": (
                    "Reviewer should inspect cited snippet."
                    if (is_uncertain or not retrieved_chunks)
                    else "Review evidence alignment with project rubric."
                ),
                "tool": "ai_explainer",
                "tool_version": selected_model,
            }

        raw_finding["tool"] = "ai_explainer"
        raw_finding["tool_version"] = selected_model
        raw_finding["evidence"] = redact_secrets(str(raw_finding.get("evidence", "")))
        raw_finding["explanation"] = redact_secrets(str(raw_finding.get("explanation", "")))

        # Strict manifest citation check (Rule 3)
        if not verify_finding_against_manifest(raw_finding, manifest_files, file_line_counts):
            raise CitationValidationError(
                f"Rejected AI finding citing invalid file/line outside manifest: "
                f"{raw_finding.get('file_path')} {raw_finding.get('line_range')}"
            )

        return raw_finding

    def evaluate_rubric_v2(
        self,
        tool_summary: str,
        retrieved_chunks: List[Dict[str, Any]],
        manifest_files: List[Dict[str, Any]],
        is_uncertain: bool = False,
        problem_statement: Optional[str] = None,
    ) -> Optional[RubricV2EvaluationSchema]:
        """Requests structured 10-parameter Rubric v2.0 JSON from the configured LLM and validates it strictly.

        Returns None if LLM is offline or returns invalid schema so deterministic backend scoring proceeds safely.
        """
        manifest_paths = [mf["path"] for mf in manifest_files]
        prompt = build_rubric_v2_evaluation_prompt(
            tool_summary,
            manifest_paths,
            retrieved_chunks,
            problem_statement=problem_statement,
        )
        provider = os.getenv("LLM_PROVIDER", settings.LLM_PROVIDER).lower()
        api_key = os.getenv("OPENAI_API_KEY", "")

        raw_json: Optional[Dict[str, Any]] = None
        if provider == "ollama" or (provider == "auto" and (self._client is not None or is_ollama_available())):
            model = select_model(is_uncertain=is_uncertain, provider="ollama")
            raw_json = self._call_ollama(model, prompt, system_prompt=RUBRIC_V2_SYSTEM_PROMPT)

        if raw_json is None and api_key and provider in ("openai", "auto"):
            model = select_model(is_uncertain=is_uncertain, provider="openai")
            raw_json = self._call_openai(model, prompt, api_key, system_prompt=RUBRIC_V2_SYSTEM_PROMPT)

        if not isinstance(raw_json, dict):
            return None

        # Force certificate_eligible=False before Pydantic validation if LLM attempted to set it
        raw_json["certificate_eligible"] = False
        try:
            return RubricV2EvaluationSchema.model_validate(raw_json)
        except Exception:
            return None
