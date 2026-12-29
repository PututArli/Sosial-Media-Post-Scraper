import argparse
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
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

NAMA_APP = "telegram_post_scraper"
FOLDER_APP = Path(__file__).resolve().parent
FOLDER_CHECKPOINT = FOLDER_APP / "checkpoint"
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
TAG_KOSONG = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr",
}
NAMA_TERLARANG = {"joinchat", "addstickers", "addemoji", "share", "proxy", "socks", "login", "iv", "addlist"}
NAMA_BULAN = [
    "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]
PANDUAN = """
  1. Pilih menu 1, lalu isi channel dan tanggal.
     Channel boleh ditulis @namachannel atau https://t.me/namachannel.
  2. Tunggu sampai selesai. Tidak perlu login dan tidak ada browser yang terbuka.
  3. File Excel tersimpan di folder yang Anda pilih.

  Berhenti      Tekan Ctrl+C. Data yang sudah terkumpul masuk ke Excel.
  Lanjutkan     Isi channel dan tanggal yang sama.
  Kata kunci    Menyaring teks dan link. Ganti kata kunci tidak perlu mengambil
                ulang, asal channel dan tanggalnya sama.
  Judul saja    Mengambil baris pertama, tanpa link dan hashtag di belakangnya.

  Yang tidak bisa diambil: grup, channel privat, dan channel yang mematikan
  pratinjau web. Aplikasi akan memberi tahu kalau channel-nya termasuk itu.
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


def siapkan_paket():
    kurang = []
    for paket in ("openpyxl",):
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


def ekspor_excel(atur, postingan):
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    buku = Workbook()
    lembar = buku.active
    lembar.title = "Data"
    judul_kolom = ["No", "Judul", "Link Postingan", "Tanggal Publish"]
    if atur.detail:
        judul_kolom += ["Jenis", "Jumlah Dilihat", "Jumlah Reaksi", "Diteruskan Dari", "Link di Postingan"]
    if atur.kata_kunci:
        judul_kolom.append("Kata Kunci")
    lembar.append(judul_kolom)
    for sel in lembar[1]:
        sel.font = Font(bold=True, color="FFFFFF")
        sel.fill = PatternFill("solid", fgColor="1F4E78")
        sel.alignment = Alignment(horizontal="center", vertical="center")
    lembar.row_dimensions[1].height = 26

    tengah = Alignment(horizontal="center", vertical="center")
    lebar = [6, 20, 20, 18] + ([14, 17, 17, 26, 50] if atur.detail else []) + [22]
    urut = sorted(postingan.values(), key=lambda p: (p["waktu"], int(p["tautan"].rsplit("/", 1)[-1])), reverse=atur.terbaru_dulu)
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
        alamat = f"{SITUS}/{posting['tautan']}"
        sel = lembar.cell(baris, 3, alamat)
        if nomor <= BATAS_HYPERLINK:
            sel.hyperlink = alamat
        sel.font = Font(color="0563C1", underline="single")
        sel.alignment = Alignment(vertical="center")
        tanggal = lembar.cell(baris, 4, tanggal_wib(posting))
        tanggal.number_format = r"dd\/mm\/yyyy"
        tanggal.alignment = tengah
        if atur.detail:
            for kolom, kunci in enumerate(("jenis", "dilihat", "reaksi", "asal", "link"), 5):
                nilai = "\n".join(posting["link"])[:32767] if kunci == "link" else posting[kunci]
                sel = lembar.cell(baris, kolom)
                if isinstance(nilai, str):
                    sel.value = ILLEGAL_CHARACTERS_RE.sub("", nilai) or None
                    if nilai:
                        sel.data_type = "s"
                else:
                    sel.value = nilai
                sel.alignment = Alignment(
                    horizontal="left" if kunci == "link" else "center", vertical="center", wrap_text=kunci in ("asal", "link"),
                )
                if isinstance(nilai, int):
                    sel.number_format = "#,##0"
        if atur.kata_kunci:
            sel = lembar.cell(baris, len(judul_kolom))
            sel.value = ", ".join(cari_kata(posting, atur.kata_kunci))
            sel.data_type = "s"
            sel.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        lebar[1] = max(lebar[1], min(80, max(map(len, judul.split("\n"))) + 2))
        lebar[2] = max(lebar[2], len(alamat) + 2)
    for indeks in range(len(judul_kolom)):
        lembar.column_dimensions["ABCDEFGHIJ"[indeks]].width = lebar[indeks]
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


def isi_formulir():
    langkah(
        1, "Channel Telegram",
        "Channel publik mana yang postingannya mau diambil?",
        "Contoh: @namachannel atau https://t.me/namachannel",
    )
    username = tanya("Channel", "", baca_username)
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
        "Tekan Enter kalau mau semua postingan.",
        "",
        "Satu kata      beras",
        "Beberapa kata  beras, minyak goreng     (cukup salah satu yang cocok)",
        "Link           kompas.com",
        'Kata persis    "gas"                    (supaya "tugas" tidak ikut)',
    )
    kata_kunci = tanya("Kata kunci", "", baca_kata_kunci)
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
        username=username, mulai=mulai, akhir=akhir, terbaru_dulu=terbaru_dulu,
        bersihkan=bersihkan, detail=detail, kata_kunci=kata_kunci, folder=folder,
    )


def tampilkan_ringkasan(atur):
    kolom = "No, Judul, Link Postingan, Tanggal Publish"
    if atur.detail:
        kolom += ", Jenis, Jumlah Dilihat, Jumlah Reaksi, Diteruskan Dari, Link di Postingan"
    if atur.kata_kunci:
        kolom += ", Kata Kunci"
    layar.bersih("Periksa dulu")
    layar.tulis(f"  Channel        @{atur.username}")
    layar.tulis(f"  Tanggal        {tanggal_jelas(atur.mulai)} sampai {tanggal_jelas(atur.akhir)}")
    layar.tulis(f"  Kata kunci     {', '.join(atur.kata_kunci) or 'Tidak ada, ambil semua postingan'}")
    layar.tulis(f"  Baris teratas  {'Postingan paling baru' if atur.terbaru_dulu else 'Postingan paling lama'}")
    layar.tulis(f"  Isi judul      {'Judulnya saja' if atur.bersihkan else 'Seluruh teks'}")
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


def menu():
    pesan = ""
    while True:
        layar.bersih(NAMA_APP)
        layar.tulis("  1  Ambil postingan")
        layar.tulis("  2  Panduan singkat")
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
        aksi = {"1": menu_scraping, "2": menu_panduan}.get(pilihan)
        if not aksi:
            pesan = "Ketik 1, 2, atau 0"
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
    sys.exit(kode_keluar)
