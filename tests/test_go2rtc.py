"""go2rtc config, process manager and filtering proxy. Plain script, no pytest."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from go2rtc_manager import build_config, load_ports, unique_ids  # noqa: E402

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
    assert '"Depan": "rtsp://127.0.0.1:8554/Depan/sd"' in y
    assert '"Depan_2_hd": "rtsp://127.0.0.1:8554/abc123/hd"' in y
    assert 'rtsp:\n  listen: ""' in y
    assert "exec" not in y and "echo" not in y


def test_config_odd_path_and_ports() -> None:
    cams = [{"frigateId": "a", "rtspPath": 'Kamar: "Anak" 子'}]
    y = build_config(cams, rtsp_port=9000, api_port=2000, webrtc_port=2001)
    line = next(l for l in y.splitlines() if l.strip().startswith('"a":'))
    assert json.loads(line.split(": ", 1)[1]) == 'rtsp://127.0.0.1:9000/Kamar: "Anak" 子/sd'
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


def main() -> None:
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_")]
    for _name, fn in tests:
        fn()
    print(f"go2rtc ok ({len(tests)} tests)")


if __name__ == "__main__":
    main()
