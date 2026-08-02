"""
Celery tasks — orchestration des scans OSINT.
Each tool is run in its own task for parallelism and fault isolation.

WITH FUSION ENGINE:
- Phone scans: Intelligent fusion pipeline (PhoneInfoga → names → emails → holehe → maigret → geo fusion)
- Other types: Classic parallel execution
"""
import time
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from sqlalchemy import text

from .celery_worker import celery_app
from .database import SessionLocal
from .models import ScanJob, ToolResult
from .services.cli_tools import run_tool
from .services.geolocation import fuse_geolocation, extract_geo, normalize_fused_geo
from .services.fusion_engine import FusionEngine
from .cache_store import save_job_result

logger = logging.getLogger(__name__)


def _execute_full_scan(job_id: int):
    """
    Core scan execution logic (called from both Celery and thread fallback).
    Orchestrate all tools for a ScanJob.
    
    ROUTING:
    - Phone targets: Use FusionEngine (intelligent cross-tool)
    - Other types: Use classic parallel execution
    """
    db = SessionLocal()
    job = None
    try:
        job = db.query(ScanJob).filter(ScanJob.id == job_id).first()
        if not job:
            logger.error(f"Job {job_id} not found")
            return

        job.status = "running"
        job.updated_at = datetime.utcnow()
        db.commit()

        # Execute exactly the tools selected by the operator. The historical
        # phone FusionEngine silently added tools and left pre-created rows in
        # ``pending`` forever, so it is not used by the public job workflow.
        logger.info(
            "[Job %s] Running selected %s tools: %s",
            job_id,
            job.target_type,
            job.tools,
        )
        _run_classic_scan(job, db, job_id)

    except Exception as exc:
        logger.exception(f"[Job {job_id}] Fatal error: {exc}")
        if job:
            job.status = "error"
            job.error_msg = str(exc)
            job.updated_at = datetime.utcnow()
            db.commit()
            save_job_result(job_id, {
                "status": "error",
                "fused_geo": normalize_fused_geo(job.fused_geo),
                "error_msg": str(exc),
            })
    finally:
        db.close()


@celery_app.task(bind=True, name="osint.run_job")
def run_full_scan(self, job_id: int):
    """Celery task wrapper for full scan."""
    return _execute_full_scan(job_id)


def _run_fused_scan(job: "ScanJob", db: "SessionLocal", job_id: int):
    """
    Fusion pipeline for phone scans.
    Intelligently chains tools and crosses data.
    """
    logger.info(f"[Job {job_id}] Starting fused scan")
    engine = FusionEngine()

    def tool_wrapper(tool_name: str, target: str, target_type: str) -> dict:
        """Wrapper that records results in DB as tools run."""
        # Create or update tool result record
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
            logger.info(f"[Job {job_id}] Running {tool_name} on '{target}'")
            raw = run_tool(tool_name, target, target_type)
            geo = extract_geo(raw, tool_name)
            confidence = _score(raw)

            tool_result.raw_data = raw
            tool_result.geo_data = geo
            tool_result.confidence = confidence
            tool_result.status = "done"
            tool_result.duration_s = round(time.time() - t0, 2)

            # Build result dict for fusion engine
            return {
                "tool": tool_name,
                "status": "done",
                "raw_data": raw,
                "geo_data": geo,
                "confidence": confidence,
                "duration_s": tool_result.duration_s,
            }

        except Exception as exc:
            logger.exception(f"[Job {job_id}] {tool_name} failed: {exc}")
            tool_result.status = "error"
            tool_result.raw_data = {"error": str(exc)}
            tool_result.duration_s = round(time.time() - t0, 2)

            return {
                "tool": tool_name,
                "status": "error",
                "raw_data": {"error": str(exc)},
                "geo_data": None,
                "confidence": 0,
                "duration_s": tool_result.duration_s,
            }
        finally:
            db.commit()

    # Run the fusion pipeline
    fusion_result = engine.run_fused_scan(job.target, tool_wrapper)

    # ⭐ FINAL WRITE: Save to cache (parallel JSON persistence) + update SQLAlchemy
    geo_data = normalize_fused_geo(engine.context.geo_fused) if engine.context else None
    confidence = engine.context.confidence_score if engine.context else 0
    
    logger.info(f"[Job {job_id}] DEBUG: engine.context exists: {engine.context is not None}")
    if engine.context:
        logger.info(f"[Job {job_id}] DEBUG: geo_fused: {engine.context.geo_fused}")
        logger.info(f"[Job {job_id}] DEBUG: confidence_score: {engine.context.confidence_score}")
    
    # Save to JSON cache (100% reliable, bypasses SQLAlchemy threading issues)
    cache_result = {
        "fused_geo": geo_data,
        "confidence": confidence,
        "status": "completed",
    }
    
    if engine.context:
        cache_result["country"] = getattr(engine.context, "country", None)
        cache_result["carrier"] = getattr(engine.context, "carrier", None)
        cache_result["names_found"] = getattr(engine.context, "names_found", [])
        cache_result["usernames_found"] = list(set(getattr(engine.context, "usernames_found", [])))
    
    logger.info(f"[Job {job_id}] DEBUG: Calling save_job_result with cache_result: {cache_result}")
    save_job_result(job_id, cache_result)
    logger.info(f"[Job {job_id}] DEBUG: save_job_result completed")
    
    # Also try to update DB (best effort, but cache is the source of truth)
    final_db = SessionLocal()
    try:
        query = text("""
            UPDATE scan_jobs 
            SET fused_geo = :geo, status = 'completed', updated_at = :now
            WHERE id = :job_id
        """)
        import json
        final_db.execute(query, {
            "geo": json.dumps(geo_data) if geo_data else None,
            "now": datetime.utcnow(),
            "job_id": job_id
        })
        final_db.commit()
        logger.info(f"[Job {job_id}] Updated DB (cache is authoritative)")
    except Exception as e:
        logger.warning(f"[Job {job_id}] DB update failed, but cache saved: {e}")
    finally:
        final_db.close()
    
    logger.info(
        f"[Job {job_id}] Fused scan complete. "
        f"Confidence: {confidence}%, Geo: {geo_data is not None}"
    )


def _execute_tool(tool_name: str, target: str, target_type: str, job_id: int) -> dict:
    """Run one source without sharing a SQLAlchemy session across threads."""
    started = time.monotonic()
    try:
        logger.info("[Job %s] Running %s on %r", job_id, tool_name, target)
        raw = run_tool(tool_name, target, target_type)
        failure = _tool_failure(raw)
        geo = None if failure else extract_geo(raw, tool_name)
        return {
            "tool": tool_name,
            "status": "error" if failure else "done",
            "raw_data": raw,
            "geo_data": geo,
            "confidence": 0 if failure else _score(raw),
            "duration_s": round(time.monotonic() - started, 2),
            "error": failure,
        }
    except Exception as exc:
        logger.exception("[Job %s] %s failed", job_id, tool_name)
        return {
            "tool": tool_name,
            "status": "error",
            "raw_data": {"error": str(exc)},
            "geo_data": None,
            "confidence": 0,
            "duration_s": round(time.monotonic() - started, 2),
            "error": str(exc),
        }


def _result_context(executions: list[dict]) -> dict:
    """Extract operator-friendly context from successful source payloads."""
    context = {"country": None, "country_code": None, "carrier": None}
    for execution in executions:
        raw = execution.get("raw_data")
        if not isinstance(raw, dict):
            continue
        payload = raw.get("raw_data", raw)
        if not isinstance(payload, dict):
            continue
        country = payload.get("country") or payload.get("country_name")
        country_code = payload.get("country_code")
        if isinstance(country, str) and len(country) == 2 and not country_code:
            country_code = country.upper()
        context["country"] = context["country"] or country
        context["country_code"] = context["country_code"] or country_code
        context["carrier"] = context["carrier"] or payload.get("carrier")
    return context


def _run_classic_scan(job: "ScanJob", db: "SessionLocal", job_id: int):
    """Run compatible selected sources concurrently and persist partial results."""
    tools = job.tools if isinstance(job.tools, list) else []
    rows = {
        row.tool_name: row
        for row in db.query(ToolResult).filter(ToolResult.job_id == job_id).all()
    }
    for tool_name in tools:
        tool_result = rows.get(tool_name)
        if not tool_result:
            tool_result = ToolResult(job_id=job_id, tool_name=tool_name)
            rows[tool_name] = tool_result
            db.add(tool_result)
        tool_result.status = "running"
        tool_result.updated_at = datetime.utcnow()
    db.commit()

    executions_by_tool = {}
    workers = min(max(len(tools), 1), 4)
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix=f"aura-job-{job_id}") as pool:
        futures = {
            pool.submit(_execute_tool, tool, job.target, job.target_type, job_id): tool
            for tool in tools
        }
        for future in as_completed(futures):
            execution = future.result()
            executions_by_tool[execution["tool"]] = execution
            tool_result = rows[execution["tool"]]
            tool_result.status = execution["status"]
            tool_result.raw_data = execution["raw_data"]
            tool_result.geo_data = execution["geo_data"]
            tool_result.confidence = execution["confidence"]
            tool_result.duration_s = execution["duration_s"]
            tool_result.updated_at = datetime.utcnow()
            db.commit()
            if execution["error"]:
                logger.warning(
                    "[Job %s] %s failed: %s",
                    job_id,
                    execution["tool"],
                    execution["error"],
                )

    executions = [executions_by_tool[tool] for tool in tools if tool in executions_by_tool]
    geo_points = [item["geo_data"] for item in executions if item.get("geo_data")]
    job.fused_geo = normalize_fused_geo(fuse_geolocation(geo_points)) if geo_points else None
    error_count = sum(1 for item in executions if item["status"] == "error")
    if executions and error_count == len(executions):
        job.status = "error"
        job.error_msg = "All selected tools failed; inspect per-tool errors"
    else:
        job.status = "completed"
        job.error_msg = (
            f"{error_count} selected tool(s) failed; inspect per-tool errors"
            if error_count
            else None
        )
    job.updated_at = datetime.utcnow()
    db.commit()

    context = _result_context(executions)
    save_job_result(job_id, {
        "status": job.status,
        "fused_geo": job.fused_geo,
        "context": context,
        "confidence": max((item["confidence"] for item in executions), default=0),
        "error_msg": job.error_msg,
        "tools": {
            item["tool"]: {
                "status": item["status"],
                "duration_s": item["duration_s"],
                "confidence": item["confidence"],
                "error": item["error"],
            }
            for item in executions
        },
    })
    logger.info(
        "[Job %s] Scan complete: status=%s errors=%s/%s geo=%s",
        job_id,
        job.status,
        error_count,
        len(executions),
        job.fused_geo,
    )


def _tool_failure(data: dict) -> str | None:
    """Return a failure reason when a wrapper reports an unsuccessful run."""
    if not isinstance(data, dict):
        return "tool returned a non-object response"
    if data.get("status") == "error":
        return str(data.get("error") or "tool reported status=error")
    if data.get("error"):
        return str(data["error"])
    returncode = data.get("returncode")
    if returncode not in (None, 0):
        return str(data.get("stderr") or f"process exited with code {returncode}")
    return None


def _score(data: dict) -> int:
    """Heuristic confidence score based on actual findings, not metadata keys."""
    if not data or "error" in data:
        return 0

    # Successful execution with no match is still ``done``, but it must not
    # imply evidentiary confidence merely because the wrapper returned several
    # metadata fields (raw, returncode, empty lists, counters, and so on).
    if data.get("total_found") == 0 or data.get("filtered_count") == 0:
        return 0
    if "found" in data and not data["found"]:
        return 0
    if data.get("found") is False:
        return 0

    keys = len(data)
    if keys >= 10:
        return 90
    if keys >= 5:
        return 70
    if keys >= 2:
        return 50
    return 20

