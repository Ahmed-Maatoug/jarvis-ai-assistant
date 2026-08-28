"""One search, shared by every game that is not chess.

Chess gets its opinions from Stockfish. Nothing else in the catalogue has a
world-class engine sitting on disk, and writing five weak ones would mean five
different ways to be wrong about a move.

So there is one negamax here, and each game supplies only the three things that
are actually specific to it: what moves exist, what a position is worth, and
when it is over. Adding a game means writing rules, not writing a search.

Everything is bounded by wall clock rather than depth. A fixed depth is a
promise about node counts that branching factor breaks -- depth 8 is instant in
Connect Four and half a minute in Gomoku. Iterative deepening against a time
budget answers in about the same time whatever it is playing, which is the
property a player actually notices.
"""

from __future__ import annotations

import time
from typing import Any, Hashable, Protocol

#: A terminal result. Large enough to dominate any positional score, small
#: enough that adding a ply penalty cannot overflow it into nonsense.
WIN = 1_000_000


class Rules(Protocol):
    """What a game has to be able to answer to be playable.

    Deliberately tiny. Everything else -- commentary, speech, the board the
    browser draws -- is built on top of these, so a new game is a few hundred
    lines rather than a subsystem.
    """

    def moves(self, state: Any) -> list[Any]:
        """Legal moves for the side to move."""

    def apply(self, state: Any, move: Any) -> Any:
        """The position after the move. Must not mutate `state`."""

    def winner(self, state: Any) -> int | None:
        """1 or -1 for a win, 0 for a draw, None while the game is going."""

    def evaluate(self, state: Any) -> int:
        """Score from the side-to-move's point of view.

        Same sign convention as the chess engine, for the same reason: the
        before-and-after comparison a verdict needs becomes a subtraction
        instead of a sign puzzle.
        """

    def key(self, state: Any) -> Hashable:
        """Something hashable identifying the position, turn included."""

    def to_move(self, state: Any) -> int:
        """Whose turn it is: 1 for the first player, -1 for the second.

        The search works in the mover's frame while `winner` answers in
        absolute terms, and this is what converts between them.
        """

    def pass_turn(self, state: Any) -> Any:
        """The same position with the turn handed over.

        Only reached when a side has no legal move but the game is not over --
        Reversi. Games where that cannot happen may raise.
        """


class _Timeout(Exception):
    """The budget ran out mid-search. Only ever caught here."""


class Search:
    """Negamax with alpha-beta, iterative deepening and a transposition table.

    One instance per search rather than one shared. The table is keyed on
    position, and two games running at once would otherwise read each other's
    entries -- a bug that presents as an engine which plays well most of the
    time, which is the hardest kind to notice.
    """

    def __init__(self, rules: Rules, *, budget: float = 1.0, max_depth: int = 32) -> None:
        self.rules = rules
        self.budget = budget
        self.max_depth = max_depth
        self.deadline = 0.0
        self.nodes = 0
        #: key -> (depth, score, flag, best_move); flag is exact, lower or upper.
        self.table: dict[Hashable, tuple[int, int, str, Any]] = {}
        #: Two killer moves per ply. Cheap, and it roughly halves the tree in
        #: games like Connect Four where one refutation works everywhere.
        self.killers: dict[int, list[Any]] = {}

    def _tick(self) -> None:
        # Checking the clock every node costs more than it saves; every 2048th
        # is enough to stop within a few milliseconds of the deadline.
        self.nodes += 1
        if self.nodes % 2048 == 0 and time.monotonic() > self.deadline:
            raise _Timeout

    def _ordered(self, state: Any, ply: int) -> list[Any]:
        """Moves, likeliest to cause a cutoff first.

        Ordering is most of what makes alpha-beta worth having: a perfect one
        searches the square root of the tree and a random one searches all of
        it. The table move leads because it already proved best shallower.
        """
        moves = self.rules.moves(state)
        entry = self.table.get(self.rules.key(state))
        best_known = entry[3] if entry else None
        killers = self.killers.get(ply, ())

        def rank(move: Any) -> int:
            if best_known is not None and move == best_known:
                return 0
            if move in killers:
                return 1
            return 2

        return sorted(moves, key=rank)

    def _negamax(self, state: Any, depth: int, alpha: int, beta: int, ply: int) -> int:
        self._tick()

        result = self.rules.winner(state)
        if result is not None:
            if result == 0:
                return 0
            # `winner` is absolute (+1 means the first player won) while the
            # search is relative, so it is read through the side to move.
            # The ply term prefers winning sooner and losing later; without it
            # an engine holding a forced win shuffles, since every winning line
            # scores identically.
            mine = result == self.rules.to_move(state)
            return (WIN - ply) if mine else -(WIN - ply)

        if depth <= 0:
            return self.rules.evaluate(state)

        key = self.rules.key(state)
        entry = self.table.get(key)
        if entry and entry[0] >= depth:
            _, score, flag, _ = entry
            if flag == "exact":
                return score
            if flag == "lower" and score > alpha:
                alpha = score
            elif flag == "upper" and score < beta:
                beta = score
            if alpha >= beta:
                return score

        moves = self._ordered(state, ply)
        if not moves:
            # No moves but not over means the turn passes -- Reversi does this.
            # Treated as a null move rather than a loss, which is what the
            # rules of every game here actually say.
            return -self._negamax(self.rules.pass_turn(state), depth - 1, -beta, -alpha, ply + 1)

        original_alpha = alpha
        best_move = moves[0]
        best_score = -WIN * 2

        for move in moves:
            score = -self._negamax(
                self.rules.apply(state, move), depth - 1, -beta, -alpha, ply + 1
            )
            if score > best_score:
                best_score, best_move = score, move
            if score > alpha:
                alpha = score
            if alpha >= beta:
                slot = self.killers.setdefault(ply, [])
                if move not in slot:
                    slot.insert(0, move)
                    del slot[2:]
                break

        flag = "exact"
        if best_score <= original_alpha:
            flag = "upper"
        elif best_score >= beta:
            flag = "lower"
        self.table[key] = (depth, best_score, flag, best_move)
        return best_score

    def _line(self, state: Any, limit: int = 6) -> list[Any]:
        """Read the best line back out of the table.

        Walking the table can loop in a repetition, so it is bounded by both
        length and the positions already seen.
        """
        line: list[Any] = []
        seen: set[Hashable] = set()
        current = state
        for _ in range(limit):
            key = self.rules.key(current)
            if key in seen or self.rules.winner(current) is not None:
                break
            seen.add(key)
            entry = self.table.get(key)
            if not entry or entry[3] is None:
                break
            move = entry[3]
            if move not in self.rules.moves(current):
                break
            line.append(move)
            current = self.rules.apply(current, move)
        return line

    def run(self, state: Any) -> tuple[int, list[Any]]:
        """Search until the budget runs out. Returns the score and best line.

        Each completed depth replaces the previous answer wholesale, and a
        depth that was cut off is discarded rather than partly used: half a
        depth is not a weaker opinion but an arbitrary one, since the moves it
        looked at were whichever happened to sort first.
        """
        self.deadline = time.monotonic() + self.budget
        self.nodes = 0

        score = self.rules.evaluate(state)
        line: list[Any] = []
        moves = self.rules.moves(state)
        if not moves:
            return score, []
        if len(moves) == 1:
            # Nothing to choose, but the score still has to be honest: the
            # commentary reads it, and a forced move that happens to win must
            # not be reported as losing because nobody looked. Cheap to check,
            # since the tree starts exactly one wide.
            try:
                score = self._negamax(state, 4, -WIN * 2, WIN * 2, 0)
            except _Timeout:
                pass
            return score, list(moves)

        for depth in range(1, self.max_depth + 1):
            try:
                score = self._negamax(state, depth, -WIN * 2, WIN * 2, 0)
            except _Timeout:
                break
            found = self._line(state)
            if found:
                line = found
            # A proven result ends the search: deeper cannot change a forced
            # win, and the rest of the budget is better spent not making the
            # player wait for an answer that is already certain.
            if abs(score) > WIN - 1000:
                break
        return score, line


    def at_depth(self, state: Any, depth: int) -> tuple[int, list[Any], int]:
        """Search to a fixed depth, and say which depth it managed.

        Judging a move means comparing the position before it with the position
        after, and those two numbers are only comparable if they were produced
        by the same amount of thinking. Timed searches are not: one reaches
        depth five and the other depth four, the scores differ by more than the
        move did, and a best move gets reported as a blunder -- which is
        exactly what happened before this existed.

        The deadline is a safety net rather than the limit. If it bites, the
        shallower depth is returned along with the fact, so the caller can
        bring the other side down to match instead of comparing across depths.
        """
        self.deadline = time.monotonic() + self.budget
        self.nodes = 0
        for attempt in range(depth, 0, -1):
            try:
                score = self._negamax(state, attempt, -WIN * 2, WIN * 2, 0)
            except _Timeout:
                # Give the retry a fresh deadline: the point is to get an
                # answer at some honest depth, not to fail faster each time.
                self.deadline = time.monotonic() + self.budget
                continue
            return score, self._line(state), attempt
        return self.rules.evaluate(state), [], 0

    def rank(self, state: Any, depth: int = 3) -> list[tuple[Any, int]]:
        """Every legal move with a score, best first.

        This is what makes a weak level playable rather than merely wrong. An
        engine that plays randomly some fraction of the time is not easier to
        beat, it is erratic: it hangs a piece and then finds a mate, and there
        is nothing to learn from either. Ranking every move lets a level pick
        the fourth-best one, which is what a weaker player actually does.
        """
        self.deadline = time.monotonic() + self.budget
        self.nodes = 0
        scored: list[tuple[Any, int]] = []
        for move in self.rules.moves(state):
            try:
                score = -self._negamax(
                    self.rules.apply(state, move), depth - 1, -WIN * 2, WIN * 2, 1
                )
            except _Timeout:
                # Whatever has been scored so far is still ordered correctly;
                # the rest keep the generator's ordering, which is already a
                # reasonable guess.
                scored.extend((m, -WIN * 2) for m in self.rules.moves(state) if m not in dict(scored))
                break
            scored.append((move, score))
        scored.sort(key=lambda pair: -pair[1])
        return scored


def best(rules: Rules, state: Any, *, budget: float = 1.0) -> tuple[int, list[Any]]:
    """Score and best line for a position. The normal way in."""
    return Search(rules, budget=budget).run(state)


def rank(rules: Rules, state: Any, *, budget: float = 1.0, depth: int = 3) -> list[tuple[Any, int]]:
    """Legal moves with scores, best first."""
    return Search(rules, budget=budget).rank(state, depth)
