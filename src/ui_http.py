"""The UI's HTTP server: one per port."""
from __future__ import annotations

import os
from http.server import ThreadingHTTPServer


class UiServer(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second server share a port that is in use.
    # Elsewhere it only skips TIME_WAIT, which a restart needs.
    allow_reuse_address = os.name != "nt"


def claim_port(address: tuple, handler) -> UiServer | None:
    """Bind before anything else is started; None when another server has the port.

    The caller calls server_activate() once it is ready to answer.
    """
    httpd = UiServer(address, handler, bind_and_activate=False)
    try:
        httpd.server_bind()
        if os.name != "nt":
            httpd.server_activate()  # with SO_REUSEADDR only a listener holds the port
    except OSError:
        httpd.server_close()
        return None
    return httpd
