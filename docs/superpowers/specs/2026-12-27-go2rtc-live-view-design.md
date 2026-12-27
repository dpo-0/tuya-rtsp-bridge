# Rancangan: live view browser dengan go2rtc bawaan

Tanggal: 2026-12-27. Status: menunggu persetujuan.

## Tujuan

Kamera bisa ditempel (embed) ke halaman web lain lewat iframe, tanpa pengguna memasang atau mengonfigurasi go2rtc sendiri.

Berhasil jika: nyalakan satu switch, salin kode embed dari web UI, tempel ke halaman, video muncul.

### Bukan tujuan (versi pertama)

- Login atau password untuk live view.
- HTTPS bawaan dan akses dari internet (cukup didokumentasikan: reverse proxy atau VPN).
- Audio dua arah, rekaman, dan PTZ di dalam iframe.
- Mengubah atau menghapus opsi HLS yang sudah ada.

### Yang membuatnya gagal walaupun "jalan"

- RTSP :8554 untuk NVR terganggu.
- go2rtc milik pengguna (Home Assistant, Frigate) ikut dimatikan atau bentrok tanpa pesan yang jelas.
- Orang di jaringan bisa menambah sumber atau menjalankan perintah lewat API go2rtc.

## Pendekatan yang dipertimbangkan

| Pendekatan | Untung | Rugi |
|---|---|---|
| **A. go2rtc dijalankan aplikasi** (dipilih) | Delay rendah, SD tanpa transcode, tanpa setup manual | Binary tambahan di semua paket |
| B. Halaman pemutar di atas HLS yang ada | Tanpa binary baru | Delay beberapa detik, HD ditranscode, CPU berat |
| C. go2rtc sebagai service Docker Compose | Paling sedikit kode | Hanya untuk pengguna Docker |

A dipilih pengguna.

## Alur

```
Kamera -> engine (RTSP :8554) -> go2rtc (127.0.0.1) -> proxy bridge :1984 -> iframe di halaman lain
                                  go2rtc WebRTC :8555 ------------^
```

go2rtc membaca dari engine lewat `127.0.0.1`. Engine tidak diubah.

## Perilaku

- Switch baru **"Live view (browser)"** (`webview`) di web UI dan GUI desktop. **Default mati**, supaya update tidak diam-diam membuka port baru.
- go2rtc jalan hanya jika switch menyala, RTSP engine jalan, dan ada kamera. Mati bersama engine, saat logout, dan saat switch dimatikan.
- Daftar kamera berubah: konfigurasi ditulis ulang dan go2rtc di-restart.
- Tiap kamera punya dua stream: `<id>` (SD, H.264) dan `<id>_hd` (HD, biasanya HEVC). `<id>` memakai `frigateId` yang sudah ada; jika dua kamera menghasilkan id sama, tambahkan akhiran `_2`.
- Kartu kamera di web UI mendapat tombol **Copy embed** yang menyalin:

```html
<iframe src="http://HOST:1984/stream.html?src=ID&mode=webrtc,mse" style="width:100%;aspect-ratio:16/9;border:0" allow="autoplay; fullscreen"></iframe>
```

`HOST` diambil dari alamat yang dipakai membuka web UI (`window.location.hostname`), karena IP hasil deteksi server salah di dalam container. Jika UI dibuka lewat `127.0.0.1`, pakai `lanIp`.

- Chip status "Live view": on, off, atau pesan error (binary tidak ada, port terpakai).

## Komponen

| Bagian | Perubahan |
|---|---|
| `src/go2rtc_manager.py` (baru) | Membuat konfigurasi (fungsi murni), start, stop, status, log. Polanya mengikuti `rtsp_manager.py`. |
| `src/paths.py` | `go2rtc_exe()`: `bin/`, lalu lokasi sistem, lalu PATH. |
| `src/services.py` | Flag `webview`, default `False`. |
| `src/server.py` | Panggil manager dari `apply_service_flags`, restart, logout, refresh kamera, dan keluar; tambah status dan URL embed di `/api/state`. |
| `web/index.html` | Switch, chip, tombol Copy embed. |
| `src/gui.py`, `src/i18n.py` | Switch di GUI; teks baru untuk semua bahasa (`tests/test_i18n.py` mewajibkannya). |

### Konfigurasi yang dibuat

Ditulis ke folder data pengguna setiap kali start. Berkas ini milik aplikasi, bukan untuk diedit tangan.

```yaml
app:
  modules: [api, ws, rtsp, webrtc, mse, mp4]
api:
  listen: "127.0.0.1:<port internal acak>"
  allow_paths: [/, /api/ws]
rtsp:
  listen: ""
webrtc:
  listen: ":8555"
streams:
  halaman_depan: rtsp://127.0.0.1:8554/Halaman_Depan/sd
  halaman_depan_hd: rtsp://127.0.0.1:8554/Halaman_Depan/hd
```

Port API dan WebRTC bisa diganti di `config.json` (`go2rtcPort`, `go2rtcWebrtcPort`).

### Keamanan

- Tanpa modul `exec`, `echo`, dan `ffmpeg`, sehingga sumber yang menjalankan perintah tidak tersedia.
- `allow_paths` hanya membuka endpoint yang dibutuhkan pemutar; penambahan stream dan edit konfigurasi tidak terbuka.
- Siapa pun di jaringan lokal tetap bisa **menonton**. Web UI :8787 sekarang juga tanpa password, dan hal ini ditulis di dokumentasi.

### Proxy penyaring (diputuskan setelah pembuktian)

`src/go2rtc_proxy.py` (stdlib) membuka port publik 1984 dan hanya meneruskan:
- `GET /stream.html`, `/video-stream.js`, `/video-rtc.js`
- `GET /api/ws?src=<id>` dengan tepat satu parameter `src` berisi id kamera yang dikenal; permintaan ke go2rtc disusun ulang dari id itu.

Selain itu 404. Video MSE lewat proxy; media WebRTC langsung ke :8555.

### Proses dan port

- Sebelum start, cek apakah port sudah dipakai. Kalau dipakai proses lain, jangan matikan; tampilkan error berisi nomor portnya.
- Saat mematikan sisa proses (misalnya setelah "Restart UI"), hanya proses yang command line-nya memuat path konfigurasi aplikasi ini yang dimatikan, bukan semua `go2rtc`.
- Kalau go2rtc mati sendiri, server menyalakannya lagi dengan jeda yang makin panjang, maksimum 5 menit. Watchdog RTSP tidak diubah.

## Pengemasan

go2rtc versi **v1.11.0** (lisensi MIT), dipatok versinya dan diverifikasi SHA-256 dari halaman rilis. Tambahkan ke `NOTICE.md` dan `DEPENDENCIES.md`.

| Target | Perubahan |
|---|---|
| Windows | `build_bundle.py` mengunduh `go2rtc_win64.zip` ke `staging/bin`; installer sudah menyalin seluruh `bin\*`. |
| Docker | `Dockerfile` mengunduh binary sesuai arsitektur; `docker-compose.ports.yml` membuka 1984, 8555/tcp, 8555/udp. |
| Home Assistant | Hal yang sama di add-on (amd64, aarch64, armv7); port ditambah di `config.yaml`. |
| Arch | `PKGBUILD` mengambil binary sesuai arsitektur. |

Urutan pengerjaan: (1) inti, web UI, dan Windows; (2) Docker dan Home Assistant; (3) Arch dan dokumentasi.

Catatan:
- Home Assistant membangun dari `main` di GitHub, jadi baru ikut setelah perubahan di-merge dan versi dinaikkan.
- Docker tanpa host network: WebRTC butuh alamat host di `webrtc.candidates`. Kalau tidak diisi, pemutar jatuh ke MSE.
- Home Assistant sering sudah punya go2rtc; bentrok port diatasi lewat `config.json`.

## Pengujian

- Unit test konfigurasi: slug, id ganda, nama berspasi, tanpa kamera, port kustom.
- Unit test manager: binary tidak ada, port terpakai, flag mati.
- Manual dengan kamera asli: SD di Chrome dan Firefox; HD di Chrome atau Edge; embed dari halaman lain; RTSP :8554 tetap jalan di NVR.

## Harus dibuktikan di awal implementasi

Belum diuji; sebagian tidak tercantum di dokumentasi go2rtc yang dibaca:

1. `rtsp.listen: ""` mematikan server RTSP go2rtc. Kalau tidak, pakai `127.0.0.1:8654`.
2. Nama modul di `app.modules` benar dan cukup untuk membaca RTSP serta memutar.
3. `allow_paths` tidak memblokir `stream.html` beserta berkas JavaScript-nya.
4. `go2rtc_linux_arm` jalan di armv7.

Kalau butir 2 atau 3 gagal dan tidak bisa dibuat aman, berhenti dan bahas ulang.

### Hasil pembuktian (go2rtc v1.11.0, Windows)

1. Terbukti: `rtsp.listen: ""` tidak membuka server RTSP.
2. Belum diuji sampai video diputar.
3. `allow_paths` memakai pencocokan persis. Yang benar: `[/, /api/ws]`; API lain menjawab 404.
4. Belum diuji (Docker tidak jalan).
5. **Temuan:** `/api/ws?src=<url>` membuat go2rtc membuka alamat `rtsp://` dan `webrtc:http://` apa pun yang diminta klien. `exec:` ditolak.

## Diserahkan ke pelaksana

Nama fungsi, bentuk log, dan teks UI.
