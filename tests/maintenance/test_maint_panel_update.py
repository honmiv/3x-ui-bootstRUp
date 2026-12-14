#!/usr/bin/env python3
"""
Test: Maintenance - Panel 3X-UI Version Update (deploy_mode: update_3xui)
1. Deploys a panel on vps-maint-panel (version: 3.11.0)
2. Tags a local test target image (3.11.1-test) inside test container
3. Executes update_3xui mode to version 3.11.1-test
4. Verifies pre-update backup was downloaded to ./backups_panel/
5. Verifies compose file on remote was updated and 3xui container uses new image
6. Verifies 3x-ui panel remains accessible
7. Cleans up local pre-update backup archive
"""

import asyncio
import hashlib
import os
import subprocess
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from ssh_deployer import run_deployment
from tests.helpers import (
    prepare_test_repo,
    check_inner_containers_running,
    ensure_test_containers_running,
    fetch_panel_html,
    log,
)

CONTAINER = "vps-maint-panel"
PORT = 2261
DOMAIN = "maint-panel.test"

SUB_SECRET = "maint_update_secret"
ADMIN_USER = "admin"
ADMIN_PASS = "MaintUpdatePassword123!"
INITIAL_VERSION = "3.11.0"
TARGET_VERSION = "3.11.1-test"


async def test_panel_update() -> bool:
    ensure_test_containers_running(CONTAINER)

    # -------------------------------------------------------------------------
    # Step 1: Initial deployment with version 3.11.0
    # -------------------------------------------------------------------------
    log("=== STEP 1: Deploying panel on vps-maint-panel ===", "info")
    init_config = {
        "deploy_mode": "freedom_only",
        "vps_host": "127.0.0.1",
        "vps_port": PORT,
        "vps_user": "root",
        "vps_password": "root",
        "vps_auth_type": "password",
        "domain": DOMAIN,
        "xui_username": ADMIN_USER,
        "xui_password": ADMIN_PASS,
        "xui_version": INITIAL_VERSION,
        "sub_secret": SUB_SECRET,
        "freedom_client_name": "client-update-test",
        "client_tcp_list": "client-update-test",
        "bundle_source_dir": prepare_test_repo("panel"),
    }

    ok, res = await run_deployment(init_config, log)
    if not ok:
        log("Initial panel deployment failed!", "error")
        return False

    if not check_inner_containers_running(CONTAINER, ["3xui", "caddy", "nginx-decoy"]):
        return False

    web_base_path = hashlib.md5(f"{SUB_SECRET}-panel".encode("utf-8")).hexdigest()[:16]
    panel_html = fetch_panel_html(CONTAINER, f"https://{DOMAIN}/{web_base_path}/")
    if "3X-UI" not in panel_html and "login" not in panel_html.lower() and "html" not in panel_html.lower():
        log("Panel is not serving valid HTML before update!", "error")
        return False
    log("Panel is up and healthy before update!", "success")

    # -------------------------------------------------------------------------
    # Step 2: Prepare target version image tag & simulate pre-fix legacy setup
    # -------------------------------------------------------------------------
    log(f"Tagging test image ghcr.io/mhsanaei/3x-ui:{TARGET_VERSION} inside container...", "info")
    subprocess.run(
        [
            "docker", "exec", CONTAINER,
            "docker", "tag",
            f"ghcr.io/mhsanaei/3x-ui:{INITIAL_VERSION}",
            f"ghcr.io/mhsanaei/3x-ui:{TARGET_VERSION}"
        ],
        check=True,
    )

    # [MIGRATION PHASE: geodata-persistence] Simulate an old server deployed before
    # geodata volume + entrypoint fix: strip entrypoint/geodata mount from compose,
    # delete host ./working/geodata, recreate 3xui with legacy compose, and leave
    # .dat files only inside container 3xui:/app/bin/ (as in old deployments).
    log("=== STEP 2.5: Simulating legacy pre-fix server state before update_3xui ===", "info")
    legacy_sim_cmd = """
    set -euo pipefail
    cd /opt/3x-ui-bootstRUp
    mkdir -p /tmp/legacy_geo_stage
    cp working/geodata/*.dat /tmp/legacy_geo_stage/
    rm -rf working/geodata
    awk '
      /entrypoint:/ { next }
      /\\/app\\/geodata/ { next }
      { print }
    ' working/docker-compose/docker-compose.yml > working/docker-compose/docker-compose.yml.legacy
    mv working/docker-compose/docker-compose.yml.legacy working/docker-compose/docker-compose.yml
    docker compose -f working/docker-compose/docker-compose.yml --project-directory . up -d 3xui
    docker cp /tmp/legacy_geo_stage/geoip-hydraponique.dat 3xui:/app/bin/geoip-hydraponique.dat
    docker cp /tmp/legacy_geo_stage/geosite-hydraponique.dat 3xui:/app/bin/geosite-hydraponique.dat
    rm -rf /tmp/legacy_geo_stage
    """
    subprocess.run(
        ["docker", "exec", CONTAINER, "bash", "-c", legacy_sim_cmd],
        check=True,
    )
    log("Simulated legacy compose (no entrypoint/geodata mount) with geodata only inside container.", "info")

    # -------------------------------------------------------------------------
    # Step 3: Run update_3xui mode
    # -------------------------------------------------------------------------
    log(f"=== STEP 3: Running update_3xui mode to version {TARGET_VERSION} ===", "info")
    update_config = {
        "deploy_mode": "update_3xui",
        "vps_host": "127.0.0.1",
        "vps_port": PORT,
        "vps_user": "root",
        "vps_password": "root",
        "vps_auth_type": "password",
        "update_vps_host": "127.0.0.1",
        "update_vps_port": PORT,
        "update_vps_user": "root",
        "update_vps_password": "root",
        "update_xui_version": TARGET_VERSION,
        "bundle_source_dir": prepare_test_repo("panel"),
    }

    ok_up, res_up = await run_deployment(update_config, log)
    if not ok_up:
        log("update_3xui deployment returned failure!", "error")
        return False

    backup_name = res_up.get("backup_name")
    if not backup_name:
        log("Result missing 'backup_name' for pre-update backup!", "error")
        return False

    local_backup_path = os.path.join(REPO_ROOT, "backups_panel", backup_name)
    if not os.path.isfile(local_backup_path) or os.path.getsize(local_backup_path) == 0:
        log(f"Pre-update backup archive not found: {local_backup_path}", "error")
        return False
    log(f"Pre-update backup created and verified: {local_backup_path}", "success")

    try:
        # ---------------------------------------------------------------------
        # Step 4: Verify remote compose file and running container image
        # ---------------------------------------------------------------------
        inspect_img = subprocess.run(
            ["docker", "exec", CONTAINER, "docker", "inspect", "3xui", "--format", "{{.Config.Image}}"],
            capture_output=True, text=True, check=True
        ).stdout.strip()

        if TARGET_VERSION not in inspect_img:
            log(f"Running container has unexpected image: {inspect_img} (expected tag {TARGET_VERSION})", "error")
            return False
        log(f"Container 3xui is running with updated image: {inspect_img}", "success")

        # Verify compose file was migrated & host geodata was rescued
        compose_res = subprocess.run(
            ["docker", "exec", CONTAINER, "cat", "/opt/3x-ui-bootstRUp/working/docker-compose/docker-compose.yml"],
            capture_output=True, text=True, check=True
        ).stdout
        if "/app/geodata" not in compose_res or "entrypoint:" not in compose_res:
            log(f"Compose file was NOT migrated during update_3xui:\n{compose_res}", "error")
            return False

        geo_host_check = subprocess.run(
            [
                "docker", "exec", CONTAINER, "bash", "-c",
                "test -s /opt/3x-ui-bootstRUp/working/geodata/geoip-hydraponique.dat && "
                "test -s /opt/3x-ui-bootstRUp/working/geodata/geosite-hydraponique.dat"
            ],
            capture_output=True, text=True
        )
        if geo_host_check.returncode != 0:
            log("Host working/geodata/*.dat files were NOT recovered during update_3xui!", "error")
            return False
        log("Legacy compose migrated and host working/geodata/*.dat rescued!", "success")

        # Verify panel is still healthy and accessible
        updated_panel_html = fetch_panel_html(CONTAINER, f"https://{DOMAIN}/{web_base_path}/")
        if "3X-UI" not in updated_panel_html and "login" not in updated_panel_html.lower() and "html" not in updated_panel_html.lower():
            log("Panel is not serving valid HTML after update!", "error")
            return False
        log("Panel remained fully accessible after update!", "success")

        # ---------------------------------------------------------------------
        # Step 5: Verify migrated server survives docker compose down && up -d
        # ---------------------------------------------------------------------
        log("=== STEP 5: Verifying migrated server survives 'docker compose down && up -d' ===", "info")
        subprocess.run(
            [
                "docker", "exec", CONTAINER, "bash", "-c",
                "cd /opt/3x-ui-bootstRUp && "
                "docker compose -f working/docker-compose/docker-compose.yml --project-directory . down && "
                "docker compose -f working/docker-compose/docker-compose.yml --project-directory . up -d"
            ],
            check=True,
        )
        import time
        time.sleep(3)

        if not check_inner_containers_running(CONTAINER, ["3xui", "caddy", "nginx-decoy"]):
            return False

        xray_check = subprocess.run(
            ["docker", "exec", CONTAINER, "docker", "exec", "3xui", "pgrep", "-f", "xray"],
            capture_output=True, text=True
        )
        if xray_check.returncode != 0 or not xray_check.stdout.strip():
            logs_3xui = subprocess.run(
                ["docker", "exec", CONTAINER, "docker", "logs", "--tail", "50", "3xui"],
                capture_output=True, text=True
            ).stdout
            log(f"Xray process NOT running after compose down/up! Logs:\n{logs_3xui}", "error")
            return False

        post_down_up_html = fetch_panel_html(CONTAINER, f"https://{DOMAIN}/{web_base_path}/")
        if "3X-UI" not in post_down_up_html and "login" not in post_down_up_html.lower() and "html" not in post_down_up_html.lower():
            log("Panel did not respond with valid HTML after compose down/up!", "error")
            return False
        log("Migrated server survived compose down/up with Xray running!", "success")

        log("==================================================", "success")
        log("🎉 TEST PANEL UPDATE 3X-UI PASSED! 🎉", "success")
        log("==================================================", "success")
        return True

    finally:
        if os.path.exists(local_backup_path):
            try:
                os.remove(local_backup_path)
                log(f"Cleaned up pre-update backup file {local_backup_path}", "info")
            except OSError:
                pass


def main():
    ok = asyncio.run(test_panel_update())
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

