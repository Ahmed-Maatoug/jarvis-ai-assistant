"""Judging a move in a game that is not chess.

Chess measures mistakes in centipawns because a pawn is a real, shared unit.
Nothing else here has one. A hundred points means a piece in checkers, most of
a corner in Reversi, and almost nothing in Gomoku, so a fixed threshold in raw
score would call the same severity of error a blunder in one game and fine in
another.

So the score is converted to a winning chance first, and the verdict is how
much of that chance the move threw away. That is a unit every game shares, it
is what a player actually cares about, and it is the same measure chess sites
now use for accuracy. Each game only has to say how many points count as a
decisive lead -- its `scale` -- and the rest is common.

Nothing here decides a move was bad without having searched both positions.
An assistant that confidently miscalls a good move is worse than one that says
nothing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from .search import WIN, Search

#: Winning chance thrown away, and what to call it. Chosen to line up with what
#: the same words mean in chess, so a player who knows one scale knows both.
BLUNDER = 0.25
MISTAKE = 0.12
INACCURACY = 0.06


@dataclass(slots=True)
class Verdict:
    move: str
    label: str
    #: Winning chance given up, 0 to 1. Kept alongside the label because the
    #: label is a bucket and the number is what it was bucketed from.
    lost: float
    best: str = ""
    #: The better move itself, not just its notation. Speech needs the move to
    #: say it in words, and re-deriving it from the text would mean parsing
    #: notation that was produced for reading.
    best_move: Any = None
    why: str = ""
    line: str = ""
    #: Whether this is worth interrupting for. Commentary on every move becomes
    #: wallpaper, and wallpaper is not read.
    notable: bool = False

    @property
    def spoken(self) -> str:
        parts = [self.why] if self.why else []
        if self.best and self.label in ("blunder", "mistake", "inaccuracy"):
            parts.append(f"{self.best} was the move.")
        return " ".join(parts).strip()


def winning_chance(score: int, scale: int) -> float:
    """A score as a probability of winning, from the mover's point of view.

    A logistic curve, because the relationship is not linear anywhere that
    matters: the difference between level and a small edge is worth far more
    than the difference between winning and winning by more, and a threshold
    in raw score punishes the second as though it were the first.
    """
    if score > WIN - 10_000:
        return 1.0
    if score < -(WIN - 10_000):
        return 0.0
    return 1.0 / (1.0 + math.exp(-score / max(1, scale)))


def judge(rules: Any, state: Any, move: Any, *, budget: float = 2.0) -> Verdict:
    """Look at a move the way somebody watching over your shoulder would.

    Both positions are searched from the mover's point of view, so the loss is
    a subtraction rather than a sign puzzle -- the same convention the chess
    commentary uses, for the same reason.

    Both are also searched to the *same depth*, which matters more than it
    sounds. Comparing a depth-five score with a depth-four one measures the
    difference in thinking rather than the difference the move made, and it
    reliably reports best moves as blunders.
    """
    legal = rules.moves(state)
    if move not in legal:
        raise ValueError(f"{rules.notation(move)} is not legal in this position")

    scale = getattr(rules, "scale", 100)
    depth = getattr(rules, "comment_depth", 4)
    played = rules.notation(move)
    after = rules.apply(state, move)

    result = rules.winner(after)
    if result is not None and result != 0:
        mover_won = result == rules.to_move(state)
        if mover_won:
            return Verdict(played, "win", 0.0, why="That is the game.", notable=True)

    # The position after the move is searched one ply shallower, so that both
    # numbers describe the board as it was before the move, looked at the same
    # distance ahead. Searching both to the same depth quietly looks one move
    # further down one of the two branches, which biases every verdict in the
    # same direction and is invisible until the labels stop making sense.
    before_score, before_line, before_depth = Search(rules, budget=budget).at_depth(state, depth)
    opponent_score, opponent_line, after_depth = Search(rules, budget=budget).at_depth(
        after, max(1, before_depth - 1)
    )

    if after_depth != before_depth - 1 and after_depth > 0:
        # The reply search came back shallower than asked. Bring the first one
        # down to match rather than subtracting two different questions.
        before_score, before_line, before_depth = Search(rules, budget=budget * 2).at_depth(
            state, after_depth + 1
        )

    best_move = before_line[0] if before_line else None
    best_text = rules.notation(best_move) if best_move is not None else ""
    after_score = -opponent_score

    before_chance = winning_chance(before_score, scale)
    after_chance = winning_chance(after_score, scale)
    lost = max(0.0, before_chance - after_chance)

    line = ""
    if opponent_line:
        line = " ".join(rules.notation(m) for m in opponent_line[:4])

    if lost >= BLUNDER:
        label = "blunder"
    elif lost >= MISTAKE:
        label = "mistake"
    elif lost >= INACCURACY:
        label = "inaccuracy"
    elif best_move is not None and move == best_move:
        label = "best"
    else:
        label = "fine"

    verdict = Verdict(played, label, lost, best=best_text, best_move=best_move, line=line)

    if label in ("blunder", "mistake"):
        # The game gets first say, because it can point at the actual board --
        # which piece can be jumped, which column completes four. A percentage
        # is a fallback for when it has nothing specific to offer.
        why = ""
        describe = getattr(rules, "describe", None)
        if describe is not None:
            why = describe(state, move, after) or ""
        verdict.why = (
            f"{why}." if why and not why.endswith(".")
            else why or f"That gives up about {round(lost * 100)}% of the position."
        )
        verdict.notable = True

    elif label == "inaccuracy":
        why = ""
        describe = getattr(rules, "describe", None)
        if describe is not None:
            why = describe(state, move, after) or ""
        verdict.why = f"{why}." if why else "Slightly loose."
        verdict.notable = lost >= 0.09

    elif label == "best":
        verdict.why = "Best move."
        verdict.notable = True

    return verdict
