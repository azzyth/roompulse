"""Optional experimental adapter for allenai/olmicro (base pretrained model, off by default).

Important architectural note:
All five allenai/olmicro checkpoints (275M-2.7B) are *base pretrained models* (not
instruction-tuned assistants) and pin torch==2.11.0 + transformers>=5.12,<5.16.
RoomPulse keeps this adapter strictly behind ROOMPULSE_ENABLE_OLMICRO=false so the core
product stays fast, CPU-friendly, and predictable on any 4-8 GB RAM laptop.
"""

from __future__ import annotations

from typing import Literal


class OlmicroOptionalAdapter:
    """Lazy-loaded optional completion adapter for experimenting with allenai/olmicro-275m-base."""

    def __init__(
        self,
        enabled: bool = False,
        model_id: str = "allenai/olmicro-275m-base",
    ) -> None:
        self.enabled = enabled
        self.model_id = model_id
        self._tokenizer = None
        self._model = None
        self._load_error: str | None = None

    @property
    def available(self) -> bool:
        return self.enabled and self._load_error is None

    def _ensure_loaded(self) -> bool:
        if not self.enabled:
            return False
        if self._model is not None:
            return True
        try:
            import torch  # type: ignore[import-not-found]
            from transformers import AutoModelForCausalLM, AutoTokenizer  # type: ignore[import-not-found]

            self._tokenizer = AutoTokenizer.from_pretrained(self.model_id)
            self._model = AutoModelForCausalLM.from_pretrained(
                self.model_id,
                torch_dtype=torch.float32,
                device_map="cpu",
            )
            return True
        except Exception as exc:
            self._load_error = str(exc)
            return False

    def refine_one_liner(self, prompt_context: str, lang: Literal["id", "en"] = "id") -> str | None:
        """Optionally generate a short continuation using a few-shot prefix; returns None if disabled."""
        if not self._ensure_loaded():
            return None
        assert self._tokenizer is not None and self._model is not None
        prefix = (
            "Ringkas konteks laptop mahasiswa jadi 1 kalimat santai:\n"
            f"Konteks: {prompt_context}\nRingkasan:"
            if lang == "id"
            else "Summarize the student's open laptop context in one natural sentence:\n"
            f"Context: {prompt_context}\nSummary:"
        )
        inputs = self._tokenizer(prefix, return_tensors="pt")
        out = self._model.generate(
            **inputs,
            max_new_tokens=36,
            do_sample=False,
            pad_token_id=self._tokenizer.eos_token_id,
        )
        decoded = self._tokenizer.decode(out[0], skip_special_tokens=True)
        generated = decoded[len(prefix) :].strip().splitlines()[0].strip()
        return generated if len(generated) >= 12 else None
