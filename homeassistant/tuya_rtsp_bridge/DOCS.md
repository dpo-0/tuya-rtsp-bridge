# Tuya RTSP Bridge (Home Assistant add-on)

Turns Smart Life / Tuya cameras into RTSP for Frigate, go2rtc, Agent DVR.

## Install

1. **Settings → Add-ons → Add-on store → ⋮ → Repositories**
2. Add: `https://github.com/DanEng1982/tuya-rtsp-bridge`
3. **Check for updates**
4. Install **Tuya RTSP Bridge** → **Start**
5. Open `http://HOME-IP:8787` → **Create QR** → scan and confirm in Smart Life

RTSP URL:

```
rtsp://HOME-IP:8554/Camera_Name/hd
```

## Live view in the browser

Turn on **Live view (browser)** in the web UI, then **Copy embed** and paste the iframe into your page. No password: anyone on your network can watch. It uses ports `1984` and `8555`; if another go2rtc already has them, set `go2rtcPort` / `go2rtcWebrtcPort` in `/config/tuya-rtsp-bridge/config.json`.

## Update (empty camera list)

**Restart is not enough.** On the add-on page:

1. **Stop**
2. **Rebuild** (or Uninstall + Install)
3. Version must be **1.2.6** or newer
4. **Start** → Sign out → Create QR → confirm → **Refresh cameras**

Do not paste login JSON into GitHub issues.

## Notes

- Needs `host_network` (already on) for camera video on the LAN
- Do not also run the official Tuya cloud integration on the same cameras
