# RoomPulse

Pengingat lokal antara laptop Windows 11 dan HP Android saat keluar-masuk kamar, lengkap dengan kartu konteks ala Notion dan model prediksi kebiasaan yang jalan di CPU (RAM 4-8 GB).

Kalau kamu kembali ke kamar dan laptop masih menyala di meja, HP menerima kartu konteks berisi baterai, lama diam, file atau tab terakhir, checklist to-do, dan timer Pomodoro 25 menit. Kalau kamu keluar kamar sementara laptop masih aktif, RoomPulse mengirim pengingat anti-lupa dengan tombol `Snooze 15m` dan `Sleep Laptop` yang disaring model ML supaya tidak spam.

## Komponen open-source yang dipakai

RoomPulse memakai ulang proyek open-source yang sudah jalan di dunia nyata untuk window tracking, push notifikasi, dan verifikasi audio:

| Komponen | Repo referensi | Lisensi | Peran di RoomPulse |
| :--- | :--- | :--- | :--- |
| Window dan tab context | [`ActivityWatch/activitywatch`](https://github.com/ActivityWatch/activitywatch) + [`aw-client`](https://github.com/ActivityWatch/aw-client) | MPL-2.0 | Membaca aktivitas jendela dan tab lokal di `127.0.0.1:5600` (port 5600 tidak pernah dibuka ke LAN) |
| Push dan tombol aksi | [`binwiederhier/ntfy`](https://github.com/binwiederhier/ntfy) | Apache-2.0 | Notifikasi Android dengan tombol `Snooze` / `Sleep` dan topik perintah privat (tetap tembus firewall kos) |
| Cek satu ruangan | [`ggerganov/ggwave`](https://github.com/ggerganov/ggwave) | MIT | Verifikasi audio jarak dekat saat dibutuhkan (ultrasonik ~15-19 kHz dengan fallback nada lembut) |
| TTS lokal opsional | [`ysharma3501/VelvetVoice`](https://github.com/ysharma3501/VelvetVoice) | Apache-2.0 | Pengingat suara CPU opsional (`pip install -e ".[tts]"`), otomatis fallback ke Web Speech browser |
| Small LLM opsional | [`allenai/olmicro`](https://github.com/allenai/olmicro) | Apache-2.0 | Adapter eksperimental opsional (nonaktif secara default; inti aplikasi memakai NLP ekstraktif yang lebih cepat) |

Salinan referensi lokal bisa diambil ke `external/` (sudah masuk `.gitignore`):
```bash
bash scripts/fetch_external.sh
```

## Benchmark habit predictor (60 hari, anti-leakage)

Benchmark dijalankan di Windows 11 memakai `scikit-learn 1.10.0` dan `lightgbm 4.7.0` pada dataset sintetis 60 hari pola mahasiswa Indonesia (1.332 episode transisi masuk/keluar kamar, termasuk pekan UTS/UAS, akhir pekan, dan label noise 7%). Pembagian data memakai split kronologis ketat: Hari 1-40 latih, Hari 41-50 validasi, dan Hari 51-60 uji.

| Model | Engine | Val PR-AUC | Test PR-AUC | Test ROC-AUC | Test F1 | Val ECE | CPU latency p95 | Ukuran artefak |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `RuleBasedBaseline` | `static_heuristic` | 0.4004 | 0.7308 | 0.6995 | 0.7345 | 0.2190 | 0.0003 ms | 0.5 KB |
| `LogisticRegression` | `sklearn_logreg` | 0.4821 | 0.8360 | 0.7981 | **0.7615** | **0.0957** | 0.0030 ms | 1.59 KB |
| `LightGBM` *(dipilih di Val)* | `lightgbm` | **0.4851** | **0.8362** | **0.8049** | 0.7511 | 0.1156 | 0.0237 ms | 32.2 KB |

Kalau `lightgbm` atau `scikit-learn` belum terpasang, pipeline otomatis memakai implementasi pure-Python cadangan di `backend/roompulse/ml/`.

## Cara menjalankan

### 1. Backend dan PWA (zero-build)
```bash
cp .env.example .env
PYTHONPATH=backend python3 -m roompulse.ml.synthetic_data --days 60
PYTHONPATH=backend python3 -m roompulse.ml.train_eval
PYTHONPATH=backend uvicorn roompulse.api.app:app --host 0.0.0.0 --port 8765
```
Buka **http://127.0.0.1:8765** di browser laptop, atau scan QR **Pairing HP** dari HP Android di Wi-Fi yang sama.

### 2. Self-host `ntfy` lokal (opsional)
```bash
docker compose up -d
```

### 3. Impor data asli ActivityWatch
Ekspor bucket JSON dari `http://localhost:5600/#/buckets`, lalu jalankan:
```bash
PYTHONPATH=backend python3 -m roompulse.ml.synthetic_data --import-aw aw-buckets-export.json --output data/my_habits.csv
```

## Keamanan dan batasan

- Default aman (`ROOMPULSE_DRY_RUN=true`): tombol `Lock` dan `Sleep` hanya menulis log simulasi sampai kamu mengubah `ROOMPULSE_DRY_RUN=false` dan `ROOMPULSE_ALLOW_POWER_ACTIONS=true`.
- ActivityWatch tetap privat: port `5600` hanya dibaca dari `127.0.0.1`, dan judul jendela sensitif (banking, password manager, incognito) disamarkan sebelum meninggalkan localhost.
- Hanya aktif saat laptop menyala: begitu Windows benar-benar sleep atau mati, agent ikut berhenti. RoomPulse memang ditujukan untuk menangkap kondisi laptop yang tertinggal menyala.
- Anti-replay perintah: perintah jarak jauh lewat `ntfy` dicek dengan HMAC-SHA256 dan batas waktu 60 detik.
