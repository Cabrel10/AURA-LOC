"""
AURA-LOC FastAPI Application Entry Point
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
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

# Health check endpoint
@app.get("/")
def root():
    """Root endpoint."""
    return {
        "service": "AURA-LOC OSINT Dashboard",
        "version": "1.0.0",
        "docs": "/docs",
    }
