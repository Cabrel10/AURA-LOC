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
