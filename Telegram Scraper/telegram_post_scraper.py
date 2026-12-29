import argparse
import asyncio
import ctypes
import getpass
import importlib
import json
import logging
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

NAMA_APP = "telegram_post_scraper"
FOLDER_APP = Path(__file__).resolve().parent
FOLDER_CHECKPOINT = FOLDER_APP / "checkpoint"
FILE_API = FOLDER_APP / "api_telegram.json"
FILE_ERROR = FOLDER_APP / "telegram_post_scraper_error.log"
SITUS = "https://t.me"
AGEN = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
WIB = timezone(timedelta(hours=7))
TANGGAL_MULAI_AWAL = "2026-01-01"
TANGGAL_AKHIR_AWAL = "2026-12-31"
JEDA_MIN = 0.5
JEDA_MAKS = 1.0
DETIK_TUNGGU_HALAMAN = 25
DETIK_LIMIT = 60
DETIK_SIMPAN = 10
BATAS_GAGAL = 6
BATAS_KENA_LIMIT = 5
BATAS_HYPERLINK = 65000
JEDA_AKUN = 1.0
UKURAN_HALAMAN_AKUN = 100
JUMLAH_CHAT_DITAMPILKAN = 20
SEMUA_CHAT = "Semua channel dan grup"
PESAN_GAGAL_KELUAR = (
    "Akun belum bisa dikeluarkan dari server. Buka Telegram > Pengaturan > Perangkat, "
    "lalu akhiri sesi telegram_post_scraper."
)
TAG_KOSONG = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr",
}
NAMA_TERLARANG = {"joinchat", "addstickers", "addemoji", "share", "proxy", "socks", "login", "iv", "addlist"}
NAMA_BULAN = [
    "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]
PANDUAN = """
  Tanpa login (menu 1)
     Untuk channel publik. Isi @namachannel dan tanggalnya, lalu tunggu.

  Dengan login (menu 2)
     Untuk channel, grup, dan chat yang ada di akun Anda. Bisa juga mencari
     kata kunci di semua channel dan grup sekaligus.
     1. Buka https://my.telegram.org, pilih API development tools, lalu buat
        aplikasi untuk mendapat api_id dan api_hash. Cukup sekali.
     2. Masukkan api_id, api_hash, nomor HP, dan kode dari Telegram.

  Berhenti      Tekan Ctrl+C. Data yang sudah terkumpul masuk ke Excel.
  Lanjutkan     Hanya untuk menu 1. Isi channel dan tanggal yang sama.
  Kata kunci    Menyaring teks dan link. Tulisan di dalam gambar tidak terbaca.

  Login tidak disimpan di komputer. Saat aplikasi ditutup, akun dikeluarkan,
  jadi Anda perlu memasukkan kode lagi lain kali.
  Jangan berikan kode login atau api_hash ke siapa pun.
"""


class Berhenti(Exception):
    pass


class GagalRamah(Exception):
    pass


@dataclass
class Pengaturan:
    username: str
    mulai: date
    akhir: date
    terbaru_dulu: bool = False
    bersihkan: bool = True
    detail: bool = False
    kata_kunci: tuple = ()
    akun: bool = False
    nama_chat: str = ""
    teliti: bool = True
    folder: Path = FOLDER_APP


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


def siapkan_paket(*tambahan):
    kurang = []
    for paket in ("openpyxl", *tambahan):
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
    if re.search(r"(?:t|telegram)\.(?:me|dog)/(?:\+|joinchat/|c/)", teks, re.I):
        raise ValueError("Itu link channel privat. Yang bisa diambil hanya channel publik, contoh https://t.me/namachannel")
    cocok = re.match(r"^(?:https?://)?(?:www\.)?(?:t|telegram)\.(?:me|dog)/(?:s/)?@?([^/?#\s]+)", teks, re.I)
    if not cocok:
        cocok = re.match(r"^(?:https?://)?(?!www\.)([a-z0-9_]+)\.t\.me(?:[/?#]|$)", teks, re.I)
    nama = (cocok.group(1) if cocok else teks.lstrip("@").rstrip("/")).lower()
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,31}", nama) or nama in NAMA_TERLARANG:
        raise ValueError("Channel tidak dikenali. Contoh yang benar: https://t.me/namachannel atau @namachannel")
    return nama


def tanggal_wib(posting):
    return datetime.fromisoformat(posting["waktu"]).astimezone(WIB).date()


def rapikan_teks(teks):
    teks = re.sub(r"[\u200b\u200e\u200f\u2060\ufeff]", "", teks).replace("\r\n", "\n")
    baris = [re.sub(r"[^\S\n]+", " ", potongan).strip() for potongan in teks.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(baris)).strip()


def bersihkan_judul(teks):
    pola = r"selengkapnya\s*:|https?://|\bwww\.|(?<!\w)#\w"
    for baris in teks.split("\n"):
        if not re.search(r"\w", re.sub(r"#\w+|https?://\S+", "", baris)):
            continue
        baris = re.sub(r"^\W*(?:#\w+\s*)+", lambda awal: awal.group(0).replace("#", ""), baris)
        cocok = re.search(pola, baris, re.I)
        judul = re.sub(r"\s+", " ", baris[:cocok.start()] if cocok else baris).strip().rstrip("|-–:").strip()
        if re.search(r"\w", judul):
            return judul
    return re.sub(r"\s+", " ", re.sub(r"https?://\S+", "", teks)).strip() or "(tanpa teks)"


def baca_kata_kunci(masukan):
    potongan = [re.sub(r"\s+", " ", kata).strip() for kata in re.sub(r"[“”]", '"', masukan).split(",")]
    kata_kunci = tuple(dict.fromkeys(kata.lower() for kata in potongan if kata))
    if any(not re.search(r"[^\W_]", kata) for kata in kata_kunci):
        raise ValueError("Kata kunci harus berisi huruf atau angka. Pisahkan beberapa kata dengan koma")
    return kata_kunci


def baca_kata_wajib(masukan):
    kata_kunci = baca_kata_kunci(masukan)
    if not kata_kunci:
        raise ValueError("Kata kunci wajib diisi")
    return kata_kunci


def cari_kata(posting, kata_kunci):
    isi = re.sub(r"\s+", " ", "\n".join([posting["teks"], *posting["link"]])).lower()
    ketemu = []
    for kata in kata_kunci:
        if len(kata) > 2 and kata[0] == kata[-1] == '"':
            cocok = re.search(rf"(?<!\w){re.escape(kata.strip(chr(34)).strip())}(?!\w)", isi)
        else:
            cocok = kata.replace('"', "") in isi
        if cocok:
            ketemu.append(kata.replace('"', ""))
    return ketemu


def baca_link(pesan):
    hasil = []
    for wadah in pesan.semua("js-message_text", "tgme_widget_message_link_preview", "tgme_widget_message_inline_button"):
        if "js-message_reply_text" in wadah.kelas:
            continue
        for simpul in wadah.telusuri():
            alamat = simpul.atribut.get("href") or ""
            if re.match(r"https?://", alamat, re.I) and alamat not in hasil:
                hasil.append(alamat)
    return hasil


def baca_jumlah(teks):
    cocok = re.fullmatch(r"([\d.,]+)\s*([KMB]?)", teks.replace(" ", "").replace("\xa0", "").strip(), re.I)
    if not cocok:
        return None
    try:
        angka = float(cocok.group(1).replace(",", ""))
    except ValueError:
        return None
    return round(angka * {"": 1, "K": 1_000, "M": 1_000_000, "B": 1_000_000_000}[cocok.group(2).upper()])


class Simpul:
    def __init__(self, tag="", atribut=None):
        self.tag = tag
        self.atribut = atribut or {}
        self.kelas = set((self.atribut.get("class") or "").split())
        self.isi = []

    def telusuri(self):
        tumpukan = [self]
        while tumpukan:
            simpul = tumpukan.pop()
            yield simpul
            tumpukan.extend(anak for anak in reversed(simpul.isi) if isinstance(anak, Simpul))

    def semua(self, *kelas):
        return [simpul for simpul in self.telusuri() if simpul.kelas.intersection(kelas)]

    def satu(self, *kelas):
        return next((simpul for simpul in self.telusuri() if simpul.kelas.intersection(kelas)), None)

    def teks(self):
        potongan = []
        tumpukan = [self]
        while tumpukan:
            isi = tumpukan.pop()
            if isinstance(isi, str):
                potongan.append(isi)
            elif isi.tag == "br":
                potongan.append("\n")
            else:
                if isi.tag in ("blockquote", "pre", "div", "p"):
                    potongan.append("\n")
                    tumpukan.append("\n")
                tumpukan.extend(reversed(isi.isi))
        return "".join(potongan).strip()


class PembacaHtml(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.akar = Simpul()
        self.jalur = [self.akar]

    def handle_starttag(self, tag, attrs):
        simpul = Simpul(tag, dict(attrs))
        self.jalur[-1].isi.append(simpul)
        if tag not in TAG_KOSONG:
            self.jalur.append(simpul)

    def handle_startendtag(self, tag, attrs):
        self.jalur[-1].isi.append(Simpul(tag, dict(attrs)))

    def handle_endtag(self, tag):
        for posisi in range(len(self.jalur) - 1, 0, -1):
            if self.jalur[posisi].tag == tag:
                del self.jalur[posisi:]
                return

    def handle_data(self, data):
        self.jalur[-1].isi.append(data)


def urai_html(teks):
    pembaca = PembacaHtml()
    pembaca.feed(teks)
    pembaca.close()
    return pembaca.akar


def baca_jenis(pesan):
    for jenis, kelas in (
        ("Polling", ("tgme_widget_message_poll",)),
        ("Album", ("tgme_widget_message_grouped_wrap",)),
        ("Video", ("tgme_widget_message_video_player", "tgme_widget_message_roundvideo_player")),
        ("Foto", ("tgme_widget_message_photo_wrap",)),
        ("Pesan suara", ("tgme_widget_message_voice_player", "tgme_widget_message_voice")),
        ("Dokumen", ("tgme_widget_message_document_wrap", "tgme_widget_message_document")),
        ("Stiker", ("tgme_widget_message_sticker_wrap", "tgme_widget_message_sticker")),
        ("Lokasi", ("tgme_widget_message_location_wrap", "tgme_widget_message_location")),
        ("Lainnya", ("message_media_not_supported_wrap",)),
    ):
        if pesan.satu(*kelas):
            return jenis
    return "Teks"


def baca_pesan(pesan):
    tautan = pesan.atribut["data-post"]
    nomor = tautan.rsplit("/", 1)[-1]
    tanggal = pesan.satu("tgme_widget_message_date")
    waktu = next((s.atribut["datetime"] for s in tanggal.telusuri() if s.atribut.get("datetime")), "") if tanggal else ""
    if not nomor.isdigit() or not waktu:
        raise ValueError(f"Postingan {tautan} tidak bisa dibaca")
    datetime.fromisoformat(waktu)
    teks = next(
        (s.teks() for s in pesan.semua("js-message_text", "tgme_widget_message_text") if "js-message_reply_text" not in s.kelas), "",
    )
    if not teks:
        teks = "\n".join(
            s.teks() for s in pesan.semua(
                "tgme_widget_message_poll_question", "tgme_widget_message_document_title", "tgme_widget_message_location_title",
            )
        )
    dilihat = pesan.satu("tgme_widget_message_views")
    reaksi = [
        "".join(isi for isi in s.isi if isinstance(isi, str)) for s in pesan.semua("tgme_reaction")
    ]
    asal = pesan.satu("tgme_widget_message_forwarded_from_name")
    return {
        "id": int(nomor),
        "tautan": tautan,
        "waktu": waktu,
        "sistem": "service_message" in pesan.kelas,
        "teks": teks,
        "link": baca_link(pesan),
        "jenis": baca_jenis(pesan),
        "dilihat": baca_jumlah(dilihat.teks()) if dilihat else None,
        "reaksi": sum(baca_jumlah(jumlah) or 0 for jumlah in reaksi) if reaksi else None,
        "asal": rapikan_teks(asal.teks()) if asal else "",
    }


def baca_halaman(teks):
    akar = urai_html(teks)
    if not akar.satu("tgme_channel_info", "tgme_channel_history"):
        raise ValueError("Halaman channel tidak dikenali")
    postingan = [baca_pesan(simpul) for simpul in akar.telusuri() if simpul.atribut.get("data-post")]
    sebelum = next((s.atribut["data-before"] for s in akar.telusuri() if s.atribut.get("data-before")), "")
    judul = akar.satu("tgme_channel_info_header_title")
    return sorted(postingan, key=lambda p: p["id"]), int(sebelum) if sebelum.isdigit() else 0, judul.teks() if judul else ""


class TanpaPengalihan(HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class Checkpoint:
    def __init__(self, username, mulai, akhir):
        self.berkas = FOLDER_CHECKPOINT / f"{username}_{mulai}_sd_{akhir}.json"
        self.postingan = {}
        self.kursor = 0
        self.batas_atas = 0
        self.tuntas = False
        self.dicek = ""
        self.terakhir_simpan = 0
        if not self.berkas.exists():
            return
        try:
            data = json.loads(self.berkas.read_text(encoding="utf-8"))
            postingan = data["postingan"]
            for isi in postingan.values():
                datetime.fromisoformat(isi["waktu"])
                isi["tautan"], isi["teks"], isi["link"], isi["jenis"], isi["dilihat"], isi["reaksi"], isi["asal"]
            self.kursor = int(data["kursor"])
            self.batas_atas = int(data["batas_atas"])
            self.tuntas = bool(data["tuntas"])
            self.dicek = str(data["dicek"])
            self.postingan = postingan
        except (ValueError, KeyError, TypeError, AttributeError):
            self.kursor = self.batas_atas = 0
            self.tuntas = False
            cadangan = self.berkas.with_suffix(f".rusak_{int(time.time())}")
            self.berkas.replace(cadangan)
            layar.log(f"Catatan progres lama rusak, jadi mulai dari awal. File lamanya disimpan sebagai {cadangan.name}", "awas")

    def simpan(self, segera=False):
        if not segera and time.monotonic() - self.terakhir_simpan < DETIK_SIMPAN:
            return True
        isi = json.dumps(
            {
                "tuntas": self.tuntas, "kursor": self.kursor, "batas_atas": self.batas_atas,
                "dicek": self.dicek, "postingan": self.postingan,
            },
            ensure_ascii=False,
        )
        sementara = self.berkas.with_suffix(".tmp")
        for percobaan in range(5):
            try:
                FOLDER_CHECKPOINT.mkdir(parents=True, exist_ok=True)
                sementara.write_text(isi, encoding="utf-8")
                os.replace(sementara, self.berkas)
                self.terakhir_simpan = time.monotonic()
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
        self.lengkap = False
        self.dikenal = False
        self.pembuka = build_opener(TanpaPengalihan)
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
            time.sleep(min(0.2, sisa))

    def unduh(self, alamat):
        permintaan = Request(alamat, headers={"User-Agent": AGEN, "Accept-Language": "en"})
        try:
            with self.pembuka.open(permintaan, timeout=DETIK_TUNGGU_HALAMAN) as respons:
                return respons.status, respons.read().decode("utf-8", "replace"), respons.headers
        except HTTPError as galat:
            with galat:
                return galat.code, "", galat.headers

    def ambil(self, alamat, pembaca):
        gagal = 0
        kena_limit = 0
        while True:
            if self.stop:
                raise Berhenti
            try:
                status, teks, kepala = self.unduh(alamat)
                if status == 200:
                    return pembaca(teks)
                if status in (301, 302, 303, 307, 308) and not self.dikenal:
                    return None
                alasan = f"Telegram menjawab dengan kode {status}"
            except ValueError as galat:
                status, alasan = 200, str(galat)
            except (OSError, HTTPException):
                status, alasan = 0, "Telegram tidak bisa dihubungi, koneksi mungkin tersendat"
            if status == 429:
                kena_limit += 1
                if kena_limit > BATAS_KENA_LIMIT:
                    raise GagalRamah("Telegram masih membatasi akses. Coba lagi nanti, progres sudah tersimpan.")
                jeda = str(kepala.get("Retry-After") or "")
                detik = min(900, int(jeda)) if jeda.isdigit() else DETIK_LIMIT * kena_limit
                layar.log(f"Telegram membatasi akses sementara. Menunggu {detik} detik.", "awas")
                self.checkpoint.simpan(segera=True)
                self.tunggu(detik, "Dibatasi Telegram, lanjut otomatis dalam")
                continue
            gagal += 1
            if gagal > BATAS_GAGAL:
                raise GagalRamah(f"{alasan}. Sudah dicoba {BATAS_GAGAL} kali. Jalankan lagi nanti untuk melanjutkan.")
            layar.log(f"{alasan}. Mencoba lagi ({gagal}/{BATAS_GAGAL})", "awas")
            self.tunggu(min(30, 3 * gagal), "Menunggu sebelum mencoba lagi")

    def halaman(self, sebelum=0):
        alamat = f"{SITUS}/s/{self.atur.username}" + (f"?before={sebelum}" if sebelum else "")
        hasil = self.ambil(alamat, baca_halaman)
        if hasil is None:
            raise GagalRamah(self.alasan_tidak_terbuka())
        self.dikenal = True
        return hasil

    def alasan_tidak_terbuka(self):
        nama = f"@{self.atur.username}"
        akar = self.ambil(f"{SITUS}/{self.atur.username}", urai_html)
        info = akar.satu("tgme_page_extra") if akar else None
        info = info.teks().lower() if info else ""
        if "subscriber" in info:
            return f"{nama} mematikan pratinjau web, jadi postingannya hanya bisa dibaca di aplikasi Telegram."
        if "member" in info:
            return f"{nama} adalah grup. Yang bisa diambil hanya channel publik."
        return f"Channel {nama} tidak ditemukan. Cek lagi penulisannya. Akun orang dan bot juga tidak bisa diambil."

    def cari_awal(self, postingan):
        akhir = self.atur.akhir
        if not postingan or tanggal_wib(postingan[0]) <= akhir:
            return 0
        bawah, atas = 1, postingan[0]["id"]
        while atas - bawah > 20:
            layar.status(f"Mencari posisi {tanggal_jelas(akhir)}...")
            self.tunggu(random.uniform(JEDA_MIN, JEDA_MAKS))
            tengah = (bawah + atas) // 2
            isi, _, _ = self.halaman(tengah)
            if not isi or tanggal_wib(isi[-1]) <= akhir:
                bawah = tengah
            elif tanggal_wib(isi[0]) > akhir:
                atas = isi[0]["id"]
            else:
                return tengah
        return atas

    def terima(self, posting):
        kunci = str(posting["id"])
        if posting["sistem"] or not self.atur.mulai <= tanggal_wib(posting) <= self.atur.akhir:
            self.checkpoint.postingan.pop(kunci, None)
            return
        self.checkpoint.postingan[kunci] = {k: v for k, v in posting.items() if k not in ("id", "sistem")}

    def kumpulkan(self):
        cp = self.checkpoint
        postingan, sebelum, judul = self.halaman()
        layar.log(f"Channel ditemukan: {judul or '@' + self.atur.username}", "ok")
        posisi = self.cari_awal(postingan)
        if posisi:
            postingan, sebelum, _ = self.halaman(posisi)
        menyusul = cp.batas_atas > 0
        teratas = 0
        while True:
            for posting in postingan:
                self.terima(posting)
            if postingan:
                teratas = max(teratas, postingan[-1]["id"])
                layar.status(f"{len(cp.postingan)} postingan terkumpul | sampai {tanggal_jelas(tanggal_wib(postingan[0]))}")
            habis = not sebelum or bool(postingan and tanggal_wib(postingan[0]) < self.atur.mulai)
            berikut = sebelum
            if menyusul:
                if habis or (postingan and postingan[0]["id"] <= cp.batas_atas):
                    menyusul = False
                    cp.batas_atas = max(cp.batas_atas, teratas)
                    if habis or cp.tuntas or not cp.kursor:
                        cp.tuntas = True
                    else:
                        berikut = min(berikut, cp.kursor)
            else:
                cp.batas_atas = max(cp.batas_atas, teratas)
                cp.kursor = 0 if habis else berikut
                cp.tuntas = habis
            if cp.tuntas and not menyusul:
                cp.dicek = hari_ini().isoformat()
                return True
            if posisi and berikut >= posisi:
                raise GagalRamah("Telegram mengirim halaman yang berulang. Jalankan lagi nanti untuk melanjutkan.")
            cp.simpan()
            self.tunggu(random.uniform(JEDA_MIN, JEDA_MAKS))
            posisi = berikut
            postingan, sebelum, _ = self.halaman(posisi)

    def proses(self):
        cp = self.checkpoint
        if cp.postingan:
            layar.log(f"Melanjutkan proses sebelumnya: {len(cp.postingan)} postingan sudah tersimpan", "ok")
        if cp.postingan and cp.tuntas and cp.dicek > self.atur.akhir.isoformat():
            layar.log("Rentang ini sudah pernah diambil lengkap, langsung membuat Excel", "ok")
            self.lengkap = True
            return
        self.lengkap = self.kumpulkan()

    def jalankan(self):
        sebelumnya = signal.signal(signal.SIGINT, self.minta_berhenti)
        try:
            self.proses()
        except Berhenti:
            layar.log("Proses dihentikan. Isi channel dan tanggal yang sama kalau mau melanjutkan.", "awas")
        except GagalRamah as galat:
            layar.log(str(galat), "gagal")
        except Exception:
            catat_error()
            layar.log(f"Terjadi masalah tak terduga. Rinciannya ada di {FILE_ERROR}", "gagal")
        try:
            if not self.checkpoint.postingan:
                if self.lengkap:
                    layar.log("Channel ini tidak punya postingan pada rentang tanggal itu, jadi Excel tidak dibuat", "awas")
                return self.lengkap, None
            self.checkpoint.simpan(segera=True)
            postingan = self.checkpoint.postingan
            if self.atur.kata_kunci:
                postingan = {k: v for k, v in postingan.items() if cari_kata(v, self.atur.kata_kunci)}
                layar.log(
                    f"{len(postingan)} dari {len(self.checkpoint.postingan)} postingan berisi: {', '.join(self.atur.kata_kunci)}",
                    "ok" if postingan else "awas",
                )
                if not postingan:
                    if not self.lengkap:
                        layar.log("Pencarian ini belum lengkap.", "awas")
                    return self.lengkap, None
            berkas = ekspor_excel(self.atur, postingan)
            layar.log(f"{len(postingan)} postingan disimpan ke:", "ok")
            layar.tulis(f"          {berkas}")
            if not self.lengkap:
                layar.log("Hasil ini belum lengkap.", "awas")
            return self.lengkap, berkas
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
    layar.bersih(f"Langkah {nomor} dari 7: {judul}")
    for baris in penjelasan:
        layar.tulis(f"  {baris}")
    layar.tulis()


def urutan_posting(posting):
    nomor = posting.get("nomor") or posting["tautan"].rsplit("/", 1)[-1]
    return datetime.fromisoformat(posting["waktu"]), int(nomor)


def ekspor_excel(atur, postingan):
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    buku = Workbook()
    lembar = buku.active
    lembar.title = "Data"
    judul_kolom = ["No", "Judul", "Link Postingan", "Tanggal Publish"]
    lebar = [6, 20, 20, 18]
    tambahan = []
    if atur.akun:
        tambahan += [("Nama Chat", "chat", 28), ("Pengirim", "pengirim", 24)]
    if atur.detail:
        tambahan += [
            ("Jenis", "jenis", 14), ("Jumlah Dilihat", "dilihat", 17), ("Jumlah Reaksi", "reaksi", 17),
            ("Diteruskan Dari", "asal", 26), ("Link di Postingan", "link", 50),
        ]
    if atur.kata_kunci:
        tambahan.append(("Kata Kunci", "kata", 22))
    judul_kolom += [nama for nama, _, _ in tambahan]
    lebar += [ukuran for _, _, ukuran in tambahan]
    lembar.append(judul_kolom)
    for sel in lembar[1]:
        sel.font = Font(bold=True, color="FFFFFF")
        sel.fill = PatternFill("solid", fgColor="1F4E78")
        sel.alignment = Alignment(horizontal="center", vertical="center")
    lembar.row_dimensions[1].height = 26

    tengah = Alignment(horizontal="center", vertical="center")
    urut = sorted(postingan.values(), key=urutan_posting, reverse=atur.terbaru_dulu)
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
        alamat = f"{SITUS}/{posting['tautan']}" if posting["tautan"] else ""
        sel = lembar.cell(baris, 3, alamat or None)
        if alamat:
            if nomor <= BATAS_HYPERLINK:
                sel.hyperlink = alamat
            sel.font = Font(color="0563C1", underline="single")
        sel.alignment = Alignment(vertical="center")
        tanggal = lembar.cell(baris, 4, tanggal_wib(posting))
        tanggal.number_format = r"dd\/mm\/yyyy"
        tanggal.alignment = tengah
        for kolom, (_, kunci, _) in enumerate(tambahan, 5):
            if kunci == "link":
                nilai = "\n".join(posting["link"])
            elif kunci == "kata":
                nilai = ", ".join(cari_kata(posting, atur.kata_kunci))
            else:
                nilai = posting[kunci]
            sel = lembar.cell(baris, kolom)
            if isinstance(nilai, str):
                nilai = ILLEGAL_CHARACTERS_RE.sub("", nilai)[:32767]
                if nilai:
                    sel.value = nilai
                    sel.data_type = "s"
            elif nilai is not None:
                sel.value = nilai
                sel.number_format = "#,##0"
            sel.alignment = Alignment(
                horizontal="left" if kunci == "link" else "center", vertical="center", wrap_text=isinstance(nilai, str),
            )
        lebar[1] = max(lebar[1], min(80, max(map(len, judul.split("\n"))) + 2))
        lebar[2] = max(lebar[2], len(alamat) + 2)
    for indeks in range(len(judul_kolom)):
        lembar.column_dimensions["ABCDEFGHIJKL"[indeks]].width = lebar[indeks]
    for baris, judul in enumerate(daftar_judul, 2):
        jumlah = sum(len(potongan) // max(1, int(lebar[1] * 0.9)) + 1 for potongan in judul.split("\n"))
        if atur.detail:
            jumlah = max(jumlah, sum(len(alamat) // 45 + 1 for alamat in urut[baris - 2]["link"]))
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

    nama = f"laporan_telegram_{atur.username}_{atur.mulai}_sd_{atur.akhir}"
    if atur.kata_kunci:
        nama += "_cari_" + re.sub(r"[^\w]+", "-", "-".join(atur.kata_kunci)).strip("-")[:40]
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


def isi_formulir(sumber=None):
    if not sumber:
        langkah(
            1, "Channel Telegram",
            "Channel publik mana yang postingannya mau diambil?",
            "Contoh: @namachannel atau https://t.me/namachannel",
        )
        sumber = {"username": tanya("Channel", "", baca_username)}
    wajib_kata = sumber.get("nama_chat") == SEMUA_CHAT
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
        3, "Kata kunci",
        "Hanya ambil postingan yang teks atau link-nya berisi kata tertentu.",
        "Wajib diisi untuk pencarian di semua chat." if wajib_kata else "Tekan Enter kalau mau semua postingan.",
        "",
        "Satu kata      beras",
        "Beberapa kata  beras, minyak goreng     (cukup salah satu yang cocok)",
        "Link           kompas.com",
        'Kata persis    "gas"                    (supaya "tugas" tidak ikut)',
    )
    kata_kunci = tanya("Kata kunci", "", baca_kata_wajib if wajib_kata else baca_kata_kunci)
    langkah(
        4, "Urutan di Excel",
        "1 = postingan paling lama di baris atas",
        "2 = postingan paling baru di baris atas",
    )
    terbaru_dulu = tanya("Ketik 1 atau 2", "1", baca_urutan)
    langkah(
        5, "Isi kolom judul",
        "y = baris pertama postingan saja, tanpa link dan hashtag di belakangnya",
        "t = seluruh teks postingan",
    )
    bersihkan = tanya("Ambil judulnya saja? (y/t)", "y", baca_ya_tidak)
    langkah(
        6, "Kolom detail",
        "y = tambah kolom jenis (Teks/Foto/Video), dilihat, reaksi, asal terusan, dan link",
        "t = tidak perlu",
    )
    detail = tanya("Tambah kolom detail? (y/t)", "t", baca_ya_tidak)
    langkah(
        7, "Tempat menyimpan Excel",
        "Tekan Enter untuk menyimpan di folder dalam [ ].",
        "Kalau mau di tempat lain, tempel alamat foldernya. Contoh: D:\\Laporan",
    )
    folder = tanya("Folder", str(FOLDER_APP), baca_folder)
    return Pengaturan(
        **sumber, mulai=mulai, akhir=akhir, terbaru_dulu=terbaru_dulu,
        bersihkan=bersihkan, detail=detail, kata_kunci=kata_kunci, folder=folder,
    )


def tampilkan_ringkasan(atur):
    kolom = "No, Judul, Link Postingan, Tanggal Publish"
    if atur.akun:
        kolom += ", Nama Chat, Pengirim"
    if atur.detail:
        kolom += ", Jenis, Jumlah Dilihat, Jumlah Reaksi, Diteruskan Dari, Link di Postingan"
    if atur.kata_kunci:
        kolom += ", Kata Kunci"
    layar.bersih("Periksa dulu")
    layar.tulis(f"  {'Chat   ' if atur.akun else 'Channel'}        {atur.nama_chat or '@' + atur.username}")
    layar.tulis(f"  Tanggal        {tanggal_jelas(atur.mulai)} sampai {tanggal_jelas(atur.akhir)}")
    layar.tulis(f"  Kata kunci     {', '.join(atur.kata_kunci) or 'Tidak ada, ambil semua postingan'}")
    if atur.nama_chat == SEMUA_CHAT:
        layar.tulis(f"  Cara mencari   {'Teliti' if atur.teliti else 'Cepat'}")
    layar.tulis(f"  Baris teratas  {'Postingan paling baru' if atur.terbaru_dulu else 'Postingan paling lama'}")
    layar.tulis(f"  Isi judul      {'Judulnya saja' if atur.bersihkan else 'Seluruh teks'}")
    layar.tulis(f"  Kolom Excel    {kolom}")
    layar.tulis(f"  Disimpan di    {atur.folder}")
    layar.tulis()


class AkunTelegram:
    def __init__(self):
        self.klien = None
        self.nama = ""
        self.loop = None
        self.stop = False

    @property
    def masuk(self):
        return bool(self.klien and self.nama)

    def jalankan(self, tugas, batas=None):
        if not self.loop:
            self.loop = asyncio.new_event_loop()
            threading.Thread(target=self.loop.run_forever, daemon=True).start()
        masa = asyncio.run_coroutine_threadsafe(tugas, self.loop)
        mulai = time.monotonic()
        try:
            while not masa.done():
                if self.stop:
                    raise Berhenti
                if batas and time.monotonic() - mulai > batas:
                    raise TimeoutError("Telegram terlalu lama menjawab")
                time.sleep(0.02)
        except BaseException:
            masa.cancel()
            raise
        return masa.result()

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
            time.sleep(min(0.2, sisa))

    def minta(self, buat_tugas):
        from telethon import errors

        gagal = 0
        while True:
            try:
                return self.jalankan(buat_tugas(), DETIK_TUNGGU_HALAMAN * 2)
            except errors.FloodWaitError as galat:
                if galat.seconds > 3600:
                    raise GagalRamah(
                        f"Telegram membatasi akun ini selama {galat.seconds // 60 + 1} menit. Coba lagi setelah itu."
                    )
                layar.log(f"Telegram meminta jeda {galat.seconds} detik. Lanjut otomatis setelahnya.", "awas")
                self.tunggu(galat.seconds + 1, "Menunggu jeda dari Telegram")
            except errors.SessionPasswordNeededError:
                raise
            except errors.UnauthorizedError:
                self.lepas()
                raise GagalRamah("Login sudah tidak berlaku, mungkin dikeluarkan dari perangkat lain. Login lagi lewat menu 2.")
            except (OSError, TimeoutError, asyncio.TimeoutError, errors.ServerError, errors.TimedOutError) as galat:
                gagal += 1
                if gagal > BATAS_GAGAL:
                    raise GagalRamah(f"Telegram tidak bisa dihubungi. Sudah dicoba {BATAS_GAGAL} kali. ({type(galat).__name__})")
                layar.log(f"Koneksi ke Telegram tersendat. Mencoba lagi ({gagal}/{BATAS_GAGAL})", "awas")
                self.tunggu(min(30, 3 * gagal), "Menunggu sebelum mencoba lagi")
                self.sambungkan()

    def sambungkan(self):
        try:
            if self.klien and not self.klien.is_connected():
                self.jalankan(self.klien.connect(), DETIK_TUNGGU_HALAMAN)
        except (OSError, TimeoutError, asyncio.TimeoutError):
            pass

    def buat_klien(self, api_id, api_hash):
        from telethon import TelegramClient
        from telethon.sessions import StringSession

        async def buat():
            return TelegramClient(
                StringSession(), api_id, api_hash, device_model=NAMA_APP, app_version="1.0", lang_code="id",
                receive_updates=False, flood_sleep_threshold=0, request_retries=2, connection_retries=3, timeout=15,
            )

        logging.getLogger("telethon").setLevel(logging.CRITICAL)
        return self.jalankan(buat())

    def login(self):
        from telethon import errors, utils

        api_id, api_hash = ambil_api()
        self.klien = self.buat_klien(api_id, api_hash)
        berhasil = False
        try:
            self.sambungkan()
            if not self.klien.is_connected():
                raise GagalRamah("Telegram tidak bisa dihubungi. Cek koneksi internet, lalu coba lagi.")
            nomor = tanya("Nomor HP dengan kode negara, contoh +6281234567890", "", baca_nomor)
            try:
                kiriman = self.minta(lambda: self.klien.send_code_request(nomor))
            except errors.ApiIdInvalidError:
                FILE_API.unlink(missing_ok=True)
                raise GagalRamah("api_id atau api_hash salah. Salin lagi dari https://my.telegram.org.")
            except (errors.PhoneNumberInvalidError, errors.PhoneNumberUnoccupiedError):
                raise GagalRamah("Nomor HP itu tidak dikenali Telegram. Cek lagi nomornya.")
            except errors.PhoneNumberBannedError:
                raise GagalRamah("Nomor HP itu diblokir oleh Telegram.")
            layar.tulis()
            layar.tulis("  Kode sudah dikirim. Cek chat resmi bernama Telegram di aplikasi Telegram Anda, atau SMS.")
            saya = None
            for _ in range(3):
                kode = tanya("Kode", "", baca_kode)
                try:
                    saya = self.minta(lambda: self.klien.sign_in(nomor, kode, phone_code_hash=kiriman.phone_code_hash))
                    break
                except errors.SessionPasswordNeededError:
                    saya = self.masukkan_password()
                    break
                except errors.PhoneCodeInvalidError:
                    layar.tulis("  " + layar.cat("Kode salah, coba lagi", "93"))
                except errors.PhoneCodeExpiredError:
                    raise GagalRamah("Kode sudah kedaluwarsa. Ulangi login untuk mendapat kode baru.")
            if not saya:
                raise GagalRamah("Login dibatalkan karena salah tiga kali. Coba lagi nanti.")
            self.nama = utils.get_display_name(saya) or nomor
            berhasil = True
            layar.log(f"Login berhasil sebagai {self.nama}", "ok")
        except errors.RPCError as galat:
            raise GagalRamah(f"Telegram menolak login ini ({type(galat).__name__}). Coba lagi nanti.")
        finally:
            if not berhasil:
                self.keluar()

    def masukkan_password(self):
        from telethon import errors

        layar.tulis("  Akun ini memakai verifikasi dua langkah. Password tidak terlihat saat diketik.")
        for _ in range(3):
            password = getpass.getpass("  Password: ")
            if not password:
                continue
            try:
                return self.minta(lambda: self.klien.sign_in(password=password))
            except errors.PasswordHashInvalidError:
                layar.tulis("  " + layar.cat("Password salah, coba lagi", "93"))
        return None

    def lepas(self):
        klien, self.klien, self.nama = self.klien, None, ""
        return klien

    def keluar(self, batas=8):
        masuk = bool(self.nama)
        klien = self.lepas()
        if not klien:
            return True
        self.stop = False

        async def akhiri():
            try:
                if not klien.is_connected():
                    await klien.connect()
                return await klien.log_out() if await klien.is_user_authorized() else True
            finally:
                await klien.disconnect()

        try:
            return bool(self.jalankan(akhiri(), batas))
        except (Exception, KeyboardInterrupt):
            return not masuk

    def daftar_chat(self):
        layar.status("Membaca daftar chat...")

        async def baca():
            return [dialog async for dialog in self.klien.iter_dialogs(ignore_migrated=False)]

        hasil = self.minta(baca)
        layar.bersihkan_status()
        return hasil


akun = AkunTelegram()


def baca_api_id(masukan):
    if not re.fullmatch(r"\d{3,12}", masukan.strip()):
        raise ValueError("api_id hanya berisi angka")
    return int(masukan)


def baca_api_hash(masukan):
    if not re.fullmatch(r"[0-9a-fA-F]{32}", masukan.strip()):
        raise ValueError("api_hash berisi 32 huruf dan angka")
    return masukan.strip().lower()


def baca_nomor(masukan):
    nomor = re.sub(r"[\s().-]", "", masukan)
    if nomor.startswith("08"):
        nomor = "+62" + nomor[1:]
    if not re.fullmatch(r"\+?\d{8,15}", nomor):
        raise ValueError("Nomor HP belum benar. Contoh: +6281234567890")
    return "+" + nomor.lstrip("+")


def baca_kode(masukan):
    kode = re.sub(r"[\s-]", "", masukan)
    if not re.fullmatch(r"\d{4,8}", kode):
        raise ValueError("Kode hanya berisi angka")
    return kode


def ambil_api():
    try:
        data = json.loads(FILE_API.read_text(encoding="utf-8"))
        return baca_api_id(str(data["api_id"])), baca_api_hash(str(data["api_hash"]))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    layar.tulis("  Butuh api_id dan api_hash milik Anda sendiri, gratis:")
    layar.tulis("  1. Buka https://my.telegram.org dan login dengan nomor Telegram Anda.")
    layar.tulis("  2. Pilih API development tools, lalu isi App title dan Short name bebas.")
    layar.tulis("  3. Salin App api_id dan App api_hash ke sini.")
    layar.tulis()
    api_id = tanya("api_id", "", baca_api_id)
    api_hash = tanya("api_hash", "", baca_api_hash)
    if tanya("Simpan keduanya di komputer ini supaya tidak perlu diketik lagi? (y/t)", "y", baca_ya_tidak):
        try:
            FILE_API.write_text(json.dumps({"api_id": api_id, "api_hash": api_hash}), encoding="utf-8")
        except OSError:
            layar.log("api_id dan api_hash tidak bisa disimpan, jadi lain kali perlu diketik lagi", "awas")
    layar.tulis()
    return api_id, api_hash


def jenis_chat(dialog):
    if dialog.is_group:
        return "Grup"
    if dialog.is_channel:
        return "Channel"
    return "Bot" if getattr(dialog.entity, "bot", False) else "Chat pribadi"


def baca_link_akun(pesan):
    from telethon.tl import types

    hasil = []
    for entitas, teks in pesan.get_entities_text():
        if isinstance(entitas, types.MessageEntityTextUrl):
            hasil.append(entitas.url)
        elif isinstance(entitas, types.MessageEntityUrl):
            hasil.append(teks if re.match(r"[a-z][a-z0-9+.-]*://", teks, re.I) else f"https://{teks}")
    pratinjau = getattr(pesan.media, "webpage", None)
    hasil.append(getattr(pratinjau, "url", None))
    for baris in getattr(pesan.reply_markup, "rows", None) or []:
        hasil.extend(getattr(tombol, "url", None) for tombol in baris.buttons)
    return list(dict.fromkeys(alamat for alamat in hasil if alamat))


def jenis_pesan(pesan):
    if pesan.grouped_id:
        return "Album"
    for jenis, ada in (
        ("Polling", pesan.poll), ("Stiker", pesan.sticker), ("Pesan suara", pesan.voice),
        ("Video", pesan.video or pesan.video_note or pesan.gif), ("Lokasi", pesan.geo or pesan.venue),
        ("Kontak", pesan.contact), ("Foto", pesan.photo and not pesan.web_preview),
        ("Dokumen", pesan.document and not pesan.web_preview),
    ):
        if ada:
            return jenis
    return "Teks" if pesan.message or not pesan.media else "Lainnya"


def tautan_pesan(entitas, nomor):
    from telethon.tl import types

    if not isinstance(entitas, types.Channel):
        return ""
    nama = entitas.username or next((u.username for u in entitas.usernames or [] if u.active), "")
    return f"{nama}/{nomor}" if nama else f"c/{entitas.id}/{nomor}"


def asal_terusan(pesan):
    from telethon import utils

    kepala = pesan.fwd_from
    if not kepala:
        return ""
    terusan = pesan.forward
    entitas = getattr(terusan, "chat", None) or getattr(terusan, "sender", None)
    return (utils.get_display_name(entitas) if entitas else "") or kepala.from_name or kepala.post_author or "Tidak diketahui"


def ubah_pesan(pesan, dialog):
    from telethon import utils

    teks = pesan.message or ""
    if not teks:
        soal = getattr(getattr(pesan.media, "poll", None), "question", "")
        teks = getattr(soal, "text", soal) or (pesan.file.name if pesan.file else "") or ""
    pengirim = pesan.sender
    nama_pengirim = "" if pesan.post or pengirim is None else utils.get_display_name(pengirim)
    reaksi = pesan.reactions.results if pesan.reactions else None
    return {
        "nomor": pesan.id,
        "tautan": tautan_pesan(dialog.entity, pesan.id),
        "waktu": pesan.date.isoformat(),
        "teks": teks,
        "link": baca_link_akun(pesan),
        "jenis": jenis_pesan(pesan),
        "dilihat": pesan.views,
        "reaksi": sum(r.count for r in reaksi) if reaksi else None,
        "asal": asal_terusan(pesan),
        "chat": dialog.name or "(tanpa nama)",
        "pengirim": nama_pengirim or pesan.post_author or "",
    }


def gabung_album(lama, baru):
    utama, lain = (baru, lama) if baru["nomor"] < lama["nomor"] else (lama, baru)
    utama = dict(utama)
    utama["teks"] = "\n".join(dict.fromkeys(teks for teks in (utama["teks"], lain["teks"]) if teks))
    utama["link"] = list(dict.fromkeys(utama["link"] + lain["link"]))
    for kunci in ("dilihat", "reaksi"):
        nilai = [isi[kunci] for isi in (utama, lain) if isi[kunci] is not None]
        utama[kunci] = max(nilai) if nilai else None
    return utama


class ScraperAkun:
    def __init__(self, atur, dialog):
        self.atur = atur
        self.dialog = dialog
        self.postingan = {}
        self.dibaca = 0
        self.lengkap = False

    def minta_berhenti(self, *_):
        if not akun.stop:
            akun.stop = True
            layar.log("Sedang berhenti dan menyimpan data, mohon tunggu.", "awas")

    def baca_chat(self, dialog, cari=None, awalan=""):
        from telethon.tl import types

        batas = datetime.combine(self.atur.akhir + timedelta(days=1), datetime.min.time(), WIB)
        nomor = 0
        terkumpul = {}
        try:
            while True:
                posisi = {"offset_id": nomor} if nomor else {"offset_date": batas}
                halaman = akun.minta(
                    lambda: akun.klien.get_messages(dialog.input_entity, limit=UKURAN_HALAMAN_AKUN, search=cari, **posisi)
                )
                if not halaman or (nomor and halaman[-1].id >= nomor):
                    return
                nomor = halaman[-1].id
                self.dibaca += len(halaman)
                for pesan in halaman:
                    if isinstance(pesan, types.MessageService):
                        continue
                    if not self.atur.mulai <= pesan.date.astimezone(WIB).date() <= self.atur.akhir:
                        continue
                    posting = ubah_pesan(pesan, dialog)
                    kunci = (dialog.id, "album", pesan.grouped_id) if pesan.grouped_id else (dialog.id, pesan.id)
                    terkumpul[kunci] = gabung_album(terkumpul[kunci], posting) if kunci in terkumpul else posting
                tanggal = halaman[-1].date.astimezone(WIB).date()
                layar.status(f"{awalan}{self.dibaca} pesan dibaca | sampai {tanggal_jelas(tanggal)}")
                if tanggal < self.atur.mulai:
                    return
                akun.tunggu(JEDA_AKUN)
        finally:
            for kunci, posting in terkumpul.items():
                if not self.atur.kata_kunci or cari_kata(posting, self.atur.kata_kunci):
                    self.postingan[kunci] = posting

    def proses(self):
        from telethon import errors

        if self.dialog:
            try:
                self.baca_chat(self.dialog)
            except errors.RPCError as galat:
                raise GagalRamah(f"Chat ini tidak bisa dibaca ({type(galat).__name__}). Mungkin Anda sudah tidak ikut di dalamnya.")
            self.lengkap = True
            return
        semua = [
            d for d in akun.daftar_chat()
            if (d.is_group or d.is_channel) and d.date and d.date.astimezone(WIB).date() >= self.atur.mulai
        ]
        layar.log(f"Mencari di {len(semua)} channel dan grup yang aktif pada rentang itu", "ok")
        dilewati = []
        for urutan, dialog in enumerate(semua, 1):
            awalan = f"[{urutan}/{len(semua)}] {dialog.name[:30]}: "
            sebelum = len(self.postingan)
            layar.status(f"{awalan}mencari...")
            try:
                if self.atur.teliti:
                    self.baca_chat(dialog, awalan=awalan)
                else:
                    for kata in self.atur.kata_kunci:
                        self.baca_chat(dialog, kata.replace('"', ""), awalan)
                        akun.tunggu(JEDA_AKUN)
            except errors.RPCError as galat:
                dilewati.append(dialog.name)
                layar.log(f"{dialog.name} dilewati karena tidak bisa dibaca ({type(galat).__name__})", "awas")
            if len(self.postingan) > sebelum:
                layar.log(f"{dialog.name}: {len(self.postingan) - sebelum} pesan cocok", "ok")
            akun.tunggu(JEDA_AKUN)
        self.lengkap = not dilewati

    def jalankan(self):
        akun.stop = False
        sebelumnya = signal.signal(signal.SIGINT, self.minta_berhenti)
        try:
            self.proses()
        except Berhenti:
            layar.log("Proses dihentikan.", "awas")
        except GagalRamah as galat:
            layar.log(str(galat), "gagal")
        except Exception:
            catat_error()
            layar.log(f"Terjadi masalah tak terduga. Rinciannya ada di {FILE_ERROR}", "gagal")
        akun.stop = False
        try:
            if not self.postingan:
                layar.log("Tidak ada pesan yang cocok" + ("" if self.lengkap else ", tetapi pencarian belum lengkap"), "awas")
                return self.lengkap, None
            berkas = ekspor_excel(self.atur, self.postingan)
            layar.log(f"{len(self.postingan)} pesan disimpan ke:", "ok")
            layar.tulis(f"          {berkas}")
            if not self.lengkap:
                layar.log("Hasil ini belum lengkap.", "awas")
            return self.lengkap, berkas
        except Exception:
            catat_error()
            layar.log(f"Excel gagal dibuat. Rinciannya ada di {FILE_ERROR}", "gagal")
            return False, None
        finally:
            signal.signal(signal.SIGINT, sebelumnya)


def pilih_chat():
    semua = akun.daftar_chat()
    cocok = semua
    while True:
        layar.bersih("Langkah 1 dari 7: Pilih chat")
        tampil = cocok[:JUMLAH_CHAT_DITAMPILKAN]
        for nomor, dialog in enumerate(tampil, 1):
            layar.tulis(f"  {nomor:>3}  {dialog.name or '(tanpa nama)'}  ({jenis_chat(dialog)})")
        if not tampil:
            layar.tulis("  " + layar.cat("Tidak ada chat dengan nama itu.", "93"))
        if len(cocok) > len(tampil):
            layar.tulis(f"       dan {len(cocok) - len(tampil)} chat lain")
        layar.tulis()
        layar.tulis("  Ketik nomornya untuk memilih, atau ketik sebagian nama untuk mencari.")
        layar.tulis("  Tekan Enter untuk menampilkan semuanya, atau 0 untuk kembali.")
        layar.tulis()
        jawaban = input("  Chat: ").strip()
        if jawaban == "0":
            return None
        if jawaban.isdigit() and 1 <= int(jawaban) <= len(tampil):
            return tampil[int(jawaban) - 1]
        cari = jawaban.lower().lstrip("@")
        cocok = [
            d for d in semua
            if cari in (d.name or "").lower() or cari in (getattr(d.entity, "username", None) or "").lower()
        ]


def nama_berkas_aman(nama):
    return re.sub(r"[^\w]+", "-", nama).strip("-_")[:40] or "chat"


def pastikan_login():
    if akun.masuk:
        return
    layar.bersih("Login Telegram")
    siapkan_paket("telethon")
    akun.stop = False
    akun.login()


def menu_akun():
    pastikan_login()
    layar.bersih(f"Ambil dari akun {akun.nama}")
    layar.tulis("  1  Pilih satu channel, grup, atau chat")
    layar.tulis("  2  Cari kata kunci di semua channel dan grup")
    layar.tulis("  3  Keluar dari akun ini")
    layar.tulis("  0  Kembali")
    layar.tulis()
    pilihan = tanya("Ketik angka pilihan", "0", baca_pilihan_akun)
    if pilihan == "0":
        return
    if pilihan == "3":
        layar.log(*(("Akun sudah dikeluarkan", "ok") if akun.keluar() else (PESAN_GAGAL_KELUAR, "awas")))
        tunggu_enter()
        return
    dialog = None
    teliti = True
    if pilihan == "1":
        dialog = pilih_chat()
        if not dialog:
            return
        nama = dialog.name or "(tanpa nama)"
    else:
        nama = SEMUA_CHAT
        langkah(
            1, "Cara mencari",
            "1 = cepat, memakai pencarian Telegram. Potongan kata dan link di balik",
            "    tulisan bisa terlewat.",
            "2 = teliti, membaca semua pesan pada rentang tanggal. Bisa lama kalau",
            "    chat-nya banyak.",
            "",
            "Chat pribadi tidak ikut dicari.",
        )
        teliti = tanya("Ketik 1 atau 2", "1", baca_urutan)
    atur = isi_formulir({"username": nama_berkas_aman(nama), "akun": True, "nama_chat": nama, "teliti": teliti})
    konfirmasi_dan_ambil(atur, lambda: ScraperAkun(atur, dialog).jalankan())


def baca_pilihan_akun(jawaban):
    if jawaban not in ("0", "1", "2", "3"):
        raise ValueError("Ketik 1, 2, 3, atau 0")
    return jawaban


def saat_jendela_ditutup(kejadian):
    if kejadian in (2, 5, 6):
        akun.keluar(4)
        return True
    return False


def pasang_penutup():
    if os.name != "nt":
        return None
    penangan = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)(saat_jendela_ditutup)
    ctypes.windll.kernel32.SetConsoleCtrlHandler(penangan, True)
    return penangan


def mulai_scraping(atur):
    siapkan_paket()
    layar.log("Mau berhenti? Tekan Ctrl+C. Data yang sudah terkumpul tetap disimpan.")
    return Scraper(atur).jalankan()


def tunggu_enter():
    layar.tulis()
    input("  Tekan Enter untuk kembali ke menu: ")


def menu_scraping():
    atur = isi_formulir()
    konfirmasi_dan_ambil(atur, lambda: mulai_scraping(atur))


def konfirmasi_dan_ambil(atur, ambil):
    tampilkan_ringkasan(atur)
    if not tanya("Sudah benar? y = mulai, t = kembali ke menu", "y", baca_ya_tidak):
        return
    layar.bersih(f"Mengambil {atur.nama_chat or '@' + atur.username}, {tanggal_jelas(atur.mulai)} sampai {tanggal_jelas(atur.akhir)}")
    if atur.akun:
        layar.log("Mau berhenti? Tekan Ctrl+C. Data yang sudah terkumpul tetap disimpan.")
    _, berkas = ambil()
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
        layar.tulis("  1  Ambil dari channel publik (tanpa login)")
        layar.tulis(f"  2  Ambil dari akun saya ({'login sebagai ' + akun.nama if akun.masuk else 'perlu login'})")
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
        aksi = {"1": menu_scraping, "2": menu_akun, "3": menu_panduan}.get(pilihan)
        if not aksi:
            pesan = "Ketik 1, 2, 3, atau 0"
            continue
        try:
            try:
                aksi()
            except GagalRamah as galat:
                layar.log(str(galat), "gagal")
                tunggu_enter()
            except (KeyboardInterrupt, EOFError, Berhenti):
                raise
            except Exception:
                catat_error()
                layar.log(f"Terjadi masalah. Rinciannya ada di {FILE_ERROR}", "gagal")
                tunggu_enter()
        except (KeyboardInterrupt, Berhenti):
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
        prog=NAMA_APP, description="Ambil postingan channel Telegram ke Excel. Tanpa argumen, menu interaktif dibuka.",
    )
    pengurai.add_argument("channel", nargs="?", type=argumen_dari(baca_username), help="link atau username channel")
    pengurai.add_argument("--mulai", type=argumen_dari(baca_tanggal), default=TANGGAL_MULAI_AWAL, help="YYYY-MM-DD")
    pengurai.add_argument("--akhir", type=argumen_dari(baca_tanggal), default=TANGGAL_AKHIR_AWAL, help="YYYY-MM-DD")
    pengurai.add_argument("--cari", type=argumen_dari(baca_kata_kunci), default=(), help="kata kunci, pisahkan dengan koma")
    pengurai.add_argument("--terbaru-dulu", action="store_true", help="urutkan dari yang terbaru")
    pengurai.add_argument("--judul-utuh", action="store_true", help="tulis seluruh teks")
    pengurai.add_argument("--detail", action="store_true", help="tambahkan kolom jenis, dilihat, reaksi, asal terusan, dan link")
    pengurai.add_argument("--folder", type=argumen_dari(baca_folder), default=str(FOLDER_APP), help="folder hasil Excel")
    opsi = pengurai.parse_args()
    if not opsi.channel:
        menu()
        return 0
    try:
        periksa_rentang(opsi.mulai, opsi.akhir)
    except ValueError as galat:
        pengurai.error(str(galat))
    atur = Pengaturan(
        username=opsi.channel, mulai=opsi.mulai, akhir=opsi.akhir, terbaru_dulu=opsi.terbaru_dulu,
        bersihkan=not opsi.judul_utuh, detail=opsi.detail, kata_kunci=opsi.cari, folder=opsi.folder,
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
    if akun.klien:
        layar.tulis("  Mengeluarkan akun Telegram...")
        if not akun.keluar():
            layar.log(PESAN_GAGAL_KELUAR, "awas")
            try:
                input("  Tekan Enter untuk menutup: ")
            except (EOFError, KeyboardInterrupt):
                pass
    sys.exit(kode_keluar)
