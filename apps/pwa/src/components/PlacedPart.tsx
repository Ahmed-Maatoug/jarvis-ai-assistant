import { useRef, useState } from 'react'
import PartIcon, { colorOf, scaledSize } from './PartIcon'

/* A part sitting on the build canvas.

   The part *is* the shape — no card, no frame. A bolt on the canvas looks like
   a bolt, at a size that reflects how big it really is, so you recognise what
   you're grabbing the way you would on a bench. Chrome (quantity, delete) is
   held back until you hover or touch it, so the canvas reads as objects rather
   than as a form. */

export interface Placed {
  uid: string
  name: string
  qty: number
  unit: string
  x: number
  y: number
}

export interface Shortfall {
  name: string
  need: number
  have: number
  short: number
  unit?: string
}

export default function PlacedPart({
  part,
  short,
  onMove,
  onQty,
  onRemove,
  onDragState,
}: {
  part: Placed
  short?: Shortfall
  onMove: (uid: string, dx: number, dy: number) => void
  onQty: (uid: string, delta: number) => void
  onRemove: (uid: string) => void
  onDragState?: (dragging: boolean) => void
}) {
  const last = useRef<{ x: number; y: number } | null>(null)
  const moved = useRef(false)
  const [active, setActive] = useState(false)

  const tint = short ? 'var(--color-danger)' : colorOf(part.name)
  // Canvas parts are drawn much larger than list rows — this is the workbench.
  const px = scaledSize(part.name, 64)

  return (
    <div
      onPointerDown={(e) => {
        ;(e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId)
        last.current = { x: e.clientX, y: e.clientY }
        moved.current = false
        onDragState?.(true)
      }}
      onPointerMove={(e) => {
        if (!last.current) return
        const dx = e.clientX - last.current.x
        const dy = e.clientY - last.current.y
        if (Math.abs(dx) + Math.abs(dy) > 2) moved.current = true
        onMove(part.uid, dx, dy)
        last.current = { x: e.clientX, y: e.clientY }
      }}
      onPointerUp={() => {
        last.current = null
        onDragState?.(false)
        // A tap that didn't drag toggles the controls.
        if (!moved.current) setActive((v) => !v)
      }}
      onPointerCancel={() => {
        last.current = null
        onDragState?.(false)
      }}
      onMouseEnter={() => setActive(true)}
      onMouseLeave={() => last.current === null && setActive(false)}
      style={{ left: part.x, top: part.y, touchAction: 'none' }}
      className="absolute flex cursor-grab select-none flex-col items-center gap-1 active:cursor-grabbing"
    >
      {/* the part itself */}
      <div
        className="relative grid place-items-center transition-transform"
        style={{
          width: px + 16,
          height: px + 16,
          transform: active ? 'scale(1.06)' : 'scale(1)',
        }}
      >
        {/* A soft pool of light instead of a border — keeps the silhouette intact. */}
        <div
          className="absolute inset-0 rounded-full transition-opacity"
          style={{
            background: `radial-gradient(circle, ${tint}22 0%, transparent 70%)`,
            opacity: active || short ? 1 : 0.55,
          }}
        />
        <PartIcon name={part.name} size={64} />
        {part.qty > 1 && (
          <span
            className="absolute -right-1 -top-1 min-w-[1.15rem] rounded-full px-1 text-center font-mono text-[10px] leading-[1.15rem] tabular-nums"
            style={{ background: tint, color: '#00121a' }}
          >
            {part.qty}
          </span>
        )}
      </div>

      {/* label */}
      <div
        className="max-w-[9rem] truncate text-center text-[11px] leading-tight"
        style={{ color: short ? 'var(--color-danger)' : 'rgb(220 240 248 / 0.85)' }}
        title={part.name}
      >
        {part.name}
      </div>

      {short && (
        <div className="font-mono text-[9px] text-[color:var(--color-danger)]">
          short {short.short}
          {short.unit ?? ''}
        </div>
      )}

      {/* controls, only while engaged */}
      {active && (
        <div className="animate-sweep flex items-center gap-1 rounded bg-void/85 px-1 py-0.5 backdrop-blur">
          <button
            onPointerDown={(e) => e.stopPropagation()}
            onClick={() => onQty(part.uid, -1)}
            className="h-5 w-5 border border-cyan/30 text-[11px] leading-none text-cyan/70 hover:border-cyan hover:text-cyan"
          >
            −
          </button>
          <span className="min-w-[2.8rem] text-center font-mono text-[10px] tabular-nums text-cyan/80">
            {part.qty}
            {part.unit}
          </span>
          <button
            onPointerDown={(e) => e.stopPropagation()}
            onClick={() => onQty(part.uid, 1)}
            className="h-5 w-5 border border-cyan/30 text-[11px] leading-none text-cyan/70 hover:border-cyan hover:text-cyan"
          >
            +
          </button>
          <button
            onPointerDown={(e) => e.stopPropagation()}
            onClick={() => onRemove(part.uid)}
            aria-label={`Remove ${part.name}`}
            className="h-5 w-5 border border-cyan/20 text-[11px] leading-none text-cyan/50 hover:border-[color:var(--color-danger)] hover:text-[color:var(--color-danger)]"
          >
            ✕
          </button>
        </div>
      )}
    </div>
  )
}
