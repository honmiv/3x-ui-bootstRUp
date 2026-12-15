#!/usr/bin/env python3
"""Unit tests for script version resolution and export-subst archive stamping."""

import io
import os
import shutil
import subprocess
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


class TestAppVersionGitArchive(unittest.TestCase):
    @unittest.skipUnless(shutil.which("git"), "Requires git CLI")
    def test_repo_gitattributes_and_version_expand_in_git_archive(self):
        gitattributes_path = os.path.join(REPO_ROOT, ".gitattributes")
        version_path = os.path.join(REPO_ROOT, "VERSION")
        self.assertTrue(os.path.isfile(gitattributes_path), ".gitattributes must exist")
        self.assertTrue(os.path.isfile(version_path), "VERSION must exist")

        with tempfile.TemporaryDirectory() as tmp_dir:
            shutil.copy2(gitattributes_path, os.path.join(tmp_dir, ".gitattributes"))
            shutil.copy2(version_path, os.path.join(tmp_dir, "VERSION"))

            subprocess.run(["git", "init"], cwd=tmp_dir, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            subprocess.run(["git", "add", ".gitattributes", "VERSION"], cwd=tmp_dir, check=True)
            subprocess.run(
                ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "init"],
                cwd=tmp_dir,
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            head_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tmp_dir, text=True).strip()
            tar_bytes = subprocess.check_output(["git", "archive", "--format=tar", "HEAD"], cwd=tmp_dir)

        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:") as tf:
            member = tf.getmember("VERSION")
            extracted = tf.extractfile(member).read().decode("utf-8").strip()

        self.assertEqual(extracted, head_sha)


class TestAppVersionResolution(unittest.TestCase):
    def test_is_code_file_excludes_version(self):
        self.assertFalse(main._is_code_file("VERSION"))

    def test_check_for_update_ignores_version_file(self):
        remote_tar = _build_tar_gz({
            "main.py": b"print('ok')\n",
            "change.log": b"# Changelog\n",
            "VERSION": b"a8eac7cadc0e5708ca1347342ce1e119008728f5\n",
        })
        with tempfile.TemporaryDirectory() as tmp_dir:
            with open(os.path.join(tmp_dir, "main.py"), "wb") as f:
                f.write(b"print('ok')\n")
            with open(os.path.join(tmp_dir, "change.log"), "wb") as f:
                f.write(b"# Changelog\n")
            with open(os.path.join(tmp_dir, "VERSION"), "wb") as f:
                f.write(b"$Format:%H$\n")

            with patch.object(main, "APP_DIR", tmp_dir), \
                 patch.object(main.urllib.request, "urlopen", return_value=_FakeResponse(remote_tar)):
                res = main.check_for_update(force=True)

        self.assertFalse(res["update_available"])
        self.assertEqual(res["local_version"], res["latest_version"])

    def test_get_app_version_from_expanded_version_file(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            with open(os.path.join(tmp_dir, "VERSION"), "w", encoding="utf-8") as f:
                f.write("A8EAC7CADC0E5708CA1347342CE1E119008728F5\n")
            self.assertEqual(main.get_app_version(tmp_dir), "a8eac7c")

    def test_get_app_version_from_git_packed_refs_and_detached_head(self):
        # 1) packed-refs without git CLI
        with tempfile.TemporaryDirectory() as tmp_dir:
            git_dir = os.path.join(tmp_dir, ".git")
            os.makedirs(git_dir)
            with open(os.path.join(tmp_dir, "VERSION"), "w", encoding="utf-8") as f:
                f.write("$Format:%H$\n")
            with open(os.path.join(git_dir, "HEAD"), "w", encoding="utf-8") as f:
                f.write("ref: refs/heads/master\n")
            with open(os.path.join(git_dir, "packed-refs"), "w", encoding="utf-8") as f:
                f.write("# pack-refs with: peeled fully-peeled sorted\n")
                f.write("deadbeef1234567890abcdef1234567890abcdef refs/heads/master\n")

            with patch.object(main.subprocess, "run", side_effect=FileNotFoundError("no git")):
                self.assertEqual(main.get_app_version(tmp_dir), "deadbee")

        # 2) detached HEAD without git CLI
        with tempfile.TemporaryDirectory() as tmp_dir:
            git_dir = os.path.join(tmp_dir, ".git")
            os.makedirs(git_dir)
            with open(os.path.join(git_dir, "HEAD"), "w", encoding="utf-8") as f:
                f.write("CAFEBABE1234567890ABCDEF1234567890ABCDEF\n")

            with patch.object(main.subprocess, "run", side_effect=FileNotFoundError("no git")):
                self.assertEqual(main.get_app_version(tmp_dir), "cafebab")

        # 3) linked worktree .git file pointing to gitdir
        with tempfile.TemporaryDirectory() as tmp_dir:
            real_git = os.path.join(tmp_dir, "real_git")
            os.makedirs(os.path.join(real_git, "refs", "heads"))
            with open(os.path.join(tmp_dir, ".git"), "w", encoding="utf-8") as f:
                f.write(f"gitdir: {real_git}\n")
            with open(os.path.join(real_git, "HEAD"), "w", encoding="utf-8") as f:
                f.write("ref: refs/heads/feature\n")
            with open(os.path.join(real_git, "refs", "heads", "feature"), "w", encoding="utf-8") as f:
                f.write("0123456789abcdef0123456789abcdef01234567\n")

            with patch.object(main.subprocess, "run", side_effect=FileNotFoundError("no git")):
                self.assertEqual(main.get_app_version(tmp_dir), "0123456")

    def test_get_app_version_fallback_when_unexpanded_without_git(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            with open(os.path.join(tmp_dir, "main.py"), "wb") as f:
                f.write(b"print('ok')\n")
            with open(os.path.join(tmp_dir, "VERSION"), "w", encoding="utf-8") as f:
                f.write("$Format:%H$\n")
            expected = main._fingerprint(main._local_code_files(tmp_dir))[:7]
            ver = main.get_app_version(tmp_dir)
            self.assertEqual(ver, expected)
            self.assertRegex(ver, r"^[0-9a-f]{7}$")

        with tempfile.TemporaryDirectory() as tmp_dir:
            with open(os.path.join(tmp_dir, "main.py"), "wb") as f:
                f.write(b"print('legacy')\n")
            expected = main._fingerprint(main._local_code_files(tmp_dir))[:7]
            self.assertEqual(main.get_app_version(tmp_dir), expected)


if __name__ == "__main__":
    unittest.main()
