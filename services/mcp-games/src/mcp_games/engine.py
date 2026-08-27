"""The chess engine, and keeping exactly one of it alive.

Stockfish is a subprocess that takes about a second to start and holds a
hash table worth keeping warm. Starting one per move would make a game feel
like dialup, and starting several would quietly fight over the same cores.

Everything here is about being right rather than fast. A commentator who says
a good move was a blunder is worse than one who says nothing, so no judgement
is made without the engine having actually looked.
"""

from __future__ import annotations

import concurrent.futures
import threading
from pathlib import Path

import chess
import chess.engine

ENGINES = Path("data/engines")

#: Depth for the running commentary. Deep enough that tactics inside three or
#: four moves are seen, shallow enough to answer between one move and the next.
COMMENT_DEPTH = 14

#: Depth for Jarvis's own move. Higher than the commentary because playing
#: badly and then explaining well is a strange combination to sit opposite.
PLAY_DEPTH = 16

_engine: chess.engine.SimpleEngine | None = None
_lock = threading.Lock()


class EngineMissing(RuntimeError):
    """No Stockfish binary on disk."""


def binary() -> Path | None:
    if not ENGINES.is_dir():
        return None
    return next(iter(sorted(ENGINES.rglob("stockfish*.exe"))), None) or next(
        iter(sorted(ENGINES.rglob("stockfish"))), None
    )


def available() -> bool:
    return binary() is not None


def get() -> chess.engine.SimpleEngine:
    """The one engine process, started on first use.

    Guarded by a lock: two moves arriving together would otherwise each start
    their own Stockfish and leave one of them orphaned.
    """
    global _engine
    with _lock:
        if _engine is None:
            exe = binary()
            if exe is None:
                raise EngineMissing(
                    f"No Stockfish in {ENGINES.resolve()}. Without it there is no "
                    "ground truth, and commentary would be invention."
                )
            _engine = chess.engine.SimpleEngine.popen_uci(str(exe))
            # One thread and a small hash: this shares a laptop with Whisper and
            # a browser, and a chess engine that eats the machine to comment on
            # a friendly game has its priorities wrong.
            _engine.configure({"Threads": 2, "Hash": 128})
    return _engine


def stop() -> None:
    global _engine
    with _lock:
        if _engine is not None:
            try:
                _engine.quit()
            except Exception:  # noqa: BLE001
                pass
            _engine = None


def _restart() -> chess.engine.SimpleEngine:
    """Bring the engine back after it has died.

    A crashed Stockfish does not report itself: every later call raises a
    cancelled future, from a stack that points at the analysis rather than at
    whatever killed it. Restarting turns a dead session into one slow move.
    """
    stop()
    return get()


def evaluate(board: chess.Board, depth: int = COMMENT_DEPTH) -> tuple[int, list[chess.Move]]:
    """Score in centipawns from the side-to-move's view, and the best line.

    Mate is returned as a large finite number rather than infinity, so callers
    can do arithmetic on it without special-casing every subtraction. The sign
    convention is deliberate: "good for whoever is about to move" makes the
    before-and-after comparison a plain subtraction instead of a sign puzzle.
    """
    try:
        info = get().analyse(board, chess.engine.Limit(depth=depth))
    except (
        chess.engine.EngineError,
        chess.engine.EngineTerminatedError,
        concurrent.futures.CancelledError,
    ):
        # A dead Stockfish reports itself as a cancelled future from a stack
        # that points at the analysis rather than at whatever killed it. One
        # retry on a fresh process turns a dead session into one slow move.
        info = _restart().analyse(board, chess.engine.Limit(depth=depth))
    score = info["score"].relative
    if score.is_mate():
        mate_in = score.mate() or 0
        centipawns = 100_000 - abs(mate_in) * 1000
        return (centipawns if mate_in > 0 else -centipawns), list(info.get("pv", []))
    return score.score() or 0, list(info.get("pv", []))


def best_move(board: chess.Board, depth: int = PLAY_DEPTH) -> chess.Move | None:
    result = get().play(board, chess.engine.Limit(depth=depth))
    return result.move


def move_for_level(board: chess.Board, level: int) -> chess.Move | None:
    """A move at roughly the strength asked for.

    Level is 1 to 10. Stockfish's own Skill Level does this properly — it plays
    humanly bad moves rather than randomly bad ones, which matters when the
    point is a game somebody enjoys rather than a demonstration of losing.
    """
    engine = get()
    level = max(1, min(10, level))
    if level >= 10:
        return best_move(board)

    skill = int((level - 1) * (20 / 9))  # 1..10 -> 0..20
    engine.configure({"Skill Level": skill})
    try:
        limit = chess.engine.Limit(depth=max(4, level + 2), time=0.5)
        return engine.play(board, limit).move
    finally:
        engine.configure({"Skill Level": 20})
