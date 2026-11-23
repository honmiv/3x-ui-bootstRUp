#!/usr/bin/env python3
"""
Test: Maintenance - Panel Docker Compose Down/Up & Reboot Geodata Resilience
Reproduces the issue:
1. Deploys panel on vps-maint-panel (with hydraponique geodata routing rules)
2. Verifies initial health (containers up, geodata in /app/bin, Xray running)
3. Simulates admin login and manual 'docker compose down' followed by 'docker compose up -d'
4. Verifies whether 3x-ui and Xray start successfully without geodata errors:
   - geosite-hydraponique.dat and geoip-hydraponique.dat are present
   - Xray core is running inside 3xui container (pgrep -f xray)
   - 3xui logs contain no 'stat /app/bin/geosite-hydraponique.dat: no such file or directory'
   - 3x-ui web panel remains accessible
"""

import asyncio
import hashlib
import os
import subprocess
import sys
import time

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

SUB_SECRET = "maint_reboot_secret"
ADMIN_USER = "admin"
ADMIN_PASS = "MaintRebootPassword123!"


def exec_in_vps(cmd: str) -> tuple[int, str]:
    """Execute a bash command inside the test VPS container."""
    res = subprocess.run(
        ["docker", "exec", CONTAINER, "bash", "-c", cmd],
        capture_output=True,
        text=True,
    )
    return res.returncode, (res.stdout + res.stderr).strip()


def check_xray_running_inside_3xui() -> tuple[bool, str]:
    """Check if Xray core process is running inside 3xui container and verify logs."""
    rc, out = exec_in_vps("docker exec 3xui pgrep -f xray")
    if rc != 0 or not out:
        # Check logs to see why xray is not running
        _, logs = exec_in_vps("docker logs --tail 50 3xui")
        return False, f"Xray process NOT running! Logs:\n{logs}"
    return True, f"Xray is running (PID: {out.split()[0]})"


def check_geodata_files_in_3xui() -> tuple[bool, str]:
    """Check if hydraponique geodata files exist inside 3xui /app/bin."""
    rc, out = exec_in_vps(
        "docker exec 3xui ls -l /app/bin/geosite-hydraponique.dat /app/bin/geoip-hydraponique.dat"
    )
    if rc != 0:
        return False, f"Geodata files missing in 3xui:/app/bin! Result:\n{out}"
    return True, "Geodata files exist in 3xui:/app/bin"


async def test_panel_compose_down_up_reboot() -> bool:
    ensure_test_containers_running(CONTAINER)

    # -------------------------------------------------------------------------
    # Step 1: Initial deployment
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
        "xui_version": "3.11.0",
        "sub_secret": SUB_SECRET,
        "freedom_client_name": "client-reboot-test",
        "client_tcp_list": "client-reboot-test",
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
        log("Panel is not serving valid HTML before reboot!", "error")
        return False

    # Verify initial geodata and Xray status
    geo_ok, geo_msg = check_geodata_files_in_3xui()
    if not geo_ok:
        log(f"Initial geodata check failed: {geo_msg}", "error")
        return False
    log(f"Initial geodata check: {geo_msg}", "success")

    xray_ok, xray_msg = check_xray_running_inside_3xui()
    if not xray_ok:
        log(f"Initial Xray status check failed: {xray_msg}", "error")
        return False
    log(f"Initial Xray status: {xray_msg}", "success")

    # -------------------------------------------------------------------------
    # Step 2: Simulate manual 'docker compose down' and 'docker compose up -d'
    # -------------------------------------------------------------------------
    log("=== STEP 2: Simulating manual 'docker compose down && docker compose up -d' ===", "info")
    compose_cmd = (
        "cd /opt/3x-ui-bootstRUp && "
        "docker compose -f working/docker-compose/docker-compose.yml --project-directory . down && "
        "docker compose -f working/docker-compose/docker-compose.yml --project-directory . up -d"
    )
    rc, out = exec_in_vps(compose_cmd)
    if rc != 0:
        log(f"docker compose down/up failed with code {rc}: {out}", "error")
        return False
    log("Docker compose down and up executed successfully on remote.", "info")

    # Give containers a few seconds to initialize
    time.sleep(3)

    # -------------------------------------------------------------------------
    # Step 3: Verify system health after compose down / compose up
    # -------------------------------------------------------------------------
    log("=== STEP 3: Verifying panel and Xray health after compose down/up ===", "info")

    if not check_inner_containers_running(CONTAINER, ["3xui", "caddy", "nginx-decoy"]):
        log("Not all containers are running after compose down/up!", "error")
        return False

    # Check geodata files in 3xui container
    geo_ok_after, geo_msg_after = check_geodata_files_in_3xui()
    if not geo_ok_after:
        log(f"FAIL: {geo_msg_after}", "error")
        return False
    log(f"SUCCESS: {geo_msg_after}", "success")

    # Check Xray process in 3xui container
    xray_ok_after, xray_msg_after = check_xray_running_inside_3xui()
    if not xray_ok_after:
        log(f"FAIL: {xray_msg_after}", "error")
        return False
    log(f"SUCCESS: {xray_msg_after}", "success")

    # Check for geosite/geoip errors in 3xui logs
    _, logs_after = exec_in_vps("docker logs --tail 100 3xui")
    if "stat /app/bin/geosite" in logs_after or "failed to open geosite" in logs_after or "failed to open geoip" in logs_after:
        log(f"FAIL: 3xui logs contain geodata error:\n{logs_after}", "error")
        return False

    # Check panel web interface
    post_html = fetch_panel_html(CONTAINER, f"https://{DOMAIN}/{web_base_path}/")
    if "3X-UI" not in post_html and "login" not in post_html.lower() and "html" not in post_html.lower():
        log("Panel did not respond with valid HTML after compose cycle!", "error")
        return False

    log("==================================================", "success")
    log("🎉 TEST PANEL COMPOSE DOWN/UP REBOOT PASSED! 🎉", "success")
    log("==================================================", "success")
    return True


def main():
    ok = asyncio.run(test_panel_compose_down_up_reboot())
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
