"""Turning chess notation into something a person can hear.

"Qxc5" is four characters that a reader takes in at a glance and a listener
cannot parse at all. Read aloud it comes out as "kyoo ex see five", which is
not a move, and somebody trying to learn from the commentary gets nothing from
it.

So notation is expanded before it is spoken: "Queen takes c5" — and the square
itself becomes "c five", because a letter and a digit run together are heard as
one noise.

Only for speech. The written commentary keeps the notation, which is what it is
for: dense, exact, and scannable in a move list.
"""

from __future__ import annotations

import re

PIECES = {
    "K": "King", "Q": "Queen", "R": "Rook", "B": "Bishop", "N": "Knight",
}

FILES = {
    "a": "a", "b": "b", "c": "c", "d": "d",
    "e": "e", "f": "f", "g": "g", "h": "h",
}

RANKS = {
    "1": "one", "2": "two", "3": "three", "4": "four",
    "5": "five", "6": "six", "7": "seven", "8": "eight",
}

#: A move in standard algebraic notation, pulled apart into the bits that get
#: read differently. Castling is handled separately because it has no squares.
_MOVE = re.compile(
    r"\b(?P<piece>[KQRBN])?"
    r"(?P<disambig>[a-h]?[1-8]?)"
    r"(?P<takes>x)?"
    r"(?P<square>[a-h][1-8])"
    r"(?:=(?P<promo>[QRBN]))?"
    r"(?P<suffix>[+#])?"
)


def say_square(square: str) -> str:
    """'c5' becomes 'c five'.

    Without the gap the two characters are heard as a single syllable, and the
    listener has to reconstruct which was the file and which the rank.
    """
    if len(square) != 2:
        return square
    return f"{FILES.get(square[0], square[0])} {RANKS.get(square[1], square[1])}"


def say_move(san: str) -> str:
    """One move in words.

    'Qxc5' -> 'Queen takes c five'. 'exd5' -> 'pawn on e takes d five', because
    a bare file letter in front of a capture is the pawn's file and saying just
    "e takes" leaves out what is doing the taking.
    """
    move = san.strip()
    if not move:
        return ""

    if move.startswith("O-O-O") or move.startswith("0-0-0"):
        return "castles queenside"
    if move.startswith("O-O") or move.startswith("0-0"):
        return "castles kingside"

    match = _MOVE.fullmatch(move)
    if match is None:
        return move

    parts: list[str] = []
    piece = match.group("piece")
    disambig = match.group("disambig") or ""
    takes = match.group("takes")

    if piece:
        parts.append(PIECES[piece])
        if disambig:
            # "Nbd7" — the file or rank that says which knight.
            parts.append(f"from {say_square(disambig) if len(disambig) == 2 else disambig}")
    elif takes and disambig:
        parts.append(f"pawn on {disambig}")
    else:
        parts.append("pawn")

    parts.append("takes" if takes else "to")
    parts.append(say_square(match.group("square")))

    if promo := match.group("promo"):
        parts.append(f"promoting to {PIECES[promo]}")

    suffix = match.group("suffix")
    if suffix == "+":
        parts.append("check")
    elif suffix == "#":
        parts.append("checkmate")

    return " ".join(parts)


#: Notation embedded in a sentence: "Bxf5 takes the queen", "O-O was the move".
#: Matched conservatively — a bare square like "g5" in "the knight on g5" is
#: expanded too, since that is exactly the case a listener needs help with.
_IN_TEXT = re.compile(
    r"\b(?:O-O-O|O-O|0-0-0|0-0|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[+#]?)\b"
)


def spoken(text: str) -> str:
    """Rewrite a sentence so it can be read aloud.

    Everything that looks like notation is expanded in place, so "That leaves
    the knight on g5 hanging — Qxg5 takes the knight" becomes something a
    listener can follow without pausing the game to look at the board.
    """
    if not text:
        return text

    def expand(match: re.Match[str]) -> str:
        token = match.group(0)
        # A bare square on its own reads better as just the square than as a
        # pawn move, which is what say_move would make of it.
        if re.fullmatch(r"[a-h][1-8]", token):
            return say_square(token)
        return say_move(token)

    return _IN_TEXT.sub(expand, text)
