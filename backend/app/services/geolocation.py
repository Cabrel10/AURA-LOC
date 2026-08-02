"""
Geolocation services — extraction & weighted fusion algorithm.

Fusion formula:
    weight_i  = 1 / max(precision_m_i, 1)
    lat_fused = Σ(lat_i × w_i) / Σw_i
    lon_fused = Σ(lon_i × w_i) / Σw_i
    precision = 1000 / Σw_i   (estimated metres)

A tighter precision_m → higher weight → dominates the fusion.
"""
import math
import re
import logging
from typing import Optional

logger = logging.getLogger(__name__)


def _coordinate(value, minimum: float, maximum: float) -> Optional[float]:
    """Parse and validate a coordinate without rejecting valid zero values."""
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed) or not minimum <= parsed <= maximum:
        return None
    return parsed


def normalize_fused_geo(value: Optional[dict]) -> Optional[dict]:
    """Return the canonical API coordinate schema for every fusion pipeline.

    Historical jobs may contain either ``lat/lon``, ``latitude/longitude`` or a
    nested ``country_center``. The frontend and Google Maps endpoint consume
    only the canonical names. Country-only coordinates remain explicitly
    approximate and are never presented as handset GPS data.
    """
    if not isinstance(value, dict):
        return None

    result = dict(value)
    latitude = _coordinate(result.get("latitude"), -90.0, 90.0)
    longitude = _coordinate(result.get("longitude"), -180.0, 180.0)
    source = result.get("coordinate_source")
    approximate = bool(result.get("is_approximate", False))

    if latitude is None or longitude is None:
        latitude = _coordinate(result.get("lat"), -90.0, 90.0)
        longitude = _coordinate(result.get("lon"), -180.0, 180.0)

    if latitude is None or longitude is None:
        center = result.get("country_center")
        if isinstance(center, dict):
            latitude = _coordinate(center.get("lat"), -90.0, 90.0)
            longitude = _coordinate(center.get("lon"), -180.0, 180.0)
            if latitude is not None and longitude is not None:
                source = source or "nominatim_country_center"
                approximate = True

    if latitude is None or longitude is None:
        return result

    precision = result.get("precision_meters", result.get("precision_m"))
    try:
        precision = float(precision) if precision is not None else None
    except (TypeError, ValueError):
        precision = None
    if precision is None or not math.isfinite(precision) or precision <= 0:
        precision = 500_000.0 if approximate else 10_000.0

    result.update({
        "latitude": latitude,
        "longitude": longitude,
        "precision_meters": precision,
        "coordinate_source": source or "osint_fusion",
        "is_approximate": approximate,
    })
    return result


# ─── Weighted fusion ─────────────────────────────────────────────────────────

def fuse_geolocation(geo_points: list) -> Optional[dict]:
    """
    Fuse multiple {lat, lon, precision_m, source} dicts into one.
    Returns None if no valid points.
    """
    valid = []
    for point in geo_points or []:
        if not isinstance(point, dict):
            continue
        lat = _coordinate(point.get("lat"), -90.0, 90.0)
        lon = _coordinate(point.get("lon"), -180.0, 180.0)
        if lat is not None and lon is not None:
            valid.append({**point, "lat": lat, "lon": lon})
    if not valid:
        return None

    weights = [1.0 / max(float(p.get("precision_m", 1000)), 1.0) for p in valid]
    total_w = sum(weights)

    lat = sum(float(p["lat"]) * w for p, w in zip(valid, weights)) / total_w
    lon = sum(float(p["lon"]) * w for p, w in zip(valid, weights)) / total_w
    # Inverse-precision weights have units 1/metre, so the combined uncertainty
    # is ``1 / Σw``. The previous extra factor of 1000 inflated 500 km to
    # 500,000 km in the dashboard.
    precision = round(1.0 / total_w, 1)

    return normalize_fused_geo({
        "latitude": round(lat, 6),
        "longitude": round(lon, 6),
        "precision_meters": precision,
        "method": "weighted_inverse_precision",
        "sources_count": len(valid),
        "sources": [p.get("source", "unknown") for p in valid],
        "coordinate_source": "weighted_osint_fusion",
        "is_approximate": any(p.get("is_approximate", False) for p in valid),
    })


# ─── Per-tool extraction ──────────────────────────────────────────────────────

def extract_geo(data: dict, tool_name: str) -> Optional[dict]:
    """
    Extract a {lat, lon, precision_m, source} dict from a tool's raw output.
    Returns None if no geo data is available.
    """
    if not data or "error" in data:
        return None

    try:
        extractor = _EXTRACTORS.get(tool_name.lower())
        if extractor:
            return extractor(data)
    except Exception as exc:
        logger.debug(f"Geo extraction failed for {tool_name}: {exc}")

    return None


# ─── Tool-specific extractors ─────────────────────────────────────────────────

def _from_phoneinfoga(data: dict) -> Optional[dict]:
    """
    PhoneInfoga API response:
    {
      "results": {
        "googlesearch": { ... },
        "numverify": { "country_code": "FR", ... },
        ...
      }
    }
    We use the MCC/MNC → country code → rough centroid.
    """
    # The CLI wrapper returns parsed fields under ``raw_data`` while older API
    # responses used ``results.numverify``. Accept both without losing provenance.
    payload = data.get("raw_data", data)
    if not isinstance(payload, dict):
        return None

    # Try direct lat/lon if present (e.g. from a future API version)
    if "lat" in payload and "lon" in payload:
        return {
            "lat": payload["lat"],
            "lon": payload["lon"],
            "precision_m": 50_000,
            "source": "phoneinfoga_direct",
            "is_approximate": False,
        }

    # Fallback: country centroid from either parsed CLI output or numverify.
    results = payload.get("results", {})
    numverify = results.get("numverify", {}) if isinstance(results, dict) else {}
    country_code = payload.get("country_code") or payload.get("country") or numverify.get("country_code", "")
    if country_code:
        centroid = _COUNTRY_CENTROIDS.get(str(country_code).upper())
        if centroid:
            return {
                "lat": centroid[0],
                "lon": centroid[1],
                "precision_m": 500_000,
                "source": "phoneinfoga_country_centroid",
                "country_code": str(country_code).upper(),
                "is_approximate": True,
            }
    return None


def _from_maigret(data: dict) -> Optional[dict]:
    """
    Maigret JSON output: iterate sites looking for location/geo fields.
    """
    for site_data in data.values():
        if not isinstance(site_data, dict):
            continue
        info = site_data.get("status", {})
        # Look for explicit lat/lon
        for key in ["lat", "latitude"]:
            if key in site_data:
                return {
                    "lat": site_data.get("lat") or site_data.get("latitude"),
                    "lon": site_data.get("lon") or site_data.get("longitude"),
                    "precision_m": 5000,
                    "source": "maigret_profile",
                }
    return None


def _from_theharvester(data: dict) -> Optional[dict]:
    """
    theHarvester: may include ip → geoip lookup results.
    """
    ips = data.get("ips", [])
    hosts = data.get("hosts", [])
    # No direct geo in theHarvester output; return None (IP-based geo not implemented here)
    return None


def _from_spiderfoot(data: dict) -> Optional[dict]:
    """
    SpiderFoot event data may contain GEOINFO or PHYSICAL_COORDINATES events.
    """
    events = data.get("events", [])
    for ev in events:
        if ev.get("type") == "PHYSICAL_COORDINATES":
            coords = ev.get("data", "")
            # Format: "lat, lon"
            match = re.match(r"([-\d.]+),\s*([-\d.]+)", coords)
            if match:
                return {
                    "lat": float(match.group(1)),
                    "lon": float(match.group(2)),
                    "precision_m": 10000,
                    "source": "spiderfoot_physical_coords",
                }
    return None


def _from_ignorant(data: dict) -> Optional[dict]:
    """ignorant doesn't provide geo — return None."""
    return None


def _from_holehe(data: dict) -> Optional[dict]:
    """holehe doesn't provide geo — return None."""
    return None


# ─── Dispatcher ──────────────────────────────────────────────────────────────

_EXTRACTORS = {
    "phoneinfoga":    _from_phoneinfoga,
    "maigret":        _from_maigret,
    "theharvester":   _from_theharvester,
    "spiderfoot":     _from_spiderfoot,
    "ignorant":       _from_ignorant,
    "holehe":         _from_holehe,
}


# ─── Country centroids (ISO α-2 → approximate lat/lon) ───────────────────────

_COUNTRY_CENTROIDS = {
    "FR": (46.2276, 2.2137),
    "DE": (51.1657, 10.4515),
    "GB": (55.3781, -3.4360),
    "US": (37.0902, -95.7129),
    "ES": (40.4637, -3.7492),
    "IT": (41.8719, 12.5674),
    "BE": (50.5039, 4.4699),
    "CH": (46.8182, 8.2275),
    "NL": (52.1326, 5.2913),
    "PT": (39.3999, -8.2245),
    "MA": (31.7917, -7.0926),
    "TN": (33.8869, 9.5375),
    "DZ": (28.0339, 1.6596),
    "CA": (56.1304, -106.3468),
    "AU": (-25.2744, 133.7751),
    "JP": (36.2048, 138.2529),
    "CN": (35.8617, 104.1954),
    "RU": (61.5240, 105.3188),
    "BR": (-14.2350, -51.9253),
    "IN": (20.5937, 78.9629),
    "ZA": (-30.5595, 22.9375),
    "NG": (9.0820, 8.6753),
    "MX": (23.6345, -102.5528),
    "AR": (-38.4161, -63.6167),
    "EG": (26.8206, 30.8025),
    "SA": (23.8859, 45.0792),
    "TR": (38.9637, 35.2433),
    "SN": (14.4974, -14.4524),
    "CI": (7.5400, -5.5471),
    "CM": (3.8480, 11.5021),
    "KE": (-0.0236, 37.9062),    # Kenya
    "ET": (9.1450, 40.4897),     # Ethiopia
    "UG": (1.3733, 32.2903),     # Uganda
    "TZ": (-6.3690, 34.8888),    # Tanzania
    "MZ": (-18.6657, 35.5296),   # Mozambique
    "ZW": (-19.0154, 29.1549),   # Zimbabwe
    "BW": (-22.3285, 24.6847),   # Botswana
    "NA": (-22.9576, 18.4904),   # Namibia
    "AO": (-11.2027, 17.8739),   # Angola
    "MG": (-18.7669, 46.8691),   # Madagascar
    "SO": (5.1521, 46.1996),     # Somalia
    "BJ": (9.3077, 2.3158),      # Benin
    "NE": (17.6078, 8.0817),     # Niger
    "TD": (15.4542, 18.7324),    # Chad
    "CF": (6.6111, 20.9394),     # Central African Republic
    "GQ": (1.5061, 10.2781),     # Equatorial Guinea
    "GA": (-0.8037, 11.6094),    # Gabon
    "CG": (-0.9848, 15.8277),    # Republic of the Congo
    "CD": (-4.6796, 21.0712),    # Democratic Republic of the Congo
    "ZM": (-13.1339, 27.8493),   # Zambia
    "RW": (-1.9403, 29.8739),    # Rwanda
    "BI": (-3.3739, 29.9189),    # Burundi
    "SL": (8.4606, -11.7799),    # Sierra Leone
    "LR": (6.4281, -9.4295),     # Liberia
    "GN": (9.9456, -9.6966),     # Guinea
    "ML": (17.5707, -3.9962),    # Mali
    "BF": (12.2383, -1.5616),    # Burkina Faso
    "CV": (16.5388, -24.1307),   # Cape Verde
    "ST": (0.1864, 6.6131),      # Sao Tome and Principe
    "SC": (-4.6796, 55.4920),    # Seychelles
    "MU": (-20.3484, 57.5522),   # Mauritius
    "MR": (21.0079, -10.9408),   # Mauritania
    "GM": (13.4494, -15.3101),   # Gambia
    "GW": (11.8596, -15.1804),   # Guinea-Bissau
    "SH": (-15.9659, -5.7027),   # Saint Helena
    "GH": (7.9465, -1.0232),
    "KE": (-0.0236, 37.9062),    # Kenya
    "ET": (9.1450, 40.4897),     # Ethiopia
    "UG": (1.3733, 32.2903),     # Uganda
    "TZ": (-6.3690, 34.8888),    # Tanzania
    "MZ": (-18.6657, 35.5296),   # Mozambique
    "ZW": (-19.0154, 29.1549),   # Zimbabwe
    "BW": (-22.3285, 24.6847),   # Botswana
    "NA": (-22.9576, 18.4904),   # Namibia
    "AO": (-11.2027, 17.8739),   # Angola
    "MG": (-18.7669, 46.8691),   # Madagascar
    "SO": (5.1521, 46.1996),     # Somalia
    "BJ": (9.3077, 2.3158),      # Benin
    "NE": (17.6078, 8.0817),     # Niger
    "TD": (15.4542, 18.7324),    # Chad
    "CF": (6.6111, 20.9394),     # Central African Republic
    "GQ": (1.5061, 10.2781),     # Equatorial Guinea
    "GA": (-0.8037, 11.6094),    # Gabon
    "CG": (-0.9848, 15.8277),    # Republic of the Congo
    "CD": (-4.6796, 21.0712),    # Democratic Republic of the Congo
    "ZM": (-13.1339, 27.8493),   # Zambia
    "RW": (-1.9403, 29.8739),    # Rwanda
    "BI": (-3.3739, 29.9189),    # Burundi
    "SL": (8.4606, -11.7799),    # Sierra Leone
    "LR": (6.4281, -9.4295),     # Liberia
    "GN": (9.9456, -9.6966),     # Guinea
    "ML": (17.5707, -3.9962),    # Mali
    "BF": (12.2383, -1.5616),    # Burkina Faso
    "CV": (16.5388, -24.1307),   # Cape Verde
    "ST": (0.1864, 6.6131),      # Sao Tome and Principe
    "SC": (-4.6796, 55.4920),    # Seychelles
    "MU": (-20.3484, 57.5522),   # Mauritius
    "COM": (-12.8278, 45.1667),  # Comoros
    "MR": (21.0079, -10.9408),   # Mauritania
    "GM": (13.4494, -15.3101),   # Gambia
    "GW": (11.8596, -15.1804),   # Guinea-Bissau
    "SH": (-15.9659, -5.7027),   # Saint Helena
}
