"""Speech-to-text.

Core owns the Whisper model and exposes it at /api/stt. This process asks it
rather than loading its own, because there is one GPU with six gigabytes on it
and large-v3 does not fit twice. When both processes loaded a copy the card
filled, transcription stalled indefinitely, and the symptom was a wake word
that fired and then nothing at all.

WhisperSTT is kept for running the voice loop without core, which is how the
audio pipeline gets tested in isolation.
"""

import io as _io
import wave

import numpy as np

DEFAULT_CORE = "http://127.0.0.1:8765"


class CoreSTT:
    """Transcription by asking core, which holds the only model."""

    def __init__(self, base_url: str = DEFAULT_CORE) -> None:
        self.base_url = base_url.rstrip("/")

    @staticmethod
    def _wav(audio_int16: np.ndarray, sample_rate: int) -> bytes:
        buffer = _io.BytesIO()
        with wave.open(buffer, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(sample_rate)
            out.writeframes(audio_int16.astype(np.int16).tobytes())
        return buffer.getvalue()

    async def transcribe(self, audio_int16: np.ndarray, sample_rate: int = 16000) -> tuple[str, str]:
        text, language, _ = await self.transcribe_full(audio_int16, sample_rate)
        return text, language

    async def transcribe_full(
        self, audio_int16: np.ndarray, sample_rate: int = 16000
    ) -> tuple[str, str, str]:
        """Words, language, and who said them when the voice was recognised."""
        import httpx

        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{self.base_url}/api/stt",
                files={"audio": ("speech.wav", self._wav(audio_int16, sample_rate), "audio/wav")},
            )
            response.raise_for_status()
            data = response.json()
        return (
            (data.get("text") or "").strip(),
            (data.get("language") or "en"),
            (data.get("speaker") or ""),
        )


class WhisperSTT:
    def __init__(
        self,
        model: str = "large-v3",
        device: str = "cuda",
        compute_type: str = "int8_float16",
        cpu_fallback_model: str = "distil-small.en",
        language: str | None = None,
    ) -> None:
        self.language = None if language in (None, "", "auto") else language
        self._cpu_model_name = cpu_fallback_model

        # faster-whisper finds CUDA through nvidia-* wheels whose DLLs are not
        # on PATH. Core does this registration for its own copy; this process
        # is separate and was missing it, so the model built happily on cuda
        # and then died on cublas64_12.dll the first time anyone spoke.
        try:
            from jarvis_core.voice.stt import _register_cuda_dlls

            _register_cuda_dlls()
        except Exception:  # noqa: BLE001
            pass

        from faster_whisper import WhisperModel  # type: ignore

        try:
            self._model = WhisperModel(model, device=device, compute_type=compute_type)
            self._on_gpu = device == "cuda"
        except Exception:  # noqa: BLE001
            self._model = WhisperModel(cpu_fallback_model, device="cpu", compute_type="int8")
            self._on_gpu = False

    def _fall_back_to_cpu(self) -> None:
        from faster_whisper import WhisperModel  # type: ignore

        self._model = WhisperModel(self._cpu_model_name, device="cpu", compute_type="int8")
        self._on_gpu = False

    def transcribe(self, audio_int16: np.ndarray, sample_rate: int = 16000) -> tuple[str, str]:
        """Turn audio into words, on the GPU if that still works.

        The CUDA libraries fail at encode time rather than at load time, so a
        model that constructed fine can still die on the first real utterance.
        That used to take the whole voice process down with it — which is worse
        than being slow, because a crashed listener never recovers.
        """
        audio = audio_int16.astype(np.float32) / 32768.0
        for attempt in (1, 2):
            try:
                segments, info = self._model.transcribe(
                    audio,
                    language=self.language,
                    vad_filter=True,
                    beam_size=1,
                )
                text = " ".join(s.text.strip() for s in segments).strip()
                return text, (info.language or "en")
            except RuntimeError:
                if attempt == 2 or not self._on_gpu:
                    raise
                print("[stt] GPU transcription failed, falling back to CPU", flush=True)
                self._fall_back_to_cpu()
        return "", "en"
