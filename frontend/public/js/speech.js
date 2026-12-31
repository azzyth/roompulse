export async function playVoiceNudge(payload) {
  if (!payload) return { ok: false, reason: "empty" };

  if (payload.mode === "velvetvoice_wav" && payload.audio_base64) {
    const src = `data:${payload.mime_type || "audio/wav"};base64,${payload.audio_base64}`;
    const audio = new Audio(src);
    await audio.play();
    return { ok: true, engine: "velvetvoice" };
  }

  if ("speechSynthesis" in window && payload.text) {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(payload.text);
    utter.lang = payload.lang_tag || "id-ID";
    utter.rate = 0.98;
    window.speechSynthesis.speak(utter);
    return { ok: true, engine: "web_speech" };
  }

  return { ok: false, reason: "speech_unavailable" };
}
