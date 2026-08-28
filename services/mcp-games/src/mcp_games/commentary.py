"""Saying something true about a move, and saying why.

"That was a blunder" helps nobody. What helps is which piece is now hanging,
what the opponent plays next, and what should have been played instead — and
all three of those come from the engine rather than from an impression.

The classification thresholds are the ones chess sites have converged on,
measured in centipawns thrown away. They are not physics, but they match what
players already mean by the words, which matters more here than precision: a
person who is told "inaccuracy" and feels it was a blunder has learned nothing.

Nothing in here decides a move was bad without the engine having looked at both
positions. An assistant that confidently miscalls a good move is worse than one
that says nothing, and chess is a rare domain where checking is possible.
"""

from __future__ import annotations

from dataclasses import dataclass

import chess

from .engine import COMMENT_DEPTH, evaluate

#: Centipawns thrown away, and what to call it.
BLUNDER = 200
MISTAKE = 100
INACCURACY = 50

PIECE_NAMES = {
    chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
    chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king",
}

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}


class IllegalMove(ValueError):
    """The move cannot be played in this position."""


@dataclass(slots=True)
class Verdict:
    move: str
    label: str
    lost: int
    best: str = ""
    why: str = ""
    line: str = ""
    #: Whether this is worth interrupting for. Commentary on every move becomes
    #: wallpaper, and wallpaper is not read.
    notable: bool = False

    @property
    def spoken(self) -> str:
        """One or two sentences, the way a person watching would say it."""
        parts = [self.why] if self.why else []
        if self.best and self.label in ("blunder", "mistake", "inaccuracy"):
            parts.append(f"{self.best} was the move.")
        return " ".join(parts).strip()


def _hanging(board: chess.Board, colour: bool) -> list[tuple[str, str]]:
    """Pieces of `colour` that are attacked and not defended enough.

    Deliberately simple: a piece the opponent attacks, that is either undefended
    or defended only by something more valuable. That is the shape of nearly
    every amateur blunder, and it is checkable rather than felt.
    """
    loose: list[tuple[str, str]] = []
    for square, piece in board.piece_map().items():
        if piece.color != colour or piece.piece_type == chess.KING:
            continue
        attackers = board.attackers(not colour, square)
        if not attackers:
            continue
        defenders = board.attackers(colour, square)
        if not defenders:
            loose.append((PIECE_NAMES[piece.piece_type], chess.square_name(square)))
            continue
        cheapest_attacker = min(
            (VALUES.get(board.piece_at(a).piece_type, 9) for a in attackers), default=9
        )
        if cheapest_attacker < VALUES.get(piece.piece_type, 9):
            loose.append((PIECE_NAMES[piece.piece_type], chess.square_name(square)))
    return loose


def _describe_loss(before: chess.Board, after: chess.Board, reply: chess.Move | None) -> str:
    """What the opponent actually does about it.

    The refutation is the useful half. "You hung the knight" is a fact; "and
    Bxc6 takes it" is the thing that makes it obvious next time.
    """
    if reply is None:
        return ""
    if after.is_capture(reply):
        taken = after.piece_at(reply.to_square)
        # An en-passant capture has no piece on the target square.
        name = PIECE_NAMES[taken.piece_type] if taken else "pawn"
        # "wins the knight" rather than "takes the knight": the notation
        # already contains the capture, and read aloud "Qxg5" expands to
        # "Queen takes g five", which made the sentence say takes twice.
        return f"{after.san(reply)} wins the {name}"
    if after.gives_check(reply):
        return f"{after.san(reply)} is check"
    return f"{after.san(reply)} is strong"


def judge(board: chess.Board, move: chess.Move, *, depth: int = COMMENT_DEPTH) -> Verdict:
    """Look at a move the way somebody watching over your shoulder would.

    Both positions are evaluated from the mover's point of view, so the loss is
    a subtraction rather than a sign puzzle. The engine's own preference is
    what "better" means — not an opinion about style.
    """
    if move not in board.legal_moves:
        # python-chess will happily push an illegal move, and the position that
        # results is one no engine can parse — it dies, and every later call in
        # the session fails with a cancelled future rather than anything that
        # points back here. Cheaper to refuse.
        raise IllegalMove(f"{move.uci()} is not legal in this position")

    before_score, before_pv = evaluate(board, depth)
    best = board.san(before_pv[0]) if before_pv else ""
    played_san = board.san(move)

    after = board.copy()
    after.push(move)

    if after.is_checkmate():
        return Verdict(played_san, "checkmate", 0, why="That is mate.", notable=True)

    # After the move it is the opponent's turn, so their score is the negative
    # of ours. Flipping it back keeps everything in the mover's frame.
    opponent_score, opponent_pv = evaluate(after, depth)
    after_score = -opponent_score
    lost = max(0, before_score - after_score)

    reply = opponent_pv[0] if opponent_pv else None
    line = ""
    if opponent_pv:
        line = " ".join(after.variation_san(opponent_pv[:4]).split()[:8])

    if lost >= BLUNDER:
        label = "blunder"
    elif lost >= MISTAKE:
        label = "mistake"
    elif lost >= INACCURACY:
        label = "inaccuracy"
    elif before_pv and move == before_pv[0]:
        label = "best"
    else:
        label = "fine"

    verdict = Verdict(played_san, label, lost, best=best, line=line)

    if label in ("blunder", "mistake"):
        loose = _hanging(after, board.turn)
        refutation = _describe_loss(board, after, reply)
        if loose:
            piece, square = loose[0]
            verdict.why = f"That leaves the {piece} on {square} hanging"
            if refutation:
                verdict.why += f" — {refutation}."
            else:
                verdict.why += "."
        elif refutation:
            verdict.why = f"That runs into {refutation}."
        else:
            verdict.why = f"That gives up about {lost / 100:.1f} pawns."
        verdict.notable = True

    elif label == "inaccuracy":
        verdict.why = f"Slightly loose — about {lost / 100:.1f} of a pawn."
        verdict.notable = lost >= 70

    elif label == "best":
        verdict.why = "Best move."
        verdict.notable = True

    elif board.is_capture(move) or after.is_check():
        # Not remarkable in engine terms, but these are the moves a person
        # wants acknowledged, and silence after a capture reads as disapproval.
        verdict.why = "Good." if not after.is_check() else "Check."
        verdict.notable = False

    return verdict


def opening_name(board: chess.Board) -> str:
    """A rough name for the opening, from the first few moves.

    Deliberately shallow. A full ECO table is a megabyte to say "Italian Game"
    in the ten positions anybody recognises without one.
    """
    moves = [m.uci() for m in board.move_stack[:6]]
    openings = [
        (["e2e4", "e7e5", "g1f3", "b8c6", "f1c4"], "the Italian Game"),
        (["e2e4", "e7e5", "g1f3", "b8c6", "f1b5"], "the Ruy Lopez"),
        (["e2e4", "c7c5"], "the Sicilian"),
        (["e2e4", "e7e6"], "the French"),
        (["e2e4", "c7c6"], "the Caro-Kann"),
        (["d2d4", "d7d5", "c2c4"], "the Queen's Gambit"),
        (["d2d4", "g8f6", "c2c4", "g7g6"], "a King's Indian"),
        (["e2e4", "e7e5", "f2f4"], "the King's Gambit"),
        (["g1f3"], "a Réti"),
        (["c2c4"], "the English"),
    ]
    for prefix, name in sorted(openings, key=lambda p: -len(p[0])):
        if moves[: len(prefix)] == prefix:
            return name
    return ""
