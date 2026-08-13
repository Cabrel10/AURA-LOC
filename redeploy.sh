#!/bin/bash
# AURA-LOC — redéploiement reproductible sur un autre VPS
# Usage: git clone <repo> && cd PENTEST_WORK && ./redeploy.sh
set -e
cd "$(dirname "$0")"

git fetch origin
git checkout genspark_ai_developer
git pull origin genspark_ai_developer

# Stoppe l'instance courante si elle tourne (port 8090)
PID=$(ss -tlnp 2>/dev/null | grep ':8090' | grep -oP 'pid=\K[0-9]+' | head -1 || true)
[ -n "$PID" ] && kill "$PID" 2>/dev/null || true

exec ./setup_and_run.sh
