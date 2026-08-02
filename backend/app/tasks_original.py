"""
Celery tasks — orchestration des scans OSINT.
Each tool is run in its own task for parallelism and fault isolation.
"""
import time
import logging
from datetime import datetime

from .celery_worker import celery_app
from .database import SessionLocal
from .models import ScanJob, ToolResult
from .services.cli_tools import run_tool
from .services.geolocation import fuse_geolocation, extract_geo

logger = logging.getLogger(__name__)


@celery_app.task(bind=True, name="osint.run_job")
def run_full_scan(self, job_id: int):
    """
    Orchestrate all tools for a ScanJob.
    Called asynchronously from the /api/scan endpoint.
    """
    db = SessionLocal()
    try:
        job = db.query(ScanJob).filter(ScanJob.id == job_id).first()
        if not job:
            logger.error(f"Job {job_id} not found")
            return

        job.status = "running"
        job.updated_at = datetime.utcnow()
        db.commit()

        geo_points = []
        tools = job.tools if isinstance(job.tools, list) else []

        for tool_name in tools:
            tool_result = db.query(ToolResult).filter(
                ToolResult.job_id == job_id,
                ToolResult.tool_name == tool_name
            ).first()

            if not tool_result:
                tool_result = ToolResult(
                    job_id=job_id,
                    tool_name=tool_name,
                    status="running",
                )
                db.add(tool_result)
                db.commit()
                db.refresh(tool_result)

            t0 = time.time()
            try:
                logger.info(f"[Job {job_id}] Running {tool_name} on '{job.target}'")
                raw = run_tool(tool_name, job.target, job.target_type)
                geo = extract_geo(raw, tool_name)
                confidence = _score(raw)

                tool_result.raw_data = raw
                tool_result.geo_data = geo
                tool_result.confidence = confidence
                tool_result.status = "done"
                tool_result.duration_s = round(time.time() - t0, 2)

                if geo:
                    geo_points.append(geo)

            except Exception as exc:
                logger.exception(f"[Job {job_id}] {tool_name} failed: {exc}")
                tool_result.status = "error"
                tool_result.raw_data = {"error": str(exc)}
                tool_result.duration_s = round(time.time() - t0, 2)

            db.commit()

        # ── Fuse all geo points ──────────────────────────────────────────────
        job.fused_geo = fuse_geolocation(geo_points) if geo_points else None
        job.status = "completed"
        job.updated_at = datetime.utcnow()
        db.commit()
        logger.info(f"[Job {job_id}] Completed. Geo: {job.fused_geo}")

    except Exception as exc:
        logger.exception(f"[Job {job_id}] Fatal error: {exc}")
        if job:
            job.status = "error"
            job.error_msg = str(exc)
            db.commit()
    finally:
        db.close()


def _score(data: dict) -> int:
    """Heuristic confidence score 0-100 based on result richness."""
    if not data or "error" in data:
        return 0
    keys = len(data)
    if keys >= 10:
        return 90
    if keys >= 5:
        return 70
    if keys >= 2:
        return 50
    return 20
