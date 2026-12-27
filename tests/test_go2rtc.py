"""go2rtc config, process manager and filtering proxy. Plain script, no pytest."""
from __future__ import annotations

import json
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import go2rtc_manager as gm  # noqa: E402
from go2rtc_manager import Go2rtcManager, build_config, load_ports, unique_ids  # noqa: E402
from go2rtc_proxy import FilterProxy  # noqa: E402

CAMS = [
    {"frigateId": "Depan", "rtspPath": "/Depan"},
    {"frigateId": "Depan", "rtspPath": "/abc123"},
]


def test_unique_ids() -> None:
    assert unique_ids(CAMS) == ["Depan", "Depan_2"]
    clash = [{"frigateId": i} for i in ("a", "a_2", "a", "a_hd")]
    ids = unique_ids(clash)
    names = ids + [f"{i}_hd" for i in ids]
    assert len(set(names)) == len(names), names


def test_config() -> None:
    y = build_config(CAMS, api_port=2345)
    assert "modules: [api, ws, rtsp, webrtc, mse, mp4]" in y
    assert "allow_paths: [/, /api/ws]" in y
    assert 'listen: "127.0.0.1:2345"' in y
    assert '"Depan": "rtsp://127.0.0.1:8554/Depan/sd#timeout=30"' in y
    assert '"Depan_2_hd": "rtsp://127.0.0.1:8554/abc123/hd#timeout=30"' in y
    assert 'rtsp:\n  listen: ""' in y
    assert "exec" not in y and "echo" not in y


def test_config_odd_path_and_ports() -> None:
    cams = [{"frigateId": "a", "rtspPath": 'Kamar: "Anak" 子'}]
    y = build_config(cams, rtsp_port=9000, api_port=2000, webrtc_port=2001)
    line = next(l for l in y.splitlines() if l.strip().startswith('"a":'))
    assert json.loads(line.split(": ", 1)[1]) == "rtsp://127.0.0.1:9000/Kamar%3A%20%22Anak%22%20%E5%AD%90/sd#timeout=30"
    assert 'listen: ":2001"' in y


def test_load_ports() -> None:
    with tempfile.TemporaryDirectory() as d:
        cfg = Path(d) / "c.json"
        assert load_ports(cfg) == (1984, 8555)
        for text in ("{rusak", "[]", '{"go2rtcPort": "x", "go2rtcWebrtcPort": 70000}', '{"go2rtcPort": true}'):
            cfg.write_text(text, encoding="utf-8")
            assert load_ports(cfg) == (1984, 8555), text
        cfg.write_text('{"go2rtcPort": 3000, "go2rtcWebrtcPort": 3001}', encoding="utf-8")
        assert load_ports(cfg) == (3000, 3001)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Backend:
    """Stands in for go2rtc: records what reaches it, answers, echoes after 101."""

    def __init__(self, status: str = "101 Switching Protocols") -> None:
        self.status = status
        self.seen: list[bytes] = []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            conn.settimeout(2)
            try:
                self.seen.append(conn.recv(8192))
                conn.sendall(f"HTTP/1.1 {self.status}\r\nContent-Length: 0\r\n\r\n".encode())
                while True:
                    data = conn.recv(8192)
                    if not data:
                        break
                    self.seen.append(data)
                    conn.sendall(data)
            except OSError:
                pass
            conn.close()


def talk(port: int, request: bytes, extra: bytes = b"") -> bytes:
    with socket.create_connection(("127.0.0.1", port), 3) as c:
        c.settimeout(3)
        c.sendall(request)
        out = c.recv(8192)
        if extra:
            try:
                c.sendall(extra)
                out += c.recv(8192)
            except OSError:
                pass
        return out


def get(target: str, headers: str = "Host: h\r\n") -> bytes:
    return f"GET {target} HTTP/1.1\r\n{headers}\r\n".encode()


WS = "Host: h\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"


def with_proxy(backend: Backend, fn) -> None:
    proxy = FilterProxy("127.0.0.1", free_port(), backend.port, {"a", "a_hd"})
    proxy.start()
    try:
        fn(proxy.port)
    finally:
        proxy.stop()
        backend.sock.close()


def test_proxy_blocks_everything_but_known_cameras() -> None:
    backend = Backend()

    def run(port: int) -> None:
        for target in (
            "/api/ws?src=rtsp://10.0.0.1/x",
            "/api/ws?src=webrtc%3Ahttp%3A%2F%2F10.0.0.1",
            "/api/ws?src=a&src=rtsp://10.0.0.1/x",
            "/api/ws?src=a&name=b",
            "/api/ws?dst=a",
            "/api/ws?src=a;src=rtsp://x",
            "/api/ws",
            "/api/streams",
            "/api/config",
            "/index.html",
        ):
            assert talk(port, get(target, WS)).startswith(b"HTTP/1.1 404"), target
        assert talk(port, b"POST /api/ws?src=a HTTP/1.1\r\nHost: h\r\n\r\n").startswith(b"HTTP/1.1 404")
        smuggle = get("/stream.html", "Host: h\nX: 1\r\n")
        assert talk(port, smuggle).startswith(b"HTTP/1.1 404")
        assert backend.seen == []

    with_proxy(backend, run)


def test_proxy_forwards_player_and_socket() -> None:
    backend = Backend()

    def run(port: int) -> None:
        reply = talk(port, get("/api/ws?src=a_hd", WS + "Origin: http://h\r\nCookie: c=1\r\n"), b"ping")
        assert reply.startswith(b"HTTP/1.1 101") and reply.endswith(b"ping"), reply
        head = backend.seen[0]
        assert head.startswith(b"GET /api/ws?src=a_hd HTTP/1.1\r\n")
        assert b"origin: http://h" in head and b"cookie" not in head.lower()

    with_proxy(backend, run)


def test_proxy_never_forwards_a_second_request() -> None:
    for status, target in (("200 OK", "/stream.html?src=a"), ("403 Forbidden", "/api/ws?src=a")):
        backend = Backend(status)

        def run(port: int) -> None:
            talk(port, get(target, WS) + get("/api/streams"), get("/api/config"))
            time.sleep(0.2)
            assert len(backend.seen) == 1, backend.seen
            assert b"/api/streams" not in backend.seen[0]

        with_proxy(backend, run)


class FakeProc:
    def __init__(self, code=None) -> None:
        self.code = code
        self.stdout: list[str] = []

    def poll(self):
        return self.code

    def terminate(self) -> None:
        self.code = 0

    def wait(self, timeout=None) -> int:
        return 0

    kill = terminate


def manager_env(fn, *, code=None, exe=True, public=None, webrtc=None) -> None:
    started: list[float] = []
    killed: list[list[int]] = []
    now = [0.0]
    needles: list[str] = []
    old = gm.subprocess.Popen, gm.pids_matching, gm.kill_pids

    def popen(cmd, **_kw):
        started.append(now[0])
        return FakeProc(code)

    gm.subprocess.Popen = popen
    gm.pids_matching = lambda n: needles.append(n) or [4321]
    gm.kill_pids = lambda pids: killed.append(pids)
    try:
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "config.json"
            ports = {"go2rtcPort": public or free_port()}
            ports["go2rtcWebrtcPort"] = ports["go2rtcPort"] if webrtc == "same" else webrtc or free_port()
            cfg.write_text(json.dumps(ports), encoding="utf-8")
            binary = Path(d) / "go2rtc"
            m = Go2rtcManager(Path(d), exe=lambda: binary if exe else None, clock=lambda: now[0], config_file=cfg)
            try:
                fn(m, started, killed, needles, now)
            finally:
                m.stop()
    finally:
        gm.subprocess.Popen, gm.pids_matching, gm.kill_pids = old


ONE = CAMS[:1]


def test_disabled_never_starts() -> None:
    def run(m, started, killed, needles, now) -> None:
        m.sync(ONE, 8554, False)
        m.sync([], 8554, True)
        assert started == [] and m.status()["error"] == ""

    manager_env(run)


def test_missing_binary() -> None:
    def run(m, started, killed, needles, now) -> None:
        m.sync(ONE, 8554, True)
        assert started == [] and "not found" in m.status()["error"]

    manager_env(run, exe=False)


def test_port_busy() -> None:
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        busy = other.getsockname()[1]

        def run(m, started, killed, needles, now) -> None:
            m.sync(ONE, 8554, True)
            assert started == [] and str(busy) in m.status()["error"]
            assert killed == [[4321]]
            assert needles[0].endswith("tuya-bridge-go2rtc.yaml")

        manager_env(run, public=busy)


def test_idempotent_and_restart_on_change() -> None:
    def run(m, started, killed, needles, now) -> None:
        m.sync(ONE, 8554, True)
        m.sync(ONE, 8554, True)
        assert len(started) == 1 and m.status()["running"]
        m.sync(CAMS, 8554, True)
        assert len(started) == 2
        m.sync(CAMS, 8554, False)
        assert not m.status()["running"]

    manager_env(run)


def test_backoff() -> None:
    def run(m, started, killed, needles, now) -> None:
        for t in (0.0, 1.0, 5.0, 6.0, 15.0):
            now[0] = t
            m.sync(ONE, 8554, True)
        assert started == [0.0, 5.0, 15.0], started
        assert m.status()["error"]

    manager_env(run, code=1)


def test_status_does_not_wait_for_a_slow_start() -> None:
    def run(m, started, killed, needles, now) -> None:
        entered, release = threading.Event(), threading.Event()
        gm.pids_matching = lambda n: (entered.set(), release.wait(5), [])[2]
        worker = threading.Thread(target=m.sync, args=(ONE, 8554, True))
        worker.start()
        assert entered.wait(2)
        t0 = time.monotonic()
        m.status()
        waited = time.monotonic() - t0
        release.set()
        worker.join()
        assert waited < 1, waited

    manager_env(run)


def test_bundle_rejects_wrong_download() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging" / "windows"))
    import build_bundle as bb

    old = bb.CACHE, bb.BIN
    with tempfile.TemporaryDirectory() as d:
        bb.CACHE, bb.BIN = Path(d), Path(d) / "bin"
        junk = bb.CACHE / f"go2rtc_win64-{bb.GO2RTC_VER}.zip"
        junk.write_bytes(b"x" * 1_100_000)
        try:
            bb.stage_go2rtc()
        except SystemExit as exc:
            assert "SHA-256" in str(exc), exc
        else:
            raise AssertionError("tampered zip accepted")
        finally:
            bb.CACHE, bb.BIN = old
        assert not junk.exists() and not (Path(d) / "bin" / "go2rtc.exe").exists()


def test_corrupt_or_bom_config_json() -> None:
    import i18n

    old = i18n.config_path
    with tempfile.TemporaryDirectory() as d:
        cfg = Path(d) / "config.json"
        i18n.config_path = lambda: cfg
        try:
            for raw in (b"[]", b'"x"', b"{rusak", '{"lang": "de"}'.encode("utf-16"), b"\xe9"):
                cfg.write_bytes(raw)
                assert i18n.load_lang() == "en", raw
                i18n.save_lang("id")
                assert json.loads(cfg.read_text(encoding="utf-8")) == {"lang": "id"}, raw
            cfg.write_bytes(b'\xef\xbb\xbf{"lang": "de", "go2rtcPort": 3000}')
            assert load_ports(cfg) == (3000, 8555)
            assert i18n.load_lang() == "de"
            i18n.save_lang("id")
            assert load_ports(cfg) == (3000, 8555)
        finally:
            i18n.config_path = old


def test_url_special_characters_are_encoded() -> None:
    y = build_config([{"frigateId": "a", "rtspPath": "/Cam_#2?%"}])
    assert '"rtsp://127.0.0.1:8554/Cam_%232%3F%25/sd#timeout=30"' in y


def test_webrtc_port_busy_or_equal() -> None:
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        busy = other.getsockname()[1]

        def run(m, started, killed, needles, now) -> None:
            m.sync(ONE, 8554, True)
            assert started == [] and str(busy) in m.status()["error"], m.status()

        manager_env(run, webrtc=busy)

    def same(m, started, killed, needles, now) -> None:
        m.sync(ONE, 8554, True)
        assert started == [] and "go2rtcWebrtcPort" in m.status()["error"], m.status()

    manager_env(same, webrtc="same")


def test_each_start_takes_a_new_internal_port() -> None:
    handed = iter(range(40001, 40010))
    old = gm._free_port

    def run(m, started, killed, needles, now) -> None:
        cfg = m.data_dir / gm.CONFIG_NAME
        m.sync(ONE, 8554, True)
        m.sync(ONE, 8554, True)
        assert len(started) == 1 and "127.0.0.1:40001" in cfg.read_text(encoding="utf-8")
        m.sync(ONE, 8554, False)
        m.sync(ONE, 8554, True)
        assert len(started) == 2 and "127.0.0.1:40002" in cfg.read_text(encoding="utf-8")

    gm._free_port = lambda: next(handed)
    try:
        manager_env(run)
    finally:
        gm._free_port = old


def test_webview_flag_defaults_off() -> None:
    import services

    assert services.DEFAULTS["webview"] is False


def main() -> None:
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_")]
    for _name, fn in tests:
        fn()
    print(f"go2rtc ok ({len(tests)} tests)")


if __name__ == "__main__":
    main()
