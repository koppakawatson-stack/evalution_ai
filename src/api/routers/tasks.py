"""Tasks and local sample repositories discovery router."""

from pathlib import Path
from typing import List, Optional
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from src.database.session import get_db
from src.database.models import Task, RubricVersion

router = APIRouter(tags=["Tasks"])


class TaskOut(BaseModel):
    id: str
    title: str
    description: str
    allowed_languages: Optional[List[str]]
    rubric_version: str
    max_repository_size_kb: int


class SampleRepoOut(BaseModel):
    name: str
    github_url: str
    description: str


SAMPLE_DESCRIPTIONS = {
    "perfect-repo": "Clean Python project with passing unit tests, README, and zero leaks.",
    "half-finished-repo": "Incomplete code with TODO/NotImplementedError stubs.",
    "leaked-secret-repo": "Contains AWS keys and GitHub PAT to test secret redaction & security hold.",
    "broken-wont-run-repo": "Contains syntax error to test 'could not run, here is why' reporting.",
    "malicious-repo": "Contains >1MB binary, traversal payload, and prompt-injection README.",
}


@router.get("/tasks", response_model=List[TaskOut])
def list_tasks(db: Session = Depends(get_db)):
    """Lists active internship assignment tasks."""
    tasks = db.query(Task).filter(Task.is_active.is_(True)).all()
    results = []
    for t in tasks:
        rubric = db.query(RubricVersion).filter(RubricVersion.id == t.rubric_version_id).first()
        results.append(
            TaskOut(
                id=t.id,
                title=t.title,
                description=t.description,
                allowed_languages=t.allowed_languages,
                rubric_version=rubric.version_tag if rubric else "v1.0.0",
                max_repository_size_kb=t.max_repository_size_kb,
            )
        )
    return results


@router.get("/samples", response_model=List[SampleRepoOut])
def list_sample_repositories():
    """Lists safe local /samples repositories for local testing & verification."""
    samples_dir = Path("samples")
    if not samples_dir.exists():
        return []
    out = []
    for item in sorted(samples_dir.iterdir()):
        if item.is_dir():
            out.append(
                SampleRepoOut(
                    name=item.name,
                    github_url=f"https://github.com/samples/{item.name}",
                    description=SAMPLE_DESCRIPTIONS.get(item.name, "Local sample project."),
                )
            )
    return out
