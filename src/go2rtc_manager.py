"""Generate the go2rtc config and run go2rtc for the browser live view."""
from __future__ import annotations

import json
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from go2rtc_proxy import FilterProxy
from paths import config_path, go2rtc_exe, read_config
from procutil import creationflags, kill_pids, pids_matching

DEFAULT_API_PORT = 1984
DEFAULT_WEBRTC_PORT = 8555
CONFIG_NAME = "tuya-bridge-go2rtc.yaml"
FIRST_DELAY = 5.0
MAX_DELAY = 300.0


def unique_ids(cameras: list[dict]) -> list[str]:
    """One stream id per camera; neither <id> nor <id>_hd may repeat."""
    used: set[str] = set()
    out: list[str] = []
    for cam in cameras:
        base = str(cam.get("frigateId") or "cam")
        sid, n = base, 1
        while sid in used or f"{sid}_hd" in used:
            n += 1
            sid = f"{base}_{n}"
        used.update((sid, f"{sid}_hd"))
        out.append(sid)
    return out


def _q(text: str) -> str:
    """A JSON string is also a valid YAML double-quoted scalar."""
    return json.dumps(text, ensure_ascii=False)


def build_config(
    cameras: list[dict],
    rtsp_port: int = 8554,
    api_port: int = DEFAULT_API_PORT,
    webrtc_port: int = DEFAULT_WEBRTC_PORT,
) -> str:
    """api_port is go2rtc's loopback port; the public one belongs to go2rtc_proxy."""
    lines = [
        "# Written by Tuya RTSP Bridge on every start. Do not edit.",
        "app:",
        "  modules: [api, ws, rtsp, webrtc, mse, mp4]",
        "api:",
        f'  listen: "127.0.0.1:{api_port}"',
        "  allow_paths: [/, /api/ws]",
        "rtsp:",
        '  listen: ""',
        "webrtc:",
        f'  listen: ":{webrtc_port}"',
        "streams:",
    ]
    # The engine needs ~10 s to open a camera in HD; go2rtc gives up after 5 s
    # and every reconnect restarts that wait.
    wait = "#timeout=30"
    for sid, cam in zip(unique_ids(cameras), cameras):
        # go2rtc reads "#" and "?" as options; the engine decodes the path again.
        path = "/" + quote(str(cam.get("rtspPath") or "").lstrip("/"))
        base = f"rtsp://127.0.0.1:{rtsp_port}{path}"
        lines.append(f"  {_q(sid)}: {_q(base + '/sd' + wait)}")
        lines.append(f"  {_q(sid + '_hd')}: {_q(base + '/hd' + wait)}")
    return "\n".join(lines) + "\n"


def load_ports(cfg: Path) -> tuple[int, int]:
    """(public web port, WebRTC port) from config.json; bad values fall back."""
    raw = read_config(cfg)

    def port(key: str, default: int) -> int:
        v = raw.get(key)
        return v if type(v) is int and 0 < v < 65536 else default

    return port("go2rtcPort", DEFAULT_API_PORT), port("go2rtcWebrtcPort", DEFAULT_WEBRTC_PORT)


def _port_in_use(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Go2rtcManager:
    """sync() makes the running go2rtc match the wanted state; call it often."""

    def __init__(
        self,
        data_dir: Path,
        exe: Callable[[], Path | None] = go2rtc_exe,
        clock: Callable[[], float] = time.monotonic,
        config_file: Path | None = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self._exe = exe
        self._clock = clock
        self._config_file = config_file
        self._lock = threading.RLock()
        self._proc = None
        self._proxy: FilterProxy | None = None
        self._key: tuple | None = None
        self._port = DEFAULT_API_PORT
        self._error = ""
        self._log: list[str] = []
        self._delay = FIRST_DELAY
        self._next_try = 0.0
        self._started = 0.0

    def sync(self, cameras: list[dict], rtsp_port: int, enabled: bool) -> None:
        with self._lock:
            if not enabled or not cameras:
                self._reset()
                return
            exe = self._exe()
            if exe is None:
                self._reset()
                self._error = "go2rtc not found"
                return
            public, webrtc = load_ports(self._config_file or config_path())
            # Port 0 stands in: the real one is picked anew for every start.
            key = (str(exe), public, webrtc, build_config(cameras, rtsp_port, 0, webrtc))
            if key != self._key:
                self._reset()
                self._key, self._port = key, public
            now = self._clock()
            if self._alive():
                self._error = ""
                if now - self._started >= MAX_DELAY:
                    self._delay = FIRST_DELAY
                return
            if self._proc is not None:
                self._error = f"go2rtc exited ({self._proc.poll()})"
                self._halt()
            if now < self._next_try:
                return
            self._next_try = now + self._delay
            self._delay = min(self._delay * 2, MAX_DELAY)
            ids = unique_ids(cameras)
            internal = _free_port()
            text = build_config(cameras, rtsp_port, internal, webrtc)
            self._start(exe, text, public, webrtc, internal, set(ids) | {f"{i}_hd" for i in ids})

    def _start(
        self, exe: Path, text: str, public: int, webrtc: int, internal: int, known: set[str]
    ) -> None:
        cfg = self.data_dir / CONFIG_NAME
        # Only a go2rtc we started earlier carries our config path.
        leftovers = pids_matching(str(cfg))
        if leftovers:
            kill_pids(leftovers)
        busy = f"port {public} already in use"
        if public == webrtc:
            self._error = f"go2rtcPort and go2rtcWebrtcPort are both {public}"
            return
        # go2rtc only logs a taken WebRTC port and carries on without WebRTC.
        for port in (public, webrtc):
            if _port_in_use(port):
                self._error = f"port {port} already in use"
                return
        proxy = FilterProxy("0.0.0.0", public, internal, known)
        try:
            proxy.start()
        except OSError:
            self._error = busy
            return
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            cfg.write_text(text, encoding="utf-8")
            proc = subprocess.Popen(
                [str(exe), "-config", str(cfg)],
                cwd=str(self.data_dir),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creationflags(),
            )
        except OSError as exc:
            proxy.stop()
            self._error = f"go2rtc failed to start: {exc}"
            return
        self._proc, self._proxy, self._started = proc, proxy, self._clock()
        threading.Thread(target=self._pump, args=(proc,), daemon=True).start()

    def _pump(self, proc) -> None:
        for line in proc.stdout or []:
            self._log.append(line.rstrip())
            del self._log[:-400]

    def _alive(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    def _halt(self) -> None:
        proxy, self._proxy = self._proxy, None
        proc, self._proc = self._proc, None
        if proxy:
            proxy.stop()
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    def _reset(self) -> None:
        self._halt()
        self._key = None
        self._error = ""
        self._delay, self._next_try = FIRST_DELAY, 0.0

    def stop(self) -> None:
        with self._lock:
            self._reset()

    def status(self) -> dict:
        # No lock: a start can take seconds and /api/state must not wait for it.
        return {
            "running": self._alive(),
            "port": self._port,
            "error": self._error,
            "log": self._log[-40:],
        }
