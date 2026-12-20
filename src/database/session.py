"""SQLAlchemy database engine, session factory, and local dev seeding."""

import logging
import uuid
from sqlalchemy import create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import StaticPool

from src.common.config import settings

logger = logging.getLogger("database.session")


def _create_resilient_engine():
    db_url = settings.DATABASE_URL
    if db_url.startswith("sqlite"):
        return create_engine(
            db_url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            future=True,
        )

    # Probe PostgreSQL connectivity; fall back to local SQLite file if local Docker DB is offline
    pg_engine = create_engine(
        db_url,
        echo=settings.DEBUG,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 2},
        future=True,
    )
    try:
        with pg_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return pg_engine
    except Exception as exc:
        logger.warning(
            "PostgreSQL unavailable (%s); falling back to local SQLite database evaluator_local.db",
            exc,
        )
        return create_engine(
            "sqlite:///./evaluator_local.db",
            connect_args={"check_same_thread": False},
            future=True,
        )


engine = _create_resilient_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db_and_seed():
    """Creates missing tables in local dev/SQLite mode and seeds default rubric & tasks."""
    import src.database.models  # noqa: F401
    from src.database.models import RubricVersion, Task

    if engine.dialect.name == "sqlite":
        Base.metadata.create_all(bind=engine)
        # Ensure new columns exist on existing local SQLite dev DBs
        with engine.begin() as conn:
            cols = {row[1] for row in conn.execute(text("PRAGMA table_info(reports)"))}
            if "parameter_evaluations_json" not in cols:
                conn.execute(text("ALTER TABLE reports ADD COLUMN parameter_evaluations_json JSON"))
            if "final_report_json" not in cols:
                conn.execute(text("ALTER TABLE reports ADD COLUMN final_report_json JSON"))
            sub_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(submissions)"))}
            if "problem_statement" not in sub_cols:
                conn.execute(text("ALTER TABLE submissions ADD COLUMN problem_statement TEXT"))

    db = SessionLocal()
    try:
        from src.orchestrator.rubric_v2 import RUBRIC_V2_PARAMETERS, CODE_QUALITY_SUBPARAMETERS

        # Preserve historical v1.0.0 rubric (marked inactive for new submissions)
        rubric_v1 = db.query(RubricVersion).filter(RubricVersion.version_tag == "v1.0.0").first()
        if not rubric_v1:
            rubric_v1 = RubricVersion(
                id=uuid.uuid4(),
                version_tag="v1.0.0",
                title="Internship Project Validation Rubric v1.0 (12-Parameter)",
                weights_json={
                    "functionality": 0.20,
                    "code_quality": 0.20,
                    "security": 0.20,
                    "performance": 0.20,
                    "architecture_docs": 0.20,
                },
                criteria_rules_json={
                    "functionality": {"fail_penalty": 25.0, "warn_penalty": 5.0},
                    "code_quality": {"fail_penalty": 25.0, "warn_penalty": 10.0},
                    "security": {"fail_penalty": 35.0, "warn_penalty": 10.0},
                    "performance": {"fail_penalty": 20.0, "warn_penalty": 10.0},
                    "architecture_docs": {"fail_penalty": 25.0, "warn_penalty": 10.0},
                },
                is_active=False,
            )
            db.add(rubric_v1)
            db.flush()
        else:
            rubric_v1.is_active = False

        # Seed active Rubric v2.0.0 (10-Parameter Evaluation System)
        rubric_v2 = db.query(RubricVersion).filter(RubricVersion.version_tag == "v2.0.0").first()
        if not rubric_v2:
            rubric_v2 = RubricVersion(
                id=uuid.uuid4(),
                version_tag="v2.0.0",
                title="Internship Project Validation Rubric v2.0 (10-Parameter)",
                weights_json={
                    "functionality": 0.20,
                    "code_quality": 0.20,
                    "security": 0.20,
                    "performance": 0.20,
                    "architecture_docs": 0.20,
                },
                criteria_rules_json={
                    "evaluation_version": "2.0",
                    "total_parameters": 10,
                    "maximum_score": 100,
                    "parameters": RUBRIC_V2_PARAMETERS,
                    "code_quality_sub_parameters": CODE_QUALITY_SUBPARAMETERS,
                },
                is_active=True,
            )
            db.add(rubric_v2)
            db.flush()

        default_tasks = [
            {
                "id": "task-python-intern-01",
                "title": "Python Microservice & Testing Assignment",
                "description": "Build a clean Python service with unit tests, secure credential handling, and setup docs.",
                "allowed_languages": ["Python"],
            },
            {
                "id": "task-fullstack-intern-02",
                "title": "Full-Stack Web & API Validation Project",
                "description": "Deliver a REST API + frontend project with automated tests, security hygiene, and README.",
                "allowed_languages": ["Python", "JavaScript", "TypeScript"],
            },
        ]
        for t in default_tasks:
            existing = db.query(Task).filter(Task.id == t["id"]).first()
            if not existing:
                db.add(
                    Task(
                        id=t["id"],
                        title=t["title"],
                        description=t["description"],
                        rubric_version_id=rubric_v2.id,
                        allowed_languages=t["allowed_languages"],
                        max_repository_size_kb=102400,
                        is_active=True,
                    )
                )
            elif existing.rubric_version_id == rubric_v1.id:
                # Point existing default tasks to Rubric v2.0 for all new evaluations
                existing.rubric_version_id = rubric_v2.id
        db.commit()
    except Exception as exc:
        logger.warning("Database seed skipped or failed: %s", exc)
        db.rollback()
    finally:
        db.close()
