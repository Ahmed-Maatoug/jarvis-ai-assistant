"""A game in progress, for everything that is not chess.

Kept on disk for the same reason chess is: the console, the voice loop and
Discord are three processes and a game is one thing. Closing a browser tab
should not lose the position.

Moves are stored rather than the board. A board can be reconstructed from the
moves but not the other way round, and the move list is what a review needs --
"you lost it on move fourteen" requires knowing there was a move fourteen.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import catalogue
from .search import Search

GAMES = Path("data/games")

#: How long the engine may think, by level. The curve is deliberately steep at
#: the bottom: the difference between level one and level three should be
#: obvious, while nine and ten are both "as well as it can".
BUDGET = {
    1: 0.02, 2: 0.05, 3: 0.10, 4: 0.20, 5: 0.35,
    6: 0.60, 7: 0.90, 8: 1.30, 9: 1.80, 10: 2.50,
}

#: How far down the ranked move list a level is willing to play. A weaker
#: opponent is one that misses the best move, not one that plays at random --
#: random is not easier, it is erratic, and there is nothing to learn from an
#: opponent who hangs a piece and then finds a mate.
SLOPPINESS = {
    1: 6, 2: 5, 3: 4, 4: 3, 5: 2,
    6: 2, 7: 1, 8: 1, 9: 0, 10: 0,
}


@dataclass(slots=True)
class Match:
    id: str = "current"
    game: str = "checkers"
    #: Raw moves, as the rules produce them. Ints for most games, a tuple of
    #: squares for checkers; JSON turns tuples into lists, so loading converts
    #: them back or nothing will compare equal to a legal move.
    moves: list[Any] = field(default_factory=list)
    #: Which side the human has: "first" moves first.
    human: str = "first"
    level: int = 5
    started: str = ""
    notes: list[dict] = field(default_factory=list)

    @property
    def rules(self) -> Any:
        return catalogue.rules_for(self.game)

    @property
    def state(self) -> Any:
        """Replay the moves onto a fresh board.

        Illegal moves stop the replay rather than raising. A save file that has
        drifted should give a playable position with a truncated history, not
        an error that makes the game impossible to open and delete.
        """
        rules = self.rules
        state = rules.start()
        for move in self.moves:
            if rules.winner(state) is not None:
                break
            if not rules.moves(state):
                # A side with no move passes, and the stored list has no entry
                # for that -- a pass is not something the player did.
                state = rules.pass_turn(state)
            try:
                state = rules.apply(state, _restore(move))
            except (ValueError, KeyError, IndexError):
                break
        return state

    @property
    def human_side(self) -> int:
        return 1 if self.human == "first" else -1

    @property
    def humans_turn(self) -> bool:
        return self.rules.to_move(self.state) == self.human_side

    def as_dict(self) -> dict:
        return {
            "id": self.id, "game": self.game, "moves": self.moves,
            "human": self.human, "level": self.level, "started": self.started,
            "notes": self.notes,
        }


def _restore(move: Any) -> Any:
    """JSON gives back a list where the rules expect a tuple.

    Checkers moves are tuples of squares and are compared against the legal
    move list by equality, so a list here silently makes every move illegal.
    """
    return tuple(move) if isinstance(move, list) else move


def _storable(move: Any) -> Any:
    return list(move) if isinstance(move, tuple) else move


def path_for(match_id: str) -> Path:
    GAMES.mkdir(parents=True, exist_ok=True)
    safe = "".join(c for c in match_id if c.isalnum() or c in "-_") or "current"
    return GAMES / f"{safe}.json"


def save(match: Match) -> None:
    path_for(match.id).write_text(json.dumps(match.as_dict(), indent=2), encoding="utf-8")


def load(match_id: str) -> Match | None:
    path = path_for(match_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if not data.get("game") or catalogue.get(data["game"]) is None:
        return None
    return Match(
        id=data.get("id", match_id),
        game=data["game"],
        moves=list(data.get("moves", [])),
        human=data.get("human", "first"),
        level=int(data.get("level", 5)),
        started=data.get("started", ""),
        notes=list(data.get("notes", [])),
    )


def start(game: str, human: str = "first", level: int = 5) -> Match:
    if catalogue.get(game) is None:
        raise ValueError(f"there is no game called {game!r}")
    match = Match(
        id=f"{game}-current",
        game=game,
        human="first" if str(human).lower().startswith(("f", "1", "b")) else "second",
        level=max(1, min(10, int(level))),
        started=datetime.now(timezone.utc).isoformat(),
    )
    save(match)
    return match


def play(match: Match, move: Any) -> None:
    match.moves.append(_storable(move))


def reply(match: Match) -> Any | None:
    """Jarvis's move, at roughly the strength asked for.

    The level picks how far down the ranked list to go rather than how deep to
    search, because a shallow search is not a weaker player in a useful sense:
    it is one that plays well until it suddenly does not. Choosing the third
    best move is the mistake a human makes.
    """
    rules = match.rules
    state = match.state
    if rules.winner(state) is not None:
        return None
    legal = rules.moves(state)
    if not legal:
        return None

    level = max(1, min(10, match.level))
    budget = BUDGET[level]
    spread = SLOPPINESS[level]

    if spread == 0:
        _, line = Search(rules, budget=budget).run(state)
        return line[0] if line else legal[0]

    ranked = Search(rules, budget=budget).rank(state, depth=2 + level // 3)
    if not ranked:
        return random.choice(legal)

    # Never throw away a win or ignore a loss, whatever the level. An opponent
    # that declines a mate in one is not weak, it is broken, and it teaches the
    # player that the game does not work.
    top_move, top_score = ranked[0]
    if abs(top_score) > 900_000:
        return top_move

    window = ranked[: spread + 1]
    return random.choice(window)[0]
