import { useCallback, useEffect, useRef, useState } from 'react'
import HudPrompt from './HudPrompt'
import { useStore } from '../store'

/* The video studio.

   Write on the left, watch on the right. The script is checked as you type —
   cast, runtime and anything ambiguous — because all of that is cheap to work
   out and expensive to discover after a sixteen-minute render.

   Rendering is not started from here. Jarvis owns it, the same way he owns
   assembling and formulating; this shows the queue and plays the result. */

export function isVideoTool(tool?: string): boolean {
  return !!tool && ['make_video', 'video_status', 'check_script'].some((n) => tool.includes(n))
}

interface Job {
  name: string
  status: string
  detail?: string
  result?: { seconds?: number; frames?: number; size?: string; fps?: number; bytes?: number }
}

interface Film {
  name: string
  bytes: number
  url: string
}

interface Check {
  scenes: { index: number; lines: { speaker: string; text: string }[]; beats: string[]; on_screen_text: string }[]
  cast: { speaker: string; voice: string }[]
  words: number
  estimated_seconds: number
  warnings: string[]
}

const RUNNING = ['queued', 'narrating', 'rendering', 'encoding']

export default function VideoStudio() {
  const [script, setScript] = useState('')
  const [check, setCheck] = useState<Check | null>(null)
  const [jobs, setJobs] = useState<Job[]>([])
  const [films, setFilms] = useState<Film[]>([])
  const [playing, setPlaying] = useState<Film | null>(null)
  const [asking, setAsking] = useState(false)
  const [naming, setNaming] = useState(false)
  const [writing, setWriting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const activity = useStore((s) => s.activity)

  const refresh = useCallback(() => {
    fetch('/api/video/jobs').then((r) => r.json()).then(setJobs).catch(() => undefined)
    fetch('/api/video/films').then((r) => r.json()).then((f: Film[]) => {
      setFilms(f)
      setPlaying((cur) => cur ?? f[0] ?? null)
    }).catch(() => undefined)
  }, [])

  useEffect(() => { refresh() }, [refresh])

  // While anything is rendering, poll. A sixteen-minute render with no visible
  // progress is indistinguishable from a hung one.
  useEffect(() => {
    if (!jobs.some((j) => RUNNING.includes(j.status))) return
    const id = setInterval(refresh, 3000)
    return () => clearInterval(id)
  }, [jobs, refresh])

  useEffect(() => {
    const ev = [...activity].reverse().find((a) => isVideoTool(a.tool))
    if (ev && ev.kind === 'tool_result') refresh()
  }, [activity, refresh])

  // Check the script a beat after typing stops, rather than on every keystroke.
  const timer = useRef<number | null>(null)
  useEffect(() => {
    if (!script.trim()) { setCheck(null); return }
    if (timer.current) window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => {
      fetch('/api/video/check', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ script }),
      }).then((r) => r.json()).then(setCheck).catch(() => undefined)
    }, 500)
    return () => { if (timer.current) window.clearTimeout(timer.current) }
  }, [script])

  const generate = async (topic: string) => {
    if (!topic) return
    setWriting(true)
    setError(null)
    try {
      const res = await fetch('/api/video/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ topic, minutes: 10 }),
      })
      if (!res.ok) throw new Error((await res.json()).detail ?? 'failed')
      const made = await res.json()
      setScript(made.script)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not write a script')
    } finally {
      setWriting(false)
    }
  }

  const renderFilm = async (name: string) => {
    if (!name || !script.trim()) return
    setError(null)
    try {
      const res = await fetch('/api/video/render', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, script, resolution: '1080p', fps: 30 }),
      })
      if (!res.ok) throw new Error((await res.json()).detail ?? 'could not start')
      const started = await res.json()
      setError(null)
      refresh()
      // The queue polls itself from here, so there is nothing to wait on.
      void started
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not start the render')
    }
  }

  const active = jobs.filter((j) => RUNNING.includes(j.status))

  return (
    <div className="pointer-events-auto absolute inset-0 z-20 flex gap-3 p-4 pt-20 pb-28 text-[#dcf0f8]">
      {/* ------------------------------------------------ the script */}
      <section className="hud-panel hud-clip flex w-[38%] shrink-0 flex-col gap-2 p-3">
        <div className="tracking-hud flex items-center justify-between gap-2 text-[10px] text-[#5b7a86]">
          <span>SCRIPT</span>
          <button
            onClick={() => setAsking(true)}
            disabled={writing}
            className="border border-[#00d9ff] px-2 py-0.5 text-[10px] text-[#00d9ff] disabled:opacity-40"
          >
            {writing ? 'writing…' : 'Write script'}
          </button>
          {check && (
            <span className="font-mono">
              {check.scenes.length} scenes · {check.words} words ·{' '}
              {(check.estimated_seconds / 60).toFixed(1)} min
            </span>
          )}
        </div>

        <textarea
          value={script}
          onChange={(e) => setScript(e.target.value)}
          spellCheck={false}
          placeholder={
            '[Scene 1]\n' +
            'Narrator: Ninety-three million miles away, the sun breathes out a storm.\n' +
            '[Visuals: fiery orange plasma -> the camera drifts back. Exact visible text: 93 MILLION MILES.]'
          }
          className="min-h-0 flex-1 resize-none border border-[#163a46] bg-[#00060a] p-2 font-mono text-[12px] leading-relaxed outline-none placeholder:text-[#2f4a58] focus:border-[#00d9ff]/60"
        />

        {check && check.cast.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {check.cast.map((c) => (
              <span key={c.speaker}
                    className="border border-[#163a46] px-2 py-0.5 font-mono text-[10px] text-[#86a9b6]"
                    title={c.voice}>
                {c.speaker} → {c.voice.replace(/^en-[A-Z]{2}-/, '').replace('Neural', '')}
              </span>
            ))}
          </div>
        )}

        {error && (
          <div className="border-l-2 border-[#ff4d6a] bg-[#0c222b] px-2 py-1.5 text-[11px] text-[#ff4d6a]">
            {error}
          </div>
        )}

        {check && check.warnings.length > 0 && (
          <div className="border-l-2 border-[#ff9a4c] bg-[#0c222b] px-2 py-1.5 text-[11px] text-[#ff9a4c]">
            {check.warnings.map((w, i) => <div key={i}>{w}</div>)}
          </div>
        )}

        <button
          onClick={() => setNaming(true)}
          disabled={!script.trim() || active.length > 0}
          className="border border-[#6be0ad] px-3 py-2 text-sm text-[#6be0ad] transition hover:bg-[#0c222b] disabled:opacity-40"
        >
          {active.length > 0 ? 'A render is already running' : 'Render video'}
          {check && active.length === 0 && (
            <span className="ml-2 font-mono text-[10px] text-[#5b7a86]">
              ~{Math.max(1, Math.round(check.estimated_seconds * 3.7 / 60))} min
            </span>
          )}
        </button>

        <p className="text-[10px] leading-snug text-[#5b7a86]">
          Or ask Jarvis — <span className="text-[#86a9b6]">&ldquo;make this into a video called
          aurora&rdquo;</span>. Bracketed direction is never spoken; every speaker gets their
          own voice.
        </p>
      </section>

      {/* ------------------------------------------------ the film */}
      <section className="hud-panel hud-clip flex min-w-0 flex-1 flex-col gap-2 p-3">
        <div className="tracking-hud flex items-center gap-3 text-[10px] text-[#5b7a86]">
          <span>PREVIEW</span>
          {playing && <span className="font-mono text-[#86a9b6]">{playing.name}</span>}
          {playing && (
            <a href={playing.url} download
               className="ml-auto border border-[#163a46] px-2 py-0.5 text-[10px] text-[#86a9b6] hover:border-[#00d9ff]/60">
              download
            </a>
          )}
        </div>

        <div className="flex min-h-0 flex-1 items-center justify-center border border-[#163a46] bg-black">
          {playing ? (
            <video key={playing.url} src={playing.url} controls
                   className="max-h-full max-w-full" />
          ) : (
            <span className="text-sm text-[#5b7a86]">No films yet.</span>
          )}
        </div>

        {active.length > 0 && (
          <div className="border-l-2 border-[#00d9ff] bg-[#0c222b] px-2 py-1.5 text-xs">
            {active.map((j) => (
              <div key={j.name} className="flex items-center gap-2">
                <span className="animate-pulse text-[#00d9ff]">{j.status}</span>
                <span className="text-[#86a9b6]">{j.name}</span>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* ------------------------------------------------ the library */}
      <aside className="hud-panel hud-clip flex w-64 shrink-0 flex-col gap-2 overflow-y-auto p-3">
        <div className="tracking-hud text-[10px] text-[#5b7a86]">LIBRARY</div>

        <ul className="flex flex-col gap-1">
          {films.map((f) => (
            <li key={f.name}>
              <button
                onClick={() => setPlaying(f)}
                className={
                  'flex w-full items-center gap-2 border px-2 py-1.5 text-left text-xs transition ' +
                  (playing?.name === f.name
                    ? 'border-[#00d9ff]/70 bg-[#0c222b]'
                    : 'border-[#163a46] hover:bg-[#0c222b]')
                }
              >
                <span className="min-w-0 flex-1 truncate">{f.name}</span>
                <span className="shrink-0 font-mono text-[10px] text-[#5b7a86]">
                  {(f.bytes / 1_000_000).toFixed(1)}MB
                </span>
              </button>
            </li>
          ))}
          {films.length === 0 && (
            <li className="text-[11px] text-[#5b7a86]">Nothing rendered yet.</li>
          )}
        </ul>

        {jobs.length > 0 && (
          <>
            <div className="tracking-hud pt-2 text-[10px] text-[#5b7a86]">RENDERS</div>
            <ul className="flex flex-col gap-1 text-[11px]">
              {jobs.slice(0, 8).map((j) => (
                <li key={j.name} className="flex items-center gap-2">
                  <span
                    className="h-2 w-2 shrink-0"
                    style={{
                      background:
                        j.status === 'done' ? '#6be0ad'
                          : j.status === 'failed' ? '#ff4d6a' : '#00d9ff',
                    }}
                  />
                  <span className="min-w-0 flex-1 truncate text-[#86a9b6]">{j.name}</span>
                  <span className="shrink-0 text-[#5b7a86]">
                    {j.result?.seconds ? `${j.result.seconds}s` : j.status}
                  </span>
                </li>
              ))}
            </ul>
            {jobs.some((j) => j.status === 'failed') && (
              <div className="border-l-2 border-[#ff4d6a] bg-[#0c222b] px-2 py-1 text-[10px] text-[#ff4d6a]">
                {jobs.find((j) => j.status === 'failed')?.detail ?? 'A render failed.'}
              </div>
            )}
          </>
        )}
      </aside>
      {naming && (
        <HudPrompt
          title="Name this film"
          value="untitled"
          confirmLabel="Render"
          onConfirm={(v) => { setNaming(false); void renderFilm(v) }}
          onCancel={() => setNaming(false)}
        />
      )}
      {asking && (
        <HudPrompt
          title="Write a new script about..."
          placeholder="how the aurora forms"
          confirmLabel="Write it"
          onConfirm={(v) => { setAsking(false); void generate(v) }}
          onCancel={() => setAsking(false)}
        />
      )}
    </div>
  )
}
