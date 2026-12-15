"""FastAPI application entry point.

Run locally (from engine/):  uv run uvicorn engine.api.main:app --reload
Interactive API docs:         http://localhost:8000/docs
"""

from typing import Annotated, Literal

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.orm import Session

from engine.api import champions, lanes, predict, recommend, summary
from engine.db.session import database_is_reachable, get_session

app = FastAPI(title="League Draft Analyzer Engine", version="0.1.0")
app.include_router(champions.router)
app.include_router(recommend.router)
app.include_router(predict.router)
app.include_router(summary.router)
app.include_router(lanes.router)


class HealthResponse(BaseModel):
    # Response models do two jobs: they validate what we send, and they feed the
    # OpenAPI schema (at /openapi.json). Later we'll generate the frontend's
    # TypeScript types from that schema with openapi-typescript.
    status: Literal["ok"]
    database: Literal["ok", "unavailable"]


@app.get("/health", response_model=HealthResponse)
def health(session: Annotated[Session, Depends(get_session)]) -> HealthResponse:
    """Liveness check. The API answers even if Postgres is down, and reports which part failed."""
    return HealthResponse(
        status="ok",
        database="ok" if database_is_reachable(session) else "unavailable",
    )
