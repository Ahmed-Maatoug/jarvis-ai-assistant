"""Turning streamed LLM text into speakable chunks.

Shared because both the desktop voice loop and jarvis-core need identical
behaviour: core synthesizes for the phone, apps/voice synthesizes for the PC
speakers, and they must chunk the same way or the two sound different.

Cutting too eagerly produces stuttered half-sentences; cutting too late means
silence while the model writes. Both are audible.
"""

from __future__ import annotations

import re

# Sentence end: Latin, CJK, and Arabic terminators, followed by space or EOS.
_SENTENCE_END = re.compile(r"(?<=[.!?。！？؟])[\s\n]+|(?<=[.!?。！？؟])$")
# End in '.' but are not sentence ends.
_ABBREV = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|St|vs|etc|e\.g|i\.e|approx|No)\.$", re.IGNORECASE)
_FENCE = re.compile(r"```")

MIN_CHUNK_CHARS = 12
MAX_CHUNK_CHARS = 320

# Arabic, CJK, Hebrew, Thai and Devanagari carry far more meaning per character
# than Latin script, so a complete sentence is often well under the Latin
# minimum. Measuring in Latin characters would swallow whole sentences in these
# languages and leave Jarvis silent.
_DENSE_SCRIPT = re.compile(
    r"[֐-׿؀-ۿ฀-๿ऀ-ॿ"
    r"぀-ヿ㐀-䶿一-鿿가-힯]"
)
DENSE_MIN_CHUNK_CHARS = 4


def _min_chunk_for(text: str) -> int:
    return DENSE_MIN_CHUNK_CHARS if _DENSE_SCRIPT.search(text) else MIN_CHUNK_CHARS


def split_sentences(buffer: str) -> tuple[list[str], str]:
    """Split off complete sentences. Returns (sentences, remaining_buffer)."""
    if _FENCE.search(buffer) and buffer.count("```") % 2 == 1:
        return [], buffer  # inside an unterminated fence — hold everything

    out: list[str] = []
    start = 0
    for m in _SENTENCE_END.finditer(buffer):
        end = m.start() + 1
        candidate = buffer[start:end].strip()
        if not candidate:
            continue
        if _ABBREV.search(candidate) and len(buffer) > end + 1:
            continue
        if len(candidate) < _min_chunk_for(candidate) and len(buffer) - end > 0:
            continue
        out.append(candidate)
        start = m.end()

    remaining = buffer[start:]

    # Long run-on with no terminator: cut at the last comma/space so we don't
    # sit silent while the model writes a paragraph-length sentence.
    if len(remaining) > MAX_CHUNK_CHARS:
        cut = max(remaining.rfind(", ", 0, MAX_CHUNK_CHARS), remaining.rfind(" ", 0, MAX_CHUNK_CHARS))
        if cut > _min_chunk_for(remaining):
            out.append(remaining[: cut + 1].strip())
            remaining = remaining[cut + 1 :]

    return out, remaining


def clean_for_speech(text: str) -> str:
    """Strip markup that should be seen, not heard."""
    text = re.sub(r"```[\s\S]*?```", " (code omitted) ", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"(\*\*|__|\*|_|~~)", "", text)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"https?://\S+", "link", text)
    return re.sub(r"[ \t]+", " ", text).strip()


# Clause boundaries used only to get the *first* fragment out quickly.
_FIRST_CLAUSE = re.compile(r"(?<=[,;:—])\s")
FIRST_CLAUSE_MIN = 18
FIRST_CLAUSE_MAX = 90


class SentenceBuffer:
    """Accumulates streamed deltas and yields speakable chunks.

    The opening fragment is cut at the first clause boundary rather than the
    first full stop. Waiting for a complete sentence puts noticeable dead air at
    the start of every reply, and the start is exactly where a pause is most
    obvious. Later chunks use sentence boundaries, where the longer span gives
    the voice better prosody and there is no silence to cover.
    """

    def __init__(self, fast_start: bool = True) -> None:
        self._buf = ""
        self._fast_start = fast_start
        self._spoke_yet = False

    def feed(self, delta: str) -> list[str]:
        self._buf += delta
        out: list[str] = []

        if self._fast_start and not self._spoke_yet:
            if opener := self._take_opening_clause():
                out.append(opener)
                self._spoke_yet = True

        sentences, self._buf = split_sentences(self._buf)
        out.extend(sentences)
        if out:
            self._spoke_yet = True
        return [s for s in (clean_for_speech(x) for x in out) if s]

    def _take_opening_clause(self) -> str | None:
        """Cut the first clause if one has arrived and no sentence has yet."""
        if "```" in self._buf:
            return None
        # A sentence end already present is a better cut — leave it alone.
        if any(p in self._buf for p in ".!?。！？؟"):
            return None
        m = _FIRST_CLAUSE.search(self._buf)
        if not m or m.start() < FIRST_CLAUSE_MIN or m.start() > FIRST_CLAUSE_MAX:
            return None
        head, self._buf = self._buf[: m.start() + 1], self._buf[m.end() :]
        return head.strip()

    def flush(self) -> list[str]:
        tail, self._buf = self._buf.strip(), ""
        self._spoke_yet = False
        spoken = clean_for_speech(tail) if tail else ""
        return [spoken] if spoken else []
