"""
Parallel JSON cache for scan results.
Guarantees persistence even when SQLAlchemy sessions are isolated per thread.
Uses file locking to prevent corruption in multithreading scenarios.
"""
import json
import os
import fcntl
import logging
from typing import Dict, Optional, Any
from pathlib import Path
from datetime import datetime

logger = logging.getLogger(__name__)

_DATA_DIR = Path(__file__).resolve().parents[1] / "data"
CACHE_FILE = os.getenv("CACHE_FILE", str(_DATA_DIR / "aura_scan_cache.json"))


def _ensure_cache_exists():
    """Create cache file if missing."""
    if not os.path.exists(CACHE_FILE):
        Path(CACHE_FILE).parent.mkdir(parents=True, exist_ok=True)
        with open(CACHE_FILE, "w") as f:
            json.dump({}, f)


def _read_cache() -> Dict[int, Dict[str, Any]]:
    """Read cache with file locking to prevent race conditions."""
    _ensure_cache_exists()
    try:
        with open(CACHE_FILE, "r") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_SH)
            try:
                data = json.load(f)
                return data
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except (json.JSONDecodeError, IOError) as e:
        logger.warning(f"Cache read error: {e}, returning empty dict")
        return {}


def _write_cache(data: Dict[int, Dict[str, Any]]):
    """Write cache with file locking."""
    _ensure_cache_exists()
    try:
        with open(CACHE_FILE, "w") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                json.dump(data, f, indent=2, default=str)
                f.flush()
                os.fsync(f.fileno())
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except IOError as e:
        logger.error(f"Cache write error: {e}")


def save_job_result(job_id: int, result: Dict[str, Any]):
    """
    Save scan result to cache (called from tasks.py after fusion completes).
    
    Args:
        job_id: The scan job ID
        result: Dict with keys like {fused_geo, country, confidence, status, ...}
    """
    cache = _read_cache()
    cache[str(job_id)] = {
        **result,
        "cached_at": str(datetime.utcnow()),
    }
    _write_cache(cache)
    logger.info(f"✅ Job {job_id} saved to cache: {list(result.keys())}")


def load_job_result(job_id: int) -> Optional[Dict[str, Any]]:
    """
    Load scan result from cache (called from scan.py GET endpoint).
    
    Args:
        job_id: The scan job ID
        
    Returns:
        Dict with cached result or None if not found
    """
    cache = _read_cache()
    result = cache.get(str(job_id))
    if result:
        logger.info(f"✅ Job {job_id} loaded from cache")
    return result


def delete_job_result(job_id: int) -> None:
    """Remove one cached result so reused database IDs cannot inherit stale data."""
    cache = _read_cache()
    if cache.pop(str(job_id), None) is not None:
        _write_cache(cache)
        logger.info("Job %s removed from cache", job_id)


def clear_cache():
    """Clear entire cache (for testing)."""
    _write_cache({})
    logger.info("✅ Cache cleared")


def get_cache_stats() -> Dict[str, Any]:
    """Get cache statistics."""
    cache = _read_cache()
    return {
        "total_jobs": len(cache),
        "file_size_bytes": os.path.getsize(CACHE_FILE) if os.path.exists(CACHE_FILE) else 0,
        "cache_file": CACHE_FILE,
    }
