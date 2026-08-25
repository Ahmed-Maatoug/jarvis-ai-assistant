import { useMemo } from 'react'
import * as THREE from 'three'

/* Lab glassware, turned rather than boxed.

   A cylinder reads as a tin can. Real glassware has a profile — the shoulder
   of a reagent bottle, the taper of an Erlenmeyer, the pouring lip of a beaker
   — and a lathe gives all of that from a handful of points for far less than
   modelling each one.

   Every vessel is built from the same two pieces: a glass shell, and a liquid
   volume that shares the shell's profile scaled slightly inward so it reads as
   contained rather than as a second object floating inside. */

export type VesselShape = 'beaker' | 'flask' | 'cylinder' | 'round' | 'bottle'

const GLASS = '#a8dced'

/** Profile points, as [radius, height] running bottom to top. */
const PROFILES: Record<VesselShape, [number, number][]> = {
  // Straight sides with a rolled lip, the way a real beaker is drawn.
  beaker: [
    [0, 0], [1.15, 0], [1.15, 0.06], [1.12, 0.1],
    [1.12, 2.5], [1.15, 2.6], [1.22, 2.72], [1.18, 2.78],
  ],
  // Erlenmeyer: broad conical base drawn into a narrow neck.
  flask: [
    [0, 0], [1.5, 0], [1.5, 0.12], [1.42, 0.2],
    [1.0, 1.3], [0.62, 2.1], [0.5, 2.5], [0.5, 3.0],
    [0.58, 3.12], [0.54, 3.2],
  ],
  // Graduated cylinder: tall, narrow, heavy foot.
  cylinder: [
    [0, 0], [0.95, 0], [0.95, 0.12], [0.62, 0.28],
    [0.62, 3.6], [0.7, 3.72], [0.66, 3.8],
  ],
  // Round-bottom flask on a short neck.
  round: [
    [0, 0.05], [0.6, 0.02], [1.1, 0.35], [1.35, 1.0],
    [1.1, 1.7], [0.62, 2.0], [0.5, 2.3], [0.5, 2.9],
    [0.58, 3.02], [0.54, 3.1],
  ],
  // Reagent bottle: straight body, shoulder, short neck for the cap.
  bottle: [
    [0, 0], [0.78, 0], [0.78, 0.08], [0.74, 0.16],
    [0.74, 1.9], [0.7, 2.1], [0.42, 2.45], [0.36, 2.6],
    [0.36, 3.0], [0.44, 3.06], [0.4, 3.12],
  ],
}

/** Interior height each shape can actually hold liquid to. */
const CAPACITY: Record<VesselShape, number> = {
  beaker: 2.4, flask: 2.0, cylinder: 3.5, round: 1.9, bottle: 1.85,
}

function latheGeometry(shape: VesselShape, inset = 0): THREE.LatheGeometry {
  const points = PROFILES[shape].map(
    ([r, y]) => new THREE.Vector2(Math.max(0, r - inset), y),
  )
  return new THREE.LatheGeometry(points, 48)
}

export function capacityOf(shape: VesselShape): number {
  return CAPACITY[shape]
}

export function GlassShell({ shape, opacity = 0.16 }: { shape: VesselShape; opacity?: number }) {
  const geometry = useMemo(() => latheGeometry(shape), [shape])
  return (
    <mesh geometry={geometry} castShadow>
      {/* No transmission: it renders as milk at this thickness and hides the
          contents, which are the entire point. A thin, clear-coated shell
          reads as glass and lets the liquid colour through. */}
      <meshPhysicalMaterial
        color={GLASS}
        transparent
        opacity={opacity}
        roughness={0.02}
        metalness={0}
        clearcoat={1}
        clearcoatRoughness={0.02}
        depthWrite={false}
        side={THREE.DoubleSide}
      />
    </mesh>
  )
}

/** The liquid inside, clipped to a fill level.
 *
 *  Uses the vessel's own profile inset slightly, so liquid in a conical flask
 *  is conical — the thing that makes a filled flask look filled rather than
 *  like a cylinder hidden inside glass. */
export function Liquid({
  shape,
  level,
  colour,
  swirl = 0,
}: {
  shape: VesselShape
  level: number
  colour: string
  swirl?: number
}) {
  const geometry = useMemo(() => {
    const inset = 0.055
    const height = CAPACITY[shape] * Math.max(0, Math.min(1, level))
    if (height <= 0.01) return null

    const profile = PROFILES[shape]
    const points: THREE.Vector2[] = []
    for (const [r, y] of profile) {
      if (y > height) break
      points.push(new THREE.Vector2(Math.max(0, r - inset), y))
    }
    if (points.length < 2) {
      points.push(new THREE.Vector2(0, 0))
      points.push(new THREE.Vector2(Math.max(0, profile[1][0] - inset), height))
    }
    // Close the surface flat at the fill line.
    const last = points[points.length - 1]
    points.push(new THREE.Vector2(last.x, height))
    points.push(new THREE.Vector2(0, height))
    return new THREE.LatheGeometry(points, 48)
  }, [shape, level])

  if (!geometry) return null

  return (
    <mesh geometry={geometry} rotation={[0, swirl, 0]}>
      <meshStandardMaterial
        color={colour}
        transparent
        opacity={0.9}
        roughness={0.35}
        metalness={0}
        emissive={colour}
        emissiveIntensity={0.34}
        side={THREE.DoubleSide}
      />
    </mesh>
  )
}

/** A reagent bottle: glass, its contents, a cap and a label band. */
export function ReagentBottle({
  colour,
  hazardColour,
  level = 0.75,
}: {
  colour: string
  hazardColour: string
  level?: number
}) {
  return (
    <group>
      <GlassShell shape="bottle" opacity={0.14} />
      <Liquid shape="bottle" level={level} colour={colour} />
      <mesh position={[0, 3.16, 0]}>
        <cylinderGeometry args={[0.44, 0.44, 0.22, 24]} />
        <meshStandardMaterial color="#22404b" roughness={0.65} metalness={0.2} />
      </mesh>
      {/* Label band, in the hazard colour, so class reads from across the bench. */}
      <mesh position={[0, 1.15, 0]}>
        <cylinderGeometry args={[0.77, 0.77, 0.5, 32, 1, true]} />
        <meshStandardMaterial
          color={hazardColour}
          transparent
          opacity={0.55}
          emissive={hazardColour}
          emissiveIntensity={0.35}
          side={THREE.DoubleSide}
        />
      </mesh>
    </group>
  )
}
