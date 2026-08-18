"""Locale -> voice mapping.

Jarvis is multilingual: whatever language Whisper detects, we answer in a
matching natural voice. Edge voices are used as the canonical table because
one engine covers ~100 locales; other engines fall back to their default.

Male, measured, slightly formal voices are chosen to fit the Jarvis persona.
"""

from __future__ import annotations

# Preferred Edge Neural voice per language code.
EDGE_VOICES: dict[str, str] = {
    "en": "en-GB-RyanNeural",       # British male — the Jarvis default
    "en-US": "en-US-GuyNeural",
    "en-GB": "en-GB-RyanNeural",
    "ar": "ar-SA-HamedNeural",
    "es": "es-ES-AlvaroNeural",
    "fr": "fr-FR-HenriNeural",
    "de": "de-DE-ConradNeural",
    "it": "it-IT-DiegoNeural",
    "pt": "pt-BR-AntonioNeural",
    "ru": "ru-RU-DmitryNeural",
    "ja": "ja-JP-KeitaNeural",
    "ko": "ko-KR-InJoonNeural",
    "zh": "zh-CN-YunxiNeural",
    "hi": "hi-IN-MadhurNeural",
    "tr": "tr-TR-AhmetNeural",
    "nl": "nl-NL-MaartenNeural",
    "pl": "pl-PL-MarekNeural",
    "sv": "sv-SE-MattiasNeural",
    "id": "id-ID-ArdiNeural",
    "he": "he-IL-AvriNeural",
    "el": "el-GR-NestorasNeural",
    "uk": "uk-UA-OstapNeural",
    "vi": "vi-VN-NamMinhNeural",
    "th": "th-TH-NiwatNeural",
}

DEFAULT_EDGE_VOICE = "en-GB-RyanNeural"


def edge_voice_for(locale: str | None) -> str:
    if not locale:
        return DEFAULT_EDGE_VOICE
    loc = locale.strip()
    if loc in EDGE_VOICES:
        return EDGE_VOICES[loc]
    base = loc.replace("_", "-").split("-")[0].lower()
    return EDGE_VOICES.get(base, DEFAULT_EDGE_VOICE)
