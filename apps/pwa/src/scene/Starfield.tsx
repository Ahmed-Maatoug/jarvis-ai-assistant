import { useMemo, useRef } from 'react'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'

/* Three star shells at different depths. Each drifts at its own rate and
   responds to the pointer by a different amount, so moving the cursor
   produces real parallax separation rather than a flat pan. */
const SHELLS = [
  { count: 1400, spread: 34, size: 0.055, opacity: 0.85, drift: 0.006, parallax: 0.9 },
  { count: 900, spread: 58, size: 0.09, opacity: 0.55, drift: 0.003, parallax: 0.45 },
  { count: 500, spread: 92, size: 0.16, opacity: 0.3, drift: 0.0015, parallax: 0.18 },
]

function Shell({
  count,
  spread,
  size,
  opacity,
  drift,
  parallax,
}: (typeof SHELLS)[number]) {
  const ref = useRef<THREE.Points>(null)

  const { positions, colors } = useMemo(() => {
    const positions = new Float32Array(count * 3)
    const colors = new Float32Array(count * 3)
    const cool = new THREE.Color('#8fdcff')
    const warm = new THREE.Color('#ffd9a0')
    const white = new THREE.Color('#ffffff')
    for (let i = 0; i < count; i++) {
      positions[i * 3] = (Math.random() - 0.5) * spread * 2
      positions[i * 3 + 1] = (Math.random() - 0.5) * spread * 2
      positions[i * 3 + 2] = -Math.random() * spread - 6
      const roll = Math.random()
      const c = roll > 0.9 ? warm : roll > 0.55 ? white : cool
      const dim = 0.55 + Math.random() * 0.45
      colors[i * 3] = c.r * dim
      colors[i * 3 + 1] = c.g * dim
      colors[i * 3 + 2] = c.b * dim
    }
    return { positions, colors }
  }, [count, spread])

  useFrame(({ pointer }, dt) => {
    if (!ref.current) return
    ref.current.rotation.z += dt * drift
    ref.current.position.x = THREE.MathUtils.lerp(
      ref.current.position.x,
      -pointer.x * parallax * 2.6,
      dt * 1.6,
    )
    ref.current.position.y = THREE.MathUtils.lerp(
      ref.current.position.y,
      -pointer.y * parallax * 1.8,
      dt * 1.6,
    )
  })

  return (
    <points ref={ref}>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
        <bufferAttribute attach="attributes-color" args={[colors, 3]} />
      </bufferGeometry>
      <pointsMaterial
        size={size}
        vertexColors
        transparent
        opacity={opacity}
        sizeAttenuation
        depthWrite={false}
        blending={THREE.AdditiveBlending}
      />
    </points>
  )
}

export default function Starfield() {
  return (
    <group>
      {SHELLS.map((s, i) => (
        <Shell key={i} {...s} />
      ))}
    </group>
  )
}
