#!/usr/bin/env python3
"""Unit tests for update_check cache TTL and no-cache headers."""

import io
import os
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import main


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _build_tar_gz(files) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for rel, content in files.items():
            info = tarfile.TarInfo(name=f"3x-ui-bootstRUp-master/{rel}")
            info.size = len(content)
            info.type = tarfile.REGTYPE
            tf.addfile(info, io.BytesIO(content))
    return buf.getvalue()


class TestUpdateCheckCacheTtl(unittest.TestCase):
    def setUp(self):
        with main.CACHE_LOCK:
            main.UPDATE_CACHE["data"] = None
            main.UPDATE_CACHE["ts"] = 0.0
            main.UPDATE_CACHE["err"] = None
            main.UPDATE_CACHE["err_ts"] = 0.0

    def test_update_available_cache_expires_quickly_while_up_to_date_uses_full_ttl(self):
        stale_remote = _build_tar_gz({"main.py": b"print('old')\n"})
        fresh_remote = _build_tar_gz({"main.py": b"print('new')\n"})
        seen_headers = []
        responses = [_FakeResponse(stale_remote), _FakeResponse(fresh_remote)]
        now_box = [1000.0]

        def fake_urlopen(req, timeout=8):
            seen_headers.append(dict(req.header_items()))
            return responses.pop(0)

        with tempfile.TemporaryDirectory() as tmp_dir:
            with open(os.path.join(tmp_dir, "main.py"), "wb") as f:
                f.write(b"print('new')\n")

            with patch.object(main, "APP_DIR", tmp_dir), \
                 patch.object(main.time, "time", side_effect=lambda: now_box[0]), \
                 patch.object(main.urllib.request, "urlopen", side_effect=fake_urlopen):
                r1 = main.check_for_update(force=False)
                self.assertTrue(r1["update_available"])
                self.assertEqual(len(seen_headers), 1)
                self.assertEqual(seen_headers[0].get("Cache-control"), "no-cache")

                # Within short TTL: served from cache
                now_box[0] = 1002.0
                r2 = main.check_for_update(force=False)
                self.assertTrue(r2["update_available"])
                self.assertEqual(len(seen_headers), 1)

                # After 15s (long before UPDATE_CACHE_TTL=300): update_available=True must re-fetch
                now_box[0] = 1015.0
                r3 = main.check_for_update(force=False)
                self.assertFalse(r3["update_available"])
                self.assertEqual(len(seen_headers), 2)

                # Up-to-date result stays cached for full UPDATE_CACHE_TTL
                now_box[0] = 1080.0
                r4 = main.check_for_update(force=False)
                self.assertFalse(r4["update_available"])
                self.assertEqual(len(seen_headers), 2)


if __name__ == "__main__":
    unittest.main()
