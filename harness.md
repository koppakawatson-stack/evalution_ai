# Project Harness (`harness.md`) — Strict Project-Scoped Specification

> **SCOPE LOCK:** Everything in this harness applies **exclusively** inside this repository (`evalution_2`). Any agent, test runner, or script operating under this harness **MUST NOT** read, write, execute, clone, symlink, or route outside the project root (`PROJECT_ROOT`), must never execute untrusted code on the host, and must never alter deterministic scoring or certificate rules.

---

## 1. Hard Project Boundaries ("Cannot Go Out From This Project")

1. **Filesystem Containment (`PROJECT_ROOT` Lock):**
   - All harness reads/writes (`--file`, `--input`) are enforced via `resolve_in_project()` in `harness.py`, backed by `is_safe_path()` in `src/common/security/path_validator.py`. Any path containing `..` traversal or resolving outside `PROJECT_ROOT` raises `PathSecurityError`.
   - Cloned repositories are checked by `validate_repository_paths()` (`src/common/security/path_validator.py`), which neutralizes escaping symlinks and rejects traversal outside the temporary workspace.
   - Local development evaluation without Docker is strictly restricted to the five repositories inside `samples/` (`perfect-repo`, `half-finished-repo`, `leaked-secret-repo`, `broken-wont-run-repo`, `malicious-repo`). `run_harness()` rejects any sample name whose resolved directory is not a direct child of `samples/`.

2. **Network & URL Containment:**
   - `validate_and_parse_github_url()` (`src/common/security/url_validator.py`) accepts **only** `https://github.com/<owner>/<repo>` (rejecting non-HTTPS, external hosts, embedded credentials, custom ports, and subpaths).
   - Untrusted code execution inside `SandboxDriver.build_docker_command()` (`src/orchestrator/sandbox_driver.py`) enforces `--network none`, `--read-only`, `--user 10001:10001`, `--cap-drop ALL`, `--security-opt no-new-privileges:true`, `--cpus 1.0`, `--memory 512m`, `--pids-limit 64`, and `--rm`.

3. **Prompt & Citation Containment:**
   - All repository snippets sent to LLMs (`src/ai_service/prompt_templates.py`) are fenced inside `<<<UNTRUSTED_REPO_DATA>>>` / `<<<END_UNTRUSTED_REPO_DATA>>>` blocks.
   - `verify_finding_against_manifest()` (`src/ai_service/llm_client.py`) rejects any AI finding (`CitationValidationError`) citing a `file_path` or `line_range` absent from the job's `Manifest`.

4. **Secret & Auth Containment:**
   - `redact_secrets()` (`src/common/security/secret_redactor.py`) masks AWS keys, GitHub PATs, private keys, JWTs, and generic API secrets before database storage or LLM transmission.
   - `get_current_user()` (`src/common/security/auth.py`) rejects `X-Student-Id` / `X-User-Role` header authentication unless `DEBUG=True`, `ALLOW_DEV_HEADER_AUTH=True`, or a constant-time-verified `X-Internal-Gateway-Secret` header is provided.

---

## 2. Three Trust Zones & Allowed Data Flow

| Zone | Modules in This Repo | Capabilities & Restrictions |
|---|---|---|
| **Trusted Zone** | `src/api/`, `src/services/`, `src/orchestrator/`, `src/ai_service/`, `src/database/`, `src/queue/`, `src/storage/` | Holds DB, RabbitMQ, MinIO, GitHub App, and LLM config. **Never** executes student code directly. Validates sandbox JSON strictly against `src/common/schemas/sandbox_report.schema.json` and `finding.schema.json`. |
| **Untrusted Zone** | `docker/sandbox/Dockerfile.sandbox`, `docker/sandbox/runner-entrypoint.sh` | Runs as non-root `sandboxuser` (`10001:10001`), `--network none`, read-only rootfs, no secrets, no host mounts, destroyed after every job (`--rm`). |
| **Presentation Zone** | `web/` (React 18 + Tailwind CSS + Vite, built to `web/dist/`) | Submits repos, polls `/api/v1/jobs/{job_id}`, renders 5-area & 12-parameter reports, downloads `.md`/`.json`, and gates certificate eligibility on human reviewer approval. |

---

## 3. Non-Negotiable Scoring & Certificate Rules

1. **Deterministic Scoring Only:**
   - 5-Area Rubric (`src/orchestrator/scoring_engine.py`): `functionality`, `code_quality`, `security`, `performance`, `architecture_docs` weighted `20%` each.
   - Rubric v2.0 (`src/orchestrator/rubric_v2.py`): 10 main parameters totaling `100.0` marks (Parameter 3 Code Quality = 20 marks composed of 4 sub-parameters: Maintainability, Functionality, Correctness, Code Structure & Architecture). Historical v1.0 (`src/orchestrator/rubric_12param.py`) reports remain preserved without recalculation.
   - Score Bands (`determine_score_band`): `90–100` `Excellent`, `75–89` `Good`, `60–74` `Needs improvement`, `< 60` `Not approved`.
   - **Zero AI Score Influence:** Findings with `tool == "ai_explainer"` are explicitly skipped in both `calculate_report_scores()` and `build_12_parameter_evaluations()`.
2. **Human Review & Certificate Gate (`src/api/routers/reviews.py`):**
   - Critical security failures trigger `has_critical_security_hold = True` and route to `needs_review`.
   - `certificate_eligible` is set to `True` **only** by an explicit human reviewer `approved` (or approving `override`) decision with a mandatory justification reason and `AuditLog` entry.
   - Plagiarism checks (`src/orchestrator/plagiarism.py`) surface advisory similarity flags only—never automatic penalties.
3. **Broken Repositories (`broken-wont-run-repo`):**
   - Unrunnable projects produce `execution_status = "could_not_run"` with diagnostic `could_not_run_reason` and `needs_manual_review` findings.
4. **Job Idempotency & Queue Hygiene (`src/services/submission_service.py`, `src/queue/`):**
   - Unique DB constraint `uq_submission_commit` on `(submission_id, commit_hash)`.
   - RabbitMQ messages on `evaluation.jobs` carry strictly `{"job_id", "commit_hash"}` via the `OutboxEvent` transactional outbox (`evaluation.retry` + `evaluation.dlq`).

---

## 4. Verified Project Map (Only Files Inside `evalution_2`)

- **Entrypoints & Config:** `src/api/main.py`, `src/common/config.py`, `src/common/utils.py`, `run_local.py`, `start_local.bat`, `Makefile`, `pyproject.toml`, `.env.example`, `.gitignore`
- **API Routers:** `src/api/routers/{health,metrics,tasks,submissions,jobs,reports,reviews}.py`
- **Database & Migrations:** `src/database/session.py`, `src/database/models/__init__.py`, `alembic.ini`, `alembic/env.py`, `alembic/versions/0001`–`0004`
- **Security & Schemas:** `src/common/security/{auth,path_validator,secret_redactor,url_validator}.py`, `src/common/schemas/{finding,sandbox_report}.schema.json`
- **Orchestrator & Parsers:** `src/orchestrator/{worker,pipeline,repo_fetcher,manifest_generator,sandbox_driver,scoring_engine,rubric_12param,plagiarism}.py`, `src/orchestrator/parsers/{junit_parser,sarif_parser}.py`
- **AI & Strong RAG:** `src/ai_service/{chunker,codebert_encoder,embeddings,retriever,prompt_templates,llm_client}.py`
- **Queue & Storage:** `src/queue/{topology,outbox_publisher}.py`, `src/storage/s3_client.py`
- **Docker & Ops:** `docker/docker-compose.yml`, `docker/Dockerfile.{api,orchestrator}`, `docker/sandbox/{Dockerfile.sandbox,runner-entrypoint.sh}`, `monitoring/{prometheus.yml,alerts.yml,grafana-dashboard.json}`, `scripts/backup_postgres.sh`, `docs/{sandbox-gvisor.md,sandbox-security-checklist.md}`
- **Frontend:** `web/src/App.jsx`, `web/package.json`, `web/vite.config.js`, `web/tailwind.config.js`
- **Harness & Encrypted Bundle:** `harness.py`, `harness_config.enc`
- **Samples & Tests:** `samples/{perfect-repo,half-finished-repo,leaked-secret-repo,broken-wont-run-repo,malicious-repo}/`, `tests/conftest.py`, `tests/unit/*`, `tests/integration/*`, `tests/load/k6_submission_load.js`

---

## 5. Standard Project-Only Verification Commands

```bash
# 1. Run full unit + integration test suite (must pass 100%)
python -m pytest tests/unit tests/integration -v

# 2. Decrypt & inspect the project-confined harness configuration
python harness.py decrypt --file harness_config.enc

# 3. Execute the end-to-end sample evaluation harness (strictly inside ./samples/)
python harness.py run --file harness_config.enc

# 4. Build the React + Tailwind frontend bundle (inside ./web/)
cd web && npm run build

# 5. Start the unified local portal & background API (http://127.0.0.1:8000/)
python run_local.py
```

---

## 6. Out-of-Scope / Forbidden Actions

- **Do NOT** access, modify, or execute files outside `PROJECT_ROOT`.
- **Do NOT** execute external student repositories on the host OS.
- **Do NOT** use mutable Docker tags (`:latest`); pin images by exact `@sha256:` digest.
- **Do NOT** allow LLMs to assign numeric marks, override rubric weights, or grant certificate eligibility.
- **Do NOT** commit plaintext credentials, `.env`, `evaluator_local.db`, or `web/node_modules/`.
