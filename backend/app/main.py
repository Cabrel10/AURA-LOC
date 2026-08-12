"""
AURA-LOC FastAPI Application Entry Point
"""
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import logging

from .routers import scan
from .database import init_db

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
)

# Initialize database
init_db()


def _reset_stuck_jobs() -> None:
    """Mark jobs/tool results orphaned by a previous server crash or restart.

    Any row still in ``pending``/``running`` at startup can never complete (its
    worker thread died with the previous process), so surface it as an error
    instead of letting it block the dashboard forever.
    """
    from datetime import datetime
    from sqlalchemy import update
    from .database import SessionLocal
    from .models import ScanJob, ToolResult

    db = SessionLocal()
    try:
        now = datetime.utcnow()
        jobs = db.execute(
            update(ScanJob)
            .where(ScanJob.status.in_(["pending", "running"]))
            .values(
                status="error",
                error_msg="interrupted by server restart",
                updated_at=now,
            )
        )
        tools = db.execute(
            update(ToolResult)
            .where(ToolResult.status.in_(["pending", "running"]))
            .values(status="error", updated_at=now)
        )
        db.commit()
        if jobs.rowcount or tools.rowcount:
            logging.getLogger(__name__).info(
                "Reset %s stuck scan job(s) and %s stuck tool result(s) from previous run",
                jobs.rowcount, tools.rowcount,
            )
    except Exception:
        db.rollback()
        logging.getLogger(__name__).warning("Failed to reset stuck jobs", exc_info=True)
    finally:
        db.close()


_reset_stuck_jobs()

# Create FastAPI app
app = FastAPI(
    title="AURA-LOC",
    description="OSINT Phone Locator Platform",
    version="1.0.0",
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(scan.router, prefix="/api", tags=["scan"])

# Serve the user dashboard from the same origin as the API. This avoids the
# localhost/CORS failure that made the previous Vue fragment unusable remotely.
_FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
_ASSETS_DIR = _FRONTEND_DIR / "src"
app.mount("/assets", StaticFiles(directory=_ASSETS_DIR), name="dashboard-assets")


@app.get("/", include_in_schema=False)
def dashboard():
    """Return the operational AURA-LOC dashboard."""
    return FileResponse(_FRONTEND_DIR / "index.html")
