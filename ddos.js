// Modul HTTP K6 mengirim request; skrip ini dijalankan oleh K6, bukan Node.js.
import http from "k6/http";
// sleep memberi jeda; check mencatat hasil pemeriksaan respons.
import { sleep, check } from "k6";

// Cari URL dari environment terminal, kemudian dari file .env.
function readBaseUrl() {
  if (__ENV.BASE_URL) return __ENV.BASE_URL.trim();

  // open() membaca .env relatif terhadap lokasi skrip K6 ini.
  const lines = open("./.env").split(/\r?\n/);
  for (const line of lines) {
    // Ambil nilai dari baris BASE_URL=...; baris lain tidak dipakai.
    const match = line.trim().match(/^BASE_URL\s*=\s*(.*)$/);
    // Hapus spasi luar serta pasangan tanda kutip jika nilai memakainya.
    if (match) return match[1].trim().replace(/^(["'])(.*)\1$/, "$2");
  }
  // Hentikan pemuatan skrip jika konfigurasi URL tidak ditemukan.
  throw new Error("Isi BASE_URL di file .env.");
}

// Konfigurasi dibaca sekali pada fase inisialisasi, sebelum iterasi request.
const baseUrl = readBaseUrl();
// Periksa awalan http/https dan pastikan URL tidak mengandung spasi.
if (!/^https?:\/\/\S+$/.test(baseUrl)) {
  throw new Error("BASE_URL di .env harus berupa URL http/https yang valid.");
}

// K6 membaca options untuk menentukan jadwal pengguna virtual (VU).
// Target tiap tahap adalah jumlah VU di akhir tahap, bukan request per detik.
export const options = {
  stages: [
    // Naik bertahap menuju 20 VU dalam 30 detik.
    { duration: "30s", target: 20 },
    // Lanjut dari 20 menuju 50 VU selama 1 menit.
    { duration: "1m", target: 50 },
    // Lanjut dari 50 menuju 100 VU selama 2 menit; bukan bertahan 100 VU.
    { duration: "2m", target: 100 },
    // Turunkan beban dari 100 menuju 50 VU selama 1 menit.
    { duration: "1m", target: 50 },
    // Turunkan menuju 0 VU selama 30 detik. Total jadwal: 5 menit.
    { duration: "30s", target: 0 },
  ],
};

// Setiap VU mengulang fungsi ini selama jadwal pengujian masih berjalan.
export default function () {
  // GET hanya meminta resource; tidak mengirim username/password login.
  // Timeout 10 detik berlaku pada request ini, bukan seluruh pengujian.
  const res = http.get(baseUrl, { timeout: "10s" });
  // Ketiga pemeriksaan dihitung terpisah dan tidak otomatis menghentikan K6.
  // Respons 200 memenuhi check 200, tetapi tidak memenuhi check 429 dan 5xx.
  check(res, {
    "status 200 (lolos)": (r) => r.status === 200,
    "status 429 (terblokir rate limit)": (r) => r.status === 429,
    "status 5xx (server error)": (r) => r.status >= 500,
  });
  // Jeda 0.1 detik untuk VU ini setelah respons dan pemeriksaan selesai.
  sleep(0.1);
}
