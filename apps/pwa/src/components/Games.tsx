import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  endSound,
  illegalSound,
  soundFor,
  startSound,
} from '../chess-sound'

/* The games section.

   The board draws itself from a FEN the server sends and decides nothing.
   Which moves are legal, whether one was a blunder, what should have been
   played — all of it comes back from the engine. The browser has none, so
   letting it form an opinion would mean two opinions about the same move and
   no way to tell which was right.

   Pieces are absolutely positioned and moved by transform rather than being
   redrawn into a new grid cell. That is what makes them slide: a piece that
   jumps between squares reads as a screen updating, and one that travels reads
   as a piece being moved. */

type Square = string

interface Legal { from: Square; to: Square }
interface Note { move?: string; label?: string; why?: string; lost?: number }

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
  played?: string[]
  said?: string
  notable?: boolean
  verdict?: Note
}

const GLYPHS: Record<string, string> = {
  K: '♔', Q: '♕', R: '♖', B: '♗', N: '♘', P: '♙',
  k: '♚', q: '♛', r: '♜', b: '♝', n: '♞', p: '♟',
}
const FILES = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h']
const VALUE: Record<string, number> = { p: 1, n: 3, b: 3, r: 5, q: 9, k: 0 }

function readFen(fen: string): Record<Square, string> {
  const board: Record<Square, string> = {}
  const rows = fen.split(' ')[0].split('/')
  rows.forEach((row, i) => {
    const rank = 8 - i
    let file = 0
    for (const ch of row) {
      if (ch >= '1' && ch <= '8') file += Number(ch)
      else { board[`${FILES[file]}${rank}`] = ch; file += 1 }
    }
  })
  return board
}

/* What has been taken, worked out by subtracting the board from a full set.
   Cheaper than tracking captures, and it cannot drift out of step with the
   position the way a running tally can. */
function captured(board: Record<Square, string>) {
  const full: Record<string, number> = { p: 8, n: 2, b: 2, r: 2, q: 1, k: 1 }
  const left: Record<string, number> = {}
  for (const piece of Object.values(board)) left[piece] = (left[piece] ?? 0) + 1

  const gone = { white: [] as string[], black: [] as string[] }
  for (const [kind, count] of Object.entries(full)) {
    const whiteMissing = count - (left[kind.toUpperCase()] ?? 0)
    const blackMissing = count - (left[kind] ?? 0)
    for (let i = 0; i < whiteMissing; i++) gone.black.push(kind.toUpperCase())
    for (let i = 0; i < blackMissing; i++) gone.white.push(kind)
  }
  const score = (list: string[]) =>
    list.reduce((n, p) => n + (VALUE[p.toLowerCase()] ?? 0), 0)
  return { ...gone, edge: score(gone.white) - score(gone.black) }
}

const VERDICT_STYLE: Record<string, string> = {
  blunder: 'text-[#ff4d6a]',
  mistake: 'text-[#ffa53d]',
  inaccuracy: 'text-[#ffd24d]',
  best: 'text-[#6be0ad]',
  checkmate: 'text-[#6be0ad]',
  fine: 'text-cyan/45',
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
  const [shake, setShake] = useState(false)
  const [muted, setMuted] = useState(false)
  const previous = useRef<Record<Square, string>>({})

  const refresh = useCallback(async () => {
    const res = await fetch('/api/games/chess').catch(() => null)
    if (res?.ok) setState(await res.json())
  }, [])

  useEffect(() => { void refresh() }, [refresh])

  const board = useMemo(() => (state.fen ? readFen(state.fen) : {}), [state.fen])
  const taken = useMemo(() => captured(board), [board])

  /* Identity, so a piece can be animated.

     Keying a piece by its square means the key changes the moment it moves —
     React unmounts one element and mounts another, and the transform never
     transitions. Nothing slides. So each piece keeps an id, and the id is
     carried from the square it left to the square it arrived at, using the
     move the server just reported. */
  const ids = useRef<Record<Square, number>>({})
  const nextId = useRef(1)
  const seen = useRef('')

  /* Worked out during render, not in an effect. An effect runs after the paint
     that already used the old mapping, so the first frame after a move keys
     the arriving piece as a new element — it mounts rather than moves, and
     nothing slides. */
  const placement = useMemo(() => {
    const held = { ...ids.current }
    const fingerprint = (state.moves ?? []).join(',')

    if (fingerprint !== seen.current) {
      seen.current = fingerprint
      // Both halves of the exchange, in order. Applying only the last one
      // animates Jarvis's reply and teleports your own move.
      for (const uci of state.played ?? []) {
        const fromSq = uci.slice(0, 2)
        const toSq = uci.slice(2, 4)
        if (held[fromSq] === undefined) continue
        delete held[toSq]            // whatever was taken there retires
        held[toSq] = held[fromSq]
        delete held[fromSq]
      }
    }

    // Anything on the board without an id is new to us: the opening position,
    // a promotion, or the rook that castling moved without its own entry.
    for (const square of Object.keys(board)) {
      if (held[square] === undefined) held[square] = nextId.current++
    }
    for (const square of Object.keys(held)) {
      if (!board[square]) delete held[square]
    }

    ids.current = held
    return held
  }, [board, state.moves, state.played])

  /* Sound is chosen from what actually changed on the board rather than from
     what was requested, so a move that the server rejected makes no noise. */
  useEffect(() => {
    const before = previous.current
    previous.current = board
    if (muted || !state.started || Object.keys(before).length === 0) return

    const wasPieces = Object.keys(before).length
    const nowPieces = Object.keys(board).length
    const label = state.verdict?.label
    soundFor({
      capture: nowPieces < wasPieces,
      check: Boolean(state.check),
      castle: false,
      mine: true,
      verdict: label,
    })()
  }, [board, muted, state.started, state.check, state.verdict?.label])

  useEffect(() => {
    if (state.outcome && !muted) endSound()
  }, [state.outcome, muted])

  const start = async () => {
    setBusy(true); setSaid('')
    const res = await fetch('/api/games/chess/new', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ colour, level }),
    }).catch(() => null)
    if (res?.ok) {
      const data = await res.json()
      previous.current = {}
      setState(data); setSaid(data.said ?? '')
      if (!muted) startSound()
    }
    setFrom(null); setBusy(false)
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
      setState(data); setSaid(data.said ?? '')
    } else {
      // Refused moves shake rather than announcing themselves. It is the same
      // feedback a physical board gives: the piece will not go there.
      setSaid('That move is not legal here.')
      if (!muted) illegalSound()
      setShake(true); setTimeout(() => setShake(false), 320)
    }
    setFrom(null); setBusy(false)
  }

  const legalFrom = new Set((state.legal ?? []).map((m) => m.from))
  const targets = new Set((state.legal ?? []).filter((m) => m.from === from).map((m) => m.to))
  const lastFrom = state.last?.slice(0, 2)
  const lastTo = state.last?.slice(2, 4)

  const flipped = state.human === 'black'
  const ranks = flipped ? [1, 2, 3, 4, 5, 6, 7, 8] : [8, 7, 6, 5, 4, 3, 2, 1]
  const files = flipped ? [...FILES].reverse() : FILES

  /* A square's position as a percentage, which is what lets a piece animate:
     the same square is the same transform whatever size the board is drawn. */
  const place = (square: Square) => {
    const file = files.indexOf(square[0])
    const rank = ranks.indexOf(Number(square[1]))
    return { left: `${file * 12.5}%`, top: `${rank * 12.5}%` }
  }

  const onSquare = (square: Square) => {
    if (busy || !state.humans_turn || state.outcome) return
    if (from && targets.has(square)) { void send(`${from}${square}`); return }
    setFrom(legalFrom.has(square) ? square : null)
  }

  const idle = !state.started || Boolean(state.outcome)

  return (
    <div className="pointer-events-auto absolute inset-0 z-20 flex flex-col bg-[#02090d]/92 backdrop-blur-sm">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-3 border-b border-cyan/15 px-5 pb-3 pt-[4.5rem]">
        <span className="tracking-hud text-[11px] text-cyan/60">CHESS</span>

        {idle ? (
          <>
            <select
              value={colour}
              onChange={(e) => setColour(e.target.value as 'white' | 'black')}
              className="hud-clip min-h-9 border border-cyan/25 bg-[#04141b] px-2 text-[11px] text-cyan-100 outline-none"
            >
              <option value="white">play white</option>
              <option value="black">play black</option>
            </select>
            <label className="flex items-center gap-2 text-[11px] text-cyan/55">
              level
              <input
                type="range" min={1} max={10} value={level}
                onChange={(e) => setLevel(Number(e.target.value))}
                className="w-32 accent-cyan"
              />
              <span className="w-4 font-mono text-cyan">{level}</span>
            </label>
          </>
        ) : (
          <span className="font-mono text-[11px] text-cyan/50">
            {state.human} · level {state.level} ·{' '}
            <span className={state.humans_turn ? 'text-cyan' : 'text-cyan/40'}>
              {state.humans_turn ? 'your move' : 'thinking…'}
            </span>
            {state.check && <span className="text-[#ff4d6a]"> · CHECK</span>}
          </span>
        )}

        <button
          onClick={start} disabled={busy}
          className="tracking-hud hud-clip min-h-9 border border-gold/50 px-4 text-[11px] font-semibold text-gold transition hover:bg-gold/15 disabled:opacity-40"
        >
          {idle ? 'Start' : 'New game'}
        </button>

        {state.started && (
          <button
            onClick={async () => {
              const r = await fetch('/api/games/chess/hint').catch(() => null)
              if (r?.ok) setSaid((await r.json()).said)
            }}
            disabled={busy || !state.humans_turn}
            className="tracking-hud hud-clip min-h-9 border border-cyan/25 px-3 text-[11px] text-cyan/70 transition hover:border-cyan disabled:opacity-30"
          >
            Hint
          </button>
        )}

        <button
          onClick={() => setMuted((m) => !m)}
          className="tracking-hud hud-clip ml-auto min-h-9 border border-cyan/20 px-3 text-[11px] text-cyan/50 transition hover:border-cyan/50"
        >
          {muted ? 'SOUND OFF' : 'SOUND ON'}
        </button>
      </div>

      <div className="flex min-h-0 flex-1 gap-5 p-5">
        {/* Who is winning, as a bar. Reading a number takes attention a game
            does not have spare; a bar is read without looking at it. */}
        <div className="relative w-2 shrink-0 overflow-hidden rounded-sm bg-[#0a2230]">
          <div
            className="absolute inset-x-0 bottom-0 bg-cyan/70 transition-all duration-700"
            style={{ height: `${Math.max(4, Math.min(96, 50 + taken.edge * 5))}%` }}
          />
        </div>

        {/* Board */}
        <div className="flex min-h-0 flex-1 items-center justify-center">
          <div
            className={`relative aspect-square transition-transform ${shake ? 'animate-[wiggle_0.3s_ease-in-out]' : ''}`}
            style={{ height: 'min(100%, 78vh)', maxWidth: '100%' }}
          >
            {/* Squares */}
            <div className="absolute inset-0 grid grid-cols-8 overflow-hidden border border-cyan/25 shadow-[0_0_60px_rgba(0,217,255,0.08)]">
              {ranks.map((rank) =>
                files.map((file) => {
                  const square = `${file}${rank}`
                  const dark = (FILES.indexOf(file) + rank) % 2 === 0
                  const wasLast = square === lastFrom || square === lastTo
                  return (
                    <div
                      key={square}
                      onClick={() => onSquare(square)}
                      className={`relative cursor-pointer ${dark ? 'bg-[#071c25]' : 'bg-[#0c2c39]'} ${
                        wasLast ? 'after:absolute after:inset-0 after:bg-cyan/12' : ''
                      }`}
                    >
                      {file === files[0] && (
                        <span className="absolute left-0.5 top-0.5 select-none font-mono text-[9px] text-cyan/25">
                          {rank}
                        </span>
                      )}
                      {rank === ranks[7] && (
                        <span className="absolute bottom-0.5 right-1 select-none font-mono text-[9px] text-cyan/25">
                          {file}
                        </span>
                      )}
                    </div>
                  )
                }),
              )}
            </div>

            {/* Selection and targets, drawn over the squares so they are never
                clipped by a piece sitting on top. */}
            {from && (
              <div
                className="pointer-events-none absolute h-[12.5%] w-[12.5%] ring-2 ring-inset ring-gold transition-all duration-150"
                style={place(from)}
              />
            )}
            {[...targets].map((square) => (
              <div
                key={square}
                onClick={() => onSquare(square)}
                className="absolute flex h-[12.5%] w-[12.5%] cursor-pointer items-center justify-center"
                style={place(square)}
              >
                {board[square] ? (
                  <span className="absolute inset-[6%] rounded-full ring-[3px] ring-cyan/70" />
                ) : (
                  <span className="h-[22%] w-[22%] rounded-full bg-cyan/45 shadow-[0_0_10px_rgba(0,217,255,0.6)]" />
                )}
              </div>
            ))}

            {/* Pieces. Keyed by square so React keeps the element alive across
                a move and the transform animates instead of snapping. */}
            {Object.entries(board).map(([square, piece]) => {
              const white = piece === piece.toUpperCase()
              return (
                <div
                  key={placement[square] ?? `${piece}-${square}`}
                  onClick={() => onSquare(square)}
                  className="pointer-events-auto absolute flex h-[12.5%] w-[12.5%] cursor-pointer select-none items-center justify-center transition-all duration-200 ease-out"
                  style={{ ...place(square), fontSize: 'min(7.4vh, 5.4vw)', lineHeight: 1 }}
                >
                  <span
                    className={
                      white
                        ? 'text-cyan-50 drop-shadow-[0_0_6px_rgba(140,235,255,0.45)]'
                        : 'text-[#2f7f9c] drop-shadow-[0_0_5px_rgba(0,120,160,0.5)]'
                    }
                  >
                    {GLYPHS[piece]}
                  </span>
                </div>
              )
            })}

            {state.outcome && (
              <div className="absolute inset-0 grid place-items-center bg-[#02090d]/75 backdrop-blur-sm">
                <div className="tracking-hud border border-gold/60 bg-[#04141b]/90 px-6 py-4 text-center text-[14px] text-gold">
                  {state.outcome}
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Side panel */}
        <div className="flex min-h-0 w-80 shrink-0 flex-col gap-3">
          <div className="hud-panel hud-clip min-h-[5.5rem] p-3">
            <div className="tracking-hud pb-1.5 text-[10px] text-cyan/35">JARVIS</div>
            <div
              className={`text-[13px] leading-relaxed ${
                state.notable ? 'text-cyan-100' : 'text-cyan/55'
              }`}
            >
              {said || 'Start a game and play a move.'}
            </div>
          </div>

          <div className="hud-panel hud-clip p-3">
            <div className="tracking-hud pb-1.5 text-[10px] text-cyan/35">TAKEN</div>
            <div className="flex min-h-[1.6rem] flex-wrap gap-0.5 text-[19px] leading-none text-cyan/70">
              {taken.white.map((p, i) => <span key={`w${i}`}>{GLYPHS[p]}</span>)}
            </div>
            <div className="mt-1 flex min-h-[1.6rem] flex-wrap gap-0.5 text-[19px] leading-none text-[#2f7f9c]">
              {taken.black.map((p, i) => <span key={`b${i}`}>{GLYPHS[p]}</span>)}
            </div>
          </div>

          <div className="hud-panel hud-clip flex min-h-0 flex-1 flex-col p-3">
            <div className="tracking-hud pb-1.5 text-[10px] text-cyan/35">YOUR MOVES</div>
            <div className="min-h-0 flex-1 overflow-y-auto pr-1 font-mono text-[12px]">
              {(state.notes ?? []).length === 0 && (
                <div className="text-cyan/25">nothing yet</div>
              )}
              {(state.notes ?? []).map((note, i) => (
                <div
                  key={i}
                  title={note.why ?? ''}
                  className="flex items-baseline gap-2 border-b border-cyan/5 py-1"
                >
                  <span className="w-6 shrink-0 text-cyan/25">{i + 1}.</span>
                  <span className={`shrink-0 ${VERDICT_STYLE[note.label ?? 'fine'] ?? 'text-cyan/50'}`}>
                    {note.move}{MARK[note.label ?? ''] ?? ''}
                  </span>
                  {note.why && (
                    <span className="truncate text-[11px] text-cyan/30">{note.why}</span>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
