"""Thread-safe persistent rotating application logger for the local Web UI."""

from collections import deque
from datetime import datetime
import os
import re
import threading
from typing import Deque, Dict, List

_LINE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s*\|\s*([A-Za-z]+)\s*\|\s*([A-Za-z0-9_-]+)\s*\|\s*(.*)$"
)
_VALID_LEVELS = {"DEBUG", "INFO", "WARN", "ERROR"}
_VALID_SOURCES = {"ssh", "server", "deploy", "script"}


def _normalize_level(level: str) -> str:
    upper = (level or "INFO").strip().upper()
    if upper == "WARNING":
        return "WARN"
    if upper in _VALID_LEVELS:
        return upper
    return "INFO"


def _normalize_source(source: str) -> str:
    lower = (source or "server").strip().lower()
    if lower in _VALID_SOURCES:
        return lower
    return "server"


class AppLogger:
    """In-memory ring buffer backed by a size-rotated plain-text log file."""

    def __init__(
        self,
        log_file: str,
        max_entries: int = 2000,
        max_bytes: int = 2 * 1024 * 1024,
        backup_count: int = 1,
    ) -> None:
        self._lock = threading.RLock()
        self.max_entries = max(1, int(max_entries))
        self.max_bytes = max(128, int(max_bytes))
        self.backup_count = max(0, int(backup_count))
        self._entries: Deque[Dict[str, str]] = deque(maxlen=self.max_entries)
        self.log_file = os.path.abspath(log_file)
        self._load_existing()

    @staticmethod
    def parse_line(raw_line: str) -> Dict[str, str]:
        """Parse a single formatted log line, or wrap raw script output."""
        clean = (raw_line or "").rstrip("\r\n")
        match = _LINE_RE.match(clean)
        if match:
            ts, level, source, message = match.groups()
            return {
                "ts": ts,
                "level": _normalize_level(level),
                "source": _normalize_source(source),
                "message": message,
            }
        return {
            "ts": "",
            "level": "INFO",
            "source": "script",
            "message": clean,
        }

    def set_log_file(self, log_file: str, reload: bool = True) -> None:
        """Redirect output to a different log file path (used in tests/sandboxes)."""
        with self._lock:
            self.log_file = os.path.abspath(log_file)
            if reload:
                self._entries.clear()
                self._load_existing()

    def _load_existing(self) -> None:
        files_to_read: List[str] = []
        for idx in range(self.backup_count, 0, -1):
            candidate = f"{self.log_file}.{idx}"
            if os.path.isfile(candidate):
                files_to_read.append(candidate)
        if os.path.isfile(self.log_file):
            files_to_read.append(self.log_file)

        for path in files_to_read:
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    for raw_line in f:
                        stripped = raw_line.rstrip("\r\n")
                        if stripped:
                            self._entries.append(self.parse_line(stripped))
            except OSError:
                continue

    def _rotate_if_needed(self, incoming_bytes: int) -> None:
        if self.backup_count <= 0 or not os.path.isfile(self.log_file):
            return
        try:
            current_size = os.path.getsize(self.log_file)
        except OSError:
            return
        if current_size == 0 or current_size + incoming_bytes <= self.max_bytes:
            return

        for idx in range(self.backup_count, 0, -1):
            src = self.log_file if idx == 1 else f"{self.log_file}.{idx - 1}"
            dst = f"{self.log_file}.{idx}"
            if os.path.exists(src):
                try:
                    os.replace(src, dst)
                except OSError:
                    pass

    def log(self, source: str, message: str, level: str = "INFO") -> None:
        """Append one or more lines (split on newlines) to the buffer and log file."""
        if message is None:
            return
        norm_source = _normalize_source(source)
        norm_level = _normalize_level(level)
        raw_lines = str(message).replace("\r\n", "\n").replace("\r", "\n").split("\n")
        clean_lines = [line for line in raw_lines if line.strip()]
        if not clean_lines:
            return

        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            formatted_lines: List[str] = []
            for line in clean_lines:
                entry = {
                    "ts": ts,
                    "level": norm_level,
                    "source": norm_source,
                    "message": line,
                }
                self._entries.append(entry)
                formatted_lines.append(f"{ts} | {norm_level} | {norm_source} | {line}\n")

            payload = "".join(formatted_lines)
            try:
                parent = os.path.dirname(self.log_file)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                self._rotate_if_needed(len(payload.encode("utf-8", errors="replace")))
                with open(self.log_file, "a", encoding="utf-8", errors="replace") as f:
                    f.write(payload)
            except OSError:
                pass

    def query(
        self,
        source: str = "",
        level: str = "",
        q: str = "",
        limit: int = 500,
    ) -> List[Dict[str, str]]:
        """Filter entries by source, level, and case-insensitive substring."""
        norm_source = source.strip().lower() if source and source.strip().lower() != "all" else ""
        norm_level = _normalize_level(level) if level and level.strip() else ""
        needle = (q or "").strip().lower()
        cap = max(1, min(int(limit or 500), self.max_entries))

        with self._lock:
            matched: List[Dict[str, str]] = []
            for item in self._entries:
                if norm_source and item["source"] != norm_source:
                    continue
                if norm_level and item["level"] != norm_level:
                    continue
                if needle:
                    haystack = f"{item['ts']} {item['level']} {item['source']} {item['message']}".lower()
                    if needle not in haystack:
                        continue
                matched.append(dict(item))
            return matched[-cap:]

    def clear(self) -> None:
        """Clear in-memory entries and truncate active + rotated log files."""
        with self._lock:
            self._entries.clear()
            for idx in range(1, self.backup_count + 1):
                backup = f"{self.log_file}.{idx}"
                if os.path.exists(backup):
                    try:
                        os.remove(backup)
                    except OSError:
                        pass
            try:
                parent = os.path.dirname(self.log_file)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                with open(self.log_file, "w", encoding="utf-8"):
                    pass
            except OSError:
                pass
