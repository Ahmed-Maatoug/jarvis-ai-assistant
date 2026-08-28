"""English draughts, the version almost everyone means by checkers.

Three rules do all the work and all three are easy to get subtly wrong:

- Captures are compulsory. If a jump exists you must jump, which is what makes
  the game sharp rather than a shuffle, and it means a "quiet" move offered
  when a jump is available is not a weak move but an illegal one.
- A jump continues while the same piece can keep jumping, and the whole chain
  is one move.
- A man promoted mid-jump stops there. It does not carry on as a king. This is
  the rule most implementations miss, and it changes real positions.

Pieces are 1 and 2 for the first player, -1 and -2 for the second; magnitude 2
is a king. Sign is the side throughout, so every ownership test is a comparison
against zero.
"""

from __future__ import annotations

from .base import Grid, GridRules, place

SIZE = 8

MAN, KING = 1, 2

#: Standard draughts numbering: the dark squares, 1 to 32, left to right and
#: top to bottom. Used because it is what checkers notation actually is, and
#: because "eleven to fifteen" is far easier to say out loud than a co-ordinate.
def _numbering() -> tuple[dict[int, int], dict[int, int]]:
    to_number: dict[int, int] = {}
    to_index: dict[int, int] = {}
    count = 0
    for row in range(SIZE):
        for col in range(SIZE):
            if (row + col) % 2 == 1:
                count += 1
                to_number[row * SIZE + col] = count
                to_index[count] = row * SIZE + col
    return to_number, to_index


NUMBER, INDEX = _numbering()


class Checkers(GridRules):
    rows = SIZE
    cols = SIZE
    name = "checkers"
    #: How deep a verdict looks. Both sides of the comparison use it, so
    #: it trades directly against how long you wait between moves.
    comment_depth = 6
    scale = 100

    def start(self) -> Grid:
        cells = [0] * (SIZE * SIZE)
        for row in range(SIZE):
            for col in range(SIZE):
                if (row + col) % 2 != 1:
                    continue
                if row < 3:
                    cells[row * SIZE + col] = MAN
                elif row > 4:
                    cells[row * SIZE + col] = -MAN
        return Grid(cells=tuple(cells), turn=1, rows=SIZE, cols=SIZE)

    def _forward(self, piece: int) -> tuple[int, ...]:
        """Which row directions this piece may travel.

        The first player occupies squares 1 to 12 at the top and moves down
        the board; the second sits on 21 to 32 and moves up. That is the way
        draughts notation is numbered, and matching it means a player can type
        "11-15" and have it mean what every book says it means.

        A king goes both ways, which is the entire reward for promoting.
        """
        if abs(piece) == KING:
            return (-1, 1)
        return (1,) if piece > 0 else (-1,)

    def _jumps_from(self, state: Grid, index: int) -> list[tuple[int, ...]]:
        """Every complete jump chain starting at this square.

        Recursive, because a jump that can continue must continue, and only the
        end of the chain is a legal stopping point. The captured pieces are
        removed as it goes: a piece cannot be jumped twice in one move, and
        leaving it on the board is how that rule gets broken.
        """
        piece = state.cells[index]
        chains: list[tuple[int, ...]] = []

        def walk(board: tuple[int, ...], at: int, current: int, path: tuple[int, ...]) -> None:
            row, col = divmod(at, SIZE)
            extended = False
            for drow in self._forward(current):
                for dcol in (-1, 1):
                    over_r, over_c = row + drow, col + dcol
                    land_r, land_c = row + drow * 2, col + dcol * 2
                    if not (0 <= land_r < SIZE and 0 <= land_c < SIZE):
                        continue
                    over = over_r * SIZE + over_c
                    land = land_r * SIZE + land_c
                    victim = board[over]
                    if not victim or (victim > 0) == (current > 0):
                        continue
                    if board[land] != 0:
                        continue

                    after = list(board)
                    after[over] = 0
                    after[at] = 0
                    promoted = self._promotes(current, land_r)
                    after[land] = KING * (1 if current > 0 else -1) if promoted else current
                    extended = True

                    if promoted:
                        # Crowning ends the move. A man that reaches the back
                        # row mid-chain stops there rather than continuing as a
                        # king -- the rule most implementations quietly drop.
                        chains.append(path + (land,))
                    else:
                        walk(tuple(after), land, current, path + (land,))

            if not extended and len(path) > 1:
                chains.append(path)

        walk(state.cells, index, piece, (index,))
        # A chain can be reported both when it ends and when it cannot extend,
        # so identical paths are collapsed.
        return sorted(set(chains))

    def _promotes(self, piece: int, row: int) -> bool:
        if abs(piece) == KING:
            return False
        return row == SIZE - 1 if piece > 0 else row == 0

    def _simple_from(self, state: Grid, index: int) -> list[tuple[int, ...]]:
        piece = state.cells[index]
        row, col = divmod(index, SIZE)
        found = []
        for drow in self._forward(piece):
            for dcol in (-1, 1):
                r, c = row + drow, col + dcol
                if 0 <= r < SIZE and 0 <= c < SIZE and state.at(r, c) == 0:
                    found.append((index, r * SIZE + c))
        return found

    def moves(self, state: Grid) -> list[tuple[int, ...]]:
        """Legal moves, jumps only when a jump exists.

        The compulsion is the rule that makes the game, so it is applied here
        rather than left to the caller: anything that asks for legal moves gets
        a list that already obeys it.
        """
        mine = [
            i for i, value in enumerate(state.cells)
            if value and (value > 0) == (state.turn > 0)
        ]
        jumps: list[tuple[int, ...]] = []
        for index in mine:
            jumps.extend(self._jumps_from(state, index))
        if jumps:
            # Longest chains first: they take the most material and cut fastest.
            return sorted(jumps, key=lambda chain: -len(chain))

        quiet: list[tuple[int, ...]] = []
        for index in mine:
            quiet.extend(self._simple_from(state, index))
        return quiet

    def apply(self, state: Grid, move: tuple[int, ...]) -> Grid:
        cells = list(state.cells)
        piece = cells[move[0]]
        cells[move[0]] = 0
        at = move[0]

        for step in move[1:]:
            if abs(step - at) in (SIZE * 2 - 2, SIZE * 2 + 2):
                # A jump moves two rows, so the captured piece is the midpoint.
                cells[(at + step) // 2] = 0
            at = step

        row = at // SIZE
        cells[at] = KING * (1 if piece > 0 else -1) if self._promotes(piece, row) else piece
        return state.with_cells(tuple(cells), turn=-state.turn)

    def winner(self, state: Grid) -> int | None:
        """Out of pieces or out of moves both lose.

        Being unable to move is a loss in draughts, not a draw -- the opposite
        of chess, and worth stating because assuming otherwise produces an
        engine that walks into blocked positions thinking they are safe.
        """
        if not self.moves(state):
            return -1 if state.turn > 0 else 1
        mine = any(v > 0 for v in state.cells)
        theirs = any(v < 0 for v in state.cells)
        if not mine:
            return -1
        if not theirs:
            return 1
        return None

    def evaluate(self, state: Grid) -> int:
        """Material first, then the two things that decide equal material.

        Kings are worth well over a man but not double: a lone king cannot win
        against two men, and an engine that thinks it can trades into losses.
        """
        me = state.turn
        score = 0
        for row in range(SIZE):
            for col in range(SIZE):
                value = state.at(row, col)
                if not value:
                    continue
                ours = (value > 0) == (me > 0)
                sign = 1 if ours else -1
                if abs(value) == KING:
                    score += sign * 165
                    # A king in the middle reaches more of the board.
                    score += sign * (3 - (abs(3.5 - row) + abs(3.5 - col)) // 2)
                else:
                    score += sign * 100
                    # Advancement, since a man is only worth promoting.
                    advance = row if value > 0 else (SIZE - 1 - row)
                    score += sign * advance * 3
                    # Holding the back row stops the opponent crowning.
                    if (value > 0 and row == 0) or (value < 0 and row == SIZE - 1):
                        score += sign * 8
        return score

    # -- talking about it -------------------------------------------------

    def notation(self, move: tuple[int, ...]) -> str:
        joiner = "x" if self._is_jump(move) else "-"
        return joiner.join(str(NUMBER[i]) for i in move)

    def speak(self, move: tuple[int, ...]) -> str:
        numbers = [str(NUMBER[i]) for i in move]
        if not self._is_jump(move):
            return f"{numbers[0]} to {numbers[1]}"
        if len(numbers) == 2:
            return f"{numbers[0]} takes {numbers[1]}"
        return f"{numbers[0]} takes {', then '.join(numbers[1:])}"

    def _is_jump(self, move: tuple[int, ...]) -> bool:
        return len(move) > 2 or abs(move[1] - move[0]) in (SIZE * 2 - 2, SIZE * 2 + 2)

    def parse(self, state: Grid, text: str) -> tuple[int, ...] | None:
        """Accept "11-15", "11x15", "11 15", or "11 takes 15"."""
        cleaned = text.lower().replace("takes", " ").replace("to", " ")
        for symbol in "-x,":
            cleaned = cleaned.replace(symbol, " ")
        parts = [p for p in cleaned.split() if p.isdigit()]
        if len(parts) < 2:
            return None
        try:
            wanted = tuple(INDEX[int(p)] for p in parts)
        except KeyError:
            return None
        legal = self.moves(state)
        if wanted in legal:
            return wanted
        # Endpoints alone are enough when only one chain connects them, which
        # is nearly always -- saying every square of a triple jump out loud is
        # not something anybody should have to do.
        matches = [m for m in legal if m[0] == wanted[0] and m[-1] == wanted[-1]]
        return matches[0] if len(matches) == 1 else None

    def describe(self, before: Grid, move: tuple[int, ...], after: Grid) -> str:
        mover = before.turn

        # Handing over a jump is the mistake, and the count is what makes it
        # sting: losing one piece is a slip, losing three is the game.
        replies = self.moves(after)
        if replies and self._is_jump(replies[0]):
            taken = len(replies[0]) - 1
            where = NUMBER[replies[0][0]]
            if taken > 1:
                return f"That allows a {WORDS[taken]} jump starting from {where}"
            return f"That leaves a piece to be jumped from {where}"

        # Or refusing one that was there. Captures are compulsory, so this can
        # only mean a bigger chain was available than the one taken.
        available = self.moves(before)
        if available and self._is_jump(available[0]):
            biggest = len(available[0]) - 1
            if biggest > len(move) - 1:
                return f"A {WORDS[biggest]} jump was available instead"

        if self._promotes_after(before, move, after, mover):
            return ""
        return ""

    def _promotes_after(self, before: Grid, move, after: Grid, side: int) -> bool:
        return abs(after.cells[move[-1]]) == KING and abs(before.cells[move[0]]) == MAN


WORDS = {1: "single", 2: "double", 3: "triple", 4: "quadruple", 5: "five-piece"}

RULES = Checkers()
