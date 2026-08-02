"""
3-layer geolocation strategy:
Layer 1: Country + Carrier (PhoneInfoga)
Layer 2: City/Region from extracted data (Maigret results parsing)
Layer 3: GPS coordinates (Nominatim geocoding)
"""
import logging
import re
import time
import random
from typing import Optional, Dict, Any
import requests

logger = logging.getLogger(__name__)

# ─── Layer 1: Extract from PhoneInfoga ──────────────────────────────────────

def extract_geo_from_phoneinfoga(raw_data: Dict) -> Optional[Dict]:
    """Extract country, carrier, timezone from PhoneInfoga output."""
    if not raw_data:
        return None
    
    geo = {}
    
    # PhoneInfoga text parser returns country as "CM", "US", etc.
    if "country" in raw_data:
        geo["country_code"] = raw_data["country"]
        geo["country"] = _country_code_to_name(raw_data["country"])
    
    if "carrier" in raw_data:
        geo["carrier"] = raw_data["carrier"]
    
    if "line_type" in raw_data:
        geo["line_type"] = raw_data["line_type"]
    
    # Add country mapping
    if geo:
        logger.info(f"[Geo] Layer 1 (PhoneInfoga): country={geo.get('country')}, carrier={geo.get('carrier')}")
        return geo
    
    return None


# ─── Layer 2: Extract from Maigret results ──────────────────────────────────

def extract_geo_from_maigret_results(raw_data: Dict) -> Optional[Dict]:
    """
    Parse Maigret results to extract location hints.
    Maigret returns: {site_name: {url, status, ...}, ...}
    """
    if not raw_data or not isinstance(raw_data, dict):
        return None
    
    geo_candidates = {}
    
    for site, data in raw_data.items():
        if not isinstance(data, dict):
            continue
        
        # Extract URL and look for location patterns
        url = data.get("url", "")
        
        # Common patterns: domain.loc, domain.country, etc.
        # Examples: reddit.com/user/..., github.com/user/..., linkedin.com/in/...
        # These don't have location info embedded
        
        # Look for location clues in metadata if available
        if "location" in data:
            loc = data["location"]
            if isinstance(loc, str):
                geo_candidates[loc] = geo_candidates.get(loc, 0) + 1
    
    # Return most common location mentioned
    if geo_candidates:
        best_location = max(geo_candidates.items(), key=lambda x: x[1])[0]
        logger.info(f"[Geo] Layer 2 (Maigret): found location hint: {best_location}")
        return {"location_hint": best_location}
    
    return None


# ─── Layer 3: Geocode city to GPS ────────────────────────────────────────────

def nominatim_geocode(city: str, country: str = None) -> Optional[Dict]:
    """
    Get GPS coordinates from city name using Nominatim (OpenStreetMap).
    Free, no API key required, but respects rate limits (1 req/sec).
    """
    if not city or len(city) < 2:
        return None
    
    try:
        # Construct query
        query = f"{city}, {country}" if country else city
        
        url = "https://nominatim.openstreetmap.org/search"
        params = {
            "q": query,
            "format": "json",
            "limit": 1,
        }
        headers = {
            "User-Agent": "AURA-LOC/1.0 (+http://aura-loc.local)",
        }
        
        response = requests.get(url, params=params, headers=headers, timeout=10)
        
        if response.status_code == 200:
            data = response.json()
            if data and len(data) > 0:
                result = data[0]
                coords = {
                    "lat": float(result.get("lat")),
                    "lon": float(result.get("lon")),
                    "display_name": result.get("display_name"),
                    "importance": float(result.get("importance", 0)),
                }
                logger.info(f"[Geo] Layer 3 (Nominatim): {city} → {coords['lat']}, {coords['lon']}")
                return coords
        
        return None
        
    except requests.exceptions.RequestException as e:
        logger.warning(f"[Geo] Nominatim request failed: {e}")
        return None
    except (ValueError, KeyError) as e:
        logger.warning(f"[Geo] Failed to parse Nominatim response: {e}")
        return None


# ─── Fusion logic ────────────────────────────────────────────────────────────

def fuse_three_layers(layer1: Optional[Dict], layer2: Optional[Dict]) -> Optional[Dict]:
    """
    Fuse the three geolocation layers.
    
    Layer 1: country_code, carrier (high confidence)
    Layer 2: location hints from Maigret
    Layer 3: GPS coordinates (via Nominatim)
    
    Returns: {country, country_code, carrier, city, lat, lon, confidence}
    """
    if not layer1 and not layer2:
        return None
    
    result = {}
    confidence_score = 0
    
    # Start with Layer 1 (most reliable)
    if layer1:
        result.update(layer1)
        confidence_score += 40  # Country/carrier is 40% confidence
    
    # Try to enhance with Layer 2
    if layer2:
        if "location_hint" in layer2:
            result["city"] = layer2["location_hint"]
            confidence_score += 20  # Location hint adds 20%
    
    # Attempt geocoding to get GPS
    city_name = result.get("city")
    country_name = result.get("country")
    
    if city_name:
        time.sleep(random.uniform(0.5, 1.5))  # Rate limit: Nominatim ~1 req/sec
        coords = nominatim_geocode(city_name, country_name)
        if coords:
            result.update(coords)
            result["coordinate_source"] = "nominatim_city"
            result["is_approximate"] = True
            result["precision_m"] = 25_000
            confidence_score += 40  # City centroid, not handset GPS.
    elif country_name:
        # Fallback: geocode just the country to get approximate center
        time.sleep(random.uniform(0.5, 1.5))
        coords = nominatim_geocode(country_name)
        if coords:
            result["country_center"] = coords
            result["coordinate_source"] = "nominatim_country_center"
            result["is_approximate"] = True
            result["precision_m"] = 500_000
            confidence_score += 10  # Country center is lower confidence
    
    result["confidence"] = min(confidence_score, 100)
    
    logger.info(f"[Geo] Fused result: confidence={result['confidence']}, has_gps={('lat' in result)}")
    return result


# ─── Helper: Country code to name ─────────────────────────────────────────────

def _country_code_to_name(code: str) -> Optional[str]:
    """Convert ISO 3166-1 alpha-2 country code to country name."""
    country_map = {
        "US": "United States",
        "GB": "United Kingdom",
        "FR": "France",
        "DE": "Germany",
        "IT": "Italy",
        "ES": "Spain",
        "CA": "Canada",
        "AU": "Australia",
        "JP": "Japan",
        "CN": "China",
        "IN": "India",
        "BR": "Brazil",
        "RU": "Russia",
        "ZA": "South Africa",
        "MX": "Mexico",
        "CM": "Cameroon",
        "NG": "Nigeria",
        "KE": "Kenya",
        "EG": "Egypt",
        "GH": "Ghana",
        "TZ": "Tanzania",
        "UG": "Uganda",
        "ET": "Ethiopia",
        "SD": "Sudan",
        "DZ": "Algeria",
        "MA": "Morocco",
        "TN": "Tunisia",
        "LY": "Libya",
        "KZ": "Kazakhstan",
        "UZ": "Uzbekistan",
        "PK": "Pakistan",
        "BD": "Bangladesh",
        "TH": "Thailand",
        "VN": "Vietnam",
        "PH": "Philippines",
        "ID": "Indonesia",
        "MY": "Malaysia",
        "SG": "Singapore",
        "TR": "Turkey",
        "IR": "Iran",
        "IQ": "Iraq",
        "SA": "Saudi Arabia",
        "AE": "United Arab Emirates",
        "IL": "Israel",
        "UA": "Ukraine",
        "PL": "Poland",
        "CZ": "Czech Republic",
        "SE": "Sweden",
        "NO": "Norway",
        "DK": "Denmark",
        "FI": "Finland",
        "CH": "Switzerland",
        "AT": "Austria",
        "BE": "Belgium",
        "NL": "Netherlands",
        "GR": "Greece",
        "PT": "Portugal",
        "CL": "Chile",
        "AR": "Argentina",
        "CO": "Colombia",
        "PE": "Peru",
        "VE": "Venezuela",
    }
    return country_map.get(code.upper())


if __name__ == "__main__":
    # Quick test
    layer1 = {"country_code": "CM", "country": "Cameroon", "carrier": "Orange Cameroon"}
    layer2 = {"location_hint": "Yaoundé"}
    
    result = fuse_three_layers(layer1, layer2)
    print(f"Fused result: {result}")
