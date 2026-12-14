#!/usr/bin/env python3
"""Unit tests for [MIGRATION PHASE: geodata-persistence] remote migration script."""

import os
import stat
import subprocess
import tempfile
import textwrap
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
MIGRATION_SCRIPT = os.path.join(
    REPO_ROOT, "common", "remote_scripts", "migration_geodata_compose.sh"
)


def _write_executable(path: str, content: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class TestMigrationGeodataCompose(unittest.TestCase):
    def _run_migration(
        self,
        compose_text: str | None,
        *,
        docker_cp_succeeds: bool = True,
        compose_config_succeeds: bool = True,
        curl_succeeds: bool = True,
        inline_mode: bool = False,
        existing_geodata: bool = False,
    ) -> tuple[int, str, str, str | None, list[str]]:
        with tempfile.TemporaryDirectory() as tmpdir:
            bin_dir = os.path.join(tmpdir, "bin")
            work_dir = os.path.join(tmpdir, "work")
            os.makedirs(bin_dir, exist_ok=True)
            os.makedirs(os.path.join(work_dir, "working", "docker-compose"), exist_ok=True)
            log_file = os.path.join(tmpdir, "calls.log")

            if existing_geodata:
                geo_dir = os.path.join(work_dir, "working", "geodata")
                os.makedirs(geo_dir, exist_ok=True)
                for fname in ("geoip-hydraponique.dat", "geosite-hydraponique.dat"):
                    with open(os.path.join(geo_dir, fname), "wb") as f:
                        f.write(b"EXISTING_GEO")

            compose_path = os.path.join(
                work_dir, "working", "docker-compose", "docker-compose.yml"
            )
            if compose_text is not None:
                with open(compose_path, "w", encoding="utf-8") as f:
                    f.write(compose_text)

            docker_stub = textwrap.dedent(
                f"""\
                #!/usr/bin/env bash
                echo "docker $*" >> {log_file!r}
                if [ "${{1:-}}" = "cp" ]; then
                  if [ "{1 if docker_cp_succeeds else 0}" = "1" ]; then
                    printf 'CONTAINER_GEO' > "$3"
                    exit 0
                  fi
                  exit 1
                fi
                if [ "${{1:-}}" = "compose" ]; then
                  for arg in "$@"; do
                    if [ "$arg" = "config" ]; then
                      exit {0 if compose_config_succeeds else 1}
                    fi
                  done
                fi
                exit 0
                """
            )
            _write_executable(os.path.join(bin_dir, "docker"), docker_stub)

            curl_stub = textwrap.dedent(
                f"""\
                #!/usr/bin/env bash
                echo "curl $*" >> {log_file!r}
                if [ "{1 if curl_succeeds else 0}" = "1" ]; then
                  out=""
                  prev=""
                  for arg in "$@"; do
                    if [ "$prev" = "-o" ]; then
                      out="$arg"
                    fi
                    prev="$arg"
                  done
                  if [ -n "$out" ]; then
                    printf 'CDN_GEO' > "$out"
                  fi
                  exit 0
                fi
                exit 22
                """
            )
            _write_executable(os.path.join(bin_dir, "curl"), curl_stub)

            env = os.environ.copy()
            env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"

            if inline_mode:
                with open(MIGRATION_SCRIPT, "r", encoding="utf-8") as f:
                    script_body = f.read()
                cmd = [
                    "bash",
                    "-c",
                    "set -euo pipefail\n"
                    'COMPOSE_FILE="working/docker-compose/docker-compose.yml"\n'
                    + script_body
                    + "\necho INLINE_CONTINUED\n",
                ]
            else:
                cmd = ["bash", "-euo", "pipefail", MIGRATION_SCRIPT]

            res = subprocess.run(
                cmd, cwd=work_dir, env=env, capture_output=True, text=True
            )

            migrated = None
            if os.path.exists(compose_path):
                with open(compose_path, "r", encoding="utf-8") as f:
                    migrated = f.read()

            leftovers = [
                n
                for n in os.listdir(os.path.dirname(compose_path))
                if ".migrate." in n
            ]
            self.assertEqual(leftovers, [], f"Temp files left behind: {leftovers}")

            geo_files = {}
            geo_dir = os.path.join(work_dir, "working", "geodata")
            if os.path.isdir(geo_dir):
                for fname in os.listdir(geo_dir):
                    with open(os.path.join(geo_dir, fname), "r", encoding="utf-8") as f:
                        geo_files[fname] = f.read()

            calls = []
            if os.path.exists(log_file):
                with open(log_file, "r", encoding="utf-8") as f:
                    calls = [line.strip() for line in f if line.strip()]

            return res.returncode, res.stdout + res.stderr, migrated or "", geo_files, calls

    def test_migrates_legacy_compose_and_rescues_from_container(self):
        legacy = textwrap.dedent(
            """\
            services:
              3xui:
                image: 'ghcr.io/mhsanaei/3x-ui:3.11.0'
                container_name: 3xui
                restart: unless-stopped
                volumes:
                  - ./working/3x-ui/db/:/etc/x-ui/
                environment:
                  XRAY_VMESS_AEAD_FORCED: "false"
                  XUI_ENABLE_FAIL2BAN: "true"
                  XRAY_LOCATION_ASSET: "/app/bin"
                networks:
                  - 3xui-caddy-net

              caddy:
                image: ghcr.io/honmiv/caddy-l4:latest
                volumes:
                  - ./.caddy_data/data:/data
            """
        )
        rc, out, migrated, geo_files, calls = self._run_migration(
            legacy, docker_cp_succeeds=True
        )
        self.assertEqual(rc, 0, out)
        expected = textwrap.dedent(
            """\
            services:
              3xui:
                image: 'ghcr.io/mhsanaei/3x-ui:3.11.0'
                container_name: 3xui
                restart: unless-stopped
                entrypoint: ["sh", "-c", "cp -u /app/geodata/*.dat /app/bin/ 2>/dev/null || cp /app/geodata/*.dat /app/bin/ 2>/dev/null || true; exec /app/DockerEntrypoint.sh"]
                volumes:
                  - ./working/3x-ui/db/:/etc/x-ui/
                  - ./working/geodata:/app/geodata
                environment:
                  XRAY_VMESS_AEAD_FORCED: "false"
                  XUI_ENABLE_FAIL2BAN: "true"
                  XRAY_LOCATION_ASSET: "/app/bin"
                networks:
                  - 3xui-caddy-net

              caddy:
                image: ghcr.io/honmiv/caddy-l4:latest
                volumes:
                  - ./.caddy_data/data:/data
            """
        )
        self.assertEqual(migrated, expected)
        self.assertEqual(
            geo_files,
            {
                "geoip-hydraponique.dat": "CONTAINER_GEO",
                "geosite-hydraponique.dat": "CONTAINER_GEO",
            },
        )
        self.assertFalse(any(c.startswith("curl ") for c in calls))

        # Verify idempotency on already-migrated compose
        rc2, out2, migrated2, _, calls2 = self._run_migration(
            migrated, existing_geodata=True
        )
        self.assertEqual(rc2, 0, out2)
        self.assertEqual(migrated2, expected)
        self.assertEqual(calls2, [])

    def test_migrates_pre_asset_compose_at_eof_with_curl_fallback(self):
        old_eof = textwrap.dedent(
            """\
            services:
              3xui:
                image: 'ghcr.io/mhsanaei/3x-ui:3.6.0'
                container_name: 3xui
                restart: unless-stopped
                volumes:
                  - ./working/3x-ui/db/:/etc/x-ui/
                environment:
                  - XRAY_VMESS_AEAD_FORCED=false
                  - XUI_ENABLE_FAIL2BAN=true
            """
        )
        rc, out, migrated, geo_files, calls = self._run_migration(
            old_eof, docker_cp_succeeds=False, curl_succeeds=True, inline_mode=True
        )
        self.assertEqual(rc, 0, out)
        self.assertIn("INLINE_CONTINUED", out)
        expected = textwrap.dedent(
            """\
            services:
              3xui:
                image: 'ghcr.io/mhsanaei/3x-ui:3.6.0'
                container_name: 3xui
                restart: unless-stopped
                entrypoint: ["sh", "-c", "cp -u /app/geodata/*.dat /app/bin/ 2>/dev/null || cp /app/geodata/*.dat /app/bin/ 2>/dev/null || true; exec /app/DockerEntrypoint.sh"]
                volumes:
                  - ./working/3x-ui/db/:/etc/x-ui/
                  - ./working/geodata:/app/geodata
                environment:
                  - XRAY_VMESS_AEAD_FORCED=false
                  - XUI_ENABLE_FAIL2BAN=true
                  - XRAY_LOCATION_ASSET=/app/bin
            """
        )
        self.assertEqual(migrated, expected)
        self.assertEqual(
            geo_files,
            {
                "geoip-hydraponique.dat": "CDN_GEO",
                "geosite-hydraponique.dat": "CDN_GEO",
            },
        )
        self.assertEqual(sum(1 for c in calls if c.startswith("curl ")), 2)

    def test_skips_non_panel_compose(self):
        sub_compose = textwrap.dedent(
            """\
            services:
              subs-server:
                image: python:3.12-alpine
                container_name: subs-server
            """
        )
        rc, out, migrated, geo_files, calls = self._run_migration(sub_compose)
        self.assertEqual(rc, 0, out)
        self.assertEqual(migrated, sub_compose)
        self.assertEqual(geo_files, {})
        self.assertEqual(calls, [])

    def test_keeps_original_compose_when_config_validation_fails(self):
        legacy = textwrap.dedent(
            """\
            services:
              3xui:
                image: 'ghcr.io/mhsanaei/3x-ui:3.11.0'
                volumes:
                  - ./working/3x-ui/db/:/etc/x-ui/
            """
        )
        rc, out, migrated, _, _ = self._run_migration(
            legacy, compose_config_succeeds=False
        )
        self.assertEqual(rc, 0, out)
        self.assertEqual(migrated, legacy)
        self.assertIn("Validation failed", out)


if __name__ == "__main__":
    unittest.main()
