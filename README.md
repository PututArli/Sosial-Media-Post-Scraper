# Sosial Media Post Scraper

Dua aplikasi terminal untuk Windows yang mengambil postingan dari satu akun berdasarkan rentang tanggal, lalu menyimpannya ke Excel.

| Folder | Mengambil dari |
|---|---|
| `Twitter Scraper` | X (Twitter) |
| `Instagram Scraper` | Instagram: foto, carousel, dan reels |

## Cara pakai

1. Klik **Code > Download ZIP**, lalu ekstrak.
2. Buka salah satu folder dan klik dua kali `run.bat`.
3. Pilih menu 2 untuk memasukkan cookie login. Langkahnya ada di `PANDUAN.txt`.
4. Pilih menu 1, isi akun dan tanggal, lalu tunggu sampai selesai.

Pemakaian pertama butuh internet. `run.bat` memasang Python dan komponen lain kalau belum ada. Browser yang dipakai adalah Edge atau Chrome di komputer Anda.

## Hasil Excel

Kolomnya: No, Judul, Link Postingan, dan Tanggal Publish (WIB).

Kolom tambahan yang bisa dipilih:

- X: link berita
- Instagram: jenis postingan, jumlah suka, dan jumlah komentar

## Folder yang dibuat aplikasi

| Folder | Isi | Dihapus saat aplikasi ditutup |
|---|---|---|
| `.venv` | Python dan komponen aplikasi | Tidak |
| `checkpoint` | Progres, supaya proses yang terhenti bisa dilanjutkan | Tidak |
| `sesi_browser` | Login dan cache browser | Ya |

## Perlu diketahui

- Jangan bagikan nilai cookie (`auth_token`, `ct0`, `sessionid`). Orang yang memilikinya bisa masuk ke akun Anda.
- X dan Instagram melarang scraping tanpa izin dan bisa membatasi akun yang dipakai login. Sebaiknya jangan pakai akun utama.
- Tanpa login, Instagram hanya menampilkan sekitar 12 postingan terbaru.
- Tampilan X dan Instagram bisa berubah sewaktu-waktu dan membuat aplikasi perlu diperbarui.
