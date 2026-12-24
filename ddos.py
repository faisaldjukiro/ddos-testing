#!/usr/bin/env python3
"""Uji beban menggunakan BASE_URL dari .env dengan tahapan K6, maksimal 5 menit."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import math
import os
from pathlib import Path
import sys
import threading
import time
from urllib.parse import urlsplit

try:
    import requests
except ImportError:
    sys.exit("Dependensi belum ada. Jalankan: python3 -m pip install requests")


# Sama dengan stages di ddos.js: total 300 detik.
STAGES = ((30, 20), (60, 50), (120, 100), (60, 50), (30, 0))


def target_users(elapsed, duration):
    """Interpolasi jumlah pengguna; --duration mempersingkat seluruh tahapan."""
    position = max(0, elapsed) * 300 / duration
    previous = 0
    for seconds, target in STAGES:
        if position < seconds:
            return math.ceil(previous + (target - previous) * position / seconds)
        position -= seconds
        previous = target
    return 0


def read_base_url():
    if os.environ.get("BASE_URL"):
        return os.environ["BASE_URL"].strip()
    env_file = Path(__file__).resolve().with_name(".env")
    for line in env_file.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.strip().partition("=")
        if separator and key.strip() == "BASE_URL":
            value = value.strip()
            if len(value) >= 2 and value[0] in {"'", '"'} and value[-1] == value[0]:
                value = value[1:-1]
            return value
    return ""


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?", help="Opsional: ganti URL dari BASE_URL di .env")
    parser.add_argument("--duration", type=float, default=300, help="Durasi maksimum dalam detik (1–300; default: 300 / 5 menit)")
    parser.add_argument("--count", type=int, help="Opsional: berhenti lebih awal setelah 1–100 request")
    parser.add_argument("--interval", type=float, default=0.1, help="Jeda per pengguna dalam detik (0.1–60; default: 0.1)")
    parser.add_argument("--timeout", type=float, default=5.0, help="Timeout request dalam detik (1–30; default: 5)")
    args = parser.parse_args()
    if args.url is None:
        try:
            args.url = read_base_url()
        except OSError as exc:
            parser.error(f"Tidak bisa membaca .env: {exc}")
        if not args.url:
            parser.error("Isi BASE_URL di file .env.")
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
    args = parse_args()
    statuses = Counter()
    attempted = 0
    errors = 0
    reason = "Durasi selesai."
    lock = threading.Lock()
    stop = threading.Event()
    test_started = time.monotonic()
    deadline = test_started + args.duration

    def worker(user_id):
        nonlocal attempted, errors, reason
        # Session terpisah per pengguna virtual; tidak memakai proxy lingkungan.
        with requests.Session() as session:
            session.trust_env = False
            while not stop.is_set():
                started = time.monotonic()
                remaining = deadline - started
                if remaining <= 0:
                    return
                if user_id >= target_users(started - test_started, args.duration):
                    stop.wait(min(0.1, remaining))
                    continue
                with lock:
                    if stop.is_set():
                        return
                    if args.count is not None and attempted >= args.count:
                        reason = "Batas jumlah request tercapai."
                        stop.set()
                        return
                    attempted += 1
                try:
                    # Redirect dan retry dinonaktifkan; body tidak diunduh.
                    with session.get(
                        args.url,
                        timeout=min(args.timeout, remaining),
                        allow_redirects=False,
                        stream=True,
                    ) as response:
                        status = response.status_code
                        with lock:
                            statuses[status] += 1
                            if status in {403, 429} or status >= 500:
                                if not stop.is_set():
                                    reason = f"HTTP {status}: pemblokiran atau error server."
                                stop.set()
                                return
                except requests.RequestException as exc:
                    with lock:
                        errors += 1
                        if not stop.is_set():
                            reason = f"Error koneksi: {type(exc).__name__}."
                        stop.set()
                    return
                with lock:
                    if args.count is not None and attempted >= args.count:
                        if not stop.is_set():
                            reason = "Batas jumlah request tercapai."
                        stop.set()
                        return
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    stop.wait(min(args.interval, remaining))

    print(f"URL: {args.url}")
    print(f"User-Agent: {requests.utils.default_user_agent()}")
    print(f"Durasi {args.duration:g} detik; tahapan VU: 0 → 20 → 50 → 100 → 50 → 0.")
    print(f"Jeda per pengguna: {args.interval:g} detik. Ctrl+C untuk berhenti.", flush=True)
    if args.count is not None:
        print(f"Batas tambahan: {args.count} request.")

    pool = ThreadPoolExecutor(max_workers=100)
    futures = []
    try:
        futures = [pool.submit(worker, user_id) for user_id in range(100)]
        while not stop.is_set():
            elapsed = time.monotonic() - test_started
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            with lock:
                snapshot = ", ".join(f"{status}: {count}" for status, count in sorted(statuses.items()))
                print(f"[{elapsed:.0f}s] Target VU {target_users(elapsed, args.duration)} | request {attempted} | {snapshot or 'menunggu respons'}", flush=True)
            stop.wait(min(1, remaining))
    except KeyboardInterrupt:
        with lock:
            reason = "Dihentikan oleh pengguna."
    finally:
        stop.set()
        # Tunggu request yang sudah berjalan selesai atau mencapai timeout.
        pool.shutdown(wait=True, cancel_futures=True)
    for future in futures:
        if not future.cancelled():
            future.result()

    print("\nRingkasan:")
    print(f"  Berhenti: {reason}")
    print(f"  Waktu berjalan: {time.monotonic() - test_started:.1f} detik")
    print(f"  Request dimulai: {attempted}")
    for status, count in sorted(statuses.items()):
        print(f"  HTTP {status}: {count}")
    print(f"  Error koneksi: {errors}")
    if not statuses and not errors:
        print("  Belum ada respons.")
    return 1 if errors or any(status >= 500 for status in statuses) else 0


if __name__ == "__main__":
    sys.exit(main())