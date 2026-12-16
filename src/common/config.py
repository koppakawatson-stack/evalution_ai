"""Application configuration loaded from environment variables with safe defaults."""

import os
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # App
    PROJECT_NAME: str = "Internship Repo Evaluator"
    DEBUG: bool = False
    ALLOW_DEV_HEADER_AUTH: bool = os.getenv("ALLOW_DEV_HEADER_AUTH", "false").lower() == "true"
    INTERNAL_GATEWAY_SECRET: str = os.getenv("INTERNAL_GATEWAY_SECRET", "")
    API_V1_STR: str = "/api/v1"
    SECRET_KEY: str = os.getenv("SECRET_KEY", "super-secret-key-change-in-production-evaluation-platform")

    # Database (Postgres with pgvector)
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg://evaluator_user:evaluator_password@localhost:5432/evaluator_db",
    )

    # RabbitMQ Quorum Queue Architecture
    RABBITMQ_URL: str = os.getenv(
        "RABBITMQ_URL",
        "amqp://guest:guest@localhost:5672/",
    )
    RABBITMQ_EXCHANGE: str = "evaluation.exchange"
    RABBITMQ_MAIN_QUEUE: str = "evaluation.jobs"
    RABBITMQ_RETRY_QUEUE: str = "evaluation.retry"
    RABBITMQ_DLQ: str = "evaluation.dlq"
    MAX_JOB_RETRIES: int = 3
    RETRY_DELAY_MS: int = 5000  # 5s backoff for retry queue

    # MinIO / S3
    MINIO_ENDPOINT: str = os.getenv("MINIO_ENDPOINT", "localhost:9000")
    MINIO_ACCESS_KEY: str = os.getenv("MINIO_ACCESS_KEY", "minioadmin")
    MINIO_SECRET_KEY: str = os.getenv("MINIO_SECRET_KEY", "minioadmin")
    MINIO_SECURE: bool = False
    MINIO_BUCKET_NAME: str = "evaluator-artifacts"

    # GitHub App Integration
    GITHUB_APP_ID: str = os.getenv("GITHUB_APP_ID", "")
    GITHUB_PRIVATE_KEY: str = os.getenv("GITHUB_PRIVATE_KEY", "")
    GITHUB_INSTALLATION_ID: str = os.getenv("GITHUB_INSTALLATION_ID", "")
    GITHUB_API_BASE_URL: str = os.getenv("GITHUB_API_BASE_URL", "https://api.github.com")

    # Repository Limits
    MAX_REPOSITORY_SIZE_KB: int = int(os.getenv("MAX_REPOSITORY_SIZE_KB", "102400"))  # 100 MB max
    MAX_REPOSITORY_FILES: int = int(os.getenv("MAX_REPOSITORY_FILES", "1000"))
    MAX_FILE_SIZE_KB: int = int(os.getenv("MAX_FILE_SIZE_KB", "1024"))  # 1 MB individual file

    # AI, CodeBERT & Ollama RAG Configuration
    CODEBERT_MODEL: str = os.getenv("CODEBERT_MODEL", "microsoft/codebert-base")
    ENABLE_CODEBERT: bool = os.getenv("ENABLE_CODEBERT", "true").lower() == "true"
    OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    OLLAMA_EMBED_MODEL: str = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
    OLLAMA_FAST_MODEL: str = os.getenv("OLLAMA_FAST_MODEL", "qwen2.5-coder:7b")
    OLLAMA_STRONG_MODEL: str = os.getenv("OLLAMA_STRONG_MODEL", "qwen2.5-coder:14b")
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "auto")  # auto | ollama | openai
    RAG_CANDIDATE_K: int = int(os.getenv("RAG_CANDIDATE_K", "15"))
    RAG_TOP_K: int = int(os.getenv("RAG_TOP_K", "5"))
    MAX_LLM_COST_USD_PER_SUBMISSION: float = float(os.getenv("MAX_LLM_COST_USD_PER_SUBMISSION", "0.25"))

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
    )


settings = Settings()
