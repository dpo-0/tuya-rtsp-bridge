# go2rtc Live View Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Kamera bisa di-embed ke halaman web lain lewat iframe, dengan go2rtc yang dijalankan aplikasi.

**Architecture:** Modul baru `src/go2rtc_manager.py` membuat konfigurasi dan mengelola proses go2rtc. Server memanggil satu fungsi idempoten `sync()` secara berkala, yang mencocokkan proses dengan keadaan saat ini (flag, engine, daftar kamera). go2rtc membaca dari engine RTSP yang tidak diubah.

**Tech Stack:** Python (stdlib saja untuk modul baru), go2rtc v1.11.0, HTML/JS tanpa framework, Tkinter.

**Spec:** `docs/superpowers/specs/2026-12-27-go2rtc-live-view-design.md`

## Global Constraints

- go2rtc **v1.11.0** (MIT), versi dipatok, SHA-256 diverifikasi di setiap jalur unduhan.
- Flag `webview`, label "Live view (browser)", **default `False`**.
- Port default API `1984`, WebRTC `8555`; bisa diganti lewat `config.json` (`go2rtcPort`, `go2rtcWebrtcPort`).
- Modul go2rtc hanya `api, ws, rtsp, webrtc, mse, mp4`; tanpa `exec`, `echo`, `ffmpeg`.
- `allow_paths`: `/`, `/api/ws`; go2rtc API hanya di `127.0.0.1`, port publik dibuka oleh `src/go2rtc_proxy.py` yang hanya meneruskan id kamera yang dikenal (lihat spec, "Proxy penyaring").
- Tidak pernah mematikan go2rtc milik orang lain.
- Engine, RTSP :8554, watchdog, dan opsi HLS tidak diubah.
- Tes mengikuti gaya repo: skrip biasa, `python tests/test_x.py`, tanpa pytest.
- Teks UI baru harus ada di semua bahasa di `LANGS`.

## Review Focus

1. `config.json` rusak, atau port berisi teks atau angka di luar 1–65535: pakai default, jangan crash. (Task 2)
2. Nama kamera berisi spasi, titik dua, kutip, atau huruf non-Latin, dan nama kembar: konfigurasi tetap valid dan id unik. (Task 2)
3. Port 1984 sudah dipakai go2rtc lain: tampilkan error dengan nomor port, proses lain tetap hidup. (Task 3)
4. Binary rusak atau langsung keluar: tidak restart beruntun, errornya terlihat. (Task 3)
5. Web UI dibuka lewat `localhost`: kode embed memakai IP LAN, bukan `localhost`. (Task 5)

---

### Task 1: Buktikan perilaku go2rtc

Hasilnya menentukan isi Task 2. Kode aplikasi belum diubah.

**Files:**
- Modify: `docs/superpowers/specs/2026-12-27-go2rtc-live-view-design.md` (bagian "Harus dibuktikan")

- [ ] **Step 1:** Minta izin pengguna untuk mengunduh `go2rtc_win64.zip` v1.11.0 (sebutkan ukuran). Ambil digest resmi:
  `gh release view v1.11.0 --repo AlexxIT/go2rtc --json assets`
  Cocokkan dengan `Get-FileHash` sebelum dijalankan. Ekstrak di folder scratchpad.
- [ ] **Step 2:** Jalankan dengan konfigurasi dari spec. Sumber RTSP: bridge pengguna yang sedang jalan (tanya nama kameranya).
- [ ] **Step 3:** Periksa satu per satu:
  - `netstat -ano` tidak menunjukkan go2rtc mendengarkan RTSP saat `rtsp.listen: ""`.
  - Log tidak melaporkan modul tak dikenal, dan `stream.html?src=<id>` memutar video SD.
  - `stream.html` beserta JS-nya termuat dengan `allow_paths` aktif.
  - `GET /api/streams`, `PUT /api/streams`, dan `GET /api/config` **tidak** bisa diakses dari IP LAN.
- [ ] **Step 4:** armv7: `docker run --rm --platform linux/arm/v7` pada image Debian, mount `go2rtc_linux_arm`, jalankan `-version`. Expected: mencetak 1.11.0.
- [ ] **Step 5:** Catat hasil di spec. Kalau modul atau `allow_paths` tidak bisa dibuat aman, **berhenti dan bahas dengan pengguna**. Commit spec dan plan.

---

### Task 2: Pembuat konfigurasi

**Files:**
- Create: `src/go2rtc_manager.py`, `tests/test_go2rtc.py`
- Modify: `.github/workflows/ci.yml` (tambahkan tes baru ke `py_compile` dan sebagai step)

**Interfaces:**
- Produces:
  - `DEFAULT_API_PORT = 1984`, `DEFAULT_WEBRTC_PORT = 8555`
  - `unique_ids(cameras: list[dict]) -> list[str]`: dari `frigateId`, urutan sama dengan input, kembar diberi `_2`, `_3`
  - `build_config(cameras: list[dict], rtsp_port: int = 8554, api_port: int = DEFAULT_API_PORT, webrtc_port: int = DEFAULT_WEBRTC_PORT) -> str`: kamera berisi `frigateId` dan `rtspPath`
  - `load_ports(cfg: Path) -> tuple[int, int]`

- [ ] **Step 1: Tulis tes yang gagal**

```python
CAMS = [{"frigateId": "Depan", "rtspPath": "/Depan"},
        {"frigateId": "Depan", "rtspPath": "/abc123"}]

def test_unique_ids():
    assert unique_ids(CAMS) == ["Depan", "Depan_2"]

def test_config():
    y = build_config(CAMS)
    assert "modules: [api, ws, rtsp, webrtc, mse, mp4]" in y
    assert "allow_paths: [/api/ws, /api/webrtc, /api/frame.jpeg]" in y
    assert '"Depan": "rtsp://127.0.0.1:8554/Depan/sd"' in y
    assert '"Depan_2_hd": "rtsp://127.0.0.1:8554/abc123/hd"' in y
    assert "exec" not in y and "echo" not in y

def test_config_odd_path_and_ports():
    y = build_config([{"frigateId": "a", "rtspPath": 'Kamar: "Anak" 子'}], api_port=2000, webrtc_port=2001)
    line = next(l for l in y.splitlines() if l.strip().startswith('"a":'))
    assert json.loads(line.split(": ", 1)[1]) == 'rtsp://127.0.0.1:8554/Kamar: "Anak" 子/sd'
    assert 'listen: ":2000"' in y and 'listen: ":2001"' in y

def test_load_ports(tmp: Path):
    for text in ("{rusak", "[]", '{"go2rtcPort": "x", "go2rtcWebrtcPort": 70000}'):
        (tmp / "c.json").write_text(text, encoding="utf-8")
        assert load_ports(tmp / "c.json") == (1984, 8555)
```

  Blok `__main__` memanggil semua tes; `test_load_ports` memakai `tempfile.TemporaryDirectory`.

- [ ] **Step 2:** `python tests/test_go2rtc.py`. Expected: `ModuleNotFoundError: go2rtc_manager`.
- [ ] **Step 3:** Implementasikan ketiga fungsi. YAML ditulis sebagai teks; kunci dan URL stream dikutip dengan `json.dumps(..., ensure_ascii=False)`. Sesuaikan dengan hasil Task 1 bila `rtsp.listen: ""` tidak berlaku (`127.0.0.1:8654`).
- [ ] **Step 4:** `python tests/test_go2rtc.py`. Expected: lulus.
- [ ] **Step 5:** Commit `add go2rtc config builder`.

---

### Task 3: Pengelola proses

**Files:**
- Modify: `src/go2rtc_manager.py`, `src/paths.py`, `tests/test_go2rtc.py`

**Interfaces:**
- Consumes: fungsi Task 2; `procutil.pids_matching`, `procutil.kill_pids`, `procutil.creationflags`
- Produces:
  - `paths.go2rtc_exe() -> Path | None`: `bin_dir()`, lalu `/usr/lib/tuya-rtsp-bridge/bin/`, lalu PATH
  - `Go2rtcManager(data_dir: Path, exe: Callable[[], Path | None] = go2rtc_exe, clock: Callable[[], float] = time.monotonic)`
  - `.sync(cameras: list[dict], rtsp_port: int, enabled: bool) -> None` (idempoten, aman antar-thread)
  - `.stop() -> None`
  - `.status() -> dict` dengan kunci `running: bool`, `port: int`, `error: str`, `log: list[str]`

Perilaku `sync`:
- `enabled` False atau tanpa kamera: stop, `error` kosong.
- Konfigurasi ditulis ke `data_dir / "tuya-bridge-go2rtc.yaml"`; proses dijalankan `[exe, "-config", path]`.
- Sudah jalan dan konfigurasi sama: tidak melakukan apa-apa. Konfigurasi berubah: restart.
- Sebelum start: matikan hanya proses yang command line-nya memuat path konfigurasi itu; kalau port API masih terpakai, isi `error` dan jangan start.
- Proses mati sendiri: coba lagi paling cepat 5 s setelah start terakhir, lalu dua kali lipat, maksimum 300 s. Jeda kembali ke 5 s kalau konfigurasi berubah atau dimatikan.
- Binary tidak ada: `error = "go2rtc not found"`.

- [ ] **Step 1: Tulis tes yang gagal.** `subprocess.Popen`, `pids_matching`, dan `kill_pids` diganti fungsi palsu; jam palsu.
  - `test_disabled_never_starts`: `sync(CAMS, 8554, False)` tanpa Popen.
  - `test_missing_binary`: `exe=lambda: None`, `"not found" in status()["error"]`.
  - `test_port_busy`: buka socket sungguhan di port bebas, tulis port itu ke config; Popen tidak dipanggil, `kill_pids` hanya menerima hasil `pids_matching(<path yaml>)`, nomor port ada di `error`.
  - `test_idempotent_and_restart_on_change`: dua `sync` sama = 1 Popen; kamera berubah = 2.
  - `test_backoff`: proses palsu langsung keluar; panggilan `sync` pada t = 0, 1, 5, 6, 15 menghasilkan Popen pada t = 0, 5, 15 saja, dan `error` tidak kosong.
- [ ] **Step 2:** `python tests/test_go2rtc.py`. Expected: gagal pada `Go2rtcManager`.
- [ ] **Step 3:** Implementasikan. Pola pipa log sama dengan `RtspManager._pump`, batas 400 baris. Port dibaca lewat `load_ports(config_path())`.
- [ ] **Step 4:** `python tests/test_go2rtc.py` dan `python tests/test_paths.py`. Expected: lulus.
- [ ] **Step 5:** Commit `add go2rtc process manager`.

---

### Task 4: Flag dan server

**Files:**
- Modify: `src/services.py`, `src/server.py`, `tests/test_go2rtc.py`, `docs/api.md`

**Interfaces:**
- Consumes: `Go2rtcManager`, `unique_ids`
- Produces di `/api/state`: `flags.webview`, `webview` (isi `status()`), dan `cameras[].embedId`

- [ ] **Step 1:** Tes gagal: `services.DEFAULTS["webview"] is False`.
- [ ] **Step 2:** Tambahkan flag. Di `server.py`: satu `sync_webview()` yang memanggil `sync` dengan `enabled = flag and client.login and rtsp.running()` dan kamera dari `public_state()`.
- [ ] **Step 3:** Panggil `sync_webview()` di akhir `apply_service_flags` dan dari thread daemon tiap 5 s yang dimulai di `main()` (menutup crash, watchdog, refresh, ganti port). Panggil `webview.stop()` di logout, `/api/rtsp/stop`, `restart_ui_later`, dan `KeyboardInterrupt`.
- [ ] **Step 4:** `python tests/test_go2rtc.py`; `python -m py_compile src/*.py` (lewat Bash). Expected: lulus.
- [ ] **Step 5:** Jalankan `python src/server.py` dengan go2rtc Task 1 di `bin/`; `POST /api/flags {"webview": true}`. Expected: `webview.running` true; `false` lagi mematikan proses; :8554 tetap hidup.
- [ ] **Step 6:** Commit `run go2rtc from the bridge server`.

---

### Task 5: Web UI

**Files:**
- Modify: `web/index.html`

**Interfaces:**
- Consumes: `flags.webview`, `webview`, `cameras[].embedId`, `lanIp`

- [ ] **Step 1:** Switch `fWeb` ("Live view (browser)"), ikut dikirim di `setFlags`; chip "Live view on/off", atau `webview.error` dengan gaya `bad`.
- [ ] **Step 2:** Tombol `Copy embed` (SD) dan `Copy embed HD` di kartu kamera, hanya saat `webview.running`. `HOST` = `location.hostname`, diganti `lanIp` bila `localhost`, `127.0.0.1`, atau `[::1]`. Teks persis:

```html
<iframe src="http://HOST:PORT/stream.html?src=ID&mode=webrtc,mse" style="width:100%;aspect-ratio:16/9;border:0" allow="autoplay; fullscreen"></iframe>
```

  `ID` di-`encodeURIComponent`; HD memakai `ID_hd`. `navigator.clipboard` tidak ada di HTTP non-localhost: sediakan fallback `textarea` + `execCommand("copy")`.
- [ ] **Step 3:** Verifikasi di browser: buka UI lewat `localhost` (embed berisi IP LAN) dan lewat IP LAN (tombol tetap menyalin). Tempel iframe ke file HTML lain; video SD muncul.
- [ ] **Step 4:** Commit `add live view switch and embed buttons to web UI`.

---

### Task 6: GUI desktop dan terjemahan

**Files:**
- Modify: `src/gui.py`, `src/i18n.py`

**Interfaces:**
- Produces kunci i18n: `webview`, `webview_d`, `chip_web_on`, `chip_web_off`

- [ ] **Step 1:** Tambahkan keempat kunci ke `en` saja, jalankan `python tests/test_i18n.py`. Expected: FAIL `missing`.
- [ ] **Step 2:** Isi semua bahasa. `en`: "Live view (browser)", "embed cameras in web pages (:1984)", "LIVE ON", "LIVE OFF".
- [ ] **Step 3:** Di `gui.py`: `self.vars["webview"]` (default False) dengan switch setelah HLS, dan chip `web`; `webview.error` memberi chip warna `BAD`.
- [ ] **Step 4:** `python tests/test_i18n.py` lulus; jalankan GUI, switch menyalakan live view.
- [ ] **Step 5:** Commit `add live view switch to desktop GUI`.

---

### Task 7: Windows

**Files:**
- Modify: `packaging/windows/build_bundle.py`, `NOTICE.md`, `DEPENDENCIES.md`

- [ ] **Step 1:** `stage_go2rtc()`: unduh `go2rtc_win64.zip` v1.11.0, verifikasi SHA-256 (konstanta `GO2RTC_SHA256`; gagal = `SystemExit` dan hapus cache), taruh `go2rtc.exe` di `staging/bin`. `verify()` menolak bila tidak ada.
- [ ] **Step 2:** `python packaging/windows/build_bundle.py`. Expected: `staging/bin/go2rtc.exe` ada. Installer sudah menyalin `bin\*`; bila Inno Setup atau Go tidak tersedia di mesin ini, catat sebagai belum diverifikasi.
- [ ] **Step 3:** Cantumkan go2rtc (MIT, Alexey Khit) di `NOTICE.md` dan `DEPENDENCIES.md`.
- [ ] **Step 4:** Commit `bundle go2rtc in Windows setup`.

---

### Task 8: Docker dan Home Assistant

**Files:**
- Modify: `Dockerfile`, `homeassistant/tuya_rtsp_bridge/Dockerfile`, `docker-compose.ports.yml`, `homeassistant/tuya_rtsp_bridge/config.yaml`, `homeassistant/tuya_rtsp_bridge/DOCS.md`, `docs/docker.md`

- [ ] **Step 1:** Kedua Dockerfile: unduh binary ke `/app/bin/go2rtc` sesuai arsitektur (`amd64` → `linux_amd64`, `arm64`/`aarch64` → `linux_arm64`, `arm`/`armv7` → `linux_arm`) dengan `sha256sum -c`; arsitektur lain gagal build.
- [ ] **Step 2:** Buka `1984`, `8555/tcp`, `8555/udp` di compose ports dan `config.yaml` (beserta `ports_description`).
- [ ] **Step 3:** `docker build -t tuya-rtsp-bridge:local .`, lalu `docker run --rm tuya-rtsp-bridge:local go2rtc -version`. Expected: 1.11.0.
- [ ] **Step 4:** Dokumentasikan port, `webrtc.candidates` (tanpa host network jatuh ke MSE), dan bentrok dengan go2rtc Home Assistant. Catat bahwa add-on baru ikut setelah merge ke `main` dan versi dinaikkan.
- [ ] **Step 5:** Commit `add go2rtc to Docker and Home Assistant images`.

---

### Task 9: Arch dan dokumentasi

**Files:**
- Modify: `packaging/arch/PKGBUILD`, `packaging/arch/.SRCINFO`, `README.md`, `README.id.md`, `docs/nvr.md`, `CHANGELOG.md`

- [ ] **Step 1:** `source_x86_64` / `source_aarch64` beserta `sha256sums_*` untuk binary go2rtc; pasang ke `$root/bin/go2rtc`.
- [ ] **Step 2:** Dokumentasi: cara menyalakan, contoh iframe, tanpa password, halaman HTTPS butuh reverse proxy, izinkan go2rtc di Windows Firewall, port bisa diganti di `config.json`.
- [ ] **Step 3:** Arch: build di container `archlinux` bila memungkinkan; bila tidak, catat belum diverifikasi.
- [ ] **Step 4:** Jalankan semua `tests/*.py`; uji manual dari spec (SD di Chrome dan Firefox, HD di Chrome/Edge, RTSP :8554 di NVR/VLC).
- [ ] **Step 5:** Commit `package go2rtc for Arch and document live view`.
