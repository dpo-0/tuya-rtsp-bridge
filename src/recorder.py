"""Snapshots and recordings. One ffmpeg per recorded camera, stream copy."""
from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from procutil import creationflags

SEG_SEC = 300
MAX_DAYS = 3650
MARKER = "tuya-bridge-capture"  # in every recorder command line, to find orphans
_MEDIA = {".ts", ".jpg"}


def folder_name(rtsp_path: str, device_id: str) -> str:
    """Archive folder for a camera: safe on Windows and in ffmpeg's strftime pattern."""
    name = re.sub(r'[<>:"/\\|?*%\x00-\x1f]', "_", (rtsp_path or "").lstrip("/"))
    return name.strip(". ") or device_id


class CaptureManager:
    def __init__(
        self,
        root: Path,
        settings: Path,
        ffmpeg: Callable[[], object],
        popen: Optional[Callable] = None,
        run: Optional[Callable] = None,
    ) -> None:
        self.root = root
        self.settings = settings
        self._ffmpeg = ffmpeg
        self._popen = popen or subprocess.Popen
        self._run = run or subprocess.run
        self._lock = threading.RLock()
        self._procs: dict[str, tuple[subprocess.Popen, str]] = {}
        self.manual: set[str] = set()
        self.continuous: set[str] = set()
        self.retention_days = 0
        try:
            data = json.loads(settings.read_text(encoding="utf-8"))
            self.continuous = {str(x) for x in data.get("continuous") or []}
            self.retention_days = int(data.get("retentionDays") or 0)
        except (OSError, ValueError, AttributeError, TypeError):
            pass

    def _save(self) -> None:
        self.settings.parent.mkdir(parents=True, exist_ok=True)
        data = {"continuous": sorted(self.continuous), "retentionDays": self.retention_days}
        self.settings.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def set_manual(self, device_id: str, on: bool) -> None:
        with self._lock:
            (self.manual.add if on else self.manual.discard)(device_id)

    def set_continuous(self, device_id: str, on: bool) -> None:
        with self._lock:
            (self.continuous.add if on else self.continuous.discard)(device_id)
            self._save()

    def set_retention(self, days) -> None:
        days = int(days)
        if not 0 <= days <= MAX_DAYS:
            raise ValueError(f"days: 0..{MAX_DAYS}")
        with self._lock:
            self.retention_days = days
            self._save()

    def _exe(self) -> str:
        exe = self._ffmpeg()
        if not exe:
            raise RuntimeError("ffmpeg not found")
        return str(exe)

    def _dest(self, folder: str) -> Path:
        dest = self.root / folder
        dest.mkdir(parents=True, exist_ok=True)
        return dest

    def _input(self, url: str) -> list[str]:
        return [
            self._exe(), "-hide_banner", "-loglevel", "error",
            "-rtsp_transport", "tcp", "-timeout", "15000000", "-i", url,
        ]

    def snapshot(self, folder: str, url: str) -> Path:
        out = self._dest(folder) / f"{folder.replace('%', '_')}_{time.strftime('%Y%m%d_%H%M%S')}.jpg"
        args = self._input(url) + ["-nostdin", "-map", "0:v:0", "-frames:v", "1", "-q:v", "2", "-update", "1", "-y", str(out)]
        try:
            self._run(args, timeout=25, capture_output=True, creationflags=creationflags())
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Snapshot timeout") from exc
        if not out.exists() or not out.stat().st_size:
            raise RuntimeError("Snapshot failed: no picture from stream")
        return out

    def _start(self, device_id: str, folder: str, url: str) -> None:
        dest = self._dest(folder)
        args = self._input(url) + [
            "-map", "0:v:0", "-c", "copy", "-an", "-metadata", f"comment={MARKER}",
            "-f", "segment", "-segment_time", str(SEG_SEC),
            "-reset_timestamps", "1", "-strftime", "1",
            # Write to disk right away, so a killed process loses (almost) nothing.
            "-segment_format_options", "flush_packets=1",
            str(dest / f"{folder}_%Y%m%d_%H%M%S.ts"),
        ]
        with (self.root / "recorder.log").open("ab") as log:
            proc = self._popen(
                args, stdin=subprocess.PIPE, stdout=log, stderr=log, creationflags=creationflags()
            )
        self._procs[device_id] = (proc, url)

    def _stop(self, device_id: str) -> None:
        proc, _url = self._procs.pop(device_id)
        if proc.poll() is not None:
            return
        try:
            proc.stdin.write(b"q")  # lets ffmpeg close the segment properly
            proc.stdin.close()
            proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            proc.kill()

    def sync(self, targets: dict[str, tuple[str, str]], record_all: bool, available: bool) -> None:
        """Start and stop processes so they match what is wanted. targets: id -> (folder, url)."""
        with self._lock:
            wanted = set()
            if available:
                wanted = {d for d in targets if record_all or d in self.manual or d in self.continuous}
            for did, (proc, url) in list(self._procs.items()):
                if did not in wanted or url != targets[did][1] or proc.poll() is not None:
                    self._stop(did)
            for did in wanted - set(self._procs):
                self._start(did, *targets[did])

    def recording(self) -> set[str]:
        return {did for did, (proc, _url) in list(self._procs.items()) if proc.poll() is None}

    def stop_all(self) -> None:
        with self._lock:
            for did in list(self._procs):
                self._stop(did)

    def cleanup(self, now: Optional[float] = None) -> int:
        """Delete recordings and snapshots older than retention_days. 0 = keep everything."""
        if self.retention_days <= 0:
            return 0
        limit = (now or time.time()) - self.retention_days * 86400
        removed = 0
        for path in self.root.glob("*/*"):
            if path.suffix.lower() not in _MEDIA:
                continue
            try:
                if path.stat().st_mtime < limit:
                    path.unlink()
                    removed += 1
            except OSError:
                pass  # in use or already gone
        return removed
