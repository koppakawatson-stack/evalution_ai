import os
import uuid
import tempfile
from pathlib import Path
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.database.session import Base
from src.database.models import Manifest, Job, Submission
from src.common.security.path_validator import validate_repository_paths, is_safe_path, PathSecurityError
from src.orchestrator.manifest_generator import generate_manifest
from src.orchestrator.repo_fetcher import RepoFetcher, RepoFetchError


@pytest.fixture
def in_memory_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSession()

    # Seed job and submission
    sub_id = uuid.uuid4()
    job_id = uuid.uuid4()
    job = Job(id=job_id, submission_id=sub_id, commit_hash="11223344556677889900aabbccddeeff11223344", state="QUEUED")
    db.add(job)
    db.commit()

    yield db, str(job_id), "11223344556677889900aabbccddeeff11223344"
    db.close()


def test_path_validator_contained():
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        safe_file = root / "src" / "app.py"
        safe_file.parent.mkdir(parents=True)
        safe_file.write_text("print('hello')")

        assert is_safe_path(root, safe_file) is True
        assert is_safe_path(root, root / ".." / "outside.txt") is False


def test_manifest_generator_filters_oversized_and_binaries():
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        # Safe small file
        (root / "main.py").write_text("def hello(): pass")
        # Markdown file
        (root / "README.md").write_text("# Project")
        # Oversized file (> 1 MB)
        with open(root / "oversized.txt", "wb") as f:
            f.seek(1024 * 1024 + 10)
            f.write(b"a")
        # Binary file
        (root / "app.exe").write_bytes(b"\x00\x01\x02\x03")
        # Ignored directory file
        git_dir = root / ".git"
        git_dir.mkdir()
        (git_dir / "config").write_text("git config")

        manifest = generate_manifest(root, max_file_size_kb=1024)
        file_paths = [f["path"] for f in manifest["files"]]

        assert "main.py" in file_paths
        assert "README.md" in file_paths
        assert "oversized.txt" not in file_paths
        assert "app.exe" not in file_paths
        assert ".git/config" not in file_paths
        assert manifest["skipped_files"] >= 2


from unittest.mock import MagicMock
from src.storage.s3_client import StorageService

def test_malicious_sample_repo_handling(in_memory_db):
    db, job_id, commit_hash = in_memory_db
    malicious_sample_path = Path("samples/malicious-repo").resolve()

    mock_storage = MagicMock(spec=StorageService)
    mock_storage.archive_repository.return_value = f"repos/{job_id}/{commit_hash}.zip"

    fetcher = RepoFetcher(storage_service=mock_storage)
    result = fetcher.fetch_and_prepare(
        db=db,
        job_id=job_id,
        commit_hash=commit_hash,
        clone_url=str(malicious_sample_path),
    )

    assert result["success"] is True
    # Verify that the >1MB huge_blob.bin was filtered out of the manifest
    manifest_paths = [f["path"] for f in result["files"]]
    assert "huge_blob.bin" not in manifest_paths
    assert "traversal.py" in manifest_paths
    assert "README.md" in manifest_paths

    # Verify manifest was stored in database
    rec = db.query(Manifest).filter(Manifest.job_id == uuid.UUID(job_id)).first()
    assert rec is not None
    assert rec.commit_hash == commit_hash
    stored_paths = [f["path"] for f in rec.files_json]
    assert "huge_blob.bin" not in stored_paths


def test_symlink_breakout_neutralized():
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        outside = root.parent / "secret_outside.txt"
        outside.write_text("SUPER_SECRET")
        
        # Create evil symlink inside repo pointing outside
        evil_symlink = root / "evil_link.txt"
        try:
            os.symlink(outside, evil_symlink)
            safe_count, rejected_symlinks = validate_repository_paths(root)
            assert rejected_symlinks == 1
            assert not evil_symlink.exists() or not evil_symlink.is_symlink()
        except OSError:
            # On Windows without Developer Mode, symlink creation might require privileges; skip symlink creation check
            pass
