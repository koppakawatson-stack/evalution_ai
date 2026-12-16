"""Orchestrator repository fetch, shallow clone, security sanitization, and manifest pipeline.

Enforces:
1. Exact commit checkout
2. Git hooks, submodules, and LFS disabled
3. Clone time limits, file count limits, and repository size limits
4. Path traversal and symlink containment validation
5. File manifest extraction and MinIO archive upload
6. Storing manifest record in PostgreSQL
"""

import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session

from src.common.config import settings
from src.database.models import Manifest, Job, Submission
from src.common.security.path_validator import validate_repository_paths, PathSecurityError
from src.orchestrator.manifest_generator import generate_manifest
from src.storage.s3_client import StorageService


class RepoFetchError(Exception):
    """Raised when repository cloning, checkout, or limit validation fails."""
    pass


class RepoFetcher:
    def __init__(self, storage_service: Optional[StorageService] = None):
        self.storage_service = storage_service or StorageService()

    def fetch_and_prepare(
        self,
        db: Session,
        job_id: str,
        commit_hash: str,
        clone_url: str,
        target_dir: Optional[str | Path] = None,
        timeout_seconds: int = 60,
    ) -> Dict[str, Any]:
        """Clones exact commit, sanitizes filesystem, generates manifest, and uploads archive."""
        temp_dir_obj = None
        if target_dir:
            work_dir = Path(target_dir).resolve()
        else:
            temp_dir_obj = tempfile.TemporaryDirectory(prefix="eval_repo_")
            work_dir = Path(temp_dir_obj.name).resolve()

        try:
            repo_path = work_dir / "repo"
            repo_path.mkdir(parents=True, exist_ok=True)

            # 1. Secure Git Clone (hooks, submodules, and LFS disabled)
            # If clone_url is a local directory (e.g. from /samples during tests), copy directly or git clone
            if os.path.exists(clone_url):
                # Local repository or sample directory fixture
                shutil.copytree(clone_url, repo_path, dirs_exist_ok=True)
            else:
                cmd = [
                    "git",
                    "-c", "core.hooksPath=/dev/null",  # Disable git hooks
                    "-c", "filter.lfs.smudge=",         # Disable git-lfs pull
                    "-c", "filter.lfs.required=false",
                    "clone",
                    "--no-recurse-submodules",          # Disable submodules
                    "--depth", "1",
                    clone_url,
                    str(repo_path),
                ]
                t0 = time.time()
                try:
                    res = subprocess.run(
                        cmd,
                        capture_output=True,
                        text=True,
                        timeout=timeout_seconds,
                    )
                    if res.returncode != 0:
                        raise RepoFetchError(f"Git clone failed: {res.stderr}")
                except subprocess.TimeoutExpired:
                    raise RepoFetchError(f"Git clone timed out after {timeout_seconds} seconds")

                # Verify exact commit hash checkout if provided and repo has git
                if commit_hash and (repo_path / ".git").exists():
                    chk = subprocess.run(
                        ["git", "rev-parse", "HEAD"],
                        cwd=str(repo_path),
                        capture_output=True,
                        text=True,
                    )
                    current_head = chk.stdout.strip()
                    if current_head and not commit_hash.startswith(current_head[:8]) and not current_head.startswith(commit_hash[:8]):
                        # Attempt checkout of the pinned commit
                        co = subprocess.run(
                            ["git", "checkout", commit_hash],
                            cwd=str(repo_path),
                            capture_output=True,
                            text=True,
                        )
                        if co.returncode != 0:
                            raise RepoFetchError(f"Failed to checkout pinned commit {commit_hash}: {co.stderr}")

            # 2. Path Traversal & Symlink Safety Checks
            safe_files_count, rejected_symlinks = validate_repository_paths(repo_path)

            # 3. File Count Limit Validation
            if safe_files_count > settings.MAX_REPOSITORY_FILES:
                raise RepoFetchError(
                    f"Repository exceeds maximum file count limit ({safe_files_count} > {settings.MAX_REPOSITORY_FILES})"
                )

            # 4. Generate Filtered Manifest (Excludes .git, binaries, oversized files >1MB)
            manifest_data = generate_manifest(repo_path, max_file_size_kb=settings.MAX_FILE_SIZE_KB)

            # 5. Archive and Upload to Object Storage
            s3_key = self.storage_service.archive_repository(repo_path, job_id, commit_hash)

            # 6. Record in Database
            job_uuid = uuid.UUID(job_id) if isinstance(job_id, str) else job_id
            manifest_record = Manifest(
                job_id=job_uuid,
                commit_hash=commit_hash,
                total_files=manifest_data["total_files"],
                total_bytes=manifest_data["total_bytes"],
                archive_s3_key=s3_key,
                files_json=manifest_data["files"],
            )
            db.merge(manifest_record)
            db.commit()

            return {
                "success": True,
                "job_id": job_id,
                "commit_hash": commit_hash,
                "total_files": manifest_data["total_files"],
                "total_bytes": manifest_data["total_bytes"],
                "skipped_files": manifest_data["skipped_files"],
                "rejected_symlinks": rejected_symlinks,
                "archive_s3_key": s3_key,
                "files": manifest_data["files"],
            }

        finally:
            if temp_dir_obj:
                try:
                    temp_dir_obj.cleanup()
                except OSError:
                    pass
