"""Several Tuya accounts: one session file each, one merged camera registry."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tuya_client import TuyaClient


def merge_cameras(previous: list[dict], found: dict[str, list[dict]]) -> list[dict]:
    """Merge per-account camera lists. RTSP paths are unique and stay stable."""
    before = {c.get("deviceId"): c for c in previous}
    chosen: dict[str, dict] = {}
    for key, cameras in found.items():
        for cam in cameras:
            did = cam.get("deviceId")
            old_owner = (before.get(did) or {}).get("userKey")
            # A shared device is listed once; the account that had it keeps it.
            if did not in chosen or key == old_owner:
                chosen[did] = {**cam, "userKey": key}

    used: set[str] = set()
    pending: list[dict] = []
    for did, cam in chosen.items():
        old = before.get(did) or {}
        path = old.get("rtspPath")
        if path and old.get("deviceName") == cam.get("deviceName") and path not in used:
            cam["rtspPath"] = path
            used.add(path)
        else:
            pending.append(cam)
    for cam in pending:
        base = cam.get("rtspPath") or f"/{cam.get('deviceId')}"
        path, n = base, 2
        while path in used:
            path, n = f"{base}_{n}", n + 1
        cam["rtspPath"] = path
        used.add(path)
    return list(chosen.values())


class AccountManager:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._clients: dict[str, TuyaClient] = {}
        self._errors: dict[str, str] = {}
        self.cameras: list[dict] = []
        self.discovery: dict[str, Any] = {}
        self.reload()

    def _session_path(self, key: str) -> Path:
        return self.data_dir / f"user_{key}.json"

    def _registry_path(self) -> Path:
        return self.data_dir / "cameras.json"

    def reload(self) -> None:
        """Read the session files and the camera registry from disk."""
        with self._lock:
            clients: dict[str, TuyaClient] = {}
            for path in sorted(self.data_dir.glob("user_*.json")):
                client = TuyaClient(self.data_dir)
                if client.load_session(path):
                    clients[path.stem[len("user_") :]] = client
            self._clients = clients
            try:
                registry = json.loads(self._registry_path().read_text(encoding="utf-8"))
                cameras = registry.get("cameras") or []
            except (OSError, ValueError, AttributeError):
                cameras = []
            self.cameras = [c for c in cameras if c.get("userKey") in clients]

    def _save_registry(self) -> None:
        registry = {
            "cameras": self.cameras,
            "lastUpdated": datetime.now(timezone.utc).isoformat(),
        }
        self._registry_path().write_text(
            json.dumps(registry, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def keys(self) -> list[str]:
        return list(self._clients)

    def client(self, key: str) -> TuyaClient:
        return self._clients[key]

    @property
    def region_id(self) -> str:
        for client in self._clients.values():
            return client.region_id
        return "eu"

    def client_for_device(self, device_id: str) -> TuyaClient:
        for cam in self.cameras:
            if cam.get("deviceId") == device_id and cam.get("userKey") in self._clients:
                return self._clients[cam["userKey"]]
        raise RuntimeError("Kein Konto für dieses Gerät")

    def summaries(self) -> list[dict]:
        out = []
        cameras = self.cameras
        for key, client in self._clients.items():
            login = client.login or {}
            out.append(
                {
                    "key": key,
                    "email": client.account_email(),
                    "nickname": login.get("nickname") or "",
                    "region": client.region_id,
                    "cameraCount": sum(1 for c in cameras if c.get("userKey") == key),
                    "error": self._errors.get(key, ""),
                }
            )
        return out

    def refresh(self) -> list[dict]:
        """Discover cameras of every account. A failing account keeps its old list."""
        with self._lock:
            self.reload()
            found: dict[str, list[dict]] = {}
            errors: dict[str, str] = {}
            notes: list[str] = []
            for key, client in self._clients.items():
                old = [c for c in self.cameras if c.get("userKey") == key]
                try:
                    cameras = client.discover_cameras()
                except Exception as exc:
                    errors[key] = str(exc)
                    found[key] = old
                    notes.append(f"{client.account_email()}: {exc}")
                    continue
                if not cameras and client.discovery.get("errors"):
                    errors[key] = "; ".join(client.discovery["errors"][:4])
                    cameras = old
                found[key] = cameras
                notes.append(f"{client.account_email()}: {client.discovery.get('note') or ''}")
                try:
                    client.save_session()
                except Exception as exc:
                    errors[key] = str(exc)
            self.cameras = merge_cameras(self.cameras, found)
            self._errors = errors
            self.discovery = {"note": " | ".join(notes), "cameras": len(self.cameras)}
            self._save_registry()
            return self.cameras

    def remove(self, key: str) -> None:
        with self._lock:
            if key not in self._clients:
                return
            self._session_path(key).unlink(missing_ok=True)
            self._clients = {k: v for k, v in self._clients.items() if k != key}
            self._errors.pop(key, None)
            self.cameras = [c for c in self.cameras if c.get("userKey") != key]
            self._save_registry()

    def remove_all(self) -> None:
        with self._lock:
            for path in self.data_dir.glob("user_*.json"):
                path.unlink(missing_ok=True)
            self._registry_path().unlink(missing_ok=True)
            self._clients = {}
            self._errors = {}
            self.cameras = []
            self.discovery = {}
