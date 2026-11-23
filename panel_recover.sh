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
if [[ -f "$compose_file" ]]; then
  docker compose -f "$compose_file" --project-directory . up -d
  if [[ -f "$working_dir/geodata/geoip-hydraponique.dat" ]]; then
    docker cp "$working_dir/geodata/geoip-hydraponique.dat" 3xui:/app/bin/geoip-hydraponique.dat 2>/dev/null || true
  fi
  if [[ -f "$working_dir/geodata/geosite-hydraponique.dat" ]]; then
    docker cp "$working_dir/geodata/geosite-hydraponique.dat" 3xui:/app/bin/geosite-hydraponique.dat 2>/dev/null || true
  fi
else
  echo "Warning: docker-compose.yml not found at $compose_file. Service was not restarted." >&2
fi

echo "Rollback completed successfully."