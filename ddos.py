#!/usr/bin/env python3
"""Uji beban menggunakan BASE_URL dari .env dengan tahapan K6, maksimal 5 menit."""

# argparse membaca pilihan dari terminal, misalnya --duration dan --count.
import argparse
# Counter menghitung berapa kali setiap status HTTP muncul.
from collections import Counter
# Pool menjalankan beberapa pengguna virtual secara bersamaan memakai thread.
from concurrent.futures import ThreadPoolExecutor
# math membulatkan target pengguna; os membaca environment variable terminal.
import math
import os
# Path menemukan .env berdasarkan lokasi skrip, bukan folder terminal saat ini.
from pathlib import Path
# sys dipakai untuk menghentikan program dan mengembalikan exit code.
import sys
# Lock melindungi penghitung bersama; Event memberi sinyal berhenti ke worker.
import threading
# monotonic() mengukur durasi tanpa terpengaruh perubahan jam sistem.
import time
# urlsplit memisahkan protokol, hostname, port, dan bagian URL lainnya.
from urllib.parse import urlsplit

# requests adalah modul tambahan yang melakukan komunikasi HTTP.
try:
    import requests
except ImportError:
    sys.exit("Dependensi belum ada. Jalankan: python3 -m pip install requests")


# Setiap pasangan berisi (lama tahap dalam detik, target pengguna di akhir tahap).
# Sama dengan stages di ddos.js: total 300 detik. Target berubah bertahap.
STAGES = ((30, 20), (60, 50), (120, 100), (60, 50), (30, 0))


def target_users(elapsed, duration):
    """Interpolasi jumlah pengguna; --duration mempersingkat seluruh tahapan."""
    # Ubah waktu pengujian ke skala jadwal 300 detik agar proporsi tahap tetap sama.
    position = max(0, elapsed) * 300 / duration
    previous = 0
    for seconds, target in STAGES:
        if position < seconds:
            # Cari target di antara awal dan akhir tahap, lalu bulatkan ke atas.
            return math.ceil(previous + (target - previous) * position / seconds)
        # Tahap ini sudah terlewati; lanjutkan ke tahap berikutnya.
        position -= seconds
        previous = target
    # Setelah seluruh tahap selesai, tidak ada pengguna yang perlu aktif.
    return 0


def read_base_url():
    """Baca BASE_URL dari terminal terlebih dahulu, kemudian dari .env."""
    if os.environ.get("BASE_URL"):
        return os.environ["BASE_URL"].strip()
    # .env dicari di sebelah ddos.py, termasuk saat dijalankan dari folder lain.
    env_file = Path(__file__).resolve().with_name(".env")
    for line in env_file.read_text(encoding="utf-8").splitlines():
        # Pisahkan nama dan nilai pada tanda '=' pertama saja.
        key, separator, value = line.strip().partition("=")
        if separator and key.strip() == "BASE_URL":
            value = value.strip()
            # Terima nilai dengan tanda kutip pembuka dan penutup yang sama.
            if len(value) >= 2 and value[0] in {"'", '"'} and value[-1] == value[0]:
                value = value[1:-1]
            return value
    # String kosong menandakan BASE_URL belum ditemukan.
    return ""


def parse_args():
    """Baca pilihan pengguna dan tolak nilai yang tidak valid sebelum menguji."""
    parser = argparse.ArgumentParser(description=__doc__)
    # nargs='?' membuat URL boleh tidak ditulis; sumber berikutnya adalah BASE_URL.
    parser.add_argument("url", nargs="?", help="Opsional: ganti URL dari BASE_URL di .env")
    # Batas waktu pengiriman request; default 300 detik atau 5 menit.
    parser.add_argument("--duration", type=float, default=300, help="Durasi maksimum dalam detik (1–300; default: 300 / 5 menit)")
    # Batas total request bersama untuk semua worker, jika diberikan.
    parser.add_argument("--count", type=int, help="Opsional: berhenti lebih awal setelah 1–100 request")
    # Jeda setelah satu request pada masing-masing pengguna, bukan jeda global.
    parser.add_argument("--interval", type=float, default=0.1, help="Jeda per pengguna dalam detik (0.1–60; default: 0.1)")
    # Batas tunggu koneksi/respons pada satu request, bukan durasi seluruh pengujian.
    parser.add_argument("--timeout", type=float, default=5.0, help="Timeout request dalam detik (1–30; default: 5)")
    args = parser.parse_args()
    # URL dari argumen lebih diutamakan daripada environment dan file .env.
    if args.url is None:
        try:
            args.url = read_base_url()
        except OSError as exc:
            parser.error(f"Tidak bisa membaca .env: {exc}")
        if not args.url:
            parser.error("Isi BASE_URL di file .env.")
    # Pastikan URL memiliki protokol dan hostname, tanpa kredensial di URL.
    try:
        url = urlsplit(args.url)
        valid_url = (
            url.scheme in {"http", "https"}
            and bool(url.hostname)
            and url.username is None
            and url.password is None
        )
        url.port  # Memvalidasi port jika diberikan.
    except ValueError:
        valid_url = False
    if not valid_url:
        parser.error("Gunakan URL http/https yang valid tanpa kredensial di URL.")
    # Semua batas diperiksa sebelum thread dibuat atau request dikirim.
    if not 1 <= args.duration <= 300:
        parser.error("--duration harus antara 1 dan 300 detik.")
    if args.count is not None and not 1 <= args.count <= 100:
        parser.error("--count harus antara 1 dan 100.")
    if not 0.1 <= args.interval <= 60:
        parser.error("--interval harus antara 0.1 dan 60 detik.")
    if not 1 <= args.timeout <= 30:
        parser.error("--timeout harus antara 1 dan 30 detik.")
    return args


def main():
    # Siapkan konfigurasi dan penghitung hasil seluruh pengguna virtual.
    args = parse_args()
    statuses = Counter()
    attempted = 0
    errors = 0
    reason = "Durasi selesai."
    # Hanya satu thread boleh mengubah penghitung/alasan berhenti dalam satu waktu.
    lock = threading.Lock()
    # Satu sinyal ini dibaca semua worker agar mereka dapat berhenti bersama.
    stop = threading.Event()
    test_started = time.monotonic()
    deadline = test_started + args.duration

    def worker(user_id):
        """Jalankan satu pengguna virtual dengan nomor mulai dari 0."""
        # Variabel ini milik main() dan diperbarui bersama di dalam lock.
        nonlocal attempted, errors, reason
        # Session terpisah per pengguna virtual; tidak memakai proxy lingkungan.
        with requests.Session() as session:
            session.trust_env = False
            while not stop.is_set():
                # Jangan memulai request baru jika batas waktu sudah habis.
                started = time.monotonic()
                remaining = deadline - started
                if remaining <= 0:
                    return
                if user_id >= target_users(started - test_started, args.duration):
                    # Worker di luar target pengguna aktif menunggu giliran.
                    # Event.wait dapat langsung terbangun jika ada sinyal berhenti.
                    stop.wait(min(0.1, remaining))
                    continue
                with lock:
                    if stop.is_set():
                        return
                    if args.count is not None and attempted >= args.count:
                        reason = "Batas jumlah request tercapai."
                        stop.set()
                        return
                    # Pesan satu jatah request sebelum jaringan dipanggil agar
                    # beberapa worker tidak melampaui batas --count bersama.
                    attempted += 1
                try:
                    # Redirect dan retry dinonaktifkan; body tidak diunduh.
                    with session.get(
                        args.url,
                        timeout=min(args.timeout, remaining),
                        # Jangan berpindah otomatis ke URL dalam header Location.
                        allow_redirects=False,
                        # Cukup terima header; tidak membaca seluruh body respons.
                        stream=True,
                    ) as response:
                        status = response.status_code
                        with lock:
                            # Contoh: statuses[200] bertambah untuk respons HTTP 200.
                            statuses[status] += 1
                            if status in {403, 429} or status >= 500:
                                # Respons penolakan/rate limit/error server memberi
                                # sinyal berhenti. Request yang berjalan tetap selesai.
                                if not stop.is_set():
                                    reason = f"HTTP {status}: pemblokiran atau error server."
                                stop.set()
                                return
                except requests.RequestException as exc:
                    # Koneksi gagal atau timeout dicatat lalu pengujian dihentikan.
                    with lock:
                        errors += 1
                        if not stop.is_set():
                            reason = f"Error koneksi: {type(exc).__name__}."
                        stop.set()
                    return
                with lock:
                    # Setelah request selesai, periksa kembali batas total request.
                    if args.count is not None and attempted >= args.count:
                        if not stop.is_set():
                            reason = "Batas jumlah request tercapai."
                        stop.set()
                        return
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    # Jeda per pengguna dibatasi sisa durasi dan bisa dibatalkan Event.
                    stop.wait(min(args.interval, remaining))

    # Tampilkan konfigurasi efektif sebelum worker mulai menjalankan HTTP GET.
    print(f"URL: {args.url}")
    print(f"User-Agent: {requests.utils.default_user_agent()}")
    print(f"Durasi {args.duration:g} detik; tahapan VU: 0 → 20 → 50 → 100 → 50 → 0.")
    print(f"Jeda per pengguna: {args.interval:g} detik. Ctrl+C untuk berhenti.", flush=True)
    if args.count is not None:
        print(f"Batas tambahan: {args.count} request.")

    # Pool menyiapkan hingga 100 worker; target_users menentukan yang boleh aktif.
    pool = ThreadPoolExecutor(max_workers=100)
    futures = []
    try:
        # Future mewakili pekerjaan satu worker dan menyimpan hasil/exception-nya.
        futures = [pool.submit(worker, user_id) for user_id in range(100)]
        # Thread utama memantau waktu dan menampilkan progres, bukan mengirim GET.
        while not stop.is_set():
            elapsed = time.monotonic() - test_started
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            with lock:
                # Ambil ringkasan status ketika penghitung tidak sedang diubah worker.
                snapshot = ", ".join(f"{status}: {count}" for status, count in sorted(statuses.items()))
                print(f"[{elapsed:.0f}s] Target VU {target_users(elapsed, args.duration)} | request {attempted} | {snapshot or 'menunggu respons'}", flush=True)
            stop.wait(min(1, remaining))
    except KeyboardInterrupt:
        # Ctrl+C dicatat sebagai penghentian manual, lalu masuk blok finally.
        with lock:
            reason = "Dihentikan oleh pengguna."
    finally:
        # Blok ini selalu berjalan, termasuk saat durasi habis atau pengguna berhenti.
        stop.set()
        # Tunggu request yang sudah berjalan selesai atau mencapai timeout.
        pool.shutdown(wait=True, cancel_futures=True)
    for future in futures:
        if not future.cancelled():
            # Munculkan exception tak terduga dari worker agar tidak tersembunyi.
            future.result()

    # Ringkasan akhir tetap perlu dibaca meskipun exit code program adalah 0.
    print("\nRingkasan:")
    print(f"  Berhenti: {reason}")
    print(f"  Waktu berjalan: {time.monotonic() - test_started:.1f} detik")
    print(f"  Request dimulai: {attempted}")
    for status, count in sorted(statuses.items()):
        print(f"  HTTP {status}: {count}")
    print(f"  Error koneksi: {errors}")
    if not statuses and not errors:
        print("  Belum ada respons.")
    # Exit code 1 berarti ada error koneksi/5xx; 403/429 tidak dianggap error proses.
    return 1 if errors or any(status >= 500 for status in statuses) else 0


if __name__ == "__main__":
    # Jalankan main hanya saat file dieksekusi langsung, lalu teruskan exit code-nya.
    sys.exit(main())
