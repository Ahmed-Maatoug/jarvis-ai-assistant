import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LANGS, setLanguage } from '../i18n'
import { useStore, type AssistantState, type ConfirmReq } from '../store'

const STATE_TONE: Record<AssistantState, string> = {
  idle: 'text-cyan',
  listening: 'text-[color:var(--color-ok)]',
  thinking: 'text-gold',
  speaking: 'text-cyan',
  offline: 'text-[color:var(--color-danger)]',
}

/* ── Corner brackets ─────────────────────────────────────────────────── */
export function Brackets() {
  const c = 'absolute w-16 h-16 border-cyan/45 pointer-events-none'
  return (
    <>
      <div className={`${c} top-4 left-4 border-t-2 border-l-2`} />
      <div className={`${c} top-4 right-4 border-t-2 border-r-2`} />
      <div className={`${c} bottom-4 left-4 border-b-2 border-l-2`} />
      <div className={`${c} bottom-4 right-4 border-b-2 border-r-2`} />
    </>
  )
}

/* ── Top status rail ─────────────────────────────────────────────────── */
export function StatusRail({
  view,
  onView,
}: {
  view?: 'console' | 'workshop' | 'assembly' | 'chemicals' | 'lab' | 'video' | 'games' | 'skills'
  onView?: (v: 'console' | 'workshop' | 'assembly' | 'chemicals' | 'lab' | 'video' | 'games' | 'skills') => void
} = {}) {
  const { t, i18n } = useTranslation()
  const { state, connected, tokensIn, tokensOut, latencyMs } = useStore()
  const [clock, setClock] = useState('')

  useEffect(() => {
    const tick = () =>
      setClock(
        new Date().toLocaleTimeString(i18n.language, {
          hour: '2-digit',
          minute: '2-digit',
          second: '2-digit',
        }),
      )
    tick()
    const id = setInterval(tick, 1000)
    return () => clearInterval(id)
  }, [i18n.language])

  return (
    <header className="pointer-events-auto absolute inset-x-0 top-0 z-30 flex items-center justify-between gap-4 px-8 py-5">
      <div className="flex items-baseline gap-4">
        <span className="tracking-hud text-glow text-2xl font-bold text-cyan animate-flicker">
          J.A.R.V.I.S
        </span>
        <span className={`tracking-hud text-xs font-semibold ${STATE_TONE[state]}`}>
          ● {connected ? t(state) : t('offline')}
        </span>
      </div>

      <div className="flex items-center gap-6 font-mono text-[11px] text-cyan/65">
        {onView && (
          <div className="flex gap-1">
            {(['console', 'workshop', 'assembly', 'chemicals', 'lab', 'video', 'games', 'skills'] as const).map((v) => (
              <button
                key={v}
                onClick={() => onView(v)}
                className={`tracking-hud min-h-9 border px-3 text-[10px] font-semibold transition ${
                  view === v
                    ? 'border-cyan bg-cyan/15 text-cyan text-glow'
                    : 'border-cyan/20 text-cyan/45 hover:border-cyan/50 hover:text-cyan/80'
                }`}
              >
                {t(v)}
              </button>
            ))}
          </div>
        )}
        <Metric label={t('latency')} value={latencyMs ? `${latencyMs}ms` : '—'} />
        <Metric label={t('tokens')} value={`${tokensIn}↓ ${tokensOut}↑`} />
        <span className="text-glow tabular-nums text-cyan/85">{clock}</span>
        <LanguageSwitch />
      </div>
    </header>
  )
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <span className="hidden sm:inline">
      <span className="text-cyan/40">{label} </span>
      <span className="tabular-nums text-cyan/85">{value}</span>
    </span>
  )
}

function LanguageSwitch() {
  const { i18n } = useTranslation()
  return (
    <div className="flex gap-1">
      {LANGS.map((l) => (
        <button
          key={l.code}
          onClick={() => setLanguage(l.code)}
          className={`min-h-9 min-w-9 border px-2 text-xs transition ${
            i18n.language === l.code
              ? 'border-cyan bg-cyan/15 text-cyan text-glow'
              : 'border-cyan/20 text-cyan/45 hover:border-cyan/50 hover:text-cyan/80'
          }`}
        >
          {l.label}
        </button>
      ))}
    </div>
  )
}

/* ── Transcript ──────────────────────────────────────────────────────── */
export function Transcript() {
  const { t } = useTranslation()
  const turns = useStore((s) => s.turns)
  const endRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [turns])

  if (!turns.length) return null

  return (
    <div className="pointer-events-auto absolute bottom-32 left-1/2 z-20 max-h-[42vh] w-[min(760px,90vw)] -translate-x-1/2 overflow-y-auto px-1">
      <div className="flex flex-col gap-3">
        {turns.map((turn) => (
          <article
            key={turn.id}
            className={`hud-panel hud-clip hud-edge animate-sweep px-5 py-3 ${
              turn.role === 'user' ? 'ml-auto max-w-[80%]' : 'mr-auto max-w-[88%]'
            }`}
          >
            <div
              className={`tracking-hud mb-1 text-[10px] font-semibold ${
                turn.role === 'user' ? 'text-gold/80' : 'text-cyan/70'
              }`}
            >
              {turn.role === 'user' ? t('you') : t('jarvis')}
            </div>
            <p className="whitespace-pre-wrap text-[15px] leading-relaxed text-cyan-100/90">
              {turn.text}
              {turn.streaming && (
                <span className="ml-0.5 inline-block h-4 w-2 translate-y-0.5 animate-pulse bg-cyan" />
              )}
            </p>
          </article>
        ))}
        <div ref={endRef} />
      </div>
    </div>
  )
}

/* ── Command bar ─────────────────────────────────────────────────────── */
/* ── Activity log ────────────────────────────────────────────────────── */
export function ActivityLog() {
  const activity = useStore((s) => s.activity)
  const recent = activity.slice(-7)
  if (!recent.length) return null

  return (
    <aside className="pointer-events-none absolute left-6 top-24 z-20 hidden w-64 flex-col gap-1 sm:flex">
      <div className="tracking-hud mb-1 text-[10px] text-cyan/40">ACTIVITY</div>
      {recent.map((a) => (
        <div
          key={a.id}
          className="animate-sweep font-mono text-[11px] text-cyan/60"
          title={new Date(a.ts).toLocaleTimeString()}
        >
          {a.kind === 'tool_start' ? (
            <>
              <span className="text-gold">▶</span> {a.tool?.replace(/^mcp__/, '').replace(/__/, '.')}
            </>
          ) : a.kind === 'interrupted' ? (
            <>
              <span className="text-[color:var(--color-danger)]">■</span> interrupted
            </>
          ) : (
            <>
              <span className="text-cyan/40">·</span> {a.kind}
            </>
          )}
        </div>
      ))}
    </aside>
  )
}

/* ── Command bar ─────────────────────────────────────────────────────── */
export function CommandBar({
  onSend,
  onToggleLive,
  live,
  listenState,
  error,
  busy,
}: {
  onSend: (text: string) => void
  onToggleLive: () => void
  live: boolean
  listenState: 'off' | 'calibrating' | 'idle' | 'speaking'
  error?: string | null
  busy?: boolean
}) {
  const { t, i18n } = useTranslation()
  const [value, setValue] = useState('')

  const submit = () => {
    const text = value.trim()
    if (!text) return
    onSend(text)
    setValue('')
  }

  const hint = error
    ? error
    : busy
      ? t('transcribing')
      : listenState === 'calibrating'
        ? t('calibrating')
        : listenState === 'speaking'
          ? t('hearing')
          : live
            ? t('liveOn')
            : null

  const hearing = listenState === 'speaking'

  return (
    <div className="pointer-events-auto absolute inset-x-0 bottom-0 z-30 flex flex-col items-center gap-2 px-6 pb-8">
      {hint && (
        <div
          className={`tracking-hud px-3 py-1 text-[11px] ${
            error ? 'text-[color:var(--color-danger)]' : 'text-cyan/70'
          }`}
        >
          {hint}
        </div>
      )}
      <div className="hud-panel hud-clip hud-edge flex w-[min(760px,92vw)] items-center gap-3 px-3 py-2">
        {/* Live conversation toggle — tap once, then just talk. */}
        <button
          onClick={onToggleLive}
          aria-label={live ? 'Stop listening' : 'Start conversation'}
          className={`relative grid h-14 w-14 shrink-0 place-items-center rounded-full border-2 transition ${
            hearing
              ? 'border-[color:var(--color-ok)] bg-[color:var(--color-ok)]/20'
              : live
                ? 'border-cyan bg-cyan/15'
                : 'border-cyan/50 bg-cyan/5 hover:border-cyan hover:bg-cyan/15'
          }`}
        >
          {live && (
            <span
              className={`absolute inset-0 animate-pulse-ring rounded-full border-2 ${
                hearing ? 'border-[color:var(--color-ok)]' : 'border-cyan/60'
              }`}
            />
          )}
          <MicIcon active={hearing || live} />
        </button>

        <input
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && submit()}
          placeholder={t('placeholder')}
          dir={i18n.language === 'ar' ? 'rtl' : 'ltr'}
          className="min-h-12 flex-1 bg-transparent px-2 text-[15px] text-cyan-100 outline-none placeholder:text-cyan/35"
        />

        <button
          onClick={submit}
          className="tracking-hud min-h-12 border border-cyan/45 px-5 text-xs font-semibold text-cyan transition hover:bg-cyan/15 active:scale-95"
        >
          {t('send')}
        </button>
      </div>
    </div>
  )
}

function MicIcon({ active }: { active: boolean }) {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <rect
        x="9" y="2" width="6" height="11" rx="3"
        stroke={active ? 'var(--color-ok)' : 'var(--color-cyan)'} strokeWidth="1.8"
      />
      <path
        d="M5 11a7 7 0 0 0 14 0M12 18v4"
        stroke={active ? 'var(--color-ok)' : 'var(--color-cyan)'}
        strokeWidth="1.8" strokeLinecap="round"
      />
    </svg>
  )
}

/* ── Confirmation gate ───────────────────────────────────────────────── */
export function ConfirmDialog({
  req,
  onRespond,
}: {
  req: ConfirmReq
  onRespond: (id: string, d: 'approve' | 'deny' | 'approve_session') => void
}) {
  const { t } = useTranslation()
  const riskTone =
    req.risk === 'high'
      ? 'border-[color:var(--color-danger)] text-[color:var(--color-danger)]'
      : 'border-gold text-gold'

  return (
    <div className="pointer-events-auto absolute inset-0 z-40 grid place-items-center bg-void/70 backdrop-blur-sm">
      <div className="hud-panel hud-clip hud-edge animate-sweep w-[min(560px,92vw)] p-6">
        <div className={`tracking-hud mb-4 border-b pb-3 text-sm font-bold ${riskTone}`}>
          ⚠ {t('confirm')}
        </div>

        <dl className="mb-5 space-y-2 font-mono text-[13px]">
          <Row k="tool" v={`${req.server}.${req.tool}`} />
          <Row k="risk" v={req.risk} />
          <Row k="why" v={req.reason} />
        </dl>

        <pre className="mb-5 max-h-40 overflow-auto border border-cyan/20 bg-void/60 p-3 font-mono text-[12px] text-cyan/75">
          {JSON.stringify(req.args, null, 2)}
        </pre>

        <div className="flex flex-wrap gap-3">
          <button
            onClick={() => onRespond(req.id, 'approve')}
            className="tracking-hud min-h-12 flex-1 border-2 border-[color:var(--color-ok)] px-4 text-xs font-bold text-[color:var(--color-ok)] transition hover:bg-[color:var(--color-ok)]/15 active:scale-95"
          >
            {t('approve')}
          </button>
          <button
            onClick={() => onRespond(req.id, 'approve_session')}
            className="tracking-hud min-h-12 flex-1 border border-cyan/45 px-4 text-xs font-semibold text-cyan transition hover:bg-cyan/15 active:scale-95"
          >
            {t('approveSession')}
          </button>
          <button
            onClick={() => onRespond(req.id, 'deny')}
            className="tracking-hud min-h-12 flex-1 border-2 border-[color:var(--color-danger)] px-4 text-xs font-bold text-[color:var(--color-danger)] transition hover:bg-[color:var(--color-danger)]/15 active:scale-95"
          >
            {t('deny')}
          </button>
        </div>
      </div>
    </div>
  )
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex gap-3">
      <dt className="w-14 shrink-0 text-cyan/40">{k}</dt>
      <dd className="text-cyan/90">{v}</dd>
    </div>
  )
}

/* ── Boot sequence ───────────────────────────────────────────────────── */
const BOOT_LINES = [
  'ARC REACTOR ....... ONLINE',
  'NEURAL LINK ....... ESTABLISHED',
  'SPEECH ENGINE ..... READY',
  'TOOL REGISTRY ..... MOUNTED',
  'SAFETY GATE ....... ARMED',
]

const BOOT_STEP_MS = 200
const BOOT_MAX_MS = 2600

export function BootSequence({ onDone }: { onDone: () => void }) {
  const { t } = useTranslation()
  const [line, setLine] = useState(0)
  const lines = BOOT_LINES

  // This is a splash screen, so it must be structurally incapable of trapping
  // the UI behind it. One interval started once (never re-created by a
  // re-render or a changing callback), plus a hard deadline that dismisses it
  // regardless of what the animation is doing.
  const doneRef = useRef(onDone)
  doneRef.current = onDone

  useEffect(() => {
    const total = lines.length
    const tick = setInterval(() => {
      setLine((n) => {
        if (n + 1 >= total) {
          clearInterval(tick)
          setTimeout(() => doneRef.current(), 380)
        }
        return Math.min(n + 1, total)
      })
    }, BOOT_STEP_MS)

    const deadline = setTimeout(() => {
      clearInterval(tick)
      doneRef.current()
    }, BOOT_MAX_MS)

    return () => {
      clearInterval(tick)
      clearTimeout(deadline)
    }
  }, [lines.length])

  return (
    <div className="absolute inset-0 z-50 grid place-items-center bg-void">
      <div className="w-[min(460px,86vw)] font-mono text-[13px]">
        <div className="tracking-hud text-glow mb-6 text-center text-3xl font-bold text-cyan">
          {t('boot')}
        </div>
        {lines.slice(0, line).map((l) => (
          <div key={l} className="animate-sweep mb-1 text-cyan/80">
            <span className="text-[color:var(--color-ok)]">✓</span> {l}
          </div>
        ))}
        <div className="mt-6 h-0.5 w-full bg-cyan/15">
          <div
            className="h-full bg-cyan shadow-[0_0_10px_var(--color-cyan)] transition-all duration-300"
            style={{ width: `${(line / lines.length) * 100}%` }}
          />
        </div>
      </div>
    </div>
  )
}
