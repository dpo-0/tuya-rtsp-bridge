# Rancangan: multi akun

## Tujuan
Beberapa akun Tuya / Smart Life aktif bersamaan; semua kameranya tersedia di satu RTSP :8554.

## Yang dilihat pengguna
- Tombol "Create QR" menambah akun; akun lama tetap masuk.
- Daftar akun, masing-masing dengan tombol hapus. "Sign out" keluar dari semua akun.
- Setiap kamera diberi label akunnya.

## Aturan
- URL RTSP kamera yang sudah ada tidak berubah.
- Kamera baru dengan nama sama diberi akhiran `_2`, `_3`.
- Perangkat yang dibagikan ke dua akun hanya muncul sekali.
- Akun yang gagal (sesi habis) tidak menghilangkan kamera akun lain; daftar kamera lamanya dipertahankan.

## Tidak termasuk
Password halaman web, snapshot/rekam, Cloud PTZ per akun (password Cloud PTZ tetap satu;
auto-relogin hanya berlaku untuk akun dengan email yang sama).

## Pendekatan
1. **Satu file sesi per akun + modul `accounts.py`** (dipilih): memakai format `user_*.json` yang
   sudah dibaca mesin Go, sehingga mesin tidak diubah.
2. Menjalankan satu instance aplikasi per akun: tanpa perubahan kode, tetapi port berbeda-beda dan
   beberapa mesin bisa berebut sesi WebRTC.
