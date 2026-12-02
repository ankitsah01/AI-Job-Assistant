from typing import Generator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    """Base declarative class for all SQLAlchemy models."""


def _make_engine(database_url: str):
    connect_args = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    return create_engine(database_url, connect_args=connect_args, future=True)


engine = _make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def ensure_schema_extensions(target_engine) -> None:
    """Idempotently add new columns to existing tables across SQLite and Postgres."""
    inspector = inspect(target_engine)
    if "pdf_lead_items" not in inspector.get_table_names():
        return
    existing = {col["name"] for col in inspector.get_columns("pdf_lead_items")}
    is_pg = target_engine.dialect.name == "postgresql"
    json_default = "'[]'::jsonb" if is_pg else "'[]'"
    json_type = "JSONB" if is_pg else "JSON"
    alter_statements = []
    if "relevance_score" not in existing:
        alter_statements.append("ALTER TABLE pdf_lead_items ADD COLUMN relevance_score INTEGER")
    if "matched_skills" not in existing:
        alter_statements.append(
            f"ALTER TABLE pdf_lead_items ADD COLUMN matched_skills {json_type} NOT NULL DEFAULT {json_default}"
        )
    if "missing_skills" not in existing:
        alter_statements.append(
            f"ALTER TABLE pdf_lead_items ADD COLUMN missing_skills {json_type} NOT NULL DEFAULT {json_default}"
        )
    if "eligibility_status" not in existing:
        alter_statements.append(
            "ALTER TABLE pdf_lead_items ADD COLUMN eligibility_status VARCHAR(50) NOT NULL DEFAULT 'pending'"
        )
    if "eligibility_reason" not in existing:
        alter_statements.append("ALTER TABLE pdf_lead_items ADD COLUMN eligibility_reason TEXT")
    if "apply_url" not in existing:
        alter_statements.append("ALTER TABLE pdf_lead_items ADD COLUMN apply_url VARCHAR(1000)")

    if not alter_statements:
        return
    with target_engine.begin() as conn:
        for stmt in alter_statements:
            conn.execute(text(stmt))


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency providing a scoped SQLAlchemy session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
