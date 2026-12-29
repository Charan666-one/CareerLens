import logging
import threading
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.routes import auth, users, jobs, recommendations, roadmap, resume, pipeline, graph
from app.core.config import settings
from app.db.database import get_db
# Schema is managed by Alembic now (see backend/alembic/). Run
# `alembic upgrade head` to create/update tables instead of relying on
# create_all() here — otherwise a missing migration can go unnoticed.

logger = logging.getLogger("careerlens")

# uvicorn configures its own loggers and leaves everything else without a
# handler, so the application's own messages never reached the log. That
# was tolerable when the only one was a CORS line at boot; it is not now
# that a background thread refreshes the job feeds, because silence is
# indistinguishable from the thread never running. Attach a handler only
# if nothing else has.
if not logger.handlers and not logging.getLogger().handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(
        logging.Formatter("%(levelname)s:     [careerlens] %(message)s")
    )
    logger.addHandler(_handler)
logger.setLevel(logging.INFO)

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def _log_effective_cors() -> None:
    """
    A wrong CORS_ORIGINS fails in the browser, not on the server, so the
    backend looks perfectly healthy while every frontend request is
    blocked. Log the effective list at boot, and say so plainly when a
    production instance is still pointing at a localhost origin.
    """
    origins = settings.cors_origin_list
    logger.info("CORS allowed origins: %s", origins or "(none)")

    if settings.ENVIRONMENT.lower() != "production":
        return

    local = [o for o in origins if (urlparse(o).hostname or "") in _LOCAL_HOSTS]
    if local or not origins:
        logger.warning(
            "ENVIRONMENT=production but CORS_ORIGINS is %s. The deployed "
            "frontend will be blocked by the browser until CORS_ORIGINS is "
            "set to its real URL.",
            f"still localhost-only: {local}" if local else "empty",
        )


def _refresh_opportunities() -> None:
    """Top up the job feeds, off the request path.

    Runs in a background thread at boot, after the server is already
    serving. The feeds cap how often they may be called — Remotive asks
    for at most about four times a day and blocks excessive requests —
    so `ingest` refuses a fetch inside its own interval and this usually
    costs one cheap query and nothing else.

    In a thread rather than inline because the alternative would add
    seconds to a cold start, and on a free instance that cold start is
    already about forty seconds a user is waiting through. Never on the
    request path: a feature that fetched a third-party feed to answer a
    page load would lose access for everyone the first time it got
    traffic.
    """
    from app.db.database import SessionLocal
    from app.services.opportunities.ingest import FETCHERS, ingest

    session = SessionLocal()
    try:
        for source in FETCHERS:
            try:
                logger.info("opportunity feed: %s", ingest(session, source))
            except Exception:
                # A feed being down must never stop the API coming up.
                logger.warning("opportunity feed %s failed", source, exc_info=True)
    finally:
        session.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    _log_effective_cors()
    if settings.INGEST_ON_BOOT:
        threading.Thread(
            target=_refresh_opportunities, name="opportunity-ingest", daemon=True
        ).start()
    yield


app = FastAPI(title="CareerLens API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(users.router, prefix="/api/users", tags=["users"])
app.include_router(jobs.router, prefix="/api/jobs", tags=["jobs"])
app.include_router(recommendations.router, prefix="/api/recommendations", tags=["recommendations"])
app.include_router(roadmap.router, prefix="/api/roadmap", tags=["roadmap"])
app.include_router(resume.router, prefix="/api/resume", tags=["resume"])
app.include_router(pipeline.router, prefix="/api/pipeline", tags=["pipeline"])
app.include_router(graph.router, prefix="/api", tags=["graph"])


@app.get("/")
def root():
    return {"status": "CareerLens API running", "docs": "/docs"}


@app.get("/health")
def health(response: Response, db: Session = Depends(get_db)):
    """
    Readiness probe for the deployment platform. Checks the database
    round-trip rather than just returning 200, so a container that booted
    but cannot reach Postgres is reported as unhealthy instead of being
    sent traffic it will only fail.
    """
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        logger.exception("health check: database round-trip failed")
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "unhealthy", "database": "unreachable"}

    return {"status": "ok", "database": "ok"}
