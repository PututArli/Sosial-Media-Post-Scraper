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
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

NAMA_APP = "twitter_post_scraper"
FOLDER_APP = Path(__file__).resolve().parent
FOLDER_SESI = FOLDER_APP / "sesi_browser"
FOLDER_CHECKPOINT = FOLDER_APP / "checkpoint"
FILE_ERROR = FOLDER_APP / "twitter_post_scraper_error.log"
DAFTAR_BROWSER = [("msedge", "Microsoft Edge"), ("chrome", "Google Chrome"), ("chromium", "Chromium")]
WIB = timezone(timedelta(hours=7))
TANGGAL_MULAI_AWAL = "2026-01-01"
TANGGAL_AKHIR_AWAL = "2026-12-31"
JEDA_MIN = 0.8
JEDA_MAKS = 1.6
BATAS_MACET = 3
DETIK_MACET = 15
BATAS_GAGAL = 6
BATAS_KENA_LIMIT = 3
BATAS_PULIH = 2
DETIK_PROFIL = 12
DETIK_MUAT = 20
DETIK_LOGIN = 900
TIPE_DIBLOKIR = {"image", "media", "font"}
EPOCH_X = 1288834974657
NAMA_BULAN = [
    "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]
NAMA_TERLARANG = {
    "home", "search", "explore", "i", "login", "settings", "messages",
    "notifications", "hashtag", "intent", "share", "compose", "signup",
}

PANDUAN = """
  1. Pilih menu 1, lalu isi akun dan tanggal.
     Akun boleh ditulis @namaakun atau https://x.com/namaakun.
  2. Jika login langsung di browser kena limit X, pilih menu 2 untuk
     impor cookie sesi (auth_token dan ct0) dari browser biasa yang sudah login.
  3. Biarkan browser itu terbuka sampai selesai.
  4. File Excel tersimpan di folder yang Anda pilih.

  Berhenti      Tekan Ctrl+C. Data yang sudah terkumpul masuk ke Excel.
  Lanjutkan     Isi akun dan tanggal yang sama.

  Login dan cache dihapus otomatis saat aplikasi ditutup, jadi login lagi
  setiap kali membuka aplikasi. Jangan bagikan nilai auth_token.
"""

JS_POSTINGAN = r"""
() => {
  const baca = (akar) => {
    let hasil = '';
    const telusuri = (simpul) => {
      for (const anak of simpul.childNodes) {
        if (anak.nodeType === 3) hasil += anak.textContent;
        else if (anak.nodeName === 'IMG') hasil += anak.alt || '';
        else if (anak.nodeName === 'BR') hasil += '\n';
        else if (anak.nodeName === 'A' && /^https?:/.test(anak.title)) hasil += anak.title;
        else if (anak.nodeName === 'A' && /^https?:/.test(anak.textContent))
          hasil += anak.textContent.replace(/…$/, '');
        else telusuri(anak);
      }
    };
    telusuri(akar);
    return hasil;
  };
  const daftar = [
    ...new Set([
      ...document.querySelectorAll('article[data-testid="tweet"]'),
      ...document.querySelectorAll('main article, [data-testid="primaryColumn"] article'),
    ]),
  ];
  const keluaran = [];
  for (const artikel of daftar) {
    const luar = (el) => {
      const kutipan = el.closest('div[role="link"], blockquote');
      return !kutipan || !artikel.contains(kutipan);
    };
    const waktu = [...artikel.querySelectorAll('a[href*="/status/"] time')].find(luar);
    const tautanWaktu = waktu ? waktu.closest('a') :
      [...artikel.querySelectorAll('a[id$="-time"][href*="/status/"]')].find(luar) ||
      [...artikel.querySelectorAll('a[href*="/status/"]')].find((a) =>
        luar(a) && /\/status\/\d+\/?$/.test(a.getAttribute('href')));
    if (!tautanWaktu) continue;
    const cocok = tautanWaktu.getAttribute('href').match(/([^\/]+)\/status\/(\d+)/);
    if (!cocok) continue;
    const strukturBaru = /-time$/.test(tautanWaktu.id);
    const teks = strukturBaru ? document.getElementById(tautanWaktu.id.replace(/-time$/, '-text')) :
      [...artikel.querySelectorAll('[data-testid="tweetText"]')].find(luar) ||
      [...artikel.querySelectorAll('div[lang], span[lang]')].find((el) => luar(el) && !el.closest('a'));
    const balasan = [...artikel.querySelectorAll('div, span')].some((el) =>
      luar(el) && (!teks || !teks.contains(el)) &&
      el.textContent.length < 200 && /^(Replying to|Membalas)\s*@/i.test(el.textContent.trim()));
    const tautan = [];
    const tambahLink = (a) => {
      const isi = (a.textContent || '').replace(/…$/, '').trim();
      const target = [a.title, isi].find((nilai) => /^https?:\/\/\S+$/.test(nilai)) || a.href;
      if (target && !tautan.includes(target)) tautan.push(target);
    };
    if (teks) for (const a of teks.querySelectorAll('a[href^="http"]')) tambahLink(a);
    for (const a of artikel.querySelectorAll('[data-testid="card.wrapper"] a[href^="http"], a[href^="https://t.co/"]'))
      if (luar(a)) tambahLink(a);
    const terpotong = [...artikel.querySelectorAll('button, [data-testid="tweet-text-show-more-link"]')].some((el) =>
      luar(el) && /^(show more|tampilkan lebih banyak|lihat selengkapnya|selengkapnya)$/i.test(el.textContent.trim()));
    keluaran.push({
      id: cocok[2], akun: cocok[1], waktu: (waktu && waktu.getAttribute('datetime')) || '',
      teks: teks ? baca(teks) : '', tautan, balasan, terpotong,
    });
  }
  return keluaran;
}
"""

JS_BUKA_TEKS = r"""
() => {
  const tombol = [...document.querySelectorAll('article button')].filter((el) =>
    /^(show more|tampilkan lebih banyak|lihat selengkapnya|selengkapnya)$/i.test(el.textContent.trim()));
  tombol.forEach((el) => el.click());
  return tombol.length;
}
"""

JS_KEADAAN = r"""
() => {
  const kolom = document.querySelector('[data-testid="primaryColumn"], main[role="main"], main') || document.body;
  const tampak = (el) => el.getClientRects().length > 0;
  const ulang = [...document.querySelectorAll('button, [role="button"]')].some((el) =>
    tampak(el) && !el.closest('article') &&
    /^(retry|try again|coba lagi|muat ulang|reload|refresh|segarkan)$/i.test(el.textContent.trim()));
  const semuaArtikel = [
    ...new Set([
      ...kolom.querySelectorAll('article[data-testid="tweet"]'),
      ...[...kolom.querySelectorAll('article')].filter((a) => a.querySelector('a[href*="/status/"]')),
    ]),
  ];
  const teksKolom = (kolom.innerText || '').slice(0, 1500);
  const kosongTeks = /\b(No results for|Tidak ada hasil untuk|hasil pencarian tidak ditemukan)\b/i.test(teksKolom);
  return {
    artikel: semuaArtikel.length,
    kosong: !!kolom.querySelector('[data-testid="empty_state_header_text"], [data-testid="emptyState"]') || (!semuaArtikel.length && kosongTeks),
    memuat: [...kolom.querySelectorAll('[role="progressbar"]')].some(tampak),
    ulang,
  };
}
"""

JS_KLIK_ULANG = r"""
() => {
  const tombol = [...document.querySelectorAll('button, [role="button"]')].find((el) =>
    el.getClientRects().length > 0 && !el.closest('article') &&
    /^(retry|try again|coba lagi|muat ulang|reload|refresh|segarkan)$/i.test(el.textContent.trim()));
  if (tombol) tombol.click();
  return !!tombol;
}
"""

JS_GULIR = r"""
(macet) => {
  const semua = document.querySelectorAll('article[data-testid="tweet"], main article');
  if (macet > 0) window.scrollBy(0, -350);
  if (semua.length) semua[semua.length - 1].scrollIntoView({ block: macet > 0 ? 'end' : 'start' });
  else window.scrollTo(0, document.documentElement.scrollHeight);
}
"""

JS_PROFIL = r"""
(username) => {
  const kosong = document.querySelector('[data-testid="emptyState"]');
  const judul = document.title || '';
  const cocokJudul = username ? judul.toLowerCase().includes('(@' + String(username).toLowerCase() + ')') : false;
  const adaArtikel = !!document.querySelector('main article a[href*="/status/"]');
  const teksUtama = (kosong ? kosong.innerText : (document.querySelector('main') || document.body || {}).innerText || '').slice(0, 600);
  const pesanBlokir = /\b(doesn.t exist|account suspended|posts are protected|tidak ada|ditangguhkan|dilindungi|dikunci)\b/i.test(teksUtama) ? teksUtama : '';
  return {
    ada: !!document.querySelector('[data-testid="UserName"], [data-testid="UserProfileHeader_Items"]') || cocokJudul || adaArtikel,
    pesan: kosong ? kosong.innerText : (adaArtikel || cocokJudul ? '' : pesanBlokir),
  };
}
"""

JS_DIAGNOSTIK = r"""
() => ({
  url: location.href,
  title: document.title || '',
  teks: (document.body ? document.body.innerText : '').replace(/\s+/g, ' ').trim().slice(0, 160),
})
"""


class Berhenti(Exception):
    pass


class GagalRamah(Exception):
    pass


class PerluLogin(Exception):
    pass


@dataclass
class Pengaturan:
    username: str
    mulai: date
    akhir: date
    terbaru_dulu: bool = False
    bersihkan: bool = True
    link_berita: bool = False
    folder: Path = FOLDER_APP
    cookie_sesi: dict = None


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


def baca_username(masukan):
    teks = masukan.strip().strip("\"'")
    cocok = re.match(
        r"^(?:https?://)?(?:www\.|mobile\.|m\.)?(?:x|twitter)\.com/@?([^/?#\s]+)", teks, re.I
    )
    nama = cocok.group(1) if cocok else teks.lstrip("@").rstrip("/")
    if not re.fullmatch(r"[A-Za-z0-9_]{1,15}", nama) or nama.lower() in NAMA_TERLARANG:
        raise ValueError("Akun tidak dikenali. Contoh yang benar: https://x.com/namaakun atau @namaakun")
    return nama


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


def jalur_perlu_login(jalur):
    teks = str(jalur or "")
    urai = urlparse(teks)
    path = urai.path if urai.scheme or "?" in teks else teks
    kueri = parse_qs(urai.query)
    if any(v.lower() in ("login", "signup") for daftar in kueri.values() for v in daftar):
        return True
    return bool(re.search(r"(?:^|/)(?:login|i/flow/login|i/flow/signup)(?:/|$)", path, re.I))


def bersihkan_nilai_cookie(nilai, nama):
    teks = str(nilai or "").strip().rstrip(";").strip().strip("\"'").strip()
    awalan = f"{nama}="
    if teks.lower().startswith(awalan.lower()):
        teks = teks[len(awalan):].strip().rstrip(";").strip().strip("\"'").strip()
    if not teks:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9._-]{16,512}", teks):
        raise ValueError(f"Format nilai cookie {nama} tidak valid. Pastikan hanya menyalin nilai Value-nya.")
    return teks


def urai_cookie_teks(teks):
    mentah = str(teks or "").strip()
    if not mentah:
        raise ValueError("Data cookie kosong.")
    hasil = {}
    if mentah[0] in "[{":
        try:
            data = json.loads(mentah)
        except ValueError as galat:
            raise ValueError(f"Format JSON cookie tidak valid: {galat}")
        if isinstance(data, list):
            for butir in data:
                if not isinstance(butir, dict):
                    continue
                kunci = str(butir.get("name") or "").strip().lower()
                if kunci in ("auth_token", "ct0") and butir.get("value"):
                    hasil[kunci] = bersihkan_nilai_cookie(butir["value"], kunci)
        elif isinstance(data, dict):
            for kunci in ("auth_token", "ct0"):
                if data.get(kunci):
                    hasil[kunci] = bersihkan_nilai_cookie(data[kunci], kunci)
        else:
            raise ValueError("JSON cookie harus berupa daftar atau objek cookie.")
    else:
        if mentah.lower().startswith("cookie:"):
            mentah = mentah[7:].strip()
        for potongan in re.split(r"[;\r\n]+", mentah):
            bagian = potongan.strip()
            if "=" not in bagian:
                continue
            kunci, nilai = bagian.split("=", 1)
            kunci = kunci.strip().lower()
            if kunci in ("auth_token", "ct0") and nilai.strip():
                hasil[kunci] = bersihkan_nilai_cookie(nilai, kunci)
        if not hasil:
            hasil["auth_token"] = bersihkan_nilai_cookie(mentah, "auth_token")
    if not hasil.get("auth_token"):
        raise ValueError("Cookie auth_token tidak ditemukan.")
    return hasil


def muat_cookie_file(jalur_file):
    berkas = Path(os.path.expandvars(str(jalur_file).strip().strip("\"'"))).expanduser().resolve()
    if not berkas.is_file():
        raise ValueError(f"File cookie tidak ditemukan: {berkas}")
    try:
        isi = berkas.read_text(encoding="utf-8")
    except OSError as galat:
        raise ValueError(f"File cookie tidak bisa dibaca: {galat}")
    return urai_cookie_teks(isi)


def bangun_cookie_playwright(auth_token, ct0="", sekarang=None):
    token = bersihkan_nilai_cookie(auth_token, "auth_token")
    if not token:
        raise ValueError("Nilai auth_token wajib diisi.")
    kedaluwarsa = int((time.time() if sekarang is None else sekarang) + 180 * 86400)
    daftar = [
        {
            "name": "auth_token",
            "value": token,
            "domain": ".x.com",
            "path": "/",
            "expires": kedaluwarsa,
            "httpOnly": True,
            "secure": True,
            "sameSite": "None",
        }
    ]
    csrf = bersihkan_nilai_cookie(ct0, "ct0") if ct0 else ""
    if csrf:
        daftar.append(
            {
                "name": "ct0",
                "value": csrf,
                "domain": ".x.com",
                "path": "/",
                "expires": kedaluwarsa,
                "httpOnly": False,
                "secure": True,
                "sameSite": "Lax",
            }
        )
    return daftar


def pecah_bulan(mulai, akhir):
    segmen = []
    awal = mulai
    while awal <= akhir:
        berikut = (awal.replace(day=1) + timedelta(days=32)).replace(day=1)
        segmen.append((awal, min(akhir, berikut - timedelta(days=1))))
        awal = berikut
    return segmen


def label_bulan(tanggal):
    return f"{NAMA_BULAN[tanggal.month - 1]} {tanggal.year}"


def tanggal_jelas(tanggal):
    return f"{tanggal.day} {label_bulan(tanggal)}"


def waktu_dari_id(id_status):
    return datetime.fromtimestamp(((int(id_status) >> 22) + EPOCH_X) / 1000, timezone.utc)


def baca_waktu(teks, id_status):
    if teks:
        try:
            waktu = datetime.fromisoformat(teks.replace("Z", "+00:00"))
            return waktu if waktu.tzinfo else waktu.replace(tzinfo=timezone.utc)
        except (ValueError, AttributeError):
            pass
        try:
            waktu = parsedate_to_datetime(teks)
            return waktu if waktu.tzinfo else waktu.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError, IndexError):
            pass
    return waktu_dari_id(id_status)


def tanggal_wib(posting):
    return datetime.fromisoformat(posting["waktu"]).astimezone(WIB).date()


def rapikan_teks(teks):
    teks = re.sub(r"[\u200b\u200e\u200f\u2060\ufeff]", "", teks).replace("\r\n", "\n")
    baris = [re.sub(r"[^\S\n]+", " ", potongan).strip() for potongan in teks.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(baris)).strip()


def bersihkan_judul(teks):
    pola = r"selengkapnya\s*:|https?://|\bwww\.|\bpic\.(?:twitter|x)\.com/|\bt\.co/|(?<!\w)#\w"

    def potong(sumber):
        cocok = re.search(pola, sumber, re.I)
        hasil = sumber[:cocok.start()] if cocok else sumber
        return re.sub(r"\s+", " ", hasil).strip().rstrip("|-–:").strip()

    judul = potong(teks)
    if judul:
        return judul
    sisa = re.sub(r"^(?:\s|#\w+|https?://\S+|selengkapnya\s*:)+", "", teks, flags=re.I)
    judul = potong(sisa)
    if judul:
        return judul
    tanpa_url = re.sub(r"\s+", " ", re.sub(r"https?://\S+", "", teks)).strip()
    return tanpa_url or "(tanpa teks)"


def pilih_link_berita(tautan):
    for alamat in tautan:
        inang = (urlparse(alamat).hostname or "").lower()
        if inang and not re.search(r"(^|\.)(x|twitter)\.com$", inang):
            return alamat
    return ""


def _ekstrak_screen_name(isi, lama):
    inti = isi.get("core") or {}
    kandidat = [
        (inti.get("user_results") or {}).get("result"),
        (inti.get("user_result") or {}).get("result"),
        (isi.get("user_results") or {}).get("result"),
        (isi.get("user_result") or {}).get("result"),
        isi.get("author"),
        isi.get("user"),
    ]
    for pengguna in kandidat:
        if not isinstance(pengguna, dict):
            continue
        if isinstance(pengguna.get("user"), dict):
            pengguna = pengguna["user"]
        nama = (
            (pengguna.get("core") or {}).get("screen_name")
            or (pengguna.get("legacy") or {}).get("screen_name")
            or pengguna.get("screen_name")
        )
        if nama:
            return str(nama)
    return str(lama.get("screen_name") or "")


def ambil_dari_json(data):
    tumpukan = [data]
    while tumpukan:
        isi = tumpukan.pop()
        if isinstance(isi, list):
            tumpukan.extend(isi)
            continue
        if not isinstance(isi, dict):
            continue
        tumpukan.extend(isi.values())
        lama = isi.get("legacy")
        if not isinstance(lama, dict):
            continue
        id_tweet = isi.get("rest_id") or isi.get("id_str") or lama.get("id_str")
        catatan = ((isi.get("note_tweet") or {}).get("note_tweet_results") or {}).get("result") or {}
        teks_awal = catatan.get("text") or lama.get("full_text") or lama.get("text")
        if teks_awal is None or not id_tweet or not str(id_tweet).isdigit():
            continue
        try:
            akun = _ekstrak_screen_name(isi, lama)
            if not akun:
                continue
            teks = str(teks_awal)
            entitas = lama.get("entities") or {}
            daftar_url = (entitas.get("urls") or []) + ((catatan.get("entity_set") or {}).get("urls") or [])
            tautan = []
            for butir in daftar_url:
                if not isinstance(butir, dict):
                    continue
                panjang = butir.get("expanded_url") or butir.get("url")
                if not panjang:
                    continue
                if butir.get("url"):
                    teks = teks.replace(butir["url"], panjang)
                if panjang not in tautan:
                    tautan.append(panjang)
            for butir in entitas.get("media") or []:
                if isinstance(butir, dict) and butir.get("url"):
                    teks = teks.replace(butir["url"], "")
            yield {
                "id": str(id_tweet),
                "akun": akun,
                "waktu": str(lama.get("created_at") or ""),
                "teks": html.unescape(teks).strip(),
                "tautan": tautan,
                "balasan": bool(
                    lama.get("in_reply_to_status_id_str")
                    or lama.get("in_reply_to_user_id_str")
                    or lama.get("retweeted_status_result")
                    or lama.get("retweeted_status_id_str")
                    or isi.get("retweeted_status_result")
                ),
            }
        except (KeyError, TypeError, AttributeError):
            continue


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
        self.berkas = FOLDER_CHECKPOINT / f"{username.lower()}_{mulai}_sd_{akhir}.json"
        self.selesai = set()
        self.postingan = {}
        if not self.berkas.exists():
            return
        try:
            data = json.loads(self.berkas.read_text(encoding="utf-8"))
            postingan = {
                str(kunci): {
                    "waktu": datetime.fromisoformat(isi["waktu"]).isoformat(),
                    "teks": str(isi["teks"]),
                    "tautan": list(isi["tautan"]),
                    "lengkap": bool(isi["lengkap"]),
                    "utuh": bool(isi.get("utuh", isi["lengkap"] or len(str(isi["teks"])) < 250)),
                }
                for kunci, isi in data["postingan"].items()
            }
            bulan_terpotong = {
                f"{tanggal_wib(isi):%Y-%m}" for isi in postingan.values() if not isi["utuh"]
            }
            self.selesai = {
                awal for awal in data["selesai"] if postingan and awal[:7] not in bulan_terpotong
            }
            self.postingan = postingan
        except (ValueError, KeyError, TypeError, AttributeError):
            cadangan = self.berkas.with_suffix(f".rusak_{int(time.time())}")
            self.berkas.replace(cadangan)
            layar.log(f"Catatan progres lama rusak, jadi mulai dari awal. File lamanya disimpan sebagai {cadangan.name}", "awas")

    def simpan(self):
        isi = json.dumps(
            {"selesai": sorted(self.selesai), "postingan": self.postingan}, ensure_ascii=False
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
    def __init__(self, atur, headless=False):
        self.atur = atur
        self.headless = headless
        self.stop = False
        self.context = None
        self.page = None
        self.antrean = []
        self.limit_sampai = 0
        self.jumlah_limit = 0
        self.gagal = 0
        self.ditolak = set()
        self.checkpoint = Checkpoint(atur.username, atur.mulai, atur.akhir)
        self.belum_tuntas = []
        self.awalan = ""
        self.mode_cepat = False
        self.status_search = None
        self.waktu_search_ok = 0.0
        self.sesi_ditolak = None
        self.antrean_json = []
        self.tanggal_terbaru_profil = None
        self.stat = {
            "api_json": 0,
            "dom_butir": 0,
            "json_butir": 0,
            "beda_akun": 0,
            "balasan": 0,
            "luar_tanggal": 0,
            "contoh_tanggal": [],
        }
        self._sampel_json_kosong = None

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

    @staticmethod
    def _url_timeline_x(url):
        return bool(re.search(r"SearchTimeline|SearchByRawQuery|SearchAdaptive|search/adaptive|UserTweets", url or "", re.I))

    def saat_respons(self, respons):
        if not self._url_timeline_x(respons.url):
            return
        self.status_search = respons.status
        if respons.status == 200 and not self.waktu_search_ok:
            self.waktu_search_ok = time.monotonic()
        elif respons.status in (401, 403):
            self.sesi_ditolak = respons.status
        elif respons.status == 429:
            try:
                sampai = int(respons.headers.get("x-rate-limit-reset", "0"))
            except ValueError:
                sampai = 0
            sekarang = time.time()
            if not sekarang < sampai < sekarang + 3600:
                sampai = sekarang + 900
            self.limit_sampai = sampai + 5

    def saat_selesai(self, permintaan):
        if not self._url_timeline_x(permintaan.url):
            return
        try:
            respons = permintaan.response()
            if respons and respons.status == 200:
                data = respons.json()
                self.antrean_json.append(data)
        except Exception:
            self.antrean.append(permintaan)

    def _filter_aset(self, route):
        if route.request.resource_type in TIPE_DIBLOKIR:
            route.abort()
        else:
            route.continue_()

    def aktifkan_mode_cepat(self):
        if self.mode_cepat or not self.context:
            return
        self.context.route("**/*", self._filter_aset)
        self.mode_cepat = True
        layar.log("Mode cepat aktif (gambar, video, dan font dilewati)", "ok")

    def ringkasan_halaman(self):
        info = self.nilai(JS_DIAGNOSTIK) or {}
        jalur = urlparse(info.get("url") or (self.page.url if self.page else "")).path or "/"
        status = self.status_search if self.status_search is not None else "belum ada"
        teks = info.get("teks") or info.get("title") or "(halaman kosong/masih memuat)"
        return f"path={jalur} | SearchTimeline={status} | layar=\"{teks[:100]}\""

    def luncurkan(self, playwright, kode):
        folder = FOLDER_SESI / kode
        folder.mkdir(parents=True, exist_ok=True)
        return playwright.chromium.launch_persistent_context(
            str(folder),
            channel=None if kode == "chromium" else kode,
            headless=self.headless,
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
        self.pakai_tab(self.context.pages[0] if self.context.pages else self.context.new_page())

    def pakai_tab(self, tab):
        self.page = tab
        self.antrean = []
        self.antrean_json = []
        tab.on("response", self.saat_respons)
        tab.on("requestfinished", self.saat_selesai)

    def ganti_tab(self):
        lama = self.page
        self.pakai_tab(self.context.new_page())
        try:
            lama.close()
        except Exception:
            pass

    def sudah_login(self):
        return any(k["name"] == "auth_token" and k["value"] for k in self.context.cookies("https://x.com"))

    def terapkan_cookie(self, cookie_sesi):
        daftar = bangun_cookie_playwright(cookie_sesi.get("auth_token", ""), cookie_sesi.get("ct0", ""))
        self.context.clear_cookies(name="auth_token")
        self.context.clear_cookies(name="ct0")
        self.context.add_cookies(daftar)

    def verifikasi_sesi(self):
        if not self.sudah_login():
            return False, "Cookie auth_token belum tersimpan di sesi browser."
        self.buka("https://x.com/home")
        batas = time.monotonic() + 15
        while time.monotonic() < batas:
            alamat = self.page.url
            jalur = urlparse(alamat).path
            if jalur_perlu_login(alamat) or not self.sudah_login():
                return False, "Cookie ditolak atau sudah kedaluwarsa oleh X. Ambil ulang auth_token dan ct0 yang terbaru."
            if jalur.startswith("/account/access"):
                return False, "X meminta verifikasi akun (/account/access). Selesaikan verifikasi di browser harian dulu."
            if jalur.startswith("/home"):
                ada_nav = self.nilai(
                    """() => !!(
                        document.querySelector('[data-testid="AppTabBar_Home_Link"], [data-testid="SideNav_AccountSwitcher_Button"], [data-testid="primaryColumn"], main article') ||
                        /^(Home|Beranda|\\(\\d+\\)\\s*(Home|Beranda))\\s*\\/\\s*X/i.test(document.title || '')
                    )"""
                )
                if ada_nav:
                    return True, "Sesi login X aktif dan valid."
            self.tunggu(0.5)
        if self.sudah_login() and not jalur_perlu_login(self.page.url):
            return True, "Cookie tersimpan dan tidak diarahkan ke halaman login."
        return False, "Sesi belum terkonfirmasi aktif di x.com/home."

    def catat_gagal(self, alasan):
        self.gagal += 1
        if self.gagal > BATAS_GAGAL:
            raise GagalRamah(f"{alasan}. Sudah dicoba {BATAS_GAGAL} kali. Jalankan lagi nanti untuk melanjutkan.")
        layar.log(f"{alasan}. Mencoba lagi ({self.gagal}/{BATAS_GAGAL})", "awas")
        self.tunggu(min(60, 5 * self.gagal), "Menunggu sebelum mencoba lagi")

    def buka(self, alamat):
        from playwright.sync_api import Error

        while True:
            if self.stop:
                raise Berhenti
            try:
                self.page.goto(alamat, wait_until="domcontentloaded", timeout=30000)
                return
            except Error as galat:
                if self.page.is_closed():
                    raise
                if "ERR_ABORTED" in str(galat) or "interrupted by another navigation" in str(galat):
                    return
                self.catat_gagal("Halaman X tidak terbuka, koneksi mungkin tersendat")

    def login(self, paksa=False):
        if paksa:
            self.context.clear_cookies(name="auth_token")
            self.context.clear_cookies(name="ct0")
        elif self.atur.cookie_sesi:
            self.terapkan_cookie(self.atur.cookie_sesi)
            layar.log("Cookie sesi diterapkan, memeriksa ke x.com/home")
            valid, pesan = self.verifikasi_sesi()
            if not valid:
                raise GagalRamah(pesan)
            layar.log(pesan, "ok")
            return
        if self.sudah_login():
            layar.log("Sudah login ke X", "ok")
            return
        if layar.interaktif:
            layar.tulis()
            layar.tulis(layar.cat("  PERLU LOGIN KE X", "1;93"))
            layar.tulis("  Login langsung di browser Playwright sering kena limit/blokir login dari X.")
            layar.tulis("  1  Tempel cookie sesi dari browser biasa yang sudah login (Disarankan)")
            layar.tulis("  2  Impor cookie sesi dari file JSON (ekspor Cookie-Editor)")
            layar.tulis("  3  Login manual di jendela browser Playwright")
            layar.tulis()
            while True:
                pilihan = input("  Pilih cara login [1]: ").strip() or "1"
                if pilihan in ("1", "2", "3"):
                    break
                layar.tulis("  " + layar.cat("Ketik 1, 2, atau 3", "93"))
            if pilihan in ("1", "2"):
                cookie_sesi = tanya_cookie_interaktif(dari_file=(pilihan == "2"))
                self.terapkan_cookie(cookie_sesi)
                layar.log("Memeriksa cookie sesi ke x.com/home")
                valid, pesan = self.verifikasi_sesi()
                if not valid:
                    raise GagalRamah(pesan)
                layar.log("Login berhasil, dipakai sampai aplikasi ditutup", "ok")
                return
        self.buka("https://x.com/i/flow/login")
        layar.tulis()
        layar.tulis(layar.cat("  PERLU LOGIN", "1;93"))
        layar.tulis("  1. Buka jendela browser yang baru muncul.")
        layar.tulis("  2. Login ke akun X dengan username dan password.")
        layar.tulis("  3. Biarkan jendelanya terbuka. Proses lanjut otomatis setelah login berhasil.")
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

    def periksa_profil(self):
        self.antrean = []
        self.antrean_json = []
        self.status_search = None
        self.waktu_search_ok = 0.0
        self.buka(f"https://x.com/{self.atur.username}")
        mulai = time.monotonic()
        batas = mulai + DETIK_PROFIL
        ditemukan = False
        while time.monotonic() < batas:
            info = self.nilai(JS_PROFIL, self.atur.username) or {}
            pesan = info.get("pesan", "")
            if re.search(r"exist|tidak ada|suspend|ditangguhkan|protected|dilindungi|dikunci", pesan, re.I):
                raise GagalRamah(
                    f"Akun @{self.atur.username} tidak bisa diambil. Pesan dari X: {' '.join(pesan.split())[:160]}"
                )
            if info.get("ada") or self.waktu_search_ok:
                ditemukan = True
                break
            layar.status(f"Memeriksa profil @{self.atur.username}... ({int(time.monotonic() - mulai)}d)")
            self.tunggu(0.4)
        terlihat_profil = {}
        self.panen(terlihat_profil)
        if terlihat_profil:
            self.tanggal_terbaru_profil = max(terlihat_profil.values()).astimezone(WIB).date()
        if ditemukan:
            tambahan = (
                f" (postingan terbaru terlihat: {tanggal_jelas(self.tanggal_terbaru_profil)})"
                if self.tanggal_terbaru_profil else ""
            )
            layar.log(f"Akun @{self.atur.username} ditemukan{tambahan}", "ok")
        else:
            layar.log(f"Halaman profil lambat terbuka ({self.ringkasan_halaman()}), langsung lanjut mencari postingan", "awas")

    def nilai(self, skrip, argumen=None):
        from playwright.sync_api import Error

        try:
            return self.page.evaluate(skrip, argumen)
        except Error:
            if self.page.is_closed():
                raise
            return None

    def terima(self, butir, lengkap, terlihat):
        id_status = str(butir["id"])
        if butir["akun"].lower() != self.atur.username.lower():
            self.stat["beda_akun"] += 1
            return False
        if butir["balasan"]:
            self.stat["balasan"] += 1
            self.ditolak.add(id_status)
            self.checkpoint.postingan.pop(id_status, None)
        waktu = baca_waktu(butir["waktu"], id_status)
        tgl = waktu.astimezone(WIB).date()
        if len(self.stat["contoh_tanggal"]) < 20 and tgl not in self.stat["contoh_tanggal"]:
            self.stat["contoh_tanggal"].append(tgl)
        baru = id_status not in terlihat
        terlihat[id_status] = waktu
        if id_status in self.ditolak:
            return baru
        if not self.atur.mulai <= tgl <= self.atur.akhir:
            self.stat["luar_tanggal"] += 1
            return baru
        lama = self.checkpoint.postingan.get(id_status)
        utuh = not butir.get("terpotong", False)
        lebih_baik = lama is not None and not lama["utuh"] and (utuh or len(butir["teks"]) > len(lama["teks"]))
        if lama is None or (lengkap and not lama["lengkap"]) or lebih_baik:
            self.checkpoint.postingan[id_status] = {
                "waktu": waktu.isoformat(),
                "teks": butir["teks"],
                "tautan": butir["tautan"],
                "lengkap": lengkap,
                "utuh": utuh,
            }
        return baru

    def buka_teks_panjang(self):
        for _ in range(6):
            if not self.nilai(JS_BUKA_TEKS):
                return
            self.tunggu(0.5)

    def panen(self, terlihat):
        from playwright.sync_api import Error

        baru = 0
        daftar_json, self.antrean_json = self.antrean_json, []
        for data in daftar_json:
            self.stat["api_json"] += 1
            hasil_json = list(ambil_dari_json(data))
            self.stat["json_butir"] += len(hasil_json)
            if not hasil_json and self._sampel_json_kosong is None and isinstance(data, dict):
                self._sampel_json_kosong = data
            for butir in hasil_json:
                baru += self.terima(butir, True, terlihat)
        antrean, self.antrean = self.antrean, []
        for permintaan in antrean:
            try:
                respons = permintaan.response()
                data = respons.json() if respons and respons.status == 200 else None
            except (Error, ValueError):
                if self.page.is_closed():
                    raise
                continue
            if data is not None:
                self.stat["api_json"] += 1
                hasil_json = list(ambil_dari_json(data))
                self.stat["json_butir"] += len(hasil_json)
                for butir in hasil_json:
                    baru += self.terima(butir, True, terlihat)
        self.buka_teks_panjang()
        daftar_dom = self.nilai(JS_POSTINGAN) or []
        self.stat["dom_butir"] += len(daftar_dom)
        for butir in daftar_dom:
            baru += self.terima(butir, False, terlihat)
        return baru

    def tunggu_limit(self):
        self.jumlah_limit += 1
        if self.jumlah_limit > BATAS_KENA_LIMIT:
            raise GagalRamah("X masih membatasi akses. Coba lagi beberapa jam lagi, progres sudah tersimpan.")
        detik = max(5, self.limit_sampai - time.time())
        layar.log(f"X membatasi akses sementara. Menunggu sekitar {int(detik // 60) + 1} menit.", "awas")
        self.checkpoint.simpan()
        self.tunggu(detik, "Dibatasi X, lanjut otomatis dalam")
        self.limit_sampai = 0

    def tunggu_muat(self):
        mulai = time.monotonic()
        batas = mulai + DETIK_MUAT
        while time.monotonic() < batas:
            if self.sesi_ditolak in (401, 403):
                layar.log(f"Sesi ditolak oleh X (HTTP {self.sesi_ditolak})", "awas")
                raise PerluLogin
            alamat = self.page.url
            jalur = urlparse(alamat).path
            if jalur_perlu_login(alamat):
                raise PerluLogin
            if jalur.startswith("/account/access"):
                raise GagalRamah(
                    "X meminta verifikasi akun Anda. Selesaikan verifikasi itu di x.com, lalu jalankan lagi."
                )
            if re.search(r"/i/flow/|/onboarding", jalur, re.I):
                if not self.sudah_login():
                    raise PerluLogin
                raise GagalRamah(
                    f"X menampilkan halaman tambahan ({jalur}). Selesaikan di browser harian atau perbarui cookie sesi di menu 2."
                )
            keadaan = self.nilai(JS_KEADAAN)
            if self.limit_sampai:
                return keadaan
            if keadaan and (keadaan["artikel"] or keadaan["kosong"] or keadaan["ulang"]):
                return keadaan
            if self.antrean_json or (self.waktu_search_ok and (time.monotonic() - self.waktu_search_ok) >= 1.5):
                return keadaan or {"artikel": 0, "kosong": not bool(self.antrean_json), "memuat": False, "ulang": False}
            layar.status(f"{self.awalan}memuat halaman X... ({int(time.monotonic() - mulai)}d)")
            self.tunggu(0.35)
        return None

    def telusuri(self, sejak, sampai, terlihat):
        kueri = f"from:{self.atur.username} since:{sejak} until:{sampai} -filter:replies"
        self.antrean = []
        self.antrean_json = []
        self.status_search = None
        self.waktu_search_ok = 0.0
        self.sesi_ditolak = None
        self.buka(f"https://x.com/search?q={quote(kueri)}&src=typed_query&f=live")
        keadaan = self.tunggu_muat()
        if keadaan is None and not self.limit_sampai:
            if not self.sudah_login():
                raise PerluLogin
            self.catat_gagal(f"Hasil pencarian tidak muncul ({self.ringkasan_halaman()})")
            return "ulang"
        layar_ini = {}
        macet = 0
        putaran = 0
        terakhir_baru = time.monotonic()
        while True:
            if self.stop:
                raise Berhenti
            baru = self.panen(layar_ini)
            maju = any(kunci not in terlihat for kunci in layar_ini)
            terlihat.update(layar_ini)
            layar.status(f"{self.awalan}{len(self.checkpoint.postingan)} postingan terkumpul | gulir #{putaran + 1}")
            if baru:
                macet = 0
                terakhir_baru = time.monotonic()
            if maju:
                self.gagal = 0
                self.jumlah_limit = 0
            if self.limit_sampai:
                self.tunggu_limit()
                return "ulang"
            keadaan = self.nilai(JS_KEADAAN)
            if keadaan is None:
                self.catat_gagal("Halaman X belum bisa dibaca")
                return "ulang"
            if keadaan["ulang"]:
                self.catat_gagal("X gagal memuat postingan")
                if not self.nilai(JS_KLIK_ULANG):
                    return "ulang"
                self.jeda()
                continue
            if keadaan["kosong"] and not keadaan["artikel"]:
                return "habis"
            if not baru:
                macet += 1
                if macet > BATAS_MACET and time.monotonic() - terakhir_baru >= DETIK_MACET:
                    if keadaan["artikel"] and not layar_ini:
                        raise GagalRamah(
                            "Postingan tampil di layar tetapi tidak bisa dibaca. X mungkin mengubah tampilannya lagi."
                        )
                    return "gantung" if keadaan["memuat"] or not keadaan["artikel"] else "habis"
            self.nilai(JS_GULIR, macet)
            putaran += 1
            if putaran % 10 == 0:
                self.checkpoint.simpan()
            self.jeda()

    def ambil_bulan(self, awal, akhir):
        sejak = awal - timedelta(days=1)
        sampai = akhir + timedelta(days=1)
        terlihat = {}
        gantung = 0
        while True:
            sebelum = len(terlihat)
            try:
                hasil = self.telusuri(sejak, sampai, terlihat)
            except PerluLogin:
                layar.log("X meminta login lagi", "awas")
                self.login(paksa=True)
                continue
            bertambah = len(terlihat) > sebelum
            if hasil == "gantung":
                gantung += 1
                if gantung > 2:
                    return False
            elif hasil == "habis" and not bertambah:
                return True
            if not terlihat:
                continue
            tertua = min(terlihat.values()).date()
            berikut = tertua + timedelta(days=1)
            if hasil == "habis" and (tertua <= sejak or berikut >= sampai):
                return True
            sampai = min(sampai, berikut)

    def ambil_bulan_aman(self, awal, akhir):
        for percobaan in range(1, BATAS_PULIH + 2):
            try:
                return self.ambil_bulan(awal, akhir)
            except (Berhenti, GagalRamah):
                raise
            except Exception:
                if self.stop or percobaan > BATAS_PULIH:
                    raise
                catat_error()
                self.checkpoint.simpan()
                self.ganti_tab()
                layar.log(f"Tab browser bermasalah, dibuka ulang ({percobaan}/{BATAS_PULIH})", "awas")
                self.tunggu(3)

    def jumlah_di(self, awal, akhir):
        return sum(awal <= tanggal_wib(p) <= akhir for p in self.checkpoint.postingan.values())

    def ambil_dari_profil(self, maks_gulir=140):
        layar.log(f"Mengambil langsung dari timeline profil @{self.atur.username} sebagai jalur cadangan", "awas")
        self.awalan = f"[Profil @{self.atur.username}] "
        self.antrean = []
        self.antrean_json = []
        self.status_search = None
        self.waktu_search_ok = 0.0
        self.sesi_ditolak = None
        self.buka(f"https://x.com/{self.atur.username}")
        self.tunggu_muat()
        terlihat = {}
        macet = 0
        terakhir_baru = time.monotonic()
        for putaran in range(1, maks_gulir + 1):
            if self.stop:
                raise Berhenti
            baru = self.panen(terlihat)
            if terlihat:
                terbaru = max(terlihat.values()).astimezone(WIB).date()
                if not self.tanggal_terbaru_profil or terbaru > self.tanggal_terbaru_profil:
                    self.tanggal_terbaru_profil = terbaru
            layar.status(f"{self.awalan}{len(self.checkpoint.postingan)} postingan terkumpul | gulir #{putaran}")
            if baru:
                macet = 0
                terakhir_baru = time.monotonic()
            else:
                macet += 1
                if macet > BATAS_MACET and time.monotonic() - terakhir_baru >= DETIK_MACET:
                    break
            urut_waktu = sorted(terlihat.values(), reverse=True)
            lewat_batas = [w for w in urut_waktu[1:] if w.astimezone(WIB).date() < self.atur.mulai]
            if len(lewat_batas) >= 4:
                break
            self.nilai(JS_GULIR, macet)
            if putaran % 10 == 0:
                self.checkpoint.simpan()
            self.jeda()
        self.checkpoint.simpan()

    def proses(self):
        semua = pecah_bulan(self.atur.mulai, self.atur.akhir)
        segmen = [s for s in semua if s[0] <= hari_ini()]
        if len(segmen) < len(semua):
            layar.log(f"{len(semua) - len(segmen)} bulan dilewati karena belum tiba")
        sisa = [s for s in segmen if s[0].isoformat() not in self.checkpoint.selesai]
        if self.checkpoint.postingan or self.checkpoint.selesai:
            layar.log(
                f"Melanjutkan proses sebelumnya: {len(segmen) - len(sisa)} bulan sudah selesai, "
                f"{len(self.checkpoint.postingan)} postingan sudah tersimpan", "ok",
            )
        if not sisa:
            layar.log("Semua bulan sudah pernah diambil, langsung membuat Excel", "ok")
            return
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            try:
                self.buka_browser(playwright)
                self.login()
                self.aktifkan_mode_cepat()
                self.periksa_profil()
                perlu_cadangan_profil = False
                for nomor, (awal, akhir) in enumerate(segmen, 1):
                    if (awal, akhir) not in sisa:
                        continue
                    self.awalan = f"[{nomor}/{len(segmen)}] {label_bulan(awal)}: "
                    layar.log(f"{self.awalan}mulai mengambil")
                    try:
                        tuntas = self.ambil_bulan_aman(awal, akhir)
                    except GagalRamah as galat:
                        if "verifikasi akun" in str(galat).lower():
                            raise
                        layar.log(f"{self.awalan}{galat}", "awas")
                        self.gagal = 0
                        perlu_cadangan_profil = True
                        self.belum_tuntas.append(label_bulan(awal))
                        break
                    if tuntas and akhir < hari_ini():
                        self.checkpoint.selesai.add(awal.isoformat())
                    self.checkpoint.simpan()
                    jumlah = self.jumlah_di(awal, akhir)
                    if tuntas:
                        layar.log(f"{self.awalan}{jumlah} postingan", "ok")
                    else:
                        self.belum_tuntas.append(label_bulan(awal))
                        perlu_cadangan_profil = True
                        layar.log(f"{self.awalan}{jumlah} postingan, mungkin belum semuanya", "awas")
                if perlu_cadangan_profil or not self.checkpoint.postingan:
                    sebelum = len(self.checkpoint.postingan)
                    self.ambil_dari_profil()
                    tambahan = len(self.checkpoint.postingan) - sebelum
                    if tambahan > 0:
                        self.belum_tuntas.clear()
                        layar.log(f"Timeline profil menambahkan {tambahan} postingan", "ok")
                if not self.checkpoint.postingan:
                    st = self.stat
                    layar.log(
                        f"Diagnostik 0 hasil: api_json={st['api_json']} | json_butir={st['json_butir']} | "
                        f"dom_butir={st['dom_butir']} | beda_akun={st['beda_akun']} | "
                        f"balasan/rt={st['balasan']} | luar_tanggal={st['luar_tanggal']} | {self.ringkasan_halaman()}",
                        "awas",
                    )
                    if st["contoh_tanggal"]:
                        tgl_min = min(st["contoh_tanggal"])
                        tgl_maks = max(st["contoh_tanggal"])
                        layar.log(
                            f"Postingan @{self.atur.username} yang terlihat bertanggal {tanggal_jelas(tgl_min)} s.d. {tanggal_jelas(tgl_maks)} "
                            f"(rentang yang dicari: {tanggal_jelas(self.atur.mulai)} s.d. {tanggal_jelas(self.atur.akhir)}).",
                            "awas",
                        )
                    elif self.tanggal_terbaru_profil and not (self.atur.mulai <= self.tanggal_terbaru_profil <= self.atur.akhir):
                        layar.log(
                            f"Tidak ada postingan pada {tanggal_jelas(self.atur.mulai)} s.d. {tanggal_jelas(self.atur.akhir)}. "
                            f"Postingan terbaru di profil @{self.atur.username} bertanggal {tanggal_jelas(self.tanggal_terbaru_profil)}.",
                            "awas",
                        )
                    if st["api_json"] > 0 and st["json_butir"] == 0 and self._sampel_json_kosong is not None:
                        try:
                            berkas_dbg = FOLDER_APP / "debug_struktur.json"
                            berkas_dbg.write_text(
                                json.dumps(self._sampel_json_kosong, ensure_ascii=False)[:12000],
                                encoding="utf-8",
                            )
                            layar.log(f"Sampel respons API disimpan ke {berkas_dbg.name} untuk dicek", "awas")
                        except OSError:
                            pass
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
            berhasil = not self.belum_tuntas
            if self.belum_tuntas:
                layar.log(
                    f"Mungkin belum lengkap: {', '.join(self.belum_tuntas)}. Isi akun dan tanggal yang sama untuk mengecek ulang.", "awas"
                )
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
            if self.checkpoint.postingan or self.checkpoint.selesai:
                self.checkpoint.simpan()
            if not self.checkpoint.postingan:
                layar.log("Belum ada postingan yang terkumpul, jadi Excel tidak dibuat", "awas")
                return berhasil, None
            berkas = ekspor_excel(self.atur, self.checkpoint.postingan)
            terpotong = sum(not isi["utuh"] for isi in self.checkpoint.postingan.values())
            if terpotong:
                layar.log(
                    f"{terpotong} postingan panjang belum terbaca penuh. Isi akun dan tanggal yang sama untuk mencoba lagi.", "awas"
                )
            layar.log(f"{len(self.checkpoint.postingan)} postingan disimpan ke:", "ok")
            layar.tulis(f"          {berkas}")
            return berhasil, berkas
        except Exception:
            catat_error()
            layar.log(f"Excel gagal dibuat, tetapi data aman di folder checkpoint. Rincian: {FILE_ERROR}", "gagal")
            return False, None
        finally:
            signal.signal(signal.SIGINT, sebelumnya)


def ekspor_excel(atur, postingan):
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    buku = Workbook()
    lembar = buku.active
    lembar.title = "Data"
    judul_kolom = ["No", "Judul", "Link Postingan", "Tanggal Publish"]
    if atur.link_berita:
        judul_kolom.append("Link Berita")
    lembar.append(judul_kolom)
    for sel in lembar[1]:
        sel.font = Font(bold=True, color="FFFFFF")
        sel.fill = PatternFill("solid", fgColor="1F4E78")
        sel.alignment = Alignment(horizontal="center", vertical="center")
    lembar.row_dimensions[1].height = 26

    def isi_teks(baris, kolom, nilai):
        sel = lembar.cell(baris, kolom)
        sel.value = ILLEGAL_CHARACTERS_RE.sub("", nilai)[:32767]
        sel.data_type = "s"
        return sel

    def isi_link(baris, kolom, alamat):
        sel = isi_teks(baris, kolom, alamat)
        if alamat and len(alamat) <= 2000:
            sel.hyperlink = alamat
            sel.font = Font(color="0563C1", underline="single")
        sel.alignment = Alignment(vertical="center")

    lebar = [6, 20, 20, 18, 20]
    urut = sorted(postingan, key=int, reverse=atur.terbaru_dulu)
    daftar_judul = []
    for nomor, id_status in enumerate(urut, 1):
        posting = postingan[id_status]
        baris = nomor + 1
        teks = rapikan_teks(posting["teks"])
        judul = bersihkan_judul(teks) if atur.bersihkan else (teks or "(tanpa teks)")
        daftar_judul.append(judul)
        lembar.cell(baris, 1, nomor).alignment = Alignment(horizontal="center", vertical="center")
        isi_teks(baris, 2, judul).alignment = Alignment(wrap_text=True, vertical="center")
        alamat = f"https://x.com/{atur.username}/status/{id_status}"
        isi_link(baris, 3, alamat)
        tanggal = lembar.cell(baris, 4, tanggal_wib(posting))
        tanggal.number_format = r"dd\/mm\/yyyy"
        tanggal.alignment = Alignment(horizontal="center", vertical="center")
        lebar[1] = max(lebar[1], min(80, max(map(len, judul.split("\n"))) + 2))
        lebar[2] = max(lebar[2], len(alamat) + 2)
        if atur.link_berita:
            berita = pilih_link_berita(posting["tautan"])
            isi_link(baris, 5, berita)
            lebar[4] = max(lebar[4], min(70, len(berita) + 2))
    for indeks in range(len(judul_kolom)):
        lembar.column_dimensions["ABCDE"[indeks]].width = lebar[indeks]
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

    nama = f"laporan_x_{atur.username}_{atur.mulai}_sd_{atur.akhir}"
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


def isi_formulir():
    langkah(
        1, "Akun X",
        "Akun siapa yang postingannya mau diambil?",
        "Contoh: @namaakun atau https://x.com/namaakun",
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
        "Contoh postingan: Harga beras naik Selengkapnya: https://contoh.com #beras",
        "",
        "y = judulnya saja      Harga beras naik",
        "t = seluruh teksnya    Harga beras naik Selengkapnya: https://contoh.com #beras",
    )
    bersihkan = tanya("Ambil judulnya saja? (y/t)", "y", baca_ya_tidak)
    langkah(
        5, "Kolom link berita",
        "Excel selalu berisi link ke postingan X.",
        "Kalau postingannya memuat link ke situs berita, link itu bisa ikut dicatat.",
        "",
        "y = tambah kolom link berita",
        "t = tidak perlu",
    )
    link_berita = tanya("Tambah kolom link berita? (y/t)", "t", baca_ya_tidak)
    langkah(
        6, "Tempat menyimpan Excel",
        "Tekan Enter untuk menyimpan di folder dalam [ ].",
        "Kalau mau di tempat lain, tempel alamat foldernya. Contoh: D:\\Laporan",
    )
    folder = tanya("Folder", str(FOLDER_APP), baca_folder)
    return Pengaturan(
        username=username, mulai=mulai, akhir=akhir, terbaru_dulu=terbaru_dulu,
        bersihkan=bersihkan, link_berita=link_berita, folder=folder,
    )


def tampilkan_ringkasan(atur):
    kolom = "No, Judul, Link Postingan, Tanggal Publish" + (", Link Berita" if atur.link_berita else "")
    layar.bersih("Periksa dulu")
    layar.tulis(f"  Akun           @{atur.username}")
    layar.tulis(f"  Tanggal        {tanggal_jelas(atur.mulai)} sampai {tanggal_jelas(atur.akhir)}")
    layar.tulis(f"  Baris teratas  {'Postingan paling baru' if atur.terbaru_dulu else 'Postingan paling lama'}")
    layar.tulis(f"  Isi judul      {'Judulnya saja' if atur.bersihkan else 'Seluruh teks postingan'}")
    layar.tulis(f"  Kolom Excel    {kolom}")
    layar.tulis(f"  Disimpan di    {atur.folder}")
    layar.tulis()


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


def tanya_cookie_interaktif(dari_file=False):
    layar.tulis()
    if dari_file:
        layar.tulis("  Ekspor cookie x.com ke file JSON (misalnya lewat ekstensi Cookie-Editor),")
        layar.tulis("  lalu tempel lokasi file JSON-nya di bawah.")
        layar.tulis()
        return tanya("File JSON cookie", "", muat_cookie_file)
    layar.tulis("  Cara mengambil cookie dari browser biasa (Chrome/Edge/Firefox) yang SUDAH login X:")
    layar.tulis("  1. Buka https://x.com di browser harian Anda.")
    layar.tulis("  2. Tekan F12 -> tab Application (Chrome/Edge) atau Storage (Firefox) -> Cookies -> https://x.com")
    layar.tulis("  3. Salin Value dari auth_token (wajib) dan ct0 (disarankan).")
    layar.tulis("     Atau langsung tempel seluruh string Cookie: auth_token=...; ct0=...")
    layar.tulis()
    while True:
        masukan = input("  auth_token (atau string Cookie): ").strip()
        try:
            hasil = urai_cookie_teks(masukan)
            break
        except ValueError as galat:
            layar.tulis("  " + layar.cat(str(galat), "93"))
    if not hasil.get("ct0"):
        while True:
            ct0 = input("  ct0 (opsional, Enter untuk lewati): ").strip()
            if not ct0:
                break
            try:
                hasil["ct0"] = bersihkan_nilai_cookie(ct0, "ct0")
                break
            except ValueError as galat:
                layar.tulis("  " + layar.cat(str(galat), "93"))
    return hasil


def jalankan_kelola_sesi(cookie_sesi=None, hapus=False):
    siapkan_paket()
    from playwright.sync_api import sync_playwright

    dummy = Pengaturan(username="x", mulai=hari_ini(), akhir=hari_ini())
    scraper = Scraper(dummy)
    with sync_playwright() as playwright:
        try:
            scraper.buka_browser(playwright)
            if hapus:
                scraper.context.clear_cookies(name="auth_token")
                scraper.context.clear_cookies(name="ct0")
                layar.log("Cookie sesi X dihapus dari sesi_browser", "ok")
                return
            if cookie_sesi:
                scraper.terapkan_cookie(cookie_sesi)
                layar.log("Cookie diterapkan ke sesi_browser, memverifikasi ke x.com/home")
            else:
                layar.log("Memeriksa sesi login yang tersimpan di sesi_browser")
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
    layar.bersih("Kelola Sesi Login X")
    layar.tulis("  1  Tempel cookie auth_token + ct0 dari browser biasa")
    layar.tulis("  2  Impor cookie dari file JSON (Cookie-Editor)")
    layar.tulis("  3  Cek apakah sesi yang tersimpan masih aktif")
    layar.tulis("  4  Hapus cookie sesi tersimpan")
    layar.tulis("  0  Kembali")
    layar.tulis()
    pilihan = input("  Ketik angka pilihan, lalu Enter: ").strip()
    if pilihan == "0" or not pilihan:
        return
    if pilihan == "1":
        cookie_sesi = tanya_cookie_interaktif(dari_file=False)
        jalankan_kelola_sesi(cookie_sesi=cookie_sesi)
    elif pilihan == "2":
        cookie_sesi = tanya_cookie_interaktif(dari_file=True)
        jalankan_kelola_sesi(cookie_sesi=cookie_sesi)
    elif pilihan == "3":
        jalankan_kelola_sesi()
    elif pilihan == "4":
        jalankan_kelola_sesi(hapus=True)
    else:
        layar.tulis("  " + layar.cat("Pilihan tidak dikenal.", "93"))
    tunggu_enter()


def menu():
    pesan = ""
    while True:
        layar.bersih(NAMA_APP)
        layar.tulis("  1  Ambil postingan")
        layar.tulis("  2  Import / cek sesi login X (cookie)")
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
        prog=NAMA_APP, description="Ambil postingan publik X ke Excel. Tanpa argumen, menu interaktif dibuka."
    )
    pengurai.add_argument("akun", nargs="?", type=argumen_dari(baca_username), help="link profil atau username X")
    pengurai.add_argument("--mulai", type=argumen_dari(baca_tanggal), default=TANGGAL_MULAI_AWAL, help="YYYY-MM-DD")
    pengurai.add_argument("--akhir", type=argumen_dari(baca_tanggal), default=TANGGAL_AKHIR_AWAL, help="YYYY-MM-DD")
    pengurai.add_argument("--terbaru-dulu", action="store_true", help="urutkan dari yang terbaru")
    pengurai.add_argument("--judul-utuh", action="store_true", help="jangan bersihkan judul")
    pengurai.add_argument("--link-berita", action="store_true", help="tambahkan kolom link berita")
    pengurai.add_argument("--folder", type=argumen_dari(baca_folder), default=str(FOLDER_APP), help="folder hasil Excel")
    pengurai.add_argument("--cookie-file", type=argumen_dari(muat_cookie_file), default=None, help="file JSON/teks berisi auth_token dan ct0")
    pengurai.add_argument("--auth-token", default=os.environ.get("X_AUTH_TOKEN", ""), help="nilai cookie auth_token (atau env X_AUTH_TOKEN)")
    pengurai.add_argument("--ct0", default=os.environ.get("X_CT0", ""), help="nilai cookie ct0 (atau env X_CT0)")
    opsi = pengurai.parse_args()
    if not opsi.akun:
        menu()
        return 0
    try:
        periksa_rentang(opsi.mulai, opsi.akhir)
        cookie_sesi = opsi.cookie_file
        if not cookie_sesi and opsi.auth_token:
            cookie_sesi = {"auth_token": bersihkan_nilai_cookie(opsi.auth_token, "auth_token")}
            if opsi.ct0:
                cookie_sesi["ct0"] = bersihkan_nilai_cookie(opsi.ct0, "ct0")
    except ValueError as galat:
        pengurai.error(str(galat))
    atur = Pengaturan(
        username=opsi.akun, mulai=opsi.mulai, akhir=opsi.akhir, terbaru_dulu=opsi.terbaru_dulu,
        bersihkan=not opsi.judul_utuh, link_berita=opsi.link_berita,
        folder=opsi.folder, cookie_sesi=cookie_sesi,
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
