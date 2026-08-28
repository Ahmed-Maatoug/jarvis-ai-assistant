"""The games console talks to.

The board lives in one place — mcp-games — and every surface reads it from
there. Clicking a piece and saying "knight to f3" go down the same route and
produce the same commentary, which is the only way the two can stay in step.

The console does not judge moves itself. It sends what was played and renders
what comes back, so there is exactly one opinion about whether a move was a
blunder and it belongs to the engine.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException

from .. import logging as jlog

log = jlog.get(__name__)
router = APIRouter(prefix="/api/games")


def _chess():
    from mcp_games import chess_game as G

    return G


def _state(game) -> dict[str, Any]:
    """Everything the board needs to draw itself."""
    import chess

    from mcp_games import chess_game as G

    board = game.board
    return {
        "fen": board.fen(),
        "moves": game.moves,
        "human": game.human,
        "level": game.level,
        "turn": "white" if board.turn == chess.WHITE else "black",
        "humans_turn": game.humans_turn,
        "check": board.is_check(),
        "outcome": G.outcome(board),
        "notes": game.notes,
        # Legal moves as from/to pairs, so the board can light up squares
        # without shipping a chess engine to the browser.
        "legal": [
            {"from": chess.square_name(m.from_square), "to": chess.square_name(m.to_square)}
            for m in board.legal_moves
        ],
        "last": game.moves[-1] if game.moves else "",
        # Both halves of the exchange. One turn moves twice — yours and the
        # reply — and a board that only knows the second one animates the reply
        # while your own move teleports.
        "played": game.moves[-2:],
    }


@router.get("/chess")
async def chess_state() -> dict[str, Any]:
    game = _chess().load()
    if game is None:
        return {"started": False}
    return {"started": True, **_state(game)}


@router.post("/chess/new")
async def new_chess(body: dict[str, Any]) -> dict[str, Any]:
    from mcp_games.server import call_tool

    result = await call_tool("new_chess_game", {
        "colour": str(body.get("colour") or "white"),
        "level": int(body.get("level") or 5),
    })
    text = "\n".join(b.text for b in result if getattr(b, "text", ""))
    game = _chess().load()
    if game is None:
        raise HTTPException(status_code=500, detail="could not start a game")
    return {"started": True, "said": text.splitlines()[0] if text else "", **_state(game)}


@router.post("/chess/move")
async def play(body: dict[str, Any]) -> dict[str, Any]:
    """Play a move and return the position plus what was said about it.

    The commentary comes back whether or not it is worth speaking; `notable`
    decides that. Sending it always means the board can show a quiet verdict in
    text without Jarvis having to say every one out loud.
    """
    from mcp_games.server import call_tool

    move = str(body.get("move") or "").strip()
    if not move:
        raise HTTPException(status_code=400, detail="no move given")

    result = await call_tool("play_move", {"move": move})
    text = "\n".join(b.text for b in result if getattr(b, "text", ""))
    notable = "[notable: yes]" in text
    said = "\n".join(
        line for line in text.splitlines()
        if line.strip() and not line.startswith("[notable") and not _is_diagram(line)
    )

    game = _chess().load()
    if game is None:
        raise HTTPException(status_code=500, detail="the game vanished mid-move")

    verdict = game.notes[-1] if game.notes else {}
    log.info("chess.move", move=move, label=verdict.get("label", ""), notable=notable)

    # Two versions of the same sentence. The written one keeps the notation,
    # which is what a move list is for; the spoken one expands it, because
    # "Qxc5" read aloud is "kyoo ex see five" and teaches nobody anything.
    from mcp_games.speech import spoken as say_aloud

    return {
        # Both readable. The move list beside the panel keeps the compact
        # notation, so a player sees "Knight to f3" next to "Nf3" on the same
        # move and picks the mapping up without being taught it.
        "said": say_aloud(said),
        "spoken": say_aloud(said),
        "notation": said,
        "notable": notable,
        "verdict": verdict,
        **_state(game),
    }


def _is_diagram(line: str) -> bool:
    """Whether a line is part of the text board rather than something said."""
    return any(ch in line for ch in "♔♕♖♗♘♙♚♛♜♝♞♟·")


@router.get("/chess/hint")
async def hint() -> dict[str, Any]:
    """What to play, in words and as two squares.

    The squares are the useful half. A hint that only says "I would play Nf3"
    leaves you hunting the board for which knight, which is most of the work
    it was meant to save.
    """
    import chess

    from mcp_games import engine as E
    from mcp_games.speech import spoken as say_aloud

    game = _chess().load()
    if game is None:
        raise HTTPException(status_code=404, detail="no game in progress")

    board = game.board
    if board.is_game_over():
        return {"said": "The game is over.", "spoken": "The game is over."}

    _, pv = await asyncio.to_thread(E.evaluate, board)
    if not pv:
        return {"said": "Nothing to suggest here.", "spoken": "Nothing to suggest here."}

    best = pv[0]
    said = f"I would play {board.san(best)}. The line runs {board.variation_san(pv[:4])}."
    return {
        "said": say_aloud(said),
        "spoken": say_aloud(said),
        "from": chess.square_name(best.from_square),
        "to": chess.square_name(best.to_square),
    }


@router.get("/chess/review")
async def review() -> dict[str, Any]:
    from mcp_games.server import call_tool

    result = await call_tool("review_game", {})
    game = _chess().load()
    return {
        "said": "\n".join(b.text for b in result if getattr(b, "text", "")),
        "notes": game.notes if game else [],
    }
