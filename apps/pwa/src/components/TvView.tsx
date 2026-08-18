import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useStore, type AssistantState } from '../store'

/* The television surface.

   Read from three metres away, so it shows one thing at a time and shows it
   large. No input controls at all — the phone is the remote and your voice is
   the other one. Only the last few turns are kept on screen; a scrolling
   transcript is unreadable at this distance. */

const TONE: Record<AssistantState, string> = {
  idle: 'text-cyan/70',
  listening: 'text-[color:var(--color-ok)]',
  thinking: 'text-gold',
  speaking: 'text-cyan',
  offline: 'text-[color:var(--color-danger)]',
}

export default function TvView() {
  const { t } = useTranslation()
  const { state, connected, turns, activity, userName } = useStore()
  const endRef = useRef<HTMLDivElement>(null)

  // Two turns is what stays legible at three metres.
  const recent = turns.slice(-2)
  const lastTool = activity.filter((a) => a.kind === 'tool_start').slice(-1)[0]

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [turns])

  return (
    <>
      {/* Top rail */}
      <div className="tv-safe pointer-events-none">
        <header className="flex items-baseline justify-between">
          <span className="brand-tv tracking-hud text-glow font-bold text-cyan animate-flicker">
            J.A.R.V.I.S
          </span>
          <span className={`status-tv tracking-hud font-semibold ${TONE[state]}`}>
            ● {connected ? t(state) : t('offline')}
          </span>
        </header>

        {userName && (
          <div className="mt-2 font-mono text-[0.9em] text-cyan/35">
            {userName}
          </div>
        )}

        {/* What it's doing, if anything — one line, never a list. */}
        {lastTool && state === 'thinking' && (
          <div className="animate-sweep mt-6 font-mono text-[1em] text-gold/80">
            ▶ {lastTool.tool?.replace(/^mcp__/, '').replace(/__/, '.')}
          </div>
        )}
      </div>

      {/* Conversation */}
      <div className="transcript-tv pointer-events-none">
        {recent.map((turn) => (
          <article
            key={turn.id}
            className={`turn hud-panel hud-clip hud-edge animate-sweep ${
              turn.role === 'user' ? 'ml-auto max-w-[70%]' : 'mr-auto max-w-[92%]'
            }`}
          >
            <div
              className={`who tracking-hud mb-2 font-semibold ${
                turn.role === 'user' ? 'text-gold/80' : 'text-cyan/70'
              }`}
            >
              {turn.role === 'user' ? t('you') : t('jarvis')}
            </div>
            <p className="whitespace-pre-wrap text-cyan-100/95">
              {turn.text}
              {turn.streaming && (
                <span className="ml-1 inline-block h-[0.9em] w-[0.4em] translate-y-[0.1em] animate-pulse bg-cyan" />
              )}
            </p>
          </article>
        ))}
        <div ref={endRef} />
      </div>

      {/* Idle hint — only before the first exchange, so it isn't clutter later. */}
      {!turns.length && connected && (
        <div className="pointer-events-none absolute inset-x-0 bottom-[12vh] text-center">
          <p className="tracking-hud text-[1.1em] text-cyan/40">{t('tvHint')}</p>
        </div>
      )}
    </>
  )
}
