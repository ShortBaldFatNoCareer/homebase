#!/bin/bash
# Copies the newest nightly backup off the server. Runs hourly; sending the same day twice is harmless.
set -euo pipefail
newest=$(find /var/lib/docker/volumes/homebase_homebase-data/_data/backups -name 'homebase-*.db' | sort | tail -1)
[ -n "$newest" ] || { echo "no backup yet"; exit 0; }
curl -fsS --retry 5 -T "$newest" "$(cat /etc/homebase-backup-url)$(basename "$newest")"
echo "sent $(basename "$newest")"
