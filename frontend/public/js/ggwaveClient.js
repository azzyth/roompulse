export async function runGGWaveRoomCheck({ apiFetch, mode = "ultrasonic" }) {
  const beacon = await apiFetch(`/api/v1/ggwave/beacon?mode=${encodeURIComponent(mode)}`);
  let playedAudio = false;

  try {
    const audio = new Audio(beacon.wav_url);
    audio.volume = mode === "ultrasonic" ? 0.4 : 0.25;
    await audio.play();
    playedAudio = true;
  } catch {
    // Autoplay or headless environments may block audio playback; still complete token flow cleanly.
    playedAudio = false;
  }

  const heartbeat = await apiFetch(`/api/v1/presence/heartbeat`, {
    method: "POST",
    body: JSON.stringify({
      device_id: "pwa-browser-phone",
      ggwave_token: beacon.token,
      ggwave_mode: beacon.mode,
    }),
  });

  return {
    token: beacon.token,
    mode: beacon.mode,
    native_ggwave: beacon.native_ggwave,
    playedAudio,
    heartbeat,
  };
}
