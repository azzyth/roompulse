# RoomPulse architecture and security boundaries

## Design principles
1. CPU-only on modest laptops (4-8 GB RAM). The core backend runs pure Python, FastAPI, SQLite, scikit-learn, and LightGBM under 250 MB RAM. Heavy adapters (`VelvetVoice`, `olmicro`) stay off unless enabled with feature flags.
2. Local-first privacy. Window titles, browser tabs, ActivityWatch buckets, and habit training logs remain on the laptop. Titles matching `ROOMPULSE_REDACT_KEYWORDS` are scrubbed before cards or `ntfy` pushes leave localhost.
3. ActivityWatch port 5600 stays on loopback. Its local HTTP server has no API key auth, so RoomPulse reads `http://127.0.0.1:5600/api/0/` locally, redacts events, and exposes only authenticated RoomPulse endpoints (`Bearer` token).
4. Safe power actions by default. Remote `lock` and `sleep` commands default to `ROOMPULSE_DRY_RUN=true` and `ROOMPULSE_ALLOW_POWER_ACTIONS=false`. Real Windows 11 calls (`LockWorkStation`, `SetSuspendState`) require explicit opt-in plus a valid HMAC/token within a 60-second anti-replay window.
5. Firewall-friendly transport. Campus and dorm Wi-Fi often turn on AP isolation or block inbound Windows ports. Outbound alerts go to a private `ntfy` alert topic, while remote commands can be polled from a separate private `ntfy` command topic or sent directly over LAN/Tailscale.

## Technical limits
- Once Windows enters true Sleep or Hibernation, the local agent stops. RoomPulse only watches laptops that stay awake.
- Speaker and microphone frequency response varies across budget laptops and phones. Wi-Fi heartbeat is the primary trigger; `ggwave` (`ULTRASONIC_FASTEST`, `F0 = 15000 Hz`) runs on demand as a same-room check with an automatic soft audible fallback.
- On Android, `ntfy` renders action buttons directly on the lock screen. On iOS, those buttons appear inside the `ntfy` app.
