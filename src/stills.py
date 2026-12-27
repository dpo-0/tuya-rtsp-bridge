"""One still picture per camera for the web UI, kept in memory only."""
from __future__ import annotations

import subprocess
import threading
import time
from typing import Callable

from procutil import creationflags

MAX_AGE = 300.0  # seconds before a picture is taken again


class Stills:
    def __init__(
        self,
        ffmpeg: Callable[[], object],
        run: Callable = subprocess.run,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ffmpeg = ffmpeg
        self._run = run
        self._clock = clock
        # One camera at a time: opening several at once is heavy on the engine.
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, bytes]] = {}

    def get(self, device_id: str, url: str) -> bytes:
        with self._lock:
            hit = self._cache.get(device_id)
            if hit and self._clock() - hit[0] <= MAX_AGE:
                return hit[1]
            exe = self._ffmpeg()
            if not exe:
                raise RuntimeError("ffmpeg not found")
            args = [
                str(exe), "-hide_banner", "-loglevel", "error", "-nostdin",
                "-rtsp_transport", "tcp", "-timeout", "15000000", "-i", url,
                "-map", "0:v:0", "-frames:v", "1", "-vf", "scale=640:-2",
                "-c:v", "mjpeg", "-f", "image2pipe", "pipe:1",
            ]
            try:
                done = self._run(args, timeout=25, capture_output=True, creationflags=creationflags())
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("Picture timeout") from exc
            if not done.stdout:
                raise RuntimeError("No picture from stream")
            self._cache[device_id] = (self._clock(), done.stdout)
            return done.stdout
