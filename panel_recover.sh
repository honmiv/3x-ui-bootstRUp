#!/usr/bin/env bash
set -euo pipefail

backup_dir="./backup"
working_dir="./working"

if [[ ! -d "$backup_dir" ]]; then
  echo "Error: Backup directory '$backup_dir' does not exist." >&2
  exit 1
fi

cp -r "$backup_dir"/. "$working_dir"/

compose_file="$working_dir/docker-compose/docker-compose.yml"
# [MIGRATION PHASE: geodata-persistence] Migrate legacy compose & ensure geodata exists on host before compose up
if [[ -f "common/remote_scripts/migration_geodata_compose.sh" ]]; then
  COMPOSE_FILE="$compose_file" bash common/remote_scripts/migration_geodata_compose.sh
fi
if [[ -f "$compose_file" ]]; then
  docker compose -f "$compose_file" --project-directory . up -d
  # [MIGRATION PHASE: geodata-persistence] Fallback copy if compose file could not be migrated
  if ! grep -q '/app/geodata' "$compose_file" 2>/dev/null; then
    if [[ -f "$working_dir/geodata/geoip-hydraponique.dat" ]]; then
      docker cp "$working_dir/geodata/geoip-hydraponique.dat" 3xui:/app/bin/geoip-hydraponique.dat 2>/dev/null || true
    fi
    if [[ -f "$working_dir/geodata/geosite-hydraponique.dat" ]]; then
      docker cp "$working_dir/geodata/geosite-hydraponique.dat" 3xui:/app/bin/geosite-hydraponique.dat 2>/dev/null || true
    fi
  fi
else
  echo "Warning: docker-compose.yml not found at $compose_file. Service was not restarted." >&2
fi

echo "Rollback completed successfully."