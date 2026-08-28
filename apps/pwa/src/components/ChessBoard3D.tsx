import { useMemo, useRef, useState } from 'react'
import { Canvas, useFrame, useThree, type ThreeEvent } from '@react-three/fiber'
import { ContactShadows, OrbitControls } from '@react-three/drei'
import * as THREE from 'three'

/* The board in three dimensions, in the same language as the assembly and lab
   viewers — so it reads as another room in Jarvis rather than a game somebody
   embedded.

   Pieces are lathed profiles rather than downloaded models. A lathe is a
   silhouette spun around its axis, which is exactly what a turned chess piece
   is, so the shapes are honest rather than approximated. Each is a handful of
   numbers rather than a megabyte of geometry that would have to be recoloured
   to match the theme anyway.

   Nothing here decides anything about the game. It is handed a position and a
   set of legal moves, and reports which square was touched. */

const FILES = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h']
const LIGHT = '#e8f6ff'
const DARK = '#14607d'

/* Profiles as [radius, height] from the base up.

   The first set were all the same blob at a glance: the difference between a
   bishop and a queen was two hundredths of a unit, which reads as nothing on
   a board seen from across a desk. These are drawn with real waists, collars
   and separated heads, so the silhouettes differ before the details do. */
const PROFILES: Record<string, [number, number][]> = {
  p: [
    [0.30, 0], [0.30, 0.06], [0.24, 0.09], [0.15, 0.13],
    [0.12, 0.30], [0.20, 0.35], [0.20, 0.38], [0.14, 0.41],
    [0.17, 0.46], [0.15, 0.55], [0, 0.60],
  ],
  r: [
    [0.32, 0], [0.32, 0.07], [0.26, 0.11], [0.19, 0.16],
    [0.19, 0.55], [0.26, 0.60], [0.30, 0.64], [0.30, 0.80],
    [0.24, 0.80], [0.24, 0.74], [0, 0.74],
  ],
  n: [
    [0.32, 0], [0.32, 0.07], [0.26, 0.11], [0.19, 0.17],
    [0.18, 0.48], [0.23, 0.55], [0.21, 0.62], [0.12, 0.70], [0, 0.74],
  ],
  b: [
    [0.32, 0], [0.32, 0.07], [0.26, 0.11], [0.18, 0.17],
    [0.14, 0.52], [0.24, 0.60], [0.22, 0.65], [0.13, 0.70],
    [0.17, 0.80], [0.14, 0.92], [0.07, 0.98], [0, 1.02],
  ],
  q: [
    [0.36, 0], [0.36, 0.08], [0.29, 0.13], [0.20, 0.19],
    [0.16, 0.62], [0.27, 0.72], [0.25, 0.78], [0.16, 0.84],
    [0.24, 0.96], [0.24, 1.04], [0.10, 1.10], [0, 1.16],
  ],
  k: [
    [0.36, 0], [0.36, 0.08], [0.29, 0.13], [0.20, 0.19],
    [0.17, 0.68], [0.28, 0.78], [0.26, 0.84], [0.17, 0.90],
    [0.25, 1.02], [0.25, 1.10], [0.12, 1.14], [0.08, 1.18], [0, 1.20],
  ],
}

const lathe = (profile: [number, number][]) =>
  profile.map(([r, h]) => new THREE.Vector2(Math.max(0.001, r), h))

function Piece({
  kind, white, target, lifted, onDown,
}: {
  kind: string
  white: boolean
  target: [number, number, number]
  lifted: boolean
  onDown: (e: ThreeEvent<PointerEvent>) => void
}) {
  const group = useRef<THREE.Group>(null)
  const points = useMemo(() => lathe(PROFILES[kind] ?? PROFILES.p), [kind])
  const started = useRef(false)

  /* Eased per frame rather than by transition: the position arrives from React
     and the easing has to survive a re-render landing mid-glide.

     The first frame snaps rather than eases, so a piece that has just mounted
     does not fly in from the origin. */
  useFrame((_, delta) => {
    const g = group.current
    if (!g) return
    const want = new THREE.Vector3(target[0], target[1] + (lifted ? 0.34 : 0), target[2])
    if (!started.current) { g.position.copy(want); started.current = true; return }
    g.position.lerp(want, Math.min(1, delta * 12))
  })

  const material = (
    <meshStandardMaterial
      color={white ? LIGHT : DARK}
      metalness={white ? 0.2 : 0.55}
      roughness={white ? 0.35 : 0.3}
      emissive={white ? '#1d6f8c' : '#062430'}
      emissiveIntensity={white ? 0.12 : 0.3}
    />
  )

  return (
    <group ref={group} position={target} onPointerDown={onDown}>
      <mesh castShadow receiveShadow>
        <latheGeometry args={[points, 56]} />
        {material}
      </mesh>

      {/* The knight is the one piece a lathe cannot describe — spun around its
          axis it is just another bishop. The head is what makes it readable. */}
      {kind === 'n' && (
        <group position={[0, 0.62, 0]} rotation={[0, 0, 0]}>
          <mesh position={[0.09, 0.09, 0]} rotation={[0, 0, -0.45]} castShadow>
            <boxGeometry args={[0.34, 0.19, 0.19]} />
            {material}
          </mesh>
          <mesh position={[-0.05, 0.16, 0]} rotation={[0, 0, 0.3]} castShadow>
            <boxGeometry args={[0.14, 0.2, 0.17]} />
            {material}
          </mesh>
        </group>
      )}

      {/* A cross on the king, so king and queen are not the same tower. */}
      {kind === 'k' && (
        <group position={[0, 1.26, 0]}>
          <mesh castShadow><boxGeometry args={[0.06, 0.22, 0.06]} />{material}</mesh>
          <mesh position={[0, 0.05, 0]} castShadow><boxGeometry args={[0.16, 0.06, 0.06]} />{material}</mesh>
        </group>
      )}

      {/* Points around the queen's crown. */}
      {kind === 'q' && (
        <group position={[0, 1.14, 0]}>
          {[0, 1, 2, 3, 4].map((i) => {
            const a = (i / 5) * Math.PI * 2
            return (
              <mesh key={i} position={[Math.cos(a) * 0.17, 0.04, Math.sin(a) * 0.17]} castShadow>
                <sphereGeometry args={[0.055, 12, 12]} />
                {material}
              </mesh>
            )
          })}
        </group>
      )}

      {/* Battlements on the rook. */}
      {kind === 'r' && (
        <group position={[0, 0.78, 0]}>
          {[0, 1, 2, 3].map((i) => {
            const a = (i / 4) * Math.PI * 2 + Math.PI / 4
            return (
              <mesh key={i} position={[Math.cos(a) * 0.21, 0.05, Math.sin(a) * 0.21]} castShadow>
                <boxGeometry args={[0.12, 0.14, 0.12]} />
                {material}
              </mesh>
            )
          })}
        </group>
      )}
    </group>
  )
}

/* Dragging. A pointer is a ray, and a board is a plane, so the square under
   the cursor is where one meets the other — which stays correct at any camera
   angle, unlike anything computed from screen coordinates. */
function DragLayer({
  files, ranks, dragging, onMove, onDrop,
}: {
  files: string[]
  ranks: number[]
  dragging: boolean
  onMove: (square: string | null) => void
  onDrop: (square: string | null) => void
}) {
  const { camera, raycaster, pointer } = useThree()
  const plane = useMemo(() => new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), [])
  const hit = useMemo(() => new THREE.Vector3(), [])
  const reported = useRef<string | null>(null)

  useFrame(() => {
    if (!dragging) return
    raycaster.setFromCamera(pointer, camera)
    let square: string | null = null
    if (raycaster.ray.intersectPlane(plane, hit)) {
      const col = Math.round(hit.x + 3.5)
      const row = Math.round(hit.z + 3.5)
      if (col >= 0 && col < 8 && row >= 0 && row < 8) square = `${files[col]}${ranks[row]}`
    }
    // Only on change. Reporting every frame sets React state sixty times a
    // second, which re-renders the whole board — the scene never settles, and
    // that constant re-render is what the flashing was.
    if (square !== reported.current) {
      reported.current = square
      onMove(square)
    }
  })

  return (
    <mesh
      visible={false}
      position={[0, 0, 0]}
      rotation={[-Math.PI / 2, 0, 0]}
      onPointerUp={() => onDrop(null)}
    >
      <planeGeometry args={[40, 40]} />
    </mesh>
  )
}

export default function ChessBoard3D({
  board, ids, files, ranks, selected, targets, lastFrom, lastTo,
  onSquare, onDrag, canLift,
}: {
  board: Record<string, string>
  ids: Record<string, number>
  files: string[]
  ranks: number[]
  selected: string | null
  targets: Set<string>
  lastFrom?: string
  lastTo?: string
  onSquare: (square: string) => void
  onDrag: (from: string, to: string) => void
  canLift: (square: string) => boolean
  legal?: { from: string; to: string }[]
}) {
  const [held, setHeld] = useState<string | null>(null)
  const [over, setOver] = useState<string | null>(null)

  const finish = () => {
    if (held && over && over !== held) onDrag(held, over)
    else if (held) onSquare(held)
    setHeld(null); setOver(null)
  }

  return (
    <Canvas
      shadows
      dpr={[1, 1.75]}
      camera={{ position: [0, 8.8, 7.4], fov: 40 }}
      onPointerUp={finish}
      onPointerMissed={() => { setHeld(null); setOver(null) }}
      className="rounded-sm"
    >
      <color attach="background" args={['#02090d']} />

      {/* Plain lights. An Environment preset fetches an HDR from a CDN, and
          when that request is slow or blocked the scene relights every time it
          settles or retries — which is what the flashing was. */}
      <ambientLight intensity={0.55} />
      <hemisphereLight args={['#7fd4ff', '#04141b', 0.5]} />
      <directionalLight
        position={[5, 12, 5]} intensity={2.1} castShadow
        shadow-mapSize={[1024, 1024]}
        shadow-camera-left={-7} shadow-camera-right={7}
        shadow-camera-top={7} shadow-camera-bottom={-7}
      />
      <pointLight position={[-6, 6, -5]} intensity={35} color="#0aa6cc" distance={22} />

      {/* A plinth, so the board is an object on a table rather than a diagram
          floating in nothing. */}
      <mesh position={[0, -0.1, 0]} receiveShadow>
        <boxGeometry args={[9, 0.2, 9]} />
        <meshStandardMaterial color="#04141b" metalness={0.4} roughness={0.5} />
      </mesh>

      {ranks.map((rank, row) =>
        files.map((file, col) => {
          const square = `${file}${rank}`
          const dark = (FILES.indexOf(file) + rank) % 2 === 0
          const isLast = square === lastFrom || square === lastTo
          const isHeld = selected === square
          return (
            <mesh
              key={square}
              position={[col - 3.5, 0, row - 3.5]}
              rotation={[-Math.PI / 2, 0, 0]}
              receiveShadow
              onPointerDown={(e) => {
                e.stopPropagation()
                if (canLift(square)) { setHeld(square); setOver(square) }
                onSquare(square)
              }}
            >
              <planeGeometry args={[1, 1]} />
              <meshStandardMaterial
                color={
                  isHeld ? '#8a6a12'
                  : over === square && held ? '#12586e'
                  : isLast ? '#0d4051'
                  : dark ? '#06171f' : '#0c2e3b'
                }
                roughness={0.9}
                metalness={0.1}
              />
            </mesh>
          )
        }),
      )}

      {/* Rings float above the surface: on a 3D board a tinted square is hidden
          behind whatever is standing in front of it. */}
      {[...targets].map((square) => {
        const col = files.indexOf(square[0])
        const row = ranks.indexOf(Number(square[1]))
        if (col < 0 || row < 0) return null
        return (
          <mesh key={`t-${square}`} position={[col - 3.5, 0.02, row - 3.5]} rotation={[-Math.PI / 2, 0, 0]}>
            <ringGeometry args={[board[square] ? 0.40 : 0.13, board[square] ? 0.47 : 0.2, 32]} />
            <meshBasicMaterial color="#37d5ff" transparent opacity={0.8} side={THREE.DoubleSide} />
          </mesh>
        )
      })}

      {Object.entries(board).map(([square, piece]) => {
        const col = files.indexOf(square[0])
        const row = ranks.indexOf(Number(square[1]))
        if (col < 0 || row < 0) return null
        return (
          <Piece
            /* Keyed by the piece's identity, not its square. Keyed by square,
               the key changes the instant it moves: the old element unmounts,
               a new one mounts at the destination, and there is nothing left
               to ease. */
            key={ids[square] ?? `${piece}-${square}`}
            kind={piece.toLowerCase()}
            white={piece === piece.toUpperCase()}
            target={[col - 3.5, 0.01, row - 3.5]}
            lifted={held === square || selected === square}
            onDown={(e) => {
              e.stopPropagation()
              if (canLift(square)) { setHeld(square); setOver(square) }
              onSquare(square)
            }}
          />
        )
      })}

      <DragLayer
        files={files} ranks={ranks} dragging={Boolean(held)}
        onMove={setOver} onDrop={finish}
      />

      <ContactShadows position={[0, 0.006, 0]} opacity={0.45} scale={12} blur={2.4} far={4} />

      <OrbitControls
        enablePan={false}
        enabled={!held}          /* orbiting mid-drag throws the piece across the board */
        minDistance={7}
        maxDistance={16}
        maxPolarAngle={Math.PI / 2.3}
        minPolarAngle={0.2}
        target={[0, 0, 0]}
      />
    </Canvas>
  )
}
