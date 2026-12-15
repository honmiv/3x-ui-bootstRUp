#!/usr/bin/env python3
"""Unit tests for GET/POST /api/logs, HTTP/deploy logging, and logs/ exclusions."""

import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
import urllib.error
import urllib.request

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import main as backend_main
import ssh_deployer
from tests.ui.ui_helpers import start_sandboxed_control_panel


class TestRoutingLogsApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server, cls.server_url, _, _, cls.sandbox_dir = start_sandboxed_control_panel("smoke_logs_api")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_logs_dir_excluded_from_code_files_and_vps_bundle(self):
        self.assertFalse(backend_main._is_code_file("logs/app.log"))
        self.assertFalse(backend_main._is_code_file("logs/app.log.1"))

        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "logs"), exist_ok=True)
            with open(os.path.join(tmp, "logs", "app.log"), "w", encoding="utf-8") as f:
                f.write("secret log line\n")
            with open(os.path.join(tmp, "constants.py"), "w", encoding="utf-8") as f:
                f.write("REMOTE_DIR = '/opt/test'\n")

            bundle = ssh_deployer.get_bundle_bytes(source_dir=tmp)
            with tarfile.open(fileobj=io.BytesIO(bundle), mode="r:gz") as tf:
                names = tf.getnames()
            self.assertIn("constants.py", names)
            self.assertFalse(any(n == "logs" or n.startswith("logs/") for n in names), msg=f"Unexpected logs in bundle: {names}")

    def test_get_and_clear_logs_endpoints(self):
        backend_main.app_logger.clear()
        backend_main.app_log("ssh", "debug1: Connecting to 1.2.3.4", "DEBUG")
        backend_main.app_log("server", "HTTP POST /api/config -> 200 (3ms)", "INFO")
        backend_main.app_log("deploy", "STAGE 1 COMPLETE", "INFO")
        backend_main.app_log("deploy", "SSH connection failed during deploy", "ERROR")
        backend_main.app_log("script", "Updated from master", "INFO")

        with urllib.request.urlopen(f"{self.server_url}/api/logs", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["logs"]), 5)
        self.assertTrue(data["log_file"].endswith("app.log"))

        with urllib.request.urlopen(f"{self.server_url}/api/logs?source=deploy", timeout=5) as resp:
            deploy_data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(len(deploy_data["logs"]), 2)

        with urllib.request.urlopen(f"{self.server_url}/api/logs?level=ERROR", timeout=5) as resp:
            err_data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(len(err_data["logs"]), 1)
        self.assertEqual(err_data["logs"][0]["source"], "deploy")

        with urllib.request.urlopen(f"{self.server_url}/api/logs?q=1.2.3.4", timeout=5) as resp:
            search_data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(len(search_data["logs"]), 1)
        self.assertEqual(search_data["logs"][0]["source"], "ssh")

        req = urllib.request.Request(
            f"{self.server_url}/api/logs/clear",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            clear_data = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(clear_data["ok"])

        with urllib.request.urlopen(f"{self.server_url}/api/logs", timeout=5) as resp:
            after_clear = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(after_clear["logs"], [])

    def test_polling_api_logs_does_not_flood_logs_while_deploy_rejection_logs(self):
        backend_main.app_logger.clear()

        for _ in range(3):
            with urllib.request.urlopen(f"{self.server_url}/api/logs", timeout=5) as resp:
                self.assertEqual(resp.status, 200)

        with urllib.request.urlopen(f"{self.server_url}/api/logs", timeout=5) as resp:
            poll_data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(poll_data["logs"], [])

        req = urllib.request.Request(
            f"{self.server_url}/api/deploy",
            data=json.dumps({"deploy_mode": "single"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 400)

        with urllib.request.urlopen(f"{self.server_url}/api/logs", timeout=5) as resp:
            after_err = json.loads(resp.read().decode("utf-8"))
        sources = {item["source"] for item in after_err["logs"]}
        self.assertTrue("deploy" in sources or "server" in sources, msg=f"Expected deploy/server log, got: {after_err}")

    def test_xui_log_file_env_override_isolates_main_log_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            custom_log = os.path.join(tmp, "isolated", "app.log")
            env = {**os.environ, "XUI_LOG_FILE": custom_log}
            out = subprocess.check_output(
                [sys.executable, "-c", "import main; print(main.LOG_FILE)"],
                cwd=REPO_ROOT,
                env=env,
                text=True,
            ).strip()
            self.assertEqual(os.path.abspath(out), os.path.abspath(custom_log))


if __name__ == "__main__":
    unittest.main()
