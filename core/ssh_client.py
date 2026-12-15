"""Low-level async SSH/SCP transport (Phase C5 of REFACTORING.md).

Extracted from ssh_deployer.py::SSHDeployer. Shells out to the system
`ssh`/`scp` binaries; password auth via SSH_ASKPASS, optional private key.
"""

import asyncio
import ctypes
import os
import re
import shutil
import sys
import tempfile
from typing import Callable, Optional

ANSI_ESCAPE = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')


def strip_ansi(text: str) -> str:
    return ANSI_ESCAPE.sub('', text)


def _is_ascii_no_space(path: str) -> bool:
    return bool(path) and all(ord(ch) < 128 and not ch.isspace() for ch in path)


def _win32_short_path(path: str) -> str:
    """Resolve an 8.3 short path on Windows to avoid spaces/non-ASCII in CLI tools."""
    if sys.platform != "win32" or not path:
        return path
    try:
        kernel32 = ctypes.windll.kernel32
        buf_len = kernel32.GetShortPathNameW(path, None, 0)
        if buf_len <= 0:
            return path
        buf = ctypes.create_unicode_buffer(buf_len)
        res = kernel32.GetShortPathNameW(path, buf, buf_len)
        if res > 0:
            return buf.value
    except Exception:
        pass
    return path


def _known_hosts_null_target() -> str:
    if sys.platform != "win32":
        return "/dev/null"
    ssh_bin = shutil.which("ssh") or ""
    normalized = ssh_bin.replace("/", "\\").lower()
    if any(tok in normalized for tok in ("\\git\\", "\\usr\\bin\\", "\\msys", "\\cygwin")):
        return "/dev/null"
    return "NUL"


def _create_win32_temp_file(suffix: str, content: str, encoding: str = "utf-8") -> str:
    """Create a temp file on Windows, preferring an 8.3/ASCII no-space path."""
    tf = tempfile.NamedTemporaryFile(mode='w', delete=False, suffix=suffix, encoding=encoding)
    tf.write(content)
    tf.close()
    raw_path = tf.name
    short_path = _win32_short_path(raw_path)
    if _is_ascii_no_space(short_path):
        return short_path

    sys_temp = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Temp")
    if os.path.isdir(sys_temp):
        try:
            alt = tempfile.NamedTemporaryFile(mode='w', delete=False, suffix=suffix, dir=sys_temp, encoding=encoding)
            alt.write(content)
            alt.close()
            alt_short = _win32_short_path(alt.name)
            if _is_ascii_no_space(alt_short) or not _is_ascii_no_space(short_path):
                try:
                    os.remove(raw_path)
                except OSError:
                    pass
                return alt_short
            try:
                os.remove(alt.name)
            except OSError:
                pass
        except OSError:
            pass

    return short_path

class SSHDeployer:
    def __init__(self, host: str, port: int = 22, user: str = "root", password: str = "", key_data: str = "", cancel_check: Optional[Callable[[], bool]] = None):
        self.host = host
        self.port = str(port)
        self.user = user
        self.password = password
        self.key_data = key_data
        self.cancel_check = cancel_check
        self._key_file: Optional[str] = None
        self._askpass_file: Optional[str] = None

    async def __aenter__(self):
        if self.key_data.strip():
            key_body = self.key_data.strip() + '\n'
            if sys.platform == "win32":
                self._key_file = _create_win32_temp_file('.key', key_body, encoding='utf-8')
            else:
                tf = tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.key', encoding='utf-8')
                tf.write(key_body)
                tf.close()
                os.chmod(tf.name, 0o600)
                self._key_file = tf.name
        if self.password and not self._key_file:
            if sys.platform == "win32":
                # Keep the .bat purely 7-bit ASCII and pass sys.executable via UTF-16 env
                # to avoid ANSI (cp1251) vs OEM (cp866) path corruption in cmd.exe.
                bat_body = (
                    "@echo off\r\n"
                    "\"%SSH_ASKPASS_PY%\" -c \"import os; print(os.environ.get('SSH_DEPLOY_PASSWORD', ''))\"\r\n"
                )
                self._askpass_file = _create_win32_temp_file('.bat', bat_body, encoding='ascii')
            else:
                py_exe = sys.executable
                tf_pass = tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.sh', encoding='utf-8')
                tf_pass.write(f'#!/bin/sh\nexec "{py_exe}" -c "import os; print(os.environ.get(\'SSH_DEPLOY_PASSWORD\', \'\'))"\n')
                tf_pass.close()
                os.chmod(tf_pass.name, 0o700)
                self._askpass_file = tf_pass.name
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._key_file and os.path.exists(self._key_file):
            try:
                os.remove(self._key_file)
            except Exception:
                pass
        if self._askpass_file and os.path.exists(self._askpass_file):
            try:
                os.remove(self._askpass_file)
            except Exception:
                pass

    def _common_ssh_options(self, verbose: bool = False) -> list[str]:
        opts = [
            "-o", "StrictHostKeyChecking=no",
            "-o", f"UserKnownHostsFile={_known_hosts_null_target()}",
        ]
        if verbose:
            opts.append("-v")
        else:
            opts.extend(["-o", "LogLevel=ERROR"])
        opts.extend([
            "-o", "ConnectTimeout=10",
            "-o", "NumberOfPasswordPrompts=1",
        ])
        return opts

    def _apply_auth(self, cmd: list[str], env: dict[str, str]) -> None:
        if self._key_file:
            cmd.extend(["-i", self._key_file])
        elif self._askpass_file:
            env["SSH_ASKPASS"] = self._askpass_file
            env["SSH_ASKPASS_REQUIRE"] = "force"
            env["DISPLAY"] = "dummy:0"
            if sys.platform == "win32":
                env["SSH_ASKPASS_PY"] = sys.executable
            if self.password:
                env["SSH_DEPLOY_PASSWORD"] = self.password

    def _build_ssh_cmd_and_env(self, remote_cmd: str, verbose: bool = False) -> tuple[list[str], dict[str, str]]:
        cmd = ["ssh", *self._common_ssh_options(verbose=verbose), "-p", self.port]
        env = os.environ.copy()
        self._apply_auth(cmd, env)
        target = f"{self.user}@{self.host}"
        cmd.extend([target, remote_cmd])
        return cmd, env

    async def exec_command(self, remote_cmd: str, log_callback: Optional[Callable[[str], None]] = None, stdin_data: Optional[bytes] = None, verbose: bool = False) -> tuple[int, str]:
        cmd, env = self._build_ssh_cmd_and_env(remote_cmd, verbose=verbose)
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE if stdin_data else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env
            )
            if stdin_data and proc.stdin:
                proc.stdin.write(stdin_data)
                await proc.stdin.drain()
                proc.stdin.close()

            output_lines = []
            in_json_block = False
            while True:
                if self.cancel_check and self.cancel_check():
                    try:
                        proc.terminate()
                        try:
                            proc.kill()
                            await proc.wait()
                        except Exception:
                            pass
                    except Exception:
                        pass
                    if log_callback:
                        log_callback("[CANCEL] Команда отменена пользователем.")
                    return 1, "Cancelled by user"
                try:
                    line = await asyncio.wait_for(proc.stdout.readline(), timeout=0.5)
                except asyncio.TimeoutError:
                    if proc.returncode is not None:
                        break
                    continue
                if not line:
                    break
                decoded = strip_ansi(line.decode('utf-8', errors='replace')).rstrip()
                if decoded:
                    output_lines.append(decoded)
                    
                    if "===RESULT_JSON_START===" in decoded:
                        in_json_block = True
                        
                    if log_callback and not in_json_block and "===RESULT_JSON_END===" not in decoded:
                        log_callback(decoded)
                        
                    if "===RESULT_JSON_END===" in decoded:
                        in_json_block = False
            await proc.wait()
            return proc.returncode or 0, "\n".join(output_lines)
        except Exception as e:
            err_msg = f"[ERROR] SSH execution error: {str(e)}"
            if log_callback:
                log_callback(err_msg)
            return 1, err_msg

    async def test_connection(self, verbose: bool = False, log_callback: Optional[Callable[[str], None]] = None) -> tuple[bool, str]:
        if verbose:
            rc, out = await self.exec_command("echo 'SSH_OK'", log_callback=log_callback, verbose=True)
        else:
            rc, out = await self.exec_command("echo 'SSH_OK'", log_callback=log_callback)
        if rc == 0 and "SSH_OK" in out:
            return True, "Connection successful"
        if verbose:
            concise_lines = [
                ln for ln in out.splitlines()
                if ln.strip() and not re.match(r"^(OpenSSH_|debug\d+:)", ln.strip())
            ]
            summary = "\n".join(concise_lines[-5:]).strip()
            if summary:
                return False, f"Connection error (Code {rc}): {summary}"
            return False, f"Connection error (Code {rc})"
        return False, f"Connection error (Code {rc}): {out}"

    def _build_scp_cmd_and_env(self, remote_path: str, local_path: str) -> tuple[list[str], dict[str, str]]:
        cmd = ["scp", "-P", self.port, *self._common_ssh_options(verbose=False)]
        env = os.environ.copy()
        self._apply_auth(cmd, env)
        target = f"{self.user}@{self.host}:{remote_path}"
        cmd.extend([target, local_path])
        return cmd, env

    async def download_file(self, remote_path: str, local_path: str, log_callback: Optional[Callable[[str], None]] = None) -> tuple[int, str]:
        cmd, env = self._build_scp_cmd_and_env(remote_path, local_path)
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env
            )
            output_lines = []
            while True:
                if self.cancel_check and self.cancel_check():
                    try:
                        proc.terminate()
                        try:
                            proc.kill()
                            await proc.wait()
                        except Exception:
                            pass
                    except Exception:
                        pass
                    if log_callback:
                        log_callback("[CANCEL] Скачивание отменено пользователем.")
                    return 1, "Cancelled by user"
                try:
                    line = await asyncio.wait_for(proc.stdout.readline(), timeout=0.5)
                except asyncio.TimeoutError:
                    if proc.returncode is not None:
                        break
                    continue
                if not line:
                    break
                decoded = strip_ansi(line.decode('utf-8', errors='replace')).rstrip()
                if decoded:
                    output_lines.append(decoded)
                    if log_callback:
                        log_callback(decoded)
            await proc.wait()
            return proc.returncode or 0, "\n".join(output_lines)
        except Exception as e:
            err_msg = f"[ERROR] SCP download error: {str(e)}"
            if log_callback:
                log_callback(err_msg)
            return 1, err_msg