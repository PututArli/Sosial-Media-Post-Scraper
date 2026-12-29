# Sosial Media Post Scraper

Tiga aplikasi terminal untuk Windows yang mengambil postingan dari satu akun atau channel berdasarkan rentang tanggal, lalu menyimpannya ke Excel.

| Folder | Mengambil dari | Login |
|---|---|---|
| `Twitter Scraper` | X (Twitter) | Perlu |
| `Instagram Scraper` | Instagram: foto, carousel, dan reels | Perlu untuk mengambil semua postingan |
| `Telegram Scraper` | Channel publik Telegram | Tidak perlu |

## Cara pakai

1. Klik **Code > Download ZIP**, lalu ekstrak.
2. Buka salah satu folder dan klik dua kali `run.bat`.
3. Untuk X dan Instagram, pilih menu 2 dan masukkan cookie login. Langkahnya ada di `PANDUAN.txt`. Untuk Telegram, lewati langkah ini.
4. Pilih menu 1, isi akun atau channel dan tanggalnya, lalu tunggu sampai selesai.

Pemakaian pertama butuh internet. `run.bat` memasang Python dan komponen lain kalau belum ada. X dan Instagram memakai Edge atau Chrome di komputer Anda. Telegram tidak memakai browser.

## Hasil Excel

Kolomnya: No, Judul, Link Postingan, dan Tanggal Publish (WIB).

Kolom tambahan yang bisa dipilih:

- X: link berita
- Instagram: jenis postingan, jumlah suka, dan jumlah komentar
- Telegram: jenis postingan, jumlah dilihat, jumlah reaksi, asal terusan, dan link di postingan

## Kata kunci di Telegram

Telegram Scraper bisa menyaring postingan berdasarkan teks dan link.

| Yang diketik | Yang diambil |
|---|---|
| `beras` | Postingan yang berisi "beras" |
| `beras, minyak goreng` | Postingan yang berisi salah satunya |
| `kompas.com` | Postingan yang memuat link ke kompas.com |
| `"gas"` | Kata "gas" persis, jadi "tugas" tidak ikut |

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
- Telegram Scraper tidak bisa mengambil grup, channel privat, dan channel yang mematikan pratinjau web.
- Tampilan X, Instagram, dan Telegram bisa berubah sewaktu-waktu dan membuat aplikasi perlu diperbarui.
