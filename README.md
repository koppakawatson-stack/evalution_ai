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

## Directory Layout
- `docker/`: Docker Compose configuration and container definitions pinned by SHA256 digest.
- `src/api/`: FastAPI gateway routers and dependency injection.
- `src/orchestrator/`: Background job processing, repo ingestion, sandbox manager, and scoring engine.
- `src/database/`: SQLAlchemy 2.0 models, Alembic migrations, and pgvector types.
- `src/common/`: Shared schemas, config, and security sanitizers (secret redaction, path traversal checks).
- `samples/`: Test fixtures used for local validation:
  - `perfect-repo`: Clean code with complete functionality and tests.
  - `half-finished-repo`: Incomplete features and stubbed tests.
  - `leaked-secret-repo`: Accidental API credentials and tokens.
  - `broken-wont-run-repo`: Syntax error / broken setup to test "could not run" handling.
  - `malicious-repo`: Path traversal payloads, large files (>1MB), and prompt injection README overrides.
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

### 5. API Health Check
Once running, verify API liveliness:
```bash
curl http://localhost:8000/health
```
API Documentation is available at `http://localhost:8000/docs`.

