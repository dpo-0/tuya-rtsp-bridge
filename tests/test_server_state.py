"""/api/state with two accounts — no network, third-party modules stubbed if absent."""
from __future__ import annotations

import importlib
import os
import sys
import tempfile
import types
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
_TMP = tempfile.mkdtemp()
os.environ["APPDATA"] = os.environ["XDG_DATA_HOME"] = _TMP  # keep real logins untouched

for _name in ("requests", "qrcode", "PIL", "PIL.Image", "tinytuya",
              "cryptography.hazmat.backends", "cryptography.hazmat.primitives",
              "cryptography.hazmat.primitives.asymmetric"):
    try:
        importlib.import_module(_name)
    except ImportError:
        sys.modules[_name] = MagicMock()

import server  # noqa: E402


def test_state_lists_both_accounts() -> None:
    a, b = "eu-central_a_at_x_com", "eu-central_b_at_x_com"
    server.accounts.summaries = lambda: [
        {"key": a, "email": "a@x.com", "nickname": "A"},
        {"key": b, "email": "b@x.com", "nickname": "B"},
    ]
    server.accounts.cameras = [
        {"userKey": a, "deviceId": "1", "deviceName": "Teras", "rtspPath": "/Teras"},
        {"userKey": b, "deviceId": "2", "deviceName": "Teras", "rtspPath": "/Teras_2"},
    ]
    state = server.public_state()
    assert state["loggedIn"] and len(state["accounts"]) == 2
    assert [c["account"] for c in state["cameras"]] == ["a@x.com", "b@x.com"]
    assert [c["frigateId"] for c in state["cameras"]] == ["Teras", "Teras_2"]
    assert state["cameras"][1]["rtspHd"].endswith("/Teras_2/hd")
    assert state["hasQr"] is False and state["pollCount"] == 0
    assert "Teras_2:" in server.frigate_yaml(state)


if __name__ == "__main__":
    test_state_lists_both_accounts()
    print("server state ok")
