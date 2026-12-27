"""Multi-account merging — no network."""
from __future__ import annotations

import json
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

try:
    import requests  # noqa: F401
except ImportError:  # bare interpreter: nothing here touches the network
    sys.modules["requests"] = types.SimpleNamespace(Session=lambda: types.SimpleNamespace(cookies=_Jar()))


class _Jar(list):
    def set(self, *args, **kwargs) -> None:
        pass


from accounts import AccountManager, merge_cameras  # noqa: E402
from tuya_client import TuyaClient  # noqa: E402

A = "eu-central_a_at_x_com"
B = "eu-central_b_at_x_com"


def cam(key: str, did: str, name: str, path: str | None = None) -> dict:
    return {"userKey": key, "deviceId": did, "deviceName": name, "rtspPath": path or f"/{name}"}


def write_user(data: Path, key: str, email: str) -> None:
    session = {
        "region": "eu-central",
        "email": email,
        "userKey": key,
        "sessionData": {
            "serverHost": "protect-eu.ismartlife.me",
            "loginResult": {"email": email, "nickname": email[0].upper()},
            "cookies": [],
        },
    }
    (data / f"user_{key}.json").write_text(json.dumps(session), encoding="utf-8")


def paths(cameras: list[dict]) -> dict[str, str]:
    return {c["deviceId"]: c["rtspPath"] for c in cameras}


def test_duplicate_names_get_suffix() -> None:
    out = merge_cameras([], {A: [cam(A, "1", "Teras")], B: [cam(B, "2", "Teras"), cam(B, "3", "Teras")]})
    assert paths(out) == {"1": "/Teras", "2": "/Teras_2", "3": "/Teras_3"}


def test_existing_path_is_stable() -> None:
    previous = [cam(B, "2", "Teras")]
    out = merge_cameras(previous, {A: [cam(A, "1", "Teras")], B: [cam(B, "2", "Teras")]})
    assert paths(out) == {"1": "/Teras_2", "2": "/Teras"}


def test_renamed_camera_takes_new_path() -> None:
    out = merge_cameras([cam(A, "1", "Lama")], {A: [cam(A, "1", "Baru")]})
    assert paths(out) == {"1": "/Baru"}


def test_shared_device_appears_once() -> None:
    previous = [cam(B, "1", "Teras")]
    out = merge_cameras(previous, {A: [cam(A, "1", "Teras")], B: [cam(B, "1", "Teras")]})
    assert [(c["deviceId"], c["userKey"]) for c in out] == [("1", B)]


def test_refresh_keeps_cameras_of_failing_account() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp)
        write_user(data, A, "a@x.com")
        write_user(data, B, "b@x.com")
        (data / "cameras.json").write_text(json.dumps({"cameras": [cam(B, "2", "Garasi")]}), encoding="utf-8")
        manager = AccountManager(data)

        def fake(self: TuyaClient) -> list[dict]:
            if self.account_email() == "b@x.com":
                raise RuntimeError("USER_SESSION_INVALID")
            return [cam(A, "1", "Teras")]

        original = TuyaClient.discover_cameras
        TuyaClient.discover_cameras = fake
        try:
            out = manager.refresh()
        finally:
            TuyaClient.discover_cameras = original
        assert paths(out) == {"1": "/Teras", "2": "/Garasi"}
        errors = {s["key"]: s["error"] for s in manager.summaries()}
        assert errors[A] == "" and "USER_SESSION_INVALID" in errors[B]
        saved = json.loads((data / "cameras.json").read_text(encoding="utf-8"))
        assert paths(saved["cameras"]) == paths(out)


def test_remove_account() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp)
        write_user(data, A, "a@x.com")
        write_user(data, B, "b@x.com")
        (data / "cameras.json").write_text(
            json.dumps({"cameras": [cam(A, "1", "Teras"), cam(B, "2", "Garasi")]}), encoding="utf-8"
        )
        manager = AccountManager(data)
        assert manager.keys() == [A, B]
        assert manager.client_for_device("2").account_email() == "b@x.com"
        manager.remove(A)
        assert manager.keys() == [B]
        assert paths(manager.cameras) == {"2": "/Garasi"}
        manager.remove("../../etc")  # unknown key is ignored
        manager.remove_all()
        assert manager.keys() == [] and manager.cameras == []
        assert not list(data.glob("user_*.json"))


def test_broken_session_file_is_skipped() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp)
        write_user(data, A, "a@x.com")
        (data / "user_broken.json").write_text("{not json", encoding="utf-8")
        assert AccountManager(data).keys() == [A]


def test_relogin_only_for_matching_account() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp)
        write_user(data, A, "a@x.com")
        write_user(data, B, "b@x.com")
        (data / "cloud_auth.json").write_text(
            json.dumps({"email": "A@X.com", "password": "test-only"}), encoding="utf-8"
        )
        manager = AccountManager(data)
        calls: list[str] = []
        original = TuyaClient.password_login
        TuyaClient.password_login = lambda self, email, password, country="49": calls.append(self.account_email())
        try:
            assert not manager.client(B)._try_password_relogin()
            assert manager.client(A)._try_password_relogin()
        finally:
            TuyaClient.password_login = original
        assert calls == ["a@x.com"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("accounts ok")
