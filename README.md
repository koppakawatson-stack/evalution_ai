# AI-Powered GitHub Repository Validation Platform

An automated, evidence-based internship project evaluation engine with three distinct trust zones, deterministic rubric scoring, strict JSON schema validation, and human reviewer workflows.

## Trust Boundaries
1. **Trusted Zone**:
   - FastAPI API Gateway (Modular monolith)
   - Orchestrator Worker (Holds GitHub App credentials, DB credentials, S3/MinIO keys, and LLM keys)
   - PostgreSQL 16 with `pgvector`
   - RabbitMQ with Quorum queues and Dead-Letter Queue (DLQ)
   - MinIO Object Storage (S3-compatible)
2. **Untrusted Zone (Sandbox Runner)**:
   - Dedicated Docker container: non-root (`sandboxuser`), `--network none`, read-only base filesystem, strict CPU/memory/PIDs limits.
   - Destroyed after every job.
   - Emits standardized report files (JUnit XML, SARIF, exit codes) validated strictly by orchestrator JSON schemas.
3. **AI Service Module**:
   - Summarizes and explains verified tool findings using RAG (pgvector embeddings + Tree-sitter chunking).
   - **Never assigns scores or approves certificates.**

---

## Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend Portal** | React 18, Tailwind CSS 3, PostCSS, Vite (built bundle served by FastAPI at `/`) |
| **Backend API & Auth** | Python 3.12+, FastAPI, Uvicorn, Pydantic v2 / `pydantic-settings`, PyJWT + `cryptography`, HTTPX, `jsonschema` |
| **Database & Migrations** | PostgreSQL 16 + `pgvector` (with SQLite local dev fallback), SQLAlchemy 2.0, Alembic, Psycopg 3 |
| **Queue & Object Storage** | RabbitMQ 3.13 (Quorum, Retry & DLQ), `aio-pika`, Transactional Outbox, MinIO (S3-compatible) |
| **Untrusted Sandbox & Scanners** | Docker (non-root, `--network none`, `--read-only`, `--cap-drop ALL`, optional gVisor `runsc`), Pytest (`8.2.2`), Semgrep (`1.78.0`), `defusedxml`, Secret Redactor, Token k-shingle Plagiarism Detector |
| **Deterministic Scoring** | Python `Decimal` rule engine: 5-area weighted rubric (20% each) + Rubric v2.0 10-parameter evaluator (with 4 Code Quality sub-parameters) & v1.0 historical support |
| **AI & Strong RAG Pipeline** | CodeBERT (`microsoft/codebert-base`), `transformers` + `torch`, 1536-dim hybrid embeddings (`pgvector` + BM25 + Reciprocal Rank Fusion + CodeBERT reranker), Ollama (`qwen2.5-coder:7b` / `14b`, `nomic-embed-text`) & OpenAI-compatible routing, anti-injection fences, manifest citation verification |
| **Observability & Ops** | Prometheus (`/metrics`), Grafana dashboards & DLQ alerts, `k6` load testing, Docker Compose (SHA-256 digest-pinned), `pg_dump` backup script |

---

## Directory Layout
- `docker/`: Docker Compose configuration and container definitions pinned by SHA256 digest.
- `src/api/`: FastAPI gateway routers (`/submissions`, `/jobs`, `/reports`, `/reviews`, `/tasks`, `/metrics`, `/health`).
- `src/orchestrator/`: Background job pipeline, repo ingestion, sandbox driver, deterministic 5-area & 12-parameter scoring, plagiarism flagging.
- `src/ai_service/`: AST/Markdown chunker, CodeBERT encoder, hybrid BM25+RRF+pgvector retriever, Ollama/OpenAI LLM client.
- `src/database/`: SQLAlchemy 2.0 models, Alembic migrations (`0001`–`0004`), and `pgvector` columns.
- `src/common/`: Shared JSON schemas, config, and security sanitizers (secret redaction, path traversal, URL/SSRF, auth).
- `web/`: React + Tailwind CSS student & reviewer portal.
- `monitoring/` & `scripts/`: Prometheus, Grafana dashboard, alerts, k6 load script, DB backup script.
- `harness.py` & `harness_config.enc`: Automated evaluation test harness and Fernet-encrypted configuration bundle.
- `samples/`: Test fixtures used for local validation (`perfect-repo`, `half-finished-repo`, `leaked-secret-repo`, `broken-wont-run-repo`, `malicious-repo`).
- `tests/`: Automated unit and integration tests.

---

## Getting Started

### 1. Requirements
- Python 3.12+
- Docker & Docker Compose
- Git

### 2. Running with Docker Compose
```bash
# Start all trusted services
make up
# Or directly:
docker-compose -f docker/docker-compose.yml up -d
```

### 3. Running Database Migrations
```bash
make migrate
# Or directly:
alembic upgrade head
```

### 4. Running the Tests
```bash
make test
# Or directly:
python -m pytest tests/unit -v
```

### 5. API Health Check & Portal
Once running, verify API liveliness:
```bash
curl http://localhost:8000/health
```
- Student & Reviewer Portal: `http://localhost:8000/`
- API Documentation: `http://localhost:8000/docs`

### 6. Running the Encrypted Evaluation Harness
Encrypt configuration/metadata into `harness_config.enc` and execute the end-to-end sample harness:
```bash
# Inspect decrypted harness config (set HARNESS_PASSPHRASE for custom secrets)
python harness.py decrypt --file harness_config.enc

# Run full evaluation harness across /samples/*
python harness.py run --file harness_config.enc
```

