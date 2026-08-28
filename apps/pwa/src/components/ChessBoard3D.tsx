import { useMemo, useRef, useState } from 'react'
import { Canvas, useFrame, type ThreeEvent } from '@react-three/fiber'
import { ContactShadows, Environment, OrbitControls } from '@react-three/drei'
import { Bloom, EffectComposer, Vignette } from '@react-three/postprocessing'
import * as THREE from 'three'

/* The board in three dimensions, in the same language as the assembly and lab
   viewers — so it reads as another room in Jarvis rather than a game someone
   embedded.

   Pieces are lathed profiles rather than models. A lathe is a silhouette spun
   around its axis, which is exactly what a turned chess piece is, so the shapes
   are honest rather than approximated — and it costs a few numbers each instead
   of a megabyte of downloaded geometry that would have to match the theme
   anyway.

   Nothing here decides anything about the game. It is handed a position and a
   set of legal moves and reports which square was clicked. */

const FILES = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h']
const LIGHT = '#dff4ff'
const DARK = '#1b6f8f'

/* Half-silhouettes, in board units. Read them as a profile drawn from the base
   upward: [radius, height]. The lathe spins these into the piece. */
const PROFILES: Record<string, [number, number][]> = {
  p: [[0.26, 0], [0.26, 0.05], [0.17, 0.1], [0.13, 0.28], [0.19, 0.36], [0.16, 0.42], [0, 0.46]],
  r: [[0.29, 0], [0.29, 0.06], [0.2, 0.12], [0.19, 0.46], [0.27, 0.5], [0.27, 0.62], [0, 0.62]],
  n: [[0.29, 0], [0.29, 0.06], [0.2, 0.13], [0.19, 0.4], [0.24, 0.52], [0.14, 0.68], [0, 0.7]],
  b: [[0.29, 0], [0.29, 0.06], [0.2, 0.13], [0.15, 0.45], [0.22, 0.58], [0.13, 0.72], [0.07, 0.78], [0, 0.82]],
  q: [[0.33, 0], [0.33, 0.07], [0.22, 0.15], [0.17, 0.55], [0.28, 0.68], [0.24, 0.8], [0.1, 0.88], [0, 0.92]],
  k: [[0.33, 0], [0.33, 0.07], [0.22, 0.15], [0.18, 0.6], [0.29, 0.72], [0.22, 0.86], [0.09, 0.94], [0, 1.0]],
}

function profileToLathe(profile: [number, number][]) {
  return profile.map(([r, h]) => new THREE.Vector2(Math.max(0.0001, r), h))
}

function Piece({
  kind, white, position, lifted, onSelect,
}: {
  kind: string
  white: boolean
  position: [number, number, number]
  lifted: boolean
  onSelect: (e: ThreeEvent<MouseEvent>) => void
}) {
  const group = useRef<THREE.Group>(null)
  const points = useMemo(() => profileToLathe(PROFILES[kind] ?? PROFILES.p), [kind])

  /* Pieces glide to their square rather than appearing on it, and a selected
     one floats. Both are done here per-frame rather than with a transition,
     because the position comes from React and the easing has to survive a
     re-render mid-move. */
  useFrame((_, delta) => {
    const g = group.current
    if (!g) return
    const target = new THREE.Vector3(position[0], position[1] + (lifted ? 0.32 : 0), position[2])
    g.position.lerp(target, Math.min(1, delta * 11))
    const spin = lifted ? Math.sin(performance.now() / 400) * 0.12 : 0
    g.rotation.y += (spin - g.rotation.y) * Math.min(1, delta * 8)
  })

  return (
    <group ref={group} position={position} onPointerDown={onSelect}>
      <mesh castShadow receiveShadow>
        <latheGeometry args={[points, 48]} />
        <meshStandardMaterial
          color={white ? LIGHT : DARK}
          metalness={white ? 0.35 : 0.6}
          roughness={white ? 0.28 : 0.22}
          emissive={white ? '#3ba8cc' : '#0a3a4a'}
          emissiveIntensity={white ? 0.22 : 0.4}
        />
      </mesh>
      {/* Knights are the one piece a lathe cannot tell apart, so it gets a head
          that breaks the symmetry. Without it a knight and a bishop are the
          same silhouette from every angle. */}
      {kind === 'n' && (
        <mesh position={[0.06, 0.62, 0]} rotation={[0, 0, -0.5]} castShadow>
          <boxGeometry args={[0.3, 0.16, 0.16]} />
          <meshStandardMaterial
            color={white ? LIGHT : DARK}
            metalness={white ? 0.35 : 0.6}
            roughness={0.25}
            emissive={white ? '#3ba8cc' : '#0a3a4a'}
            emissiveIntensity={white ? 0.22 : 0.4}
          />
        </mesh>
      )}
    </group>
  )
}

function Squares({
  files, ranks, selected, targets, lastFrom, lastTo, onSquare,
}: {
  files: string[]
  ranks: number[]
  selected: string | null
  targets: Set<string>
  lastFrom?: string
  lastTo?: string
  onSquare: (square: string) => void
}) {
  return (
    <group>
      {ranks.map((rank, row) =>
        files.map((file, col) => {
          const square = `${file}${rank}`
          const dark = (FILES.indexOf(file) + rank) % 2 === 0
          const x = col - 3.5
          const z = row - 3.5
          const isTarget = targets.has(square)
          const isLast = square === lastFrom || square === lastTo
          const colour = selected === square
            ? '#c9a227'
            : isTarget ? '#12586e'
            : isLast ? '#0e4658'
            : dark ? '#061820' : '#0b2d3a'
          return (
            <mesh
              key={square}
              position={[x, 0, z]}
              rotation={[-Math.PI / 2, 0, 0]}
              receiveShadow
              onPointerDown={(e) => { e.stopPropagation(); onSquare(square) }}
            >
              <planeGeometry args={[1, 1]} />
              <meshStandardMaterial
                color={colour}
                roughness={0.85}
                metalness={0.15}
                emissive={isTarget ? '#0aa6cc' : selected === square ? '#8a6f10' : '#000000'}
                emissiveIntensity={isTarget ? 0.35 : selected === square ? 0.5 : 0}
              />
            </mesh>
          )
        }),
      )}
      {/* A marker floating over an empty destination. On a 3D board a tinted
          square is hidden by whatever is standing in front of it. */}
      {[...targets].map((square) => {
        const col = files.indexOf(square[0])
        const row = ranks.indexOf(Number(square[1]))
        if (col < 0 || row < 0) return null
        return (
          <mesh key={`dot-${square}`} position={[col - 3.5, 0.06, row - 3.5]} rotation={[-Math.PI / 2, 0, 0]}>
            <ringGeometry args={[0.16, 0.24, 32]} />
            <meshBasicMaterial color="#37d5ff" transparent opacity={0.75} side={THREE.DoubleSide} />
          </mesh>
        )
      })}
    </group>
  )
}

export default function ChessBoard3D({
  board, files, ranks, selected, targets, lastFrom, lastTo, onSquare,
}: {
  board: Record<string, string>
  files: string[]
  ranks: number[]
  selected: string | null
  targets: Set<string>
  lastFrom?: string
  lastTo?: string
  onSquare: (square: string) => void
}) {
  const [ready, setReady] = useState(false)

  return (
    <Canvas
      shadows
      dpr={[1, 1.8]}
      camera={{ position: [0, 8.4, 7.6], fov: 38 }}
      onCreated={() => setReady(true)}
      className="rounded-sm"
    >
      <color attach="background" args={['#02090d']} />
      <fog attach="fog" args={['#02090d', 14, 26]} />

      <ambientLight intensity={0.35} />
      <directionalLight
        position={[5, 11, 4]}
        intensity={1.5}
        castShadow
        shadow-mapSize={[1024, 1024]}
      />
      <pointLight position={[-6, 5, -4]} intensity={40} color="#0aa6cc" distance={20} />

      {/* The plinth. A board floating in nothing reads as a diagram; something
          under it makes it an object on a table. */}
      <mesh position={[0, -0.09, 0]} receiveShadow>
        <boxGeometry args={[8.7, 0.18, 8.7]} />
        <meshStandardMaterial color="#04141b" metalness={0.5} roughness={0.4} />
      </mesh>

      <Squares
        files={files} ranks={ranks} selected={selected} targets={targets}
        lastFrom={lastFrom} lastTo={lastTo} onSquare={onSquare}
      />

      {Object.entries(board).map(([square, piece]) => {
        const col = files.indexOf(square[0])
        const row = ranks.indexOf(Number(square[1]))
        if (col < 0 || row < 0) return null
        return (
          <Piece
            key={square}
            kind={piece.toLowerCase()}
            white={piece === piece.toUpperCase()}
            position={[col - 3.5, 0.01, row - 3.5]}
            lifted={selected === square}
            onSelect={(e) => { e.stopPropagation(); onSquare(square) }}
          />
        )
      })}

      <ContactShadows position={[0, 0.005, 0]} opacity={0.5} scale={11} blur={2.2} far={4} />
      <Environment preset="night" />

      <OrbitControls
        enablePan={false}
        minDistance={7}
        maxDistance={16}
        // Not below the table: an under-board view of a chess game tells you
        // nothing and is very easy to get stuck in.
        maxPolarAngle={Math.PI / 2.25}
        minPolarAngle={0.25}
        target={[0, 0, 0]}
      />

      {ready && (
        <EffectComposer>
          <Bloom intensity={0.55} luminanceThreshold={0.35} luminanceSmoothing={0.9} mipmapBlur />
          <Vignette eskil={false} offset={0.2} darkness={0.75} />
        </EffectComposer>
      )}
    </Canvas>
  )
}
