#!/bin/bash
# AURA-LOC — Setup & Run (reproductible sur tout VPS frais)
# Usage: ./setup_and_run.sh
set -e
cd "$(dirname "$0")"

echo "=== [1/3] Création du venv ==="
python3 -m venv venv
source venv/bin/activate

echo "=== [2/3] Installation des dépendances ==="
pip install --upgrade pip
pip install -r backend/requirements.txt

echo "=== [3/3] Lancement du backend sur :8090 ==="
cd backend
exec uvicorn app.main:app --host 0.0.0.0 --port 8090 --reload
