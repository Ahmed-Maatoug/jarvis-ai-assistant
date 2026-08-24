import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Canvas, useFrame } from '@react-three/fiber'
import { ContactShadows, Grid, OrbitControls } from '@react-three/drei'
import { Bloom, EffectComposer, Vignette } from '@react-three/postprocessing'
import * as THREE from 'three'
import { useStore } from '../store'

/* The lab bench.

   Same idea as the assembly viewer, for liquids: the formulation is already
   written, this plays it. A pour step tips the right bottle, runs a stream into
   the vessel, and raises the level by that step's share of the total volume.

   The colour in the vessel is the running blend of everything added so far,
   weighted by volume, so watching it change is watching the chemistry rather
   than watching a progress bar. Bottles are coloured by hazard class, matching
   the shelf, so an oxidiser looks like an oxidiser wherever you see it. */

export function isLabTool(tool?: string): boolean {
  return !!tool && (tool.includes('add_step') || tool.includes('make_formulation')
    || tool.includes('show_formulation') || tool.includes('new_formulation'))
}

export interface LabStep {
  action: string
  chemical: string
  amount: number
  unit: string
  seconds: number
  note: string
  hazard: string
  colour: string
  describe: string
}

export interface Formulation {
  name: string
  vessel: string
  notes: string
  warnings: string[]
  in_stock: boolean
  short: string[]
  steps: LabStep[]
}

const GLASS = '#9fd8e8'

/** Where each bottle stands, spread along the back of the bench. */
function bottlePositions(count: number): THREE.Vector3[] {
  const spacing = 3.2
  const start = -((count - 1) * spacing) / 2
  return Array.from({ length: count }, (_, i) =>
    new THREE.Vector3(start + i * spacing, 0, -4.5),
  )
}

function Bottle({ position, colour, tilt, label }: {
  position: THREE.Vector3
  colour: string
  tilt: number
  label: string
}) {
  const ref = useRef<THREE.Group>(null)

  useFrame((_, delta) => {
    const g = ref.current
    if (!g) return
    // Tip toward the vessel while pouring, and settle back afterwards.
    g.rotation.z += (tilt - g.rotation.z) * Math.min(1, delta * 4)
    const lift = tilt > 0.05 ? 1.1 : 0
    g.position.y += (lift - g.position.y) * Math.min(1, delta * 4)
  })

  return (
    <group ref={ref} position={position} name={label}>
      <mesh position={[0, 1.1, 0]} castShadow>
        <cylinderGeometry args={[0.62, 0.62, 2.2, 28]} />
        <meshStandardMaterial
          color={colour}
          transparent
          opacity={0.55}
          roughness={0.08}
          metalness={0.1}
          emissive={colour}
          emissiveIntensity={0.25}
        />
      </mesh>
      <mesh position={[0, 2.5, 0]}>
        <cylinderGeometry args={[0.2, 0.34, 0.7, 20]} />
        <meshStandardMaterial color={GLASS} transparent opacity={0.4} roughness={0.05} />
      </mesh>
      <mesh position={[0, 2.92, 0]}>
        <cylinderGeometry args={[0.24, 0.24, 0.18, 20]} />
        <meshStandardMaterial color="#2a4a56" roughness={0.6} />
      </mesh>
    </group>
  )
}

function Vessel({ fill, colour, swirl, shape }: {
  fill: number
  colour: string
  swirl: number
  shape: string
}) {
  const liquid = useRef<THREE.Mesh>(null)
  const height = 3.0
  const radius = shape === 'flask' ? 1.5 : 1.25

  useFrame((_, delta) => {
    const m = liquid.current
    if (!m) return
    const target = Math.max(0.001, Math.min(1, fill))
    const current = m.scale.y
    const next = current + (target - current) * Math.min(1, delta * 3)
    m.scale.y = next
    m.position.y = (next * height) / 2 + 0.06
    // Stirring shows as the surface rotating rather than the glass moving.
    m.rotation.y += swirl * delta * 6
  })

  return (
    <group>
      <mesh position={[0, height / 2, 0]}>
        <cylinderGeometry args={[radius, radius * 0.92, height, 40, 1, true]} />
        <meshStandardMaterial
          color={GLASS}
          transparent
          opacity={0.22}
          roughness={0.03}
          metalness={0.2}
          side={THREE.DoubleSide}
        />
      </mesh>
      <mesh position={[0, 0.04, 0]} receiveShadow>
        <cylinderGeometry args={[radius * 0.92, radius * 0.92, 0.08, 40]} />
        <meshStandardMaterial color={GLASS} transparent opacity={0.35} roughness={0.05} />
      </mesh>

      <mesh ref={liquid} position={[0, 0.06, 0]}>
        <cylinderGeometry args={[radius * 0.88, radius * 0.86, height, 40]} />
        <meshStandardMaterial
          color={colour}
          transparent
          opacity={0.86}
          roughness={0.15}
          emissive={colour}
          emissiveIntensity={0.45}
        />
      </mesh>
    </group>
  )
}

function Stream({ from, colour, active }: {
  from: THREE.Vector3 | null
  colour: string
  active: boolean
}) {
  const ref = useRef<THREE.Mesh>(null)

  useFrame((_, delta) => {
    const m = ref.current
    if (!m) return
    const mat = m.material as THREE.MeshStandardMaterial
    const want = active && from ? 0.85 : 0
    mat.opacity += (want - mat.opacity) * Math.min(1, delta * 9)
    m.visible = mat.opacity > 0.02
  })

  const { position, rotation, length } = useMemo(() => {
    if (!from) return { position: new THREE.Vector3(), rotation: new THREE.Euler(), length: 0.1 }
    const spout = from.clone().add(new THREE.Vector3(0.55, 3.5, 0))
    const rim = new THREE.Vector3(0, 3.0, 0)
    const mid = spout.clone().add(rim).multiplyScalar(0.5)
    const dir = rim.clone().sub(spout)
    const quat = new THREE.Quaternion().setFromUnitVectors(
      new THREE.Vector3(0, 1, 0), dir.clone().normalize(),
    )
    return {
      position: mid,
      rotation: new THREE.Euler().setFromQuaternion(quat),
      length: dir.length(),
    }
  }, [from])

  return (
    <mesh ref={ref} position={position} rotation={rotation}>
      <cylinderGeometry args={[0.075, 0.05, length, 12]} />
      <meshStandardMaterial
        color={colour}
        transparent
        opacity={0}
        emissive={colour}
        emissiveIntensity={1.2}
        roughness={0.1}
      />
    </mesh>
  )
}

/** Blend everything poured so far, weighted by volume. */
function blend(steps: LabStep[], upTo: number): string {
  const mixed = new THREE.Color('#16323c')
  let total = 0
  for (let i = 0; i <= upTo && i < steps.length; i++) {
    const s = steps[i]
    if (s.action !== 'pour' || s.amount <= 0) continue
    total += s.amount
    mixed.lerp(new THREE.Color(s.colour), s.amount / total)
  }
  return `#${mixed.getHexString()}`
}

function Bench({ steps, current }: { steps: LabStep[]; current: number }) {
  const chemicals = useMemo(
    () => [...new Set(steps.filter((s) => s.chemical).map((s) => s.chemical))],
    [steps],
  )
  const positions = useMemo(() => bottlePositions(chemicals.length || 1), [chemicals.length])

  const step = current >= 0 && current < steps.length ? steps[current] : null
  const pouring = step?.action === 'pour'
  const pourIndex = pouring ? chemicals.indexOf(step.chemical) : -1

  // Fill is the share of total volume poured up to and including this step.
  const { fill, colour } = useMemo(() => {
    const total = steps.filter((s) => s.action === 'pour').reduce((a, s) => a + s.amount, 0) || 1
    let done = 0
    for (let i = 0; i <= current && i < steps.length; i++) {
      if (steps[i].action === 'pour') done += steps[i].amount
    }
    return { fill: Math.min(1, done / total), colour: blend(steps, current) }
  }, [steps, current])

  const colourOf = (chemical: string) =>
    steps.find((s) => s.chemical === chemical)?.colour ?? '#5b7a86'

  return (
    <group>
      {chemicals.map((c, i) => (
        <Bottle
          key={c}
          position={positions[i]}
          colour={colourOf(c)}
          tilt={i === pourIndex ? -0.75 : 0}
          label={c}
        />
      ))}
      <Vessel
        fill={fill}
        colour={colour}
        swirl={step?.action === 'stir' ? 1 : 0}
        shape="beaker"
      />
      <Stream
        from={pourIndex >= 0 ? positions[pourIndex] : null}
        colour={pourIndex >= 0 ? colourOf(chemicals[pourIndex]) : '#ffffff'}
        active={pouring}
      />
    </group>
  )
}

export default function LabViewer() {
  const [list, setList] = useState<{ name: string }[]>([])
  const [name, setName] = useState<string | null>(null)
  const [data, setData] = useState<Formulation | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [step, setStep] = useState(-1)
  const [playing, setPlaying] = useState(false)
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

  // Follow Jarvis: any bench tool means the formulation changed underneath us.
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

  useEffect(() => {
    if (!playing || !data) return
    if (step >= data.steps.length - 1) { setPlaying(false); return }
    const s = data.steps[step]
    const ms = s?.action === 'pour' ? 1600 : Math.min(2400, Math.max(900, (s?.seconds ?? 1) * 40))
    const t = setTimeout(() => setStep((v) => v + 1), ms)
    return () => clearTimeout(t)
  }, [playing, step, data])

  const danger = (data?.warnings ?? []).filter((w) => w.startsWith('[DANGER]'))
  const other = (data?.warnings ?? []).filter((w) => !w.startsWith('[DANGER]'))

  return (
    <div className="pointer-events-auto absolute inset-0 z-20 flex flex-col gap-3 p-4 pt-20 text-[#dcf0f8]">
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
            camera={{ position: [0, 6.5, 12], fov: 46 }}
            gl={{ antialias: true, alpha: true, powerPreference: 'high-performance' }}
            onCreated={({ gl }) => gl.setClearColor(new THREE.Color('#00060a'), 0.55)}
          >
            <ambientLight intensity={0.6} />
            <directionalLight position={[6, 12, 8]} intensity={1.4} castShadow />
            <directionalLight position={[-8, 5, -6]} intensity={0.5} color="#00d9ff" />
            <Grid
              args={[60, 60]}
              cellSize={1}
              cellColor="#0c222b"
              sectionSize={5}
              sectionColor="#163a46"
              fadeDistance={44}
              infiniteGrid
              position={[0, -0.01, 0]}
            />
            {data && <Bench steps={data.steps} current={step} />}
            <ContactShadows position={[0, 0, 0]} opacity={0.45} scale={40} blur={2.2} far={12} />
            <OrbitControls makeDefault enableDamping dampingFactor={0.08} target={[0, 1.6, 0]} />
            <EffectComposer multisampling={0}>
              <Bloom intensity={1.0} luminanceThreshold={0.2} luminanceSmoothing={0.9} mipmapBlur />
              <Vignette eskil={false} offset={0.2} darkness={0.75} />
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
