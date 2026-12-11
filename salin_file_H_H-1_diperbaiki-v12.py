# -*- coding: utf-8 -*-
r"""
================================================================
  APLIKASI SALIN FILE OTOMATIS
================================================================
Ketik nama file  ->  program mencari di HANYA lokasi jaringan
                     (network locations: drive jaringan berhuruf mis.
                     Z:\ dan lokasi yang ditambahkan di 'This PC') agar
                     pencarian lebih cepat  ->  bila perlu, cakupan bisa
                     diganti semua drive komputer  ->  bila dipilih, hanya
                     file TERBARU per nama yang ditampilkan (versi lama
                     disembunyikan)  ->  hasil diurutkan dari yang tanggal
                     modifikasinya paling mendekati tanggal "Hari-H"  ->
                     centang file yang diinginkan lalu klik "Simpan File
                     yang Dipilih..." untuk menyalinnya ke folder simpan
                     ->  SAAT MENYIMPAN: bila ada file dengan NAMA SAMA di
                     folder tujuan atau subfoldernya, file lama OTOMATIS
                     DIREPLACE (ditimpa) dengan file yang baru - tanpa
                     dialog konfirmasi dan tanpa salinan "nama(1).ext".
                     ->  RIWAYAT PENCARIAN: nama yang pernah dicari disimpan
                     otomatis dan bisa dipilih lagi dari panah di kotak nama
                     file; nama terakhir otomatis terisi saat dibuka.

Sistem target    : Windows 10 / 11 (juga bisa jalan di macOS/Linux)
Kebutuhan        : Python 3.8 ke atas, TANPA paket tambahan
Cara menjalankan : klik dua kali file ini, atau dari CMD:
                   python salin_file.py
"""

import heapq
import json
import os
import queue
import shutil
import string
import subprocess
import sys
import threading
from datetime import datetime, timedelta

# tkinter sudah termasuk dalam installer Python resmi dari python.org
try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    TK_OK = True
except ImportError:  # terjadi bila Python dipasang tanpa modul tcl/tk
    TK_OK = False

APP_TITLE = "Salin File Otomatis"
MAX_RESULTS = 2000      # batas aman jumlah hasil agar komputer tidak kebebani
LOG_EVERY_N_DIRS = 100  # progres ditulis ke log setiap N folder dipindai
MAX_HISTORY = 20        # jumlah riwayat pencarian yang disimpan

# ------------------------------------------------------------------
# Folder yang SELALU dilewati saat mencari (tidak mungkin berisi
# dokumen pribadi; biasanya terkunci sistem atau hanya memperlambat)
# ------------------------------------------------------------------
ALWAYS_SKIP = {
    "system volume information",   # metadata disk Windows
    "config.msi",                  # berkas installer Windows
    "windows.old",                 # sisa instalasi Windows lama
    "msocache",                    # cache installer Office
    "perflogs",                    # log performa
    "intel", "nvidia", "amd",      # folder driver kartu grafis
    "drivers", "lost+found",
}

# Folder tambahan yang dilewati BILA opsi "Lewati folder sistem & program"
# dicentang (default). Hilangkan centang di jendela bila file Anda
# benar-benar tersimpan di folder-folder ini.
EXTRA_SKIP = {
    "windows",                     # folder sistem Windows
    "program files",               # program terpasang (64-bit)
    "program files (x86)",         # program terpasang (32-bit)
    "programdata",                 # data program
    "appdata",                     # data aplikasi di profil pengguna
}

# Folder Unix yang dilewati bila pencarian dilakukan dari root "/"
# (hanya relevan untuk macOS/Linux; di Windows tidak berpengaruh)
UNIX_SKIP = {
    "/proc", "/sys", "/dev", "/run", "/boot", "/usr",
    "/lib", "/lib32", "/lib64", "/libx32", "/opt", "/snap",
    "/var", "/etc", "/sbin", "/bin", "/games", "/srv",
}

# ------------------------------------------------------------------
# Kata pada nama folder yang DILEWATI bila opsi "Lewati folder ..."
# dicentang (bawaan: aktif). Folder yang namanya mengandung salah satu
# kata di bawah TIDAK dibuka dan TIDAK dipindai (huruf besar/kecil
# tidak dipedulikan, cukup muncul di tengah nama).
# ------------------------------------------------------------------
SKIP_LABELS = ("npb", "g251", "g288", "depo", "igr")


# ------------------------------------------------------------------
# Fungsi bantu
# ------------------------------------------------------------------
def clean_query(raw):
    """Bersihkan input pengguna: buang tanda kutip/spasi; bila berupa
    path lengkap, ambil nama filenya saja."""
    q = raw.strip().strip('"').strip("'").strip()
    if not q:
        return ""
    if "\\" in q or "/" in q:
        # potong path lengkap menjadi nama file saja, aman untuk \ maupun /
        q = q.replace("\\", "/").split("/")[-1]
    return q


def tambah_riwayat(riwayat, kata, max_n=MAX_HISTORY):
    """Tambah kata kunci ke riwayat pencarian.
    Entri paling baru ditaruh paling atas; duplikat (huruf besar/kecil
    tidak dipedulikan) dipindah ke atas, tidak digandakan; jumlah entri
    dibatasi max_n terbaru. Entri tidak valid (bukan teks / kosong)
    dibuang. Bila kata kosong, riwayat lama tetap dipertahankan.
    Kembalikan daftar riwayat yang baru."""
    lama = []
    for item in riwayat or []:
        if isinstance(item, str):
            item = item.strip()
            if item:
                lama.append(item)
    kata = (kata or "").strip()
    if not kata:
        return lama[:max_n]
    kunci = kata.lower()
    baru = [kata]
    for item in lama:
        if item.lower() != kunci:
            baru.append(item)
    return baru[:max_n]


# Tipe drive Windows (Win32 GetDriveTypeW)
DRIVE_REMOVABLE = 2
DRIVE_FIXED = 3
DRIVE_REMOTE = 4      # drive jaringan berhuruf (mis. Z: -> \\server\share)
DRIVE_CDROM = 5


def _parse_lnk_target(data):
    """Ambil target UNC (\\\\server\\share\\...) dari isi berkas pintasan .lnk."""
    text = data.decode("utf-16-le", errors="ignore")
    idx = text.find("\\\\")
    if idx < 0:
        return ""
    end = text.find("\x00", idx)
    if end < 0:
        end = min(idx + 300, len(text))
    out = []
    for ch in text[idx:end]:
        if ord(ch) < 32:      # berhenti pada karakter kontrol (sampah biner)
            break
        out.append(ch)
    return "".join(out).rstrip("\\")


def get_network_locations():
    """Lokasi jaringan TANPA huruf drive yang ditambahkan pengguna di
    'This PC' (tersimpan sebagai pintasan di folder Network Shortcuts)."""
    base = os.environ.get("APPDATA")
    if not base:
        return []
    sdir = os.path.join(base, "Microsoft", "Windows", "Network Shortcuts")
    if not os.path.isdir(sdir):
        return []
    locs = []
    try:
        for entry in os.scandir(sdir):
            if not entry.name.lower().endswith(".lnk"):
                continue
            try:
                with open(entry.path, "rb") as f:
                    target = _parse_lnk_target(f.read())
                if target.startswith("\\\\") and len(target) > 5:
                    locs.append(target)
            except OSError:
                continue
    except OSError:
        pass
    return locs


NETWORK_TARGET_LOCATIONS = [
    r"T:\16. DATA HARIAN\2026",
    "Z:\\",
]


def _resolve_target_path(target_path):
    """Pastikan path jaringan seperti T:\\16.Harian atau Z:\\ bisa diakses.
    Mendukung drive huruf, mapping UNC via WNetGetConnectionW, maupun fallback
    ke lokasi jaringan tersimpan (Network Shortcuts / This PC)."""
    try:
        if os.path.exists(target_path):
            return target_path
    except Exception:
        pass

    # 1. Cek pemetaan UNC via WNetGetConnectionW di Windows
    if sys.platform.startswith("win") and len(target_path) >= 2 and target_path[1] == ":":
        drive = target_path[:2]
        rest = target_path[2:]
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.c_ulong(1024)
            res = ctypes.windll.mpr.WNetGetConnectionW(
                ctypes.c_wchar_p(drive), buf, ctypes.byref(size))
            if res == 0 and buf.value:
                unc = buf.value.rstrip("\\") + rest
                try:
                    if os.path.exists(unc):
                        return unc
                except Exception:
                    pass
                return unc # kembalikan unc meskipun os.path.exists tertunda
        except Exception:
            pass

    # 2. Cek Network Shortcuts di AppData (lokasi 'This PC')
    try:
        net_locs = get_network_locations()
        base_name = os.path.basename(target_path).lower()
        for loc in net_locs:
            if base_name in loc.lower() or target_path.lower() in loc.lower():
                try:
                    if os.path.exists(loc):
                        return loc
                except Exception:
                    pass
    except Exception:
        pass

    return target_path


def get_network_roots():
    """HANYA lokasi jaringan tujuan yang ditentukan:
    1. T:\\16.Harian
    2. Z:\\
    Dipakai untuk cakupan pencarian cepat (tanpa memindai drive lokal)."""
    hasil = [_resolve_target_path(p) for p in NETWORK_TARGET_LOCATIONS]
    # buang duplikat (huruf besar/kecil & garis miring akhir)
    seen, unik = set(), []
    for d in hasil:
        kunci = d.rstrip("\\").lower()
        if kunci not in seen:
            seen.add(kunci)
            unik.append(d)
    return unik


def get_search_roots(include_network=True, network_only=False):
    """Daftar folder awal pencarian.
    network_only=True : HANYA lokasi jaringan (drive jaringan berhuruf
              yang terhubung + lokasi 'This PC'); drive lokal tidak
              dipindai sehingga pencarian jauh lebih cepat.
    Selain itu:
    Windows : semua drive terpasang (C:\\, D:\\, ...) + bila diminta,
              drive jaringan berhuruf dan lokasi jaringan yang ditambahkan
              di 'This PC' (\\\\server\\share\\...).
              Hanya drive CD/DVD yang dilewati agar tidak muncul dialog
              "tidak ada disk".
    Lainnya : folder Home pengguna."""
    if network_only:
        return get_network_roots()
    if sys.platform.startswith("win"):
        drives = []
        try:
            import ctypes
            bitmask = ctypes.windll.kernel32.GetLogicalDrives()
            for i, letter in enumerate(string.ascii_uppercase):
                if bitmask & (1 << i):
                    drives.append(letter + ":\\")
        except Exception:
            drives = [l + ":\\" for l in string.ascii_uppercase
                      if os.path.exists(l + ":\\")]
        hasil = []
        for d in drives:
            try:
                import ctypes
                tipe = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(d))
                if tipe == DRIVE_CDROM:
                    continue          # drive CD/DVD kosong memicu dialog
                if tipe == DRIVE_REMOTE and not include_network:
                    continue          # drive jaringan diminta dilewati
            except Exception:
                pass
            hasil.append(d)
        if include_network:
            hasil.extend(get_network_roots())
        # buang duplikat (huruf besar/kecil & garis miring akhir)
        seen, unik = set(), []
        for d in hasil:
            kunci = d.rstrip("\\").lower()
            if kunci in seen:
                continue
            seen.add(kunci)
            unik.append(d)
        return unik
    return [os.path.expanduser("~")]


def _drive_is_remote(drive_letter_root):
    """True bila drive berhuruf (mis. 'Z:\\') adalah drive jaringan."""
    if not sys.platform.startswith("win"):
        return False
    try:
        import ctypes
        return ctypes.windll.kernel32.GetDriveTypeW(
            ctypes.c_wchar_p(drive_letter_root)) == DRIVE_REMOTE
    except Exception:
        return False


def make_skip_checker(skip_extra, skip_npb=True):
    """Kembalikan fungsi cek(abs_path, nama) -> True bila folder dilewati.

    skip_npb=True (bawaan): setiap folder yang namanya mengandung salah
    satu kata pada SKIP_LABELS ('npb', 'g251', 'g288', 'depo', 'igr' -
    tidak peduli huruf besar/kecil) dilewati dan tidak dibuka."""
    names = set(ALWAYS_SKIP)
    if skip_extra:
        names |= EXTRA_SKIP
    labels = SKIP_LABELS if skip_npb else ()

    def skip_dir(abs_path, name):
        low = name.lower()
        if low in names or low.startswith("$"):   # $Recycle.Bin dkk.
            return True
        for kw in labels:                          # NPB/G251/G288/Depo/IGR
            if kw in low:
                return True
        if skip_extra and low.startswith("."):    # .git, .cache, dkk.
            return True
        p = abs_path.replace("\\", "/").rstrip("/").lower()
        for u in UNIX_SKIP:
            if p == u or p.startswith(u + "/"):
                return True
        return False

    return skip_dir


def unique_destination(dest_path):
    """(Mode lama) Bila nama file sudah ada di folder output, tambah
    akhiran (1), (2), ...  Hanya dipakai bila mode replace dimatikan."""
    if not os.path.exists(dest_path):
        return dest_path
    base, ext = os.path.splitext(dest_path)
    i = 1
    while True:
        cand = "{}({}){}".format(base, i, ext)
        if not os.path.exists(cand):
            return cand
        i += 1


def _same_file(a, b):
    """True bila path a dan b menunjuk file yang SAMA PERSIS.
    Aman untuk Windows yang tidak mempedulikan huruf besar/kecil."""
    try:
        if os.path.samefile(a, b):
            return True
    except (OSError, ValueError, AttributeError):
        pass
    try:
        return (os.path.normcase(os.path.abspath(a)) ==
                os.path.normcase(os.path.abspath(b)))
    except Exception:
        return False


def index_same_named_files(dest_dir):
    """Pindai `dest_dir` BESERTA SELURUH SUBFOLDERNYA (rekursif) lalu
    kembalikan indeks: nama_file_kecil -> daftar path lengkap.
    Dipakai untuk menemukan file bernama sama yang akan direplace."""
    index = {}
    if not dest_dir or not os.path.isdir(dest_dir):
        return index
    for root, _dirs, files in os.walk(dest_dir):
        try:
            for fn in files:
                index.setdefault(fn.strip().lower(), []).append(
                    os.path.join(root, fn))
        except OSError:
            continue        # subfolder bermasalah, lewati saja
    return index


def _urutkan_untuk_replace(paths):
    """Urutkan path sumber: per NAMA FILE yang sama, versi LAMA diproses
    lebih dulu dan versi TERBARU paling akhir - sehingga bila ada dua
    file sumber bernama sama yang tercentang sekaligus, versi terbaru
    yang terakhir menimpa (menang)."""
    def kunci(p):
        try:
            m = os.path.getmtime(p)
        except OSError:
            m = float("-inf")       # file hilang/terkunci -> paling awal
        return (os.path.basename(p).strip().lower(), m, p)
    return sorted(paths, key=kunci)


def copy_results(paths, out_dir, on_each=None, replace_same_name=True,
                 on_replace=None):
    """Salin semua file ke out_dir.

    replace_same_name=True (BAWAAN - perilaku baru):
      Sebelum menyalin, folder tujuan BESERTA SELURUH SUBFOLDERNYA
      dipindai. Bila ada file dengan NAMA SAMA (huruf besar/kecil tidak
      dipedulikan), SEMUA file lama tersebut OTOMATIS DIREPLACE (ditimpa)
      dengan file yang disimpan - tanpa dialog konfirmasi dan TANPA
      membuat salinan "nama(1).ext". File baru menggantikan posisi file
      lama, jadi tidak ditambahkan lagi ke folder utama.
    replace_same_name=False (perilaku lama):
      Nama sama di folder utama diberi akhiran (1), (2), ...

    Kembalikan (daftar_berhasil, daftar_gagal, daftar_diganti).
    Setiap penyalinan baru memanggil on_each(src, dst) bila diberikan;
    setiap file lama yang diganti memanggil on_replace(src, path_lama)."""
    os.makedirs(out_dir, exist_ok=True)
    ok, fail, replaced = [], [], []
    if replace_same_name:
        paths = _urutkan_untuk_replace(paths)
        index = index_same_named_files(out_dir)   # dipindai SEKALI di awal
    for p in paths:
        if not os.path.isfile(p):
            fail.append((p, "file tidak ditemukan (mungkin sudah terhapus)"))
            continue
        name = os.path.basename(p)
        dest_root = os.path.join(out_dir, name)
        try:
            if replace_same_name:
                # Cari file bernama sama di folder tujuan + subfolder
                # (indeks dibangun sekali di awal agar cepat).
                existing = [q for q in index.get(name.strip().lower(), [])
                            if not _same_file(q, p)]
                if existing:
                    # REPLACE OTOMATIS: timpa setiap file lama bernama sama.
                    gagal_ganti = False
                    for old in existing:
                        try:
                            shutil.copy2(p, old)  # timpa + bawa tanggal & atribut
                            replaced.append((p, old))
                            if on_replace:
                                on_replace(p, old)
                        except (PermissionError, OSError) as e:
                            fail.append((p, "gagal mengganti {} ({})".format(
                                old, e)))
                            gagal_ganti = True
                    if not gagal_ganti:
                        ok.append((p, existing[0]))
                    continue
                # Tidak ada nama sama di mana pun -> simpan ke folder utama.
                if os.path.exists(dest_root) and _same_file(p, dest_root):
                    ok.append((p, dest_root))  # sumber = tujuan, tidak perlu
                    continue
                shutil.copy2(p, dest_root)
                ok.append((p, dest_root))
                if on_each:
                    on_each(p, dest_root)
                continue
            # Mode replace dimatikan -> perilaku lama (akhir (1), (2), ...)
            dest = unique_destination(dest_root)
            if os.path.exists(dest) and _same_file(p, dest):
                ok.append((p, dest))
                continue
            shutil.copy2(p, dest)   # copy2 juga membawa tanggal & atribut file
            ok.append((p, dest))
            if on_each:
                on_each(p, dest)
        except (PermissionError, OSError) as e:
            fail.append((p, str(e)))
    return ok, fail, replaced


# ------------------------------------------------------------------
# Hari-H: acuan kedekatan tanggal modifikasi
# ------------------------------------------------------------------
HARI_H_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y",
                  "%Y-%m-%d", "%d-%m-%y", "%d/%m/%y")


def parse_hari_h(raw):
    """Parsing tanggal Hari-H dari teks pengguna.
    Kembalikan datetime pada jam 12:00 (siang) agar file yang dimodifikasi
    KAPAN PUN pada hari itu tetap paling dekat, atau None bila tidak valid."""
    s = (raw or "").strip()
    if not s:
        return None
    for f in HARI_H_FORMATS:
        try:
            d = datetime.strptime(s, f)
            return d.replace(hour=12, minute=0, second=0, microsecond=0)
        except ValueError:
            continue
    return None


def is_within_hari_h_window(path, target):
    """True bila tanggal modifikasi file adalah Hari-H atau satu hari sebelumnya."""
    if target is None:
        return True
    try:
        modified_date = datetime.fromtimestamp(os.path.getmtime(path)).date()
    except OSError:
        return False
    hari_h = target.date()
    return hari_h - timedelta(days=1) <= modified_date <= hari_h


def format_selisih(delta):
    """Selisih waktu dalam bentuk mudah dibaca, mis. '2 hari 3 jam'."""
    total = abs(delta).total_seconds()
    hari = int(total // 86400)
    jam = int((total % 86400) // 3600)
    menit = int((total % 3600) // 60)
    if hari > 0:
        return "{} hari {} jam".format(hari, jam)
    if jam > 0:
        return "{} jam {} menit".format(jam, menit)
    return "{} menit".format(menit)


def rank_by_closeness(paths, target):
    """Urutkan path berdasarkan tanggal modifikasi terbaru.
    Kembalikan (daftar_terurut, terbaik) dengan terbaik = (path, mtime)
    milik file paling baru, atau None bila tidak ada yang bisa dibaca."""
    items = []
    for p in paths:
        try:
            m = os.path.getmtime(p)
        except OSError:
            m = None          # file hilang/terkunci -> ditaruh paling akhir
        items.append((p, m))
    # Prioritaskan file dengan tanggal modifikasi paling baru.
    # Hasil sudah dibatasi ke Hari-H dan H-1 saat proses pencarian.
    items.sort(key=lambda t: float("-inf") if t[1] is None else t[1],
               reverse=True)
    best = items[0] if items and items[0][1] is not None else None
    return [p for p, _ in items], best


def filter_latest_per_name(paths):
    """Saring daftar path: per NAMA FILE (tanpa mempedulikan huruf
    besar/kecil), hanya sisakan yang tanggal modifikasinya PALING BARU.
    Berguna saat nama file yang sama ditemukan di banyak folder cadangan.
    Kembalikan (daftar_terfilter, jumlah_versi_lama_yang_disembunyikan)."""
    best = {}        # nama_file_bawah -> (mtime, path)
    urutan = []      # nama sesuai urutan kemunculan pertama
    for p in paths:
        name = os.path.basename(p).lower()
        try:
            m = os.path.getmtime(p)
        except OSError:
            m = float("-inf")   # file hilang/terkunci -> prioritas terendah
        if name not in best:
            urutan.append(name)
            best[name] = (m, p)
        elif m > best[name][0]:
            best[name] = (m, p)   # versi lebih baru menang
    filtered = [best[n][1] for n in urutan]
    return filtered, len(paths) - len(filtered)


# ------------------------------------------------------------------
# Mesin pencarian (bisa dipakai tanpa GUI, mudah diuji)
# ------------------------------------------------------------------
class Searcher:
    """Mencari file yang NAMANYA MENGANDUNG kata kunci (tidak peduli
    besar/kecil huruf) di seluruh folder di bawah `roots`.

    Bila `target` (Hari-H) diisi, hanya subfolder dengan Date Modified
    Hari-H atau H-1 yang dipindai; folder H-2 dan lebih lama dilewati.
    Hasil file diprioritaskan dari tanggal modifikasi paling baru."""

    def __init__(self, roots, query, skip_extra=True, max_results=MAX_RESULTS,
                 target=None, prune_days=None, skip_npb=True):
        self.roots = list(roots)
        self.query = query.strip().lower()
        self.skip_extra = skip_extra
        self.skip_npb = skip_npb
        self.max_results = max_results
        # Prioritas & pemangkasan folder memakai tanggal ubah folder:
        #   target     = Hari-H; folder terdekat dipindai lebih dulu
        #   prune_days = folder yang terakhir diubah lebih dari X hari
        #                SEBELUM Hari-H dilewati (root awal tidak dipangkas)
        self.target = target
        self.target_ts = target.timestamp() if target is not None else None
        self.prune_days = (float(prune_days)
                           if (prune_days and target is not None) else None)
        self.prune_cutoff = (self.target_ts - self.prune_days * 86400.0
                             if self.prune_days is not None else None)
        self.pruned_dirs = 0
        self.cancel = threading.Event()
        self.found = []            # daftar path lengkap yang cocok
        self.dirs_scanned = 0
        self.files_seen = 0
        self.current_dir = ""
        self.finish_reason = "done"    # "done" | "cancel" | "cap"
        self.on_found = None       # callback(path_ditemukan)
        self.on_progress = None    # callback(folder_terakhir)

    def _dir_key(self, path):
        """Kunci prioritas heap: 0.0 bila tanpa acuan Hari-H (urutan masuk
        biasa); selisih detik folder ke Hari-H bila ada; inf bila tanggal
        folder tidak terbaca (dipindai paling akhir)."""
        if self.target_ts is None:
            return 0.0
        try:
            return abs(os.path.getmtime(path) - self.target_ts)
        except OSError:
            return float("inf")

    def run(self):
        """Jalankan pencarian (blocking). Kembalikan daftar path yang cocok."""
        skip_dir = make_skip_checker(self.skip_extra, self.skip_npb)
        heap = []                    # (kunci_prioritas, urutan_masuk, folder)
        seq = 0
        for r in self.roots:
            # folder awal (root) TIDAK dipangkas berdasarkan tanggalnya
            # agar lokasi jaringan yang aktif di dalamnya tetap terjangkau
            heapq.heappush(heap, (self._dir_key(r), seq, r))
            seq += 1
        while heap:
            if self.cancel.is_set():
                if self.finish_reason == "done":
                    self.finish_reason = "cancel"
                break
            _key, _seq, current = heapq.heappop(heap)
            self.current_dir = current
            try:
                # Coba pastikan folder bisa dibaca, jika gagal tangkap error dan catat ke log/progres
                with os.scandir(current) as it:
                    for entry in it:
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                if skip_dir(entry.path, entry.name):
                                    continue
                                m = None
                                if self.target_ts is not None:
                                    try:
                                        m = entry.stat(
                                            follow_symlinks=False).st_mtime
                                    except OSError:
                                        m = None
                                # Saat Hari-H diisi, hanya buka folder yang
                                # Date Modified-nya berada pada Hari-H atau H-1.
                                # Folder H-2 dan yang lebih lama langsung dilewati.
                                if self.target is not None:
                                    if m is None:
                                        self.pruned_dirs += 1
                                        continue
                                    folder_date = datetime.fromtimestamp(m).date()
                                    hari_h = self.target.date()
                                    if not (hari_h - timedelta(days=1)
                                            <= folder_date <= hari_h):
                                        self.pruned_dirs += 1
                                        continue
                                if self.target_ts is None:
                                    key = 0.0
                                elif m is not None:
                                    key = abs(m - self.target_ts)
                                else:
                                    key = float("inf")
                                heapq.heappush(heap, (key, seq, entry.path))
                                seq += 1
                            else:
                                self.files_seen += 1
                                if self.query in entry.name.lower():
                                    # Bila Hari-H diisi, hanya terima file yang
                                    # dimodifikasi pada Hari-H atau H-1.
                                    if not is_within_hari_h_window(
                                            entry.path, self.target):
                                        continue
                                    self.found.append(entry.path)
                                    if self.on_found:
                                        self.on_found(entry.path)
                                    if len(self.found) >= self.max_results:
                                        self.finish_reason = "cap"
                                        self.cancel.set()
                                        break
                        except OSError:
                            continue     # file rusak/terkunci, lewati saja
            except OSError as e:
                if self.on_progress:
                    self.on_progress("GAGAL AKSES: {} ({})".format(current, e))
            self.dirs_scanned += 1
            if self.on_progress and self.dirs_scanned % LOG_EVERY_N_DIRS == 0:
                self.on_progress(current)
        return self.found


# ------------------------------------------------------------------
# Penyimpanan pengaturan (mengingat folder output terakhir)
# ------------------------------------------------------------------
def config_path():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Salin_File_Otomatis", "config.json")


def load_config():
    try:
        with open(config_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_config(cfg):
    try:
        data = load_config()
        data.update(cfg)
        os.makedirs(os.path.dirname(config_path()), exist_ok=True)
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass   # pengaturan boleh gagal simpan, aplikasi tetap jalan


# ------------------------------------------------------------------
# Antarmuka pengguna (GUI)
# ------------------------------------------------------------------
if TK_OK:

    class App:
        def __init__(self, root):
            self.root = root
            root.title(APP_TITLE + " - cari file lalu salin")
            root.geometry("860x880")
            root.minsize(780, 760)

            self.q = queue.Queue()          # antrean pesan dari thread pekerja
            self.searcher = None
            self.results = []               # path hasil pencarian terakhir
            self.busy = False
            self.copied_n = 0
            self.harih_target = None        # datetime acuan Hari-H (bila diisi)
            # himpunan path yang sengaja di-uncheck oleh pengguna;
            # dipakai agar pilihan tidak hilang saat hasil diurutkan ulang.
            self.user_unchecked_paths = set()
            self.search_history = []       # riwayat kata kunci pencarian

            self.query_var = tk.StringVar()
            self.out_dir = tk.StringVar()
            self.skip_var = tk.BooleanVar(value=True)
            self.npb_var = tk.BooleanVar(value=True)   # lewati folder 'NPB'
            self.latest_var = tk.BooleanVar(value=True)  # hanya yang terbaru
            self.replace_var = tk.BooleanVar(value=True)  # ganti file nama sama saat simpan
            self.scope_var = tk.StringVar(value="net")   # "net" | "all"
            self.harih_var = tk.StringVar(value=datetime.now().strftime("%d-%m-%Y"))
            self.status = tk.StringVar(
                value="Siap. Ketik nama file lalu klik 'Cari File'.")

            cfg = load_config()
            if cfg.get("scope") in ("net", "net_t", "net_z", "all"):
                self.scope_var.set(cfg["scope"])
            elif isinstance(cfg.get("network_only"), bool):
                self.scope_var.set("net" if cfg["network_only"] else "all")
            if isinstance(cfg.get("skip_npb"), bool):
                self.npb_var.set(cfg["skip_npb"])
            if isinstance(cfg.get("latest_only"), bool):
                self.latest_var.set(cfg["latest_only"])
            if isinstance(cfg.get("replace_same_name"), bool):
                self.replace_var.set(cfg["replace_same_name"])
            # RIWAYAT: muat riwayat pencarian & isi nama terakhir otomatis
            if isinstance(cfg.get("search_history"), list):
                self.search_history = [str(x).strip()
                                       for x in cfg["search_history"]
                                       if isinstance(x, str) and str(x).strip()]
            if self.search_history:
                self.query_var.set(self.search_history[0])
                self.status.set(
                    "Siap. Nama file terakhir '{}' sudah terisi - langsung "
                    "klik 'Cari File', atau klik panah di kotak nama file "
                    "untuk memilih dari {} riwayat pencarian.".format(
                        self.search_history[0], len(self.search_history)))
            if cfg.get("out_dir") and os.path.isdir(cfg["out_dir"]):
                self.out_dir.set(cfg["out_dir"])
            # Tanggal Hari-H selalu otomatis diisi tanggal hari ini saat program dibuka
            self.harih_var.set(datetime.now().strftime("%d-%m-%Y"))

            self._build_ui()
            if self.search_history:
                self._log("Riwayat pencarian dimuat: {} kata kunci "
                          "tersimpan.".format(len(self.search_history)))
            root.protocol("WM_DELETE_WINDOW", self.on_close)
            self.root.after(100, self._poll)

        # ---------- konstruksi tampilan ----------
        def _build_ui(self):
            # baris status di bagian bawah jendela (dipack dulu agar
            # tidak tersesat saat frame utama mengembang)
            lbl_status = ttk.Label(self.root, textvariable=self.status,
                                   relief="sunken", anchor="w",
                                   padding=(8, 3))
            lbl_status.pack(fill="x", side="bottom")
            main = ttk.Frame(self.root, padding=12)
            main.pack(fill="both", expand=True)

            # --- input pencarian ---
            ttk.Label(main, text="Nama file yang dicari:",
                      font=("Segoe UI", 10, "bold")).pack(anchor="w")
            row1 = ttk.Frame(main)
            row1.pack(fill="x", pady=(4, 0))
            # Combobox: bisa diketik manual ATAU dipilih dari riwayat
            self.e_query = ttk.Combobox(row1, width=46,
                                        textvariable=self.query_var,
                                        values=self.search_history)
            self.e_query.pack(side="left")
            self.e_query.bind("<Return>", lambda e: self.on_search())
            # memilih dari riwayat langsung memulai pencarian
            self.e_query.bind("<<ComboboxSelected>>",
                              lambda e: self.on_search())
            self.btn_search = ttk.Button(row1, text="Cari File",
                                         command=self.on_search)
            self.btn_search.pack(side="left", padx=(8, 4))
            self.btn_stop = ttk.Button(row1, text="Berhenti",
                                       command=self.on_cancel, state="disabled")
            self.btn_stop.pack(side="left")
            self.btn_hist_del = ttk.Button(row1, text="Hapus Riwayat",
                                           command=self.on_clear_history)
            self.btn_hist_del.pack(side="left", padx=(8, 0))
            ttk.Checkbutton(main, variable=self.skip_var,
                            text="Lewati folder sistem & program (Windows, "
                                 "Program Files, AppData, Recycle Bin) - "
                                 "pencarian jauh lebih cepat"
                            ).pack(anchor="w")
            ttk.Checkbutton(main, variable=self.npb_var,
                            text="Lewati folder yang namanya mengandung "
                                 "'NPB', 'G251', 'G288', 'Depo', atau 'IGR' "
                                 "(folder tidak dibuka / tidak dipindai)"
                            ).pack(anchor="w")
            ttk.Checkbutton(main, variable=self.latest_var,
                            text="Tampilkan hanya file TERBARU per nama "
                                 "(versi lama dengan nama sama disembunyikan)"
                            ).pack(anchor="w")
            ttk.Checkbutton(main, variable=self.replace_var,
                            text="Saat simpan: file dengan NAMA SAMA di folder "
                                 "tujuan & SUBFOLDERNYA otomatis DIGANTI "
                                 "(replace) - tidak dibuat salinan 'nama(1).ext'"
                            ).pack(anchor="w")
            # --- cakupan pencarian: lokasi jaringan tujuan / per lokasi / semua drive ---
            ttk.Label(main, text="Cakupan pencarian:",
                      font=("Segoe UI", 10, "bold")).pack(anchor="w",
                                                          pady=(8, 0))
            ttk.Radiobutton(
                main, variable=self.scope_var, value="net",
                text="Semua lokasi jaringan tujuan (1. T:\\16.Harian & "
                     "2. Z:\\) - PALING CEPAT").pack(anchor="w")
            ttk.Radiobutton(
                main, variable=self.scope_var, value="net_t",
                text="1. Hanya T:\\16.Harian").pack(anchor="w")
            ttk.Radiobutton(
                main, variable=self.scope_var, value="net_z",
                text="2. Hanya Z:\\"
                ).pack(anchor="w")
            ttk.Radiobutton(
                main, variable=self.scope_var, value="all",
                text="Semua drive komputer + lokasi jaringan (T:\\16.Harian "
                     "& Z:\\) - paling menyeluruh, lebih lambat").pack(anchor="w")

            # --- Hari-H: acuan kedekatan tanggal modifikasi ---
            ttk.Label(main, text="Tanggal Hari-H (otomatis hari ini, format 25-12-2026):"
                      ).pack(anchor="w", pady=(8, 0))
            rowH = ttk.Frame(main)
            rowH.pack(fill="x", pady=(4, 0))
            self.e_harih = ttk.Entry(rowH, width=14, textvariable=self.harih_var)
            self.e_harih.pack(side="left")

            # --- folder simpan (output) ---
            ttk.Label(main, text="Folder simpan / output (tempat salinan "
                                 "dikumpulkan):",
                      font=("Segoe UI", 10, "bold")).pack(anchor="w",
                                                          pady=(10, 0))
            row2 = ttk.Frame(main)
            row2.pack(fill="x", pady=(4, 0))
            ttk.Entry(row2, textvariable=self.out_dir).pack(side="left",
                                                            fill="x", expand=True)
            ttk.Button(row2, text="Pilih Folder Simpan...",
                       command=self.on_pick_out).pack(side="left", padx=(8, 0))

            # --- tombol aksi ---
            row3 = ttk.Frame(main)
            row3.pack(fill="x", pady=10)
            self.btn_copy = ttk.Button(row3, text="Simpan File yang Dipilih...",
                                       command=self.on_copy, state="disabled")
            self.btn_copy.pack(side="left")
            self.btn_open_out = ttk.Button(row3, text="Buka Folder Output",
                                           command=self._open_output)
            self.btn_open_out.pack(side="left", padx=(8, 0))

            # --- hasil pencarian ---
            box = ttk.LabelFrame(main, text="Hasil pencarian", padding=6)
            box.pack(fill="both", expand=True, pady=(0, 8))

            # gambar checkbox dibuat dengan PhotoImage.put (tanpa PIL)
            # disimpan di self agar tidak di-GC oleh Python
            self.img_unchecked, self.img_checked = self._make_checkbox_images()

            lst = ttk.Frame(box)
            lst.pack(fill="both", expand=True)
            # Treeview dengan dua kolom: #0 (gambar checkbox) + "path"
            self.tree = ttk.Treeview(lst, columns=("path",),
                                     show="tree headings", height=10,
                                     selectmode="browse")
            self.tree.heading("#0", text="")
            self.tree.heading("path", text="Lokasi file")
            self.tree.column("#0", width=40, stretch=False, anchor="center")
            self.tree.column("path", anchor="w")
            sb = ttk.Scrollbar(lst, orient="vertical", command=self.tree.yview)
            self.tree.config(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            self.tree.pack(side="left", fill="both", expand=True)
            # klik kiri pada kolom #0 -> toggle checkbox
            self.tree.bind("<Button-1>", self.on_tree_click)
            # klik dua kali (di mana pun pada baris) -> buka lokasi file
            self.tree.bind("<Double-Button-1>", self.on_open_location)

            # baris aksi pilihan: Pilih Semua / Kosongkan Pilihan + status
            row_sel = ttk.Frame(box)
            row_sel.pack(fill="x", pady=(4, 0))
            ttk.Button(row_sel, text="Pilih Semua",
                       command=lambda: self._tree_set_all(True)
                       ).pack(side="left")
            ttk.Button(row_sel, text="Kosongkan Pilihan",
                       command=lambda: self._tree_set_all(False)
                       ).pack(side="left", padx=(4, 0))
            self.sel_count_var = tk.StringVar(
                value="0 dari 0 file dipilih untuk disalin")
            ttk.Label(row_sel, textvariable=self.sel_count_var
                      ).pack(side="left", padx=(8, 0))

            # --- log aktivitas ---
            lbox = ttk.LabelFrame(main, text="Log aktivitas", padding=6)
            lbox.pack(fill="both", expand=True)
            self.txt = tk.Text(lbox, height=9, state="disabled",
                               font=("Consolas", 9))
            sb2 = ttk.Scrollbar(lbox, orient="vertical", command=self.txt.yview)
            self.txt.config(yscrollcommand=sb2.set)
            sb2.pack(side="right", fill="y")
            self.txt.pack(side="left", fill="both", expand=True)

        # ---------- aksi pengguna ----------
        def on_search(self):
            if self.busy:
                return
            q = clean_query(self.e_query.get())
            if not q:
                messagebox.showwarning(
                    APP_TITLE, "Ketik dulu nama file yang ingin dicari.")
                return
            # validasi tanggal Hari-H
            target = None
            raw_h = self.harih_var.get().strip()
            if raw_h:
                target = parse_hari_h(raw_h)
                if target is None:
                    messagebox.showwarning(
                        APP_TITLE,
                        "Format tanggal Hari-H tidak dikenali: '{}'\n"
                        "Gunakan misalnya 25-12-2026, atau kosongkan.".format(raw_h))
                    return
            self.harih_target = target
            prune_days = None
            scope = self.scope_var.get()
            network_only = scope in ("net", "net_t", "net_z")
            if scope == "net_t":
                roots = [_resolve_target_path(r"T:\16. DATA HARIAN\2026")]
            elif scope == "net_z":
                roots = [_resolve_target_path("Z:\\\")]
            else:
                roots = get_search_roots(network_only=network_only)
            if not roots:
                if network_only:
                    messagebox.showerror(
                        APP_TITLE,
                        "Lokasi jaringan tujuan tidak terdeteksi / belum terhubung:\n"
                        "1. T:\\16.Harian\n"
                        "2. Z:\\\n\n"
                        "Pastikan drive jaringan T: dan Z: sudah terhubung di 'This PC'.\n\n"
                        "Bila file juga mungkin tersimpan di komputer ini, "
                        "ganti Cakupan pencarian menjadi 'Semua drive "
                        "komputer + lokasi jaringan'.")
                else:
                    messagebox.showerror(APP_TITLE,
                                         "Tidak ada drive atau lokasi yang "
                                         "bisa dipindai.")
                return
            self.busy = True
            # RIWAYAT: catat kata kunci agar bisa dipilih lagi tanpa mengetik
            self.search_history = tambah_riwayat(self.search_history, q)
            self.e_query.config(values=self.search_history)
            self._clear_results()
            self.btn_search.config(state="disabled")
            self.btn_stop.config(state="normal")
            self.btn_copy.config(state="disabled")
            if scope == "net":
                self._log("Cakupan: Lokasi jaringan tujuan (T:\\16.Harian & Z:\\).")
            elif scope == "net_t":
                self._log("Cakupan: 1. Hanya T:\\16.Harian.")
            elif scope == "net_z":
                self._log("Cakupan: 2. Hanya Z:\\.")
            else:
                self._log("Cakupan: semua drive komputer + lokasi jaringan (T:\\16.Harian & Z:\\).")
                net_roots = [r for r in roots if r.startswith("\\\\") or
                             _drive_is_remote(r) or
                             r.rstrip("\\").lower() in (r"t:\16. data harian\2026", "z:")]
                if net_roots:
                    self._log("Lokasi jaringan ikut dipindai: " +
                              ", ".join(net_roots))
            if self.npb_var.get():
                self._log("Folder yang namanya mengandung 'NPB', 'G251', "
                          "'G288', 'Depo', atau 'IGR' dilewati (tidak dibuka).")
            self._log("Pencarian dimulai: '{}' di: {}".format(q, ", ".join(roots)))
            if target is not None:
                self._log("Acuan Hari-H: {} (hasil dibatasi ke Hari-H dan H-1; "
                          "diurutkan dari yang paling baru).".format(
                              target.strftime("%d-%m-%Y %H:%M")))
            save_config({"network_only": network_only,
                         "scope": scope,
                         "hari_h": raw_h,
                         "skip_npb": self.npb_var.get(),
                         "latest_only": self.latest_var.get(),
                         "replace_same_name": self.replace_var.get(),
                         "search_history": self.search_history})
            self.searcher = Searcher(
                roots, q, skip_extra=self.skip_var.get(),
                target=target, prune_days=prune_days,
                skip_npb=self.npb_var.get())
            self.searcher.on_found = lambda p: self.q.put(("found", p))
            self.searcher.on_progress = lambda d: self.q.put(("progress", d))
            threading.Thread(target=self._search_worker, daemon=True).start()

        def on_cancel(self):
            if self.searcher:
                self.searcher.cancel.set()
                self._log("Meminta berhenti... menunggu pencarian berhenti.")

        def on_clear_history(self):
            """Hapus seluruh riwayat pencarian (dengan konfirmasi)."""
            if not self.search_history:
                messagebox.showinfo(APP_TITLE,
                                    "Riwayat pencarian masih kosong.")
                return
            if messagebox.askyesno(
                    APP_TITLE,
                    "Hapus semua {} riwayat pencarian?".format(
                        len(self.search_history))):
                self.search_history = []
                save_config({"search_history": []})
                self.e_query.config(values=[])
                self._log("Riwayat pencarian dihapus.")

        def on_pick_out(self):
            start = self.out_dir.get() or os.path.expanduser("~")
            if not os.path.isdir(start):
                start = os.path.expanduser("~")
            d = filedialog.askdirectory(parent=self.root,
                                        title="Pilih folder output",
                                        initialdir=start)
            if d:
                self.out_dir.set(d)
                save_config({"out_dir": d})
                self._log("Folder output diatur ke: " + d)

        def on_copy(self):
            if self.busy:
                return
            paths_to_copy = self._checked_paths()
            if not paths_to_copy:
                messagebox.showwarning(
                    APP_TITLE,
                    "Tidak ada file yang dipilih untuk disalin.\n\n"
                    "Centang kotak kecil di sebelah kiri file yang "
                    "ingin disalin, atau klik tombol 'Pilih Semua'.")
                return
            # FITUR: pilih folder tujuan SETELAH pencarian selesai.
            # Dialog selalu dibuka (bukan hanya saat folder belum diatur)
            # sehingga pengguna bebas menentukan tujuan setiap kali menyalin.
            # Folder yang sebelumnya dipakai dipakai sebagai titik awal dialog.
            start = self.out_dir.get().strip() or os.path.expanduser("~")
            if not os.path.isdir(start):
                start = os.path.expanduser("~")
            d = filedialog.askdirectory(
                parent=self.root,
                title="Pilih folder tempat menyalin {} file".format(
                    len(paths_to_copy)),
                initialdir=start)
            if not d:
                # pengguna batal memilih folder -> jangan salin
                self._log("Penyalinan dibatalkan: tidak ada folder tujuan dipilih.")
                return
            out = d
            self.out_dir.set(out)
            save_config({"out_dir": out,
                         "replace_same_name": self.replace_var.get()})
            self._log("Folder tujuan dipilih: " + out)
            if self.replace_var.get():
                self._log("Mode simpan: file dengan nama sama di folder "
                          "tujuan & SUBFOLDERNYA akan OTOMATIS DIGANTI "
                          "(replace) dengan versi baru.")
            else:
                self._log("Mode simpan: file dengan nama sama diberi akhiran "
                          "(1), (2), ... (replace dimatikan).")
            self.busy = True
            self.copied_n = 0
            self.btn_copy.config(state="disabled")
            self.btn_search.config(state="disabled")
            self.btn_stop.config(state="disabled")
            self._log("Menyalin {} file (dari {} hasil) ke: {}".format(
                len(paths_to_copy), len(self.results), out))
            threading.Thread(target=self._copy_worker,
                             args=(paths_to_copy, out, len(paths_to_copy)),
                             daemon=True).start()

        def on_open_location(self, _event=None):
            sel = self.tree.selection()
            if not sel:
                return
            item = sel[0]
            values = self.tree.item(item, "values")
            if not values:
                return
            p = values[0]
            try:
                if sys.platform.startswith("win"):
                    subprocess.Popen('explorer /select,"{}"'.format(
                        os.path.normpath(p)))
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", "-R", p])
                else:
                    subprocess.Popen(["xdg-open", os.path.dirname(p)])
            except Exception as e:
                self._log("Tidak bisa membuka lokasi: {}".format(e))

        def on_close(self):
            if self.searcher:
                self.searcher.cancel.set()
            self.root.destroy()

        def _open_output(self):
            d = self.out_dir.get().strip()
            if not d or not os.path.isdir(d):
                messagebox.showinfo(APP_TITLE,
                                    "Pilih folder output terlebih dahulu.")
                return
            try:
                if sys.platform.startswith("win"):
                    os.startfile(d)
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", d])
                else:
                    subprocess.Popen(["xdg-open", d])
            except Exception as e:
                self._log("Tidak bisa membuka folder: {}".format(e))

        # ---------- thread pekerja ----------
        def _search_worker(self):
            res = self.searcher.run()
            self.q.put(("done_search", {
                "reason": self.searcher.finish_reason,
                "count": len(res),
                "dirs": self.searcher.dirs_scanned,
                "files": self.searcher.files_seen,
                "pruned": self.searcher.pruned_dirs,
            }))

        def _copy_worker(self, paths, out, total):
            def each(src, dst):
                self.copied_n += 1
                self.q.put(("log", "[{}/{}] {}  ->  {}".format(
                    self.copied_n, total, src, dst)))
                self.q.put(("copy_progress", self.copied_n))

            def ganti(src, old_path):
                self.copied_n += 1
                self.q.put(("log", "REPLACE: '{}' otomatis ditimpa dengan "
                                   "versi baru dari '{}'".format(old_path,
                                                                 src)))
                self.q.put(("copy_progress", self.copied_n))

            if self.replace_var.get():
                self.q.put(("log", "Memeriksa folder tujuan beserta seluruh "
                                   "subfoldernya untuk mencari file bernama "
                                   "sama..."))
            ok, fail, replaced = copy_results(
                paths, out, on_each=each,
                replace_same_name=self.replace_var.get(),
                on_replace=ganti)
            save_config({"out_dir": out})
            self.q.put(("done_copy", {"ok": ok, "fail": fail,
                                      "replaced": replaced,
                                      "out": out, "total": total}))

        # ---------- pembaruan tampilan dari antrean ----------
        def _poll(self):
            try:
                while True:
                    kind, payload = self.q.get_nowait()
                    if kind == "log":
                        self._log(payload)
                    elif kind == "found":
                        self.results.append(payload)
                        self._tree_add(payload,
                                       checked=(payload not in
                                                self.user_unchecked_paths))
                        self._set_counts()
                    elif kind == "progress":
                        self._set_counts()
                    elif kind == "copy_progress":
                        self.status.set("Menyalin {}/{} file...".format(
                            payload, max(self.copied_n, payload)))
                    elif kind == "done_search":
                        self._finish_search(payload)
                    elif kind == "done_copy":
                        self._finish_copy(payload)
            except queue.Empty:
                pass
            self.root.after(100, self._poll)

        # ---------- util tampilan ----------
        def _clear_results(self):
            self.results.clear()
            self.user_unchecked_paths.clear()
            self.tree.delete(*self.tree.get_children(""))
            self._update_sel_count()

        def _make_checkbox_images(self):
            """Buat dua PhotoImage (kosong & tercentang) tanpa PIL."""
            sz = 14

            def build(pixel_func):
                rows = []
                for y in range(sz):
                    row = [pixel_func(x, y) for x in range(sz)]
                    rows.append(" ".join(row))
                img = tk.PhotoImage(width=sz, height=sz)
                img.put("\n".join(rows), to=(0, 0))
                return img

            def unchecked_px(x, y):
                if x == 0 or y == 0 or x == sz - 1 or y == sz - 1:
                    return "#000000"
                return "#ffffff"

            # Bentuk tanda centang sederhana (V tebal)
            check_pixels = {
                # cabang turun
                (2, 6), (3, 7), (4, 8), (5, 9), (6, 10),
                (3, 6), (4, 7), (5, 8), (6, 9), (7, 10),
                # titik bawah
                (7, 10),
                # cabang naik
                (8, 9), (9, 8), (10, 7), (11, 6),
                (8, 10), (9, 9), (10, 8), (11, 7),
                (8, 8), (9, 7), (10, 6), (11, 5),
            }

            def checked_px(x, y):
                if x == 0 or y == 0 or x == sz - 1 or y == sz - 1:
                    return "#000000"
                if (x, y) in check_pixels:
                    return "#000000"
                return "#ffffff"

            return build(unchecked_px), build(checked_px)

        def _tree_add(self, path, checked=True):
            """Tambahkan satu baris hasil ke daftar."""
            iid = str(len(self.tree.get_children("")))
            self.tree.insert(
                "", "end", iid=iid,
                image=(self.img_checked if checked else self.img_unchecked),
                tags=("checked",) if checked else (),
                values=(path,))
            self._update_sel_count()

        def _tree_clear(self):
            self.tree.delete(*self.tree.get_children(""))
            self._update_sel_count()

        def _tree_toggle(self, item):
            """Balik status centang baris yang dirujuk `item`."""
            values = self.tree.item(item, "values")
            if not values:
                return
            path = values[0]
            tags = self.tree.item(item, "tags")
            if "checked" in tags:
                self.tree.item(item, tags=(), image=self.img_unchecked)
                self.user_unchecked_paths.add(path)
            else:
                self.tree.item(item, tags=("checked",), image=self.img_checked)
                self.user_unchecked_paths.discard(path)
            self._update_sel_count()

        def _tree_set_all(self, checked):
            """Centang / kosongkan semua baris sekaligus."""
            for item in self.tree.get_children(""):
                values = self.tree.item(item, "values")
                path = values[0] if values else ""
                if checked:
                    self.tree.item(item, tags=("checked",),
                                   image=self.img_checked)
                    self.user_unchecked_paths.discard(path)
                else:
                    self.tree.item(item, tags=(), image=self.img_unchecked)
                    if path:
                        self.user_unchecked_paths.add(path)
            self._update_sel_count()

        def _checked_paths(self):
            """Daftar path dari baris yang sedang tercentang."""
            paths = []
            for item in self.tree.get_children(""):
                tags = self.tree.item(item, "tags")
                if "checked" in tags:
                    values = self.tree.item(item, "values")
                    if values:
                        paths.append(values[0])
            return paths

        def _update_sel_count(self):
            total = len(self.tree.get_children(""))
            checked = len(self._checked_paths())
            self.sel_count_var.set(
                "{} dari {} file dipilih untuk disalin".format(checked, total))

        def on_tree_click(self, event):
            """Klik pada kolom #0 (gambar) -> toggle centang.
            Klik di luar kolom #0 biarkan diproses default (seleksi baris)."""
            region = self.tree.identify("region", event.x, event.y)
            if region not in ("tree", "cell"):
                return
            col = self.tree.identify_column(event.x)
            if col != "#0":
                return
            item = self.tree.identify_row(event.y)
            if not item:
                return
            self._tree_toggle(item)
            return "break"   # cegah Tk melakukan seleksi default

        def _set_counts(self):
            s = self.searcher
            if s and self.busy:
                self.status.set(
                    "Folder dipindai: {}   |   File diperiksa: {}   |   "
                    "Ditemukan: {}   |   Memindai: {}".format(
                        s.dirs_scanned, s.files_seen, len(self.results),
                        s.current_dir))

        def _finish_search(self, info):
            self.busy = False
            self.btn_search.config(state="normal")
            self.btn_stop.config(state="disabled")
            if info["reason"] == "cancel":
                self._log("Pencarian dibatalkan oleh pengguna.")
            elif info["reason"] == "cap":
                self._log("PERINGATAN: batas {} hasil tercapai sehingga "
                          "pencarian dihentikan. Gunakan kata kunci yang "
                          "lebih spesifik.".format(MAX_RESULTS))
            self._log("Pencarian selesai: {} file cocok ({} folder dipindai, "
                      "{} file diperiksa).".format(info["count"], info["dirs"],
                                                   info["files"]))
            if info.get("pruned"):
                self._log("Folder dilewati karena jauh lebih lama dari "
                          "Hari-H: {} folder.".format(info["pruned"]))
            if self.harih_target is not None:
                self._log("Filter tanggal aktif: hanya file dengan Date Modified "
                          "Hari-H ({}) atau H-1 ({}); tanggal yang lebih lama "
                          "dilewati.".format(
                              self.harih_target.strftime("%d-%m-%Y"),
                              (self.harih_target - timedelta(days=1)).strftime("%d-%m-%Y")))
            if info["count"] > 0:
                self.btn_copy.config(state="normal")
                status_txt = "Ditemukan {} file.".format(info["count"])

                # --- saring: hanya file terbaru per nama (bila dipilih) ---
                if self.latest_var.get():
                    filtered, hidden = filter_latest_per_name(self.results)
                    if hidden:
                        self._log(
                            "Hanya yang terbaru ditampilkan: {} versi lama "
                            "dengan nama sama disembunyikan ({} file "
                            "ditampilkan dari {} hasil).".format(
                                hidden, len(filtered), info["count"]))
                        status_txt += (" {} versi lama disembunyikan."
                                       .format(hidden))
                    self.results = filtered

                # --- pemeringkatan kedekatan ke Hari-H ---
                best = None
                if self.harih_target is not None:
                    self.results, best = rank_by_closeness(
                        self.results, self.harih_target)

                # --- bangun ulang daftar (pertahankan centang pengguna) ---
                self.tree.delete(*self.tree.get_children(""))
                for p in self.results:
                    self._tree_add(p, checked=(p not in
                                               self.user_unchecked_paths))

                if best:
                    idx = self.results.index(best[0])
                    try:
                        self.tree.tag_configure(
                            "best", background="#ffe680")
                        # pertahankan tag "checked" agar tetap ikut
                        # disalin; image tidak terpengaruh oleh tags
                        self.tree.item(str(idx),
                                       tags=("best", "checked"))
                    except Exception:
                        pass
                    t_file = datetime.fromtimestamp(best[1])
                    self._log("PALING DEKAT Hari-H: {}".format(best[0]))
                    self._log("   dimodifikasi: {}   |   selisih ke Hari-H: "
                              "{}".format(
                                  t_file.strftime("%d-%m-%Y %H:%M"),
                                  format_selisih(
                                      t_file - self.harih_target)))
                    status_txt += " Terdekat Hari-H: {} ({}).".format(
                        os.path.basename(best[0]),
                        t_file.strftime("%d-%m-%Y %H:%M"))
                    if self.replace_var.get():
                        self._log("Saat disimpan, file ini akan menggantikan "
                                  "file lama bernama sama di folder tujuan & "
                                  "subfoldernya (replace otomatis).")
                    else:
                        self._log("File terdekat disalin lebih dulu sehingga "
                                  "memperoleh nama asli tanpa akhiran di folder "
                                  "simpan.")
                self.status.set(status_txt + " Centang file yang diinginkan "
                                "lalu klik 'Simpan File yang Dipilih...'.")
                if not self.out_dir.get():
                    messagebox.showinfo(
                        APP_TITLE,
                        "Ditemukan {} file.\n\nLangkah berikutnya:\n"
                        "1. Centang file yang ingin disalin di kotak "
                        "sebelah kiri (semua sudah tercentang secara "
                        "bawaan).\n"
                        "2. Klik 'Simpan File yang Dipilih...' - program "
                        "akan meminta Anda memilih folder tujuan, lalu "
                        "menyalin hanya file yang tercentang ke sana.".format(
                            len(self.results)))
            else:
                self.status.set("Tidak ada file yang cocok.")
                messagebox.showinfo(
                    APP_TITLE,
                    "Tidak ada file yang cocok ditemukan.\n\nCoba:\n"
                    "- kata kunci yang lebih pendek, misal 'laporan'\n"
                    "- ganti Cakupan pencarian menjadi 'Semua drive "
                    "komputer + lokasi jaringan' bila file mungkin "
                    "tersimpan di komputer ini\n"
                    "- hilangkan centang 'Lewati folder sistem & program'\n"
                    "- periksa ejaan nama file")

        def _finish_copy(self, info):
            self.busy = False
            self.btn_search.config(state="normal")
            self.btn_copy.config(state="normal" if self.results else "disabled")
            n, f = len(info["ok"]), len(info["fail"])
            n_replaced = len(info.get("replaced", []))
            if f:
                self._log("Penyalinan selesai: {} berhasil, {} gagal.".format(n, f))
                for p, err in info["fail"]:
                    self._log("GAGAL: {} ({})".format(p, err))
            else:
                self._log("Penyalinan selesai: {} file berhasil disalin.".format(n))
            if n_replaced:
                self._log("TOTAL: {} file lama dengan nama sama di folder "
                          "tujuan & subfoldernya otomatis diganti (replace)."
                          .format(n_replaced))
            if n_replaced:
                self.status.set("Selesai: {} file disalin ({} file lama "
                                "diganti) ke {}".format(n, n_replaced,
                                                        info["out"]))
            else:
                self.status.set("Selesai: {} file disalin ke {}".format(
                    n, info["out"]))
            msg = "Selesai!\n\n{} file berhasil disalin ke:\n{}".format(
                n, info["out"])
            if n_replaced:
                msg += ("\n\n{} file lama dengan NAMA SAMA di folder tujuan "
                        "& subfoldernya otomatis diganti (replace) dengan "
                        "versi baru.".format(n_replaced))
            if f:
                msg += "\n\n{} file gagal disalin (lihat log untuk rinciannya).".format(f)
            if n:
                if messagebox.askyesno(APP_TITLE,
                                       msg + "\n\nBuka folder output sekarang?"):
                    self._open_output()
            else:
                messagebox.showerror(APP_TITLE, msg)

        def _log(self, msg):
            ts = datetime.now().strftime("%H:%M:%S")
            self.txt.config(state="normal")
            self.txt.insert("end", "[{}] {}\n".format(ts, msg))
            self.txt.see("end")
            self.txt.config(state="disabled")


def main():
    if not TK_OK:
        print("ERROR: modul tkinter tidak tersedia di instalasi Python ini.")
        print("Solusi: instal ulang Python dari https://www.python.org/downloads/")
        print("(installer resmi Windows sudah menyertakan tkinter; centang "
              "'tcl/tk and IDLE' saat instalasi).")
        sys.exit(1)
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")   # tampilan asli Windows
    except Exception:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
