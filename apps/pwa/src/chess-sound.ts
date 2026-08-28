/* Sounds for the board, synthesised rather than shipped.

   Chess.com uses recorded samples. Recording our own would mean a licence
   question and half a megabyte of audio for six noises, so these are made with
   oscillators at the moment they play. That also lets them sit in the same
   register as the rest of Jarvis — a wooden click would be from a different
   application.

   Every sound is short, quiet and lands under 120ms. A board you play fast on
   punishes anything longer: the sounds start overlapping and it turns to mud. */

let ctx: AudioContext | null = null

/* Browsers refuse to start audio outside a user gesture, and a gesture means
   the handler itself — not an effect that runs after a fetch it triggered. A
   context created there is born suspended and every sound is silently dropped,
   which is exactly how this failed the first time.

   So unlock() is called from the click, and audio() only ever uses what that
   established. */
function make(): AudioContext | null {
  if (typeof window === 'undefined') return null
  const Ctor =
    window.AudioContext ??
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
  return Ctor ? new Ctor() : null
}

export function unlock(): void {
  if (!ctx) ctx = make()
  if (ctx?.state === 'suspended') void ctx.resume()
}

function audio(): AudioContext | null {
  if (!ctx) ctx = make()
  // Still worth trying: a tab that was backgrounded suspends the context again.
  if (ctx?.state === 'suspended') void ctx.resume()
  return ctx && ctx.state === 'running' ? ctx : ctx
}

interface Tone {
  freq: number
  /* Where the pitch ends up, for the drops and rises that carry meaning. */
  to?: number
  duration: number
  type?: OscillatorType
  gain?: number
  delay?: number
}

function play(tones: Tone[]) {
  const c = audio()
  if (!c) return
  const now = c.currentTime

  for (const t of tones) {
    const at = now + (t.delay ?? 0)
    const osc = c.createOscillator()
    const amp = c.createGain()

    osc.type = t.type ?? 'sine'
    osc.frequency.setValueAtTime(t.freq, at)
    if (t.to !== undefined) {
      osc.frequency.exponentialRampToValueAtTime(Math.max(1, t.to), at + t.duration)
    }

    /* A hard start clicks and a hard stop pops, so both ends are ramped. The
       attack is deliberately near-instant: a chess move is a discrete event
       and a slow fade-in makes it feel late. */
    const peak = t.gain ?? 0.16
    amp.gain.setValueAtTime(0.0001, at)
    amp.gain.exponentialRampToValueAtTime(peak, at + 0.006)
    amp.gain.exponentialRampToValueAtTime(0.0001, at + t.duration)

    osc.connect(amp)
    amp.connect(c.destination)
    osc.start(at)
    osc.stop(at + t.duration + 0.02)
  }
}

/* A soft landing. The commonest sound by far, so it is the quietest and the
   shortest — anything characterful becomes irritating by move forty. */
export const moveSound = () =>
  play([{ freq: 420, to: 300, duration: 0.07, type: 'triangle', gain: 0.11 }])

/* Jarvis moving. Lower than yours, so you can tell whose move landed without
   looking up from the board. */
export const replySound = () =>
  play([{ freq: 300, to: 220, duration: 0.08, type: 'triangle', gain: 0.1 }])

/* Something was taken. Two components: the click of the landing and a short
   noise-like edge above it. */
export const captureSound = () =>
  play([
    { freq: 200, to: 120, duration: 0.09, type: 'square', gain: 0.09 },
    { freq: 900, to: 400, duration: 0.05, type: 'sawtooth', gain: 0.05 },
  ])

/* Check. Rising, because it is a question being asked of you. */
export const checkSound = () =>
  play([
    { freq: 520, to: 780, duration: 0.1, type: 'sine', gain: 0.14 },
    { freq: 780, duration: 0.08, type: 'sine', gain: 0.1, delay: 0.09 },
  ])

/* Castling: two sounds, because it is two pieces. */
export const castleSound = () =>
  play([
    { freq: 380, to: 300, duration: 0.06, type: 'triangle', gain: 0.1 },
    { freq: 330, to: 260, duration: 0.07, type: 'triangle', gain: 0.1, delay: 0.07 },
  ])

/* A blunder. Falling and slightly dissonant — it should land badly without
   being a buzzer, because the point is to notice, not to be scolded. */
export const blunderSound = () =>
  play([
    { freq: 300, to: 150, duration: 0.22, type: 'sawtooth', gain: 0.08 },
    { freq: 208, to: 104, duration: 0.22, type: 'sine', gain: 0.06 },
  ])

/* Finding the best move. A small rising third; pleasant, over quickly. */
export const goodSound = () =>
  play([
    { freq: 660, duration: 0.07, type: 'sine', gain: 0.1 },
    { freq: 880, duration: 0.1, type: 'sine', gain: 0.09, delay: 0.06 },
  ])

export const startSound = () =>
  play([
    { freq: 330, duration: 0.08, type: 'sine', gain: 0.09 },
    { freq: 440, duration: 0.08, type: 'sine', gain: 0.09, delay: 0.07 },
    { freq: 660, duration: 0.14, type: 'sine', gain: 0.1, delay: 0.14 },
  ])

export const endSound = () =>
  play([
    { freq: 440, duration: 0.12, type: 'sine', gain: 0.1 },
    { freq: 330, duration: 0.12, type: 'sine', gain: 0.1, delay: 0.11 },
    { freq: 220, duration: 0.28, type: 'sine', gain: 0.11, delay: 0.22 },
  ])

export const illegalSound = () =>
  play([{ freq: 180, to: 150, duration: 0.09, type: 'square', gain: 0.07 }])

/* Which sound a completed move deserves. Kept here rather than in the
   component so the board only has to say what happened, not decide how it
   should sound. */
export function soundFor(opts: {
  capture: boolean
  check: boolean
  castle: boolean
  mine: boolean
  verdict?: string
}) {
  if (opts.verdict === 'blunder' || opts.verdict === 'mistake') return blunderSound
  if (opts.check) return checkSound
  if (opts.castle) return castleSound
  if (opts.capture) return captureSound
  if (opts.verdict === 'best') return goodSound
  return opts.mine ? moveSound : replySound
}
