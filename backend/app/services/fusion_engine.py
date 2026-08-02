"""
Fusion Engine — Orchestration intelligente avec croisement de données OSINT.

Pipeline :
1. PhoneInfoga (API) → pays, opérateur, géolocalisation
2. Si nom trouvé → génère emails probables → Holehe/Ignorant
3. Si emails validés → extrait pseudos → Maigret
4. Croisement géolocalisation par consensus
5. Scoring de confiance
"""
import re
import json
import logging
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class OSINTContext:
    """État du scan fusion — accumule découvertes cross-outil."""
    phone: str
    carrier: Optional[str] = None
    country: Optional[str] = None
    line_type: Optional[str] = None
    names_found: List[str] = field(default_factory=list)
    emails_generated: List[str] = field(default_factory=list)
    emails_verified: List[str] = field(default_factory=list)
    usernames_found: List[str] = field(default_factory=list)
    geo_fused: Optional[Dict] = None
    confidence_score: int = 0

    def __post_init__(self):
        if self.names_found is None:
            self.names_found = []
        if self.emails_generated is None:
            self.emails_generated = []
        if self.emails_verified is None:
            self.emails_verified = []
        if self.usernames_found is None:
            self.usernames_found = []


class FusionEngine:
    """Moteur de fusion intelligent pour orchestrer les scans OSINT."""

    def __init__(self):
        self.context: Optional[OSINTContext] = None
        self.all_results: List[Dict] = []

    @staticmethod
    def filter_maigret_results(raw_maigret_data: Dict) -> Dict:
        """
        Filtre les résultats Maigret pour éliminer les faux positifs (404s).
        Garde seulement les comptes avec HTTP 200-299.
        """
        filtered = {}
        for site_name, site_data in raw_maigret_data.items():
            if not isinstance(site_data, dict):
                continue
            
            status = site_data.get("status", {})
            http_status = site_data.get("http_status", 0)
            
            # Garde seulement si HTTP 200-299 (succès) et site_status = "Claimed"
            is_valid = (200 <= http_status < 300) and status.get("status") == "Claimed"
            
            if is_valid:
                filtered[site_name] = site_data
                logger.info(f"✓ {site_name}: HTTP {http_status} - VALID")
            else:
                logger.debug(f"✗ {site_name}: HTTP {http_status} - Filtered out")
        
        return filtered

    def generate_emails_from_name(self, name: str, phone: str = "") -> List[str]:
        """Génère les emails probables depuis un nom."""
        if not name or len(name.strip()) < 2:
            return []
        
        parts = name.lower().strip().split()
        if len(parts) < 2:
            # Single name — fallback à patterns génériques
            single = parts[0]
            return [
                f"{single}@gmail.com",
                f"{single}@yahoo.com",
                f"{single}@outlook.com",
            ]
        
        prenom, nom = parts[0], parts[-1]
        domains = ["gmail.com", "yahoo.com", "outlook.com", "hotmail.com"]
        patterns = [
            f"{prenom}.{nom}",
            f"{prenom}{nom}",
            f"{nom}.{prenom}",
            f"{prenom}_{nom}",
            f"{prenom}{nom}123",
        ]
        
        emails = [f"{pat}@{d}" for pat in patterns for d in domains]
        return list(set(emails))[:15]  # Limite à 15 pour ne pas tester tous

    def generate_usernames_from_name(self, name: str) -> List[str]:
        """Génère les pseudos probables depuis un nom."""
        if not name or len(name.strip()) < 2:
            return []
        
        parts = name.lower().strip().split()
        if len(parts) < 2:
            return []
        
        prenom, nom = parts[0], parts[-1]
        return list(set([
            f"{prenom}{nom}",
            f"{prenom}.{nom}",
            f"{nom}{prenom}",
            f"{prenom}_{nom}",
            f"{prenom}{nom}123",
            f"{prenom[0]}{nom}",
            f"{prenom}{nom[0]}",
        ]))

    def fuse_geo(self, results: List[Dict]) -> Optional[Dict]:
        """
        3-layer geolocation fusion:
        Layer 1: PhoneInfoga data (country, carrier)
        Layer 2: Maigret results (location hints)
        Layer 3: Nominatim geocoding (GPS)
        """
        from .geo_layers import extract_geo_from_phoneinfoga, extract_geo_from_maigret_results, fuse_three_layers
        from .geolocation import normalize_fused_geo
        
        layer1_geo = None
        layer2_geo = None
        
        # Extract Layer 1 (PhoneInfoga)
        for result in results:
            if result.get("tool") == "phoneinfoga" and result.get("status") == "done":
                # Note: raw_data has nested structure: raw_data -> raw_data
                raw_outer = result.get("raw_data", {})
                raw = raw_outer.get("raw_data", raw_outer)  # Get inner raw_data if exists, else use outer
                layer1_geo = extract_geo_from_phoneinfoga(raw)
                break
        
        # Extract Layer 2 (Maigret)
        for result in results:
            if result.get("tool") == "maigret" and result.get("status") == "done":
                raw = result.get("raw_data", {})
                layer2_geo = extract_geo_from_maigret_results(raw)
                if layer2_geo:
                    break
        
        # Fuse all layers
        fused = normalize_fused_geo(fuse_three_layers(layer1_geo, layer2_geo))

        if fused:
            logger.info(f"[Fusion] Geo fused: {fused.get('country')} (confidence: {fused.get('confidence')}%)")
        
        return fused

    def extract_names_from_phoneinfoga(self, raw_data: Dict) -> List[str]:
        """Extrait les noms/prénoms possibles depuis PhoneInfoga."""
        names = set()

        if isinstance(raw_data, dict):
            # Patterns courants dans les réponses PhoneInfoga
            for key in ["name", "owner", "subscriber", "user", "displayName"]:
                if key in raw_data and raw_data[key] and isinstance(raw_data[key], str):
                    name = raw_data[key].strip()
                    if len(name) > 2:
                        names.add(name)

            # Cherche aussi dans les champs du carrier
            if "carrier" in raw_data and raw_data["carrier"]:
                self.context.carrier = raw_data["carrier"]
            if "country" in raw_data and raw_data["country"]:
                self.context.country = raw_data["country"]
            if "line_type" in raw_data and raw_data["line_type"]:
                self.context.line_type = raw_data["line_type"]

        return list(names)

    def extract_usernames_from_emails(self, email_results: List[Dict]) -> List[str]:
        """Extrait les pseudos depuis les résultats d'emails (Holehe)."""
        usernames = set()

        for result in email_results:
            if result.get("status") == "done" and result.get("raw_data"):
                raw = result["raw_data"]
                if isinstance(raw, dict):
                    # Si Holehe a trouvé des comptes, extrait les pseudos
                    if "found" in raw and isinstance(raw["found"], list):
                        for account in raw["found"]:
                            if "username" in account and account["username"]:
                                usernames.add(account["username"])
                            if "user" in account and account["user"]:
                                usernames.add(account["user"])

        return list(usernames)

    def _calculate_confidence(self, results: List[Dict]) -> int:
        """Calcule un score de confiance basé sur la richesse des données."""
        score = 0
        for r in results:
            if r.get("found"):
                score += 20
            if r.get("geo_data"):
                score += 15
            if r.get("raw_data", {}).get("found"):
                score += 10
        score += 5 * (1 if self.context.carrier else 0)
        score += 5 * (1 if self.context.country else 0)
        return min(score, 100)

    def run_fused_scan(self, phone: str, tool_runner) -> Dict[str, Any]:
        """
        Pipeline intelligent :
        1. PhoneInfoga (source primaire)
        2. Génère emails depuis noms trouvés
        3. Holehe/Ignorant avec emails
        4. Maigret avec pseudos
        5. Fusion géo
        
        NOTE: Même si PhoneInfoga échoue, on continue le pipeline avec le numéro brut.
        """
        self.context = OSINTContext(phone=phone)
        self.all_results = []

        logger.info(f"[Fusion] Starting fused scan for {phone}")

        # ── Phase 1: PhoneInfoga (source primaire) ──────────────────
        logger.info(f"[Fusion] Phase 1: Running PhoneInfoga")
        try:
            phone_result = tool_runner("phoneinfoga", phone, "phone")
            self.all_results.append(phone_result)
            
            # Extraction du nom et infos géo
            if phone_result.get("status") == "done":
                raw = phone_result.get("raw_data", {})
                names = self.extract_names_from_phoneinfoga(raw)
                self.context.names_found.extend(names)
                logger.info(f"[Fusion] PhoneInfoga done: found {len(names)} names")
        except Exception as exc:
            logger.error(f"[Fusion] PhoneInfoga failed: {exc}")

        # ── Phase 2: Emails → Holehe/Ignorant ─────────────────────
        if self.context.names_found:
            logger.info(f"[Fusion] Names found: {self.context.names_found}")
            for name in self.context.names_found[:2]:  # Max 2 noms
                emails = self.generate_emails_from_name(name, phone)
                self.context.emails_generated.extend(emails)
                
                # Teste les emails
                for email in emails[:4]:  # Max 4 emails par nom
                    try:
                        logger.info(f"[Fusion] Running Holehe on {email}")
                        holehe_result = tool_runner("holehe", email, "email")
                        self.all_results.append(holehe_result)
                        
                        if holehe_result.get("status") == "done":
                            # Extrait les usernames
                            usernames = self.extract_usernames_from_emails([holehe_result])
                            self.context.usernames_found.extend(usernames)
                            if holehe_result.get("raw_data", {}).get("found"):
                                self.context.emails_verified.append(email)
                    except Exception as exc:
                        logger.error(f"[Fusion] Holehe on {email} failed: {exc}")
        
        # ── Phase 2b: Ignorant sur le numéro brut ─────────────────
        try:
            logger.info(f"[Fusion] Phase 2b: Running Ignorant on {phone}")
            ignorant_result = tool_runner("ignorant", phone, "phone")
            self.all_results.append(ignorant_result)
        except Exception as exc:
            logger.error(f"[Fusion] Ignorant failed: {exc}")

        # ── Phase 3: Maigret avec pseudos trouvés ────────────────
        # Génère pseudos depuis noms ET extrait depuis résultats email
        usernames_to_check = set(self.context.usernames_found)
        
        # Si pas de usernames, génère depuis les noms trouvés
        if not usernames_to_check and self.context.names_found:
            for name in self.context.names_found[:2]:
                generated = self.generate_usernames_from_name(name)
                usernames_to_check.update(generated)
        
        # Fallback : utilise le numéro comme username (heuristique dangereuse mais utile)
        if not usernames_to_check:
            usernames_to_check.add(phone)
            logger.info(f"[Fusion] No usernames found, using phone as fallback for Maigret")

        if usernames_to_check:
            logger.info(f"[Fusion] Phase 3: Running Maigret on usernames")
            for username in list(usernames_to_check)[:5]:  # Limite à 5
                try:
                    logger.info(f"[Fusion] Running Maigret on {username}")
                    maigret_result = tool_runner("maigret", username, "username")
                    
                    # Handle new format with filtered_results
                    if "filtered_results" in maigret_result:
                        original = maigret_result.get("original_count", 0)
                        filtered = maigret_result.get("filtered_count", 0)
                        logger.info(f"[Fusion] Maigret {username}: {original} → {filtered} after filtering")
                        # Add to results as dict (already filtered)
                        self.all_results.append({
                            "tool": "maigret",
                            "status": "done",
                            "raw_data": maigret_result["filtered_results"],
                            "confidence": 75 if filtered > 0 else 0,
                            "duration_s": 0
                        })
                    else:
                        self.all_results.append(maigret_result)

                except Exception as exc:
                    logger.error(f"[Fusion] Maigret on {username} failed: {exc}")

        # ── Phase 4: Fusion géolocalisation ──────────────────────
        self.context.geo_fused = self.fuse_geo(self.all_results)
        logger.info(f"[Fusion] Fused geo: {self.context.geo_fused}")

        # ── Calcul confiance ────────────────────────────────────
        self.context.confidence_score = self._calculate_confidence(self.all_results)

        logger.info(
            f"[Fusion] Scan complete. "
            f"Confidence: {self.context.confidence_score}%, "
            f"Names: {len(self.context.names_found)}, "
            f"Emails: {len(self.context.emails_verified)}, "
            f"Geo: {self.context.geo_fused is not None}"
        )

        return {
            "context": self.context.__dict__,
            "results": self.all_results,
            "confidence": self.context.confidence_score,
            "data_sources": len([r for r in self.all_results if r.get("raw_data", {}).get("found")]),
        }
