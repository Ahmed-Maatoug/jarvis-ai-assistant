import { useMemo, useRef, useState } from 'react'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'
import { GlassShell, Liquid, ReagentBottle, capacityOf, type VesselShape } from './Glassware'
import { hazardColour, liquidColour } from '../reagents'

/* The bench, and the choreography of a pour.

   The first version tipped a bottle where it stood and the level jumped. That
   is not what pouring looks like, and the giveaway is that the liquid arrives
   before the bottle is over the glass.

   So a pour is staged the way a hand does it: lift, carry it across, tip, let
   it run, straighten, put it back. The vessel fills only while it runs, and
   the stream is drawn from the spout down to the actual surface, so the two
   can never disagree. Phase boundaries live in one table because they only
   read correctly if they stay in order. */

export interface BenchStep {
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

// Phase boundaries as a fraction of one step.
const LIFT = 0.16
const TRAVEL = 0.36
const TIP = 0.48
const POUR = 0.80
const RIGHT = 0.90

const CARRY_Y = 3.6
const POUR_TILT = -0.92          // enough to run, not enough to dump

/* Where the neck opening sits in the bottle's own coordinates, and where it
   has to end up in the world.

   The first version positioned the bottle's *base* and drew the stream at a
   guessed offset. Tilting swings the neck a long way — at this angle the spout
   ends up 2.85 units sideways and 1.27 up from the base — so the bottle was
   pouring into empty air 4.35 units from the flask.

   Deriving position from the spout instead of the other way round means the
   opening is over the mouth at whatever angle it happens to be tilted to, and
   the stream can start from exactly the same point. */
const SPOUT_LOCAL = new THREE.Vector3(0, 3.12, 0)
// Comfortably clear of the tallest vessel mouth (3.8 on the cylinder), so
// the bottle pours from above rather than lying across the glass.
const SPOUT_TARGET = new THREE.Vector3(0, 5.15, 0)

/** Where the bottle's origin must be for its spout to sit at `target`. */
function baseForSpout(target: THREE.Vector3, tilt: number): THREE.Vector3 {
  const swung = SPOUT_LOCAL.clone().applyAxisAngle(new THREE.Vector3(0, 0, 1), tilt)
  return target.clone().sub(swung)
}

// Below this chroma a liquid behaves as a solvent rather than a colourant.
const SOLVENT_CHROMA = 0.45

const easeInOut = (t: number) => (t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2)
const clamp01 = (t: number) => Math.max(0, Math.min(1, t))

function phase(t: number, from: number, to: number): number {
  if (t <= from) return 0
  if (t >= to) return 1
  return (t - from) / (to - from)
}

/** Rest positions along the back of the bench.
 *
 *  Spacing tightens and a second row opens as the count grows, so a
 *  twelve-reagent formulation still fits the frame instead of marching off
 *  the sides. Nothing here assumes three bottles. */
function restingSpots(count: number): THREE.Vector3[] {
  const perRow = count <= 6 ? count : Math.ceil(count / 2)
  const spacing = Math.max(1.9, Math.min(2.9, 17 / Math.max(1, perRow)))
  const out: THREE.Vector3[] = []

  for (let i = 0; i < count; i++) {
    const row = Math.floor(i / perRow)
    const inRow = i % perRow
    const width = Math.min(perRow, count - row * perRow)
    const start = -((width - 1) * spacing) / 2
    out.push(new THREE.Vector3(start + inRow * spacing, 0, -5.2 - row * 2.6))
  }
  return out
}

interface Live {
  fill: number
  colour: string
  t: number
  pouring: boolean
}

function Bottle({ home, colour, hazard, index, live, activeIndex }: {
  home: THREE.Vector3
  colour: string
  hazard: string
  index: number
  live: React.MutableRefObject<Live>
  activeIndex: React.MutableRefObject<number>
}) {
  const group = useRef<THREE.Group>(null)

  useFrame((_, delta) => {
    const g = group.current
    if (!g) return

    const active = activeIndex.current === index
    const t = live.current.t
    let target = home
    let tilt = 0

    if (active) {
      const lift = easeInOut(phase(t, 0, LIFT))
      const carry = easeInOut(phase(t, LIFT, TRAVEL))
      const back = easeInOut(phase(t, RIGHT, 1))

      // Tilt is resolved first, because where the bottle has to stand depends
      // on how far its neck has swung.
      tilt = POUR_TILT * (easeInOut(phase(t, TRAVEL, TIP)) - easeInOut(phase(t, POUR, RIGHT)))

      const raised = home.clone()
      raised.y = home.y + (CARRY_Y - home.y) * Math.max(lift, carry)
      const carried = raised.lerp(baseForSpout(SPOUT_TARGET, tilt), carry)
      target = carried.lerp(home, back)
    }

    // Eased rather than snapped, so scrubbing to another step puts the bottle
    // back gracefully instead of teleporting it.
    g.position.lerp(target, Math.min(1, delta * 7))
    g.rotation.z += (tilt - g.rotation.z) * Math.min(1, delta * 7)
  })

  return (
    <group ref={group} position={home}>
      <ReagentBottle colour={colour} hazardColour={hazardColour(hazard)} level={0.65} />
    </group>
  )
}

function Stream({ colour, live, capacity }: {
  colour: string
  live: React.MutableRefObject<Live>
  capacity: number
}) {
  const ref = useRef<THREE.Mesh>(null)

  useFrame((_, delta) => {
    const m = ref.current
    if (!m) return
    const { t, pouring, fill } = live.current
    const running = pouring && t > TIP && t < POUR

    const surface = fill * capacity
    const drop = Math.max(0.25, SPOUT_TARGET.y - surface)

    // Spans spout to surface exactly, and shortens as the level climbs.
    m.scale.y = drop
    m.position.set(SPOUT_TARGET.x, surface + drop / 2, SPOUT_TARGET.z)

    const mat = m.material as THREE.MeshStandardMaterial
    mat.opacity += ((running ? 0.9 : 0) - mat.opacity) * Math.min(1, delta * 12)
    mat.emissiveIntensity = 1.1 + Math.sin(performance.now() / 90) * 0.3
    m.visible = mat.opacity > 0.02
  })

  return (
    <mesh ref={ref}>
      {/* Unit height, scaled each frame, so the stream always spans spout to
          surface as the level rises under it. */}
      <cylinderGeometry args={[0.05, 0.085, 1, 14, 1, true]} />
      <meshStandardMaterial
        color={colour}
        transparent
        opacity={0}
        emissive={colour}
        emissiveIntensity={1.2}
        roughness={0.15}
        side={THREE.DoubleSide}
      />
    </mesh>
  )
}

function Splash({ colour, live, capacity }: {
  colour: string
  live: React.MutableRefObject<Live>
  capacity: number
}) {
  const ref = useRef<THREE.Mesh>(null)
  useFrame((_, delta) => {
    const m = ref.current
    if (!m) return
    const { t, pouring, fill } = live.current
    const running = pouring && t > TIP && t < POUR
    m.position.y = fill * capacity + 0.03
    const mat = m.material as THREE.MeshBasicMaterial
    const want = running ? 0.45 + Math.sin(performance.now() / 70) * 0.18 : 0
    mat.opacity += (want - mat.opacity) * Math.min(1, delta * 10)
    m.visible = mat.opacity > 0.02
  })
  return (
    <mesh ref={ref} position={[SPOUT_TARGET.x, 0, SPOUT_TARGET.z]} rotation={[-Math.PI / 2, 0, 0]}>
      <ringGeometry args={[0.1, 0.4, 24]} />
      <meshBasicMaterial color={colour} transparent opacity={0} side={THREE.DoubleSide} />
    </mesh>
  )
}

/** Blend of everything poured so far, weighted by tinting strength.
 *
 *  Volume alone is wrong, and obviously so on screen: 200ml of water against
 *  40g of copper sulfate came out pale, when in reality that much sulfate
 *  turns the water deep blue. A saturated substance colours far beyond its
 *  share of the volume, so saturation scales the weight. Water still dilutes
 *  — it just no longer overrules a pigment. */
function blend(steps: BenchStep[], upTo: number, partial: number): string {
  const mixed = new THREE.Color('#1b3a44')
  const hsl = { h: 0, s: 0, l: 0 }
  let total = 0

  for (let i = 0; i <= upTo && i < steps.length; i++) {
    const s = steps[i]
    if (s.action !== 'pour' || s.amount <= 0) continue
    const share = i === upTo ? s.amount * partial : s.amount
    if (share <= 0) continue

    const colour = new THREE.Color(liquidColour(s.chemical, s.hazard))
    colour.getHSL(hsl)

    // Solvent and colourant are different things, and scaling both by volume
    // gets it backwards: 200ml of water outweighed 40g of copper sulfate and
    // came out pale, when that much sulfate makes it deep blue. A colourless
    // liquid dilutes and contributes almost no tint however much you add;
    // above the threshold a substance colours in proportion to its chroma.
    const chroma = (1 - Math.abs(2 * hsl.l - 1)) * hsl.s
    const weight = chroma < SOLVENT_CHROMA
      ? share * 0.05
      : share * chroma * 8

    total += weight
    mixed.lerp(colour, weight / total)
  }
  return `#${mixed.getHexString()}`
}

export default function LabBench({ steps, current, playing, vessel = 'beaker' }: {
  steps: BenchStep[]
  current: number
  playing: boolean
  vessel?: VesselShape
}) {
  const chemicals = useMemo(
    () => [...new Set(steps.filter((s) => s.chemical).map((s) => s.chemical))],
    [steps],
  )
  const spots = useMemo(() => restingSpots(chemicals.length || 1), [chemicals.length])
  const capacity = capacityOf(vessel)

  const step = current >= 0 && current < steps.length ? steps[current] : null
  const pouring = step?.action === 'pour'
  const duration = pouring ? 1.9 : 1.0

  const bounds = useMemo(() => {
    const total = steps.filter((s) => s.action === 'pour').reduce((a, s) => a + s.amount, 0) || 1
    let before = 0
    for (let i = 0; i < current && i < steps.length; i++) {
      if (steps[i].action === 'pour') before += steps[i].amount
    }
    return { before: before / total, after: (before + (pouring && step ? step.amount : 0)) / total }
  }, [steps, current, pouring, step])

  const live = useRef<Live>({ fill: bounds.after, colour: '#1b3a44', t: 1, pouring: false })
  const activeIndex = useRef(-1)
  const elapsed = useRef(0)
  const lastStep = useRef(current)
  const swirl = useRef(0)

  // Only the liquid geometry needs React, and only when the level has moved
  // enough to see. Everything else is mutated in place each frame.
  const [level, setLevel] = useState(bounds.after)
  const [colour, setColour] = useState('#1b3a44')
  const tick = useRef(0)

  useFrame((_, delta) => {
    if (lastStep.current !== current) {
      lastStep.current = current
      elapsed.current = 0
    }
    elapsed.current = playing ? elapsed.current + delta : Math.max(elapsed.current, duration)

    const t = clamp01(elapsed.current / duration)
    const running = pouring ? easeInOut(phase(t, TIP, POUR)) : 1

    live.current.t = t
    live.current.pouring = !!pouring
    live.current.fill = pouring
      ? bounds.before + (bounds.after - bounds.before) * running
      : bounds.after
    live.current.colour = blend(steps, current, running)
    activeIndex.current = pouring && step ? chemicals.indexOf(step.chemical) : -1

    if (step?.action === 'stir') swirl.current += delta * 3

    // Rebuilding a lathe every frame is wasteful; every third is smooth to the
    // eye at a third of the cost.
    tick.current += 1
    if (tick.current % 3) return
    if (Math.abs(live.current.fill - level) > 0.004) setLevel(live.current.fill)
    if (live.current.colour !== colour) setColour(live.current.colour)
  })

  const streamColour = step?.chemical ? liquidColour(step.chemical, step.hazard) : '#8fd4e8'

  return (
    <group>
      {chemicals.map((c, i) => {
        const first = steps.find((s) => s.chemical === c)
        return (
          <Bottle
            key={c}
            home={spots[i]}
            colour={liquidColour(c, first?.hazard ?? 'unknown')}
            hazard={first?.hazard ?? 'unknown'}
            index={i}
            live={live}
            activeIndex={activeIndex}
          />
        )
      })}

      <GlassShell shape={vessel} />
      <Liquid shape={vessel} level={level} colour={colour} swirl={swirl.current} />

      <Stream colour={streamColour} live={live} capacity={capacity} />
      <Splash colour={streamColour} live={live} capacity={capacity} />

      <mesh position={[0, -0.02, -1]} rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
        <planeGeometry args={[28, 18]} />
        <meshStandardMaterial color="#08181f" roughness={0.85} metalness={0.1} />
      </mesh>
    </group>
  )
}
