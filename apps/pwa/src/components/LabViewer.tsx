import { useCallback, useEffect, useRef, useState } from 'react'
import { Canvas } from '@react-three/fiber'
import { ContactShadows, Grid, OrbitControls } from '@react-three/drei'
import { Bloom, EffectComposer, Vignette } from '@react-three/postprocessing'
import * as THREE from 'three'
import LabBench, { type BenchStep } from './LabBench'
import type { VesselShape } from './Glassware'
import { useStore } from '../store'

/* The lab bench view.

   Same shape as the assembly viewer: the formulation is already written and
   checked, this plays it back. The 3D lives in LabBench; everything here is
   choosing what to play and getting out of the way. */

export function isLabTool(tool?: string): boolean {
  return !!tool && (tool.includes('add_step') || tool.includes('make_formulation')
    || tool.includes('show_formulation') || tool.includes('new_formulation'))
}

export interface Outcome {
  product: string
  appearance: string
  succeeded: boolean
  observations: string[]
  verdict: string
}

export interface Formulation {
  name: string
  vessel: string
  notes: string
  warnings: string[]
  in_stock: boolean
  short: string[]
  steps: BenchStep[]
  outcome?: Outcome
}

const VESSELS: VesselShape[] = ['beaker', 'flask', 'cylinder', 'round']

export default function LabViewer() {
  const [list, setList] = useState<{ name: string }[]>([])
  const [name, setName] = useState<string | null>(null)
  const [data, setData] = useState<Formulation | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [step, setStep] = useState(-1)
  const [playing, setPlaying] = useState(false)
  const [vessel, setVessel] = useState<VesselShape>('beaker')
  const autoplay = useRef(false)
  const activity = useStore((s) => s.activity)

  useEffect(() => {
    fetch('/api/lab/formulations')
      .then((r) => r.json())
      .then((rows) => {
        setList(rows)
        if (rows.length && !name) setName(rows[0].name)
      })
      .catch(() => setError('Could not reach the lab API.'))
  }, [])

  const load = useCallback(async (which: string) => {
    setError(null)
    try {
      const r = await fetch(`/api/lab/formulations/${which}`)
      if (!r.ok) throw new Error('not found')
      const d: Formulation = await r.json()
      setData(d)
      if (VESSELS.includes(d.vessel as VesselShape)) setVessel(d.vessel as VesselShape)
      if (autoplay.current) {
        autoplay.current = false
        setStep(0)
        setPlaying(true)
      } else {
        setStep(d.steps.length - 1)
      }
    } catch {
      setError(`Could not load ${which}.`)
    }
  }, [])

  useEffect(() => {
    if (name) void load(name)
  }, [name, load])

  const lastSeen = useRef<string | null>(null)
  useEffect(() => {
    const ev = [...activity].reverse().find((a) => isLabTool(a.tool))
    if (!ev || ev.id === lastSeen.current || ev.kind !== 'tool_result') return
    lastSeen.current = ev.id
    fetch('/api/lab/formulations')
      .then((r) => r.json())
      .then((rows: { name: string }[]) => {
        setList(rows)
        if (!rows.length) return
        autoplay.current = true
        if (rows[0].name === name) void load(rows[0].name)
        else setName(rows[0].name)
      })
      .catch(() => undefined)
  }, [activity, name, load])

  // A pour needs longer than a stir: the choreography has to finish before the
  // next step starts, or bottles get yanked back mid-air.
  useEffect(() => {
    if (!playing || !data) return
    if (step >= data.steps.length - 1) { setPlaying(false); return }
    const s = data.steps[step]
    const ms = s?.action === 'pour' ? 2100 : 1200
    const t = setTimeout(() => setStep((v) => v + 1), ms)
    return () => clearTimeout(t)
  }, [playing, step, data])

  const finished = !!data && step >= data.steps.length - 1
  const danger = (data?.warnings ?? []).filter((w) => w.startsWith('[DANGER]'))
  const other = (data?.warnings ?? []).filter((w) => !w.startsWith('[DANGER]'))

  return (
    <div className="pointer-events-auto absolute inset-0 z-20 flex flex-col gap-3 p-4 pt-20 pb-28 text-[#dcf0f8]">
      <div className="hud-panel hud-clip flex flex-wrap items-center gap-3 p-3">
        <select
          className="border border-[#163a46] bg-[#08181f] px-3 py-1.5 text-sm"
          value={name ?? ''}
          onChange={(e) => setName(e.target.value)}
        >
          {list.length === 0 && <option value="">no formulations yet</option>}
          {list.map((f) => <option key={f.name} value={f.name}>{f.name}</option>)}
        </select>

        <button
          className="border border-[#00d9ff] px-3 py-1.5 text-sm text-[#00d9ff] disabled:opacity-40"
          disabled={!data || !data.steps.length}
          onClick={() => { setStep(playing ? step : 0); setPlaying(!playing) }}
        >
          {playing ? 'Pause' : 'Run formulation'}
        </button>

        <button
          className="border border-[#163a46] px-3 py-1.5 text-sm disabled:opacity-40"
          disabled={!data}
          onClick={() => { setPlaying(false); setStep(-1) }}
        >
          Empty vessel
        </button>

        <label className="flex items-center gap-2 text-xs text-[#86a9b6]">
          Vessel
          <select
            className="border border-[#163a46] bg-[#08181f] px-2 py-1 text-xs"
            value={vessel}
            onChange={(e) => setVessel(e.target.value as VesselShape)}
          >
            {VESSELS.map((v) => <option key={v} value={v}>{v}</option>)}
          </select>
        </label>

        {data && !data.in_stock && (
          <span className="font-mono text-xs text-[#ff9a4c]">short on stock</span>
        )}
        {data?.notes && (
          <span className="ml-auto font-mono text-xs text-[#5b7a86]">{data.notes}</span>
        )}
      </div>

      {danger.length > 0 && (
        <div className="hud-clip border-l-2 border-[#ff4d6a] bg-[#1a0d13] px-3 py-2 text-sm text-[#ff4d6a]">
          {danger.map((w, i) => <div key={i}>{w}</div>)}
        </div>
      )}
      {error && (
        <div className="hud-clip border-l-2 border-[#ff9a4c] bg-[#08181f] px-3 py-2 text-sm text-[#ff9a4c]">
          {error}
        </div>
      )}

      <div className="flex min-h-0 flex-1 gap-3">
        <div className="hud-panel hud-clip relative min-h-0 flex-1 overflow-hidden">
          <Canvas
            dpr={[1, 2]}
            shadows
            camera={{ position: [0, 5.5, 13], fov: 44 }}
            gl={{ antialias: true, alpha: true, powerPreference: 'high-performance' }}
            onCreated={({ gl }) => gl.setClearColor(new THREE.Color('#00060a'), 0.55)}
          >
            <ambientLight intensity={0.38} />
            <directionalLight position={[6, 12, 8]} intensity={0.85} castShadow />
            <directionalLight position={[-8, 6, -6]} intensity={0.6} color="#00d9ff" />
            <pointLight position={[-3, 6, 5]} intensity={4} distance={18} color="#9fd8ff" />
            <Grid
              args={[60, 60]}
              cellSize={1}
              cellColor="#0c222b"
              sectionSize={5}
              sectionColor="#163a46"
              fadeDistance={46}
              infiniteGrid
              position={[0, -0.01, 0]}
            />
            {data && (
              <LabBench
                steps={data.steps}
                current={step}
                playing={playing}
                vessel={vessel}
              />
            )}
            <ContactShadows position={[0, 0, 0]} opacity={0.5} scale={40} blur={2} far={12} />
            <OrbitControls makeDefault enableDamping dampingFactor={0.08} target={[0, 1.5, 0]} />
            <EffectComposer multisampling={0}>
              <Bloom intensity={0.7} luminanceThreshold={0.62} luminanceSmoothing={0.85} mipmapBlur />
              <Vignette eskil={false} offset={0.2} darkness={0.7} />
            </EffectComposer>
          </Canvas>

          {!data && !error && (
            <div className="absolute inset-0 grid place-items-center text-sm text-[#5b7a86]">
              Ask Jarvis to make something.
            </div>
          )}
        </div>

        <aside className="hud-panel hud-clip w-80 shrink-0 overflow-y-auto p-3">
          <h3 className="mb-2 font-mono text-[0.66rem] uppercase tracking-[0.16em] text-[#5b7a86]">
            Procedure
          </h3>
          <ol className="flex flex-col gap-1.5 text-sm">
            {(data?.steps ?? []).map((s, i) => (
              <li
                key={i}
                onClick={() => { setPlaying(false); setStep(i) }}
                className={
                  'cursor-pointer px-2 py-1.5 transition-colors ' +
                  (i === step ? 'bg-[#0c222b] text-[#00d9ff]' : 'text-[#86a9b6] hover:bg-[#0c222b]')
                }
              >
                <span
                  className="mr-2 inline-block h-2 w-2 align-middle"
                  style={{ background: s.action === 'pour' ? s.colour : 'transparent' }}
                />
                {s.describe}
              </li>
            ))}
            {data?.steps.length === 0 && <li className="text-[#5b7a86]">No steps yet.</li>}
          </ol>

          {data?.outcome && (finished || !playing) && (
            <div
              className="mt-3 border-l-2 px-2 py-2 text-xs"
              style={{
                borderColor: data.outcome.succeeded ? '#6be0ad' : '#ff4d6a',
                background: '#0c222b',
              }}
            >
              <div
                className="tracking-hud mb-1 text-[10px] uppercase"
                style={{ color: data.outcome.succeeded ? '#6be0ad' : '#ff4d6a' }}
              >
                {data.outcome.succeeded ? 'Result' : 'Outcome'}
              </div>
              <div className="text-[#dcf0f8]">{data.outcome.product}</div>
              <div className="mb-1 text-[#86a9b6]">{data.outcome.appearance}</div>
              <ul className="mb-1 flex flex-col gap-0.5 text-[#5b7a86]">
                {data.outcome.observations.map((o, i) => <li key={i}>- {o}</li>)}
              </ul>
              <div style={{ color: data.outcome.succeeded ? '#6be0ad' : '#ff4d6a' }}>
                {data.outcome.verdict}
              </div>
            </div>
          )}

          {other.length > 0 && (
            <div className="mt-3 border-l-2 border-[#ff9a4c] bg-[#0c222b] px-2 py-1.5 text-xs text-[#ff9a4c]">
              {other.map((w, i) => <div key={i}>{w}</div>)}
            </div>
          )}
          {data && data.short.length > 0 && (
            <div className="mt-3 border-l-2 border-[#ffb340] bg-[#0c222b] px-2 py-1.5 text-xs text-[#ffb340]">
              {data.short.map((s, i) => <div key={i}>{s}</div>)}
            </div>
          )}
        </aside>
      </div>
    </div>
  )
}
