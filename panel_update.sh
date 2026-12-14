#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 || -z "$1" ]]; then
  echo "Usage: $0 <version>" >&2
  exit 1
fi

version="$1"
compose_file="working/docker-compose/docker-compose.yml"

if [[ ! -f "$compose_file" ]]; then
  echo "File not found: $compose_file" >&2
  exit 1
fi

./panel_backup.sh

# [MIGRATION PHASE: geodata-persistence] Migrate legacy compose & ensure geodata exists on host before recreating 3xui
if [[ -f "common/remote_scripts/migration_geodata_compose.sh" ]]; then
  bash common/remote_scripts/migration_geodata_compose.sh
fi

tmp_file=$(mktemp)
trap 'rm -f "$tmp_file"' EXIT

awk -v ver="$version" '
  function get_indent(line) {
    if (match(line, /^[[:space:]]*/))
      return RLENGTH
    return 0
  }

  /^[[:space:]]*3xui:[[:space:]]*$/ {
    in_3xui = 1
    indent = get_indent($0)
    print
    next
  }

  in_3xui && /^[[:space:]]*[^[:space:]]/ {
    if (get_indent($0) <= indent) {
      in_3xui = 0
    }
  }

  in_3xui && /^[[:space:]]*image:[[:space:]]*/ {
    sub(/ghcr\.io\/mhsanaei\/3x-ui:[^"\047 ]*/, "ghcr.io/mhsanaei/3x-ui:" ver)
  }

  { print }
' "$compose_file" > "$tmp_file"

mv "$tmp_file" "$compose_file"

# Legacy fallback: only bridge ./templates -> panel/templates when the compose
# file actually references the old build context (pre-"panel/" repo layout).
if [[ -f "$compose_file" ]] && grep -qE 'context:[[:space:]]+\./templates' "$compose_file" && [[ -d panel/templates && ! -e templates ]]; then
  ln -s panel/templates templates
fi

docker compose -f "$compose_file" --project-directory . up -d 3xui

# [MIGRATION PHASE: geodata-persistence] Fallback copy if compose file could not be migrated
if ! grep -q '/app/geodata' "$compose_file" 2>/dev/null; then
  if [[ -f "./working/geodata/geoip-hydraponique.dat" ]]; then
    docker cp "./working/geodata/geoip-hydraponique.dat" 3xui:/app/bin/geoip-hydraponique.dat 2>/dev/null || true
  fi
  if [[ -f "./working/geodata/geosite-hydraponique.dat" ]]; then
    docker cp "./working/geodata/geosite-hydraponique.dat" 3xui:/app/bin/geosite-hydraponique.dat 2>/dev/null || true
  fi
fi