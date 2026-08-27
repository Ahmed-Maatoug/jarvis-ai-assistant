import { useCallback, useEffect, useState } from 'react'

/* The games section.

   The board draws itself from a FEN the server sends, and never decides
   anything: which moves are legal, whether one was a blunder and what should
   have been played all come back from the engine. Two opinions about a move is
   one too many, and the browser is the one with no engine behind it.

   Same HUD as the rest of Jarvis — this is a room in the same building, not a
   game embedded in a console. */

type Square = string

interface Legal {
  from: Square
  to: Square
}

interface Note {
  move?: string
  label?: string
  why?: string
  lost?: number
}

interface State {
  started: boolean
  fen?: string
  moves?: string[]
  human?: 'white' | 'black'
  level?: number
  turn?: 'white' | 'black'
  humans_turn?: boolean
  check?: boolean
  outcome?: string
  legal?: Legal[]
  notes?: Note[]
  last?: string
  said?: string
  notable?: boolean
  verdict?: Note
}

const GLYPHS: Record<string, string> = {
  K: '♔', Q: '♕', R: '♖', B: '♗', N: '♘', P: '♙',
  k: '♚', q: '♛', r: '♜', b: '♝', n: '♞', p: '♟',
}

const FILES = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h']

/* A FEN's board field into 64 squares, a1 first. Only the first field is read;
   the rest describes whose turn it is, which the server already told us. */
function readFen(fen: string): Record<Square, string> {
  const board: Record<Square, string> = {}
  const rows = fen.split(' ')[0].split('/')
  rows.forEach((row, i) => {
    const rank = 8 - i
    let file = 0
    for (const ch of row) {
      if (ch >= '1' && ch <= '8') {
        file += Number(ch)
      } else {
        board[`${FILES[file]}${rank}`] = ch
        file += 1
      }
    }
  })
  return board
}

/* How a verdict should look. The colour is doing real work here: a glance at
   the move list should show where a game went wrong without reading it. */
const VERDICT_STYLE: Record<string, string> = {
  blunder: 'text-[#ff4d6a]',
  mistake: 'text-[#ffa53d]',
  inaccuracy: 'text-[#ffd24d]',
  best: 'text-[#6be0ad]',
  checkmate: 'text-[#6be0ad]',
  fine: 'text-cyan/50',
}

const MARK: Record<string, string> = {
  blunder: '??', mistake: '?', inaccuracy: '?!', best: '!', checkmate: '#',
}

export default function Games() {
  const [state, setState] = useState<State>({ started: false })
  const [from, setFrom] = useState<Square | null>(null)
  const [said, setSaid] = useState('')
  const [busy, setBusy] = useState(false)
  const [level, setLevel] = useState(5)
  const [colour, setColour] = useState<'white' | 'black'>('white')

  const refresh = useCallback(async () => {
    const res = await fetch('/api/games/chess').catch(() => null)
    if (res?.ok) setState(await res.json())
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const start = async () => {
    setBusy(true)
    setSaid('')
    const res = await fetch('/api/games/chess/new', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ colour, level }),
    }).catch(() => null)
    if (res?.ok) {
      const data = await res.json()
      setState(data)
      setSaid(data.said ?? '')
    }
    setFrom(null)
    setBusy(false)
  }

  const send = async (move: string) => {
    setBusy(true)
    const res = await fetch('/api/games/chess/move', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ move }),
    }).catch(() => null)
    if (res?.ok) {
      const data: State = await res.json()
      setState(data)
      setSaid(data.said ?? '')
    } else {
      setSaid('That move was not accepted.')
    }
    setFrom(null)
    setBusy(false)
  }

  const board = state.fen ? readFen(state.fen) : {}
  const legalFrom = new Set((state.legal ?? []).map((m) => m.from))
  const targets = new Set(
    (state.legal ?? []).filter((m) => m.from === from).map((m) => m.to),
  )
  const lastFrom = state.last?.slice(0, 2)
  const lastTo = state.last?.slice(2, 4)

  // Black at the bottom when that is the side being played, the way a board
  // sits in front of whoever is using it.
  const ranks = state.human === 'black' ? [1, 2, 3, 4, 5, 6, 7, 8] : [8, 7, 6, 5, 4, 3, 2, 1]
  const files = state.human === 'black' ? [...FILES].reverse() : FILES

  const onSquare = (square: Square) => {
    if (busy || !state.humans_turn || state.outcome) return
    if (from && targets.has(square)) {
      void send(`${from}${square}`)
      return
    }
    setFrom(legalFrom.has(square) ? square : null)
  }

  return (
    <div className="pointer-events-auto absolute inset-0 z-20 flex flex-col gap-3 p-4 pb-28 pt-20">
      <div className="flex flex-wrap items-center gap-3">
        <span className="tracking-hud text-[11px] text-cyan/60">CHESS</span>

        {!state.started || state.outcome ? (
          <>
            <select
              value={colour}
              onChange={(e) => setColour(e.target.value as 'white' | 'black')}
              className="hud-panel hud-clip min-h-9 bg-transparent px-2 text-[11px] text-cyan-100 outline-none"
            >
              <option value="white">play white</option>
              <option value="black">play black</option>
            </select>
            <label className="flex items-center gap-2 text-[11px] text-cyan/60">
              level
              <input
                type="range"
                min={1}
                max={10}
                value={level}
                onChange={(e) => setLevel(Number(e.target.value))}
                className="w-28 accent-cyan"
              />
              <span className="w-4 font-mono text-cyan">{level}</span>
            </label>
          </>
        ) : (
          <span className="font-mono text-[11px] text-cyan/50">
            {state.human} · level {state.level} ·{' '}
            {state.humans_turn ? 'your move' : 'thinking'}
            {state.check ? ' · check' : ''}
          </span>
        )}

        <button
          onClick={start}
          disabled={busy}
          className="tracking-hud hud-clip min-h-9 border border-gold/50 px-4 text-[11px] font-semibold text-gold transition hover:bg-gold/15 disabled:opacity-40"
        >
          {state.started && !state.outcome ? 'New game' : 'Start'}
        </button>

        {state.started && (
          <button
            onClick={async () => {
              const r = await fetch('/api/games/chess/hint').catch(() => null)
              if (r?.ok) setSaid((await r.json()).said)
            }}
            disabled={busy || !state.humans_turn}
            className="tracking-hud hud-clip min-h-9 border border-cyan/30 px-3 text-[11px] text-cyan/70 transition hover:border-cyan disabled:opacity-30"
          >
            Hint
          </button>
        )}
      </div>

      <div className="flex min-h-0 flex-1 gap-4">
        <div className="flex min-h-0 flex-col items-center justify-center">
          <div
            className="hud-panel hud-clip grid aspect-square"
            style={{
              gridTemplateColumns: 'repeat(8, minmax(0, 1fr))',
              width: 'min(70vh, 100%)',
            }}
          >
            {ranks.map((rank) =>
              files.map((file) => {
                const square = `${file}${rank}`
                const piece = board[square]
                const dark = (FILES.indexOf(file) + rank) % 2 === 0
                const isTarget = targets.has(square)
                const isFrom = from === square
                const wasLast = square === lastFrom || square === lastTo
                return (
                  <button
                    key={square}
                    onClick={() => onSquare(square)}
                    className={`relative flex items-center justify-center transition ${
                      dark ? 'bg-[#08222b]' : 'bg-[#0d3240]'
                    } ${isFrom ? 'ring-2 ring-inset ring-gold' : ''} ${
                      wasLast ? 'bg-cyan/10' : ''
                    }`}
                    style={{ fontSize: 'min(6vh, 2.6rem)', lineHeight: 1 }}
                  >
                    {/* A dot rather than a highlight: it shows where a piece
                        can go without hiding what is already there. */}
                    {isTarget && !piece && (
                      <span className="absolute h-3 w-3 rounded-full bg-cyan/40" />
                    )}
                    {isTarget && piece && (
                      <span className="absolute inset-0 ring-2 ring-inset ring-cyan/60" />
                    )}
                    <span
                      className={
                        piece && piece === piece.toUpperCase()
                          ? 'text-cyan-100'
                          : 'text-[#2b7d99]'
                      }
                    >
                      {piece ? GLYPHS[piece] : ''}
                    </span>
                  </button>
                )
              }),
            )}
          </div>
          {state.outcome && (
            <div className="tracking-hud mt-3 text-[12px] text-gold">{state.outcome}</div>
          )}
        </div>

        <div className="flex min-h-0 w-72 flex-col gap-3">
          {said && (
            <div
              className={`hud-panel hud-clip p-3 text-[13px] leading-relaxed ${
                state.notable ? 'text-cyan-100' : 'text-cyan/60'
              }`}
            >
              {said}
            </div>
          )}

          <div className="hud-panel hud-clip flex min-h-0 flex-1 flex-col p-2">
            <div className="tracking-hud pb-1 text-[10px] text-cyan/40">YOUR MOVES</div>
            <div className="min-h-0 flex-1 overflow-y-auto font-mono text-[12px]">
              {(state.notes ?? []).length === 0 && (
                <div className="text-cyan/30">nothing yet</div>
              )}
              {(state.notes ?? []).map((note, i) => (
                <div key={i} className="flex gap-2 py-0.5">
                  <span className="w-6 text-cyan/30">{i + 1}.</span>
                  <span className={VERDICT_STYLE[note.label ?? 'fine'] ?? 'text-cyan/60'}>
                    {note.move}
                    {MARK[note.label ?? ''] ?? ''}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
