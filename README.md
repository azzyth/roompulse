# RoomPulse

**Pengingat lokal Laptop ↔ HP saat keluar-masuk kamar — dengan kartu konteks ala Notion & Habit Predictor ML (CPU-only, RAM 4–8 GB).**

RoomPulse dirancang untuk mahasiswa dan anak kos yang sering meninggalkan laptop dalam keadaan *awake* di meja:
- **Masuk kamar:** Begitu HP kembali terdeteksi di kamar dan laptop masih menyala, HP menerima notifikasi + kartu konteks bergaya Notion (*baterai, lama diam, file/tab terakhir, checklist to-do, timer Pomodoro 25 menit*).
- **Keluar kamar:** Kalau HP menjauh sementara laptop masih nyala & diam, sistem mengirim alarm anti-lupa dengan tombol aksi cepat (`Snooze 15m`, `Sleep Laptop`)—disaring oleh model **Habit Predictor ML** agar tidak jadi spam.

---

## Dibangun di Atas Repo Open-Source Matang
Alih-alih menulis ulang *window tracker*, *push server*, atau *audio modem* dari nol, RoomPulse berdiri di atas repo yang sudah teruji:

| Komponen | Repo Referensi | Lisensi | Peran di RoomPulse |
| :--- | :--- | :--- | :--- |
| Window & Tab Context | [`ActivityWatch/activitywatch`](https://github.com/ActivityWatch/activitywatch) + [`aw-client`](https://github.com/ActivityWatch/aw-client) | MPL-2.0 | Membaca aktivitas jendela/tab lokal di `127.0.0.1:5600` (tanpa pernah membuka port 5600 ke LAN) |
| Push + Action Buttons | [`binwiederhier/ntfy`](https://github.com/binwiederhier/ntfy) | Apache-2.0 | Notifikasi Android dengan tombol `Snooze` / `Sleep` + *command topic* privat (tahan firewall kos) |
| Same-Room Acoustic Check | [`ggerganov/ggwave`](https://github.com/ggerganov/ggwave) | MIT | Verifikasi satu ruangan *on-demand* (ultrasonik ~15–19 kHz + fallback nada lembut *audible*) |
| Optional Local TTS | [`ysharma3501/VelvetVoice`](https://github.com/ysharma3501/VelvetVoice) | Apache-2.0 | *Voice nudge* CPU opsional (`pip install -e ".[tts]"`), otomatis *fallback* ke Web Speech browser |
| Optional Small LLM | [`allenai/olmicro`](https://github.com/allenai/olmicro) | Apache-2.0 | Adapter eksperimental opsional (off by default; inti memakai NLP ekstraktif yang jauh lebih cepat) |

Ambil salinan referensi lokal (`--depth 1` ke `external/`, masuk `.gitignore`):
```bash
bash scripts/fetch_external.sh
```

---

## Hasil Benchmark Habit Predictor (60 Hari, Anti-Leakage)
Dataset sintetis realistis 60 hari pola mahasiswa Indonesia (1.332 episode transisi masuk/keluar kamar, termasuk pekan UTS/UAS, akhir pekan, dan *label noise* 7%) dievaluasi dengan **chronological split** ketat (`Hari 1–40 latih`, `Hari 41–50 validasi`, `Hari 51–60 uji`):

| Model | Val PR-AUC | Test PR-AUC | Test ROC-AUC | Test F1 | Val ECE | CPU Latency p95 | Ukuran Artefak |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `RuleBasedBaseline` | 0.4004 | 0.7308 | 0.6995 | 0.7345 | 0.2190 | 0.0008 ms | 0.5 KB |
| `LogisticRegression` | 0.4808 | **0.8379** | **0.7990** | **0.7615** | 0.0923 | 0.0051 ms | 1.6 KB |
| `GBDT / LightGBM-compat` *(winner on Val)* | **0.4856** | 0.7948 | 0.7641 | 0.7257 | **0.0668** | 0.0073 ms | 5.6 KB |

*Catatan: Ketika `lightgbm` dan `scikit-learn` terpasang (`pip install -e ".[ml]"`), pipeline otomatis memakai `LGBMClassifier` & `sklearn.linear_model.LogisticRegression`. Tanpa paket ekstra pun, backend tetap jalan 100% di Python standar dengan implementasi matematis setara.*

---

## Quickstart (Jalan di Laptop Manapun)

### 1. Jalankan Backend + PWA (Zero-Build)
```bash
cp .env.example .env
PYTHONPATH=backend python3 -m roompulse.ml.synthetic_data --days 60
PYTHONPATH=backend python3 -m roompulse.ml.train_eval
PYTHONPATH=backend uvicorn roompulse.api.app:app --host 0.0.0.0 --port 8765
```
Buka **http://127.0.0.1:8765** di browser laptop atau scan QR **Pairing HP** dari HP Android di Wi-Fi yang sama.

### 2. Opsional: Self-Host `ntfy` Lokal
```bash
docker compose up -d
```

### 3. Impor Data Asli ActivityWatch
Ekspor bucket JSON dari `http://localhost:5600/#/buckets`, lalu jalankan:
```bash
PYTHONPATH=backend python3 -m roompulse.ml.synthetic_data --import-aw aw-buckets-export.json --output data/my_habits.csv
```

---

## Keamanan & Batas Jujur
- **Mode Aman Default (`ROOMPULSE_DRY_RUN=true`):** Tombol `Lock` dan `Sleep` hanya mencatat log simulasi sampai kamu eksplisit mengatur `ROOMPULSE_DRY_RUN=false` dan `ROOMPULSE_ALLOW_POWER_ACTIONS=true`.
- **ActivityWatch tetap privat:** Port `5600` hanya dibaca dari `127.0.0.1`, dan judul jendela sensitif (*banking, password manager, incognito*) otomatis disamarkan sebelum keluar dari localhost.
- **Awake-Only:** Saat Windows benar-benar *sleep* atau mati, agent ikut berhenti—RoomPulse memang fokus mendeteksi kondisi **laptop masih menyala (*awake*)**.
- **Anti-Replay Command:** Perintah jarak jauh lewat `ntfy` divalidasi dengan HMAC-SHA256 + batas jendela waktu 60 detik.
