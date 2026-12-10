# -*- coding: utf-8 -*-
"""Uji otomatis fitur REPLACE otomatis pada salin_file_H_H-1_diperbaiki-v12.py"""
import importlib.util
import os
import shutil
import sys
import tempfile
import time

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "salin_file_H_H-1_diperbaiki-v12.py")

spec = importlib.util.spec_from_file_location("salin_v11", SRC)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

hasil = []


def cek(nama, kondisi):
    hasil.append((nama, bool(kondisi)))


def buat(path, isi, umur_hari=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(isi)
    if umur_hari is not None:
        ts = time.time() - umur_hari * 86400
        os.utime(path, (ts, ts))


def baca(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def semua_file(d):
    out = []
    for root, _dirs, files in os.walk(d):
        for fn in files:
            out.append(os.path.relpath(os.path.join(root, fn), d))
    return sorted(out)


base = tempfile.mkdtemp(prefix="uji_replace_")

# ============ Skenario 1: nama sama di root + 2 subfolder ============
dest = os.path.join(base, "TUJUAN")
buat(os.path.join(dest, "Laporan_Harian.xlsx"), "LAMA-ROOT", 3)
buat(os.path.join(dest, "Sub A", "Laporan_Harian.xlsx"), "LAMA-A", 2)
buat(os.path.join(dest, "Sub A", "Sub B", "Laporan_Harian.xlsx"), "LAMA-B", 1)
sumber = os.path.join(base, "sumber")
buat(os.path.join(sumber, "Laporan_Harian.xlsx"), "BARU")

ganti_log, salin_log = [], []
ok, fail, replaced = mod.copy_results(
    [os.path.join(sumber, "Laporan_Harian.xlsx")], dest,
    on_each=lambda s, d: salin_log.append((s, d)),
    on_replace=lambda s, o: ganti_log.append((s, o)))
cek("S1a semua 3 file lama diganti (root + 2 subfolder)", len(replaced) == 3)
cek("S1b callback replace dipanggil 3x, callback salin 0x",
    len(ganti_log) == 3 and len(salin_log) == 0)
cek("S1c tidak ada gagal", len(fail) == 0)
cek("S1d isi root jadi versi baru",
    baca(os.path.join(dest, "Laporan_Harian.xlsx")) == "BARU")
cek("S1e isi Sub A jadi versi baru",
    baca(os.path.join(dest, "Sub A", "Laporan_Harian.xlsx")) == "BARU")
cek("S1f isi Sub A/Sub B jadi versi baru",
    baca(os.path.join(dest, "Sub A", "Sub B", "Laporan_Harian.xlsx")) == "BARU")
cek("S1g tidak ada salinan 'nama(1)' dibuat",
    not any("(1)" in n for n in semua_file(dest)))
cek("S1h jumlah file di tujuan tetap 3 (tidak nambah duplikat)",
    len(semua_file(dest)) == 3)

# ============ Skenario 2: nama baru (belum ada) -> disimpan di folder utama ============
buat(os.path.join(sumber, "Dokumen_Baru.docx"), "DOK")
ok2, fail2, rep2 = mod.copy_results(
    [os.path.join(sumber, "Dokumen_Baru.docx")], dest,
    on_each=lambda s, d: salin_log.append((s, d)))
cek("S2a file baru disimpan di folder utama",
    os.path.isfile(os.path.join(dest, "Dokumen_Baru.docx")))
cek("S2b tidak ada replace", len(rep2) == 0)
cek("S2c callback salin dipanggil 1x", len(salin_log) == 1)

# ============ Skenario 3: sumber berada DI DALAM folder tujuan ============
# root Laporan_Harian.xlsx sekarang "BARU"; salin dirinya sendiri ke tujuan sama
ok3, fail3, rep3 = mod.copy_results([os.path.join(dest, "Laporan_Harian.xlsx")], dest)
cek("S3a tidak ada error SameFile / gagal", len(fail3) == 0)
cek("S3b subfolder lain tetap ikut diperbarui (diri sendiri dilewati)",
    len(rep3) == 2)
cek("S3c isi semua lokasi tetap BARU",
    baca(os.path.join(dest, "Sub A", "Laporan_Harian.xlsx")) == "BARU")

# ============ Skenario 4: replace DIMATIKAN -> perilaku lama akhiran (1) ============
buat(os.path.join(sumber, "Suffix.txt"), "V1")
mod.copy_results([os.path.join(sumber, "Suffix.txt")], dest)
buat(os.path.join(sumber, "Suffix.txt"), "V2")
ok4, fail4, rep4 = mod.copy_results(
    [os.path.join(sumber, "Suffix.txt")], dest, replace_same_name=False)
cek("S4a mode lama membuat akhiran (1)",
    os.path.isfile(os.path.join(dest, "Suffix(1).txt")))
cek("S4b file asli tidak tertimpa (masih V1)",
    baca(os.path.join(dest, "Suffix.txt")) == "V1")

# ============ Skenario 5: dua sumber bernama sama -> versi TERBARU menang ============
dest5 = os.path.join(base, "TUJUAN5")
buat(os.path.join(dest5, "Lama", "Data.xlsx"), "EXISTING-LAMA", 5)
buat(os.path.join(sumber, "s5a", "Data.xlsx"), "SUMBER-LAMA", 2)
buat(os.path.join(sumber, "s5b", "Data.xlsx"), "SUMBER-BARU", 1)
paths5 = [os.path.join(sumber, "s5b", "Data.xlsx"),    # urutan GUI: terbaru duluan
          os.path.join(sumber, "s5a", "Data.xlsx")]
ok5, fail5, rep5 = mod.copy_results(paths5, dest5)
cek("S5a semua lokasi bernama sama berisi versi TERBARU",
    baca(os.path.join(dest5, "Lama", "Data.xlsx")) == "SUMBER-BARU")
cek("S5b tidak ada duplikat baru dibuat", len(semua_file(dest5)) == 1)

# ============ Skenario 6: huruf besar/kecil berbeda tetap direplace ============
dest6 = os.path.join(base, "TUJUAN6")
buat(os.path.join(dest6, "Arsip", "laporan_harian.XLSX"), "LAMA-KAPITAL", 1)
buat(os.path.join(sumber, "Laporan_Harian.xlsx"), "BARU-KAPITAL")
ok6, fail6, rep6 = mod.copy_results(
    [os.path.join(sumber, "Laporan_Harian.xlsx")], dest6)
cek("S6a file dengan huruf beda ikut terdeteksi & diganti", len(rep6) == 1)
cek("S6b isi diganti",
    baca(os.path.join(dest6, "Arsip", "laporan_harian.XLSX")) == "BARU-KAPITAL")
cek("S6c nama file lama dipertahankan (tidak dibuat file baru di root)",
    not os.path.exists(os.path.join(dest6, "Laporan_Harian.xlsx")))

# ============ Skenario 7: file sumber hilang -> dilaporkan gagal ============
ok7, fail7, rep7 = mod.copy_results([os.path.join(base, "hilang.txt")], dest)
cek("S7a file hilang masuk daftar gagal",
    len(fail7) == 1 and len(ok7) == 0 and len(rep7) == 0)

# ============ Skenario 8: replace otomatis default (tanpa argumen) ============
dest8 = os.path.join(base, "TUJUAN8")
buat(os.path.join(dest8, "Catatan.txt"), "LAMA", 2)
buat(os.path.join(sumber, "Catatan.txt"), "BARU-8")
mod.copy_results([os.path.join(sumber, "Catatan.txt")], dest8)
cek("S8 replace default AKTIF (root ditimpa, tanpa akhiran)",
    baca(os.path.join(dest8, "Catatan.txt")) == "BARU-8"
    and semua_file(dest8) == ["Catatan.txt"])

shutil.rmtree(base, ignore_errors=True)

gagal = [n for n, k in hasil if not k]
print("=" * 64)
for n, k in hasil:
    print(("[LULUS] " if k else "[GAGAL] ") + n)
print("=" * 64)
print("Total: {} uji | lulus: {} | gagal: {}".format(
    len(hasil), len(hasil) - len(gagal), len(gagal)))
sys.exit(1 if gagal else 0)
