"""Trusted FastAPI API Gateway entrypoint."""

from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from src.common.config import settings
from src.database.session import init_db_and_seed
from src.api.routers import health, submissions, jobs, tasks, reports, reviews, metrics


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db_and_seed()
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Trusted backend monolith for repository validation and intern evaluation",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Attach API & observability routers
app.include_router(health.router)
app.include_router(metrics.router)
app.include_router(tasks.router, prefix=settings.API_V1_STR)
app.include_router(submissions.router, prefix=settings.API_V1_STR)
app.include_router(jobs.router, prefix=settings.API_V1_STR)
app.include_router(reports.router, prefix=settings.API_V1_STR)
app.include_router(reviews.router, prefix=settings.API_V1_STR)


@app.get("/api")
def root():
    return {
        "message": "AI-powered GitHub repository validation platform API",
        "docs": "/docs",
        "health": "/health",
        "metrics": "/metrics",
    }


# Serve built React + Tailwind portal at root when available
web_dist = Path("web/dist")
if web_dist.exists():
    app.mount("/", StaticFiles(directory=str(web_dist), html=True), name="portal")
