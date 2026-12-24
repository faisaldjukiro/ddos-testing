# Pengujian HTTP dengan K6 dan Python

Proyek ini berisi dua skrip untuk mengamati respons aplikasi saat jumlah pengguna virtual meningkat. Contoh di README ini menggunakan aplikasi lokal pada `http://127.0.0.1:8000/login`.

Pengujian berasal dari satu komputer, sehingga ini merupakan uji beban HTTP, bukan serangan terdistribusi. Gunakan pada lingkungan pengujian yang Anda kelola.

## Isi proyek

| File | Fungsi |
| --- | --- |
| `.env` | Menyimpan `BASE_URL` yang dibaca kedua skrip. |
| `.env.example` | Template konfigurasi lokal yang dapat disimpan di Git. |
| `ddos.js` | Skrip JavaScript yang dijalankan menggunakan K6. |
| `ddos.py` | Skrip Python yang menggunakan `requests` dan thread untuk mensimulasikan pengguna virtual. |
| `.vscode/settings.json` | Mengaktifkan pembacaan environment file pada terminal Python di VS Code. Kedua skrip juga dapat membaca `.env` sendiri. |

## Persiapan

Jalankan perintah dari folder proyek. Pastikan aplikasi lokal sudah berjalan dan endpoint `/login` tersedia pada port `8000`.

Untuk memeriksa Python dan modulnya:

```bash
python3 --version
python3 -c "import requests; print(requests.__version__)"
```

Jika `requests` sudah tersedia, tidak perlu instal lagi. Jika belum, gunakan virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install requests
```

Untuk memeriksa K6:

```bash
k6 version
```

`ddos.js` membutuhkan program K6; skrip tersebut tidak dijalankan dengan Node.js.

## Konfigurasi URL

Jika `.env` belum tersedia, salin template terlebih dahulu:

```bash
cp -n .env.example .env
```

Perintah ini tidak menimpa `.env` yang sudah ada. File `.env` dan variasinya diabaikan oleh `.gitignore`; `.env.example` dikecualikan agar dapat di-commit. Simpan konfigurasi pribadi hanya di `.env`.

Isi `.env` untuk pengujian lokal:

```dotenv
BASE_URL=http://127.0.0.1:8000/login
```

Kedua skrip menggunakan environment variable `BASE_URL` jika tersedia, kemudian membaca `.env` di folder skrip jika variable tersebut belum diisi. Python juga menerima argumen URL yang memiliki prioritas lebih tinggi.

Jika URL yang muncul berbeda dari `.env`, periksa apakah terminal atau VS Code masih menyimpan `BASE_URL` lama. Python menampilkan URL efektif pada awal pengujian.

Contoh perintah di bawah menyebutkan alamat lokal secara eksplisit agar targetnya tetap jelas, meskipun isi environment berubah.

## Menjalankan Python

Mulai dengan satu request untuk memeriksa respons endpoint:

```bash
python3 ddos.py http://127.0.0.1:8000/login --count 1 --duration 1 --interval 1
```

Untuk menjalankan tahapan lengkap selama 5 menit pada aplikasi lokal:

```bash
python3 ddos.py http://127.0.0.1:8000/login
```

| Argumen | Default | Keterangan |
| --- | --- | --- |
| `url` | Dari `BASE_URL` | Argumen opsional untuk menentukan URL. |
| `--duration` | `300` | Durasi pengiriman request, antara 1–300 detik. |
| `--count` | Tanpa batas jumlah tambahan | Jika diisi, membatasi total request menjadi 1–100; bukan batas per pengguna. |
| `--interval` | `0.1` | Jeda setelah setiap request per pengguna, antara 0.1–60 detik. |
| `--timeout` | `5` | Timeout request, antara 1–30 detik, dibatasi lagi oleh sisa waktu pengujian. |

Gunakan `python3 ddos.py --help` untuk melihat bantuan. Tekan `Ctrl+C` untuk menghentikan pengujian.

Python menghentikan pengiriman berikutnya jika menerima **403**, **429**, **5xx**, atau error koneksi. Request yang sudah berjalan tetap ditunggu, sehingga durasi proses dapat melewati durasi pengiriman yang dipilih. Ringkasan menampilkan alasan berhenti, waktu berjalan, jumlah request yang dimulai, distribusi status HTTP, dan error koneksi.

Exit code `1` menunjukkan error koneksi atau respons 5xx. Respons 403/429 dan penghentian manual tetap dapat menghasilkan exit code `0`; baca alasan berhenti untuk menilai hasilnya.

## Menjalankan K6

Periksa konfigurasi tanpa menjalankan request:

```bash
k6 inspect ddos.js
```

Untuk percobaan lokal singkat dengan maksimum satu pengguna virtual:

```bash
k6 run -e BASE_URL=http://127.0.0.1:8000/login --stage 1s:1 --stage 1s:0 --max-redirects 0 --no-usage-report ddos.js
```

Untuk tahapan lengkap pada aplikasi lokal:

```bash
k6 run -e BASE_URL=http://127.0.0.1:8000/login --max-redirects 0 --no-usage-report ddos.js
```

K6 menampilkan metrik seperti jumlah request, durasi respons, kegagalan HTTP, dan hasil `check`. Pemeriksaan status pada skrip ini mencatat respons; pemeriksaan tersebut tidak otomatis menghentikan pengujian ketika muncul 429 atau 5xx. Tekan `Ctrl+C` untuk menghentikannya.

## Cara kerja

Kedua skrip membaca URL, mengirim **HTTP GET**, lalu memberi jeda 0.1 detik per pengguna sebelum request berikutnya. Skrip tidak mengirim username, password, atau body login. Jika endpoint hanya menerima POST, respons GET dapat berupa 405; pengujian ini tidak menguji proses autentikasi.

Tahapan default keduanya berlangsung total 300 detik:

| Waktu sejak mulai | Durasi tahap | Perubahan target pengguna virtual |
| --- | --- | --- |
| 0–30 detik | 30 detik | Pengguna awal → 20 |
| 30–90 detik | 60 detik | 20 → 50 |
| 90–210 detik | 120 detik | 50 → 100 |
| 210–270 detik | 60 detik | 100 → 50 |
| 270–300 detik | 30 detik | 50 → 0 |

Jumlah pengguna berubah bertahap, bukan langsung melompat ke angka tujuan. Target 100 dicapai di akhir tahap ketiga; tidak ada tahap yang mempertahankan 100 pengguna selama dua menit penuh.

Python menghitung target awal dari 0. Jumlah pengguna awal K6 mengikuti default K6 karena skrip tidak menetapkan `vus` secara eksplisit.

Python membuat pool berisi maksimum 100 worker. Setiap worker memiliki `requests.Session` sendiri dan mengirim request saat nomor workernya termasuk dalam target pengguna aktif. Fungsi `target_users()` menghitung target berdasarkan waktu yang berlalu. Jika `--duration` dipersingkat, semua tahap ikut dipersingkat secara proporsional; target puncaknya tetap 100.

K6 mengelola pengguna virtual melalui `options.stages`. Setiap pengguna berulang kali menjalankan fungsi `default()`, yang mengirim GET, memeriksa status, lalu memanggil `sleep(0.1)`.

**Jumlah pengguna virtual berbeda dari request per detik.** Laju request dipengaruhi waktu respons, jeda, koneksi, dan kemampuan komputer penguji. Konfigurasi tahapan yang sama tidak menjamin hasil Python dan K6 identik.

## Perbedaan perilaku

| Aspek | Python | K6 |
| --- | --- | --- |
| Pelaksana paralelisme | Thread dan session per worker | Pengguna virtual K6 |
| Timeout default di skrip | 5 detik | 10 detik |
| Respons 403/429/5xx | Menghentikan pengiriman berikutnya | Dicatat; iterasi tetap berlanjut |
| Body respons | Tidak diunduh seluruhnya (`stream=True`) | Dibaca secara default |
| Redirect | Dinonaktifkan oleh skrip | Contoh perintah di README menonaktifkannya dengan `--max-redirects 0` |
| User-Agent | Bawaan `python-requests` | Bawaan K6 |
| Proxy dari environment | Diabaikan (`trust_env=False`) | Tidak diatur khusus oleh skrip ini |

Pengukuran Python berfokus pada respons sampai header diterima. Karena body dan koneksi ditangani berbeda, hasilnya tidak dapat langsung disamakan dengan durasi respons K6.

## Membaca hasil

| Hasil | Arti yang perlu diperiksa |
| --- | --- |
| HTTP 200 | Request diterima; belum membuktikan proteksi gagal atau kapasitas mencukupi. |
| HTTP 403 | Akses ditolak; cocokkan dengan log aplikasi/WAF untuk mengetahui alasannya. |
| HTTP 429 | Pembatasan laju request terpicu. |
| HTTP 404 | Endpoint tidak ditemukan; periksa path URL. |
| HTTP 405 | Metode GET tidak diizinkan pada endpoint tersebut. |
| HTTP 5xx | Error dari aplikasi atau komponen server; periksa log untuk menentukan penyebabnya. |
| `ConnectionError` / `Timeout` | Koneksi gagal atau melewati timeout; bukan bukti pasti request diblokir. |

K6 memiliki tiga `check` yang terpisah: status 200, status 429, dan status 5xx. Satu respons 200 memenuhi pemeriksaan 200 tetapi tidak memenuhi dua pemeriksaan lainnya. Karena itu, persentase gabungan `checks` tidak bisa dianggap sebagai persentase request berhasil. Skrip juga belum menetapkan threshold kelulusan.

Bandingkan hasil dengan log aplikasi, reverse proxy/WAF, waktu respons, serta penggunaan CPU dan memori server. Status HTTP saja tidak cukup untuk menyimpulkan ketahanan layanan.

## Kendala umum

- **`No module named requests`:** pastikan modul tersedia pada interpreter yang menjalankan skrip; jika memakai `.venv`, aktifkan dahulu.
- **`No module named pip`, tetapi `import requests` berhasil:** langsung jalankan skrip; instalasi ulang tidak diperlukan. Jika modul belum ada, gunakan virtual environment dengan dukungan `venv`/`ensurepip` dari instalasi Python Anda.
- **`ConnectionError` pada alamat lokal:** pastikan aplikasi sudah berjalan pada port 8000 dan alamatnya sesuai.
- **Python berhenti sebelum 5 menit:** periksa alasan pada ringkasan; pemblokiran, error server/koneksi, `--count`, atau `Ctrl+C` dapat menghentikannya lebih awal.
- **K6 terus berjalan setelah 429:** perilaku ini sesuai implementasi saat ini; `check` hanya mencatat hasil.
