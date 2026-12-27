"""Public port in front of go2rtc: only the player files and known cameras pass.

go2rtc's own /api/ws opens whatever URL a client puts in ?src=, and it has no
setting to turn that off, so it listens on loopback and this proxy is the door.
"""
from __future__ import annotations

import os
import socket
import socketserver
import threading
from urllib.parse import parse_qsl, quote, urlsplit

STATIC = ("/stream.html", "/video-stream.js", "/video-rtc.js")
FORWARD = (
    "host",
    "origin",
    "user-agent",
    "upgrade",
    "connection",
    "sec-websocket-key",
    "sec-websocket-version",
    "sec-websocket-extensions",
    "sec-websocket-protocol",
)
MAX_HEAD = 16384
NOT_FOUND = b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"


def _read_head(sock: socket.socket) -> tuple[bytes, bytes]:
    """(head including the blank line, bytes read past it)."""
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk or len(data) + len(chunk) > MAX_HEAD:
            raise OSError("bad request head")
        data += chunk
    end = data.index(b"\r\n\r\n") + 4
    return data[:end], data[end:]


def upstream_request(head: bytes, known: set[str]) -> tuple[bytes, bool] | None:
    """Rebuild the request go2rtc is allowed to see, or None. Flag: websocket."""
    text = head.decode("latin-1")
    bare = text.replace("\r\n", "")
    if "\r" in bare or "\n" in bare:
        return None
    lines = text.split("\r\n")
    parts = lines[0].split(" ")
    if len(parts) != 3 or parts[0] != "GET":
        return None
    url = urlsplit(parts[1])
    headers = {}
    for line in lines[1:]:
        name, sep, value = line.partition(":")
        if sep and name.lower() in FORWARD:
            headers[name.lower()] = value.strip()
    if url.path in STATIC:
        target, ws = url.path, False
        headers = {"host": headers.get("host", ""), "connection": "close"}
    elif url.path == "/api/ws":
        query = parse_qsl(url.query, keep_blank_values=True)
        if len(query) != 1 or query[0][0] != "src" or query[0][1] not in known:
            return None
        target, ws = "/api/ws?src=" + quote(query[0][1], safe=""), True
    else:
        return None
    out = [f"GET {target} HTTP/1.1"] + [f"{k}: {v}" for k, v in headers.items()]
    return ("\r\n".join(out) + "\r\n\r\n").encode("latin-1"), ws


def _pipe(src: socket.socket, dst: socket.socket) -> None:
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    for s in (src, dst):
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class _Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        server: _Server = self.server  # type: ignore[assignment]
        client: socket.socket = self.request
        server.track(client)
        upstream = None
        try:
            client.settimeout(10)
            head, extra = _read_head(client)
            built = upstream_request(head, server.known)
            if built is None:
                client.sendall(NOT_FOUND)
                return
            request, ws = built
            upstream = socket.create_connection(("127.0.0.1", server.backend_port), 10)
            server.track(upstream)
            upstream.sendall(request)
            if not ws:
                _pipe(upstream, client)
                return
            reply, rest = _read_head(upstream)
            client.sendall(reply + rest)
            # Client bytes go through only after the upgrade: before it they
            # could be a second HTTP request on the same connection.
            if reply.split(b" ", 2)[1:2] != [b"101"]:
                return
            client.settimeout(None)
            upstream.settimeout(None)
            if extra:
                upstream.sendall(extra)
            back = threading.Thread(target=_pipe, args=(upstream, client), daemon=True)
            back.start()
            _pipe(client, upstream)
            back.join(5)
        except OSError:
            pass
        finally:
            server.untrack(client)
            if upstream is not None:
                server.untrack(upstream)
                upstream.close()


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR would let us take a port someone else is using.
    allow_reuse_address = os.name != "nt"
    block_on_close = False

    def __init__(self, address, backend_port: int, known: set[str]) -> None:
        self.backend_port = backend_port
        self.known = known
        self._socks: set[socket.socket] = set()
        self._socks_lock = threading.Lock()
        super().__init__(address, _Handler)

    def track(self, sock: socket.socket) -> None:
        with self._socks_lock:
            self._socks.add(sock)

    def untrack(self, sock: socket.socket) -> None:
        with self._socks_lock:
            self._socks.discard(sock)

    def cut_all(self) -> None:
        with self._socks_lock:
            socks = list(self._socks)
        for s in socks:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class FilterProxy:
    def __init__(self, host: str, port: int, backend_port: int, known: set[str]) -> None:
        self.host, self.port, self.backend_port, self.known = host, port, backend_port, set(known)
        self._server: _Server | None = None

    def start(self) -> None:
        """Raises OSError when the port cannot be bound."""
        self._server = _Server((self.host, self.port), self.backend_port, self.known)
        threading.Thread(target=self._server.serve_forever, args=(0.2,), daemon=True).start()

    def stop(self) -> None:
        """Close the port and drop connected viewers."""
        server, self._server = self._server, None
        if server is None:
            return
        server.shutdown()
        server.cut_all()
        server.server_close()
