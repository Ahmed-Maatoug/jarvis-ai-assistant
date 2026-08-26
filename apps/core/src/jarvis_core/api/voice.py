"""Speech endpoints for remote clients.

The phone posts recorded audio here instead of transcribing in-browser: the Web
Speech API is absent on iOS Safari and weak outside English, while Whisper on
the GPU handles ~100 languages and detects which one you spoke.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from .. import logging as jlog
from ..voice.stt import get_stt
from ..voice.tts import get_tts

log = jlog.get(__name__)
router = APIRouter(prefix="/api")

# Browsers send webm/opus (Chrome, Firefox) or mp4/aac (Safari).
_SUFFIX_BY_MIME = {
    "audio/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/mp4": ".mp4",
    "audio/mpeg": ".mp3",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
}

MAX_AUDIO_BYTES = 25 * 1024 * 1024


async def _identify(raw: bytes, suffix: str) -> str:
    """Whose voice this is, or an empty string.

    Best effort on purpose. Speaker recognition being unavailable, or unsure,
    must never stop someone being understood — an unknown speaker is a reason
    to ask Ahmed before acting, not a reason to refuse to listen.
    """
    try:
        import numpy as np
        from mcp_voiceid.voices import embed, identify, wav_to_samples

        if suffix != ".wav":
            return ""
        samples, rate, channels = await asyncio.to_thread(wav_to_samples, raw)
        vector = await asyncio.to_thread(embed, samples, rate, channels)
        who, score = identify(vector)
        if who:
            log.info("stt.speaker", who=who, score=round(score, 3))
        return who or ""
    except Exception as exc:  # noqa: BLE001
        log.debug("stt.speaker_unavailable", error=str(exc)[:120])
        return ""


@router.post("/stt")
async def speech_to_text(audio: UploadFile = File(...)) -> dict[str, str]:
    import time as _t

    t_start = _t.perf_counter()
    raw = await audio.read()
    if not raw:
        raise HTTPException(status_code=400, detail="empty audio")
    if len(raw) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="audio too large")

    mime = (audio.content_type or "").split(";")[0].strip().lower()
    suffix = _SUFFIX_BY_MIME.get(mime, ".webm")

    try:
        text, language = await get_stt().transcribe(raw, suffix)
    except Exception as exc:  # noqa: BLE001
        log.error("stt.failed", error=str(exc)[:300], mime=mime, bytes=len(raw))
        raise HTTPException(status_code=500, detail=f"transcription failed: {exc}") from exc

    # Who said it, when that can be told. Returned alongside the words rather
    # than inferred later, because this is the only point where the audio still
    # exists — by the time the text reaches the orchestrator, the voice that
    # carried it is gone.
    speaker = await _identify(raw, suffix)

    # Logged on every request: this number is the first thing worth checking
    # when speech feels sluggish, and it distinguishes a slow model from a slow
    # network path.
    log.info(
        "stt.ok",
        chars=len(text),
        language=language,
        bytes=len(raw),
        total_ms=int((_t.perf_counter() - t_start) * 1000),
    )
    return {"text": text, "language": language, "speaker": speaker}


@router.post("/tts")
async def text_to_speech(text: str = Form(...), locale: str = Form("en")):
    """Synthesize one utterance. Used for greetings the client speaks directly."""
    from fastapi.responses import Response

    mp3 = await get_tts().synth_mp3(text, locale)
    if not mp3:
        raise HTTPException(status_code=503, detail="speech synthesis unavailable")
    return Response(content=mp3, media_type="audio/mpeg")
