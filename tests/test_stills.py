"""Still pictures for the web UI. Plain script, no pytest."""
from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from stills import MAX_AGE, Stills  # noqa: E402


def make(outputs: list, clock=lambda: 0.0):
    calls: list = []

    def run(args, **kwargs):
        calls.append(args)
        out = outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return SimpleNamespace(stdout=out)

    return Stills(lambda: "ffmpeg", run=run, clock=clock), calls


def fails(fn) -> bool:
    try:
        fn()
    except RuntimeError:
        return True
    return False


def test_picture_is_cached_until_old() -> None:
    now = [0.0]
    stills, calls = make([b"one", b"two"], clock=lambda: now[0])
    assert stills.get("cam", "rtsp://x/sd") == b"one"
    assert stills.get("cam", "rtsp://x/sd") == b"one"
    assert len(calls) == 1 and "rtsp://x/sd" in calls[0] and calls[0][-1] == "pipe:1"
    now[0] = MAX_AGE + 1
    assert stills.get("cam", "rtsp://x/sd") == b"two"


def test_failures_are_not_cached() -> None:
    stills, _ = make([b"", subprocess.TimeoutExpired("ffmpeg", 1), b"ok"])
    assert fails(lambda: stills.get("cam", "u"))
    assert fails(lambda: stills.get("cam", "u"))
    assert stills.get("cam", "u") == b"ok"


def test_no_ffmpeg() -> None:
    assert fails(lambda: Stills(lambda: None).get("cam", "u"))


def test_one_camera_is_opened_at_a_time() -> None:
    running, most = [0], [0]

    def run(args, **kwargs):
        running[0] += 1
        most[0] = max(most[0], running[0])
        time.sleep(0.05)
        running[0] -= 1
        return SimpleNamespace(stdout=b"x")

    stills = Stills(lambda: "ffmpeg", run=run)
    threads = [threading.Thread(target=stills.get, args=(str(i), "u")) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert most[0] == 1


def main() -> None:
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_")]
    for _name, fn in tests:
        fn()
    print(f"stills ok ({len(tests)} tests)")


if __name__ == "__main__":
    main()
