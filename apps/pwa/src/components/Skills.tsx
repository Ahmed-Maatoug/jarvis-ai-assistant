import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'

/* The skills console.

   Every capability Jarvis has, listed and runnable by hand — and a log of every
   tool call, whether you fired it or he did.

   The reason this exists: a scraped page or a folder listing is reference
   material, not conversation. In the transcript it buries what was actually
   said, and worse, gets read aloud. Here it can be long, monospaced and
   scrollable, which is what that output actually wants to be. */

interface ToolSpec {
  name: string
  description: string
  schema: { properties?: Record<string, { type?: string; description?: string; enum?: string[] }>; required?: string[] }
  risk: 'low' | 'medium' | 'high'
  requires_confirmation: boolean
}

interface ServerGroup {
  server: string
  tools: ToolSpec[]
}

interface LogEntry {
  id: number
  ts: string
  server: string
  tool: string
  args: string
  result: string | null
  is_error: number
  elapsed_ms: number
  source: string
}

const RISK_TONE: Record<string, string> = {
  low: 'var(--color-cyan)',
  medium: 'var(--color-gold)',
  high: 'var(--color-danger)',
}

export default function Skills() {
  const { t } = useTranslation()
  const [groups, setGroups] = useState<ServerGroup[]>([])
  const [selected, setSelected] = useState<{ server: string; tool: ToolSpec } | null>(null)
  const [args, setArgs] = useState<Record<string, string>>({})
  const [running, setRunning] = useState(false)
  const [output, setOutput] = useState<{ text: string; error: boolean; ms: number } | null>(null)
  const [logEntries, setLogEntries] = useState<LogEntry[]>([])
  const [filter, setFilter] = useState('')
  const outRef = useRef<HTMLPreElement>(null)

  useEffect(() => {
    void (async () => {
      try {
        const res = await fetch('/api/skills')
        if (res.ok) setGroups(await res.json())
      } catch {
        /* core unreachable */
      }
    })()
  }, [])

  const refreshLog = useCallback(async () => {
    try {
      const res = await fetch('/api/skills/log?limit=40')
      if (res.ok) setLogEntries(await res.json())
    } catch {
      /* ignore */
    }
  }, [])

  useEffect(() => {
    void refreshLog()
    const id = setInterval(refreshLog, 4000)
    return () => clearInterval(id)
  }, [refreshLog])

  const visible = useMemo(() => {
    const q = filter.trim().toLowerCase()
    if (!q) return groups
    return groups
      .map((g) => ({
        ...g,
        tools: g.tools.filter(
          (tool) =>
            tool.name.toLowerCase().includes(q) || tool.description.toLowerCase().includes(q),
        ),
      }))
      .filter((g) => g.tools.length)
  }, [groups, filter])

  const pick = (server: string, tool: ToolSpec) => {
    setSelected({ server, tool })
    setArgs({})
    setOutput(null)
  }

  const run = async () => {
    if (!selected) return
    setRunning(true)
    setOutput(null)
    // Numeric and boolean fields have to be coerced — every input is a string.
    const props = selected.tool.schema.properties ?? {}
    const payload: Record<string, unknown> = {}
    for (const [key, raw] of Object.entries(args)) {
      if (raw === '') continue
      const type = props[key]?.type
      payload[key] =
        type === 'number' || type === 'integer'
          ? Number(raw)
          : type === 'boolean'
            ? raw === 'true'
            : raw
    }
    try {
      const res = await fetch('/api/skills/invoke', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tool: selected.tool.name, args: payload }),
      })
      const data = await res.json()
      setOutput(
        res.ok
          ? { text: data.result || '(no output)', error: !!data.is_error, ms: data.elapsed_ms }
          : { text: data.detail || 'failed', error: true, ms: 0 },
      )
    } catch (err) {
      setOutput({ text: String(err), error: true, ms: 0 })
    } finally {
      setRunning(false)
      void refreshLog()
      outRef.current?.scrollTo({ top: 0 })
    }
  }

  return (
    <div className="pointer-events-auto absolute inset-0 z-20 flex gap-3 p-4 pt-20">
      {/* ── catalogue ─────────────────────────────────────────── */}
      <aside className="hud-panel hud-clip flex w-72 shrink-0 flex-col gap-2 p-3">
        <input
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder={t('searchSkills')}
          className="min-h-9 border border-cyan/20 bg-void/50 px-2 text-[12px] text-cyan-100 outline-none placeholder:text-cyan/30 focus:border-cyan/60"
        />
        <div className="flex flex-col gap-3 overflow-y-auto">
          {visible.map((g) => (
            <div key={g.server} className="flex flex-col gap-1">
              <div className="tracking-hud text-[9px] text-cyan/35">
                {g.server} · {g.tools.length}
              </div>
              {g.tools.map((tool) => (
                <button
                  key={tool.name}
                  onClick={() => pick(g.server, tool)}
                  className={`border-l-2 px-2 py-1 text-left transition ${
                    selected?.tool.name === tool.name
                      ? 'bg-cyan/15'
                      : 'hover:bg-cyan/5'
                  }`}
                  style={{ borderLeftColor: RISK_TONE[tool.risk] ?? RISK_TONE.low }}
                >
                  <div className="truncate font-mono text-[11px] text-cyan-100">{tool.name}</div>
                  <div className="truncate text-[10px] text-cyan/35">{tool.description}</div>
                </button>
              ))}
            </div>
          ))}
        </div>
      </aside>

      {/* ── runner + output ───────────────────────────────────── */}
      <section className="flex min-w-0 flex-1 flex-col gap-3">
        {selected ? (
          <>
            <div className="hud-panel hud-clip flex flex-col gap-2 p-3">
              <div className="flex items-baseline gap-2">
                <span className="font-mono text-[14px] text-cyan">{selected.tool.name}</span>
                <span
                  className="tracking-hud border px-1.5 text-[9px]"
                  style={{ color: RISK_TONE[selected.tool.risk], borderColor: 'currentColor' }}
                >
                  {selected.tool.risk}
                </span>
                <span className="text-[10px] text-cyan/30">{selected.server}</span>
              </div>
              <p className="max-w-[68ch] text-[12px] leading-relaxed text-cyan/60">
                {selected.tool.description}
              </p>

              <div className="flex flex-wrap gap-2">
                {Object.entries(selected.tool.schema.properties ?? {}).map(([key, spec]) => {
                  const required = (selected.tool.schema.required ?? []).includes(key)
                  return (
                    <label key={key} className="flex min-w-[12rem] flex-1 flex-col gap-0.5">
                      <span className="font-mono text-[10px] text-cyan/45">
                        {key}
                        {required && <span className="text-gold"> *</span>}
                        {spec.type && <span className="text-cyan/25"> : {spec.type}</span>}
                      </span>
                      {spec.enum ? (
                        <select
                          value={args[key] ?? ''}
                          onChange={(e) => setArgs((a) => ({ ...a, [key]: e.target.value }))}
                          className="min-h-9 border border-cyan/20 bg-void/60 px-2 text-[12px] text-cyan-100 outline-none focus:border-cyan/60"
                        >
                          <option value="">—</option>
                          {spec.enum.map((opt) => (
                            <option key={opt} value={opt}>
                              {opt}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <input
                          value={args[key] ?? ''}
                          onChange={(e) => setArgs((a) => ({ ...a, [key]: e.target.value }))}
                          placeholder={spec.description?.slice(0, 40) ?? ''}
                          onKeyDown={(e) => e.key === 'Enter' && void run()}
                          className="min-h-9 border border-cyan/20 bg-void/60 px-2 text-[12px] text-cyan-100 outline-none placeholder:text-cyan/25 focus:border-cyan/60"
                        />
                      )}
                    </label>
                  )
                })}
              </div>

              <button
                onClick={() => void run()}
                disabled={running}
                className="tracking-hud mt-1 min-h-10 self-start border border-cyan/50 px-5 text-[11px] font-semibold text-cyan transition hover:bg-cyan/15 active:scale-95 disabled:opacity-40"
              >
                {running ? t('running') : t('run')}
              </button>
            </div>

            <div className="hud-panel hud-clip flex min-h-0 flex-1 flex-col">
              <div className="tracking-hud flex items-center justify-between border-b border-cyan/15 px-3 py-1.5 text-[9px] text-cyan/40">
                <span>{t('output')}</span>
                {output && (
                  <span className={output.error ? 'text-[color:var(--color-danger)]' : ''}>
                    {output.error ? 'ERROR' : 'OK'} · {output.ms}ms
                  </span>
                )}
              </div>
              <pre
                ref={outRef}
                className="min-h-0 flex-1 overflow-auto whitespace-pre-wrap break-words p-3 font-mono text-[11px] leading-relaxed"
                style={{ color: output?.error ? 'var(--color-danger)' : 'rgb(200 235 248 / 0.85)' }}
              >
                {output?.text ?? t('noOutput')}
              </pre>
            </div>
          </>
        ) : (
          <div className="hud-panel hud-clip grid flex-1 place-items-center">
            <p className="tracking-hud text-[12px] text-cyan/30">{t('pickSkill')}</p>
          </div>
        )}
      </section>

      {/* ── activity log ──────────────────────────────────────── */}
      <aside className="hud-panel hud-clip flex w-72 shrink-0 flex-col gap-1 p-3">
        <div className="tracking-hud flex items-center justify-between text-[9px] text-cyan/40">
          <span>{t('activityLog')}</span>
          <button
            onClick={() => void fetch('/api/skills/log', { method: 'DELETE' }).then(refreshLog)}
            className="border border-cyan/20 px-1.5 text-[9px] text-cyan/50 hover:border-cyan hover:text-cyan"
          >
            {t('clear')}
          </button>
        </div>
        <div className="flex flex-col gap-1 overflow-y-auto">
          {logEntries.length === 0 && (
            <p className="py-3 text-[11px] text-cyan/30">{t('noActivity')}</p>
          )}
          {logEntries.map((e) => (
            <button
              key={e.id}
              onClick={() =>
                setOutput({ text: e.result || '(no output recorded)', error: !!e.is_error, ms: e.elapsed_ms })
              }
              className="border-l-2 px-2 py-1 text-left transition hover:bg-cyan/5"
              style={{
                borderLeftColor: e.is_error
                  ? 'var(--color-danger)'
                  : e.source === 'jarvis'
                    ? 'var(--color-gold)'
                    : 'var(--color-cyan)',
              }}
            >
              <div className="truncate font-mono text-[10px] text-cyan-100">{e.tool}</div>
              <div className="flex justify-between font-mono text-[9px] text-cyan/30">
                <span>{e.source === 'jarvis' ? 'jarvis' : 'you'}</span>
                <span>{new Date(e.ts).toLocaleTimeString()}</span>
              </div>
            </button>
          ))}
        </div>
      </aside>
    </div>
  )
}
