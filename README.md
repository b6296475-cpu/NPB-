# Salin File Otomatis (NPB)

Program desktop Python + tkinter untuk mencari file di drive jaringan (mis. `T:\`, `Z:\`) lalu menyalin file yang dipilih ke folder simpan.

## Fitur

- **Pencarian cepat** di lokasi jaringan (bisa diganti ke semua drive komputer).
- Opsi hanya menampilkan file **TERBARU per nama** (versi lama disembunyikan).
- Hasil diurutkan dari tanggal modifikasi yang **paling dekat dengan "Hari-H"**.
- **Replace otomatis saat simpan**: bila ada file dengan NAMA SAMA di folder tujuan *atau subfoldernya*, file lama otomatis DITIMPA dengan versi baru - tanpa dialog konfirmasi dan tanpa salinan `nama(1).ext`. (Bisa dimatikan lewat centang; mode lama akan membuat akhiran `(1)`, `(2)`, dst.)
- **Riwayat pencarian**: kata kunci yang pernah dicari disimpan otomatis (maks. 20), tinggal dipilih dari panah dropdown di kotak nama file; nama terakhir otomatis terisi saat program dibuka; tersedia tombol hapus riwayat.
- Log aktivitas lengkap, pencocokan nama file tanpa peduli huruf besar/kecil, proteksi salin file ke dirinya sendiri.

## Kebutuhan

- Windows 10 / 11 (juga bisa jalan di macOS/Linux).
- Python 3.8 ke atas - **tanpa paket tambahan** (tkinter sudah bawaan installer python.org).

## Menjalankan

```bash
python salin_file_H_H-1_diperbaiki-v12.py
```

atau klik dua kali file `.py`-nya (Windows).

## Uji otomatis

```bash
python tests/test_replace_v12.py   # 23 kasus uji fitur replace otomatis
python tests/test_riwayat_v12.py   # uji fitur riwayat pencarian (bagian GUI butuh layar; di Linux headless pakai Xvfb)
```

## Pengaturan

Pengaturan tersimpan otomatis di `%APPDATA%\Salin_File_Otomatis\config.json` - berisi folder simpan terakhir, pilihan centang, dan riwayat pencarian.

## Riwayat versi

| Versi | Perubahan |
|-------|-----------|
| v12 | Riwayat pencarian: combobox + tersimpan di config, tombol hapus riwayat |
| v11 | Replace otomatis file nama sama di folder tujuan & subfolder saat simpan |
| v10 | Versi awal |
