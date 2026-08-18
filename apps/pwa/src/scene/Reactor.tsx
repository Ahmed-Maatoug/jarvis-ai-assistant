import { useMemo, useRef } from 'react'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'
import type { AssistantState } from '../store'

/* The arc reactor. Everything here is driven by two inputs:
   `level`  — live audio amplitude 0..1
   `state`  — what Jarvis is doing, which sets the palette and cadence
   so the object reads as alive rather than decorative.                    */

const STATE_COLOR: Record<AssistantState, THREE.Color> = {
  idle: new THREE.Color('#00d9ff'),
  listening: new THREE.Color('#3bffb0'),
  thinking: new THREE.Color('#ffb340'),
  speaking: new THREE.Color('#00d9ff'),
  offline: new THREE.Color('#ff3b5c'),
}

const CORE_VERT = /* glsl */ `
  varying vec3 vNormal;
  varying vec3 vView;
  varying vec3 vPos;
  void main() {
    vNormal = normalize(normalMatrix * normal);
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    vView = normalize(-mv.xyz);
    vPos = position;
    gl_Position = projectionMatrix * mv;
  }
`

/* Fresnel rim + layered value-noise plasma. The rim is what makes it feel
   like contained energy instead of a lit ball. */
const CORE_FRAG = /* glsl */ `
  uniform float uTime;
  uniform float uLevel;
  uniform vec3  uColor;
  varying vec3 vNormal;
  varying vec3 vView;
  varying vec3 vPos;

  vec3 hash3(vec3 p) {
    p = vec3(dot(p, vec3(127.1, 311.7, 74.7)),
             dot(p, vec3(269.5, 183.3, 246.1)),
             dot(p, vec3(113.5, 271.9, 124.6)));
    return -1.0 + 2.0 * fract(sin(p) * 43758.5453123);
  }

  float noise(vec3 p) {
    vec3 i = floor(p);
    vec3 f = fract(p);
    vec3 u = f * f * (3.0 - 2.0 * f);
    return mix(
      mix(mix(dot(hash3(i + vec3(0,0,0)), f - vec3(0,0,0)),
              dot(hash3(i + vec3(1,0,0)), f - vec3(1,0,0)), u.x),
          mix(dot(hash3(i + vec3(0,1,0)), f - vec3(0,1,0)),
              dot(hash3(i + vec3(1,1,0)), f - vec3(1,1,0)), u.x), u.y),
      mix(mix(dot(hash3(i + vec3(0,0,1)), f - vec3(0,0,1)),
              dot(hash3(i + vec3(1,0,1)), f - vec3(1,0,1)), u.x),
          mix(dot(hash3(i + vec3(0,1,1)), f - vec3(0,1,1)),
              dot(hash3(i + vec3(1,1,1)), f - vec3(1,1,1)), u.x), u.y), u.z);
  }

  float fbm(vec3 p) {
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 4; i++) { v += a * noise(p); p *= 2.03; a *= 0.5; }
    return v;
  }

  void main() {
    float fres = pow(1.0 - max(dot(normalize(vNormal), normalize(vView)), 0.0), 2.4);
    float plasma = fbm(vPos * 2.4 + vec3(0.0, uTime * 0.35, uTime * 0.18));
    plasma = smoothstep(-0.25, 0.75, plasma);

    float pulse = 0.72 + 0.28 * sin(uTime * 2.1) + uLevel * 0.9;
    vec3 col = uColor * (0.30 + plasma * 0.85) * pulse;
    col += uColor * fres * (1.7 + uLevel * 2.4);
    col += vec3(0.85, 0.97, 1.0) * pow(fres, 3.5) * 0.65;

    float alpha = clamp(0.30 + fres * 0.85 + plasma * 0.30, 0.0, 1.0);
    gl_FragColor = vec4(col, alpha);
  }
`

function Core({ level, color }: { level: number; color: THREE.Color }) {
  const mat = useRef<THREE.ShaderMaterial>(null)
  const uniforms = useMemo(
    () => ({
      uTime: { value: 0 },
      uLevel: { value: 0 },
      uColor: { value: color.clone() },
    }),
    [], // eslint-disable-line react-hooks/exhaustive-deps
  )

  useFrame((_, dt) => {
    if (!mat.current) return
    const u = mat.current.uniforms
    u.uTime.value += dt
    // Ease toward the target so the core swells instead of snapping.
    u.uLevel.value += (level - u.uLevel.value) * Math.min(1, dt * 7)
    ;(u.uColor.value as THREE.Color).lerp(color, Math.min(1, dt * 3))
  })

  return (
    <mesh>
      <icosahedronGeometry args={[1, 24]} />
      <shaderMaterial
        ref={mat}
        uniforms={uniforms}
        vertexShader={CORE_VERT}
        fragmentShader={CORE_FRAG}
        transparent
        depthWrite={false}
        blending={THREE.AdditiveBlending}
      />
    </mesh>
  )
}

/* Concentric gyroscope rings on independent axes — the parallax between them
   is most of what sells depth on a flat screen. */
function Rings({ level, color }: { level: number; color: THREE.Color }) {
  const g = useRef<THREE.Group>(null)
  const rings = useMemo(
    () => [
      { r: 1.55, tube: 0.012, tilt: [Math.PI / 2, 0, 0], spin: 0.35, seg: 128 },
      { r: 1.95, tube: 0.008, tilt: [Math.PI / 2.4, 0.5, 0], spin: -0.22, seg: 128 },
      { r: 2.45, tube: 0.006, tilt: [Math.PI / 1.8, -0.4, 0.3], spin: 0.16, seg: 96 },
      { r: 3.1, tube: 0.004, tilt: [Math.PI / 2.2, 0.9, -0.2], spin: -0.1, seg: 96 },
    ],
    [],
  )

  useFrame((_, dt) => {
    if (!g.current) return
    g.current.children.forEach((child, i) => {
      child.rotation.z += dt * rings[i].spin * (1 + level * 2.2)
    })
    const s = 1 + level * 0.09
    g.current.scale.setScalar(THREE.MathUtils.lerp(g.current.scale.x, s, dt * 6))
  })

  return (
    <group ref={g}>
      {rings.map((r, i) => (
        <mesh key={i} rotation={r.tilt as [number, number, number]}>
          <torusGeometry args={[r.r, r.tube, 8, r.seg]} />
          <meshBasicMaterial
            color={color}
            transparent
            opacity={0.55 - i * 0.08}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
      ))}
    </group>
  )
}

/* Orbiting motes. Cheap (one draw call) but they give the core a sense of
   scale and make rotation legible. */
function Motes({ level, color }: { level: number; color: THREE.Color }) {
  const pts = useRef<THREE.Points>(null)
  const COUNT = 900

  const { positions, radii, speeds } = useMemo(() => {
    const positions = new Float32Array(COUNT * 3)
    const radii = new Float32Array(COUNT)
    const speeds = new Float32Array(COUNT)
    for (let i = 0; i < COUNT; i++) {
      const r = 1.8 + Math.random() * 2.6
      const a = Math.random() * Math.PI * 2
      const y = (Math.random() - 0.5) * 0.9
      radii[i] = r
      speeds[i] = (0.08 + Math.random() * 0.3) * (Math.random() < 0.5 ? -1 : 1)
      positions[i * 3] = Math.cos(a) * r
      positions[i * 3 + 1] = y
      positions[i * 3 + 2] = Math.sin(a) * r
    }
    return { positions, radii, speeds }
  }, [])

  useFrame((_, dt) => {
    if (!pts.current) return
    const attr = pts.current.geometry.getAttribute('position') as THREE.BufferAttribute
    const arr = attr.array as Float32Array
    const boost = 1 + level * 3
    for (let i = 0; i < COUNT; i++) {
      const x = arr[i * 3]
      const z = arr[i * 3 + 2]
      const a = Math.atan2(z, x) + speeds[i] * dt * boost
      arr[i * 3] = Math.cos(a) * radii[i]
      arr[i * 3 + 2] = Math.sin(a) * radii[i]
    }
    attr.needsUpdate = true
  })

  return (
    <points ref={pts}>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
      </bufferGeometry>
      <pointsMaterial
        size={0.028}
        color={color}
        transparent
        opacity={0.85}
        sizeAttenuation
        blending={THREE.AdditiveBlending}
        depthWrite={false}
      />
    </points>
  )
}

export default function Reactor({ level, state }: { level: number; state: AssistantState }) {
  const group = useRef<THREE.Group>(null)
  const color = STATE_COLOR[state] ?? STATE_COLOR.idle

  useFrame(({ clock, pointer }, dt) => {
    if (!group.current) return
    const t = clock.elapsedTime
    group.current.rotation.y += dt * 0.12
    // Slow drift plus a gentle lean toward the pointer: parallax on tilt is
    // what makes the assembly feel like it occupies space.
    group.current.rotation.x = THREE.MathUtils.lerp(
      group.current.rotation.x,
      Math.sin(t * 0.3) * 0.08 - pointer.y * 0.22,
      dt * 2,
    )
    group.current.rotation.z = THREE.MathUtils.lerp(
      group.current.rotation.z,
      pointer.x * 0.16,
      dt * 2,
    )
  })

  return (
    <group ref={group}>
      <Core level={level} color={color} />
      <Rings level={level} color={color} />
      <Motes level={level} color={color} />
      <pointLight color={color} intensity={9 + level * 22} distance={16} decay={2} />
    </group>
  )
}
