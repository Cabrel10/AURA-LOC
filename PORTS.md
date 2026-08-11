# AURA-LOC (PENTEST_WORK) — Ports et services (169.58.67.16)

| Port | Service | URL | État |
|------|---------|-----|------|
| 8090 | AURA-LOC (FastAPI uvicorn: frontend + API) | http://169.58.67.16:8090 | ACTIF (pid uvicorn, lancé Aug 2) |

## Endpoints API
- `GET /api/health` — healthcheck
- `GET /api/stats` — stats scans
- `GET /api/scans` / `POST /api/scan` / `GET|DELETE /api/scan/{job_id}`
- `GET /api/tools` / `GET /api/tools/status`
- `GET /docs` — Swagger UI

## Notes
- Usage: éducation OSINT (localisation téléphone) — 16 outils, fusion géo pondérée
- DB locale SQLite ignorée par git (backend/data/)
- GeoLite2-City.mmdb (64M) présent localement
GitHub: https://github.com/Cabrel10/AURA-LOC (branche genspark_ai_developer)
