"""The rest of the catalogue: everything that is not chess.

Chess has its own router because it has its own engine. These five share one
search and one commentary, so they share one set of endpoints too -- the game
is a path parameter rather than five near-identical copies of the same file.

Every response says the same things in the same shape whatever is being played,
because the console draws all of them with one board. A game that needed a
special case here would need one there too.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException

from .. import logging as jlog

log = jlog.get(__name__)
router = APIRouter(prefix="/api/games/play")


def _parts(game: str):
    """The rules and the saved match, or a 404 that says which is missing."""
    from mcp_games import arena, catalogue

    title = catalogue.get(game)
    if title is None:
        raise HTTPException(status_code=404, detail=f"there is no game called {game!r}")
    return title, arena


def _outcome(rules: Any, state: Any, human_side: int) -> str:
    """How it ended, from the player's side of the table."""
    result = rules.winner(state)
    if result is None:
        return ""
    if result == 0:
        return "a draw"
    return "you win" if result == human_side else "Jarvis wins"


def _state(title: Any, match: Any) -> dict[str, Any]:
    """Everything the board needs to draw itself.

    Legal moves come down as squares rather than as notation, so the console
    can light up a destination without knowing how any particular game writes
    its moves down.
    """
    rules = title.rules
    state = match.state
    legal = rules.moves(state)

    return {
        "started": True,
        "game": match.game,
        "cells": list(state.cells),
        "rows": rules.rows,
        "cols": rules.cols,
        "input": title.input,
        "board": title.board,
        "sides": list(title.sides),
        "turn": "first" if rules.to_move(state) > 0 else "second",
        "human": match.human,
        "humans_turn": match.humans_turn,
        "level": match.level,
        "legal": [
            {
                "notation": rules.notation(move),
                "squares": rules.squares(state, move),
                # The raw move, handed straight back on the next request. The
                # browser never has to know how to write a triple jump down.
                "move": list(move) if isinstance(move, tuple) else move,
            }
            for move in legal
        ],
        "moves": [_notate(rules, m) for m in match.moves],
        "played": _recent(title, match),
        "outcome": _outcome(rules, state, match.human_side),
        "notes": match.notes,
    }


def _notate(rules: Any, stored: Any) -> str:
    move = tuple(stored) if isinstance(stored, list) else stored
    try:
        return rules.notation(move)
    except (KeyError, IndexError, TypeError):
        return str(stored)


def _recent(title: Any, match: Any) -> list[list[int]]:
    """The squares of the last two moves, for the board to animate.

    Two rather than one: a turn moves twice -- yours and the reply -- and a
    board that only knows the second animates the reply while your own move
    teleports.
    """
    from mcp_games import arena

    rules = title.rules
    if not match.moves:
        return []
    replay = arena.Match(id=match.id, game=match.game, human=match.human,
                         level=match.level, moves=match.moves[:-2])
    state = replay.state
    squares: list[list[int]] = []
    for stored in match.moves[-2:]:
        move = tuple(stored) if isinstance(stored, list) else stored
        try:
            if not rules.moves(state):
                state = rules.pass_turn(state)
            squares.append(rules.squares(state, move))
            state = rules.apply(state, move)
        except (ValueError, KeyError, IndexError, RuntimeError):
            break
    return squares


@router.get("/catalogue")
async def catalogue_listing() -> dict[str, Any]:
    from mcp_games import catalogue

    return {"titles": catalogue.listing()}


@router.get("/{game}")
async def show(game: str) -> dict[str, Any]:
    title, arena = _parts(game)
    match = arena.load(f"{game}-current")
    if match is None:
        return {"started": False, "game": game, **title.as_dict()}
    return _state(title, match)


@router.post("/{game}/new")
async def new(game: str, body: dict[str, Any]) -> dict[str, Any]:
    title, arena = _parts(game)
    match = arena.start(
        game,
        human=str(body.get("side") or "first"),
        level=int(body.get("level") or 5),
    )

    # If Jarvis has the first move, make it now rather than leaving the player
    # looking at an empty board wondering whose turn it is.
    if not match.humans_turn:
        move = await asyncio.to_thread(arena.reply, match)
        if move is not None:
            arena.play(match, move)
    arena.save(match)

    first, second = title.sides
    yours = first if match.human == "first" else second
    return {
        "said": f"New game of {title.name.title()}. You have {yours}, "
                f"I am playing at level {match.level}.",
        **_state(title, match),
    }


@router.post("/{game}/move")
async def move(game: str, body: dict[str, Any]) -> dict[str, Any]:
    """Play a move, judge it, and reply.

    The verdict comes back whether or not it is worth speaking; `notable`
    decides that. Sending it always means the board can show a quiet judgement
    in text without Jarvis saying every one out loud.
    """
    from mcp_games.verdict import judge

    title, arena = _parts(game)
    rules = title.rules
    match = arena.load(f"{game}-current")
    if match is None:
        raise HTTPException(status_code=404, detail="no game in progress")

    state = match.state
    if rules.winner(state) is not None:
        raise HTTPException(status_code=409, detail="that game is already over")
    if not match.humans_turn:
        raise HTTPException(status_code=409, detail="it is not your turn")

    wanted = _wanted(rules, state, body)
    if wanted is None:
        raise HTTPException(status_code=400, detail="that is not a legal move")

    verdict = await asyncio.to_thread(judge, rules, state, wanted)
    arena.play(match, wanted)

    said = f"You played {rules.speak(wanted)}"
    said += f" — {verdict.label}." if verdict.label != "fine" else "."
    if verdict.why and verdict.label != "best":
        said += f" {verdict.why}"
    if verdict.best_move is not None and verdict.label in ("blunder", "mistake", "inaccuracy"):
        said += f" {rules.speak(verdict.best_move)} was the move."

    # Jarvis answers in the same request. Two round trips would mean the board
    # sits showing a position that is already out of date.
    reply_move = None
    if rules.winner(match.state) is None:
        reply_move = await asyncio.to_thread(arena.reply, match)
        if reply_move is not None:
            arena.play(match, reply_move)
            said += f" I play {rules.speak(reply_move)}."

    ending = _outcome(rules, match.state, match.human_side)
    if ending:
        said += f" That is {ending}." if ending == "a draw" else f" {ending.capitalize()}."

    match.notes.append({
        "move": verdict.move, "label": verdict.label,
        "why": verdict.why, "lost": round(verdict.lost, 3),
        "best": verdict.best,
    })
    arena.save(match)

    log.info("arena.move", game=game, move=verdict.move, label=verdict.label,
             notable=verdict.notable)

    return {
        "said": said,
        "notation": verdict.move,
        "notable": verdict.notable,
        "verdict": {
            "move": verdict.move, "label": verdict.label, "why": verdict.why,
            "lost": round(verdict.lost, 3), "best": verdict.best,
        },
        "reply": rules.notation(reply_move) if reply_move is not None else "",
        **_state(title, match),
    }


def _wanted(rules: Any, state: Any, body: dict[str, Any]) -> Any:
    """Work out which legal move the request meant.

    Three ways in, because three things ask: the board sends back a move it was
    given, a typed command sends text, and voice sends words. All of them have
    to land on the same move or the game has two opinions about the position.
    """
    legal = rules.moves(state)

    raw = body.get("move")
    if raw is not None and not isinstance(raw, str):
        candidate = tuple(raw) if isinstance(raw, list) else raw
        if candidate in legal:
            return candidate

    text = str(body.get("move") or body.get("text") or "").strip()
    if text:
        parse = getattr(rules, "parse", None)
        if parse is not None:
            found = parse(state, text)
            if found is not None:
                return found
        for move in legal:
            if rules.notation(move).lower() == text.lower():
                return move

    # A from/to pair, which is what a drag on the board produces.
    start, end = body.get("from"), body.get("to")
    if start is not None and end is not None:
        matches = [
            m for m in legal
            if rules.squares(state, m)[:1] == [int(start)]
            and rules.squares(state, m)[-1:] == [int(end)]
        ]
        if len(matches) == 1:
            return matches[0]
    if end is not None and start is None:
        matches = [m for m in legal if rules.squares(state, m)[-1:] == [int(end)]]
        if len(matches) == 1:
            return matches[0]
    return None


@router.get("/{game}/hint")
async def hint(game: str) -> dict[str, Any]:
    """What to play, in words and as squares to light up.

    The squares are the useful half. A hint that only names a move leaves you
    hunting the board for it, which is most of the work it was meant to save.
    """
    from mcp_games.search import Search

    title, arena = _parts(game)
    rules = title.rules
    match = arena.load(f"{game}-current")
    if match is None:
        raise HTTPException(status_code=404, detail="no game in progress")

    state = match.state
    if rules.winner(state) is not None:
        return {"said": "The game is over.", "squares": []}

    depth = getattr(rules, "comment_depth", 4)
    _, line, _ = await asyncio.to_thread(Search(rules, budget=2.0).at_depth, state, depth)
    if not line:
        return {"said": "Nothing to suggest here.", "squares": []}

    said = f"I would play {rules.speak(line[0])}."
    if len(line) > 1:
        said += " Then " + ", then ".join(rules.speak(m) for m in line[1:3]) + "."
    return {
        "said": said,
        "notation": rules.notation(line[0]),
        "squares": rules.squares(state, line[0]),
    }


@router.get("/{game}/review")
async def review(game: str) -> dict[str, Any]:
    title, arena = _parts(game)
    match = arena.load(f"{game}-current")
    if match is None:
        raise HTTPException(status_code=404, detail="no game in progress")

    counts: dict[str, int] = {}
    for note in match.notes:
        counts[note.get("label", "fine")] = counts.get(note.get("label", "fine"), 0) + 1
    worst = [n for n in match.notes if n.get("label") in ("blunder", "mistake")]

    parts = [f"{len(match.notes)} of your moves judged."]
    for label in ("best", "fine", "inaccuracy", "mistake", "blunder"):
        if counts.get(label):
            parts.append(f"{counts[label]} {label}.")
    if worst:
        first = worst[0]
        parts.append(f"The one that cost most was {first['move']} — {first.get('why', '')}")

    return {"said": " ".join(parts), "notes": match.notes, "counts": counts}
