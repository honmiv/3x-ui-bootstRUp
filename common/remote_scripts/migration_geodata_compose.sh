# ==============================================================================
# [MIGRATION PHASE: geodata-persistence]
# Ensures legacy panel deployments (pre-2026-11-23) migrate cleanly to
# persistent ./working/geodata mounting + entrypoint injection in
# working/docker-compose/docker-compose.yml.
# Safe to remove once all legacy servers have been updated or recovered.
# ==============================================================================
migrate_geodata_and_compose() {
  local compose_target="${COMPOSE_FILE:-${compose_file:-working/docker-compose/docker-compose.yml}}"
  local geodata_dir="working/geodata"
  local f url tmp_file tmp_compose ep_line

  if [ -f "$compose_target" ] && ! grep -qE '^[[:space:]]*3xui:[[:space:]]*(#.*)?$' "$compose_target" 2>/dev/null; then
    return 0
  fi

  mkdir -p "$geodata_dir"

  for f in "geoip-hydraponique.dat" "geosite-hydraponique.dat"; do
    if [ ! -s "$geodata_dir/$f" ]; then
      docker cp "3xui:/app/bin/$f" "$geodata_dir/$f" 2>/dev/null || rm -f "$geodata_dir/$f"
    fi
    if [ ! -s "$geodata_dir/$f" ]; then
      if [ "$f" = "geoip-hydraponique.dat" ]; then
        url="https://cdn.jsdelivr.net/gh/hydraponique/roscomvpn-geoip/release/geoip.dat"
      else
        url="https://cdn.jsdelivr.net/gh/hydraponique/roscomvpn-geosite/release/geosite.dat"
      fi
      echo "[INFO] [MIGRATION PHASE: geodata-persistence] Downloading $f into $geodata_dir/..."
      tmp_file="$geodata_dir/$f.tmp.$$"
      if command -v curl >/dev/null 2>&1 && curl -fsSL --connect-timeout 10 --max-time 30 "$url" -o "$tmp_file" && [ -s "$tmp_file" ]; then
        mv "$tmp_file" "$geodata_dir/$f"
      else
        rm -f "$tmp_file"
        echo "[WARN] [MIGRATION PHASE: geodata-persistence] Failed to download $f; continuing."
      fi
    fi
  done

  if [ ! -f "$compose_target" ]; then
    return 0
  fi

  tmp_compose="${compose_target}.migrate.$$"
  ep_line='entrypoint: ["sh", "-c", "cp -u /app/geodata/*.dat /app/bin/ 2>/dev/null || cp /app/geodata/*.dat /app/bin/ 2>/dev/null || true; exec /app/DockerEntrypoint.sh"]'

  awk -v ep_line="$ep_line" '
    function get_indent(line) {
      if (match(line, /^[[:space:]]*/))
        return RLENGTH
      return 0
    }
    function indent_str(n,    s, i) {
      s = ""
      for (i = 0; i < n; i++) s = s " "
      return s
    }
    function is_ignorable(line) {
      return (line ~ /^[[:space:]]*$/ || line ~ /^[[:space:]]*#/)
    }

    NR == FNR {
      if (!in_3xui && /^[[:space:]]*3xui:[[:space:]]*(#.*)?$/) {
        in_3xui = 1
        svc_indent = get_indent($0)
        next
      }
      if (in_3xui) {
        if (is_ignorable($0)) next
        cur = get_indent($0)
        if (cur <= svc_indent) {
          in_3xui = 0
          in_vol = 0
          in_env = 0
        } else {
          if (prop_indent == 0) prop_indent = cur
          if (cur == prop_indent) {
            in_vol = 0
            in_env = 0
            if ($0 ~ /^[[:space:]]*entrypoint:[[:space:]]*/) has_ep = 1
            if ($0 ~ /^[[:space:]]*volumes:[[:space:]]*(#.*)?$/) { has_vol = 1; in_vol = 1 }
            if ($0 ~ /^[[:space:]]*environment:[[:space:]]*(#.*)?$/) { has_env = 1; in_env = 1 }
          } else {
            if (in_vol && $0 ~ /\/app\/geodata/) has_geodata_vol = 1
            if (in_env) {
              if ($0 ~ /^[[:space:]]*-[[:space:]]*/) env_is_list = 1
              if ($0 ~ /XRAY_LOCATION_ASSET/) has_asset_env = 1
            }
          }
        }
      }
      next
    }

    FNR == 1 {
      in_3xui = 0
      in_vol = 0
      in_env = 0
    }

    function flush_vol() {
      if (!has_geodata_vol && !done_vol) {
        if (vol_item_indent == 0) vol_item_indent = prop_indent + 2
        print indent_str(vol_item_indent) "- ./working/geodata:/app/geodata"
        done_vol = 1
      }
    }

    function flush_env() {
      if (!has_asset_env && !done_env) {
        if (env_item_indent == 0) env_item_indent = prop_indent + 2
        if (env_is_list) {
          print indent_str(env_item_indent) "- XRAY_LOCATION_ASSET=/app/bin"
        } else {
          print indent_str(env_item_indent) "XRAY_LOCATION_ASSET: \"/app/bin\""
        }
        done_env = 1
      }
    }

    function flush_3xui_missing() {
      if (prop_indent == 0) prop_indent = svc_indent + 2
      if (in_vol) { flush_vol(); in_vol = 0 }
      if (in_env) { flush_env(); in_env = 0 }
      if (!has_ep && !done_ep) {
        print indent_str(prop_indent) ep_line
        done_ep = 1
      }
      if (!has_vol && !has_geodata_vol && !done_vol) {
        print indent_str(prop_indent) "volumes:"
        print indent_str(prop_indent + 2) "- ./working/geodata:/app/geodata"
        done_vol = 1
      }
      if (!has_env && !has_asset_env && !done_env) {
        print indent_str(prop_indent) "environment:"
        print indent_str(prop_indent + 2) "XRAY_LOCATION_ASSET: \"/app/bin\""
        done_env = 1
      }
    }

    {
      if (in_3xui && !is_ignorable($0)) {
        cur = get_indent($0)
        if (cur <= svc_indent) {
          flush_3xui_missing()
          in_3xui = 0
        } else {
          if (in_vol && cur <= vol_indent) {
            flush_vol()
            in_vol = 0
          }
          if (in_env && cur <= env_indent) {
            flush_env()
            in_env = 0
          }
          if (cur == prop_indent) {
            if ($0 ~ /^[[:space:]]*volumes:[[:space:]]*(#.*)?$/) {
              if (!has_ep && !done_ep) {
                print indent_str(prop_indent) ep_line
                done_ep = 1
              }
              in_vol = 1
              vol_indent = cur
            } else if ($0 ~ /^[[:space:]]*environment:[[:space:]]*(#.*)?$/) {
              in_env = 1
              env_indent = cur
            }
          } else {
            if (in_vol && vol_item_indent == 0) vol_item_indent = cur
            if (in_env && env_item_indent == 0) env_item_indent = cur
          }
        }
      }

      print

      if (!in_3xui && /^[[:space:]]*3xui:[[:space:]]*(#.*)?$/) {
        in_3xui = 1
      }
    }

    END {
      if (in_3xui) {
        flush_3xui_missing()
      }
    }
  ' "$compose_target" "$compose_target" > "$tmp_compose"

  if ! cmp -s "$compose_target" "$tmp_compose"; then
    if docker compose -f "$tmp_compose" --project-directory . config >/dev/null 2>&1; then
      mv "$tmp_compose" "$compose_target"
      echo "[INFO] [MIGRATION PHASE: geodata-persistence] Migrated $compose_target (added geodata mount and entrypoint)."
    else
      rm -f "$tmp_compose"
      echo "[WARN] [MIGRATION PHASE: geodata-persistence] Validation failed for migrated $compose_target; keeping original file."
    fi
  else
    rm -f "$tmp_compose"
  fi
}
migrate_geodata_and_compose
