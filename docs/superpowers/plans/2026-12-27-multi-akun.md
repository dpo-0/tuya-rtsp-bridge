# Multi Account Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline). Steps use checkbox syntax.

**Goal:** Several Tuya accounts signed in at once, all cameras on one RTSP engine.

**Architecture:** One `TuyaClient` per `user_<key>.json`; new `src/accounts.py` merges their cameras into
`cameras.json`. The Go engine already resolves the user per camera and is not changed.

**Spec:** docs/superpowers/specs/2026-12-27-multi-akun-design.md

## Global Constraints
- Existing RTSP paths do not change. Duplicate names get `_2`, `_3`.
- New UI strings exist in all 18 languages (`tests/test_i18n.py`).
- Tests run as plain `python tests/<file>.py`, no network.
- No commits unless the user asks.

## Review Focus
- Refresh while one account's session is expired: its cameras stay.
- Password auto-relogin must never replace account B's session with account A's.
- Removing the last account stops the engine and empties the list.
- A broken `user_*.json` is skipped, not fatal.
- Two cameras named the same in different accounts.

### Task 1: Account storage (`src/accounts.py`, `src/tuya_client.py`, `tests/test_accounts.py`)
**Produces:** `merge_cameras(previous, found: dict[str, list]) -> list[dict]`;
`AccountManager(data_dir)` with `keys()`, `client(key)`, `summaries()`, `cameras`, `discovery`,
`refresh() -> list[dict]`, `remove(key)`, `remove_all()`, `client_for_device(device_id)`;
`TuyaClient.load_session(path) -> bool`, `TuyaClient.account_email()`.
- [ ] Tests: unique paths, stable paths, dedupe by deviceId, failed account keeps cameras, remove, broken file, relogin guard.
- [ ] Run, see them fail. Implement. Run, see them pass.

### Task 2: Server, PTZ, desktop, web (`server.py`, `local_ptz.py`, `gui.py`, `i18n.py`, `web/index.html`)
**Consumes:** Task 1. **Produces:** `/api/state.accounts`, `POST /api/accounts/remove {key}`,
camera fields `account`; `/api/logout` removes all.
- [ ] Test: `public_state` with two accounts (distinct `frigateId`, `account` label).
- [ ] QR login uses a fresh pending client; UI account list with remove buttons.
- [ ] `py_compile`, all tests.
