# Snapshot and Recording Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline).

**Goal:** Per-camera snapshot, manual and continuous recording, optional retention.

**Architecture:** `src/recorder.py` owns every ffmpeg capture process; `server.py` reconciles it every
10 s and exposes `/api/capture/*`. `archive_recorder.py` is removed.

**Spec:** docs/superpowers/specs/2026-12-27-snapshot-rekam-design.md

## Global Constraints
Stream copy (no transcode), `.ts` 300 s segments, retention default 0, strings in 18 languages,
tests run as plain `python tests/<file>.py`, no commits.

## Review Focus
- One camera wanted for two reasons still has one ffmpeg.
- Retention 0 deletes nothing; other file types are never deleted.
- A camera name cannot escape the archive folder or break ffmpeg's `%` pattern.
- Engine off: nothing is spawned.
- Removed camera stops recording.

### Task 1: `src/recorder.py`, `tests/test_recorder.py`
**Produces:** `folder_name(rtsp_path, device_id) -> str`;
`CaptureManager(root, settings, ffmpeg, popen, run)` with `manual`, `continuous`, `retention_days`,
`set_manual(id, on)`, `set_continuous(id, on)`, `set_retention(days)`,
`sync(targets: dict[str, tuple[str, str]], record_all, available)`, `recording() -> set[str]`,
`snapshot(folder, url) -> Path`, `cleanup(now=None) -> int`, `stop_all()`.
- [ ] Failing tests for the Review Focus lines, then implement.

### Task 2: server, services, desktop, web, i18n
**Produces:** POST `/api/capture/snapshot {deviceId}`, `/record {deviceId,on}`,
`/continuous {deviceId,on}`, `/retention {days}`; camera fields `recording`, `manual`, `continuous`;
state fields `retentionDays`, `archiveDir`.

### Task 3: real ffmpeg check against a generated test source, browser and desktop check.
