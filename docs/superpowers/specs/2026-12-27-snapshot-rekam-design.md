# Rancangan: snapshot dan rekam

## Tujuan
Ambil foto dan rekam per kamera, manual maupun terus-menerus, dari desktop dan web.

## Perilaku
- Foto: satu JPG. Rekam/Stop: manual, berhenti saat aplikasi ditutup.
- Rekam terus: per kamera, tersimpan setelah aplikasi dibuka ulang.
- Saklar "Bridge archive" tetap berarti rekam semua kamera.
- Hapus otomatis: hapus `.ts`/`.jpg` lebih tua dari N hari; bawaan 0 (mati); antarmuka meminta konfirmasi.
- File: `<data aplikasi>/archive/<path RTSP>/`, potongan 5 menit, tanpa audio, tanpa transcode.
- Desktop punya tombol "Buka folder". File tidak disajikan lewat web.

## Pendekatan
1. **Satu pengelola perekam di dalam server** (dipilih): satu kamera hanya punya satu ffmpeg,
   apa pun alasan rekamnya. Menggantikan `archive_recorder.py`.
2. Proses terpisah seperti arsip lama ditambah proses manual: kamera bisa terekam dobel.
3. Rekam lewat NVR (Frigate/Agent): tidak memberi tombol di aplikasi ini.

Jadwal jam tidak termasuk.
