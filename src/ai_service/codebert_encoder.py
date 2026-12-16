"""CodeBERT (`microsoft/codebert-base`) encoder for source code understanding & semantic similarity.

Generates 768-dimensional mean-pooled embeddings using Hugging Face `transformers` + `torch`,
with thread-safe lazy initialization and graceful offline fallback when weights are not cached.
"""

import logging
import math
import os
import threading
from typing import List, Optional

from src.common.config import settings

logger = logging.getLogger("ai_service.codebert")

CODEBERT_DIM = 768


class CodeBERTEncoder:
    """Lazy-loading wrapper around microsoft/codebert-base."""

    def __init__(self, model_name: str = settings.CODEBERT_MODEL):
        self.model_name = model_name
        self._lock = threading.Lock()
        self._tokenizer = None
        self._model = None
        self._load_attempted = False
        self._available = False

    def is_available(self) -> bool:
        if not settings.ENABLE_CODEBERT or os.getenv("CODEBERT_OFFLINE_ONLY") == "1":
            return False
        self._ensure_loaded()
        return self._available

    def _ensure_loaded(self) -> None:
        if self._load_attempted:
            return
        with self._lock:
            if self._load_attempted:
                return
            self._load_attempted = True
            try:
                import torch  # noqa: F401
                from transformers import AutoTokenizer, AutoModel

                local_only = os.getenv("CODEBERT_AUTO_DOWNLOAD", "0") != "1"
                self._tokenizer = AutoTokenizer.from_pretrained(
                    self.model_name,
                    local_files_only=local_only,
                )
                self._model = AutoModel.from_pretrained(
                    self.model_name,
                    local_files_only=local_only,
                )
                self._model.eval()
                self._available = True
                logger.info("CodeBERT model '%s' loaded successfully.", self.model_name)
            except Exception as exc:
                logger.warning(
                    "CodeBERT '%s' unavailable locally (%s); using deterministic lexical-semantic fallback.",
                    self.model_name,
                    exc,
                )
                self._available = False

    def encode(self, text: str, max_length: int = 512) -> Optional[List[float]]:
        """Encodes source code or natural-language query into an L2-normalized 768-dim CodeBERT vector."""
        if not text or not self.is_available():
            return None

        import torch

        inputs = self._tokenizer(
            text,
            return_tensors="pt",
            truncation=True,
            max_length=max_length,
            padding=True,
        )
        with torch.no_grad():
            outputs = self._model(**inputs)
            # Attention-masked mean pooling over token hidden states
            mask = inputs["attention_mask"].unsqueeze(-1).expand(outputs.last_hidden_state.size()).float()
            summed = torch.sum(outputs.last_hidden_state * mask, dim=1)
            counts = torch.clamp(mask.sum(dim=1), min=1e-9)
            pooled = (summed / counts).squeeze(0)
            norm = torch.norm(pooled, p=2)
            if norm.item() > 0:
                pooled = pooled / norm
            return [float(x) for x in pooled.tolist()]

    @staticmethod
    def cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
        if not vec_a or not vec_b or len(vec_a) != len(vec_b):
            return 0.0
        dot = sum(a * b for a, b in zip(vec_a, vec_b))
        na = math.sqrt(sum(a * a for a in vec_a))
        nb = math.sqrt(sum(b * b for b in vec_b))
        if na == 0.0 or nb == 0.0:
            return 0.0
        return dot / (na * nb)


# Singleton encoder shared across RAG indexing and reranking
codebert_encoder = CodeBERTEncoder()
