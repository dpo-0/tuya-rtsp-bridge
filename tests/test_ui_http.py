"""Only one UI server per port. Plain script, no pytest."""
from __future__ import annotations

import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ui_http import claim_port  # noqa: E402


class Ok(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args) -> None:
        pass


def test_second_server_is_refused_while_first_is_still_starting() -> None:
    first = claim_port(("0.0.0.0", 0), Ok)
    assert first is not None
    try:
        assert claim_port(("0.0.0.0", first.server_address[1]), Ok) is None
        first.server_activate()
        assert claim_port(("0.0.0.0", first.server_address[1]), Ok) is None
    finally:
        first.server_close()


def test_port_can_be_claimed_again_after_a_restart() -> None:
    first = claim_port(("0.0.0.0", 0), Ok)
    assert first is not None
    port = first.server_address[1]
    first.server_activate()
    threading.Thread(target=first.serve_forever, daemon=True).start()
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(b"GET / HTTP/1.0\r\n\r\n")
        while s.recv(1024):  # read until the server closes first
            pass
    first.shutdown()
    first.server_close()
    again = claim_port(("0.0.0.0", port), Ok)
    assert again is not None
    again.server_close()


def main() -> None:
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_")]
    for _name, fn in tests:
        fn()
    print(f"ui_http ok ({len(tests)} tests)")


if __name__ == "__main__":
    main()
