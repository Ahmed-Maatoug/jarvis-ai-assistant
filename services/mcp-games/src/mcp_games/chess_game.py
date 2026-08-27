"""A game in progress, and the little that needs remembering between moves.

Kept on disk rather than in memory because the console, the voice loop and
Discord are three processes and a game is one thing. Closing a browser tab
should not lose the position.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import chess

GAMES = Path("data/games")


@dataclass(slots=True)
class Game:
    id: str = "current"
    fen: str = chess.STARTING_FEN
    moves: list[str] = field(default_factory=list)
    #: Which colour the human has. Jarvis takes the other.
    human: str = "white"
    level: int = 5
    started: str = ""
    #: What was said about each of the human's moves, so the game can be
    #: reviewed afterwards rather than only narrated at the time.
    notes: list[dict] = field(default_factory=list)

    @property
    def board(self) -> chess.Board:
        board = chess.Board()
        for uci in self.moves:
            try:
                board.push_uci(uci)
            except ValueError:
                break
        return board

    @property
    def human_is_white(self) -> bool:
        return self.human == "white"

    @property
    def humans_turn(self) -> bool:
        return self.board.turn == (chess.WHITE if self.human_is_white else chess.BLACK)

    def as_dict(self) -> dict:
        return {
            "id": self.id, "fen": self.board.fen(), "moves": self.moves,
            "human": self.human, "level": self.level, "started": self.started,
            "notes": self.notes,
        }


def path_for(game_id: str) -> Path:
    GAMES.mkdir(parents=True, exist_ok=True)
    safe = "".join(c for c in game_id if c.isalnum() or c in "-_") or "current"
    return GAMES / f"{safe}.json"


def save(game: Game) -> None:
    path_for(game.id).write_text(json.dumps(game.as_dict(), indent=2), encoding="utf-8")


def load(game_id: str = "current") -> Game | None:
    path = path_for(game_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    return Game(
        id=data.get("id", game_id),
        moves=list(data.get("moves", [])),
        human=data.get("human", "white"),
        level=int(data.get("level", 5)),
        started=data.get("started", ""),
        notes=list(data.get("notes", [])),
    )


def start(human: str = "white", level: int = 5, game_id: str = "current") -> Game:
    game = Game(
        id=game_id,
        human="white" if human.lower().startswith("w") else "black",
        level=max(1, min(10, level)),
        started=datetime.now(timezone.utc).isoformat(),
    )
    save(game)
    return game


def parse_move(board: chess.Board, text: str) -> chess.Move | None:
    """Accept a move however it was said.

    People type "e4", say "knight to f3", and paste "g1f3". All three are the
    same move and refusing two of them is a worse experience than the parsing
    is worth avoiding.
    """
    said = text.strip()
    if not said:
        return None
    # "e2-e4" is the same move as "e2e4", but " to " is left alone here: it is
    # a word boundary, and removing it turns "knight to f3" into "knightf3",
    # which no tokeniser downstream can recover.
    compact = said.replace("-", "")

    for attempt in (said, compact, compact.replace(" ", "")):
        try:
            return board.parse_san(attempt)
        except ValueError:
            pass
        try:
            move = chess.Move.from_uci(attempt.lower())
            if move in board.legal_moves:
                return move
        except ValueError:
            pass

    # "knight f3", "bishop takes c6" — strip the words and try again.
    words = {
        "knight": "N", "bishop": "B", "rook": "R", "queen": "Q", "king": "K",
        "pawn": "", "takes": "x", "capture": "x", "captures": "x", "check": "+",
        "castle": "O-O", "castles": "O-O", "kingside": "", "queenside": "-O",
    }
    tokens = [t for t in said.lower().split() if t != "to"]
    rebuilt = "".join(words.get(t, t) for t in tokens)
    try:
        return board.parse_san(rebuilt)
    except ValueError:
        return None


def outcome(board: chess.Board) -> str:
    """How the game ended, in the words a person would use."""
    if board.is_checkmate():
        return "black wins by checkmate" if board.turn == chess.WHITE else "white wins by checkmate"
    if board.is_stalemate():
        return "draw by stalemate"
    if board.is_insufficient_material():
        return "draw — not enough material to mate"
    if board.is_fifty_moves():
        return "draw by the fifty-move rule"
    if board.is_repetition():
        return "draw by repetition"
    return ""
