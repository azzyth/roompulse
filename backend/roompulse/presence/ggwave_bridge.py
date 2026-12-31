"""ggwave acoustic proximity bridge (ultrasonic 15-19 kHz with soft audible fallback).

Uses upstream `ggwave` protocol IDs (from external/ggwave/include/ggwave/ggwave.h):
  - GGWAVE_PROTOCOL_AUDIBLE_FASTEST = 2
  - GGWAVE_PROTOCOL_ULTRASOUND_FASTEST = 5

When native `ggwave` Python bindings are not installed, generates a clean multi-tone
16-bit PCM WAV FSK beacon in pure Python so browser/phone demo and tests work anywhere.
"""

from __future__ import annotations

import io
import math
import secrets
import struct
import time
import wave
from dataclasses import dataclass
from typing import Literal


GGWAVE_PROTOCOL_AUDIBLE_FASTEST = 2
GGWAVE_PROTOCOL_ULTRASOUND_FASTEST = 5


@dataclass
class ActiveBeaconToken:
    token: str
    mode: Literal["ultrasonic", "audible"]
    expires_at: float
    native_ggwave: bool


class GGWaveBridge:
    """Issues short-lived room tokens and encodes WAV beacons on demand."""

    def __init__(self, token_ttl_sec: int = 45, sample_rate: int = 48000) -> None:
        self.token_ttl_sec = token_ttl_sec
        self.sample_rate = sample_rate
        self._active_tokens: dict[str, ActiveBeaconToken] = {}
        self._ggwave_mod = self._try_import_ggwave()

    @staticmethod
    def _try_import_ggwave():
        try:
            import ggwave  # type: ignore[import-not-found]

            return ggwave
        except Exception:
            return None

    @property
    def is_native_available(self) -> bool:
        return self._ggwave_mod is not None

    def _prune_expired(self) -> None:
        now = time.monotonic()
        expired = [tok for tok, meta in self._active_tokens.items() if meta.expires_at < now]
        for tok in expired:
            self._active_tokens.pop(tok, None)

    def issue_token(self, mode: Literal["ultrasonic", "audible"] = "ultrasonic") -> ActiveBeaconToken:
        """Create a 6-character room-presence token valid for `token_ttl_sec` seconds."""
        self._prune_expired()
        token = "RP" + secrets.token_hex(2).upper()  # 6 chars, e.g. RP4A9F
        record = ActiveBeaconToken(
            token=token,
            mode=mode,
            expires_at=time.monotonic() + self.token_ttl_sec,
            native_ggwave=self.is_native_available,
        )
        self._active_tokens[token] = record
        return record

    def verify_token(self, token: str) -> tuple[bool, Literal["ultrasonic", "audible"] | None]:
        """Validate a decoded token returned by the phone/PWA."""
        self._prune_expired()
        clean = token.strip().upper()
        record = self._active_tokens.get(clean)
        if not record:
            return False, None
        return True, record.mode

    def encode_wav(
        self,
        payload: str,
        *,
        mode: Literal["ultrasonic", "audible"] = "ultrasonic",
        volume: int = 18,
    ) -> bytes:
        """Encode `payload` into a 16-bit mono PCM WAV buffer."""
        if self._ggwave_mod is not None:
            protocol_id = (
                GGWAVE_PROTOCOL_ULTRASOUND_FASTEST
                if mode == "ultrasonic"
                else GGWAVE_PROTOCOL_AUDIBLE_FASTEST
            )
            pcm_bytes = self._ggwave_mod.encode(payload, protocolId=protocol_id, volume=volume)
            return self._wrap_pcm_as_wav(pcm_bytes, sample_rate=self.sample_rate)
        return self._synthesize_fsk_fallback_wav(payload, mode=mode, volume=volume)

    def _wrap_pcm_as_wav(self, pcm_bytes: bytes, sample_rate: int) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_bytes)
        return buf.getvalue()

    def _synthesize_fsk_fallback_wav(
        self,
        payload: str,
        *,
        mode: Literal["ultrasonic", "audible"],
        volume: int,
    ) -> bytes:
        """Pure-Python 16-tone FSK fallback WAV (16.2-18.6 kHz ultrasonic or 1.8-3.0 kHz soft chime)."""
        base_freq = 16200.0 if mode == "ultrasonic" else 1850.0
        step_hz = 150.0 if mode == "ultrasonic" else 75.0
        sym_sec = 0.055
        amp = min(0.35, max(0.05, volume / 100.0))
        sr = self.sample_rate
        samples_per_sym = int(sr * sym_sec)

        # Convert payload bytes into 4-bit nibbles preceded by a sync preamble
        nibbles = [0, 15]
        for b in payload.encode("utf-8"):
            nibbles.append((b >> 4) & 0x0F)
            nibbles.append(b & 0x0F)
        nibbles.append(0)

        frames = bytearray()
        fade = max(1, int(samples_per_sym * 0.12))
        for nib in nibbles:
            freq = base_freq + nib * step_hz
            for i in range(samples_per_sym):
                env = 1.0
                if i < fade:
                    env = i / fade
                elif i > samples_per_sym - fade:
                    env = (samples_per_sym - i) / fade
                val = math.sin(2.0 * math.pi * freq * (i / sr)) * amp * env
                frames.extend(struct.pack("<h", int(max(-32767, min(32767, val * 32767)))))
        return self._wrap_pcm_as_wav(bytes(frames), sample_rate=sr)
