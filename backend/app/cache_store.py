"""
Parallel JSON cache for scan results.
Guarantees persistence even when SQLAlchemy sessions are isolated per thread.
Uses file locking to prevent corruption in multithreading scenarios.
"""
import json
import os
import fcntl
import logging
import tempfile
from typing import Dict, Optional, Any
from pathlib import Path
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

_DATA_DIR = Path(__file__).resolve().parents[1] / "data"
CACHE_FILE = os.getenv("CACHE_FILE", str(_DATA_DIR / "aura_scan_cache.json"))
LOCK_FILE = f"{CACHE_FILE}.lock"


def _locked(exclusive: bool = True):
    """Open the dedicated lock file used for an entire cache transaction."""
    Path(CACHE_FILE).parent.mkdir(parents=True, exist_ok=True)
    lock = open(LOCK_FILE, "a+")
    fcntl.flock(lock.fileno(), fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
    return lock


def _read_unlocked() -> Dict[str, Dict[str, Any]]:
    if not os.path.exists(CACHE_FILE):
        return {}
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as cache_file:
            value = json.load(cache_file)
            return value if isinstance(value, dict) else {}
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Cache read error: %s; using an empty cache", exc)
        return {}


def _write_unlocked(data: Dict[str, Dict[str, Any]]) -> None:
    """Atomically replace the cache while the caller holds the lock."""
    cache_path = Path(CACHE_FILE)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=cache_path.parent,
            prefix=f".{cache_path.name}.",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            json.dump(data, temp_file, indent=2, default=str)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        os.replace(temp_path, cache_path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _read_cache() -> Dict[str, Dict[str, Any]]:
    lock = _locked(exclusive=False)
    try:
        return _read_unlocked()
    finally:
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        lock.close()


def _update_cache(mutator) -> None:
    """Apply one read-modify-write operation under a single process lock."""
    lock = _locked(exclusive=True)
    try:
        cache = _read_unlocked()
        mutator(cache)
        _write_unlocked(cache)
    finally:
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        lock.close()


def save_job_result(job_id: int, result: Dict[str, Any]):
    """
    Save scan result to cache (called from tasks.py after fusion completes).
    
    Args:
        job_id: The scan job ID
        result: Dict with keys like {fused_geo, country, confidence, status, ...}
    """
    def save(cache):
        cache[str(job_id)] = {
            **result,
            "cached_at": datetime.now(timezone.utc).isoformat(),
        }

    _update_cache(save)
    logger.info("Job %s saved to cache: %s", job_id, list(result.keys()))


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
        logger.info("Job %s loaded from cache", job_id)
    return result


def delete_job_result(job_id: int) -> None:
    """Remove one cached result so reused database IDs cannot inherit stale data."""
    removed = False

    def delete(cache):
        nonlocal removed
        removed = cache.pop(str(job_id), None) is not None

    _update_cache(delete)
    if removed:
        logger.info("Job %s removed from cache", job_id)


def clear_cache():
    """Clear entire cache (for testing)."""
    _update_cache(lambda cache: cache.clear())
    logger.info("Cache cleared")


def get_cache_stats() -> Dict[str, Any]:
    """Get cache statistics."""
    cache = _read_cache()
    return {
        "total_jobs": len(cache),
        "file_size_bytes": os.path.getsize(CACHE_FILE) if os.path.exists(CACHE_FILE) else 0,
        "cache_file": CACHE_FILE,
    }
