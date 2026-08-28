import { useEffect, useMemo, useRef, useState } from 'react'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { Environment, OrbitControls } from '@react-three/drei'
import * as THREE from 'three'

/* One board for every game that is not chess.

   Five games, one component, because they are all pieces on a grid and the
   hub should feel like one place rather than five. What actually differs is
   small and declared rather than branched on all over: how the surface looks,
   what a piece is shaped like, and whether the board lies down or stands up.

   Pieces carry identities that survive a move. Without that a checkers piece
   is a new object every turn, which React renders as one thing vanishing and
   another appearing — the same mistake that made the chess board teleport,
   and worth avoiding once rather than twice. */

export type Style = 'checker' | 'grid' | 'lines' | 'slots'

/* How thick a drawn line is, in board squares. Thin enough to be a line,
   thick enough to survive being a couple of pixels on a fifteen-by-fifteen
   board seen at an angle. */
const LINE = 0.045

interface Palette {
  first: string
  second: string
  firstRim: string
  secondRim: string
  /* Flat discs, upright crosses and rings need different geometry. */
  shape: 'disc' | 'stone' | 'mark'
}

const PALETTES: Record<string, Palette> = {
  checkers: { first: '#123744', second: '#e8536b', firstRim: '#3fd0f5', secondRim: '#ffa8b6', shape: 'disc' },
  reversi: { first: '#0d2731', second: '#dff6ff', firstRim: '#3fd0f5', secondRim: '#8fd8ec', shape: 'disc' },
  connect4: { first: '#e8536b', second: '#f2c744', firstRim: '#ffa8b6', secondRim: '#ffe9a0', shape: 'disc' },
  gomoku: { first: '#0b2029', second: '#e3f5fb', firstRim: '#3fd0f5', secondRim: '#9fd9ea', shape: 'stone' },
  tictactoe: { first: '#3fd0f5', second: '#f2c744', firstRim: '#8fe6ff', secondRim: '#ffe9a0', shape: 'mark' },
}

const FALLBACK: Palette = PALETTES.reversi

interface Placed {
  id: number
  index: number
  value: number
}

/* Give every piece an identity that survives a move.

   A checkers piece that jumps from 21 to 14 is the same piece, and the board
   should slide it. Diffing by cell alone cannot know that, so a piece that
   vanished is matched to one that appeared with the same colour — nearest
   first, which is right because pieces do not teleport past each other. */
function usePlacements(cells: number[]): Placed[] {
  const previous = useRef<Placed[]>([])
  const nextId = useRef(1)

  return useMemo(() => {
    const before = previous.current
    const taken = new Set<number>()
    const now: Placed[] = []

    cells.forEach((value, index) => {
      if (!value) return
      const same = before.find(
        (p) => p.index === index && !taken.has(p.id) && Math.sign(p.value) === Math.sign(value),
      )
      if (same) {
        taken.add(same.id)
        now.push({ id: same.id, index, value })
      }
    })

    cells.forEach((value, index) => {
      if (!value || now.some((p) => p.index === index)) return

      /* A disc that changed colour where it stands is a Reversi flip: the same
         physical piece, so it keeps its identity and turns over. */
      const flipped = before.find((p) => p.index === index && !taken.has(p.id))
      if (flipped) {
        taken.add(flipped.id)
        now.push({ id: flipped.id, index, value })
        return
      }

      const moved = before
        .filter((p) => !taken.has(p.id) && Math.sign(p.value) === Math.sign(value)
          && !cells[p.index])
        .sort((a, b) => Math.abs(a.index - index) - Math.abs(b.index - index))[0]

      if (moved) {
        taken.add(moved.id)
        now.push({ id: moved.id, index, value })
      } else {
        now.push({ id: nextId.current++, index, value })
      }
    })

    previous.current = now
    return now
  }, [cells.join(',')])
}

function Piece({
  target, value, palette, standing, fresh,
}: {
  target: [number, number, number]
  value: number
  palette: Palette
  standing: boolean
  fresh: boolean
}) {
  const group = useRef<THREE.Group>(null)
  const placed = useRef(false)

  useFrame((_, delta) => {
    const node = group.current
    if (!node) return
    const goal = new THREE.Vector3(...target)

    if (!placed.current) {
      /* A new piece drops in from above — straight down in a standing game,
         because that is literally what happens in Connect Four. */
      node.position.set(goal.x, standing ? goal.y : goal.y + 1.4, standing ? goal.z + 1.2 : goal.z)
      if (standing) node.position.y = goal.y + 2.2
      node.scale.setScalar(fresh ? 0.4 : 1)
      placed.current = true
    }

    node.position.lerp(goal, Math.min(1, delta * 11))
    if (node.position.distanceToSquared(goal) < 1e-6) node.position.copy(goal)

    const scale = node.scale.x + (1 - node.scale.x) * Math.min(1, delta * 12)
    node.scale.setScalar(scale > 0.999 ? 1 : scale)

    /* Reversi turns a disc over rather than swapping it. The rotation is
       driven from the value so a flip animates in whichever direction the
       piece was already facing. */
    const facing = value > 0 ? 0 : Math.PI
    node.rotation.z += (facing - node.rotation.z) * Math.min(1, delta * 10)
  })

  const top = value > 0 ? palette.first : palette.second
  const rim = value > 0 ? palette.firstRim : palette.secondRim
  const king = Math.abs(value) === 2

  return (
    <group ref={group}>
      {palette.shape === 'mark' ? (
        value > 0 ? (
          /* A cross, built from two bars rather than drawn — it has to read
             from an angle, and a flat texture does not. */
          <group rotation={[standing ? 0 : -Math.PI / 2, 0, Math.PI / 4]}>
            <mesh castShadow>
              <boxGeometry args={[0.62, 0.15, 0.15]} />
              <meshStandardMaterial color={top} emissive={rim} emissiveIntensity={0.35} roughness={0.4} />
            </mesh>
            <mesh castShadow rotation={[0, 0, Math.PI / 2]}>
              <boxGeometry args={[0.62, 0.15, 0.15]} />
              <meshStandardMaterial color={top} emissive={rim} emissiveIntensity={0.35} roughness={0.4} />
            </mesh>
          </group>
        ) : (
          <mesh castShadow rotation={[standing ? 0 : -Math.PI / 2, 0, 0]}>
            <torusGeometry args={[0.26, 0.075, 12, 28]} />
            <meshStandardMaterial color={top} emissive={rim} emissiveIntensity={0.35} roughness={0.4} />
          </mesh>
        )
      ) : (
        <>
          <mesh castShadow rotation={standing ? [Math.PI / 2, 0, 0] : [0, 0, 0]}>
            {palette.shape === 'stone' ? (
              <sphereGeometry args={[0.3, 20, 14]} />
            ) : (
              <cylinderGeometry args={[0.34, 0.34, 0.14, 28]} />
            )}
            <meshStandardMaterial
              color={top}
              roughness={palette.shape === 'stone' ? 0.25 : 0.45}
              metalness={0.15}
              emissive={rim}
              emissiveIntensity={0.12}
            />
          </mesh>
          {/* A rim, so a dark piece still has an edge against a dark board. */}
          {palette.shape !== 'stone' && (
            <mesh rotation={standing ? [Math.PI / 2, 0, 0] : [0, 0, 0]} position={[0, 0.075, 0]}>
              <torusGeometry args={[0.335, 0.012, 8, 30]} />
              <meshBasicMaterial color={rim} />
            </mesh>
          )}
          {king && (
            /* A crown, which in draughts is literally a second piece stacked
               on the first. */
            <mesh castShadow position={[0, 0.14, 0]} rotation={standing ? [Math.PI / 2, 0, 0] : [0, 0, 0]}>
              <cylinderGeometry args={[0.24, 0.24, 0.12, 24]} />
              <meshStandardMaterial color={top} emissive={rim} emissiveIntensity={0.5} roughness={0.35} />
            </mesh>
          )}
        </>
      )}
    </group>
  )
}

/* Turning a pointer into a cell. One raycast against the board plane rather
   than a mesh per square: eighty-one invisible click targets is a lot of
   objects to keep in the scene for something one plane can answer. */
function Pointer({
  rows, cols, standing, onCell, onHover,
}: {
  rows: number
  cols: number
  standing: boolean
  onCell: (index: number) => void
  onHover: (index: number | null) => void
}) {
  const { camera, raycaster, pointer } = useThree()
  const last = useRef<number | null>(null)

  const plane = useMemo(
    () => new THREE.Plane(new THREE.Vector3(...(standing ? [0, 0, 1] : [0, 1, 0])), 0),
    [standing],
  )

  useFrame(() => {
    raycaster.setFromCamera(pointer, camera)
    const hit = new THREE.Vector3()
    if (!raycaster.ray.intersectPlane(plane, hit)) return

    const col = Math.round(hit.x + (cols - 1) / 2)
    const row = standing
      ? Math.round((rows - 1) / 2 - hit.y)
      : Math.round(hit.z + (rows - 1) / 2)

    const inside = col >= 0 && col < cols && row >= 0 && row < rows
    const index = inside ? row * cols + col : null
    /* Only report a change. Setting state every frame re-renders React sixty
       times a second, which is what made the chess board flash. */
    if (index !== last.current) {
      last.current = index
      onHover(index)
    }
  })

  useEffect(() => {
    const click = () => { if (last.current !== null) onCell(last.current) }
    window.addEventListener('pointerup', click)
    return () => window.removeEventListener('pointerup', click)
  }, [onCell])

  return null
}

function Board({
  rows, cols, cells, style, game, legalSquares, hint, last, selected, onCell, hover, setHover,
}: {
  rows: number
  cols: number
  cells: number[]
  style: Style
  game: string
  legalSquares: Set<number>
  hint: number[]
  last: number[]
  selected: number | null
  onCell: (index: number) => void
  hover: number | null
  setHover: (index: number | null) => void
}) {
  const palette = PALETTES[game] ?? FALLBACK
  const standing = style === 'slots'
  const placed = usePlacements(cells)
  const settled = useRef(new Set<number>())

  /* Where a cell sits in the world. Standing boards run up the y axis and
     flat ones run back along z, and everything else is shared. */
  const at = (index: number): [number, number, number] => {
    const row = Math.floor(index / cols)
    const col = index % cols
    const x = col - (cols - 1) / 2
    return standing
      ? [x, (rows - 1) / 2 - row, 0.16]
      : [x, 0.12, row - (rows - 1) / 2]
  }

  const surface = (index: number) => {
    const row = Math.floor(index / cols)
    const col = index % cols
    const x = col - (cols - 1) / 2
    return standing
      ? ([x, (rows - 1) / 2 - row, 0] as [number, number, number])
      : ([x, 0.01, row - (rows - 1) / 2] as [number, number, number])
  }

  return (
    <>
      <ambientLight intensity={0.5} />
      <directionalLight
        position={[5, 11, 6]}
        intensity={1.5}
        castShadow
        shadow-mapSize={[2048, 2048]}
        /* Without a bias the board self-shadows into a moiré that reads as
           flicker. Learned on the chess board; not relearned here. */
        shadow-bias={-0.0006}
        shadow-normalBias={0.035}
      />
      <Environment preset="night" />

      {/* The slab the game sits on.

          Its top face has to end up below the play surface. The box is 0.3
          deep, so a centre at -0.06 puts the top at +0.09 — above the squares
          at 0.01 and the grid lines at 0.012, which it then hides completely.
          That is what a board with no visible squares looks like. */}
      <mesh
        receiveShadow
        position={standing ? [0, 0, -0.16] : [0, -0.16, 0]}
        rotation={standing ? [0, 0, 0] : [-Math.PI / 2, 0, 0]}
      >
        <boxGeometry args={[cols + 0.6, rows + 0.6, 0.3]} />
        <meshStandardMaterial color="#04141b" roughness={0.85} metalness={0.2} />
      </mesh>

      {style === 'checker' &&
        Array.from({ length: rows * cols }, (_, index) => {
          const row = Math.floor(index / cols)
          const col = index % cols
          return (
            <mesh key={index} position={surface(index)} rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
              <planeGeometry args={[1, 1]} />
              <meshStandardMaterial
                color={(row + col) % 2 === 1 ? '#071c25' : '#0d2f3d'}
                roughness={0.9}
              />
            </mesh>
          )
        })}

      {(style === 'grid' || style === 'lines') && (
        <>
          <mesh position={[0, 0.005, 0]} rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
            <planeGeometry args={[cols, rows]} />
            <meshStandardMaterial color="#08222c" roughness={0.9} />
          </mesh>

          {/* Two different boards, and the difference is not cosmetic.

              Gomoku stones sit on the intersections, so its lines run through
              the cell centres. A cross or a nought sits inside a cell, so its
              lines run between them — the familiar hash. Drawing one the other
              way round leaves the pieces sitting on the lines instead of in
              the boxes, which is what made this board look like nothing. */}
          {Array.from({ length: style === 'grid' ? rows : rows - 1 }, (_, r) => (
            <mesh
              key={`r${r}`}
              position={[0, 0.02, style === 'grid' ? r - (rows - 1) / 2 : r + 1 - rows / 2]}
              rotation={[-Math.PI / 2, 0, 0]}
            >
              <planeGeometry args={[style === 'grid' ? cols - 1 : cols - 0.2, LINE]} />
              <meshBasicMaterial color="#2f9fbe" />
            </mesh>
          ))}
          {Array.from({ length: style === 'grid' ? cols : cols - 1 }, (_, c) => (
            <mesh
              key={`c${c}`}
              position={[style === 'grid' ? c - (cols - 1) / 2 : c + 1 - cols / 2, 0.02, 0]}
              rotation={[-Math.PI / 2, 0, 0]}
            >
              <planeGeometry args={[LINE, style === 'grid' ? rows - 1 : rows - 0.2]} />
              <meshBasicMaterial color="#2f9fbe" />
            </mesh>
          ))}
        </>
      )}

      {style === 'slots' && (
        <>
          <mesh position={[0, 0, -0.02]} receiveShadow>
            <boxGeometry args={[cols, rows, 0.24]} />
            <meshStandardMaterial color="#072531" roughness={0.7} metalness={0.3} />
          </mesh>
          {Array.from({ length: rows * cols }, (_, index) => (
            <mesh key={index} position={surface(index)} rotation={[Math.PI / 2, 0, 0]}>
              <cylinderGeometry args={[0.38, 0.38, 0.26, 26, 1, true]} />
              <meshStandardMaterial color="#021016" side={THREE.BackSide} roughness={0.9} />
            </mesh>
          ))}
        </>
      )}

      {/* Where you may play. Rings rather than tinted squares: on a solid
          board a tint disappears behind whatever is standing in front. */}
      {[...legalSquares].map((index) => (
        <mesh
          key={`t${index}`}
          position={offset(surface(index), standing, 0.02)}
          rotation={standing ? [0, 0, 0] : [-Math.PI / 2, 0, 0]}
        >
          <ringGeometry args={[cells[index] ? 0.4 : 0.1, cells[index] ? 0.46 : 0.17, 28]} />
          <meshBasicMaterial color="#00d9ff" transparent opacity={0.5} side={THREE.DoubleSide} />
        </mesh>
      ))}

      {hint.map((index) => (
        <mesh
          key={`h${index}`}
          position={offset(surface(index), standing, 0.03)}
          rotation={standing ? [0, 0, 0] : [-Math.PI / 2, 0, 0]}
        >
          <ringGeometry args={[0.43, 0.49, 36]} />
          {/* The green a best move already uses elsewhere, so the two agree
              without anything having to explain the connection. */}
          <meshBasicMaterial color="#6be0ad" transparent opacity={0.85} side={THREE.DoubleSide} />
        </mesh>
      ))}

      {last.map((index) => (
        <mesh
          key={`l${index}`}
          position={offset(surface(index), standing, 0.014)}
          rotation={standing ? [0, 0, 0] : [-Math.PI / 2, 0, 0]}
        >
          <planeGeometry args={[0.94, 0.94]} />
          <meshBasicMaterial color="#00d9ff" transparent opacity={0.12} />
        </mesh>
      ))}

      {selected !== null && (
        <mesh
          position={offset(surface(selected), standing, 0.035)}
          rotation={standing ? [0, 0, 0] : [-Math.PI / 2, 0, 0]}
        >
          <ringGeometry args={[0.44, 0.5, 36]} />
          <meshBasicMaterial color="#ffd24d" side={THREE.DoubleSide} />
        </mesh>
      )}

      {hover !== null && (
        <mesh
          position={offset(surface(hover), standing, 0.008)}
          rotation={standing ? [0, 0, 0] : [-Math.PI / 2, 0, 0]}
        >
          <planeGeometry args={[0.98, 0.98]} />
          <meshBasicMaterial color="#00d9ff" transparent opacity={0.08} />
        </mesh>
      )}

      {placed.map((piece) => {
        const fresh = !settled.current.has(piece.id)
        settled.current.add(piece.id)
        return (
          <Piece
            key={piece.id}
            target={at(piece.index)}
            value={piece.value}
            palette={palette}
            standing={standing}
            fresh={fresh}
          />
        )
      })}

      <Pointer rows={rows} cols={cols} standing={standing} onCell={onCell} onHover={setHover} />
    </>
  )
}

function offset(
  position: [number, number, number],
  standing: boolean,
  by: number,
): [number, number, number] {
  return standing
    ? [position[0], position[1], position[2] + by]
    : [position[0], position[1] + by, position[2]]
}

export default function ArenaBoard3D({
  rows, cols, cells, style, game, legalSquares, hint = [], last = [], selected = null, onCell,
}: {
  rows: number
  cols: number
  cells: number[]
  style: Style
  game: string
  legalSquares: Set<number>
  hint?: number[]
  last?: number[]
  selected?: number | null
  onCell: (index: number) => void
}) {
  const [hover, setHover] = useState<number | null>(null)
  const standing = style === 'slots'
  const span = Math.max(rows, cols)

  return (
    <Canvas
      shadows
      dpr={[1, 1.8]}
      camera={{
        position: standing ? [0, 0.5, span * 1.5] : [0, span * 1.05, span * 0.95],
        fov: 40,
      }}
      style={{ width: '100%', height: '100%' }}
    >
      <color attach="background" args={['#02090d']} />
      <fog attach="fog" args={['#02090d', span * 1.6, span * 3.4]} />
      <Board
        rows={rows}
        cols={cols}
        cells={cells}
        style={style}
        game={game}
        legalSquares={legalSquares}
        hint={hint}
        last={last}
        selected={selected}
        onCell={onCell}
        hover={hover}
        setHover={setHover}
      />
      <OrbitControls
        enablePan={false}
        minDistance={span * 0.8}
        maxDistance={span * 2.2}
        maxPolarAngle={standing ? Math.PI / 2 : Math.PI / 2.3}
        target={[0, 0, 0]}
      />
    </Canvas>
  )
}
