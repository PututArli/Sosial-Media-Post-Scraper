# Sosial Media Post Scraper

Tiga aplikasi terminal untuk Windows yang mengambil postingan dari satu akun atau channel berdasarkan rentang tanggal, lalu menyimpannya ke Excel.

| Folder | Mengambil dari | Login |
|---|---|---|
| `Twitter Scraper` | X (Twitter) | Perlu |
| `Instagram Scraper` | Instagram: foto, carousel, dan reels | Perlu untuk mengambil semua postingan |
| `Telegram Scraper` | Telegram: channel publik, atau semua chat di akun Anda | Hanya untuk grup, chat, dan channel privat |

## Cara pakai

1. Klik **Code > Download ZIP**, lalu ekstrak.
2. Buka salah satu folder dan klik dua kali `run.bat`.
3. Untuk X dan Instagram, pilih menu 2 dan masukkan cookie login. Langkahnya ada di `PANDUAN.txt`. Untuk channel publik Telegram, lewati langkah ini.
4. Pilih menu 1, isi akun atau channel dan tanggalnya, lalu tunggu sampai selesai.

Pemakaian pertama butuh internet. `run.bat` memasang Python dan komponen lain kalau belum ada. X dan Instagram memakai Edge atau Chrome di komputer Anda. Telegram tidak memakai browser.

## Hasil Excel

Kolomnya: No, Judul, Link Postingan, dan Tanggal Publish (WIB).

Kolom tambahan yang bisa dipilih:

- X: link berita
- Instagram: jenis postingan, jumlah suka, dan jumlah komentar
- Telegram: jenis postingan, jumlah dilihat, jumlah reaksi, asal terusan, dan link di postingan. Dengan login, ada juga nama chat dan pengirim

## Kata kunci di Telegram

Telegram Scraper bisa menyaring postingan berdasarkan teks dan link.

| Yang diketik | Yang diambil |
|---|---|
| `beras` | Postingan yang berisi "beras" |
| `beras, minyak goreng` | Postingan yang berisi salah satunya |
| `kompas.com` | Postingan yang memuat link ke kompas.com |
| `"gas"` | Kata "gas" persis, jadi "tugas" tidak ikut |

## Login Telegram

Login membuka channel privat, grup, dan chat yang ada di akun Anda. Kata kunci juga bisa dicari di semua channel dan grup sekaligus.

1. Buka https://my.telegram.org, pilih **API development tools**, lalu buat aplikasi untuk mendapat `api_id` dan `api_hash`.
2. Pilih menu 2 di Telegram Scraper, lalu masukkan keduanya, nomor HP, dan kode dari Telegram.

Login Telegram tidak disimpan di komputer. Akun dikeluarkan saat aplikasi ditutup.

## Folder yang dibuat aplikasi

| Folder | Isi | Dihapus saat aplikasi ditutup |
|---|---|---|
| `.venv` | Python dan komponen aplikasi | Tidak |
| `checkpoint` | Progres, supaya proses yang terhenti bisa dilanjutkan | Tidak |
| `sesi_browser` (X dan Instagram) | Login dan cache browser | Ya |

## Perlu diketahui

- Jangan bagikan nilai cookie (`auth_token`, `ct0`, `sessionid`). Orang yang memilikinya bisa masuk ke akun Anda.
- X dan Instagram melarang scraping tanpa izin dan bisa membatasi akun yang dipakai login. Sebaiknya jangan pakai akun utama.
- Tanpa login, Instagram hanya menampilkan sekitar 12 postingan terbaru.
- Jangan berikan kode login Telegram, `api_hash`, atau file `api_telegram.json` ke siapa pun.
- Tanpa login, Telegram Scraper tidak bisa mengambil grup, channel privat, dan channel yang mematikan pratinjau web.
- Isi grup dan channel privat bukan informasi publik. Hati-hati membagikan Excel-nya.
- Tampilan X, Instagram, dan Telegram bisa berubah sewaktu-waktu dan membuat aplikasi perlu diperbarui.
