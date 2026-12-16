"""Cross-submission similarity & plagiarism flagging service (Phase 9).

Compares source code token k-shingles across submissions targeting the same task_id.
Surfaces high similarity strictly as a flag for human reviewers — NEVER as an automatic verdict.
"""

import re
import uuid
from typing import Dict, Any, List, Set
from sqlalchemy.orm import Session

from src.database.models import CodeChunk, Job, Submission


def _token_shingles(text: str, k: int = 5) -> Set[str]:
    tokens = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*|\d+", text)
    if len(tokens) < k:
        return {" ".join(tokens)} if tokens else set()
    return {" ".join(tokens[i : i + k]) for i in range(len(tokens) - k + 1)}


def compute_jaccard_similarity(text_a: str, text_b: str, k: int = 5) -> float:
    sa = _token_shingles(text_a, k=k)
    sb = _token_shingles(text_b, k=k)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def check_plagiarism_for_job(
    db: Session,
    job_id: str,
    similarity_threshold: float = 0.65,
) -> Dict[str, Any]:
    """Compares job's code chunks against peer student submissions on the same task."""
    job_uuid = uuid.UUID(job_id) if isinstance(job_id, str) else job_id
    job = db.query(Job).filter(Job.id == job_uuid).first()
    if not job:
        return {"flagged": False, "max_similarity": 0.0, "matches": []}

    sub = db.query(Submission).filter(Submission.id == job.submission_id).first()
    if not sub:
        return {"flagged": False, "max_similarity": 0.0, "matches": []}

    own_chunks = db.query(CodeChunk).filter(CodeChunk.job_id == job_uuid).all()
    own_code = "\n".join(c.content for c in own_chunks if c.chunk_type in ("function", "class", "module"))
    if not own_code.strip():
        return {"flagged": False, "max_similarity": 0.0, "matches": []}

    # Find peer submissions on the same task from different students
    peer_subs = (
        db.query(Submission)
        .filter(
            Submission.task_id == sub.task_id,
            Submission.student_id != sub.student_id,
        )
        .all()
    )

    matches: List[Dict[str, Any]] = []
    max_sim = 0.0

    for peer in peer_subs:
        peer_job = (
            db.query(Job)
            .filter(Job.submission_id == peer.id)
            .order_by(Job.created_at.desc())
            .first()
        )
        if not peer_job:
            continue

        peer_chunks = db.query(CodeChunk).filter(CodeChunk.job_id == peer_job.id).all()
        peer_code = "\n".join(c.content for c in peer_chunks if c.chunk_type in ("function", "class", "module"))
        if not peer_code.strip():
            continue

        sim = round(compute_jaccard_similarity(own_code, peer_code), 4)
        if sim > max_sim:
            max_sim = sim
        if sim >= similarity_threshold:
            matches.append({
                "matched_submission_id": str(peer.id),
                "matched_student_id": peer.student_id,
                "matched_job_id": str(peer_job.id),
                "similarity": sim,
            })

    return {
        "flagged": len(matches) > 0,
        "max_similarity": max_sim,
        "threshold": similarity_threshold,
        "matches": matches,
        "note": "Advisory similarity flag for human reviewer inspection only; never an automatic penalty.",
    }
