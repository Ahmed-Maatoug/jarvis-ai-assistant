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
            name="list_games",
            description=(
                "Everything Jarvis can play besides chess, and what each one is "
                "like. Use this when Ahmed asks what games there are."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="new_game",
            description=(
                "Start a game other than chess: checkers, reversi, connect4, "
                "gomoku or tictactoe.\n\n"
                "Level 1 to 10, the same scale as chess. A low level misses the "
                "best move rather than playing at random, which is what a weaker "
                "human actually does."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "game": {
                        "type": "string",
                        "description": "checkers, reversi, connect4, gomoku or tictactoe.",
                    },
                    "side": {"type": "string", "enum": ["first", "second"]},
                    "level": {"type": "integer", "description": "1-10, default 5."},
                },
                "required": ["game"],
            },
        ),
        Tool(
            name="game_move",
            description=(
                "Play a move in a game other than chess, and hear what it was "
                "worth. Accepts however it was said: 'column 4', '11 to 15', "
                "'d3', 'the centre'.\n\n"
                "Say the commentary out loud when it comes back marked notable, "
                "and stay quiet when it does not."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "move": {"type": "string"},
                    "game": {
                        "type": "string",
                        "description": "Only needed when more than one game is in progress.",
                    },
                },
                "required": ["move"],
            },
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


def _in_progress() -> list:
    """Saved games from the rest of the catalogue, newest first."""
    from . import arena, catalogue

    found = []
    for title in catalogue.TITLES:
        match = arena.load(f"{title.id}-current")
        if match is not None:
            found.append((title, match))
    return sorted(found, key=lambda pair: pair[1].started, reverse=True)


async def _arena_tool(name: str, arguments: dict) -> list[TextContent] | None:
    """The games that do not need Stockfish.

    Handled before the engine check below, because a missing chess engine is
    no reason to refuse a game of Connect Four. Returns None for anything it
    does not recognise, so the chess tools carry on untouched.
    """
    from . import arena, catalogue
    from .verdict import judge

    if name == "list_games":
        lines = ["Besides chess, Jarvis plays:"]
        for title in catalogue.TITLES:
            lines.append(f"  {title.name.title()} ({title.id}) — {title.blurb} [{title.length}]")
        return [TextContent(type="text", text="\n".join(lines))]

    if name == "new_game":
        wanted = str(arguments.get("game", "")).strip().lower()
        title = catalogue.get(wanted)
        if title is None:
            names = ", ".join(t.id for t in catalogue.TITLES)
            return [TextContent(
                type="text",
                text=f"There is no game called {wanted!r}. There is: {names}.",
            )]
        match = arena.start(
            wanted,
            human=str(arguments.get("side") or "first"),
            level=int(arguments.get("level") or 5),
        )
        lines = []
        if not match.humans_turn:
            move = await asyncio.to_thread(arena.reply, match)
            if move is not None:
                arena.play(match, move)
                lines.append(f"I open with {title.rules.speak(move)}.")
        arena.save(match)
        first, second = title.sides
        yours = first if match.human == "first" else second
        return [TextContent(type="text", text=" ".join([
            f"New game of {title.name.title()}. Ahmed has {yours}, level {match.level}.",
            *lines,
        ]))]

    if name == "game_move":
        wanted = str(arguments.get("game", "")).strip().lower()
        games = _in_progress()
        if wanted:
            games = [pair for pair in games if pair[0].id == wanted]
        if not games:
            return [TextContent(type="text", text="No game in progress. Start one first.")]

        title, match = games[0]
        rules = title.rules
        state = match.state

        if rules.winner(state) is not None:
            return [TextContent(type="text", text="That game is already over.")]
        if not match.humans_turn:
            return [TextContent(type="text", text="It is my turn, not Ahmed's.")]

        said = str(arguments.get("move", ""))
        move = rules.parse(state, said) if hasattr(rules, "parse") else None
        if move is None:
            for candidate in rules.moves(state):
                if rules.notation(candidate).lower() == said.strip().lower():
                    move = candidate
                    break
        if move is None:
            legal = ", ".join(rules.notation(m) for m in rules.moves(state)[:8])
            return [TextContent(
                type="text",
                text=f"{said!r} is not legal there. Legal moves include: {legal}.",
            )]

        verdict = await asyncio.to_thread(judge, rules, state, move)
        arena.play(match, move)
        lines = [f"Ahmed played {rules.speak(move)} — {verdict.label}."]
        if verdict.spoken:
            lines.append(verdict.spoken)

        if rules.winner(match.state) is None:
            answer = await asyncio.to_thread(arena.reply, match)
            if answer is not None:
                arena.play(match, answer)
                lines.append(f"I play {rules.speak(answer)}.")

        result = rules.winner(match.state)
        if result is not None:
            lines.append(
                "A draw." if result == 0
                else ("Ahmed wins." if result == match.human_side else "I win.")
            )

        match.notes.append({
            "move": verdict.move, "label": verdict.label, "why": verdict.why,
            "lost": round(verdict.lost, 3), "best": verdict.best,
        })
        arena.save(match)

        marker = "yes" if verdict.notable else "no"
        return [TextContent(type="text", text=" ".join(lines) + f"\n[notable: {marker}]")]

    return None


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    handled = await _arena_tool(name, arguments)
    if handled is not None:
        return handled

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
            lines.append("No chess game in progress.")
        for title, match in _in_progress():
            if match.moves:
                whose = "Ahmed" if match.humans_turn else "Jarvis"
                lines.append(
                    f"{title.name.title()}: {len(match.moves)} moves played, "
                    f"level {match.level}, {whose} to move."
                )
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
