import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Canvas, useFrame, useLoader } from '@react-three/fiber'
import { Bounds, ContactShadows, Grid, OrbitControls } from '@react-three/drei'
import { Bloom, EffectComposer, Vignette } from '@react-three/postprocessing'
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js'
import * as THREE from 'three'
import { useStore } from '../store'

/* Tool names arrive over the socket fully qualified, as
   mcp__assembly__auto_assemble, so match on the suffix rather than equality. */
export function isAssemblyTool(tool?: string): boolean {
  return !!tool && (tool.includes('auto_assemble') || tool.includes('exploded_view'))
}

/* The assembly viewer.

   The solver already decided where every part goes; this draws that decision.
   Transforms are read from the stored solve rather than recomputed in the
   browser, so the thing you rotate on screen cannot drift from the thing that
   gets printed — there is one solver and one answer.

   Three things it has to do, in order of how much they matter:
   rotate the finished object, pull it apart, and play the build back one step
   at a time. The last one is the reason this exists rather than a static PNG:
   watching a part travel to where it belongs tells you how it goes together in
   a way a finished picture never does. */

// Same palette as emit.py, so the OpenSCAD render and this agree on which part
// is which. Two sources of colour would be two ways to be confused.
const PALETTE = [
  '#52c7e6',
  '#ffb340',
  '#6be0ad',
  '#f2738c',
  '#a69ef2',
  '#e6d973',
]

export interface Placement {
  part: string
  mated_to: string | null
  via: string | null
  rot?: number[][]
  pos?: number[]
  mate_axis?: number[]
  mesh?: string
}

export interface AssemblyData {
  name: string
  parts: string[]
  steps: string[]
  unplaced: string[]
  grams?: number | null
  volume_cm3?: number | null
  placements: Placement[]
  has_transforms?: boolean
}

/** Build a THREE matrix from the solver's row-major rotation plus translation.
 *  THREE's Matrix4.set is row-major too, so this is a direct transcription —
 *  no transpose, which is the classic way to get a mirrored assembly. */
function matrixOf(p: Placement): THREE.Matrix4 {
  const m = new THREE.Matrix4()
  const r = p.rot
  const t = p.pos ?? [0, 0, 0]
  if (!r) return m.setPosition(t[0], t[1], t[2])
  m.set(
    r[0][0], r[0][1], r[0][2], t[0],
    r[1][0], r[1][1], r[1][2], t[1],
    r[2][0], r[2][1], r[2][2], t[2],
    0, 0, 0, 1,
  )
  return m
}

interface PartProps {
  placement: Placement
  index: number
  explode: number
  visible: boolean
  active: boolean
  dimmed: boolean
}

function Part({ placement, index, explode, visible, active, dimmed }: PartProps) {
  const geometry = useLoader(STLLoader, placement.mesh ?? '')
  const ref = useRef<THREE.Group>(null)

  // Where this part rests once seated, and where it sits when pulled apart.
  const { seated, axis } = useMemo(() => {
    const m = matrixOf(placement)
    const seated = new THREE.Vector3(
      m.elements[12], m.elements[13], m.elements[14],
    )
    const a = placement.mate_axis ?? [0, 0, 1]
    return { seated, axis: new THREE.Vector3(a[0], a[1], a[2]) }
  }, [placement])

  const basis = useMemo(() => matrixOf(placement), [placement])

  useFrame((_, delta) => {
    const g = ref.current
    if (!g) return

    // Parts not yet reached in a playback sit out along their mate axis and
    // fly in. Lerping rather than snapping is the whole point: the motion is
    // what communicates how the piece approaches its seat.
    const target = visible
      ? seated.clone().addScaledVector(axis, explode * index)
      : seated.clone().addScaledVector(axis, 55 + explode * index)

    g.position.lerp(target, Math.min(1, delta * 6))

    // Distance still to travel drives the glow, so a part burns brightest in
    // flight and cools as it seats. Bloom turns that into the part visibly
    // locking home rather than just arriving.
    const travelling = Math.min(1, g.position.distanceTo(target) / 25)

    const wantOpacity = visible ? (dimmed ? 0.22 : 1) : 0
    const wantGlow = visible ? (active ? 0.85 : 0.12) + travelling * 1.1 : 0

    g.traverse((child) => {
      const mesh = child as THREE.Mesh
      const mat = mesh.material as THREE.MeshStandardMaterial | undefined
      if (!mat || Array.isArray(mat)) return
      mat.opacity += (wantOpacity - mat.opacity) * Math.min(1, delta * 8)
      mat.transparent = mat.opacity < 0.99
      mat.emissiveIntensity += (wantGlow - mat.emissiveIntensity) * Math.min(1, delta * 7)
    })
  })

  const colour = PALETTE[index % PALETTE.length]

  return (
    <group ref={ref}>
      <mesh
        geometry={geometry}
        matrixAutoUpdate={false}
        matrix={new THREE.Matrix4().extractRotation(basis)}
        castShadow
        receiveShadow
      >
        <meshStandardMaterial
          color={colour}
          metalness={0.45}
          roughness={0.28}
          transparent
          opacity={0}
          emissive={colour}
          emissiveIntensity={0}
        />
      </mesh>
    </group>
  )
}

function Rig({ data, explode, upTo, activeIndex }: {
  data: AssemblyData
  explode: number
  upTo: number
  activeIndex: number
}) {
  return (
    <Bounds fit clip observe margin={1.35}>
      <group>
        {data.placements.map((p, i) => (
          <Suspense key={`${p.part}-${i}`} fallback={null}>
            <Part
              placement={p}
              index={i}
              explode={explode}
              visible={i <= upTo}
              active={i === activeIndex}
              dimmed={activeIndex >= 0 && i !== activeIndex}
            />
          </Suspense>
        ))}
      </group>
    </Bounds>
  )
}

export default function AssemblyViewer() {
  const [list, setList] = useState<{ name: string }[]>([])
  const [name, setName] = useState<string | null>(null)
  const [data, setData] = useState<AssemblyData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [explode, setExplode] = useState(0)
  const [step, setStep] = useState(-1)      // -1 = show everything, seated
  const [playing, setPlaying] = useState(false)
  const [building, setBuilding] = useState(false)
  // Set when a live build lands, so playback starts once its data has loaded
  // rather than against whatever was on screen before.
  const autoplay = useRef(false)

  const activity = useStore((s) => s.activity)

  useEffect(() => {
    fetch('/api/assembly')
      .then((r) => r.json())
      .then((rows) => {
        setList(rows)
        if (rows.length && !name) setName(rows[0].name)
      })
      .catch(() => setError('Could not reach the assembly API.'))
  }, [])

  /* Watch Jarvis work. Tool activity is already streamed for the console, so
     this listens to the same feed rather than adding a second channel: when an
     assembly finishes, reload and play it back without anyone clicking. */
  const lastSeen = useRef<string | null>(null)
  useEffect(() => {
    const event = [...activity].reverse().find((a) => isAssemblyTool(a.tool))
    if (!event || event.id === lastSeen.current) return
    lastSeen.current = event.id

    if (event.kind !== 'tool_result') {
      setBuilding(true)
      return
    }

    setBuilding(false)
    fetch('/api/assembly')
      .then((r) => r.json())
      .then((rows: { name: string }[]) => {
        setList(rows)
        if (!rows.length) return
        autoplay.current = true
        // Newest first from the API. Re-selecting the same name still needs a
        // reload, since its geometry has just changed underneath us.
        if (rows[0].name === name) void loadAssembly(rows[0].name)
        else setName(rows[0].name)
      })
      .catch(() => setError('Could not reload after the build.'))
  }, [activity, name])

  const loadAssembly = useCallback(async (which: string) => {
    setError(null)
    try {
      const response = await fetch(`/api/assembly/${which}`)
      if (!response.ok) throw new Error('not found')
      const d: AssemblyData = await response.json()
      setData(d)

      if (autoplay.current) {
        // Start from nothing and build up, which is the point of watching.
        autoplay.current = false
        setStep(0)
        setPlaying(true)
      } else {
        setStep(-1)
      }

      if (d.has_transforms === false) {
        setError('This assembly predates transform storage — re-run auto_assemble to view it in 3D.')
      }
    } catch {
      setError(`Could not load ${which}.`)
    }
  }, [])

  useEffect(() => {
    if (name) void loadAssembly(name)
  }, [name, loadAssembly])

  // Playback: reveal one more part at a time, then stop at the end.
  useEffect(() => {
    if (!playing || !data) return
    const total = data.placements.length
    if (step >= total - 1) { setPlaying(false); return }
    const t = setTimeout(() => setStep((s) => s + 1), 900)
    return () => clearTimeout(t)
  }, [playing, step, data])

  const total = data?.placements.length ?? 0
  const upTo = step < 0 ? total - 1 : step
  const activeIndex = step < 0 ? -1 : step

  return (
    /* Same rooting as Workshop and Skills. It has to be positioned and above
       z-10: the background Scene is absolute, so a static sibling paints
       underneath it and the whole view is invisible. pt-20 clears the nav. */
    <div className="pointer-events-auto absolute inset-0 z-20 flex flex-col gap-3 p-4 pt-20 pb-28 text-[#dcf0f8]">
      <div className="hud-panel hud-clip flex flex-wrap items-center gap-3 p-3">
        <select
          className="rounded border border-[#163a46] bg-[#08181f] px-3 py-1.5 text-sm"
          value={name ?? ''}
          onChange={(e) => setName(e.target.value)}
        >
          {list.length === 0 && <option value="">no assemblies yet</option>}
          {list.map((a) => (
            <option key={a.name} value={a.name}>{a.name}</option>
          ))}
        </select>

        <button
          className="rounded border border-[#00d9ff] px-3 py-1.5 text-sm text-[#00d9ff] disabled:opacity-40"
          disabled={!data || total === 0}
          onClick={() => { setStep(playing ? step : -1); setPlaying(!playing) }}
        >
          {playing ? 'Pause' : 'Play build'}
        </button>

        <button
          className="rounded border border-[#163a46] px-3 py-1.5 text-sm disabled:opacity-40"
          disabled={!data}
          onClick={() => { setPlaying(false); setStep(-1) }}
        >
          Show finished
        </button>

        <label className="flex items-center gap-2 text-xs text-[#86a9b6]">
          Explode
          <input
            type="range"
            min={0}
            max={40}
            step={1}
            value={explode}
            onChange={(e) => setExplode(Number(e.target.value))}
            className="w-40"
          />
          <span className="w-10 font-mono tabular-nums">{explode}mm</span>
        </label>

        {building && (
          <span className="animate-pulse font-mono text-xs text-[#00d9ff]">
            building…
          </span>
        )}

        {data?.grams != null && (
          <span className="ml-auto font-mono text-xs text-[#5b7a86]">
            {data.volume_cm3?.toFixed(1)} cm3 · {data.grams} g PLA
          </span>
        )}
      </div>

      {error && (
        <div className="rounded border-l-2 border-[#ff9a4c] bg-[#08181f] px-3 py-2 text-sm text-[#ff9a4c]">
          {error}
        </div>
      )}

      <div className="flex min-h-0 flex-1 gap-3">
        <div className="hud-panel hud-clip relative min-h-0 flex-1 overflow-hidden">
          <Canvas
            dpr={[1, 2]}
            shadows
            camera={{ position: [90, 70, 90], fov: 42, near: 0.1, far: 4000 }}
            // Translucent clear colour so the HUD panel's own gradient and the
            // reactor behind it still read through, rather than the viewer
            // punching an opaque black hole in the console.
            gl={{ antialias: true, alpha: true, powerPreference: 'high-performance' }}
            onCreated={({ gl }) => gl.setClearColor(new THREE.Color('#00060a'), 0.55)}
          >
            <ambientLight intensity={0.55} />
            <directionalLight position={[60, 90, 40]} intensity={1.5} castShadow />
            <directionalLight position={[-70, 30, -50]} intensity={0.5} color="#00d9ff" />
            <Grid
              args={[400, 400]}
              cellSize={10}
              cellColor="#0c222b"
              sectionSize={50}
              sectionColor="#163a46"
              fadeDistance={520}
              infiniteGrid
              position={[0, -0.01, 0]}
            />
            {data && <Rig data={data} explode={explode} upTo={upTo} activeIndex={activeIndex} />}
            <ContactShadows position={[0, -0.02, 0]} opacity={0.5} scale={400} blur={2.4} far={120} />
            <OrbitControls makeDefault enableDamping dampingFactor={0.08} />
            {/* Same treatment as the console: the emissive materials are
                deliberately over-bright so bloom turns them into real glow. */}
            <EffectComposer multisampling={0}>
              <Bloom intensity={0.9} luminanceThreshold={0.22} luminanceSmoothing={0.9} mipmapBlur />
              <Vignette eskil={false} offset={0.2} darkness={0.75} />
            </EffectComposer>
          </Canvas>

          {!data && !error && (
            <div className="absolute inset-0 grid place-items-center text-sm text-[#5b7a86]">
              Ask Jarvis to assemble something.
            </div>
          )}
        </div>

        <aside className="hud-panel hud-clip w-72 shrink-0 overflow-y-auto p-3">
          <h3 className="mb-2 font-mono text-[0.66rem] uppercase tracking-[0.16em] text-[#5b7a86]">
            Assembly steps
          </h3>
          <ol className="flex flex-col gap-1.5 text-sm">
            {(data?.steps ?? []).map((s, i) => (
              <li
                key={i}
                className={
                  'cursor-pointer rounded px-2 py-1.5 transition-colors ' +
                  (i === activeIndex
                    ? 'bg-[#0c222b] text-[#00d9ff]'
                    : 'text-[#86a9b6] hover:bg-[#0c222b]')
                }
                onClick={() => { setPlaying(false); setStep(i) }}
              >
                {s}
              </li>
            ))}
            {data?.steps?.length === 0 && (
              <li className="text-[#5b7a86]">No steps recorded.</li>
            )}
          </ol>

          {data && data.unplaced.length > 0 && (
            <div className="mt-3 rounded border-l-2 border-[#ff4d6a] bg-[#0c222b] px-2 py-1.5 text-xs text-[#ff4d6a]">
              Not placed: {data.unplaced.join(', ')}
            </div>
          )}
        </aside>
      </div>
    </div>
  )
}
