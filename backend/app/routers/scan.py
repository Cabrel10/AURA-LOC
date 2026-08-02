"""
Router /api/scan — start & monitor scan jobs.
"""
import os
import logging
import threading
from typing import List, Optional
from datetime import datetime

from fastapi import APIRouter, HTTPException, Depends, Path
from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import ScanJob, ToolResult
from ..cache_store import delete_job_result, load_job_result
from ..services.geolocation import normalize_fused_geo

logger = logging.getLogger(__name__)
router = APIRouter()

# ── Health Check ─────────────────────────────────────────────────────────────

@router.get("/health")
async def health_check():
    """Health check endpoint."""
    return {
        "status": "ok",
        "service": "osint-dashboard",
    }

# ── Pydantic schemas ──────────────────────────────────────────────────────────

VALID_TOOLS = [
    "cb-phonehunter", "telespotter", "blackbird", "ghostintel", "phunter",
    "phoneinfoga", "spiderfoot", "maigret", "holehe",
    "ignorant", "theharvester", "recon-ng",
    "social-analyzer", "searchphone", "digi-netra", "detectdee",
]

TOOL_PRESETS = {
    "phone":    ["phoneinfoga", "ignorant", "holehe", "maigret"],
    "email":    ["holehe", "theharvester", "spiderfoot"],
    "username": ["maigret", "social-analyzer", "detectdee"],
    "domain":   ["theharvester", "recon-ng", "spiderfoot"],
}


class ScanRequest(BaseModel):
    target: str
    target_type: str = "phone"     # phone | email | username | domain
    tools: Optional[List[str]] = None
    enable_geolocation: bool = True

    @field_validator("target_type")
    @classmethod
    def validate_type(cls, v):
        allowed = {"phone", "email", "username", "domain"}
        if v not in allowed:
            raise ValueError(f"target_type must be one of {allowed}")
        return v

    @field_validator("tools")
    @classmethod
    def validate_tools(cls, v):
        if v is None:
            return v
        invalid = [t for t in v if t not in VALID_TOOLS]
        if invalid:
            raise ValueError(f"Unknown tools: {invalid}. Valid: {VALID_TOOLS}")
        return v


class ScanResponse(BaseModel):
    job_id: int
    status: str
    target: str
    tools: List[str]
    message: str


class JobStatusResponse(BaseModel):
    job_id: int
    target: str
    target_type: str
    status: str
    tools_total: int
    tools_done: int
    tools_error: int
    fused_geo: Optional[dict]
    created_at: datetime
    updated_at: datetime
    error_msg: Optional[str]


# ── Endpoints ────────────────────────────────────────────────────────────────

@router.get("/stats")
async def get_stats(db: Session = Depends(get_db)):
    """Return dashboard counters from persistent jobs."""
    total = db.query(ScanJob).count()
    completed = db.query(ScanJob).filter(ScanJob.status == "completed").count()
    running = db.query(ScanJob).filter(ScanJob.status.in_(["pending", "running"])).count()
    errors = db.query(ScanJob).filter(ScanJob.status == "error").count()
    return {
        "total": total,
        "completed": completed,
        "running": running,
        "errors": errors,
    }


@router.get("/scans")
async def list_scans(
    page: int = 1,
    per_page: int = 20,
    db: Session = Depends(get_db),
):
    """List recent scans for the dashboard without exposing a dynamic route."""
    page = max(page, 1)
    per_page = min(max(per_page, 1), 100)
    query = db.query(ScanJob).order_by(ScanJob.created_at.desc())
    total = query.count()
    jobs = query.offset((page - 1) * per_page).limit(per_page).all()
    return {
        "items": [
            {
                "job_id": job.id,
                "target": job.target,
                "target_type": job.target_type,
                "status": job.status,
                "tools": job.tools or [],
                "fused_geo": normalize_fused_geo(job.fused_geo),
                "created_at": job.created_at,
                "updated_at": job.updated_at,
                "error_msg": job.error_msg,
            }
            for job in jobs
        ],
        "total": total,
        "page": page,
        "per_page": per_page,
    }


@router.get("/tools")
async def list_tools():
    """Expose the supported tools and safe dashboard presets."""
    return {"tools": VALID_TOOLS, "presets": TOOL_PRESETS}


@router.post("/", response_model=ScanResponse, status_code=202, include_in_schema=False)
@router.post("/scan", response_model=ScanResponse, status_code=202)
async def start_scan(request: ScanRequest, db: Session = Depends(get_db)):
    """
    Launch an asynchronous OSINT scan.
    If no tools specified, auto-selects by target_type.
    """
    selected_tools = request.tools or TOOL_PRESETS.get(request.target_type, ["maigret"])

    job = ScanJob(
        target=request.target,
        target_type=request.target_type,
        tools=selected_tools,
        status="pending",
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    # A database recreated with IDs starting at 1 must never inherit an older
    # JSON cache entry carrying another target's status or geolocation.
    delete_job_result(job.id)

    # Pre-create ToolResult rows so the UI can show progress immediately
    for tool in selected_tools:
        db.add(ToolResult(job_id=job.id, tool_name=tool, status="pending"))
    db.commit()

    # Standalone deployments default to an in-process worker. Calling
    # Celery.delay() can succeed while no worker is consuming the queue, leaving
    # jobs pending forever. Celery is therefore opt-in via USE_CELERY=1.
    if os.getenv("USE_CELERY", "0").lower() in {"1", "true", "yes"}:
        try:
            from ..tasks import run_full_scan
            run_full_scan.delay(job.id)
            logger.info(f"Celery task dispatched for job {job.id}")
        except Exception as exc:
            logger.warning(f"Celery unavailable ({exc}), running in thread")
            from ..tasks import _execute_full_scan
            threading.Thread(
                target=_execute_full_scan,
                args=(job.id,),
                daemon=True,
                name=f"aura-scan-{job.id}",
            ).start()
    else:
        from ..tasks import _execute_full_scan
        threading.Thread(
            target=_execute_full_scan,
            args=(job.id,),
            daemon=True,
            name=f"aura-scan-{job.id}",
        ).start()
        logger.info(f"Local scan worker started for job {job.id}")

    return ScanResponse(
        job_id=job.id,
        status="pending",
        target=request.target,
        tools=selected_tools,
        message=f"Scan started with {len(selected_tools)} tools",
    )


@router.get("/google-maps/{job_id:int}", include_in_schema=False)
@router.get("/scan/google-maps/{job_id:int}")
async def get_google_maps_link(job_id: int = Path(..., gt=0), db: Session = Depends(get_db)):
    """Get Google Maps link for a scan job with geolocation."""
    job = db.query(ScanJob).filter(ScanJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    
    if not job.fused_geo:
        return {
            "job_id": job_id,
            "target": job.target,
            "has_geo": False,
            "url": None,
            "message": "No geolocation data for this scan"
        }
    
    fused_geo = normalize_fused_geo(job.fused_geo)
    lat = fused_geo.get("latitude") if fused_geo else None
    lon = fused_geo.get("longitude") if fused_geo else None
    if lat is None or lon is None:
        return {
            "job_id": job_id,
            "target": job.target,
            "has_geo": False,
            "url": None,
            "message": "Coordinates not available"
        }
    
    # Generate Google Maps URL
    url = f"https://www.google.com/maps/search/{lat},{lon}"
    
    return {
        "job_id": job_id,
        "target": job.target,
        "has_geo": True,
        "lat": lat,
        "lon": lon,
        "precision_m": fused_geo.get("precision_meters"),
        "coordinate_source": fused_geo.get("coordinate_source"),
        "is_approximate": fused_geo.get("is_approximate", False),
        "url": url,
        "message": "Click the link to open in Google Maps"
    }


@router.get("/{job_id:int}/tools", include_in_schema=False)
@router.get("/scan/{job_id:int}/tools")
async def get_job_tool_results(job_id: int = Path(..., gt=0), db: Session = Depends(get_db)):
    """Get per-tool results for a scan job."""
    job = db.query(ScanJob).filter(ScanJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    results = db.query(ToolResult).filter(ToolResult.job_id == job_id).all()
    return {
        "job_id": job_id,
        "target": job.target,
        "tools": [
            {
                "tool": r.tool_name,
                "status": r.status,
                "confidence": r.confidence,
                "geo_data": r.geo_data,
                "duration_s": r.duration_s,
                "raw_data": r.raw_data,
            }
            for r in results
        ],
    }


@router.get("/{job_id:int}", response_model=JobStatusResponse, include_in_schema=False)
@router.get("/scan/{job_id:int}", response_model=JobStatusResponse)
async def get_job_status(job_id: int = Path(..., gt=0), db: Session = Depends(get_db)):
    """Get overall status + fused geolocation for a scan job."""
    job = db.query(ScanJob).filter(ScanJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    tool_results = db.query(ToolResult).filter(ToolResult.job_id == job_id).all()
    done = sum(1 for r in tool_results if r.status == "done")
    errors = sum(1 for r in tool_results if r.status == "error")

    # ⭐ Try to load fused_geo from cache if not in DB
    fused_geo = job.fused_geo
    cached = load_job_result(job_id)
    if not fused_geo and cached:
        fused_geo = cached.get("fused_geo")
        job.status = cached.get("status", job.status)
        logger.info(f"[Job {job_id}] Loaded geo from cache: {fused_geo is not None}")
    fused_geo = normalize_fused_geo(fused_geo)

    return JobStatusResponse(
        job_id=job.id,
        target=job.target,
        target_type=job.target_type,
        status=job.status,
        tools_total=len(tool_results),
        tools_done=done,
        tools_error=errors,
        fused_geo=fused_geo,
        created_at=job.created_at,
        updated_at=job.updated_at,
        error_msg=job.error_msg,
    )



@router.delete("/{job_id:int}", status_code=204, include_in_schema=False)
@router.delete("/scan/{job_id:int}", status_code=204)
async def delete_job(job_id: int = Path(..., gt=0), db: Session = Depends(get_db)):
    """Delete a scan job and all its results."""
    job = db.query(ScanJob).filter(ScanJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    db.query(ToolResult).filter(ToolResult.job_id == job_id).delete()
    db.delete(job)
    db.commit()
    delete_job_result(job_id)
