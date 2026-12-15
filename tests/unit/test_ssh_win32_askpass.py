#!/usr/bin/env python3
"""Unit tests for Windows SSH_ASKPASS ASCII/Unicode/path handling in core/ssh_client.py."""

import asyncio
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import core.ssh_client as ssh_client
from core.ssh_client import SSHDeployer


class TestSshWin32Askpass(unittest.TestCase):
    def test_win32_askpass_bat_uses_pure_ascii_and_env_python_with_cyrillic_spaces(self):
        cyrillic_py = r"C:\Users\Иван Петров\Рабочий стол\3x-ui-bootstRUp\.python_env\python.exe"

        async def run_case():
            with patch.object(ssh_client.sys, "platform", "win32"), \
                 patch.object(ssh_client.sys, "executable", cyrillic_py), \
                 patch.object(ssh_client.shutil, "which", return_value=r"C:\Windows\System32\OpenSSH\ssh.exe"):
                async with SSHDeployer("1.2.3.4", 22, "root", password="p@ss&word!") as deployer:
                    self.assertIsNotNone(deployer._askpass_file)
                    self.assertTrue(deployer._askpass_file.endswith(".bat"))
                    with open(deployer._askpass_file, "rb") as f:
                        raw = f.read()
                    # Must be pure 7-bit ASCII so cp866/cp1251/utf-8 match identically
                    text = raw.decode("ascii")
                    self.assertIn("%SSH_ASKPASS_PY%", text)
                    self.assertNotIn("Иван", text)

                    ssh_cmd, ssh_env = deployer._build_ssh_cmd_and_env("echo ok")
                    self.assertEqual(ssh_env["SSH_ASKPASS"], deployer._askpass_file)
                    self.assertEqual(ssh_env["SSH_ASKPASS_PY"], cyrillic_py)
                    self.assertEqual(ssh_env["SSH_DEPLOY_PASSWORD"], "p@ss&word!")
                    self.assertEqual(ssh_env["SSH_ASKPASS_REQUIRE"], "force")
                    self.assertIn("UserKnownHostsFile=NUL", ssh_cmd)

                    scp_cmd, scp_env = deployer._build_scp_cmd_and_env("/tmp/a", "/tmp/b")
                    self.assertEqual(scp_env["SSH_ASKPASS"], deployer._askpass_file)
                    self.assertEqual(scp_env["SSH_ASKPASS_PY"], cyrillic_py)
                    self.assertIn("UserKnownHostsFile=NUL", scp_cmd)

                    created_path = deployer._askpass_file
                self.assertFalse(os.path.exists(created_path))

        asyncio.run(run_case())

    def test_win32_short_path_is_applied_to_askpass_and_key_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_short_bat = os.path.join(tmp, "SHORT~1.BAT")
            fake_short_key = os.path.join(tmp, "SHORT~1.KEY")

            async def run_case():
                with patch.object(ssh_client.sys, "platform", "win32"), \
                     patch.object(ssh_client.tempfile, "gettempdir", return_value=tmp), \
                     patch.object(ssh_client, "_win32_short_path", return_value=fake_short_bat):
                    async with SSHDeployer("1.2.3.4", 22, "root", password="secret") as deployer:
                        self.assertEqual(deployer._askpass_file, fake_short_bat)

                with patch.object(ssh_client.sys, "platform", "win32"), \
                     patch.object(ssh_client.tempfile, "gettempdir", return_value=tmp), \
                     patch.object(ssh_client, "_win32_short_path", return_value=fake_short_key):
                    async with SSHDeployer("1.2.3.4", 22, "root", key_data="PRIVATE KEY") as deployer:
                        self.assertEqual(deployer._key_file, fake_short_key)

            asyncio.run(run_case())

    def test_win32_askpass_falls_back_to_system_temp_when_short_path_still_has_spaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            spaced_dir = os.path.join(tmp, "Имя Фамилия")
            sys_root = os.path.join(tmp, "Windows")
            sys_temp = os.path.join(sys_root, "Temp")
            os.makedirs(spaced_dir)
            os.makedirs(sys_temp)

            async def run_case():
                with patch.object(ssh_client.sys, "platform", "win32"), \
                     patch.object(ssh_client, "_win32_short_path", side_effect=lambda p: p), \
                     patch.object(ssh_client.tempfile, "gettempdir", return_value=spaced_dir), \
                     patch.dict(ssh_client.os.environ, {"SystemRoot": sys_root}):
                    async with SSHDeployer("1.2.3.4", 22, "root", password="secret") as deployer:
                        self.assertIsNotNone(deployer._askpass_file)
                        self.assertTrue(deployer._askpass_file.startswith(sys_temp + os.sep))
                        self.assertTrue(os.path.exists(deployer._askpass_file))

            asyncio.run(run_case())

    def test_known_hosts_null_target_for_win32_vs_posix_and_git_bash(self):
        deployer = SSHDeployer("1.2.3.4", 22, "root", password="secret")

        with patch.object(ssh_client.sys, "platform", "linux"):
            cmd, _ = deployer._build_ssh_cmd_and_env("echo ok")
            self.assertIn("UserKnownHostsFile=/dev/null", cmd)

        with patch.object(ssh_client.sys, "platform", "win32"), \
             patch.object(ssh_client.shutil, "which", return_value=r"C:\Windows\System32\OpenSSH\ssh.exe"):
            cmd, _ = deployer._build_ssh_cmd_and_env("echo ok")
            self.assertIn("UserKnownHostsFile=NUL", cmd)

        with patch.object(ssh_client.sys, "platform", "win32"), \
             patch.object(ssh_client.shutil, "which", return_value=r"C:\Program Files\Git\usr\bin\ssh.exe"):
            cmd, _ = deployer._build_ssh_cmd_and_env("echo ok")
            self.assertIn("UserKnownHostsFile=/dev/null", cmd)


if __name__ == "__main__":
    unittest.main()
