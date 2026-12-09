#!/usr/bin/env bash
# Pull the newest Kaagaz from GitHub and restart it with your settings.  sudo bash deploy/update.sh
set -euo pipefail
cd "$(dirname "$0")/.."
git pull --ff-only
PROFILE=()
if grep -q '^DOMAIN=.' .env 2>/dev/null; then PROFILE=(--profile https); fi
docker compose "${PROFILE[@]}" up -d --build
docker image prune -f >/dev/null
echo "Kaagaz updated and running."
