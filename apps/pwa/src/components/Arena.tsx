import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import ArenaBoard3D, { type Style } from './ArenaBoard3D'
import {
  blunderSound, endSound, goodSound, illegalSound, moveSound, replySound,
  startSound, unlock,
} from '../chess-sound'

/* The screen for every game that is not chess.

   It decides nothing about the game. Which moves are legal, whether one was a
   blunder, what should have been played — all of it arrives from the server,
   because the browser has no engine and a second opinion with nothing behind
   it is worse than none. */

interface Legal { notation: string; squares: number[]; move: number | number[] }
interface Note { move?: string; label?: string; why?: string; lost?: number; best?: string }

interface State {
  started: boolean
  game?: string
  cells?: number[]
  rows?: number
  cols?: number
  input?: 'cell' | 'column' | 'path'
  board?: Style
  sides?: string[]
  turn?: 'first' | 'second'
  human?: 'first' | 'second'
  humans_turn?: boolean
  level?: number
  legal?: Legal[]
  moves?: string[]
  played?: number[][]
  outcome?: string
  notes?: Note[]
  said?: string
  notable?: boolean
  verdict?: Note
  reply?: string
}

const VERDICT_STYLE: Record<string, string> = {
  blunder: 'text-[#ff4d6a]', mistake: 'text-[#ffa53d]', inaccuracy: 'text-[#ffd24d]',
  best: 'text-[#6be0ad]', win: 'text-[#6be0ad]', fine: 'text-cyan/45',
}
const MARK: Record<string, string> = {
  blunder: '??', mistake: '?', inaccuracy: '?!', best: '!', win: '#',
}

export default function Arena({ game, onBack }: { game: string; onBack: () => void }) {
  const [state, setState] = useState<State>({ started: false })
  const [said, setSaid] = useState('')
  const [busy, setBusy] = useState(false)
  const [level, setLevel] = useState(5)
  const [side, setSide] = useState<'first' | 'second'>('first')
  const [selected, setSelected] = useState<number | null>(null)
  const [hint, setHint] = useState<number[]>([])
  const [muted, setMuted] = useState(false)
  const [title, setTitle] = useState<{ name: string; sides: string[] } | null>(null)
  const spoken = useRef<string>('')

  const speak = useCallback(async (text: string) => {
    if (!text || muted) return
    if (spoken.current === text) return
    spoken.current = text
    await fetch('/api/tts', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ text }),
    }).catch(() => null)
  }, [muted])

  const load = useCallback(async () => {
    const r = await fetch(`/api/games/play/${game}`).catch(() => null)
    if (!r?.ok) return
    const data: State & { name?: string; sides?: string[] } = await r.json()
    setState(data)
    if (data.name && data.sides) setTitle({ name: data.name, sides: data.sides })
    if (data.level) setLevel(data.level)
    if (data.human) setSide(data.human)
  }, [game])

  useEffect(() => { void load() }, [load])

  useEffect(() => {
    // The catalogue knows the display name even before a game is started.
    void (async () => {
      const r = await fetch('/api/games/play/catalogue').catch(() => null)
      if (!r?.ok) return
      const { titles } = await r.json()
      const found = titles.find((t: { id: string }) => t.id === game)
      if (found) setTitle({ name: found.name, sides: found.sides })
    })()
  }, [game])

  const legal = state.legal ?? []
  const cells = state.cells ?? []
  const playable = state.started && state.humans_turn && !state.outcome && !busy

  /* Which squares can be played right now.

     For a game where you move a piece, that means the pieces you may pick up
     until one is picked, and then only where it can go. Showing every legal
     destination for every piece at once is thirty rings on a board and reads
     as noise. */
  const origins = useMemo(
    () => new Set(legal.map((m) => m.squares[0]).filter((s) => s !== undefined)),
    [legal],
  )
  const targets = useMemo(() => {
    if (state.input !== 'path') return new Set(legal.map((m) => m.squares[m.squares.length - 1]))
    if (selected === null) return origins
    return new Set(
      legal.filter((m) => m.squares[0] === selected).map((m) => m.squares[m.squares.length - 1]),
    )
  }, [legal, state.input, selected, origins])

  const lastSquares = useMemo(() => (state.played ?? []).flat(), [state.played])

  const send = useCallback(async (body: Record<string, unknown>) => {
    if (!playable) return
    setBusy(true)
    setHint([])
    setSelected(null)
    const r = await fetch(`/api/games/play/${game}/move`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body),
    }).catch(() => null)
    setBusy(false)

    if (!r?.ok) {
      if (!muted) illegalSound()
      setSaid(r ? (await r.json().catch(() => ({}))).detail ?? 'That will not go there.' : '')
      return
    }
    const data: State = await r.json()
    setState(data)
    setSaid(data.said ?? '')

    if (!muted) {
      const label = data.verdict?.label
      if (label === 'blunder' || label === 'mistake') blunderSound()
      else if (label === 'best' || label === 'win') goodSound()
      else moveSound()
      if (data.reply) window.setTimeout(replySound, 220)
      if (data.outcome) window.setTimeout(endSound, 460)
    }
    if (data.said) void speak(data.said)
  }, [game, muted, playable, speak])

  const onCell = useCallback((index: number) => {
    unlock()
    if (!playable) return

    if (state.input === 'column') {
      const col = index % (state.cols ?? 7)
      const move = legal.find((m) => m.move === col)
      if (move) void send({ move: move.move })
      return
    }

    if (state.input === 'path') {
      if (selected !== null) {
        const move = legal.find(
          (m) => m.squares[0] === selected && m.squares[m.squares.length - 1] === index,
        )
        if (move) { void send({ move: move.move }); return }
      }
      setSelected(origins.has(index) ? index : null)
      return
    }

    const move = legal.find((m) => m.squares[m.squares.length - 1] === index)
    if (move) void send({ move: move.move })
  }, [legal, origins, playable, selected, send, state.cols, state.input])

  const begin = useCallback(async () => {
    unlock()
    setBusy(true)
    setHint([])
    setSaid('')
    const r = await fetch(`/api/games/play/${game}/new`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ side, level }),
    }).catch(() => null)
    setBusy(false)
    if (!r?.ok) return
    const data: State = await r.json()
    setState(data)
    setSaid(data.said ?? '')
    if (!muted) startSound()
    if (data.said) void speak(data.said)
  }, [game, level, muted, side, speak])

  const askHint = useCallback(async () => {
    const r = await fetch(`/api/games/play/${game}/hint`).catch(() => null)
    if (!r?.ok) return
    const h = await r.json()
    setSaid(h.said)
    setHint(h.squares ?? [])
    void speak(h.said)
  }, [game, speak])

  const notes = state.notes ?? []
  const name = title?.name ?? game.toUpperCase()

  return (
    <div className="pointer-events-auto absolute inset-0 z-20 flex flex-col bg-[#02090d]/97 backdrop-blur-sm">
      <div className="flex flex-wrap items-center gap-2 border-b border-cyan/15 px-5 pb-3 pt-[4.5rem]">
        <button onClick={onBack}
          className="tracking-hud hud-clip min-h-9 border border-cyan/25 px-3 text-[11px] text-cyan/70 transition hover:border-cyan">
          ← GAMES
        </button>
        <span className="tracking-hud text-[12px] font-semibold text-cyan">{name}</span>

        <span className="tracking-hud ml-3 text-[10px] text-cyan/40">YOU</span>
        <div className="flex">
          {(['first', 'second'] as const).map((which, i) => (
            <button key={which} onClick={() => setSide(which)}
              className={`min-h-9 border px-3 text-[11px] transition ${
                side === which ? 'border-cyan bg-cyan/10 text-cyan' : 'border-cyan/20 text-cyan/50'
              }`}>
              {title?.sides?.[i] ?? which}
            </button>
          ))}
        </div>

        <span className="tracking-hud ml-2 text-[10px] text-cyan/40">LEVEL</span>
        <input type="range" min={1} max={10} value={level}
          onChange={(e) => setLevel(Number(e.target.value))}
          className="h-1 w-24 accent-[#00d9ff]" />
        <span className="w-4 font-mono text-[11px] text-cyan/70">{level}</span>

        <button onClick={begin} disabled={busy}
          className="tracking-hud hud-clip min-h-9 border border-cyan/25 px-3 text-[11px] text-cyan/70 transition hover:border-cyan disabled:opacity-30">
          {state.started ? 'NEW GAME' : 'START'}
        </button>
        {state.started && (
          <button onClick={askHint} disabled={!playable}
            className="tracking-hud hud-clip min-h-9 border border-cyan/25 px-3 text-[11px] text-cyan/70 transition hover:border-cyan disabled:opacity-30">
            HINT
          </button>
        )}
        <button onClick={() => { unlock(); setMuted((m) => !m) }}
          className="tracking-hud hud-clip ml-auto min-h-9 border border-cyan/20 px-3 text-[11px] text-cyan/50 transition hover:border-cyan/50">
          {muted ? 'SOUND OFF' : 'SOUND ON'}
        </button>
      </div>

      <div className="flex min-h-0 flex-1 gap-5 px-5 pb-32 pt-4">
        <div className="flex min-h-0 flex-1 items-center justify-center">
          {state.started ? (
            <ArenaBoard3D
              rows={state.rows ?? 8}
              cols={state.cols ?? 8}
              cells={cells}
              style={state.board ?? 'checker'}
              game={game}
              legalSquares={playable ? targets : new Set()}
              hint={hint}
              last={lastSquares}
              selected={selected}
              onCell={onCell}
            />
          ) : (
            <p className="max-w-sm text-center text-[13px] leading-relaxed text-cyan/40">
              Pick a side and a level, then start. Jarvis judges every move you
              make and says what was better.
            </p>
          )}
        </div>

        <div className="hud-panel hud-clip flex w-72 shrink-0 flex-col gap-3 p-4">
          <span className="tracking-hud text-[10px] text-cyan/40">JARVIS</span>
          <p className="min-h-[4rem] text-[12px] leading-relaxed text-cyan/75">
            {said || 'Waiting for a move.'}
          </p>

          {state.outcome && (
            <p className="tracking-hud text-[12px] text-[#6be0ad]">{state.outcome.toUpperCase()}</p>
          )}

          <div className="mt-1 min-h-0 flex-1 overflow-y-auto">
            <span className="tracking-hud text-[10px] text-cyan/40">MOVES</span>
            <div className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 font-mono text-[11px]">
              {(state.moves ?? []).map((move, i) => {
                const mine = (state.human === 'first') === (i % 2 === 0)
                const note = mine ? notes[Math.floor(i / 2)] : undefined
                return (
                  // A keyed Fragment, not a bare one: two cells of a grid come
                  // from each move, and a bare fragment cannot carry the key
                  // React needs to tell one row from another.
                  <Fragment key={i}>
                    <span className="text-cyan/25">{i + 1}</span>
                    <span className={note ? VERDICT_STYLE[note.label ?? 'fine'] : 'text-cyan/60'}>
                      {move}
                      {note?.label && MARK[note.label] ? ` ${MARK[note.label]}` : ''}
                    </span>
                  </Fragment>
                )
              })}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
