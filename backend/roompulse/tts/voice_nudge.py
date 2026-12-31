"""Voice nudge adapter wrapping ysharma3501/VelvetVoice with zero-cost browser TTS fallback."""

from __future__ import annotations

import base64
import io
import wave
from dataclasses import dataclass
from typing import Literal

from roompulse.schemas import LangCode


@dataclass
class VoiceNudgeResult:
    mode: Literal["velvetvoice_wav", "browser_tts"]
    text: str
    lang_tag: str
    audio_base64: str | None = None
    mime_type: str | None = None
    note: str | None = None


class VoiceNudgeAdapter:
    """Uses VelvetVoice on CPU when opted in & installed, else returns Web Speech payload."""

    def __init__(self, enable_velvetvoice: bool = False, bundle: str = "mini") -> None:
        self.enable_velvetvoice = enable_velvetvoice
        self.bundle = bundle
        self._engine = None
        self._load_error: str | None = None

    def _try_load_velvet(self) -> bool:
        if not self.enable_velvetvoice:
            return False
        if self._engine is not None:
            return True
        try:
            from velvet_tts import VelvetVoice  # type: ignore[import-not-found]

            self._engine = VelvetVoice(bundle=self.bundle, device="cpu", flow_gain=1.0)
            return True
        except Exception as exc:
            self._load_error = str(exc)
            return False

    @property
    def backend_name(self) -> str:
        if self.enable_velvetvoice and self._engine is not None:
            return f"velvetvoice_{self.bundle}_cpu"
        return "browser_web_speech_fallback"

    def synthesize(self, text: str, lang: LangCode = "id") -> VoiceNudgeResult:
        """Synthesize voice nudge via VelvetVoice if active, else return browser TTS instructions."""
        lang_tag = "id-ID" if lang == "id" else "en-US"
        if self._try_load_velvet() and self._engine is not None:
            try:
                audio = self._engine.gen(text, voice="anna")
                waveform = audio.waveforms[0]
                sr = int(audio.sampling_rate)
                pcm = bytearray()
                for sample in waveform:
                    val = int(max(-32767, min(32767, float(sample) * 32767)))
                    pcm.extend(val.to_bytes(2, byteorder="little", signed=True))
                buf = io.BytesIO()
                with wave.open(buf, "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(sr)
                    wf.writeframes(bytes(pcm))
                return VoiceNudgeResult(
                    mode="velvetvoice_wav",
                    text=text,
                    lang_tag=lang_tag,
                    audio_base64=base64.b64encode(buf.getvalue()).decode("ascii"),
                    mime_type="audio/wav",
                )
            except Exception as exc:
                self._load_error = str(exc)

        note = (
            f"VelvetVoice unavailable ({self._load_error}); using browser Web Speech fallback."
            if self._load_error
            else "Using zero-CPU browser Web Speech API fallback (enable ROOMPULSE_ENABLE_VELVETVOICE=true for local VelvetVoice)."
        )
        return VoiceNudgeResult(
            mode="browser_tts",
            text=text,
            lang_tag=lang_tag,
            note=note,
        )
