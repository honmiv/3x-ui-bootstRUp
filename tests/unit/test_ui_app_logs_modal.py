#!/usr/bin/env python3
"""UI structure and safety checks for the Logs header button and modal."""

import os
import re
import sys
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


class TestUiAppLogsModal(unittest.TestCase):
    def test_header_button_between_version_and_update_sources(self):
        index_path = os.path.join(REPO_ROOT, "panel", "static", "index.html")
        with open(index_path, "r", encoding="utf-8") as f:
            html = f.read()

        self.assertIn('id="appVersionLabel"', html)
        self.assertIn('id="btnAppLogs"', html)
        self.assertIn('id="btnUpdateSources"', html)

        pos_ver = html.index('id="appVersionLabel"')
        pos_logs = html.index('id="btnAppLogs"')
        pos_upd = html.index('id="btnUpdateSources"')
        self.assertLess(pos_ver, pos_logs)
        self.assertLess(pos_logs, pos_upd)

    def test_modal_controls_and_script_present(self):
        index_path = os.path.join(REPO_ROOT, "panel", "static", "index.html")
        with open(index_path, "r", encoding="utf-8") as f:
            html = f.read()

        for required in (
            'id="appLogsModal"',
            'data-log-filter="all"',
            'data-log-filter="ssh"',
            'data-log-filter="server"',
            'data-log-filter="deploy"',
            'data-log-filter="script"',
            'data-log-filter="errors"',
            'id="appLogsSearch"',
            'id="appLogsAutoRefresh"',
            'id="btnRefreshAppLogs"',
            'id="btnCopyAppLogs"',
            'id="btnClearAppLogs"',
            'id="appLogsContainer"',
            'id="btnCloseAppLogs"',
            'id="btnDismissAppLogsModal"',
            'modules/app_logs.js',
        ):
            self.assertIn(required, html, msg=f"Missing {required} in index.html")

    def test_app_logs_js_uses_safe_dom_rendering(self):
        js_path = os.path.join(REPO_ROOT, "panel", "static", "modules", "app_logs.js")
        self.assertTrue(os.path.isfile(js_path), "panel/static/modules/app_logs.js must exist")
        with open(js_path, "r", encoding="utf-8") as f:
            js_src = f.read()

        self.assertIn("/api/logs", js_src)
        self.assertIn("/api/logs/clear", js_src)
        self.assertIn("textContent", js_src)
        self.assertNotRegex(js_src, re.compile(r"innerHTML\s*=.*\$\{"))


if __name__ == "__main__":
    unittest.main()
