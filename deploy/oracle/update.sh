#!/usr/bin/env bash
# Deploy the latest commit on the VM: pull, rebuild the image, restart changed services.
# Run from anywhere on the VM:  bash ~/researchos/deploy/oracle/update.sh
set -euo pipefail
cd "$(dirname "$0")"
git -C ../.. pull --ff-only
docker compose up -d --build
docker image prune -f >/dev/null
docker compose ps
