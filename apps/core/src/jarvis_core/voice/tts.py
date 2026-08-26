"""Server-side speech synthesis for remote clients (the phone console).

Returns MP3 bytes rather than PCM: browsers decode MP3 natively, so the phone
needs no audio plumbing beyond `new Audio(...)`, and MP3 is ~10x smaller over
the wire than raw PCM — which matters when every sentence is pushed separately.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict

from .. import logging as jlog
from .character import VoiceCharacter, apply_to_mp3

log = jlog.get(__name__)

# Male, measured voices per language, matching the Jarvis persona.
_VOICES: dict[str, str] = {
    "en": "en-GB-RyanNeural",
    "ar": "ar-SA-HamedNeural",
    "es": "es-ES-AlvaroNeural",
    "fr": "fr-FR-HenriNeural",
    "de": "de-DE-ConradNeural",
    "it": "it-IT-DiegoNeural",
    "pt": "pt-BR-AntonioNeural",
    "ru": "ru-RU-DmitryNeural",
    "ja": "ja-JP-KeitaNeural",
    "zh": "zh-CN-YunxiNeural",
    "hi": "hi-IN-MadhurNeural",
    "tr": "tr-TR-AhmetNeural",
    "nl": "nl-NL-MaartenNeural",
    "he": "he-IL-AvriNeural",
    "ko": "ko-KR-InJoonNeural",
}
DEFAULT_VOICE = "en-GB-RyanNeural"

# A single voice identity that speaks every language. Using one of these keeps
# Jarvis sounding like the same person in Italian as in English, at the cost of
# the British accent — Microsoft ships no British multilingual male voice.
MULTILINGUAL_VOICES = {
    "andrew": "en-US-AndrewMultilingualNeural",   # American, warm, measured
    "brian": "en-US-BrianMultilingualNeural",     # American, deeper
    "william": "en-AU-WilliamMultilingualNeural", # Australian, closest to British
    "giuseppe": "it-IT-GiuseppeMultilingualNeural",
}

_CACHE_MAX_CHARS = 120
_CACHE_MAX_ENTRIES = 256

# Minimum length worth running detection on. Below this the previous sentence's
# language is a better guess than anything a detector can offer.
_MIN_DETECT_CHARS = 6
_detector = None
_detector_langs: tuple[str, ...] = ()


def _get_detector(allowed: tuple[str, ...]):
    """Build (once) a detector restricted to the languages in play.

    Restricting matters as much for speed as accuracy — a detector considering
    every language will confidently mislabel a three-word sentence.
    """
    global _detector, _detector_langs
    if _detector is not None and _detector_langs == allowed:
        return _detector
    try:
        from lingua import Language, LanguageDetectorBuilder

        wanted = [
            getattr(Language, name)
            for code, name in {
                "en": "ENGLISH", "it": "ITALIAN", "fr": "FRENCH", "es": "SPANISH",
                "de": "GERMAN", "ar": "ARABIC", "pt": "PORTUGUESE", "nl": "DUTCH",
                "ru": "RUSSIAN", "tr": "TURKISH", "ja": "JAPANESE", "zh": "CHINESE",
            }.items()
            if code in allowed
        ]
        if len(wanted) < 2:
            return None
        _detector = LanguageDetectorBuilder.from_languages(*wanted).with_low_accuracy_mode().build()
        _detector_langs = allowed
        return _detector
    except Exception as exc:  # noqa: BLE001
        log.warning("tts.detector_unavailable", error=str(exc)[:150])
        return None


import re as _re

# Scripts that identify a language from a single character. Checked before any
# statistical detection: "مرحبا" is unmistakably Arabic, and no length
# threshold should be able to reject it.
_SCRIPTS: list[tuple[str, "_re.Pattern[str]"]] = [
    ("ar", _re.compile(r"[؀-ۿݐ-ݿ]")),
    ("ru", _re.compile(r"[Ѐ-ӿ]")),
    ("he", _re.compile(r"[֐-׿]")),
    ("el", _re.compile(r"[Ͱ-Ͽ]")),
    ("ja", _re.compile(r"[぀-ヿ]")),
    ("ko", _re.compile(r"[가-힯]")),
    ("zh", _re.compile(r"[一-鿿]")),
    ("th", _re.compile(r"[฀-๿]")),
    ("hi", _re.compile(r"[ऀ-ॿ]")),
]


def detect_language(text: str, allowed: tuple[str, ...], fallback: str) -> str:
    """Which language is this text actually in?

    The voice has to follow the *reply*, not the question. Ask in English for an
    Italian answer and the reply is Italian — reading it with an English voice
    applies English phonemes to Italian words and sounds wrong.
    """
    stripped = text.strip()

    # Script is decisive where it exists, and works on a single word.
    for code, pattern in _SCRIPTS:
        if pattern.search(stripped):
            return code if code in allowed else fallback

    if len(stripped) < _MIN_DETECT_CHARS:
        return fallback
    detector = _get_detector(allowed)
    if detector is None:
        return fallback
    try:
        result = detector.detect_language_of(stripped)
        if result is None:
            return fallback
        code = result.iso_code_639_1.name.lower()
        return code if code in allowed else fallback
    except Exception:  # noqa: BLE001
        return fallback


def voice_for(locale: str | None, consistent_voice: str = "") -> str:
    """Pick the voice for a language.

    Two defensible answers, so it's a setting rather than a decision:

    `consistent_voice` set — one multilingual voice for every language, so Jarvis
    is recognisably the same person whatever he's speaking. Accents are slightly
    less native.

    Unset (default) — the best native voice per language. Italian sounds properly
    Italian, but the voice identity changes with the language.
    """
    if consistent_voice:
        return MULTILINGUAL_VOICES.get(consistent_voice.lower(), consistent_voice)
    if not locale:
        return DEFAULT_VOICE
    loc = locale.strip()
    if loc in _VOICES:
        return _VOICES[loc]
    return _VOICES.get(loc.replace("_", "-").split("-")[0].lower(), DEFAULT_VOICE)


class SpeechSynth:
    def __init__(
        self,
        rate: str = "+4%",
        pitch: str = "-2Hz",
        volume: str = "+0%",
        expressive: bool = True,
        consistent_voice: str = "",
        character: "VoiceCharacter | None" = None,
    ) -> None:
        self.rate = rate
        self.pitch = pitch
        self.volume = volume
        self.expressive = expressive
        self.consistent_voice = consistent_voice
        self.character = character or VoiceCharacter()
        self._ok: bool | None = None
        self._warm = False
        self._cache: "OrderedDict[tuple[str, str], bytes]" = OrderedDict()

    async def prewarm(self) -> None:
        """Pay the first-connection cost at startup, not on the first reply.

        edge-tts opens a websocket to the voice service on first use; doing that
        lazily put roughly a second in front of the very first thing Jarvis says.
        """
        if self._warm or not self.available:
            return
        try:
            await self.synth_mp3("Ready.", "en")
            self._warm = True
            log.info("tts.prewarmed", voice=DEFAULT_VOICE)
        except Exception as exc:  # noqa: BLE001
            log.warning("tts.prewarm_failed", error=str(exc)[:150])

    @property
    def available(self) -> bool:
        if self._ok is None:
            try:
                import edge_tts  # noqa: F401

                self._ok = True
            except ImportError:
                log.warning("tts.edge_missing")
                self._ok = False
        return self._ok

    async def synth_mp3(self, text: str, locale: str = "en") -> bytes:
        """Synthesize one utterance. Returns MP3 bytes, or b'' on failure."""
        if not text.strip() or not self.available:
            return b""

        # Short fixed phrases — "Opening notepad", "Volume up", confirmations —
        # recur constantly and each costs a ~1s network round trip. Caching them
        # makes the second use instant, which is most of what fast-path replies
        # say. Long text is not cached: it rarely repeats and would just evict
        # the phrases that do.
        key = (locale, text)  # mood is a function of text, so it needs no key of its own
        if len(text) <= _CACHE_MAX_CHARS and (hit := self._cache.get(key)) is not None:
            self._cache.move_to_end(key)
            return hit

        import edge_tts

        # How this sentence wants to be said, on top of the baseline. Small
        # deltas — enough that he stops sounding like a page being read, not
        # enough that he stops sounding like himself.
        from .expression import for_sentence

        feeling = for_sentence(text) if self.expressive else None
        rate, pitch, volume = (
            feeling.merged(self.rate, self.pitch, self.volume)
            if feeling
            else (self.rate, self.pitch, self.volume)
        )

        try:
            comm = edge_tts.Communicate(
                text,
                voice_for(locale, self.consistent_voice),
                rate=rate,
                pitch=pitch,
                volume=volume,
            )
            buf = bytearray()
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    buf.extend(chunk["data"])
            audio = bytes(buf)
            # Coloured before caching so repeated phrases do not pay the DSP
            # cost twice, and so a cache hit sounds identical to a fresh one.
            if audio:
                audio = await asyncio.to_thread(apply_to_mp3, audio, self.character)
            if audio and len(text) <= _CACHE_MAX_CHARS:
                self._cache[key] = audio
                while len(self._cache) > _CACHE_MAX_ENTRIES:
                    self._cache.popitem(last=False)
            return audio
        except Exception as exc:  # noqa: BLE001
            # Speech is an enhancement; a failure here must not break the reply.
            log.warning("tts.synth_failed", error=str(exc)[:200])
            return b""


_tts: SpeechSynth | None = None


def get_tts(**kwargs) -> SpeechSynth:
    global _tts
    if _tts is None:
        _tts = SpeechSynth(**kwargs)
    return _tts
