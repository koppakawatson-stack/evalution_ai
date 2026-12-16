# Sandbox & Platform Security Review Checklist (Phase 10)

- [x] **No Host Execution:** Student code never runs directly on host/API servers; local dev tests use `/samples` strictly via static AST/sandbox checks.
- [x] **Non-Root Container:** Sandbox executes as `UID/GID 10001:10001` (`sandboxuser`).
- [x] **Zero Network Access:** `--network none` blocks outbound internet, internal DB/Redis/RabbitMQ, and cloud metadata (`169.254.169.254`).
- [x] **Read-Only Root Filesystem:** `--read-only` with bounded `noexec,nosuid` `/tmp` tmpfs.
- [x] **Capability Drop & Privilege Prevention:** `--cap-drop ALL --security-opt no-new-privileges:true`.
- [x] **Resource & Time Bounds:** `--cpus=1.0 --memory=512m --pids-limit=64` + wall-clock container timeout.
- [x] **Container Destruction:** `--rm` destroys container immediately after job completion.
- [x] **No Secrets or Docker Socket in Sandbox:** Zero env vars/credentials/Docker sockets mounted inside sandbox.
- [x] **Git Clone Hardening:** `core.hooksPath=/dev/null`, `--no-recurse-submodules`, `git-lfs` disabled, symlink breakout & `../` traversal checks enforced.
- [x] **Untrusted Schema Validation:** Orchestrator validates `sandbox_report.json` and `finding` payloads strictly via JSON Schema before persisting.
- [x] **Secret Redaction:** AWS keys, GitHub tokens, private keys, JWTs, and API secrets redacted before DB storage or LLM calls.
- [x] **Prompt Injection & Citation Fence:** Untrusted text enclosed in `<<<UNTRUSTED_REPO_DATA>>>`; findings citing unknown files/lines rejected; scores strictly deterministic.
- [x] **gVisor / Firecracker Upgrade Path:** Documented in `docs/sandbox-gvisor.md`.
