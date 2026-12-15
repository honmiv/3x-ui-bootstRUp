#!/usr/bin/env python3
"""Unit tests for core/app_logger.py persistent rotating logger."""

import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.app_logger import AppLogger


class TestAppLogger(unittest.TestCase):
    def test_log_writes_formatted_line_and_queries_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_path = os.path.join(tmp, "logs", "app.log")
            logger = AppLogger(log_path)
            logger.log("ssh", "debug1: Connecting to 1.2.3.4", level="DEBUG")
            logger.log("server", "Started on port 8000", level="INFO")
            logger.log("deploy", "Connection timeout on freedom node", level="ERROR")
            logger.log("script", "Git repository reset to master", level="INFO")

            self.assertTrue(os.path.isfile(log_path))
            with open(log_path, "r", encoding="utf-8") as f:
                content = f.read()
            self.assertIn(" | DEBUG | ssh | debug1: Connecting to 1.2.3.4", content)

            self.assertEqual(len(logger.query()), 4)
            self.assertEqual(len(logger.query(source="ssh")), 1)
            self.assertEqual(len(logger.query(level="ERROR")), 1)
            self.assertEqual(logger.query(q="TIMEOUT")[0]["source"], "deploy")
            self.assertEqual(len(logger.query(limit=2)), 2)
            self.assertEqual(logger.query(limit=2)[0]["source"], "deploy")

    def test_reload_parses_formatted_and_raw_script_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_path = os.path.join(tmp, "logs", "app.log")
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            with open(log_path, "w", encoding="utf-8") as f:
                f.write("2026-12-15 01:00:00 | INFO | ssh | [root@1.1.1.1:22] ok\n")
                f.write("raw bash output line without prefix\n")

            logger = AppLogger(log_path)
            entries = logger.query()
            self.assertEqual(len(entries), 2)
            self.assertEqual(entries[0]["ts"], "2026-12-15 01:00:00")
            self.assertEqual(entries[0]["source"], "ssh")
            self.assertEqual(entries[0]["level"], "INFO")
            self.assertEqual(entries[1]["source"], "script")
            self.assertEqual(entries[1]["level"], "INFO")
            self.assertEqual(entries[1]["message"], "raw bash output line without prefix")

    def test_rotation_and_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_path = os.path.join(tmp, "logs", "app.log")
            logger = AppLogger(log_path, max_entries=100, max_bytes=256, backup_count=1)
            for idx in range(20):
                logger.log("server", f"Log entry number {idx:02d} with extra padding text", level="INFO")

            backup_path = f"{log_path}.1"
            self.assertTrue(os.path.isfile(backup_path))
            self.assertLessEqual(os.path.getsize(log_path), 512)

            reloaded = AppLogger(log_path, max_entries=100, max_bytes=256, backup_count=1)
            self.assertGreater(len(reloaded.query()), 0)

            logger.clear()
            self.assertEqual(logger.query(), [])
            self.assertFalse(os.path.exists(backup_path))
            self.assertEqual(os.path.getsize(log_path), 0)

    def test_multiline_message_splits_or_normalizes_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_path = os.path.join(tmp, "logs", "app.log")
            logger = AppLogger(log_path)
            logger.log("server", "line1\r\nline2\n\nline3", level="error")

            entries = logger.query()
            self.assertEqual([e["message"] for e in entries], ["line1", "line2", "line3"])
            self.assertTrue(all(e["level"] == "ERROR" for e in entries))

            reloaded = AppLogger(log_path)
            self.assertEqual([e["message"] for e in reloaded.query()], ["line1", "line2", "line3"])


if __name__ == "__main__":
    unittest.main()
