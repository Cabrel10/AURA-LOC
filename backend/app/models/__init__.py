"""
SQLAlchemy ORM models for AURA-LOC.
"""
from sqlalchemy import Column, Integer, String, DateTime, JSON, Float, ForeignKey, Boolean
from sqlalchemy.orm import relationship
from datetime import datetime
import json

from ..database import Base


class ScanJob(Base):
    """Represents a single OSINT scan job."""
    __tablename__ = "scan_jobs"

    id = Column(Integer, primary_key=True, index=True)
    target = Column(String, index=True)
    target_type = Column(String)  # phone | email | username | domain
    tools = Column(JSON, default=list)  # List of tool names
    status = Column(String, default="pending")  # pending | running | completed | error
    fused_geo = Column(JSON, nullable=True)  # Fused geolocation {lat, lon, country, ...}
    error_msg = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    tool_results = relationship("ToolResult", back_populates="scan_job", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<ScanJob {self.id}: {self.target} ({self.status})>"


class ToolResult(Base):
    """Represents results from a single tool in a scan."""
    __tablename__ = "tool_results"

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(Integer, ForeignKey("scan_jobs.id"), index=True)
    tool_name = Column(String, index=True)
    status = Column(String, default="pending")  # pending | running | done | error
    confidence = Column(Integer, default=0)  # 0-100 confidence score
    geo_data = Column(JSON, nullable=True)  # Geolocation data from this tool
    raw_data = Column(JSON, nullable=True)  # Raw output from tool
    duration_s = Column(Float, default=0)  # Execution time in seconds
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    scan_job = relationship("ScanJob", back_populates="tool_results")

    def __repr__(self):
        return f"<ToolResult {self.id}: {self.tool_name} ({self.status})>"
