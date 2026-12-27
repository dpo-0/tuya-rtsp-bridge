"""Generate the go2rtc config and run go2rtc for the browser live view."""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT_API_PORT = 1984
DEFAULT_WEBRTC_PORT = 8555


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
    for sid, cam in zip(unique_ids(cameras), cameras):
        path = "/" + str(cam.get("rtspPath") or "").lstrip("/")
        base = f"rtsp://127.0.0.1:{rtsp_port}{path}"
        lines.append(f"  {_q(sid)}: {_q(base + '/sd')}")
        lines.append(f"  {_q(sid + '_hd')}: {_q(base + '/hd')}")
    return "\n".join(lines) + "\n"


def load_ports(cfg: Path) -> tuple[int, int]:
    """(public web port, WebRTC port) from config.json; bad values fall back."""
    try:
        raw = json.loads(Path(cfg).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}

    def port(key: str, default: int) -> int:
        v = raw.get(key)
        return v if type(v) is int and 0 < v < 65536 else default

    return port("go2rtcPort", DEFAULT_API_PORT), port("go2rtcWebrtcPort", DEFAULT_WEBRTC_PORT)
