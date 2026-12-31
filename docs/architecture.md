# RoomPulse Architecture & Security Boundaries

## Design Principles
1. **CPU-Only & Any Laptop (4–8 GB RAM):** Core backend runs pure Python + FastAPI + SQLite + scikit-learn/LightGBM (<250 MB RAM). Heavy adapters (`VelvetVoice`, `olmicro`) are strictly opt-in behind feature flags.
2. **Local-First Privacy:** Window titles, browser tabs, ActivityWatch buckets, and habit training logs stay on the user's laptop. Sensitive titles matching `ROOMPULSE_REDACT_KEYWORDS` are scrubbed before cards or `ntfy` pushes leave localhost.
3. **Never Expose ActivityWatch Port 5600:** ActivityWatch's local HTTP server has no API key authentication. RoomPulse reads `http://127.0.0.1:5600/api/0/` locally only, aggregates/redacts events, and exposes authenticated RoomPulse endpoints (`Bearer` token).
4. **Safe Power Actions (`DRY_RUN` Default):** Remote `lock` and `sleep` commands default to `ROOMPULSE_DRY_RUN=true` and `ROOMPULSE_ALLOW_POWER_ACTIONS=false`. Real Windows 11 calls (`LockWorkStation`, `SetSuspendState`) require explicit opt-in plus valid HMAC/token & 60-second anti-replay window.
5. **Firewall-Friendly Bidirectional Transport:** Campus/kos Wi-Fi often enables AP isolation or blocks inbound Windows ports. Outbound alerts go to a private `ntfy` alert topic, while remote commands can be polled from a separate private `ntfy` command topic (or sent directly over LAN/Tailscale when available).

## Honest Technical Limits
- **Awake-Only Monitoring:** Once Windows enters true Sleep or Hibernation, the local agent halts. RoomPulse specifically addresses the *"left awake / still running"* problem.
- **Acoustic `ggwave` Variance:** Speaker/mic frequency response varies across budget laptops and phones. RoomPulse uses Wi-Fi heartbeat as the primary trigger and `ggwave` (`ULTRASONIC_FASTEST`, `F0 = 15000 Hz`) as an on-demand same-room check with an automatic soft audible fallback.
- **Mobile Background & Action Buttons:** Android `ntfy` displays notification action buttons directly on the lock screen; iOS displays them inside the `ntfy` app.
