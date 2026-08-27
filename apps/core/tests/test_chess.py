"""Tests for playing chess with Jarvis.

Chess is the game where commentary can be checked, which is the whole reason
for starting here. So the tests that matter are the ones about being right: a
blunder called a blunder, a good move not called one, and every judgement
traceable to the engine rather than to an impression.

Engine tests are skipped when Stockfish is absent rather than failed, because
a missing 100MB binary is not a broken build.
"""

from __future__ import annotations

import chess
import pytest
from mcp_games import chess_game as G
from mcp_games import commentary as C
from mcp_games import engine as E

needs_engine = pytest.mark.skipif(not E.available(), reason="Stockfish not installed")


@pytest.fixture(autouse=True)
def games_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(G, "GAMES", tmp_path)


@pytest.fixture(scope="module", autouse=True)
def shut_the_engine_down():
    """Stop Stockfish when this module is done with it.

    The engine is a subprocess with a thread waiting on it. Left running, it
    keeps the whole pytest session alive after the last test passes — the suite
    simply never returns, which reads as a hang in whatever ran last rather
    than as a chess problem.
    """
    yield
    E.stop()


# ------------------------------------------------------------ move parsing


@pytest.mark.parametrize(
    "written",
    ["e4", "e2e4", "E4", " e4 "],
)
def test_a_move_is_accepted_however_it_is_written(written):
    board = chess.Board()
    move = G.parse_move(board, written)
    assert move is not None and move.uci() == "e2e4"


def test_a_spoken_move_is_understood():
    # People say "knight to f3". Refusing that is a worse experience than the
    # parsing is worth avoiding.
    board = chess.Board()
    assert G.parse_move(board, "knight to f3").uci() == "g1f3"


def test_an_illegal_move_is_refused_rather_than_guessed():
    board = chess.Board()
    assert G.parse_move(board, "e5") is None
    assert G.parse_move(board, "banana") is None
    assert G.parse_move(board, "") is None


# ------------------------------------------------------------- game state


def test_a_new_game_starts_from_the_opening_position():
    game = G.start(human="white", level=4)
    assert game.board.fen() == chess.STARTING_FEN
    assert game.humans_turn


def test_playing_black_means_it_is_not_your_move_first():
    game = G.start(human="black")
    assert not game.humans_turn


def test_a_game_survives_being_reloaded():
    # Three processes share one game; closing a tab must not lose the position.
    game = G.start(human="white")
    game.moves.append("e2e4")
    G.save(game)
    again = G.load()
    assert again is not None
    assert again.moves == ["e2e4"]


def test_a_corrupt_save_does_not_crash_the_loader(tmp_path):
    (tmp_path / "current.json").write_text("{broken", encoding="utf-8")
    assert G.load() is None


def test_the_level_is_kept_inside_its_range():
    assert G.start(level=99).level == 10
    assert G.start(level=-5).level == 1


# ---------------------------------------------------------------- outcomes


def test_checkmate_is_reported_as_a_win_for_the_right_side():
    board = chess.Board()
    for move in ["f2f3", "e7e5", "g2g4", "d8h4"]:  # Fool's mate
        board.push_uci(move)
    assert "black wins" in G.outcome(board)


def test_a_game_in_progress_has_no_outcome():
    assert G.outcome(chess.Board()) == ""


def test_stalemate_is_a_draw_not_a_win():
    board = chess.Board("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
    assert "draw" in G.outcome(board)


# ------------------------------------------------------------- openings


@pytest.mark.parametrize(
    "moves,expected",
    [
        (["e2e4", "e7e5", "g1f3", "b8c6", "f1c4"], "Italian"),
        (["e2e4", "e7e5", "g1f3", "b8c6", "f1b5"], "Ruy Lopez"),
        (["e2e4", "c7c5"], "Sicilian"),
        (["d2d4", "d7d5", "c2c4"], "Queen's Gambit"),
    ],
)
def test_the_common_openings_are_named(moves, expected):
    board = chess.Board()
    for m in moves:
        board.push_uci(m)
    assert expected in C.opening_name(board)


def test_an_unusual_opening_is_not_given_a_made_up_name():
    board = chess.Board()
    board.push_uci("a2a3")
    assert C.opening_name(board) == ""


# ----------------------------------------------------- judging, for real


@needs_engine
def test_hanging_a_piece_is_called_a_blunder_and_the_piece_is_named():
    # This is the whole product: not "that was bad" but which piece, and what
    # the opponent does about it.
    board = chess.Board()
    for m in ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4"]:
        board.push_uci(m)
    # Black to move. Qg5 walks the queen onto a square the knight covers.
    verdict = C.judge(board, chess.Move.from_uci("d8g5"), depth=12)
    assert verdict.label == "blunder"
    assert "queen" in verdict.why.lower()
    assert verdict.notable


@needs_engine
def test_a_blunder_says_what_should_have_been_played():
    board = chess.Board()
    for m in ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4"]:
        board.push_uci(m)
    verdict = C.judge(board, chess.Move.from_uci("d8g5"), depth=12)
    assert verdict.best
    assert verdict.best in verdict.spoken


@needs_engine
def test_a_sound_opening_move_is_not_maligned():
    # Calling a good move a mistake teaches the wrong thing, and is the failure
    # that would make somebody stop trusting the commentary entirely.
    verdict = C.judge(chess.Board(), chess.Move.from_uci("e2e4"), depth=12)
    assert verdict.label in ("best", "fine")
    assert verdict.lost < C.INACCURACY


@needs_engine
def test_mate_is_recognised_immediately():
    board = chess.Board()
    for m in ["f2f3", "e7e5", "g2g4"]:
        board.push_uci(m)
    verdict = C.judge(board, chess.Move.from_uci("d8h4"), depth=8)
    assert verdict.label == "checkmate"
    assert verdict.notable


@needs_engine
def test_an_ordinary_move_is_not_worth_interrupting_for():
    # Commentary on every move becomes wallpaper. The middle stays quiet.
    board = chess.Board()
    for m in ["e2e4", "e7e5", "g1f3"]:
        board.push_uci(m)
    verdict = C.judge(board, chess.Move.from_uci("b8c6"), depth=12)
    if verdict.label == "fine":
        assert not verdict.notable


# ------------------------------------------------------------ loose pieces


def test_an_undefended_attacked_piece_is_spotted():
    # A knight on g5 attacked by a queen on d8 and defended by nothing.
    board = chess.Board("rnbqkbnr/pppp1ppp/8/4p1N1/8/8/PPPPPPPP/RNBQKB1R b KQkq - 0 1")
    loose = C._hanging(board, chess.WHITE)
    assert any(piece == "knight" and square == "g5" for piece, square in loose)


def test_a_defended_piece_is_not_called_hanging():
    board = chess.Board()
    board.push_uci("e2e4")
    board.push_uci("e7e5")
    board.push_uci("g1f3")
    # The knight on f3 is defended and not profitably attacked.
    assert not any(sq == "f3" for _, sq in C._hanging(board, chess.WHITE))


def test_an_illegal_move_is_refused_rather_than_pushed():
    # Pushing an illegal move produces a position no engine can parse. It dies,
    # and every later call fails with a cancelled future from a stack that
    # points at the analysis rather than at the move that caused it.
    board = chess.Board()
    with pytest.raises(C.IllegalMove):
        C.judge(board, chess.Move.from_uci("e7e5"), depth=6)


def test_the_king_is_never_listed_as_hanging():
    # It is always attacked in check and it is never the answer.
    board = chess.Board("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 0 1")
    assert all(piece != "king" for piece, _ in C._hanging(board, chess.WHITE))
