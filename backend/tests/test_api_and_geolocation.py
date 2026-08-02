from fastapi.testclient import TestClient

from app.main import app
from app.services.geolocation import fuse_geolocation, normalize_fused_geo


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
