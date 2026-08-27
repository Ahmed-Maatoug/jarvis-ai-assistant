"""mcp-games — playing something with Jarvis rather than alongside him.

Chess first, because it is the game where commentary can be checked. The board
is small, the legal moves are exact, and an engine gives ground truth — so
"that hangs your knight" is verifiable rather than plausible. An assistant that
confidently miscalls a good move teaches the wrong thing, and most domains
offer no way to catch it. This one does.

Commentary is deliberately not on every move. A remark after each one becomes
wallpaper and stops being read. Blunders, mistakes and genuinely best moves get
spoken; the ordinary middle is left alone, which is what someone watching over
your shoulder actually does.
"""

from __future__ import annotations

import asyncio

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from . import chess_game as G
from . import commentary as C
from . import engine as E

app = Server("mcp-games")


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="new_chess_game",
            description=(
                "Start a game of chess against Ahmed.\n\n"
                "Level 1 to 10: 1 is a beginner making real beginner moves, 10 is the "
                "engine at full strength. Around 4 or 5 is a game most people enjoy."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "colour": {"type": "string", "enum": ["white", "black"]},
                    "level": {"type": "integer", "description": "1-10, default 5."},
                },
            },
        ),
        Tool(
            name="play_move",
            description=(
                "Play Ahmed's move, judge it, and reply with Jarvis's own.\n\n"
                "Accepts a move however it was said — 'e4', 'knight to f3', 'g1f3'. "
                "Returns what the move was worth and, when it was bad, which piece is "
                "now loose and what the opponent does about it.\n\n"
                "Say the commentary out loud when it comes back marked notable. When "
                "it is not, stay quiet: remarking on every move is how commentary "
                "stops being listened to."
            ),
            inputSchema={
                "type": "object",
                "properties": {"move": {"type": "string"}},
                "required": ["move"],
            },
        ),
        Tool(
            name="chess_board",
            description="The position right now, as a diagram and a move list.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="review_game",
            description=(
                "Go back over the game and say where it was decided.\n\n"
                "Every judged move in order, so the pattern shows — three hung "
                "knights is a different lesson from one bad endgame."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="hint",
            description=(
                "What Jarvis would play in this position, and why. Ask before "
                "moving, not after."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="games_status",
            description="Whether the engine is available and what is in progress.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


def _diagram(board) -> str:
    """The board as text, from the human's side.

    Unicode pieces: a diagram somebody has to decode from letters is one they
    will not look at.
    """
    return str(board.unicode(invert_color=True, empty_square="·"))


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "games_status":
        lines = [
            "Engine: Stockfish ready." if E.available()
            else f"Engine: NOT INSTALLED. Expected under {E.ENGINES.resolve()}.",
        ]
        game = G.load()
        if game and game.moves:
            board = game.board
            lines.append(
                f"Game in progress: {len(game.moves)} moves played, "
                f"Ahmed has {game.human}, level {game.level}."
            )
            lines.append(f"{'Ahmed' if game.humans_turn else 'Jarvis'} to move.")
        else:
            lines.append("No game in progress.")
        return [TextContent(type="text", text="\n".join(lines))]

    if not E.available():
        return [TextContent(
            type="text",
            text=(
                "There is no chess engine installed, and without one any comment on "
                "a move would be invention rather than analysis. Stockfish belongs "
                f"under {E.ENGINES.resolve()}."
            ),
        )]

    if name == "new_chess_game":
        game = G.start(
            human=str(arguments.get("colour") or "white"),
            level=int(arguments.get("level") or 5),
        )
        lines = [f"New game. You have {game.human}, I am playing at level {game.level}."]

        if not game.humans_turn:
            # Jarvis has white, so he opens.
            board = game.board
            move = await asyncio.to_thread(E.move_for_level, board, game.level)
            if move:
                lines.append(f"I open with {board.san(move)}.")
                game.moves.append(move.uci())
                G.save(game)
        lines.append("")
        lines.append(_diagram(game.board))
        return [TextContent(type="text", text="\n".join(lines))]

    game = G.load()
    if game is None:
        return [TextContent(type="text", text="No game in progress. Start one first.")]
    board = game.board

    if name == "chess_board":
        lines = [_diagram(board), ""]
        if game.moves:
            lines.append("Moves: " + G.chess.Board().variation_san(
                [G.chess.Move.from_uci(m) for m in game.moves]
            ))
        lines.append(f"{'Ahmed' if game.humans_turn else 'Jarvis'} to move.")
        if result := G.outcome(board):
            lines.append(f"Game over — {result}.")
        return [TextContent(type="text", text="\n".join(lines))]

    if name == "hint":
        score, pv = await asyncio.to_thread(E.evaluate, board)
        if not pv:
            return [TextContent(type="text", text="Nothing to suggest — the game is over.")]
        return [TextContent(
            type="text",
            text=(
                f"I would play {board.san(pv[0])}. "
                f"The line runs {board.variation_san(pv[:4])}."
            ),
        )]

    if name == "review_game":
        if not game.notes:
            return [TextContent(type="text", text="Nothing judged yet — play some moves.")]
        lines = [f"{len(game.notes)} of your moves, in order:"]
        for note in game.notes:
            mark = {"blunder": "??", "mistake": "?", "inaccuracy": "?!", "best": "!"}.get(
                note.get("label", ""), ""
            )
            lines.append(f"  {note.get('move','?')}{mark:<3} {note.get('why','')}")
        worst = max(game.notes, key=lambda n: n.get("lost", 0), default=None)
        if worst and worst.get("lost", 0) >= C.MISTAKE:
            lines.extend(["", f"The game turned on {worst['move']}. {worst.get('why','')}"])
        return [TextContent(type="text", text="\n".join(lines))]

    if name == "play_move":
        if result := G.outcome(board):
            return [TextContent(type="text", text=f"The game is already over — {result}.")]
        if not game.humans_turn:
            return [TextContent(type="text", text="It is my move, not yours.")]

        move = G.parse_move(board, str(arguments["move"]))
        if move is None:
            return [TextContent(
                type="text",
                text=(
                    f"{arguments['move']!r} is not a legal move here. "
                    f"Legal ones include: "
                    + ", ".join(board.san(m) for m in list(board.legal_moves)[:8])
                ),
            )]

        try:
            verdict = await asyncio.to_thread(C.judge, board, move)
        except C.IllegalMove:
            return [TextContent(
                type="text",
                text=f"{arguments['move']!r} cannot be played in this position.",
            )]
        game.moves.append(move.uci())
        game.notes.append({
            "move": verdict.move, "label": verdict.label,
            "lost": verdict.lost, "why": verdict.why, "best": verdict.best,
        })

        lines = [f"You played {verdict.move} — {verdict.label}."]
        if verdict.spoken:
            lines.append(verdict.spoken)

        board = game.board
        if result := G.outcome(board):
            G.save(game)
            lines.extend(["", _diagram(board), f"Game over — {result}."])
            return [TextContent(type="text", text="\n".join(lines))]

        reply = await asyncio.to_thread(E.move_for_level, board, game.level)
        if reply is not None:
            lines.append(f"I play {board.san(reply)}.")
            game.moves.append(reply.uci())
            board = game.board

        G.save(game)
        lines.extend(["", _diagram(board)])
        if result := G.outcome(board):
            lines.append(f"Game over — {result}.")
        if opening := C.opening_name(board):
            if len(game.moves) <= 8:
                lines.append(f"This is {opening}.")

        # The orchestrator uses this to decide whether to speak.
        lines.append("")
        lines.append(f"[notable: {'yes' if verdict.notable else 'no'}]")
        return [TextContent(type="text", text="\n".join(lines))]

    return [TextContent(type="text", text=f"[unknown tool: {name}]")]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    try:
        asyncio.run(_amain())
    finally:
        E.stop()


if __name__ == "__main__":
    main()
