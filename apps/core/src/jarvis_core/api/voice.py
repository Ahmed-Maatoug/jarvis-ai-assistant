"""Speech endpoints for remote clients.

The phone posts recorded audio here instead of transcribing in-browser: the Web
Speech API is absent on iOS Safari and weak outside English, while Whisper on
the GPU handles ~100 languages and detects which one you spoke.
"""

from __future__ import annotations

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
    return {"text": text, "language": language}


@router.post("/tts")
async def text_to_speech(text: str = Form(...), locale: str = Form("en")):
    """Synthesize one utterance. Used for greetings the client speaks directly."""
    from fastapi.responses import Response

    mp3 = await get_tts().synth_mp3(text, locale)
    if not mp3:
        raise HTTPException(status_code=503, detail="speech synthesis unavailable")
    return Response(content=mp3, media_type="audio/mpeg")
