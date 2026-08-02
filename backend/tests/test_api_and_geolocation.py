from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.main import app
from app.services.cli_tools import _positive_result_lines, _source_cli
from app.services.geolocation import fuse_geolocation, normalize_fused_geo
from app.tasks import _score, _tool_failure


client = TestClient(app)


def test_health_cannot_be_captured_by_integer_job_route():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_non_integer_job_paths_return_404_instead_of_validation_error():
    assert client.get("/api/not-an-int").status_code == 404
    assert client.get("/api/scan/not-an-int").status_code == 404


def test_documented_scan_route_is_registered():
    response = client.get("/api/scan/999999999")
    assert response.status_code == 404
    assert response.json() == {"detail": "Job not found"}


def test_historical_country_center_is_normalized_for_frontend_and_maps():
    normalized = normalize_fused_geo({
        "country": "Cameroon",
        "country_center": {"lat": "4.6125522", "lon": "13.1535811"},
        "confidence": 50,
    })

    assert normalized["latitude"] == 4.6125522
    assert normalized["longitude"] == 13.1535811
    assert normalized["precision_meters"] == 500_000.0
    assert normalized["coordinate_source"] == "nominatim_country_center"
    assert normalized["is_approximate"] is True


def test_weighted_fusion_accepts_valid_zero_coordinates():
    fused = fuse_geolocation([
        {"lat": 0, "lon": 0, "precision_m": 1000, "source": "equator"},
        {"lat": 1, "lon": 1, "precision_m": 1000, "source": "second"},
    ])

    assert fused["latitude"] == 0.5
    assert fused["longitude"] == 0.5
    assert fused["coordinate_source"] == "weighted_osint_fusion"


def test_invalid_coordinates_are_not_exposed():
    normalized = normalize_fused_geo({"lat": 120, "lon": 240})
    assert "latitude" not in normalized
    assert "longitude" not in normalized


def test_dashboard_and_supporting_endpoints_are_available():
    dashboard = client.get("/")
    assert dashboard.status_code == 200
    assert "AURA-LOC" in dashboard.text
    assert 'src="/assets/app.js"' in dashboard.text

    assert client.get("/assets/app.js").status_code == 200
    tools = client.get("/api/tools")
    assert tools.status_code == 200
    assert "phoneinfoga" in tools.json()["tools"]
    assert client.get("/api/stats").status_code == 200
    assert client.get("/api/scans").status_code == 200


def test_standalone_scan_dispatches_local_worker(monkeypatch):
    monkeypatch.setattr("app.tasks._execute_full_scan", lambda job_id: None)
    monkeypatch.setenv("USE_CELERY", "0")

    response = client.post(
        "/api/scan",
        json={
            "target": "authorized-test-user",
            "target_type": "username",
            "tools": ["maigret"],
            "enable_geolocation": True,
        },
    )
    assert response.status_code == 202
    job_id = response.json()["job_id"]
    assert client.get(f"/api/scan/{job_id}").status_code == 200
    assert client.get(f"/api/scan/{job_id}/tools").status_code == 200
    assert client.delete(f"/api/scan/{job_id}").status_code == 204


def test_tool_failures_are_not_reported_as_done():
    assert _tool_failure({"error": "command not found", "returncode": -1}) == "command not found"
    assert _tool_failure({"status": "error", "error": "invalid target"}) == "invalid target"
    assert _tool_failure({"returncode": 2, "stderr": "bad flags"}) == "bad flags"
    assert _tool_failure({"returncode": 0, "found": []}) is None


def test_empty_successful_results_have_zero_confidence():
    assert _score({"found": [], "total_found": 0, "returncode": 0}) == 0
    assert _score({"filtered_results": {}, "filtered_count": 0}) == 0
    assert _score({"found": False, "raw_data": {}}) == 0
    assert _score({"found": ["[+] example.com"], "returncode": 0}) == 50


def test_source_cli_uses_local_pythonpath(monkeypatch, tmp_path):
    observed = {}

    def fake_run(command, **kwargs):
        observed["command"] = command
        observed.update(kwargs)
        return SimpleNamespace(stdout="ok\n", stderr="", returncode=0)

    monkeypatch.setattr("app.services.cli_tools.subprocess.run", fake_run)
    result = _source_cli(tmp_path, "holehe", ["--help"], timeout=7)

    assert result == {"stdout": "ok", "stderr": "", "returncode": 0}
    assert observed["command"][-1] == "--help"
    assert observed["cwd"] == tmp_path
    assert observed["timeout"] == 7
    assert observed["env"]["PYTHONPATH"].split(":")[0] == str(tmp_path)
    assert observed["env"]["PYTHONDONTWRITEBYTECODE"] == "1"


def test_source_cli_reports_missing_source_directory():
    result = _source_cli(Path("/definitely/missing/aura-tool"), "holehe", [])
    assert result["returncode"] == -1
    assert result["error"].startswith("source directory not found:")


def test_cli_legends_are_not_counted_as_positive_results():
    output = "\n".join([
        "[+] github.com",
        "[+] Email used, [-] Email not used, [x] Rate limit, [!] Error",
        "[-] Email not used",
    ])
    assert _positive_result_lines(output, "[+] Email used") == ["[+] github.com"]
