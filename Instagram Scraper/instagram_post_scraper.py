import argparse
import ctypes
import html
import importlib
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import time
import traceback
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode, urlparse

NAMA_APP = "instagram_post_scraper"
FOLDER_APP = Path(__file__).resolve().parent
FOLDER_SESI = FOLDER_APP / "sesi_browser"
FOLDER_CHECKPOINT = FOLDER_APP / "checkpoint"
FILE_ERROR = FOLDER_APP / "instagram_post_scraper_error.log"
DAFTAR_BROWSER = [("msedge", "Microsoft Edge"), ("chrome", "Google Chrome"), ("chromium", "Chromium")]
SITUS = "https://www.instagram.com"
ID_APLIKASI_WEB = "936619743392459"
WIB = timezone(timedelta(hours=7))
TANGGAL_MULAI_AWAL = "2026-01-01"
TANGGAL_AKHIR_AWAL = "2026-12-31"
JUMLAH_PER_HALAMAN = 33
JEDA_MIN = 2.0
JEDA_MAKS = 4.0
DETIK_LIMIT = 900
BATAS_GAGAL = 6
BATAS_KENA_LIMIT = 3
DETIK_PROFIL = 15
DETIK_MACET = 20
DETIK_LOGIN = 900
TIPE_DIBLOKIR = {"image", "media", "font"}
EPOCH_IG = 1314220021721
NAMA_COOKIE = ("sessionid", "ds_user_id", "csrftoken")
NAMA_BULAN = [
    "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]
NAMA_TERLARANG = {
    "p", "reel", "reels", "tv", "explore", "accounts", "stories", "direct",
    "about", "developer", "legal", "api", "graphql", "popular", "web", "challenge",
}

PANDUAN = """
  1. Pilih menu 2 dan tempel cookie sessionid dari browser biasa yang sudah
     login Instagram.
  2. Pilih menu 1, lalu isi akun dan tanggal.
     Akun boleh ditulis @namaakun atau https://www.instagram.com/namaakun.
  3. Biarkan jendela browser terbuka sampai selesai.
  4. File Excel tersimpan di folder yang Anda pilih.

  Tanpa login   Bisa, tetapi Instagram hanya memberi sekitar 12 postingan
                terbaru dari akun publik.
  Berhenti      Tekan Ctrl+C. Data yang sudah terkumpul masuk ke Excel.
  Lanjutkan     Isi akun dan tanggal yang sama.

  Login dan cache dihapus otomatis saat aplikasi ditutup, jadi login lagi
  setiap kali membuka aplikasi. Jangan bagikan nilai sessionid.
"""

JS_DATA_HALAMAN = r"""
(kunci) => [...document.querySelectorAll('script[type="application/json"]')]
  .map((s) => s.textContent).filter((t) => t.includes(kunci))
"""

JS_ID_PROFIL = r"""
() => {
  for (const s of document.querySelectorAll('script')) {
    const cocok = s.textContent.match(/"profile_id":"(\d+)"/);
    if (cocok) return cocok[1];
  }
  return '';
}
"""

JS_AMBIL = r"""
async ([alamat, idAplikasi]) => {
  const csrf = (document.cookie.match(/(?:^|; )csrftoken=([^;]+)/) || [])[1] || '';
  try {
    const respons = await fetch(alamat, {
      credentials: 'include',
      signal: AbortSignal.timeout(30000),
      headers: { 'X-IG-App-ID': idAplikasi, 'X-CSRFToken': csrf, 'X-Requested-With': 'XMLHttpRequest' },
    });
    return { status: respons.status, url: respons.url, teks: await respons.text() };
  } catch (galat) {
    return { status: 0, url: '', teks: String(galat) };
  }
}
"""


class Berhenti(Exception):
    pass


class GagalRamah(Exception):
    pass


class PerluLogin(Exception):
    pass


class ApiDitolak(Exception):
    pass


@dataclass
class Pengaturan:
    username: str
    mulai: date
    akhir: date
    terbaru_dulu: bool = False
    bersihkan: bool = True
    detail: bool = False
    folder: Path = FOLDER_APP
    cookie_sesi: dict = None
    tanpa_login: bool = False
    headless: bool = False


class Layar:
    def __init__(self):
        self.interaktif = bool(sys.stdout and sys.stdout.isatty())
        self.warna = self.interaktif and "NO_COLOR" not in os.environ
        self.ada_status = False
        if self.warna and os.name == "nt":
            os.system("")

    def cat(self, teks, kode):
        return f"\033[{kode}m{teks}\033[0m" if self.warna else teks

    def bersih(self, judul):
        if self.interaktif:
            os.system("cls" if os.name == "nt" else "clear")
            self.ada_status = False
        self.tulis()
        self.tulis(self.cat(f"  {judul}", "1;96"))
        self.tulis()

    def bersihkan_status(self):
        if self.ada_status:
            lebar = shutil.get_terminal_size((100, 24)).columns - 1
            print("\r" + " " * lebar + "\r", end="", flush=True)
            self.ada_status = False

    def tulis(self, teks=""):
        self.bersihkan_status()
        print(teks, flush=True)

    def log(self, teks, jenis="info"):
        kode = {"info": "0", "ok": "92", "awas": "93", "gagal": "91"}[jenis]
        tanda = {"info": "     ", "ok": "[OK] ", "awas": "[!]  ", "gagal": "[X]  "}[jenis]
        jam = datetime.now().strftime("%H:%M:%S")
        self.tulis(f"{self.cat(jam, '37')}  {self.cat(tanda + teks, kode)}")

    def status(self, teks):
        if not self.interaktif:
            return
        lebar = shutil.get_terminal_size((100, 24)).columns - 1
        print("\r" + teks[:lebar].ljust(lebar), end="", flush=True)
        self.ada_status = True


layar = Layar()


def catat_error():
    try:
        with open(FILE_ERROR, "a", encoding="utf-8") as berkas:
            berkas.write(f"\n{datetime.now().isoformat(timespec='seconds')}\n{traceback.format_exc()}")
    except OSError:
        pass


def jalankan_perintah(argumen):
    try:
        return subprocess.run([sys.executable, "-m", *argumen]).returncode == 0
    except OSError:
        return False


def siapkan_paket():
    kurang = []
    for paket in ("playwright", "openpyxl"):
        try:
            importlib.import_module(paket)
        except ImportError:
            kurang.append(paket)
    if not kurang:
        return
    layar.log(f"Memasang komponen yang belum ada: {', '.join(kurang)}", "awas")
    if not jalankan_perintah(["pip", "install", *kurang]):
        raise GagalRamah("Pemasangan komponen gagal. Cek koneksi internet, lalu jalankan lagi.")
    importlib.invalidate_caches()
    try:
        for paket in kurang:
            importlib.import_module(paket)
    except ImportError as galat:
        raise GagalRamah(f"Komponen belum bisa dipakai: {galat}. Tutup lalu buka lagi aplikasi.")


def baca_tanggal(masukan):
    teks = masukan.strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", teks):
        raise ValueError("Tulis tahun-bulan-tanggal, contoh 2026-03-25 untuk 25 Maret 2026")
    try:
        return date.fromisoformat(teks)
    except ValueError:
        raise ValueError(f"Tanggal {teks} tidak ada di kalender")


def baca_folder(masukan):
    folder = Path(os.path.expandvars(masukan.strip().strip("\"'"))).expanduser().resolve()
    uji = folder / f".tes_{os.getpid()}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        uji.write_text("", encoding="utf-8")
        uji.unlink()
    except OSError:
        raise ValueError(f"Folder tidak bisa dipakai untuk menyimpan: {folder}")
    return folder


def hari_ini():
    return datetime.now(WIB).date()


def periksa_rentang(mulai, akhir):
    if mulai > akhir:
        raise ValueError("Tanggal mulai harus sebelum atau sama dengan tanggal akhir")
    if mulai > hari_ini():
        raise ValueError("Tanggal mulai belum tiba, jadi belum ada postingan yang bisa diambil")


def label_bulan(tanggal):
    return f"{NAMA_BULAN[tanggal.month - 1]} {tanggal.year}"


def tanggal_jelas(tanggal):
    return f"{tanggal.day} {label_bulan(tanggal)}"


def baca_username(masukan):
    teks = masukan.strip().strip("\"'")
    cocok = re.match(r"^(?:https?://)?(?:www\.|m\.)?instagram\.com/@?([^/?#\s]+)", teks, re.I)
    nama = (cocok.group(1) if cocok else teks.lstrip("@").rstrip("/")).lower()
    if not re.fullmatch(r"[a-z0-9_.]{1,30}", nama) or nama in NAMA_TERLARANG:
        raise ValueError("Akun tidak dikenali. Contoh yang benar: https://www.instagram.com/namaakun atau @namaakun")
    return nama


def bersihkan_nilai_cookie(nilai, nama):
    teks = str(nilai or "").strip().strip(";\"' ")
    if teks.lower().startswith(f"{nama}="):
        teks = teks[len(nama) + 1:].strip(";\"' ")
    if not teks:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9._%:+/=-]{1,512}", teks) or (nama == "sessionid" and len(teks) < 20):
        raise ValueError(f"Format nilai cookie {nama} tidak valid. Pastikan hanya menyalin nilai Value-nya.")
    if nama == "sessionid":
        teks = teks.replace(":", "%3A")
    return teks


def urai_cookie_teks(teks):
    mentah = str(teks or "").strip()
    if not mentah:
        raise ValueError("Data cookie kosong.")
    pasangan = []
    if mentah[0] in "[{":
        try:
            data = json.loads(mentah)
        except ValueError as galat:
            raise ValueError(f"Format JSON cookie tidak valid: {galat}")
        if isinstance(data, dict) and isinstance(data.get("cookies"), list):
            data = data["cookies"]
        if isinstance(data, list):
            pasangan = [(b.get("name"), b.get("value")) for b in data if isinstance(b, dict)]
        else:
            pasangan = list(data.items())
    else:
        mentah = re.sub(r"^cookie:\s*", "", mentah, flags=re.I)
        pasangan = [p.strip().split("=", 1) for p in re.split(r"[;\r\n]+", mentah) if "=" in p]
        if not any(str(kunci).strip().lower() in NAMA_COOKIE for kunci, _ in pasangan):
            pasangan = [("sessionid", mentah)]
    hasil = {}
    for kunci, nilai in pasangan:
        kunci = str(kunci or "").strip().lower()
        if kunci in NAMA_COOKIE and nilai:
            hasil[kunci] = bersihkan_nilai_cookie(nilai, kunci)
    if not hasil.get("sessionid"):
        raise ValueError("Cookie sessionid tidak ditemukan.")
    id_akun = re.match(r"(\d+)%3A", hasil["sessionid"], re.I)
    if id_akun:
        hasil["ds_user_id"] = id_akun.group(1)
    return hasil


def bangun_cookie_playwright(cookie_sesi):
    kedaluwarsa = int(time.time() + 180 * 86400)
    return [
        {
            "name": nama, "value": cookie_sesi[nama], "domain": ".instagram.com", "path": "/",
            "expires": kedaluwarsa, "httpOnly": nama == "sessionid", "secure": True, "sameSite": "Lax",
        }
        for nama in NAMA_COOKIE if cookie_sesi.get(nama)
    ]


def waktu_dari_id(id_media):
    return datetime.fromtimestamp(((int(id_media) >> 23) + EPOCH_IG) / 1000, timezone.utc)


def tanggal_wib(posting):
    return datetime.fromisoformat(posting["waktu"]).astimezone(WIB).date()


def rapikan_teks(teks):
    teks = re.sub(r"[\u200b\u200e\u200f\u2060\ufeff]", "", teks).replace("\r\n", "\n")
    baris = [re.sub(r"[^\S\n]+", " ", potongan).strip() for potongan in teks.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(baris)).strip()


def bersihkan_judul(teks):
    pola = r"selengkapnya\s*:|https?://|\bwww\.|(?<!\w)#\w"
    for baris in teks.split("\n"):
        cocok = re.search(pola, baris, re.I)
        judul = re.sub(r"\s+", " ", baris[:cocok.start()] if cocok else baris).strip().rstrip("|-–:").strip()
        if re.search(r"\w", judul):
            return judul
    return re.sub(r"\s+", " ", re.sub(r"https?://\S+", "", teks)).strip() or "(tanpa teks)"


def telusuri_dict(data):
    tumpukan = [data]
    while tumpukan:
        isi = tumpukan.pop()
        if isinstance(isi, list):
            tumpukan.extend(reversed(isi))
        elif isinstance(isi, dict):
            yield isi
            tumpukan.extend(reversed(list(isi.values())))


def baca_media(isi):
    kode = isi.get("code")
    id_media = str(isi.get("pk") or isi.get("id") or "").split("_")[0]
    if not isinstance(kode, str) or not kode or not id_media.isdigit():
        return None
    if "caption" not in isi and not isi.get("taken_at"):
        return None
    caption = isi.get("caption")
    teks = caption.get("text") if isinstance(caption, dict) else caption
    diambil = isi.get("taken_at")
    tepat = isinstance(diambil, (int, float)) and diambil > 0
    waktu = datetime.fromtimestamp(diambil, timezone.utc) if tepat else waktu_dari_id(id_media)
    pemilik = [isi.get("user") or isi.get("owner")] + list(isi.get("coauthor_producers") or [])
    suka = isi.get("like_count")
    if isi.get("like_and_view_counts_disabled") or not isinstance(suka, int) or suka < 0:
        suka = None
    komentar = isi.get("comment_count")
    if isi.get("product_type") == "clips":
        jenis = "Reels"
    else:
        jenis = {1: "Foto", 2: "Video", 8: "Carousel"}.get(isi.get("media_type"), "")
    return {
        "id": id_media,
        "kode": kode,
        "waktu": waktu.isoformat(),
        "tepat": tepat,
        "teks": html.unescape(str(teks or "")).strip(),
        "jenis": jenis,
        "suka": suka,
        "komentar": komentar if isinstance(komentar, int) else None,
        "akun": [str(p["username"]).lower() for p in pemilik if isinstance(p, dict) and p.get("username")],
    }


def ambil_dari_json(data):
    for isi in telusuri_dict(data):
        media = baca_media(isi)
        if media:
            yield media


def nilai_respons(status, alamat, teks):
    """Mengubah jawaban API menjadi (keadaan, data)."""
    try:
        data = json.loads(teks)
    except ValueError:
        data = None
    pesan = str(data.get("message") or "") if isinstance(data, dict) else ""
    if re.search(r"challenge_required|checkpoint_required", teks[:3000]) or "/challenge/" in alamat:
        return "verifikasi", None
    if status == 429 or re.search(r"wait a few minutes|tunggu beberapa menit|feedback_required|rate limit", pesan, re.I):
        return "limit", None
    if status == 401 or "login_required" in pesan or "/accounts/login" in alamat:
        return "login", None
    if status == 0 or status >= 500:
        return "gagal", None
    if status == 200 and isinstance(data, dict):
        return "ok", data
    return "ditolak", None


def muat_cookie_file(jalur_file):
    berkas = Path(os.path.expandvars(str(jalur_file).strip().strip("\"'"))).expanduser().resolve()
    if not berkas.is_file():
        raise ValueError(f"File cookie tidak ditemukan: {berkas}")
    try:
        isi = berkas.read_text(encoding="utf-8")
    except OSError as galat:
        raise ValueError(f"File cookie tidak bisa dibaca: {galat}")
    return urai_cookie_teks(isi)


def bersihkan_cache():
    nama_cache = (
        "Cache", "Code Cache", "GPUCache", "ShaderCache", "GrShaderCache", "GraphiteDawnCache",
        "DawnGraphiteCache", "DawnWebGPUCache", "component_crx_cache", "extensions_crx_cache",
        "Crashpad", "Service Worker/CacheStorage", "Service Worker/ScriptCache",
    )
    for kode, _ in DAFTAR_BROWSER:
        for induk in (FOLDER_SESI / kode, FOLDER_SESI / kode / "Default"):
            for nama in nama_cache:
                shutil.rmtree(induk / nama, ignore_errors=True)
    shutil.rmtree(FOLDER_APP / "__pycache__", ignore_errors=True)


def hapus_sesi(batas_detik=10):
    batas = time.monotonic() + batas_detik
    while True:
        if FOLDER_SESI.exists():
            try:
                FOLDER_SESI.rename(FOLDER_APP / f"{FOLDER_SESI.name}_hapus_{time.time_ns()}")
            except OSError:
                pass
        sisa = list(FOLDER_APP.glob(f"{FOLDER_SESI.name}_hapus_*"))
        for folder in sisa:
            shutil.rmtree(folder, ignore_errors=True)
        if not FOLDER_SESI.exists() and not any(folder.exists() for folder in sisa):
            break
        if time.monotonic() >= batas:
            return False
        time.sleep(0.2)
    shutil.rmtree(FOLDER_APP / "__pycache__", ignore_errors=True)
    return True


def saat_jendela_ditutup(kejadian):
    if kejadian in (2, 5, 6):
        hapus_sesi(4)
        return True
    return False


def pasang_penutup():
    if os.name != "nt":
        return None
    penangan = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)(saat_jendela_ditutup)
    ctypes.windll.kernel32.SetConsoleCtrlHandler(penangan, True)
    return penangan


class Checkpoint:
    def __init__(self, username, mulai, akhir):
        self.berkas = FOLDER_CHECKPOINT / f"{username}_{mulai}_sd_{akhir}.json"
        self.postingan = {}
        self.kursor = ""
        self.batas_atas = ""
        self.tuntas = False
        self.dicek = ""
        if not self.berkas.exists():
            return
        try:
            data = json.loads(self.berkas.read_text(encoding="utf-8"))
            postingan = data["postingan"]
            for isi in postingan.values():
                datetime.fromisoformat(isi["waktu"])
                isi["kode"], isi["teks"], isi["tepat"]
            self.postingan = postingan
            self.kursor = str(data["kursor"])
            self.batas_atas = str(data["batas_atas"])
            self.tuntas = bool(data["tuntas"] and self.batas_atas)
            self.dicek = str(data.get("dicek") or "")
        except (ValueError, KeyError, TypeError, AttributeError):
            self.postingan = {}
            cadangan = self.berkas.with_suffix(f".rusak_{int(time.time())}")
            self.berkas.replace(cadangan)
            layar.log(f"Catatan progres lama rusak, jadi mulai dari awal. File lamanya disimpan sebagai {cadangan.name}", "awas")

    def simpan(self):
        isi = json.dumps(
            {
                "tuntas": self.tuntas, "kursor": self.kursor, "batas_atas": self.batas_atas,
                "dicek": self.dicek,
                "postingan": self.postingan,
            },
            ensure_ascii=False,
        )
        sementara = self.berkas.with_suffix(".tmp")
        for percobaan in range(5):
            try:
                FOLDER_CHECKPOINT.mkdir(parents=True, exist_ok=True)
                sementara.write_text(isi, encoding="utf-8")
                os.replace(sementara, self.berkas)
                return True
            except OSError as galat:
                pesan = galat
                time.sleep(0.3 * (percobaan + 1))
        layar.log(f"Catatan progres belum tersimpan: {pesan}", "awas")
        return False


class Scraper:
    def __init__(self, atur):
        self.atur = atur
        self.stop = False
        self.context = None
        self.page = None
        self.gagal = 0
        self.jumlah_limit = 0
        self.id_profil = ""
        self.tangkapan = []
        self.tertunda = []
        self.lengkap = False
        self.checkpoint = Checkpoint(atur.username, atur.mulai, atur.akhir)

    def minta_berhenti(self, *_):
        if not self.stop:
            self.stop = True
            layar.log("Sedang berhenti dan menyimpan data, mohon tunggu.", "awas")

    def tunggu(self, detik, pesan=None):
        batas = time.monotonic() + detik
        while True:
            if self.stop:
                raise Berhenti
            sisa = batas - time.monotonic()
            if sisa <= 0:
                return
            if pesan:
                menit, sekon = divmod(int(sisa), 60)
                layar.status(f"{pesan} {menit:02d}:{sekon:02d}")
            self.page.wait_for_timeout(min(200, max(1, sisa * 1000)))

    def jeda(self):
        self.tunggu(random.uniform(JEDA_MIN, JEDA_MAKS))

    def nilai(self, skrip, argumen=None):
        from playwright.sync_api import Error

        try:
            return self.page.evaluate(skrip, argumen)
        except Error:
            if self.page.is_closed():
                raise
            return None

    def saat_selesai(self, permintaan):
        if not re.search(r"/graphql|/api/v1/feed/", permintaan.url):
            return
        try:
            respons = permintaan.response()
            if respons and respons.status == 200:
                data = respons.json()
                self.tangkapan.append(data)
        except Exception:
            self.tertunda.append(permintaan)

    def ambil_tangkapan(self):
        tertunda, self.tertunda = self.tertunda, []
        for permintaan in tertunda:
            try:
                respons = permintaan.response()
                if respons and respons.status == 200:
                    data = respons.json()
                    self.tangkapan.append(data)
            except Exception:
                if self.page.is_closed():
                    raise
        tangkapan, self.tangkapan = self.tangkapan, []
        return tangkapan

    @staticmethod
    def _filter_aset(route):
        if route.request.resource_type in TIPE_DIBLOKIR:
            route.abort()
        else:
            route.continue_()

    def aktifkan_mode_cepat(self):
        self.context.route("**/*", self._filter_aset)

    def luncurkan(self, playwright, kode):
        folder = FOLDER_SESI / kode
        folder.mkdir(parents=True, exist_ok=True)
        return playwright.chromium.launch_persistent_context(
            str(folder),
            channel=None if kode == "chromium" else kode,
            headless=self.atur.headless,
            viewport={"width": 1200, "height": 850},
            handle_sigint=False,
        )

    def buka_browser(self, playwright):
        from playwright.sync_api import Error

        for kode, nama in DAFTAR_BROWSER:
            try:
                self.context = self.luncurkan(playwright, kode)
            except Error as galat:
                if not re.search(r"Executable doesn't exist|is not found at", str(galat)):
                    catat_error()
                    raise GagalRamah(
                        f"{nama} tidak bisa dibuka. Tutup jendela browser {NAMA_APP} yang masih terbuka, lalu coba lagi."
                    )
                if kode != "chromium":
                    continue
                layar.log("Edge dan Chrome tidak ditemukan. Mengunduh Chromium sekitar 300 MB, cukup sekali.", "awas")
                if not jalankan_perintah(["playwright", "install", "chromium"]):
                    raise GagalRamah("Unduhan Chromium gagal. Cek koneksi internet, lalu coba lagi.")
                self.context = self.luncurkan(playwright, kode)
            layar.log(f"Memakai {nama}")
            break
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        self.page.on("requestfinished", self.saat_selesai)

    def catat_gagal(self, alasan):
        self.gagal += 1
        if self.gagal > BATAS_GAGAL:
            raise GagalRamah(f"{alasan}. Sudah dicoba {BATAS_GAGAL} kali. Jalankan lagi nanti untuk melanjutkan.")
        layar.log(f"{alasan}. Mencoba lagi ({self.gagal}/{BATAS_GAGAL})", "awas")
        self.tunggu(min(60, 5 * self.gagal), "Menunggu sebelum mencoba lagi")

    def tunggu_limit(self):
        self.jumlah_limit += 1
        if self.jumlah_limit > BATAS_KENA_LIMIT:
            raise GagalRamah("Instagram masih membatasi akses. Coba lagi beberapa jam lagi, progres sudah tersimpan.")
        layar.log(f"Instagram membatasi akses sementara. Menunggu {DETIK_LIMIT // 60} menit.", "awas")
        self.checkpoint.simpan()
        self.tunggu(DETIK_LIMIT, "Dibatasi Instagram, lanjut otomatis dalam")

    def buka(self, alamat):
        from playwright.sync_api import Error

        while True:
            if self.stop:
                raise Berhenti
            try:
                respons = self.page.goto(alamat, wait_until="domcontentloaded", timeout=30000)
            except Error as galat:
                if self.page.is_closed():
                    raise
                if "ERR_ABORTED" in str(galat) or "interrupted by another navigation" in str(galat):
                    return 200
                self.catat_gagal("Halaman Instagram tidak terbuka, koneksi mungkin tersendat")
                continue
            status = respons.status if respons else 200
            if status == 429:
                self.tunggu_limit()
                continue
            if status >= 500:
                self.catat_gagal(f"Server Instagram bermasalah (HTTP {status})")
                continue
            if re.match(r"/(challenge|accounts/suspended)", urlparse(self.page.url).path):
                raise GagalRamah(
                    "Instagram meminta verifikasi akun Anda. Selesaikan di browser harian, lalu ambil ulang cookie-nya."
                )
            return status

    def ambil_api(self, jalur, **kueri):
        alamat = SITUS + jalur + (f"?{urlencode(kueri)}" if kueri else "")
        while True:
            if self.stop:
                raise Berhenti
            hasil = self.nilai(JS_AMBIL, [alamat, ID_APLIKASI_WEB]) or {"status": 0, "url": "", "teks": ""}
            keadaan, data = nilai_respons(hasil["status"], hasil["url"], hasil["teks"])
            if keadaan == "ok":
                self.gagal = 0
                self.jumlah_limit = 0
                return data
            if keadaan == "limit":
                self.tunggu_limit()
            elif keadaan == "gagal":
                self.catat_gagal("Data dari Instagram belum bisa diambil")
            elif keadaan == "login":
                raise PerluLogin
            elif keadaan == "verifikasi":
                raise GagalRamah(
                    "Instagram meminta verifikasi akun Anda. Selesaikan di browser harian, lalu jalankan lagi."
                )
            else:
                raise ApiDitolak(f"HTTP {hasil['status']}")

    def sudah_login(self):
        return any(k["name"] == "sessionid" and k["value"] for k in self.context.cookies(SITUS))

    def hapus_cookie(self):
        for nama in NAMA_COOKIE:
            self.context.clear_cookies(name=nama)

    def terapkan_cookie(self, cookie_sesi):
        self.hapus_cookie()
        self.context.add_cookies(bangun_cookie_playwright(cookie_sesi))

    def verifikasi_sesi(self):
        if not self.sudah_login():
            return False, "Belum ada sesi login Instagram yang tersimpan."
        ditolak = "Cookie ditolak atau sudah kedaluwarsa. Ambil ulang sessionid terbaru dari browser harian."
        self.buka(f"{SITUS}/")
        self.tunggu(2)
        if not self.sudah_login() or "/accounts/login" in self.page.url:
            return False, ditolak
        try:
            self.ambil_api("/api/v1/accounts/edit/web_form_data/")
        except PerluLogin:
            return False, ditolak
        except ApiDitolak:
            return True, "Cookie tersimpan dan tidak ditolak Instagram."
        return True, "Sesi login Instagram aktif dan valid."

    def pasang_cookie(self, cookie_sesi):
        self.terapkan_cookie(cookie_sesi)
        layar.log("Memeriksa cookie sesi ke Instagram")
        valid, pesan = self.verifikasi_sesi()
        if not valid:
            self.hapus_cookie()
            raise GagalRamah(pesan)
        layar.log(pesan, "ok")

    def login(self, paksa=False):
        """Mengembalikan True jika memakai sesi login, False jika tanpa login."""
        if paksa:
            self.hapus_cookie()
            if not layar.interaktif:
                raise GagalRamah("Sesi login ditolak Instagram. Ambil ulang sessionid terbaru.")
        elif self.atur.tanpa_login:
            self.hapus_cookie()
            return False
        elif self.atur.cookie_sesi:
            self.pasang_cookie(self.atur.cookie_sesi)
            return True
        elif self.sudah_login():
            layar.log("Sudah login ke Instagram", "ok")
            return True
        elif not layar.interaktif:
            return False
        layar.tulis()
        layar.tulis(layar.cat("  LOGIN INSTAGRAM", "1;93"))
        layar.tulis("  1  Tempel cookie sesi dari browser biasa yang sudah login (Disarankan)")
        layar.tulis("  2  Impor cookie sesi dari file JSON (ekspor Cookie-Editor)")
        layar.tulis("  3  Login manual di jendela browser aplikasi ini")
        layar.tulis("  4  Tanpa login (hanya sekitar 12 postingan terbaru)")
        layar.tulis()
        while True:
            pilihan = input("  Pilih [1]: ").strip() or "1"
            if pilihan in ("1", "2", "3", "4"):
                break
            layar.tulis("  " + layar.cat("Ketik 1, 2, 3, atau 4", "93"))
        if pilihan == "4":
            return False
        if pilihan in ("1", "2"):
            self.pasang_cookie(tanya_cookie_interaktif(dari_file=(pilihan == "2")))
            return True
        self.buka(f"{SITUS}/accounts/login/")
        layar.tulis()
        layar.tulis("  Login di jendela browser yang terbuka. Proses lanjut otomatis setelah berhasil.")
        layar.tulis("  Untuk membatalkan, tekan Ctrl+C.")
        layar.tulis()
        batas = time.monotonic() + DETIK_LOGIN
        while not self.sudah_login():
            if time.monotonic() > batas:
                raise GagalRamah("Login belum selesai dalam 15 menit. Jalankan lagi saat sudah siap.")
            layar.status("Menunggu Anda login di browser")
            self.tunggu(1)
        self.tunggu(3)
        layar.log("Login berhasil, dipakai sampai aplikasi ditutup", "ok")
        return True

    def buka_profil(self):
        """Membuka profil dan mengembalikan postingan yang sudah ikut di halamannya."""
        self.tangkapan = []
        self.tertunda = []
        status = self.buka(f"{SITUS}/{quote(self.atur.username)}/")
        if "/accounts/login" in self.page.url:
            raise PerluLogin
        batas = time.monotonic() + DETIK_PROFIL
        while status != 404 and time.monotonic() < batas:
            self.id_profil = self.nilai(JS_ID_PROFIL) or ""
            if self.id_profil:
                break
            layar.status(f"Memeriksa profil @{self.atur.username}...")
            self.tunggu(0.5)
        if not self.id_profil:
            raise GagalRamah(
                f"Profil @{self.atur.username} tidak muncul. Cek lagi penulisannya. Kalau sudah benar, "
                "akunnya mungkin dihapus/ganti nama atau koneksi sedang lambat."
            )
        layar.log(f"Akun @{self.atur.username} ditemukan", "ok")
        self.tunggu(1)
        return self.media_di_halaman("polaris_ordered_timeline_connection")

    def media_di_halaman(self, kunci):
        hasil = {}
        for teks in self.nilai(JS_DATA_HALAMAN, kunci) or []:
            try:
                data = json.loads(teks)
            except ValueError:
                continue
            for media in ambil_dari_json(data):
                lama = hasil.get(media["id"])
                if lama is None or (media["tepat"] and not lama["tepat"]):
                    hasil[media["id"]] = media
        return list(hasil.values())

    def milik_akun(self, media):
        return self.atur.username in media["akun"]

    def terima(self, media):
        id_media = media["id"]
        lama = self.checkpoint.postingan.get(id_media)
        if lama and lama["tepat"] and not media["tepat"]:
            return
        if self.atur.mulai <= tanggal_wib(media) <= self.atur.akhir:
            simpan = {k: v for k, v in media.items() if k not in ("id", "akun")}
            if lama:
                for kunci in ("teks", "jenis", "suka", "komentar"):
                    if simpan[kunci] in (None, ""):
                        simpan[kunci] = lama.get(kunci, simpan[kunci])
            self.checkpoint.postingan[id_media] = simpan
        else:
            self.checkpoint.postingan.pop(id_media, None)

    def halaman_feed(self, kursor):
        kueri = {"count": JUMLAH_PER_HALAMAN}
        if kursor:
            kueri["max_id"] = kursor
        data = self.ambil_api(f"/api/v1/feed/user/{self.id_profil}/", **kueri)
        if not isinstance(data.get("items"), list):
            raise ApiDitolak("format jawaban berubah")
        media = [m for m in map(baca_media, data["items"]) if m]
        if data["items"] and not media:
            raise ApiDitolak("format postingan berubah")
        berikut = str(data.get("next_max_id") or "") if data.get("more_available") else ""
        return media, berikut

    def ambil_feed(self):
        """Membaca feed dari terbaru ke terlama. Kursor disimpan supaya bisa dilanjutkan."""
        cp = self.checkpoint
        menyusul = bool(cp.batas_atas)
        kursor = ""
        terbaru = ""
        halaman = 0
        pernah = set()
        while True:
            media, berikut = self.halaman_feed(kursor)
            halaman += 1
            for butir in media:
                self.terima(butir)
            if media and not terbaru:
                terbaru = max(m["waktu"] for m in media)
            # Postingan yang disematkan selalu di atas, jadi patokannya butir paling bawah.
            terbawah = media[-1] if media and (len(media) > 3 or halaman > 1) else None
            layar.status(
                f"{len(cp.postingan)} postingan terkumpul | halaman {halaman}"
                + (f" | sampai {tanggal_jelas(tanggal_wib(terbawah))}" if terbawah else "")
            )
            habis = not berikut or bool(terbawah and tanggal_wib(terbawah) < self.atur.mulai)
            if not berikut and not terbaru:
                layar.log(
                    f"Instagram tidak menampilkan postingan @{self.atur.username}. "
                    "Akunnya mungkin privat dan belum Anda ikuti, atau belum punya postingan.", "awas",
                )
                return False
            if menyusul:
                if habis or (terbawah and terbawah["waktu"] <= cp.batas_atas):
                    menyusul = False
                    cp.batas_atas = max(cp.batas_atas, terbaru)
                    if habis or cp.tuntas or not cp.kursor:
                        cp.tuntas, cp.kursor = True, ""
                    else:
                        berikut = cp.kursor
                        layar.log("Melanjutkan dari posisi terakhir", "ok")
            else:
                cp.batas_atas = cp.batas_atas or terbaru
                cp.kursor = "" if habis else berikut
                cp.tuntas = habis
            if cp.tuntas and not menyusul:
                cp.dicek = hari_ini().isoformat()
            cp.simpan()
            if cp.tuntas and not menyusul:
                return True
            if berikut in pernah:
                raise ApiDitolak("halaman berulang")
            pernah.add(berikut)
            kursor = berikut
            self.jeda()

    def ambil_gulir(self):
        """Jalur cadangan: menggulir profil dan membaca data yang dimuat halamannya sendiri."""
        layar.log("Memakai jalur cadangan: menggulir halaman profil", "awas")
        awal = self.buka_profil()
        terlihat = {}
        terakhir_baru = time.monotonic()
        while True:
            tangkapan = self.ambil_tangkapan()
            baru = [m for m in awal if self.milik_akun(m)]
            baru += [m for data in tangkapan for m in ambil_dari_json(data) if self.milik_akun(m)]
            awal = []
            for media in baru:
                self.terima(media)
                if media["id"] not in terlihat:
                    terlihat[media["id"]] = tanggal_wib(media)
                    terakhir_baru = time.monotonic()
            layar.status(f"{len(self.checkpoint.postingan)} postingan terkumpul | {len(terlihat)} dibaca")
            # Maksimal 3 postingan bisa disematkan, jadi 4 yang lebih tua berarti rentang sudah terlewati.
            if sum(tanggal < self.atur.mulai for tanggal in terlihat.values()) >= 4:
                return True
            if time.monotonic() - terakhir_baru > DETIK_MACET:
                return False
            self.checkpoint.simpan()
            self.nilai("() => window.scrollTo(0, document.documentElement.scrollHeight)")
            self.jeda()

    def ambil_tanpa_login(self):
        layar.log("Tanpa login: Instagram hanya memberi sekitar 12 postingan terbaru", "awas")
        semua = [m for m in self.buka_profil() if self.milik_akun(m)]
        if not semua:
            raise GagalRamah(
                f"Postingan @{self.atur.username} tidak ditampilkan tanpa login. "
                "Akunnya mungkin privat, dibatasi, atau belum punya postingan."
            )
        toleransi = timedelta(days=1)
        kandidat = [m for m in semua if self.atur.mulai - toleransi <= tanggal_wib(m) <= self.atur.akhir + toleransi]
        for media in kandidat:
            self.terima(media)
        self.checkpoint.simpan()
        for nomor, media in enumerate(kandidat, 1):
            lama = self.checkpoint.postingan.get(media["id"])
            if lama and lama["tepat"]:
                continue
            layar.status(f"Membaca detail postingan {nomor}/{len(kandidat)}")
            self.buka(f"{SITUS}/p/{media['kode']}/")
            if "/accounts/login" in self.page.url:
                layar.log("Instagram meminta login untuk detail postingan, sisanya memakai data dari profil", "awas")
                break
            for _ in range(10):
                detail = next(
                    (m for m in self.media_di_halaman("taken_at") if m["id"] == media["id"] and m["tepat"]), None
                )
                if detail:
                    detail["teks"] = detail["teks"] or media["teks"]
                    self.terima(detail)
                    break
                self.tunggu(0.5)
            self.checkpoint.simpan()
            self.jeda()
        # Postingan sematan ada di atas, jadi patokannya butir paling bawah di halaman.
        acuan = tanggal_wib(semua[-1])
        if acuan < self.atur.mulai:
            return True
        layar.log(
            f"Postingan sebelum {tanggal_jelas(acuan)} mungkin tidak ikut. Login dengan sessionid untuk mengambil semuanya.",
            "awas",
        )
        return False

    def ambil_dengan_login(self):
        while True:
            try:
                if not self.id_profil:
                    self.buka_profil()
                try:
                    return self.ambil_feed()
                except ApiDitolak as galat:
                    layar.log(f"Jalur utama ditolak Instagram ({galat})", "awas")
                    if self.checkpoint.kursor:
                        self.checkpoint.kursor = self.checkpoint.batas_atas = ""
                        self.checkpoint.tuntas = False
                return self.ambil_gulir()
            except PerluLogin:
                layar.log("Instagram meminta login lagi", "awas")
                if not self.login(paksa=True):
                    return self.ambil_tanpa_login()

    def proses(self):
        cp = self.checkpoint
        if cp.postingan or cp.tuntas:
            layar.log(f"Melanjutkan proses sebelumnya: {len(cp.postingan)} postingan sudah tersimpan", "ok")
        if cp.tuntas and cp.dicek > self.atur.akhir.isoformat():
            layar.log("Rentang ini sudah pernah diambil lengkap, langsung membuat Excel", "ok")
            self.lengkap = True
            return
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            try:
                self.buka_browser(playwright)
                pakai_login = self.login()
                self.aktifkan_mode_cepat()
                try:
                    self.lengkap = self.ambil_dengan_login() if pakai_login else self.ambil_tanpa_login()
                except PerluLogin:
                    raise GagalRamah("Instagram meminta login untuk membuka profil ini. Pakai menu 2 untuk memasukkan sessionid.")
            finally:
                if self.context:
                    try:
                        self.context.close()
                    except Exception:
                        pass
                bersihkan_cache()

    def jalankan(self):
        sebelumnya = signal.signal(signal.SIGINT, self.minta_berhenti)
        berhasil = False
        try:
            self.proses()
            berhasil = self.lengkap
            if not berhasil:
                layar.log("Hasil mungkin belum lengkap. Isi akun dan tanggal yang sama untuk mengecek ulang.", "awas")
        except Berhenti:
            layar.log("Proses dihentikan. Isi akun dan tanggal yang sama kalau mau melanjutkan.", "awas")
        except GagalRamah as galat:
            layar.log(str(galat), "gagal")
        except Exception as galat:
            if self.stop:
                layar.log("Proses dihentikan", "awas")
            elif "has been closed" in str(galat) or "Connection closed" in str(galat):
                layar.log("Jendela browser tertutup. Jalankan lagi untuk melanjutkan.", "gagal")
            else:
                catat_error()
                layar.log(f"Terjadi masalah tak terduga. Rinciannya ada di {FILE_ERROR}", "gagal")
        try:
            if not self.checkpoint.postingan:
                layar.log("Tidak ada postingan pada rentang tanggal itu, jadi Excel tidak dibuat", "awas")
                return berhasil, None
            self.checkpoint.simpan()
            berkas = ekspor_excel(self.atur, self.checkpoint.postingan)
            layar.log(f"{len(self.checkpoint.postingan)} postingan disimpan ke:", "ok")
            layar.tulis(f"          {berkas}")
            return berhasil, berkas
        except Exception:
            catat_error()
            layar.log(f"Excel gagal dibuat, tetapi data aman di folder checkpoint. Rincian: {FILE_ERROR}", "gagal")
            return False, None
        finally:
            signal.signal(signal.SIGINT, sebelumnya)


def tanya(label, bawaan, pembaca):
    while True:
        petunjuk = f" [{bawaan}]" if bawaan else ""
        jawaban = input(f"  {label}{petunjuk}: ").strip() or bawaan
        try:
            return pembaca(jawaban)
        except ValueError as galat:
            layar.tulis("  " + layar.cat(str(galat), "93"))


def baca_ya_tidak(jawaban):
    if jawaban.lower() in ("y", "ya", "yes"):
        return True
    if jawaban.lower() in ("t", "tidak", "n", "no"):
        return False
    raise ValueError("Ketik y untuk ya atau t untuk tidak")


def baca_urutan(jawaban):
    if jawaban not in ("1", "2"):
        raise ValueError("Ketik 1 atau 2")
    return jawaban == "2"


def langkah(nomor, judul, *penjelasan):
    layar.bersih(f"Langkah {nomor} dari 6: {judul}")
    for baris in penjelasan:
        layar.tulis(f"  {baris}")
    layar.tulis()


def ekspor_excel(atur, postingan):
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    buku = Workbook()
    lembar = buku.active
    lembar.title = "Data"
    judul_kolom = ["No", "Judul", "Link Postingan", "Tanggal Publish"]
    if atur.detail:
        judul_kolom += ["Jenis", "Jumlah Suka", "Jumlah Komentar"]
    lembar.append(judul_kolom)
    for sel in lembar[1]:
        sel.font = Font(bold=True, color="FFFFFF")
        sel.fill = PatternFill("solid", fgColor="1F4E78")
        sel.alignment = Alignment(horizontal="center", vertical="center")
    lembar.row_dimensions[1].height = 26

    tengah = Alignment(horizontal="center", vertical="center")
    lebar = [6, 20, 20, 18, 12, 16, 20]
    urut = sorted(postingan.values(), key=lambda p: p["waktu"], reverse=atur.terbaru_dulu)
    daftar_judul = []
    for nomor, posting in enumerate(urut, 1):
        baris = nomor + 1
        teks = rapikan_teks(posting["teks"])
        judul = bersihkan_judul(teks) if atur.bersihkan else (teks or "(tanpa teks)")
        daftar_judul.append(judul)
        lembar.cell(baris, 1, nomor).alignment = tengah
        sel = lembar.cell(baris, 2)
        sel.value = ILLEGAL_CHARACTERS_RE.sub("", judul)[:32767]
        sel.data_type = "s"
        sel.alignment = Alignment(wrap_text=True, vertical="center")
        jalur = "reel" if posting["jenis"] == "Reels" else "p"
        alamat = f"{SITUS}/{jalur}/{posting['kode']}/"
        sel = lembar.cell(baris, 3, alamat)
        sel.hyperlink = alamat
        sel.font = Font(color="0563C1", underline="single")
        sel.alignment = Alignment(vertical="center")
        tanggal = lembar.cell(baris, 4, tanggal_wib(posting))
        tanggal.number_format = r"dd\/mm\/yyyy"
        tanggal.alignment = tengah
        if atur.detail:
            for kolom, kunci in enumerate(("jenis", "suka", "komentar"), 5):
                sel = lembar.cell(baris, kolom, posting[kunci])
                sel.alignment = tengah
                if kunci != "jenis":
                    sel.number_format = "#,##0"
        lebar[1] = max(lebar[1], min(80, max(map(len, judul.split("\n"))) + 2))
        lebar[2] = max(lebar[2], len(alamat) + 2)
    for indeks in range(len(judul_kolom)):
        lembar.column_dimensions["ABCDEFG"[indeks]].width = lebar[indeks]
    for baris, judul in enumerate(daftar_judul, 2):
        jumlah = sum(len(potongan) // max(1, int(lebar[1] * 0.9)) + 1 for potongan in judul.split("\n"))
        lembar.row_dimensions[baris].height = min(409, 15 * jumlah + 6)
    garis = Side(style="thin", color="BFBFBF")
    for barisan in lembar.iter_rows(max_col=len(judul_kolom)):
        for sel in barisan:
            sel.border = Border(left=garis, right=garis, top=garis, bottom=garis)
    lembar.freeze_panes = "A2"
    lembar.auto_filter.ref = lembar.dimensions
    lembar.print_title_rows = "1:1"
    lembar.page_setup.orientation = "landscape"
    lembar.page_setup.fitToHeight = 0
    lembar.sheet_properties.pageSetUpPr.fitToPage = True

    nama = f"laporan_ig_{atur.username}_{atur.mulai}_sd_{atur.akhir}"
    for folder in dict.fromkeys((atur.folder, FOLDER_APP, Path.home())):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            for urutan in range(20):
                berkas = folder / (f"{nama}.xlsx" if urutan == 0 else f"{nama}_{urutan}.xlsx")
                try:
                    buku.save(berkas)
                    return berkas
                except PermissionError:
                    if urutan == 0:
                        layar.log("File Excel lama tidak bisa ditimpa, mungkin sedang terbuka. Memakai nama lain.", "awas")
        except OSError:
            catat_error()
        layar.log(f"Tidak bisa menyimpan di {folder}, mencoba folder lain", "awas")
    raise OSError("Tidak ada folder yang bisa dipakai untuk menyimpan Excel")


def isi_formulir():
    langkah(
        1, "Akun Instagram",
        "Akun siapa yang postingannya mau diambil?",
        "Contoh: @namaakun atau https://www.instagram.com/namaakun",
    )
    username = tanya("Akun", "", baca_username)
    langkah(
        2, "Tanggal",
        "Tulis dengan urutan tahun-bulan-tanggal.",
        "Contoh: 2026-03-25 berarti 25 Maret 2026.",
        "Tekan Enter untuk memakai tanggal di dalam [ ].",
    )
    while True:
        mulai = tanya("Dari tanggal", TANGGAL_MULAI_AWAL, baca_tanggal)
        akhir = tanya("Sampai tanggal", TANGGAL_AKHIR_AWAL, baca_tanggal)
        try:
            periksa_rentang(mulai, akhir)
            break
        except ValueError as galat:
            layar.tulis("  " + layar.cat(str(galat), "93"))
    langkah(
        3, "Urutan di Excel",
        "1 = postingan paling lama di baris atas",
        "2 = postingan paling baru di baris atas",
    )
    terbaru_dulu = tanya("Ketik 1 atau 2", "1", baca_urutan)
    langkah(
        4, "Isi kolom judul",
        "y = kalimat/baris pertama caption saja, tanpa hashtag dan link",
        "t = seluruh caption",
    )
    bersihkan = tanya("Ambil judulnya saja? (y/t)", "y", baca_ya_tidak)
    langkah(
        5, "Kolom detail",
        "y = tambah kolom jenis (Foto/Carousel/Reels), suka, dan komentar",
        "t = tidak perlu",
    )
    detail = tanya("Tambah kolom detail? (y/t)", "t", baca_ya_tidak)
    langkah(
        6, "Tempat menyimpan Excel",
        "Tekan Enter untuk menyimpan di folder dalam [ ].",
        "Kalau mau di tempat lain, tempel alamat foldernya. Contoh: D:\\Laporan",
    )
    folder = tanya("Folder", str(FOLDER_APP), baca_folder)
    return Pengaturan(
        username=username, mulai=mulai, akhir=akhir, terbaru_dulu=terbaru_dulu,
        bersihkan=bersihkan, detail=detail, folder=folder,
    )


def tampilkan_ringkasan(atur):
    kolom = "No, Judul, Link Postingan, Tanggal Publish" + (", Jenis, Jumlah Suka, Jumlah Komentar" if atur.detail else "")
    layar.bersih("Periksa dulu")
    layar.tulis(f"  Akun           @{atur.username}")
    layar.tulis(f"  Tanggal        {tanggal_jelas(atur.mulai)} sampai {tanggal_jelas(atur.akhir)}")
    layar.tulis(f"  Baris teratas  {'Postingan paling baru' if atur.terbaru_dulu else 'Postingan paling lama'}")
    layar.tulis(f"  Isi judul      {'Judulnya saja' if atur.bersihkan else 'Seluruh caption'}")
    layar.tulis(f"  Kolom Excel    {kolom}")
    layar.tulis(f"  Disimpan di    {atur.folder}")
    layar.tulis()


def tanya_cookie_interaktif(dari_file=False):
    layar.tulis()
    if dari_file:
        layar.tulis("  Ekspor cookie instagram.com ke file JSON (misalnya lewat ekstensi Cookie-Editor),")
        layar.tulis("  lalu tempel lokasi file JSON-nya di bawah.")
        layar.tulis()
        return tanya("File JSON cookie", "", muat_cookie_file)
    layar.tulis("  1. Buka https://www.instagram.com di browser harian yang SUDAH login.")
    layar.tulis("  2. Tekan F12 -> tab Application (Chrome/Edge) atau Storage (Firefox)")
    layar.tulis("     -> Cookies -> https://www.instagram.com")
    layar.tulis("  3. Salin Value dari sessionid, lalu tempel di bawah.")
    layar.tulis()
    return tanya("sessionid", "", urai_cookie_teks)


def jalankan_kelola_sesi(cookie_sesi=None, hapus=False):
    siapkan_paket()
    from playwright.sync_api import sync_playwright

    scraper = Scraper(Pengaturan(username="instagram", mulai=hari_ini(), akhir=hari_ini()))
    with sync_playwright() as playwright:
        try:
            scraper.buka_browser(playwright)
            if hapus:
                scraper.hapus_cookie()
                layar.log("Cookie sesi Instagram dihapus", "ok")
            elif cookie_sesi:
                scraper.pasang_cookie(cookie_sesi)
            else:
                valid, pesan = scraper.verifikasi_sesi()
                layar.log(pesan, "ok" if valid else "gagal")
        finally:
            if scraper.context:
                try:
                    scraper.context.close()
                except Exception:
                    pass
            bersihkan_cache()


def menu_sesi():
    layar.bersih("Kelola Sesi Login Instagram")
    layar.tulis("  1  Tempel cookie sessionid dari browser biasa")
    layar.tulis("  2  Impor cookie dari file JSON (Cookie-Editor)")
    layar.tulis("  3  Cek apakah sesi yang tersimpan masih aktif")
    layar.tulis("  4  Hapus cookie sesi tersimpan")
    layar.tulis("  0  Kembali")
    layar.tulis()
    pilihan = input("  Ketik angka pilihan, lalu Enter: ").strip()
    if pilihan in ("", "0"):
        return
    if pilihan in ("1", "2"):
        jalankan_kelola_sesi(cookie_sesi=tanya_cookie_interaktif(dari_file=(pilihan == "2")))
    elif pilihan == "3":
        jalankan_kelola_sesi()
    elif pilihan == "4":
        jalankan_kelola_sesi(hapus=True)
    else:
        layar.tulis("  " + layar.cat("Pilihan tidak dikenal.", "93"))
    tunggu_enter()


def mulai_scraping(atur):
    siapkan_paket()
    layar.log("Mau berhenti? Tekan Ctrl+C. Data yang sudah terkumpul tetap disimpan.")
    return Scraper(atur).jalankan()


def tunggu_enter():
    layar.tulis()
    input("  Tekan Enter untuk kembali ke menu: ")


def menu_scraping():
    atur = isi_formulir()
    tampilkan_ringkasan(atur)
    if not tanya("Sudah benar? y = mulai, t = kembali ke menu", "y", baca_ya_tidak):
        return
    layar.bersih(f"Mengambil @{atur.username}, {tanggal_jelas(atur.mulai)} sampai {tanggal_jelas(atur.akhir)}")
    _, berkas = mulai_scraping(atur)
    layar.tulis()
    if berkas and tanya("Buka file Excel sekarang? (y/t)", "y", baca_ya_tidak):
        try:
            os.startfile(berkas)
            return
        except (OSError, AttributeError):
            layar.log("File tidak bisa dibuka otomatis. Buka langsung dari foldernya.", "awas")
    if not berkas:
        tunggu_enter()


def menu_panduan():
    layar.bersih("Panduan")
    layar.tulis(PANDUAN.strip("\n"))
    tunggu_enter()


def menu():
    pesan = ""
    while True:
        layar.bersih(NAMA_APP)
        layar.tulis("  1  Ambil postingan")
        layar.tulis("  2  Import / cek sesi login Instagram (cookie)")
        layar.tulis("  3  Panduan singkat")
        layar.tulis("  0  Keluar")
        layar.tulis()
        if pesan:
            layar.tulis("  " + layar.cat(pesan, "93"))
            pesan = ""
        try:
            pilihan = input("  Ketik angka menu, lalu Enter: ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if pilihan == "0":
            return
        aksi = {"1": menu_scraping, "2": menu_sesi, "3": menu_panduan}.get(pilihan)
        if not aksi:
            pesan = "Ketik 1, 2, 3, atau 0"
            continue
        try:
            try:
                aksi()
            except GagalRamah as galat:
                layar.log(str(galat), "gagal")
                tunggu_enter()
            except (KeyboardInterrupt, EOFError):
                raise
            except Exception:
                catat_error()
                layar.log(f"Terjadi masalah. Rinciannya ada di {FILE_ERROR}", "gagal")
                tunggu_enter()
        except KeyboardInterrupt:
            pesan = "Dibatalkan"
        except EOFError:
            return


def argumen_dari(pembaca):
    def baca(teks):
        try:
            return pembaca(teks)
        except ValueError as galat:
            raise argparse.ArgumentTypeError(str(galat))
    return baca


def utama():
    for aliran in (sys.stdout, sys.stderr):
        if hasattr(aliran, "reconfigure"):
            aliran.reconfigure(encoding="utf-8", errors="replace")
    if sys.version_info < (3, 9):
        layar.log("Butuh Python 3.9 atau lebih baru", "gagal")
        return 1
    pengurai = argparse.ArgumentParser(
        prog=NAMA_APP, description="Ambil postingan Instagram ke Excel. Tanpa argumen, menu interaktif dibuka.",
        epilog="Sesi login juga bisa diberikan lewat environment variable IG_SESSIONID.",
    )
    pengurai.add_argument("akun", nargs="?", type=argumen_dari(baca_username), help="link profil atau username")
    pengurai.add_argument("--mulai", type=argumen_dari(baca_tanggal), default=TANGGAL_MULAI_AWAL, help="YYYY-MM-DD")
    pengurai.add_argument("--akhir", type=argumen_dari(baca_tanggal), default=TANGGAL_AKHIR_AWAL, help="YYYY-MM-DD")
    pengurai.add_argument("--terbaru-dulu", action="store_true", help="urutkan dari yang terbaru")
    pengurai.add_argument("--judul-utuh", action="store_true", help="tulis seluruh caption")
    pengurai.add_argument("--detail", action="store_true", help="tambahkan kolom jenis, suka, dan komentar")
    pengurai.add_argument("--folder", type=argumen_dari(baca_folder), default=str(FOLDER_APP), help="folder hasil Excel")
    pengurai.add_argument("--cookie-file", type=argumen_dari(muat_cookie_file), help="file JSON/teks berisi sessionid")
    pengurai.add_argument("--tanpa-login", action="store_true", help="hanya sekitar 12 postingan terbaru")
    pengurai.add_argument("--headless", action="store_true", help="jalankan browser tanpa jendela")
    opsi = pengurai.parse_args()
    if not opsi.akun:
        menu()
        return 0
    try:
        periksa_rentang(opsi.mulai, opsi.akhir)
        cookie_sesi = opsi.cookie_file
        if not cookie_sesi and os.environ.get("IG_SESSIONID"):
            cookie_sesi = urai_cookie_teks(os.environ["IG_SESSIONID"])
    except ValueError as galat:
        pengurai.error(str(galat))
    atur = Pengaturan(
        username=opsi.akun, mulai=opsi.mulai, akhir=opsi.akhir, terbaru_dulu=opsi.terbaru_dulu,
        bersihkan=not opsi.judul_utuh, detail=opsi.detail, folder=opsi.folder,
        cookie_sesi=cookie_sesi, tanpa_login=opsi.tanpa_login, headless=opsi.headless,
    )
    tampilkan_ringkasan(atur)
    try:
        berhasil, _ = mulai_scraping(atur)
        return 0 if berhasil else 1
    except GagalRamah as galat:
        layar.log(str(galat), "gagal")
        return 1


if __name__ == "__main__":
    penangan_tutup = pasang_penutup()
    hapus_sesi(2)
    try:
        kode_keluar = utama()
    except KeyboardInterrupt:
        kode_keluar = 130
    except Exception:
        catat_error()
        layar.log(f"Aplikasi berhenti karena masalah tak terduga. Rinciannya ada di {FILE_ERROR}", "gagal")
        try:
            input("  Tekan Enter untuk menutup: ")
        except (EOFError, KeyboardInterrupt):
            pass
        kode_keluar = 1
    layar.tulis("  Menghapus sesi login dan cache...")
    if not hapus_sesi():
        layar.log("Sesi belum terhapus semua. Tutup jendela browsernya, lalu buka lagi aplikasi ini untuk menghapusnya.", "awas")
        try:
            input("  Tekan Enter untuk menutup: ")
        except (EOFError, KeyboardInterrupt):
            pass
    sys.exit(kode_keluar)
