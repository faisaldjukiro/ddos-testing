import http from "k6/http";
import { sleep, check } from "k6";

function readBaseUrl() {
  if (__ENV.BASE_URL) return __ENV.BASE_URL.trim();

  // open() membaca .env relatif terhadap lokasi skrip K6 ini.
  const lines = open("./.env").split(/\r?\n/);
  for (const line of lines) {
    const match = line.trim().match(/^BASE_URL\s*=\s*(.*)$/);
    if (match) return match[1].trim().replace(/^(["'])(.*)\1$/, "$2");
  }
  throw new Error("Isi BASE_URL di file .env.");
}

const baseUrl = readBaseUrl();
if (!/^https?:\/\/\S+$/.test(baseUrl)) {
  throw new Error("BASE_URL di .env harus berupa URL http/https yang valid.");
}

export const options = {
  stages: [
    { duration: "30s", target: 20 },
    { duration: "1m", target: 50 },
    { duration: "2m", target: 100 },
    { duration: "1m", target: 50 },
    { duration: "30s", target: 0 },
  ],
};

export default function () {
  const res = http.get(baseUrl, { timeout: "10s" });
  check(res, {
    "status 200 (lolos)": (r) => r.status === 200,
    "status 429 (terblokir rate limit)": (r) => r.status === 429,
    "status 5xx (server error)": (r) => r.status >= 500,
  });
  sleep(0.1);
}
