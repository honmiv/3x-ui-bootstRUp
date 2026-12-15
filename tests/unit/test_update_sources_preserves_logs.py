#!/usr/bin/env python3
"""Unit tests verifying update_sources and launcher scripts preserve and append logs/app.log."""

import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


class TestUpdateSourcesPreservesLogs(unittest.TestCase):
    def test_preserve_lists_include_logs(self):
        with open(os.path.join(REPO_ROOT, "update_sources.sh"), encoding="utf-8") as f:
            update_sh = f.read()
        self.assertIn('"$name" == "logs"', update_sh)

        with open(os.path.join(REPO_ROOT, "update_sources.ps1"), encoding="utf-8") as f:
            update_ps1 = f.read()
        self.assertIn("'logs'", update_ps1)

    def test_update_sources_ps1_git_mode_avoids_stderr_stop_trap(self):
        with open(os.path.join(REPO_ROOT, "update_sources.ps1"), encoding="utf-8") as f:
            update_ps1 = f.read()

        self.assertNotIn("git fetch origin $Branch 2>&1 |", update_ps1)
        self.assertNotIn('git reset --hard "origin/$Branch" 2>&1 |', update_ps1)
        self.assertIn("$ErrorActionPreference = 'Continue'", update_ps1)
        self.assertIn("$LASTEXITCODE", update_ps1)

    @unittest.skipUnless(
        os.name == "posix" and all(shutil.which(c) for c in ("bash", "curl", "tar")),
        "Requires POSIX bash, curl, and tar",
    )
    def test_update_sources_sh_preserves_and_appends_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_root = os.path.join(tmp, "src", "3x-ui-bootstRUp-master")
            target_dir = os.path.join(tmp, "target")
            py_bin_dir = os.path.join(target_dir, ".python_env", "bin")
            logs_dir = os.path.join(target_dir, "logs")
            os.makedirs(src_root)
            os.makedirs(py_bin_dir)
            os.makedirs(logs_dir)

            mock_py = os.path.join(py_bin_dir, "python3")
            with open(mock_py, "w", encoding="utf-8") as f:
                f.write('#!/usr/bin/env bash\necho "PORTABLE_PY:$*"\n')
            os.chmod(mock_py, 0o755)

            app_log_path = os.path.join(logs_dir, "app.log")
            with open(app_log_path, "w", encoding="utf-8") as f:
                f.write("2026-12-15 00:00:00 | INFO | server | previous entry\n")

            for fname in ("update_sources.sh", "start_3x_ui_deployment_manager.sh"):
                shutil.copy2(os.path.join(REPO_ROOT, fname), os.path.join(target_dir, fname))
                shutil.copy2(os.path.join(REPO_ROOT, fname), os.path.join(src_root, fname))

            with open(os.path.join(src_root, "main.py"), "w", encoding="utf-8") as f:
                f.write('print("updated")\n')

            archive_path = os.path.join(tmp, "archive.tar.gz")
            with tarfile.open(archive_path, "w:gz") as tf:
                tf.add(src_root, arcname="3x-ui-bootstRUp-master")

            env = os.environ.copy()
            env["TARGET_DIR"] = target_dir
            env["ARCHIVE_URL"] = f"file://{archive_path}"

            proc = subprocess.run(
                ["bash", os.path.join(target_dir, "update_sources.sh")],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("[KEEP] logs", proc.stdout)
            self.assertIn("[KEEP] .python_env", proc.stdout)
            self.assertIn("PORTABLE_PY:main.py", proc.stdout)
            self.assertTrue(os.path.isfile(app_log_path))

            with open(app_log_path, "r", encoding="utf-8") as f:
                log_text = f.read()
            self.assertIn("previous entry", log_text)
            self.assertIn(" | INFO | script | ", log_text)
            self.assertIn("Project files updated successfully", log_text)


if __name__ == "__main__":
    unittest.main()
