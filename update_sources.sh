#!/usr/bin/env bash
set -euo pipefail

readonly REPO="${REPO:-honmiv/3x-ui-bootstRUp}"
readonly BRANCH="${BRANCH:-master}"
readonly ARCHIVE_URL="${ARCHIVE_URL:-https://github.com/${REPO}/archive/refs/heads/${BRANCH}.tar.gz}"

# Resolve target directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd || echo ".")"
readonly TARGET_DIR="${TARGET_DIR:-${INSTALL_DIR:-$SCRIPT_DIR}}"

die() {
    echo "[ERROR] $*" >&2
    exit 1
}

require_cmd() {
    command -v "$1" >/dev/null 2>&1 || die "Required command not found: $1"
}

log_script() {
    local level="$1"
    local line="$2"
    mkdir -p "$TARGET_DIR/logs" 2>/dev/null || true
    printf '%s | %s | script | %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$level" "$line" >> "$TARGET_DIR/logs/app.log" 2>/dev/null || true
}

perform_update() {
    mkdir -p "$TARGET_DIR"
    cd "$TARGET_DIR"
    TARGET_DIR_ABS="$PWD"

    if [[ -d "$TARGET_DIR_ABS/.git" ]] && command -v git >/dev/null 2>&1; then
        echo "[..] Detected Git repository. Updating via git fetch & reset..."
        git fetch origin "${BRANCH}"
        git reset --hard "origin/${BRANCH}"
        echo "[OK] Git repository reset to origin/${BRANCH}."
    else
        require_cmd curl
        require_cmd tar
        require_cmd mktemp

        tmp_dir="$(mktemp -d)"
        trap 'rm -rf "$tmp_dir"' EXIT

        echo "[..] Downloading latest sources from ${ARCHIVE_URL}..."
        curl -fsSL "$ARCHIVE_URL" | tar -xz -C "$tmp_dir"

        src_dir="$(find "$tmp_dir" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
        [[ -n "$src_dir" && -d "$src_dir" ]] || die "Downloaded archive is empty or invalid."

        echo "[..] Cleaning working directory at ${TARGET_DIR_ABS}..."
        echo "[..] Preserving 'backups_panel'/'backups_sub_server' folders, 'setup_backup.yml' file, 'servers.json', '.python_env', 'logs', and '.git' repository."

        shopt -s dotglob nullglob
        for item in *; do
            name="$(basename "$item")"
            if [[ "$name" == "." || "$name" == ".." ]]; then
                continue
            fi
            if [[ "$name" == "backups_panel" || "$name" == "backups_sub_server" || "$name" == "backup" || "$name" == "setup_backup.yml" || "$name" == "setup_backup.yaml" || "$name" == "servers.json" || "$name" == ".git" || "$name" == ".python_env" || "$name" == "panel" || "$name" == "logs" ]]; then
                echo "[KEEP] $name"
                continue
            fi
            rm -rf "$item"
        done
        shopt -u dotglob nullglob

        echo "[..] Extracting updated files..."
        cp -a "$src_dir"/. "$TARGET_DIR_ABS"/
    fi

    echo "[..] Setting script execution permissions..."
    for script in panel/setup.sh panel_update.sh panel_recover.sh start_3x_ui_deployment_manager.sh update_sources.sh panel_backup.sh; do
        [[ -f "$script" ]] && chmod +x "$script"
    done

    echo "[OK] Project files updated successfully."

    # Kill any leftover main.py process if running to free port 8000
    if command -v pkill >/dev/null 2>&1; then
        pkill -f "python.*main\.py" >/dev/null 2>&1 || true
    fi
}

main() {
    mkdir -p "$TARGET_DIR/logs" 2>/dev/null || true

    perform_update "$@" 2>&1 | while IFS= read -r line || [[ -n "$line" ]]; do
        printf '%s\n' "$line"
        local_lvl="INFO"
        case "$line" in
            *"[ERROR]"*|*"fatal:"*|*"error:"*) local_lvl="ERROR" ;;
        esac
        log_script "$local_lvl" "$line"
    done

    cd "$TARGET_DIR"
    if [[ -f "./start_3x_ui_deployment_manager.sh" ]]; then
        echo "[..] Starting local Web UI application..."
        log_script "INFO" "[..] Starting local Web UI application..."
        exec ./start_3x_ui_deployment_manager.sh
    fi
}

main "$@"

