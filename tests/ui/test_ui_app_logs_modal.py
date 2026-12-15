#!/usr/bin/env python3
"""
UI E2E Test: App Logs Button & #appLogsModal
Verifies:
1. #btnAppLogs renders between #appVersionLabel and #btnUpdateSources on the same header row.
2. Opening #appLogsModal fetches /api/logs and renders seeded entries.
3. Scrolling up preserves scroll position across 2s auto-refresh ticks (both unchanged and with new logs).
4. Filter tabs (SSH -v, Ошибки, Все) and search filter results accurately.
5. Clear logs opens #customConfirmModal and clears entries; Escape closes #appLogsModal.
"""

import asyncio
import os
import shutil
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from playwright.async_api import async_playwright
import main as backend_main
from tests.helpers import log
from tests.ui.ui_helpers import start_sandboxed_control_panel


async def run_test() -> bool:
    log("==================================================", "info")
    log("🚀 UI TEST: APP LOGS MODAL & SCROLL PRESERVATION", "info")
    log("==================================================", "info")

    server, server_url, _, _, sandbox_dir = start_sandboxed_control_panel("app_logs_modal")
    backend_main.app_logger.clear()
    for i in range(60):
        backend_main.app_log("server", f"Server boot trace line {i:02d} padding content", "INFO")
    backend_main.app_log("ssh", "debug1: Connecting to 9.9.9.9 port 22", "DEBUG")
    backend_main.app_log("deploy", "STAGE 1 FAILED timeout", "ERROR")
    backend_main.app_log("script", "Updated scripts via git", "INFO")

    native_dialog_fired = False

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={"width": 1400, "height": 900})
        page = await context.new_page()

        def handle_dialog(dialog):
            nonlocal native_dialog_fired
            native_dialog_fired = True
            asyncio.create_task(dialog.dismiss())

        page.on("dialog", handle_dialog)

        try:
            await page.goto(server_url, wait_until="networkidle")
            await page.locator("#appVersionLabel").wait_for(state="visible", timeout=5000)

            geom = await page.evaluate("""() => {
                const ver = document.getElementById('appVersionLabel').getBoundingClientRect();
                const btn = document.getElementById('btnAppLogs').getBoundingClientRect();
                const upd = document.getElementById('btnUpdateSources').getBoundingClientRect();
                return {
                    verLeftOfBtn: ver.right <= btn.left + 1,
                    btnLeftOfUpd: btn.right <= upd.left + 1,
                    sameRow: Math.abs((btn.top + btn.height / 2) - (upd.top + upd.height / 2)) < 4
                };
            }""")
            assert geom["verLeftOfBtn"] and geom["btnLeftOfUpd"] and geom["sameRow"], f"Header alignment mismatch: {geom}"

            # Open modal
            await page.click("#btnAppLogs")
            await page.wait_for_selector("#appLogsModal.active", state="attached", timeout=3000)
            await page.wait_for_selector("#appLogsContainer .app-log-row", timeout=3000)

            # Scroll up manually, select text, and verify auto-refresh preserves both selection & scrollTop
            scrolled = await page.evaluate("""() => {
                const el = document.getElementById('appLogsContainer');
                el.scrollTop = 120;
                const firstMsg = el.querySelector('.app-log-msg');
                const range = document.createRange();
                range.selectNodeContents(firstMsg);
                const sel = window.getSelection();
                sel.removeAllRanges();
                sel.addRange(range);
                return {
                    scrollHeight: el.scrollHeight,
                    clientHeight: el.clientHeight,
                    scrollTop: el.scrollTop,
                    selected: sel.toString()
                };
            }""")
            assert scrolled["scrollHeight"] > scrolled["clientHeight"] + 160, f"Container not scrollable: {scrolled}"
            assert scrolled["scrollTop"] == 120, f"Failed to scroll to 120: {scrolled}"
            assert "Server boot trace line 00" in scrolled["selected"]

            await page.wait_for_timeout(2300)
            after_unchanged = await page.evaluate("""() => ({
                scrollTop: document.getElementById('appLogsContainer').scrollTop,
                selected: window.getSelection().toString()
            })""")
            assert after_unchanged["scrollTop"] == 120, f"Auto-refresh reset scrollTop on unchanged poll: {after_unchanged}"
            assert "Server boot trace line 00" in after_unchanged["selected"], f"Auto-refresh wiped text selection: {after_unchanged}"

            backend_main.app_log("server", "New background event while user scrolled up", "INFO")
            await page.wait_for_timeout(2300)
            after_new_entry = await page.evaluate("document.getElementById('appLogsContainer').scrollTop")
            assert after_new_entry == 120, f"Auto-refresh reset scrollTop on new log arrival: expected 120, got {after_new_entry}"

            # Filter tabs: SSH (-v) and Errors
            await page.click('#appLogsModal [data-log-filter="ssh"]')
            await page.wait_for_timeout(300)
            ssh_text = await page.locator("#appLogsContainer").inner_text()
            assert "debug1: Connecting to 9.9.9.9" in ssh_text
            assert "Updated scripts via git" not in ssh_text

            await page.click('#appLogsModal [data-log-filter="errors"]')
            await page.wait_for_timeout(300)
            err_text = await page.locator("#appLogsContainer").inner_text()
            assert "STAGE 1 FAILED timeout" in err_text
            assert "debug1: Connecting to 9.9.9.9" not in err_text

            # Search
            await page.click('#appLogsModal [data-log-filter="all"]')
            await page.fill("#appLogsSearch", "Updated scripts")
            await page.wait_for_timeout(450)
            search_text = await page.locator("#appLogsContainer").inner_text()
            assert "Updated scripts via git" in search_text
            assert "STAGE 1 FAILED timeout" not in search_text

            # Clear via confirm modal
            await page.click("#btnClearAppLogs")
            await page.wait_for_selector("#customConfirmModal.active", state="attached", timeout=3000)
            await page.click("#customModalConfirmBtn")
            await page.wait_for_selector("#customConfirmModal.active", state="detached", timeout=3000)
            await page.wait_for_selector("#appLogsContainer .app-logs-empty", timeout=3000)

            # Escape closes modal
            await page.keyboard.press("Escape")
            await page.wait_for_selector("#appLogsModal.active", state="detached", timeout=3000)
            assert not native_dialog_fired
            log("✅ [App Logs Modal E2E Verified]", "success")
            return True
        finally:
            await context.close()
            await browser.close()
            server.shutdown()
            shutil.rmtree(sandbox_dir, ignore_errors=True)


def main():
    ok = asyncio.run(run_test())
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
