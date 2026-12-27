"""Capture manager — fake ffmpeg processes, no network."""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from recorder import CaptureManager, folder_name  # noqa: E402


class Stdin:
    def __init__(self, proc) -> None:
        self.proc = proc

    def write(self, data: bytes) -> None:
        self.proc.got += data

    def close(self) -> None:
        self.proc.dead = True  # ffmpeg exits after "q"


class Proc:
    def __init__(self, args, **kwargs) -> None:
        self.args, self.dead, self.got = args, False, b""
        self.stdin = Stdin(self)

    def poll(self):
        return 0 if self.dead else None

    def terminate(self) -> None:
        self.dead = True

    kill = terminate

    def wait(self, timeout=None) -> int:
        return 0


def make(root: Path, run=None):
    spawned: list[Proc] = []

    def popen(args, **kwargs):
        spawned.append(Proc(args))
        return spawned[-1]

    manager = CaptureManager(root / "archive", root / "capture.json", lambda: "ffmpeg", popen, run)
    return manager, spawned


TARGETS = {"1": ("Teras", "rtsp://x/Teras/hd"), "2": ("Garasi", "rtsp://x/Garasi/hd")}


def test_one_process_per_camera() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        m, spawned = make(Path(tmp))
        m.set_manual("1", True)
        m.set_continuous("1", True)
        m.sync(TARGETS, record_all=True, available=True)
        m.sync(TARGETS, record_all=True, available=True)
        assert m.recording() == {"1", "2"} and len(spawned) == 2
        m.sync(TARGETS, record_all=False, available=True)
        assert m.recording() == {"1"}
        m.set_manual("1", False)
        m.sync(TARGETS, False, True)
        assert m.recording() == {"1"}  # still continuous
        m.set_continuous("1", False)
        m.sync(TARGETS, False, True)
        assert m.recording() == set()


def test_engine_off_and_removed_camera() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        m, spawned = make(Path(tmp))
        m.set_manual("1", True)
        m.sync(TARGETS, False, available=False)
        assert not spawned
        m.sync(TARGETS, False, True)
        m.sync({}, False, True)
        assert m.recording() == set() and spawned[0].dead


def test_dead_process_is_restarted() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        m, spawned = make(Path(tmp))
        m.set_manual("1", True)
        m.sync(TARGETS, False, True)
        spawned[0].dead = True
        assert m.recording() == set()
        m.sync(TARGETS, False, True)
        assert m.recording() == {"1"} and len(spawned) == 2
        m.stop_all()
        assert m.recording() == set()


def test_stop_lets_ffmpeg_finish_the_file() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        m, spawned = make(Path(tmp))
        m.set_manual("1", True)
        m.sync(TARGETS, False, True)
        m.stop_all()
        assert spawned[0].got == b"q"
        assert "-nostdin" not in spawned[0].args
        assert "flush_packets=1" in spawned[0].args


def test_settings_survive_restart_but_manual_does_not() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        m, _ = make(Path(tmp))
        assert m.retention_days == 0
        m.set_manual("1", True)
        m.set_continuous("2", True)
        m.set_retention(7)
        again, _ = make(Path(tmp))
        assert again.continuous == {"2"} and again.retention_days == 7 and again.manual == set()


def test_retention() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        m, _ = make(Path(tmp))
        cam = Path(tmp) / "archive" / "Teras"
        cam.mkdir(parents=True)
        old = time.time() - 10 * 86400
        for name in ("a.ts", "b.jpg", "keep.txt", "new.ts"):
            (cam / name).write_bytes(b"x")
            if name != "new.ts":
                os.utime(cam / name, (old, old))
        assert m.cleanup() == 0
        m.set_retention(7)
        assert m.cleanup() == 2
        assert sorted(p.name for p in cam.iterdir()) == ["keep.txt", "new.ts"]
        for bad in (-1, 99999, "abc"):
            try:
                m.set_retention(bad)
            except ValueError:
                continue
            raise AssertionError(f"accepted {bad!r}")


def test_folder_name_is_safe() -> None:
    assert folder_name("/Teras_2", "id") == "Teras_2"
    assert folder_name("/..", "id") == "id"
    assert folder_name('/a:b*c?%d', "id") == "a_b_c__d"
    assert folder_name("/..\\..\\x", "id") == "_.._x"


def test_snapshot() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        def run(args, **kwargs):
            Path(args[-1]).write_bytes(b"jpg")

        m, _ = make(Path(tmp), run)
        out = m.snapshot("Teras", "rtsp://x/Teras/hd")
        assert out.parent == Path(tmp) / "archive" / "Teras" and out.suffix == ".jpg"
        m2, _ = make(Path(tmp) / "b", lambda args, **kwargs: None)  # ffmpeg wrote nothing
        try:
            m2.snapshot("Teras", "rtsp://x/Teras/hd")
        except RuntimeError:
            return
        raise AssertionError("missing file not reported")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("recorder ok")
