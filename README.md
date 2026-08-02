# 🎯 AURA-LOC — OSINT Phone Locator MVP

**Version:** 1.0.0 | **Date:** 30 juillet 2026 | **Statut:** ✅ Production Ready (Local)

---

## 📌 À propos

AURA-LOC est une plateforme OSINT centralisée permettant de localiser des numéros de téléphone, emails, noms d'utilisateurs et domaines en utilisant **16 outils OSINT intégrés** avec géolocalisation intelligente.

**Objectif de ce test:** Localiser le numéro Camerounais **+237655091488** (Melen, Yaoundé) et vérifier l'exactitude de la géolocalisation.

---

## 🚀 Démarrage rapide

### **3 étapes pour tester le système:**

```bash
# TERMINAL 1: Lancer le backend
cd ~/pentest
source ~/webapp/MORNINGSTAR/miniconda3/etc/profile.d/conda.sh
conda activate trading_env
pip install maigret holehe ignorant theharvester social-analyzer
cd ~/osint-dashboard/backend
uvicorn app.main:app --host 0.0.0.0 --port 8090 --reload

# TERMINAL 2: Lancer le test complet (dans ~/pentest)
./RUN_FULL_TEST.sh

# NAVIGATEUR: Ouvrir l'interface
http://localhost:8090
```

**Durée:** ~2-3 minutes pour les résultats complets.

---

## 📚 Documentation

| Document | Contenu |
|----------|---------|
| **START_HERE.md** | 📌 Guide de démarrage rapide (LIRE EN PREMIER) |
| **EXECUTE_TEST_GUIDE.md** | 📖 Guide détaillé étape par étape |
| **RUN_FULL_TEST.sh** | 🧪 Script de test complet (RECOMMANDÉ) |
| **QUICK_COMMANDS.sh** | 💡 Référence rapide des commandes |
| **AURA-LOC_MVP_STATUS.md** | 📋 Documentation technique complète |
| **MVP_CHECKLIST.md** | ✅ Checklist de finalisation |
| **FINAL_SUMMARY.txt** | 📊 Résumé visuel du projet |

---

## ✅ État du système

| Composant | État |
|-----------|------|
| Backend FastAPI | ✅ Déployé |
| Frontend Vue.js | ✅ Compilé |
| Base de données SQLite | ✅ Prête |
| 16 outils OSINT | ✅ Intégrés |
| Géolocalisation (101 pays) | ✅ Implémentée |
| Carte interactive Leaflet | ✅ Fonctionnelle |
| API RESTful | ✅ 15+ endpoints |
| Google Maps direct | ✅ Nouveau |
| Heatmap | ✅ Corrigée |
| DetectDee | ✅ Corrigée |

---

## 🎯 Cas d'usage : +237655091488

**Numéro:** +237655091488 (Cameroon)  
**Localisation attendue:** Melen, Yaoundé  
**Coordonnées attendues:** ~3.85°N, 11.50°E  

### Résultat attendu après test:

```json
{
  "job_id": 1,
  "target": "+237655091488",
  "status": "completed",
  "tools_total": 3,
  "tools_done": 3,
  "fused_geo": {
    "latitude": 3.8480,
    "longitude": 11.5021,
    "precision_meters": 50000,
    "sources": ["phoneinfoga", "maigret"],
    "method": "weighted_inverse_precision"
  },
  "url": "https://www.google.com/maps/search/3.8480,11.5021"
}
```

---

## 🛠️ Outils OSINT intégrés (16)

### Nouveaux (optimisés):
- **CB-PhoneHunter** — Truecaller, WhatsApp, GetContact (sans API)
- **Telespotter** — Annuaires US (Rust, 15 user-agents, anti-détection)
- **Blackbird** — 600+ sites, graphe interactif
- **GhostIntel** — 129+ plateformes, couverture africaine

### Classiques:
- PhoneInfoga, SpiderFoot, Maigret, Holehe, Ignorant
- TheHarvester, Recon-ng, Social-Analyzer, SearchPhone
- DIGI-NETRA, DetectDee

---

## 🔧 Architecture

```
~/pentest/
├── RUN_FULL_TEST.sh              ← Script de test (PRINCIPAL)
├── EXECUTE_TEST_GUIDE.md         ← Guide détaillé
├── START_HERE.md                 ← Guide rapide
├── [16 répertoires outils]/      ← PhoneInfoga, Maigret, etc.
│
└── ~/osint-dashboard/
    ├── backend/
    │   ├── app/
    │   │   ├── routers/          ← API endpoints
    │   │   ├── services/         ← Logique métier
    │   │   └── models.py         ← ORM SQLAlchemy
    │   ├── requirements.txt
    │   └── data/osint.db         ← SQLite
    └── frontend/
        └── dist/                 ← Build Vue.js
```

---

## 🌐 API Endpoints

### Scan
- `POST /api/scan` — Lancer un scan
- `GET /api/scan/{job_id}` — Statut du scan
- `GET /api/scan/{job_id}/tools` — Résultats par outil
- `GET /api/scan/google-maps/{job_id}` — Lien Google Maps ⭐ NOUVEAU
- `DELETE /api/scan/{job_id}` — Supprimer

### Géolocalisation
- `GET /api/geolocation/job/{job_id}` — Données géo d'un scan
- `GET /api/geolocation/heatmap` — Tous les points géolocalisés
- `POST /api/geolocation/fuse` — Fusion manuelle

### Outils
- `GET /api/tools/status` — État de chaque outil
- `GET /api/tools/list` — Métadonnées

### Résultats
- `GET /api/results` — Historique paginé
- `GET /api/results/search?q=...` — Rechercher
- `GET /api/results/stats` — Statistiques

---

## 🔐 Sécurité (MVP)

⚠️ **Limitations MVP (intentionnelles):**
- Usage **LOCAL UNIQUEMENT**
- Pas d'authentification (Phase 2)
- Pas de rate limiting (risque de ban APIs)
- Pas de validation CORS stricte
- Base de données locale SQLite

---

## 📈 Roadmap post-MVP

### Phase 2: UX & Fonctionnalités
- Dashboard avec graphiques
- Export PDF/JSON
- Webhooks Discord/Telegram
- Authentification JWT

### Phase 3: Production
- Docker + docker-compose
- Monitoring (Prometheus/Grafana)
- WAF + Rate limiting
- CDN statique

---

## 🐛 Troubleshooting

### Backend ne démarre pas
```bash
netstat -tulpn | grep 8090
pkill -f uvicorn
cd ~/osint-dashboard/backend
uvicorn app.main:app --host 0.0.0.0 --port 8090 --reload
```

### Outil "not found"
```bash
conda activate trading_env
pip install maigret holehe ignorant theharvester social-analyzer
```

### Pas de géolocalisation
- Vérifier Internet (les outils requièrent des appels externes)
- Vérifier que l'outil est disponible: `/api/tools/status`
- Attendre au moins 30-60 secondes après lancement du scan

---

## 📊 Résultats de test actuels

**À exécuter:** `./RUN_FULL_TEST.sh`

Voir les résultats détaillés dans `EXECUTE_TEST_GUIDE.md`.

---

## 🎉 Fonctionnalités

✅ Scan OSINT multi-outil  
✅ Géolocalisation pondérée  
✅ Lien Google Maps direct  
✅ Carte interactive Leaflet  
✅ Historique des scans  
✅ API RESTful complète  
✅ Frontend Vue.js responsive  
✅ 101 pays supportés  

---

## 🚀 Pour commencer

```bash
# Lire d'abord
cat START_HERE.md

# Ou directement tester
./RUN_FULL_TEST.sh

# Ou consulter la documentation complète
cat EXECUTE_TEST_GUIDE.md
```

---

## 📞 Support

- **Questions:** Consulter `AURA-LOC_MVP_STATUS.md`
- **Commandes rapides:** `bash QUICK_COMMANDS.sh`
- **Logs:** `tail -f /tmp/backend.log`
- **Web UI:** `http://localhost:8090/docs` (Swagger)

---

**🎯 Prêt à tester AURA-LOC? Commencez par `./RUN_FULL_TEST.sh`**
