# External Reference Repositories

This directory holds shallow clones (`--depth 1`) of mature open-source repositories used as references and optional adapters for **RoomPulse**. They are excluded from RoomPulse's Git history via `.gitignore` and can be fetched anytime with:

```bash
bash scripts/fetch_external.sh
```

| Directory | Upstream Repo | License | Role in RoomPulse |
| :--- | :--- | :--- | :--- |
| `aw-client/` | `ActivityWatch/aw-client` | MPL-2.0 | Reference & schema for `http://127.0.0.1:5600/api/0/` local window/AFK/web buckets |
| `ggwave/` | `ggerganov/ggwave` | MIT | Reference for ultrasonic (`F0 = 15000 Hz`) & audible data-over-sound beacons (`bindings/python`, `bindings/javascript`) |
| `VelvetVoice/` | `ysharma3501/VelvetVoice` | Apache-2.0 | Optional CPU TTS adapter (`pip install -e ".[tts]"`) with browser Web Speech fallback |
| `olmicro/` | `allenai/olmicro` | Apache-2.0 | Optional experimental small base LLM adapter (behind `ROOMPULSE_ENABLE_OLMICRO=false`) |

Not cloned to keep disk usage light:
- `ActivityWatch/activitywatch` — install the official desktop app on Windows 11/macOS/Linux.
- `binwiederhier/ntfy` — use `https://ntfy.sh` with private random topics or self-host via `docker-compose.yml`.
