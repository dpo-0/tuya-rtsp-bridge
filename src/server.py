"""Lokales Tuya→RTSP Brücken-Tool. UI auf http://127.0.0.1:8787"""
from __future__ import annotations

import atexit
import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
from http.server import SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import qrcode
from PIL import Image

from rtsp_manager import RtspManager
from hd_proxy import MultiHdProxy
from tuya_client import REGIONS, TuyaClient, safe_poll_text, slug
from accounts import AccountManager
from recorder import MARKER, CaptureManager, folder_name
from procutil import kill_pids, pids_matching
from local_ptz import LocalPtz
from go2rtc_manager import Go2rtcManager, unique_ids
from ui_http import claim_port
from stills import Stills
import services

from paths import ffmpeg_exe, tuya_data, user_data, web_dir
from i18n import t, load_lang

ROOT = user_data()
WEB = web_dir()
DATA = tuya_data()
HOST = "0.0.0.0"
PORT = 8787

load_lang()
accounts = AccountManager(DATA)
pending: TuyaClient | None = None  # QR login in progress
ui_region = accounts.region_id
last_error: str | None = None
rtsp = RtspManager(ROOT)
hd_proxy = MultiHdProxy()
sd_proxy = MultiHdProxy(copy=True)
local_ptz = LocalPtz(DATA, accounts)
webview = Go2rtcManager(ROOT)
shutting_down = threading.Event()
capture = CaptureManager(ROOT / "archive", DATA / "capture.json", ffmpeg_exe)
stills = Stills(ffmpeg_exe)
state_lock = threading.Lock()
ui_state = {
    "phase": "idle",
    "message": t("msg_qr"),
}

if accounts.keys():
    ui_state["phase"] = "logged_in"
    ui_state["message"] = t("msg_session")


def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def camera_ids(cameras: list[dict]) -> list[str]:
    """Unique Frigate/HLS ids, in camera order."""
    out: list[str] = []
    for cam in cameras:
        base = slug(cam.get("deviceName") or cam.get("deviceId") or "cam")
        fid, n = base, 2
        while fid in out:
            fid, n = f"{base}_{n}", n + 1
        out.append(fid)
    return out


def stream_cameras() -> list[dict]:
    """Name and engine path of each camera, as go2rtc needs them."""
    cameras = accounts.cameras
    return [
        {
            "frigateId": fid,
            "rtspPath": cam.get("rtspPath") or f"/{cam.get('deviceId')}",
        }
        for cam, fid in zip(cameras, camera_ids(cameras))
    ]


def sync_webview() -> None:
    """Start, stop or restart go2rtc to match the flag, the engine and the cameras."""
    if shutting_down.is_set():
        return
    enabled = bool(services.load_flags()["webview"] and accounts.keys() and rtsp.running())
    webview.sync(stream_cameras(), rtsp.port, enabled)


def watch_webview() -> None:
    while not shutting_down.wait(5):
        try:
            sync_webview()
        except Exception:
            traceback.print_exc()


def public_state() -> dict:
    ip = lan_ip()
    summaries = accounts.summaries()
    emails = {a["key"]: a["email"] for a in summaries}
    found = accounts.cameras
    recording = capture.recording()
    cameras = []
    for cam, fid in zip(found, camera_ids(found)):
        path = cam.get("rtspPath") or f"/{cam.get('deviceId')}"
        cameras.append(
            {
                **cam,
                "account": emails.get(cam.get("userKey"), ""),
                "rtspHd": f"rtsp://{ip}:{rtsp.port}{path}/hd",
                "rtspSd": f"rtsp://{ip}:{rtsp.port}{path}/sd",
                "hlsHd": f"http://{ip}:{PORT}/live/{fid}/index.m3u8",
                "hlsSd": f"http://{ip}:{PORT}/live/{fid}/sd/index.m3u8",
                "frigateId": fid,
                "recording": cam.get("deviceId") in recording,
                "manual": cam.get("deviceId") in capture.manual,
                "continuous": cam.get("deviceId") in capture.continuous,
            }
        )
    for cam, embed_id in zip(cameras, unique_ids(cameras)):
        cam["embedId"] = embed_id
    first = summaries[0] if summaries else None
    qr = pending
    host = REGIONS[ui_region]["host"]
    with state_lock:
        phase = ui_state["phase"]
        message = ui_state["message"]
    return {
        "phase": phase,
        "message": message,
        "region": ui_region,
        "regions": {k: {"host": v["host"], "label": v["label"]} for k, v in REGIONS.items()},
        "host": host,
        "loginUrl": f"https://{host}/login",
        "loggedIn": bool(summaries),
        "accounts": summaries,
        "user": {"nickname": first["nickname"], "email": first["email"], "uid": ""} if first else None,
        "hasQr": bool(qr and qr.token) and phase == "waiting",
        "qrId": ((qr.token if qr else "") or "")[-12:],
        "pollCount": qr.poll_count if qr else 0,
        "lastPoll": safe_poll_text(qr.last_poll if qr else None),
        "cameras": cameras,
        "discovery": accounts.discovery,
        "rtsp": rtsp.status(),
        "hdProxy": hd_proxy.status(),
        "sdProxy": sd_proxy.status(),
        "webview": webview.status(),
        "lanIp": ip,
        "uiPort": PORT,
        "lang": __import__("i18n").current_lang(),
        "error": last_error,
        **services.status(),
        "archiveRunning": bool(recording),
        "retentionDays": capture.retention_days,
        "archiveDir": str(capture.root),
        "hlsRunning": any((v or {}).get("running") for v in hd_proxy.status().values()),
    }


def apply_service_flags(body: dict) -> dict:
    flags = services.save_flags(body)
    if flags["rtsp"]:
        if not rtsp.running():
            rtsp.start()
    else:
        hd_proxy.stop()
        sd_proxy.stop()
        rtsp.stop()
    if flags["hls"] and rtsp.running():
        start_hls_proxies()
    else:
        hd_proxy.stop()
        sd_proxy.stop()
    services.set_watchdog(flags["watchdog"])
    capture_tick()
    sync_webview()
    return flags


def capture_target(cam: dict) -> tuple[str, str]:
    did = str(cam.get("deviceId"))
    path = cam.get("rtspPath") or f"/{did}"
    return folder_name(path, did), f"rtsp://127.0.0.1:{rtsp.port}{path}/hd"


def still_picture(device_id: str) -> bytes:
    cam = next((c for c in accounts.cameras if str(c.get("deviceId")) == device_id), None)
    if not cam:
        raise RuntimeError("Unknown camera")
    if not rtsp.running():
        raise RuntimeError("RTSP engine is off")
    path = cam.get("rtspPath") or f"/{device_id}"
    return stills.get(device_id, f"rtsp://127.0.0.1:{rtsp.port}{path}/sd")


def capture_tick() -> None:
    """Make the running recorders match manual, continuous and "record all"."""
    targets = {str(c.get("deviceId")): capture_target(c) for c in accounts.cameras}
    capture.sync(targets, services.load_flags()["archive"], rtsp.running())


def capture_loop() -> None:
    # Recorders left over from a killed server (or the old archive_recorder.py).
    kill_pids(pids_matching("archive_recorder.py") + pids_matching(MARKER))
    next_cleanup = 0.0
    while True:
        try:
            capture_tick()
            if time.time() >= next_cleanup:
                next_cleanup = time.time() + 3600
                capture.cleanup()
        except Exception:
            traceback.print_exc()
        time.sleep(10)


def capture_api(action: str, body: dict) -> dict:
    if action == "retention":
        capture.set_retention(body.get("days"))
        capture.cleanup()
        return public_state()
    device_id = str(body.get("deviceId") or "")
    cam = next((c for c in accounts.cameras if c.get("deviceId") == device_id), None)
    if not cam:
        raise RuntimeError("Unknown camera")
    on = bool(body.get("on"))
    if (action == "snapshot" or on) and not rtsp.running():
        raise RuntimeError("RTSP engine is off")
    if action == "snapshot":
        folder, url = capture_target(cam)
        return {"status": "ok", "file": str(capture.snapshot(folder, url))}
    setter = {"record": capture.set_manual, "continuous": capture.set_continuous}[action]
    setter(device_id, on)
    try:
        capture_tick()
    except Exception:
        setter(device_id, not on)
        raise
    return public_state()


def restart_rtsp_engine() -> None:
    hd_proxy.stop()
    sd_proxy.stop()
    rtsp.stop()
    time.sleep(0.4)
    rtsp.start()


def restart_ui_later() -> None:
    from procutil import creationflags, python_exe

    shutting_down.set()
    webview.stop()
    server = Path(__file__).resolve()
    exe = python_exe()
    flags = creationflags()
    if os.name == "nt":
        cmd = f'ping -n 3 127.0.0.1 >nul & "{exe}" -u "{server}"'
    else:
        cmd = f'sleep 2 && "{exe}" -u "{server}"'
    env = os.environ.copy()
    env["PYTHONPATH"] = str(server.parent) + os.pathsep + env.get("PYTHONPATH", "")
    subprocess.Popen(
        cmd,
        shell=True,
        cwd=str(user_data()),
        env=env,
        creationflags=flags,
    )
    capture.stop_all()
    threading.Thread(target=lambda: (time.sleep(0.5), os._exit(0)), daemon=True).start()


def start_hls_proxies() -> None:
    """Nur manuell oder Flag HLS. Autostart aus — Agent nutzt RTSP."""
    cameras = accounts.cameras
    if not rtsp.running() or not cameras:
        return
    for cam, cam_id in zip(cameras, camera_ids(cameras)):
        path = cam.get("rtspPath") or f"/{cam.get('deviceId')}"
        url = f"rtsp://127.0.0.1:{rtsp.port}{path}/hd"
        try:
            hd_proxy.get(cam_id).start(url)
        except Exception as exc:
            set_phase("logged_in", f"HD-Proxy für {cam_id}: {exc}")


def set_phase(phase: str, message: str) -> None:
    with state_lock:
        ui_state["phase"] = phase
        ui_state["message"] = message


def qr_png_bytes() -> bytes:
    """Square QR PNG at fixed pixel size — GUI must not stretch further."""
    if not pending:
        raise RuntimeError("Kein QR-Token")
    payload = pending.qr_payload()
    # box_size picked so final image ≈ 320px after border
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=2,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    # Normalize to fixed size with NEAREST (module edges stay sharp).
    target = 320
    if img.size != (target, target):
        img = img.resize((target, target), Image.Resampling.NEAREST)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def start_qr_flow(region_id: str) -> None:
    """Add an account by QR. Accounts already signed in stay signed in."""
    global pending, ui_region
    login = TuyaClient(DATA)
    login.set_region(region_id)
    login.generate_qr()
    pending, ui_region = login, region_id
    set_phase("waiting", "QR mit Smart Life / Tuya Smart scannen und bestätigen.")
    threading.Thread(target=_poll_worker, args=(login,), daemon=True).start()


def _poll_worker(login: TuyaClient) -> None:
    global pending, last_error
    try:
        while pending is login:
            got = login.wait_login(timeout_s=80, interval_s=1.0, generation=login.generation)
            if pending is not login:
                return
            if got:
                login.save_session()
                pending = None
                set_phase("logged_in", "Login ok. Suche Kameras …")
                refresh_bridge()
                return
            login.generate_qr()
            set_phase("waiting", "QR erneuert — bitte erneut scannen.")
    except Exception as exc:
        last_error = str(exc)
        set_phase("error", str(exc))
        traceback.print_exc()


def stop_bridge() -> None:
    capture.stop_all()
    hd_proxy.stop()
    sd_proxy.stop()
    rtsp.stop()
    webview.stop()


def refresh_bridge() -> None:
    """Rediscover every account and (re)start the engine on the merged list."""
    cams = accounts.refresh()
    note = accounts.discovery.get("note") or ""
    if not cams:
        stop_bridge()
        set_phase("logged_in" if accounts.keys() else "idle", note or t("msg_qr"))
        return
    try:
        restart_rtsp_engine()
        apply_service_flags(services.load_flags())
        set_phase("logged_in", f"{len(cams)} Kamera(s) · RTSP :{rtsp.port}")
        local_ptz.warmup([c.get("deviceId") for c in cams if c.get("deviceId")])
    except Exception as exc:
        set_phase("logged_in", f"{len(cams)} Kamera(s). RTSP: {exc}")


def frigate_yaml(state: dict) -> str:
    lines = ["mqtt:", "  enabled: false", "", "cameras:"]
    if not state["cameras"]:
        lines.append("  # no cameras yet")
        return "\n".join(lines) + "\n"
    for cam in state["cameras"]:
        cid = cam["frigateId"]
        lines += [
            f"  {cid}:",
            "    ffmpeg:",
            "      inputs:",
            f"        - path: {cam['rtspHd']}",
            "          roles: [detect, record]",
            f"        # SD: {cam['rtspSd']}",
            "",
        ]
    return "\n".join(lines)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB), **kwargs)

    def log_message(self, fmt: str, *args) -> None:
        msg = fmt % args
        if "/api/state" in msg:
            return
        try:
            sys.stderr.write("[ui] " + msg + "\n")
        except Exception:
            pass

    def _json(self, code: int, payload) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _text(self, code: int, text: str, ctype: str) -> None:
        raw = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}")

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            html = (WEB / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return
        if path == "/api/state":
            self._json(200, public_state())
            return
        if path == "/api/qr.png":
            if not (pending and pending.token):
                self.send_error(404, "Kein QR")
                return
            png = qr_png_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(png)))
            self.end_headers()
            self.wfile.write(png)
            return
        if path == "/api/still.jpg":
            device_id = parse_qs(urlparse(self.path).query).get("id", [""])[0]
            try:
                jpg = still_picture(device_id)
            except RuntimeError as exc:
                self._json(503, {"error": str(exc)})
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(jpg)))
            self.end_headers()
            self.wfile.write(jpg)
            return
        if path == "/api/frigate.yaml":
            self._text(200, frigate_yaml(public_state()), "text/yaml; charset=utf-8")
            return
        return super().do_GET()

    def do_POST(self) -> None:
        global pending
        path = urlparse(self.path).path
        try:
            body = self._read_json()
            if path in ("/api/capture/snapshot", "/api/capture/record",
                        "/api/capture/continuous", "/api/capture/retention"):
                self._json(200, capture_api(path.rsplit("/", 1)[1], body))
                return

            if path == "/api/ptz/move":
                device_id = body.get("deviceId")
                direction = body.get("direction")
                if not device_id or not direction:
                    self._json(400, {"error": "deviceId and direction required"})
                    return
                try:
                    res = local_ptz.move(str(device_id), str(direction))
                    self._json(200, {"status": "ok", "response": res})
                except Exception as exc:
                    self._json(500, {"error": f"PTZ: {exc}"})
                return

            if path == "/api/cloud/auth":
                # Smart Life reverse-app login (public app secrets, user password once)
                email = (body.get("email") or "").strip()
                password = body.get("password") or ""
                country = str(body.get("countryCode") or "49")
                if not password:
                    self._json(400, {"error": "password required"})
                    return
                if not email:
                    # fall back to session email
                    email = next((a["email"] for a in accounts.summaries() if "@" in a["email"]), "")
                if not email:
                    self._json(400, {"error": "email required"})
                    return
                try:
                    local_ptz.cloud.set_credentials(email, password, country)
                    local_ptz.cloud.login(force=True)
                    self._json(
                        200,
                        {
                            "status": "ok",
                            "cloud": True,
                            "email": email,
                            "hasSid": bool(local_ptz.cloud._sid),
                        },
                    )
                except Exception as exc:
                    self._json(500, {"error": f"Cloud-Auth: {exc}"})
                return

            if path == "/api/qr/start":
                region = body.get("region") or "we"
                start_qr_flow(region)
                self._json(200, public_state())
                return
            if path == "/api/logout":
                pending = None
                capture.manual.clear()
                stop_bridge()
                accounts.remove_all()
                set_phase("idle", "Abgemeldet.")
                self._json(200, public_state())
                return
            if path == "/api/accounts/remove":
                accounts.remove(str(body.get("key") or ""))
                # A device shared with another account can reappear here.
                refresh_bridge()
                self._json(200, public_state())
                return
            if path == "/api/cameras/refresh":
                refresh_bridge()
                self._json(200, public_state())
                return
            if path == "/api/rtsp/start":
                rtsp.start(int(body.get("port") or 8554))
                self._json(200, public_state())
                return
            if path == "/api/rtsp/stop":
                hd_proxy.stop()
                sd_proxy.stop()
                rtsp.stop()
                webview.stop()
                capture.stop_all()
                self._json(200, public_state())
                return
            if path == "/api/hd-proxy/start":
                start_hls_proxies()
                self._json(200, public_state())
                return
            if path == "/api/hd-proxy/stop":
                hd_proxy.stop()
                sd_proxy.stop()
                self._json(200, public_state())
                return
            if path == "/api/flags":
                apply_service_flags(body)
                self._json(200, public_state())
                return
            if path == "/api/lang":
                from i18n import save_lang
                save_lang(str(body.get("lang") or "en"))
                self._json(200, public_state())
                return
            if path == "/api/restart/rtsp":
                restart_rtsp_engine()
                self._json(200, public_state())
                return
            if path == "/api/restart/ui":
                self._json(200, {"ok": True, "restart": "ui"})
                restart_ui_later()
                return
            if path == "/api/restart/all":
                hd_proxy.stop()
                sd_proxy.stop()
                capture.stop_all()
                restart_rtsp_engine()
                self._json(200, public_state())
                restart_ui_later()
                return
            self._json(404, {"error": "unknown"})
        except Exception as exc:
            traceback.print_exc()
            self._json(500, {"error": str(exc)})


def _attach_file_log() -> None:
    log = ROOT / "server_utf8.log"
    try:
        fh = open(log, "a", encoding="utf-8", buffering=1)
    except OSError:
        return
    tty = False
    try:
        tty = bool(sys.stdout) and sys.stdout.isatty()
    except Exception:
        tty = False
    if not tty:
        sys.stdout = fh
        sys.stderr = fh


def main() -> None:
    _attach_file_log()
    WEB.mkdir(parents=True, exist_ok=True)
    # A second server must not get as far as starting an engine or go2rtc.
    httpd = claim_port((HOST, PORT), Handler)
    if httpd is None:
        print(f"Port {PORT} already in use: the bridge is already running.")
        return
    if accounts.keys():
        try:
            # Always discover cameras when sessions are loaded
            refresh_bridge()
        except Exception as exc:
            set_phase("logged_in", f"Sitzung geladen. Kamerasuche: {exc}")

    atexit.register(capture.stop_all)
    threading.Thread(target=capture_loop, daemon=True).start()
    threading.Thread(target=watch_webview, daemon=True).start()
    httpd.server_activate()
    print(f"Tuya-Brücke: http://127.0.0.1:{PORT}  (PTZ=LAN-DP 119)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        hd_proxy.stop()
        sd_proxy.stop()
        rtsp.stop()
        shutting_down.set()
        webview.stop()
        httpd.server_close()


if __name__ == "__main__":
    main()
