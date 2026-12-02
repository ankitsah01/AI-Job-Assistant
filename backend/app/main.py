from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    ai_routes,
    applications,
    auth,
    dashboard,
    gmail,
    health,
    jobs,
    leads,
    profile,
    resumes,
    templates,
)
from app.config import settings
from app.database.seed import seed_initial_data
from app.database.session import Base, SessionLocal, engine, ensure_schema_extensions
from app.services.scheduler import start_scheduler, stop_scheduler
from app.utils.logging import setup_logging


@asynccontextmanager
async def lifespan(_app: FastAPI):
    setup_logging()
    Base.metadata.create_all(bind=engine)
    ensure_schema_extensions(engine)
    db = SessionLocal()
    try:
        seed_initial_data(db)
    finally:
        db.close()
    start_scheduler()
    try:
        yield
    finally:
        stop_scheduler()


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(profile.router)
    app.include_router(gmail.router)
    app.include_router(jobs.router)
    app.include_router(ai_routes.router)
    app.include_router(resumes.router)
    app.include_router(applications.router)
    app.include_router(templates.router)
    app.include_router(dashboard.router)
    app.include_router(leads.router)

    return app


app = create_app()
