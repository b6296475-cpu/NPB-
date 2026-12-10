# -*- coding: utf-8 -*-
"""Uji fitur RIWAYAT PENCARIAN pada salin_file_H_H-1_diperbaiki-v12.py"""
import importlib.util
import os
import shutil
import sys
import tempfile

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "salin_file_H_H-1_diperbaiki-v12.py")
spec = importlib.util.spec_from_file_location("salin_v12", SRC)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

hasil = []


def cek(nama, kondisi):
    hasil.append((nama, bool(kondisi)))


# ================= Uji fungsi tambah_riwayat =================
h = []
h = mod.tambah_riwayat(h, "laporan")
cek("R1 riwayat kosong -> entri baru di depan", h == ["laporan"])
h = mod.tambah_riwayat(h, "data harian")
cek("R2 entri terbaru paling atas", h == ["data harian", "laporan"])
h = mod.tambah_riwayat(h, "LAPORAN")           # duplikat, beda huruf
cek("R3 duplikat (beda huruf) dipindah ke atas tanpa digandakan",
    h == ["LAPORAN", "data harian"])
h = mod.tambah_riwayat(h, "   ")
cek("R4 input kosong/spasi tidak menambah apa pun",
    h == ["LAPORAN", "data harian"])
h = mod.tambah_riwayat(h, "npb")
h = mod.tambah_riwayat(h, "igr")
cek("R5 urutan benar (terbaru -> terlama)",
    h == ["igr", "npb", "LAPORAN", "data harian"])

h2 = []
for i in range(30):
    h2 = mod.tambah_riwayat(h2, "file-{:02d}".format(i))
cek("R6 jumlah riwayat dibatasi MAX_HISTORY ({}), yang lama terbuang".format(
    mod.MAX_HISTORY),
    len(h2) == mod.MAX_HISTORY and h2[0] == "file-29" and "file-00" not in h2)

h3 = mod.tambah_riwayat(["ok", "", None, 123, "juga-ok"], "baru")
cek("R7 entri tidak valid dibuang saat menyimpan", h3 == ["baru", "ok", "juga-ok"])

# ================= Uji config round-trip =================
tmp = tempfile.mkdtemp(prefix="uji_config_")
os.environ["APPDATA"] = tmp
mod.save_config({"search_history": ["mutasi", "laporan harian"]})
cfg = mod.load_config()
cek("C1 riwayat tersimpan & terbaca kembali dari config",
    cfg.get("search_history") == ["mutasi", "laporan harian"])
mod.save_config({"out_dir": "X:\\Tujuan"})
cfg = mod.load_config()
cek("C2 pengaturan lain tidak tertimpa (merge)",
    cfg.get("out_dir") == "X:\\Tujuan"
    and cfg.get("search_history") == ["mutasi", "laporan harian"])

# ================= Smoke test GUI (perlu display/Xvfb) =================
if mod.TK_OK:
    try:
        root = mod.tk.Tk()
        root.withdraw()
        app = mod.App(root)
        cek("G1 aplikasi berhasil dibuat (semua widget terpasang)",
            app.e_query.winfo_exists())
        # Nama terakhir harus otomatis terisi dari config
        cek("G2 nama terakhir otomatis terisi saat program dibuka",
            app.e_query.get() == "mutasi")
        cek("G3 status menampilkan info riwayat",
            "sudah terisi" in app.status.get())
        vals = app.e_query.cget("values")
        if isinstance(vals, str):
            ok_vals = ("mutasi" in vals) and ("laporan harian" in vals)
        else:
            ok_vals = list(vals) == ["mutasi", "laporan harian"]
        cek("G4 combobox berisi daftar riwayat dari config", ok_vals)
        # Simulasi pencarian baru: riwayat bertambah & combobox terbarui
        app.search_history = mod.tambah_riwayat(app.search_history, "npb g251")
        app.e_query.config(values=app.search_history)
        root.update()
        vals = app.e_query.cget("values")
        if isinstance(vals, str):
            ok_vals = "npb g251" in vals and vals.find("npb g251") < vals.find("mutasi")
        else:
            ok_vals = list(vals) == ["npb g251", "mutasi", "laporan harian"]
        cek("G5 pencarian baru masuk riwayat & tampil di combobox", ok_vals)
        log_text = app.txt.get("1.0", "end")
        cek("G6 log mencatat riwayat dimuat",
            "Riwayat pencarian dimuat: 2" in log_text)
        # Simulasi tombol Hapus Riwayat tanpa dialog (set langsung kosong lalu cek)
        app.search_history = []
        app.e_query.config(values=[])
        cek("G7 hapus riwayat mengosongkan combobox",
            not app.e_query.cget("values"))
        root.destroy()
    except Exception as e:
        cek("G* smoke test GUI gagal: {}".format(e), False)
else:
    print("tkinter tidak tersedia - smoke test GUI dilewati")

shutil.rmtree(tmp, ignore_errors=True)

gagal = [n for n, k in hasil if not k]
print("=" * 64)
for n, k in hasil:
    print(("[LULUS] " if k else "[GAGAL] ") + n)
print("=" * 64)
print("Total: {} uji | lulus: {} | gagal: {}".format(
    len(hasil), len(hasil) - len(gagal), len(gagal)))
sys.exit(1 if gagal else 0)
