import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { endSound, illegalSound, soundFor, startSound, unlock } from '../chess-sound'
import ChessBoard3D from './ChessBoard3D'
import Arena from './Arena'

/* The games section.

   The board draws itself from a FEN the server sends and decides nothing.
   Which moves are legal, whether one was a blunder, what should have been
   played — all of it comes back from the engine. The browser has none, so
   letting it form an opinion would mean two opinions about the same move and
   no way to tell which was right.

   Pieces are absolutely positioned and moved by transform. Not by left/top:
   those are laid out on the main thread every frame, which on a board this
   size stutters. A transform is composited, and that difference is most of
   how the thing feels. */

type Square = string
interface Legal { from: Square; to: Square }
interface Note { move?: string; label?: string; why?: string; lost?: number }

interface State {
  started: boolean
  fen?: string
  moves?: string[]
  played?: string[]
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
  spoken?: string
  verdict?: Note
}

/* Solid glyphs for both sides, told apart by colour rather than by outline.
   The outlined white set (♔♕♖) is a thin figure that vanishes against a dark
   board — chess.com uses a solid pair for the same reason. */
const GLYPH: Record<string, string> = {
  k: '♚', q: '♛', r: '♜', b: '♝', n: '♞', p: '♟',
}
const FILES = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h']
const VALUE: Record<string, number> = { p: 1, n: 3, b: 3, r: 5, q: 9, k: 0 }

function readFen(fen: string): Record<Square, string> {
  const board: Record<Square, string> = {}
  fen.split(' ')[0].split('/').forEach((row, i) => {
    const rank = 8 - i
    let file = 0
    for (const ch of row) {
      if (ch >= '1' && ch <= '8') file += Number(ch)
      else { board[`${FILES[file]}${rank}`] = ch; file += 1 }
    }
  })
  return board
}

function captured(board: Record<Square, string>) {
  const full: Record<string, number> = { p: 8, n: 2, b: 2, r: 2, q: 1, k: 1 }
  const left: Record<string, number> = {}
  for (const piece of Object.values(board)) left[piece] = (left[piece] ?? 0) + 1
  const gone = { white: [] as string[], black: [] as string[] }
  for (const [kind, count] of Object.entries(full)) {
    for (let i = 0; i < count - (left[kind.toUpperCase()] ?? 0); i++) gone.black.push(kind.toUpperCase())
    for (let i = 0; i < count - (left[kind] ?? 0); i++) gone.white.push(kind)
  }
  const score = (l: string[]) => l.reduce((n, p) => n + (VALUE[p.toLowerCase()] ?? 0), 0)
  return { ...gone, edge: score(gone.white) - score(gone.black) }
}

/* Play a move on the local board, so the piece lands the instant it is
   dropped rather than after the round trip.

   The server is only three hundred milliseconds away, but direct manipulation
   has no tolerance for that: you release a piece, it springs back to where it
   started, and then teleports to the destination. It reads as lag at any
   speed, because the thing you did was undone in front of you.

   This is an approximation that the server's answer overwrites a moment later.
   Castling and promotion are handled because they are visible; en passant is
   left to be corrected, since a pawn lingering for a third of a second is a
   smaller wrong than the alternative. */
function playLocally(board: Record<Square, string>, from: Square, to: Square) {
  const next = { ...board }
  const piece = next[from]
  if (!piece) return board
  delete next[from]

  const isPawn = piece.toLowerCase() === 'p'
  const isKing = piece.toLowerCase() === 'k'
  const rank = Number(to[1])

  next[to] = isPawn && (rank === 8 || rank === 1)
    ? (piece === 'P' ? 'Q' : 'q')      // promotion is a queen unless told otherwise
    : piece

  if (isKing && Math.abs(FILES.indexOf(from[0]) - FILES.indexOf(to[0])) === 2) {
    // Castling: the rook has to come too, or the board shows a king that
    // teleported past a rook still sitting in the corner.
    const kingside = FILES.indexOf(to[0]) > FILES.indexOf(from[0])
    const rookFrom = `${kingside ? 'h' : 'a'}${rank}`
    const rookTo = `${kingside ? 'f' : 'd'}${rank}`
    if (next[rookFrom]) { next[rookTo] = next[rookFrom]; delete next[rookFrom] }
  }
  return next
}

const VERDICT_STYLE: Record<string, string> = {
  blunder: 'text-[#ff4d6a]', mistake: 'text-[#ffa53d]', inaccuracy: 'text-[#ffd24d]',
  best: 'text-[#6be0ad]', checkmate: 'text-[#6be0ad]', fine: 'text-cyan/45',
}
const MARK: Record<string, string> = {
  blunder: '??', mistake: '?', inaccuracy: '?!', best: '!', checkmate: '#',
}

function Chess({ onBack }: { onBack: () => void }) {
  const [state, setState] = useState<State>({ started: false })
  const [from, setFrom] = useState<Square | null>(null)
  const [said, setSaid] = useState('')
  const [busy, setBusy] = useState(false)
  const [level, setLevel] = useState(5)
  const [colour, setColour] = useState<'white' | 'black'>('white')
  const [shake, setShake] = useState(false)
  const [muted, setMuted] = useState(false)
  const [solid, setSolid] = useState(true)   // 3D by default; it is the better board
  const [drag, setDrag] = useState<{ square: Square; x: number; y: number } | null>(null)
  const [hover, setHover] = useState<Square | null>(null)
  // The suggested move, shown on the board. Cleared as soon as one is made.
  const [hintMove, setHintMove] = useState<{ from: Square; to: Square } | null>(null)
  // Shown while the server is answering. Cleared by its reply.
  const [guess, setGuess] = useState<Record<Square, string> | null>(null)
  const [guessMove, setGuessMove] = useState<string>('')
  const boardRef = useRef<HTMLDivElement>(null)
  const previous = useRef<Record<Square, string>>({})

  /* Say it out loud, in Jarvis's own voice.

     The board talks to its own REST route rather than through the
     orchestrator, which is right — a move should not cost a model turn — but
     it means nothing reaches the speech pipeline on its own. So the commentary
     is sent to the same /api/tts the rest of the console uses, character layer
     and all.

     Only when it is notable. Speaking every verdict aloud is the wallpaper
     problem again, and worse out loud than on screen. */
  const voice = useRef<HTMLAudioElement | null>(null)
  const speak = useCallback(async (text: string) => {
    if (!text.trim() || muted) return
    try {
      const body = new URLSearchParams({ text: text.slice(0, 400), locale: 'en' })
      const res = await fetch('/api/tts', { method: 'POST', body })
      if (!res.ok) return
      const url = URL.createObjectURL(await res.blob())
      voice.current?.pause()
      const audio = new Audio(url)
      voice.current = audio
      audio.volume = 0.9
      // Revoked on end, or a long game leaks a blob per move.
      audio.onended = () => URL.revokeObjectURL(url)
      await audio.play().catch(() => undefined)
    } catch {
      /* Speech is an enhancement; losing it must not interrupt the game. */
    }
  }, [muted])

  const refresh = useCallback(async () => {
    const res = await fetch('/api/games/chess').catch(() => null)
    if (res?.ok) setState(await res.json())
  }, [])
  useEffect(() => { void refresh() }, [refresh])

  const truth = useMemo(() => (state.fen ? readFen(state.fen) : {}), [state.fen])
  const board = guess ?? truth
  const taken = useMemo(() => captured(board), [board])

  /* Identity, so a piece can be animated. Keyed by square, the key changes the
     instant it moves: React mounts a new element, and a transform that never
     belonged to the same node cannot transition. Each piece keeps an id
     instead, handed along the move the server reported.

     Computed during render, not in an effect — an effect runs after the paint
     that already used the old mapping, so the first frame still keys the
     arriving piece as new and nothing slides. */
  const ids = useRef<Record<Square, number>>({})
  const nextId = useRef(1)
  const seen = useRef('')

  const placement = useMemo(() => {
    const held = { ...ids.current }
    const fingerprint = (state.moves ?? []).join(',')
    if (fingerprint !== seen.current) {
      seen.current = fingerprint
      // Both halves of the exchange, in order. Applying only the last one
      // animates the reply and teleports your own move.
      for (const uci of state.played ?? []) {
        const a = uci.slice(0, 2)
        const b = uci.slice(2, 4)
        if (held[a] === undefined) continue
        delete held[b]
        held[b] = held[a]
        delete held[a]
      }
    }
    if (guessMove) {
      const a = guessMove.slice(0, 2)
      const b = guessMove.slice(2, 4)
      if (held[a] !== undefined) { delete held[b]; held[b] = held[a]; delete held[a] }
    }
    for (const square of Object.keys(board)) {
      if (held[square] === undefined) held[square] = nextId.current++
    }
    for (const square of Object.keys(held)) if (!board[square]) delete held[square]
    ids.current = held
    return held
  }, [board, state.moves, state.played, guessMove])

  useEffect(() => {
    const before = previous.current
    previous.current = board
    if (muted || !state.started || Object.keys(before).length === 0) return
    soundFor({
      capture: Object.keys(board).length < Object.keys(before).length,
      check: Boolean(state.check),
      castle: false,
      mine: true,
      verdict: state.verdict?.label,
    })()
  }, [board, muted, state.started, state.check, state.verdict?.label])

  useEffect(() => { if (state.outcome && !muted) endSound() }, [state.outcome, muted])

  const start = async () => {
    unlock()   // inside the gesture: a context made later is born suspended
    setBusy(true); setSaid('')
    const res = await fetch('/api/games/chess/new', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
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
    setHintMove(null)
    // Land it now; the server's answer replaces this in a moment.
    setGuess(playLocally(truth, move.slice(0, 2), move.slice(2, 4)))
    setGuessMove(move)
    const res = await fetch('/api/games/chess/move', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ move }),
    }).catch(() => null)
    if (res?.ok) {
      const data: State = await res.json()
      setGuess(null); setGuessMove('')
      setState(data); setSaid(data.said ?? '')
      // The spoken form expands the notation; the panel keeps it dense.
      if (data.notable) void speak(data.spoken || data.said || '')
    } else {
      setGuess(null); setGuessMove('')
      setSaid('That move is not legal here.')
      if (!muted) illegalSound()
      setShake(true); setTimeout(() => setShake(false), 320)
    }
    setFrom(null); setBusy(false)
  }

  const legalFrom = new Set((state.legal ?? []).map((m) => m.from))
  const active = drag?.square ?? from
  const targets = new Set((state.legal ?? []).filter((m) => m.from === active).map((m) => m.to))
  const shown = guessMove || state.last || ''
  const lastFrom = shown.slice(0, 2)
  const lastTo = shown.slice(2, 4)

  const flipped = state.human === 'black'
  const ranks = flipped ? [1, 2, 3, 4, 5, 6, 7, 8] : [8, 7, 6, 5, 4, 3, 2, 1]
  const files = flipped ? [...FILES].reverse() : FILES

  /* Percentages, so a square is the same transform at any board size. */
  const at = (square: Square) => ({
    x: files.indexOf(square[0]) * 100,
    y: ranks.indexOf(Number(square[1])) * 100,
  })

  /* Which square a pointer is over, measured from the element rather than a
     stored size, so it stays right if the window is resized mid-drag. */
  const squareAt = (clientX: number, clientY: number): Square | null => {
    const box = boardRef.current?.getBoundingClientRect()
    if (!box) return null
    const file = Math.floor(((clientX - box.left) / box.width) * 8)
    const rank = Math.floor(((clientY - box.top) / box.height) * 8)
    if (file < 0 || file > 7 || rank < 0 || rank > 7) return null
    return `${files[file]}${ranks[rank]}`
  }

  const playable = Boolean(state.humans_turn) && !state.outcome && !busy

  const onPointerDown = (square: Square, e: React.PointerEvent) => {
    unlock()
    if (!playable) return
    if (from && targets.has(square)) { void send(`${from}${square}`); return }
    if (!legalFrom.has(square)) { setFrom(null); return }
    e.preventDefault()
    setFrom(square)
    setDrag({ square, x: e.clientX, y: e.clientY })
  }

  const onPointerMove = (e: React.PointerEvent) => {
    if (!drag) return
    setDrag({ ...drag, x: e.clientX, y: e.clientY })
    setHover(squareAt(e.clientX, e.clientY))
  }

  const onPointerUp = (e: React.PointerEvent) => {
    if (!drag) return
    const landed = squareAt(e.clientX, e.clientY)
    const held = drag.square
    setDrag(null); setHover(null)
    if (landed && landed !== held && targets.has(landed)) { void send(`${held}${landed}`); return }
    // Released on the square it started on: treat it as a click and leave the
    // piece selected, so tapping the destination still works.
    if (landed !== held) setFrom(null)
  }

  const idle = !state.started || Boolean(state.outcome)
  const box = boardRef.current?.getBoundingClientRect()
  const cell = box ? box.width / 8 : 0

  return (
    <div className="pointer-events-auto absolute inset-0 z-20 flex flex-col bg-[#02090d]/95 backdrop-blur-sm">
      <div className="flex flex-wrap items-center gap-3 border-b border-cyan/15 px-5 pb-3 pt-[4.5rem]">
        <button onClick={onBack}
          className="tracking-hud hud-clip min-h-9 border border-cyan/25 px-3 text-[11px] text-cyan/60 transition hover:border-cyan hover:text-cyan">
          ‹ GAMES
        </button>
        <span className="tracking-hud text-[11px] text-cyan/60">CHESS</span>
        {/* Always visible. Hiding these once a game starts means the only way
            back to them is to finish the game — and pressing New game then
            silently reuses whatever was chosen last, which is how the controls
            appeared to have been removed. They take effect on the next New
            game rather than mid-play. */}
        <select
          value={colour} onChange={(e) => setColour(e.target.value as 'white' | 'black')}
          className="hud-clip min-h-9 border border-cyan/25 bg-[#04141b] px-2 text-[11px] text-cyan-100 outline-none">
          <option value="white">play white</option>
          <option value="black">play black</option>
        </select>
        <label className="flex items-center gap-2 text-[11px] text-cyan/55">
          level
          <input type="range" min={1} max={10} value={level}
            onChange={(e) => setLevel(Number(e.target.value))} className="w-32 accent-cyan" />
          <span className="w-4 font-mono text-cyan">{level}</span>
        </label>

        {!idle && (
          <span className="font-mono text-[11px] text-cyan/45">
            playing {state.human} · level {state.level} ·{' '}
            <span className={state.humans_turn ? 'text-cyan' : 'text-cyan/40'}>
              {state.humans_turn ? 'your move' : 'thinking…'}
            </span>
            {state.check && <span className="text-[#ff4d6a]"> · CHECK</span>}
          </span>
        )}

        <button onClick={start} disabled={busy}
          className="tracking-hud hud-clip min-h-9 border border-gold/50 px-4 text-[11px] font-semibold text-gold transition hover:bg-gold/15 disabled:opacity-40">
          {idle ? 'Start' : 'New game'}
        </button>
        {state.started && (
          <button
            onClick={async () => {
              const r = await fetch('/api/games/chess/hint').catch(() => null)
              if (!r?.ok) return
              const h = await r.json()
              setSaid(h.said)
              if (h.from && h.to) setHintMove({ from: h.from, to: h.to })
              void speak(h.spoken || h.said)
            }}
            disabled={!playable}
            className="tracking-hud hud-clip min-h-9 border border-cyan/25 px-3 text-[11px] text-cyan/70 transition hover:border-cyan disabled:opacity-30">
            Hint
          </button>
        )}
        <button onClick={() => setSolid((v) => !v)}
          className="tracking-hud hud-clip ml-auto min-h-9 border border-cyan/25 px-3 text-[11px] text-cyan/70 transition hover:border-cyan">
          {solid ? '3D' : '2D'}
        </button>
        <button onClick={() => { unlock(); setMuted((m) => !m) }}
          className="tracking-hud hud-clip min-h-9 border border-cyan/20 px-3 text-[11px] text-cyan/50 transition hover:border-cyan/50">
          {muted ? 'SOUND OFF' : 'SOUND ON'}
        </button>
      </div>

      {/* pb-32 keeps the board clear of the command bar, which floats over
          everything and was cutting the first rank off. */}
      <div className="flex min-h-0 flex-1 gap-5 px-5 pb-32 pt-4">
        <div className="relative w-2 shrink-0 overflow-hidden rounded-sm bg-[#0a2230]">
          <div className="absolute inset-x-0 bottom-0 bg-cyan/70 transition-all duration-700"
            style={{ height: `${Math.max(4, Math.min(96, 50 + taken.edge * 5))}%` }} />
        </div>

        <div className="flex min-h-0 flex-1 items-center justify-center">
          {solid ? (
            <div className={`h-full w-full ${shake ? 'animate-[wiggle_0.3s_ease-in-out]' : ''}`}>
              <ChessBoard3D
                board={board}
                ids={placement}
                files={files}
                ranks={ranks}
                selected={active}
                targets={targets}
                lastFrom={lastFrom}
                lastTo={lastTo}
                hintFrom={hintMove?.from}
                hintTo={hintMove?.to}
                onSquare={(square) => {
                  unlock()
                  if (!playable) return
                  if (from && targets.has(square)) { void send(`${from}${square}`); return }
                  setFrom(legalFrom.has(square) ? square : null)
                }}
                onDrag={(a, b) => {
                  unlock()
                  if (!playable) return
                  if (targets.has(b) || (state.legal ?? []).some((m) => m.from === a && m.to === b)) {
                    void send(`${a}${b}`)
                  } else {
                    setFrom(null)
                  }
                }}
                canLift={(square) => playable && legalFrom.has(square)}
                legal={state.legal ?? []}
              />
            </div>
          ) : (
          <div
            ref={boardRef}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            onPointerLeave={onPointerUp}
            className={`relative aspect-square touch-none select-none ${shake ? 'animate-[wiggle_0.3s_ease-in-out]' : ''}`}
            style={{ height: 'min(100%, 72vh)', maxWidth: '100%' }}>

            <div className="absolute inset-0 grid grid-cols-8 overflow-hidden rounded-sm border border-cyan/25 shadow-[0_0_80px_rgba(0,217,255,0.07)]">
              {ranks.map((rank) =>
                files.map((file) => {
                  const square = `${file}${rank}`
                  const dark = (FILES.indexOf(file) + rank) % 2 === 0
                  const wasLast = square === lastFrom || square === lastTo
                  return (
                    <div key={square}
                      onPointerDown={(e) => onPointerDown(square, e)}
                      className={`relative ${dark ? 'bg-[#071c25]' : 'bg-[#0d2f3d]'} ${
                        wasLast ? 'after:absolute after:inset-0 after:bg-cyan/10' : ''
                      } ${hover === square ? 'ring-2 ring-inset ring-cyan/50' : ''} ${
                        square === hintMove?.from || square === hintMove?.to
                          ? 'ring-2 ring-inset ring-[#6be0ad]'
                          : ''
                      }`}>
                      {file === files[0] && (
                        <span className="absolute left-1 top-0.5 font-mono text-[10px] text-cyan/20">{rank}</span>
                      )}
                      {rank === ranks[7] && (
                        <span className="absolute bottom-0.5 right-1 font-mono text-[10px] text-cyan/20">{file}</span>
                      )}
                    </div>
                  )
                }),
              )}
            </div>

            {active && (
              <div className="pointer-events-none absolute left-0 top-0 h-[12.5%] w-[12.5%] bg-gold/15 ring-2 ring-inset ring-gold/70"
                style={{ transform: `translate(${at(active).x}%, ${at(active).y}%)` }} />
            )}

            {[...targets].map((square) => (
              <div key={square}
                onPointerDown={(e) => onPointerDown(square, e)}
                className="absolute left-0 top-0 flex h-[12.5%] w-[12.5%] items-center justify-center"
                style={{ transform: `translate(${at(square).x}%, ${at(square).y}%)` }}>
                {board[square]
                  ? <span className="absolute inset-[7%] rounded-full ring-[3px] ring-cyan/70" />
                  : <span className="h-[24%] w-[24%] rounded-full bg-cyan/45 shadow-[0_0_12px_rgba(0,217,255,0.7)]" />}
              </div>
            ))}

            {Object.entries(board).map(([square, piece]) => {
              const white = piece === piece.toUpperCase()
              const dragging = drag?.square === square
              const home = at(square)
              /* While dragging the piece follows the pointer in pixels with the
                 transition off — a transition here makes it lag behind the
                 cursor like a balloon on a string. */
              const transform = dragging && box
                ? `translate(${drag.x - box.left - cell / 2}px, ${drag.y - box.top - cell / 2}px)`
                : `translate(${home.x}%, ${home.y}%)`
              return (
                <div key={placement[square] ?? `${piece}-${square}`}
                  onPointerDown={(e) => onPointerDown(square, e)}
                  className={`absolute left-0 top-0 flex h-[12.5%] w-[12.5%] items-center justify-center ${
                    dragging
                      ? 'z-30 cursor-grabbing'
                      : 'cursor-grab transition-transform duration-[240ms] ease-[cubic-bezier(0.22,1,0.36,1)]'
                  }`}
                  style={{ transform, fontSize: 'min(7vh, 5vw)', lineHeight: 1 }}>
                  <span
                    className={white ? 'text-[#eaf9ff]' : 'text-[#1d6c8a]'}
                    style={{
                      /* Light pieces get a glow, dark pieces an outline. Both
                         need separating from a board that is also blue, and a
                         flat fill alone does not manage it. */
                      textShadow: white
                        ? '0 0 10px rgba(120,225,255,0.5), 0 2px 3px rgba(0,0,0,0.65)'
                        : '0 0 2px #050f14, 0 0 7px rgba(0,0,0,0.95), 0 1px 0 rgba(150,235,255,0.3)',
                      transform: dragging ? 'scale(1.14)' : 'scale(1)',
                      transition: 'transform 120ms ease-out',
                    }}>
                    {GLYPH[piece.toLowerCase()]}
                  </span>
                </div>
              )
            })}

            {state.outcome && (
              <div className="absolute inset-0 grid place-items-center bg-[#02090d]/80 backdrop-blur-sm">
                <div className="tracking-hud border border-gold/60 bg-[#04141b]/90 px-6 py-4 text-center text-[14px] text-gold">
                  {state.outcome}
                </div>
              </div>
            )}
          </div>
          )}
        </div>

        <div className="flex min-h-0 w-80 shrink-0 flex-col gap-3">
          <div className="hud-panel hud-clip min-h-[5.5rem] p-3">
            <div className="tracking-hud pb-1.5 text-[10px] text-cyan/35">JARVIS</div>
            <div className={`text-[13px] leading-relaxed ${state.notable ? 'text-cyan-100' : 'text-cyan/55'}`}>
              {said || 'Start a game and play a move.'}
            </div>
          </div>

          <div className="hud-panel hud-clip p-3">
            <div className="tracking-hud pb-1.5 text-[10px] text-cyan/35">TAKEN</div>
            <div className="flex min-h-[1.6rem] flex-wrap gap-0.5 text-[20px] leading-none text-[#eaf9ff]">
              {taken.white.map((p, i) => <span key={`w${i}`}>{GLYPH[p.toLowerCase()]}</span>)}
            </div>
            <div className="mt-1 flex min-h-[1.6rem] flex-wrap gap-0.5 text-[20px] leading-none text-[#1d6c8a]">
              {taken.black.map((p, i) => <span key={`b${i}`}>{GLYPH[p.toLowerCase()]}</span>)}
            </div>
          </div>

          <div className="hud-panel hud-clip flex min-h-0 flex-1 flex-col p-3">
            <div className="tracking-hud pb-1.5 text-[10px] text-cyan/35">YOUR MOVES</div>
            <div className="min-h-0 flex-1 overflow-y-auto pr-1 font-mono text-[12px]">
              {(state.notes ?? []).length === 0 && <div className="text-cyan/25">nothing yet</div>}
              {(state.notes ?? []).map((note, i) => (
                <div key={i} title={note.why ?? ''} className="flex items-baseline gap-2 border-b border-cyan/5 py-1">
                  <span className="w-6 shrink-0 text-cyan/25">{i + 1}.</span>
                  <span className={`shrink-0 ${VERDICT_STYLE[note.label ?? 'fine'] ?? 'text-cyan/50'}`}>
                    {note.move}{MARK[note.label ?? ''] ?? ''}
                  </span>
                  {note.why && <span className="truncate text-[11px] text-cyan/30">{note.why}</span>}
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

/* The hub.

   Chess is the first game, not the only one, so the section is a shelf you
   pick from rather than a single board. Adding another means one entry here
   and one screen — the shelf does not need to know anything about how a game
   works.

   Games that are not built yet are listed and marked, rather than hidden. A
   shelf with one thing on it says the section is finished; a shelf that shows
   what is coming says what it is for. */

interface Title {
  id: string
  name: string
  blurb: string
  glyph: string
  ready: boolean
  /* Roughly how long a game runs, so the hub can say what you are committing
     to before you open it. */
  length?: string
}

//: Chess is listed by hand because it is the one game with its own engine,
//: its own board and its own endpoints. Everything else comes from the
//: server's catalogue, so a new game appears here by being registered there.
const CHESS: Title = {
  id: 'chess',
  name: 'CHESS',
  glyph: '♞',
  ready: true,
  blurb: 'Stockfish behind it. Jarvis judges every move and says why, out loud.',
  length: '15-40 min',
}

export default function Games() {
  const [open, setOpen] = useState<string | null>(null)
  const [titles, setTitles] = useState<Title[]>([CHESS])

  useEffect(() => {
    void (async () => {
      const r = await fetch('/api/games/play/catalogue').catch(() => null)
      if (!r?.ok) return
      const { titles: found } = await r.json()
      setTitles([
        CHESS,
        ...found.map((t: { id: string; name: string; glyph: string; blurb: string; length: string }) => ({
          id: t.id, name: t.name, glyph: t.glyph, blurb: t.blurb,
          length: t.length, ready: true,
        })),
      ])
    })()
  }, [])

  if (open === 'chess') return <Chess onBack={() => setOpen(null)} />
  if (open) return <Arena game={open} onBack={() => setOpen(null)} />

  return (
    <div className="pointer-events-auto absolute inset-0 z-20 flex flex-col bg-[#02090d]/95 backdrop-blur-sm">
      <div className="flex items-center gap-3 border-b border-cyan/15 px-5 pb-3 pt-[4.5rem]">
        <span className="tracking-hud text-[11px] text-cyan/60">GAMES</span>
        <span className="font-mono text-[11px] text-cyan/30">
          pick something to play
        </span>
      </div>

      <div className="grid min-h-0 flex-1 auto-rows-min grid-cols-[repeat(auto-fill,minmax(17rem,1fr))] gap-4 overflow-y-auto p-5 pb-32">
        {titles.map((title) => (
          <button
            key={title.id}
            onClick={() => title.ready && setOpen(title.id)}
            disabled={!title.ready}
            className={`hud-panel hud-clip group flex flex-col gap-2 p-4 text-left transition ${
              title.ready
                ? 'hover:border-cyan hover:bg-cyan/5'
                : 'cursor-default opacity-40'
            }`}
          >
            <div className="flex items-center gap-3">
              <span className="text-[30px] leading-none text-cyan/80">{title.glyph}</span>
              <span className="tracking-hud text-[13px] font-semibold text-cyan">
                {title.name}
              </span>
              {!title.ready && (
                <span className="tracking-hud ml-auto text-[9px] text-cyan/35">SOON</span>
              )}
            </div>
            <p className="text-[12px] leading-relaxed text-cyan/45">{title.blurb}</p>
            {title.length && (
              <span className="tracking-hud mt-auto text-[9px] text-cyan/30">{title.length}</span>
            )}
          </button>
        ))}
      </div>
    </div>
  )
}
