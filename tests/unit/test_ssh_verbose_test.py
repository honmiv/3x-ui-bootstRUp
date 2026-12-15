#!/usr/bin/env python3
"""Unit tests for verbose (-v) SSH connection testing and logging."""

import asyncio
import json
import os
import sys
import unittest
import urllib.request
from unittest.mock import patch

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import main as backend_main
from core.ssh_client import SSHDeployer
from tests.ui.ui_helpers import start_sandboxed_control_panel


class TestSshVerboseTest(unittest.TestCase):
    def test_build_ssh_cmd_verbose_toggles_flag_and_loglevel(self):
        deployer = SSHDeployer("1.2.3.4", 2222, "root", password="secret-password")

        quiet_cmd, _ = deployer._build_ssh_cmd_and_env("echo 'SSH_OK'", verbose=False)
        self.assertIn("LogLevel=ERROR", quiet_cmd)
        self.assertNotIn("-v", quiet_cmd)

        verbose_cmd, _ = deployer._build_ssh_cmd_and_env("echo 'SSH_OK'", verbose=True)
        self.assertIn("-v", verbose_cmd)
        self.assertNotIn("LogLevel=ERROR", verbose_cmd)

    def test_test_connection_verbose_forwards_debug_lines_and_returns_concise_error(self):
        deployer = SSHDeployer("1.2.3.4", 22, "root", password="secret-password")
        captured = []

        async def fake_exec(remote_cmd, log_callback=None, stdin_data=None, verbose=False):
            self.assertTrue(verbose)
            lines = [
                "OpenSSH_9.6p1, OpenSSL 3.0.13",
                "debug1: Connecting to 1.2.3.4 [1.2.3.4] port 22.",
                "debug1: Connection established.",
                "debug1: Next authentication method: publickey",
                "Permission denied (publickey,password).",
            ]
            for line in lines:
                if log_callback:
                    log_callback(line)
            return 255, "\n".join(lines)

        with patch.object(deployer, "exec_command", side_effect=fake_exec):
            ok, msg = asyncio.run(deployer.test_connection(verbose=True, log_callback=captured.append))

        self.assertFalse(ok)
        self.assertEqual(len(captured), 5)
        self.assertIn("debug1: Connecting to 1.2.3.4 [1.2.3.4] port 22.", captured)
        self.assertIn("Permission denied", msg)
        self.assertNotIn("debug1:", msg)

    def test_post_ssh_test_logs_ssh_verbose_entries(self):
        server, server_url, _, _, _ = start_sandboxed_control_panel("ssh_verbose_test")
        try:
            backend_main.app_logger.clear()

            async def fake_exec(self_deployer, remote_cmd, log_callback=None, stdin_data=None, verbose=False):
                self.assertTrue(verbose)
                for line in (
                    "debug1: Connecting to 5.6.7.8 [5.6.7.8] port 22.",
                    "debug1: Authentication succeeded (password).",
                    "SSH_OK",
                ):
                    if log_callback:
                        log_callback(line)
                return 0, "debug1: Connecting to 5.6.7.8 [5.6.7.8] port 22.\ndebug1: Authentication succeeded (password).\nSSH_OK"

            with patch.object(SSHDeployer, "exec_command", new=fake_exec):
                req = urllib.request.Request(
                    f"{server_url}/api/ssh/test",
                    data=json.dumps({
                        "vps_host": "5.6.7.8",
                        "vps_port": 22,
                        "vps_user": "root",
                        "vps_password": "SuperSecretPassword123!",
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    res = json.loads(resp.read().decode("utf-8"))

            self.assertTrue(res["ok"])
            with urllib.request.urlopen(f"{server_url}/api/logs?source=ssh", timeout=5) as resp:
                logs_payload = json.loads(resp.read().decode("utf-8"))

            messages = [entry["message"] for entry in logs_payload["logs"]]
            joined = "\n".join(messages)
            self.assertIn("debug1: Connecting to 5.6.7.8", joined)
            self.assertIn("Authentication succeeded", joined)
            self.assertNotIn("SuperSecretPassword123!", joined)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
