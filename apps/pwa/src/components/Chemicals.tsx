import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import HudPrompt, { HudConfirm } from './HudPrompt'
import { CATEGORIES, REAGENTS, hazardColour, liquidColour } from '../reagents'
import { useStore } from '../store'

/* The chemistry bench.

   The workshop, for liquids. Left is what you own and what you could own;
   the middle is the mix you are working out; the right is what it needs and
   what it must not become.

   Placement on the canvas is deliberately free-form, exactly as in the
   workshop: this is a thinking surface for deciding what a mix takes, and
   snapping or ordering would add friction to the one thing it is for. Order
   arrives later, when the lab turns the canvas into a procedure — solvent
   first, most reactive last.

   The incompatibility check runs here as well as in the lab, because this is
   where things first get put side by side, and that is the moment to say so. */

interface Chemical {
  id: number
  name: string
  formula?: string | null
  quantity: number
  unit: string
  concentration?: string | null
  hazard: string
  location?: string | null
  storage_advice?: string
}

interface Placed {
  name: string
  amount: number
  unit: string
  hazard: string
  x: number
  y: number
}

interface Mix {
  id: string
  name: string
  vessel: string
  liquids: Placed[]
  warnings: string[]
}

const DRAG_TYPE = 'text/jarvis-chemical'

export function isChemicalTool(tool?: string): boolean {
  return !!tool && [
    'add_chemical', 'use_chemical', 'remove_chemical', 'make_formulation',
    'new_mix', 'add_to_mix', 'remove_from_mix', 'clear_mix', 'open_mix',
  ].some((n) => tool.includes(n))
}

export default function Chemicals() {
  const [shelf, setShelf] = useState<Chemical[]>([])
  const [mix, setMix] = useState<Mix | null>(null)
  const [mixes, setMixes] = useState<{ id: string; name: string; count: number }[]>([])
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState<string>(CATEGORIES[0])
  const [selected, setSelected] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  // Every prompt and confirmation is rendered by the console itself; nothing
  // hands off to the browser's own dialogs.
  const [dialog, setDialog] = useState<
    | { kind: 'new' }
    | { kind: 'rename' }
    | { kind: 'delete-mix' }
    | { kind: 'remove-shelf'; name: string }
    | { kind: 'use-stock'; name: string; unit: string }
    | null
  >(null)
  const canvas = useRef<HTMLDivElement>(null)
  const activity = useStore((s) => s.activity)

  // ------------------------------------------------------------- loading

  const refreshShelf = useCallback(
    () => fetch('/api/lab/chemicals').then((r) => r.json()).then(setShelf).catch(() => undefined),
    [],
  )
  const refreshMix = useCallback(
    () => fetch('/api/lab/mixes/current').then((r) => r.json()).then(setMix).catch(() => undefined),
    [],
  )
  const refreshMixes = useCallback(
    () => fetch('/api/lab/mixes').then((r) => r.json()).then(setMixes).catch(() => undefined),
    [],
  )

  useEffect(() => {
    void refreshShelf(); void refreshMix(); void refreshMixes()
  }, [refreshShelf, refreshMix, refreshMixes])

  // Follow Jarvis: he can stock the shelf or fill the canvas by voice.
  useEffect(() => {
    const ev = [...activity].reverse().find((a) => isChemicalTool(a.tool))
    if (ev && ev.kind === 'tool_result') {
      void refreshShelf(); void refreshMix(); void refreshMixes()
    }
  }, [activity, refreshShelf, refreshMix, refreshMixes])

  // ------------------------------------------------------------- mutations

  const save = useCallback(async (liquids: Placed[], name?: string, vessel?: string) => {
    if (!mix) return
    setMix({ ...mix, liquids, ...(name ? { name } : {}), ...(vessel ? { vessel } : {}) })
    const res = await fetch(`/api/lab/mixes/${mix.id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ liquids, name, vessel }),
    }).catch(() => null)
    if (res?.ok) setMix(await res.json())
  }, [mix])

  const stock = async (name: string, quantity: number) => {
    const preset = REAGENTS.find((r) => r.name === name)
    await fetch('/api/lab/chemicals', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name, quantity,
        unit: preset?.unit ?? 'ml',
        formula: preset?.formula ?? '',
        concentration: preset?.concentration ?? '',
        hazard: preset?.hazard ?? '',
      }),
    }).catch(() => null)
    setNote(`Stocked ${quantity} ${preset?.unit ?? 'ml'} of ${name}`)
    void refreshShelf()
  }

  const place = (name: string, x: number, y: number) => {
    if (!mix) return
    const owned = shelf.find((c) => c.name.toLowerCase() === name.toLowerCase())
    const preset = REAGENTS.find((r) => r.name.toLowerCase() === name.toLowerCase())
    const existing = mix.liquids.find((l) => l.name.toLowerCase() === name.toLowerCase())
    if (existing) {
      void save(mix.liquids.map((l) => (l === existing ? { ...l, x, y } : l)))
      return
    }
    void save([...mix.liquids, {
      name: owned?.name ?? name,
      amount: 100,
      unit: owned?.unit ?? preset?.unit ?? 'ml',
      hazard: owned?.hazard ?? preset?.hazard ?? 'unknown',
      x, y,
    }])
  }

  const newMix = async (name: string) => {
    if (!name) return
    const res = await fetch('/api/lab/mixes', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name }),
    }).catch(() => null)
    if (res?.ok) { await refreshMixes(); await refreshMix() }
  }

  const rename = async (name: string) => {
    if (!mix || !name) return
    await save(mix.liquids, name)
    void refreshMixes()
  }

  const openMix = async (id: string) => {
    const res = await fetch(`/api/lab/mixes/${id}/open`, { method: 'POST' }).catch(() => null)
    if (res?.ok) setMix(await res.json())
  }

  const deleteMix = async () => {
    if (!mix) return
    await fetch(`/api/lab/mixes/${mix.id}`, { method: 'DELETE' }).catch(() => null)
    await refreshMixes()
    await refreshMix()
    setNote(`Deleted ${mix.name}`)
  }

  const removeFromShelf = async (name: string) => {
    await fetch(`/api/lab/chemicals/${encodeURIComponent(name)}`, { method: 'DELETE' })
      .catch(() => null)
    if (selected === name) setSelected(null)
    setNote(`Removed ${name} from the shelf`)
    void refreshShelf()
  }

  const sendToLab = async () => {
    if (!mix) return
    const res = await fetch(`/api/lab/mixes/${mix.id}/formulate`, { method: 'POST' })
      .catch(() => null)
    if (!res?.ok) { setNote('Could not send to the lab'); return }
    const made = await res.json()
    // Core switches the console to the bench, so there is nothing more to do
    // here than say what was made in case the socket is down.
    setNote(`Sent ${made.name} to the lab (${made.steps} steps)`)
  }

  const useStock = async (name: string, amount: number) => {
    const res = await fetch('/api/lab/chemicals/use', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, amount }),
    }).catch(() => null)
    // A refusal is the shelf staying honest, so show why rather than swallow it.
    setNote(res?.ok ? `Used ${amount} of ${name}` : `Not enough ${name} on the shelf`)
    void refreshShelf()
  }

  // ------------------------------------------------------------- derived

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return shelf
    return shelf.filter((c) =>
      [c.name, c.formula, c.hazard, c.location].filter(Boolean)
        .some((v) => String(v).toLowerCase().includes(q)))
  }, [shelf, query])

  const shortfall = useMemo(() => {
    if (!mix) return []
    return mix.liquids.flatMap((l) => {
      const owned = shelf.find((c) => c.name.toLowerCase() === l.name.toLowerCase())
      if (!owned) return [`${l.name}: none on the shelf (need ${l.amount})`]
      if (owned.quantity < l.amount) {
        return [`${l.name}: have ${owned.quantity} ${owned.unit}, need ${l.amount}`]
      }
      return []
    })
  }, [mix, shelf])

  const danger = (mix?.warnings ?? []).filter((w) => w.startsWith('[DANGER]'))
  const other = (mix?.warnings ?? []).filter((w) => !w.startsWith('[DANGER]'))
  const detail = shelf.find((c) => c.name === selected)

  return (
    <div className="pointer-events-auto absolute inset-0 z-20 flex gap-3 p-4 pt-20 pb-28 text-[#dcf0f8]">
      {/* ------------------------------------------------ what you own */}
      <aside className="hud-panel hud-clip flex w-64 shrink-0 flex-col gap-2 p-3">
        <div className="tracking-hud flex items-center justify-between text-[10px] text-[#5b7a86]">
          <span>SHELF</span><span>{shelf.length}</span>
        </div>

        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search..."
          className="min-h-8 border border-[#163a46] bg-[#08181f] px-2 text-[12px] outline-none placeholder:text-[#5b7a86] focus:border-[#00d9ff]/60"
        />

        <div className="min-h-0 flex-1 overflow-y-auto">
          <ul className="flex flex-col gap-1">
            {shown.map((c) => (
              <li key={c.id}>
                <div
                  draggable
                  onDragStart={(e) => e.dataTransfer.setData(DRAG_TYPE, c.name)}
                  onClick={() => setSelected(c.name)}
                  title={`Drag ${c.name} onto the canvas`}
                  className="flex cursor-grab items-center gap-2 border border-[#163a46] px-2 py-1.5 text-xs transition hover:border-[#00d9ff]/60 hover:bg-[#0c222b] active:cursor-grabbing"
                >
                  <span className="h-4 w-4 shrink-0 border border-white/20"
                        style={{ background: liquidColour(c.name, c.hazard) }} />
                  <span className="min-w-0 flex-1 truncate">{c.name}</span>
                  <span className="shrink-0 font-mono text-[10px] text-[#5b7a86]">
                    {c.quantity}{c.unit}
                  </span>
                  <button
                    title={`Use some ${c.name}`}
                    onPointerDown={(e) => e.stopPropagation()}
                    onClick={(e) => {
                      e.stopPropagation()
                      setDialog({ kind: 'use-stock', name: c.name, unit: c.unit })
                    }}
                    className="shrink-0 px-0.5 text-[11px] text-[#86a9b6] hover:text-[#00d9ff]"
                  >
                    −
                  </button>
                  <button
                    title={`Remove ${c.name} from the shelf`}
                    onPointerDown={(e) => e.stopPropagation()}
                    onClick={(e) => {
                      e.stopPropagation()
                      setDialog({ kind: 'remove-shelf', name: c.name })
                    }}
                    className="shrink-0 px-0.5 text-[11px] text-[#ff4d6a]/70 hover:text-[#ff4d6a]"
                  >
                    ×
                  </button>
                </div>
              </li>
            ))}
            {shown.length === 0 && (
              <li className="px-1 py-2 text-[11px] text-[#5b7a86]">
                Nothing on the shelf. Stock some below.
              </li>
            )}
          </ul>
        </div>

        <div className="tracking-hud pt-1 text-[10px] text-[#5b7a86]">CATALOGUE</div>
        <select
          className="border border-[#163a46] bg-[#08181f] px-2 py-1 text-xs"
          value={category}
          onChange={(e) => setCategory(e.target.value)}
        >
          {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <div className="max-h-40 overflow-y-auto">
          <ul className="flex flex-col gap-1">
            {REAGENTS.filter((r) => r.category === category).map((r) => (
              <li key={r.name}>
                <button
                  onClick={() => stock(r.name, r.unit === 'g' ? 100 : 500)}
                  className="flex w-full items-center gap-2 border border-[#163a46] px-2 py-1 text-left text-[11px] transition hover:border-[#6be0ad]/60 hover:bg-[#0c222b]"
                >
                  <span className="h-3 w-3 shrink-0 border border-white/20"
                        style={{ background: r.colour }} />
                  <span className="min-w-0 flex-1 truncate">{r.name}</span>
                  <span className="shrink-0 text-[#5b7a86]">+</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
        {note && <div className="text-[10px] text-[#6be0ad]">{note}</div>}
      </aside>

      {/* ------------------------------------------------ the mix */}
      <section className="hud-panel hud-clip flex min-w-0 flex-1 flex-col gap-2 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <select
            className="border border-[#163a46] bg-[#08181f] px-2 py-1 text-sm"
            value={mix?.id ?? ''}
            onChange={(e) => openMix(e.target.value)}
          >
            {mixes.length === 0 && <option value="">no mixes</option>}
            {mixes.map((m) => (
              <option key={m.id} value={m.id}>{m.name} ({m.count})</option>
            ))}
          </select>
          <button onClick={() => setDialog({ kind: 'new' })}
                  className="border border-[#00d9ff] px-2 py-1 text-xs text-[#00d9ff]">
            New mix
          </button>
          <button onClick={() => setDialog({ kind: 'rename' })} disabled={!mix}
                  className="border border-[#163a46] px-2 py-1 text-xs disabled:opacity-40">
            Rename
          </button>
          <button
            onClick={() => mix && save([])}
            disabled={!mix?.liquids.length}
            className="border border-[#163a46] px-2 py-1 text-xs disabled:opacity-40"
          >
            Clear
          </button>
          <button
            onClick={() => setDialog({ kind: 'delete-mix' })}
            disabled={!mix}
            className="border border-[#163a46] px-2 py-1 text-xs text-[#ff4d6a] disabled:opacity-40"
          >
            Delete
          </button>
          <button
            onClick={sendToLab}
            disabled={!mix?.liquids.length}
            className="border border-[#6be0ad] px-2 py-1 text-xs text-[#6be0ad] disabled:opacity-40"
            title="Turn this canvas into an ordered procedure and open it on the bench"
          >
            Send to lab
          </button>
          <span className="ml-auto font-mono text-[11px] text-[#5b7a86]">
            drag from the shelf onto the canvas
          </span>
        </div>

        {danger.length > 0 && (
          <div className="border-l-2 border-[#ff4d6a] bg-[#1a0d13] px-2 py-1.5 text-xs text-[#ff4d6a]">
            {danger.map((w, i) => <div key={i}>{w}</div>)}
          </div>
        )}

        <div
          ref={canvas}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault()
            const name = e.dataTransfer.getData(DRAG_TYPE)
            if (!name || !canvas.current) return
            const box = canvas.current.getBoundingClientRect()
            place(name, e.clientX - box.left - 55, e.clientY - box.top - 40)
          }}
          className="relative min-h-0 flex-1 overflow-hidden border border-dashed border-[#163a46]/70 bg-[#00060a]/40"
        >
          {(!mix || mix.liquids.length === 0) && (
            <div className="absolute inset-0 grid place-items-center text-sm text-[#5b7a86]">
              Drag liquids here, or ask Jarvis to fill it.
            </div>
          )}

          {mix?.liquids.map((l) => (
            <PlacedLiquid
              key={l.name}
              liquid={l}
              onMove={(x, y) =>
                save(mix.liquids.map((o) => (o.name === l.name ? { ...o, x, y } : o)))
              }
              onAmount={(amount) =>
                save(mix.liquids.map((o) => (o.name === l.name ? { ...o, amount } : o)))
              }
              onRemove={() => save(mix.liquids.filter((o) => o.name !== l.name))}
            />
          ))}
        </div>
      </section>

      {/* ------------------------------------------------ what it needs */}
      <aside className="hud-panel hud-clip flex w-72 shrink-0 flex-col gap-3 overflow-y-auto p-3">
        <div className="tracking-hud text-[10px] text-[#5b7a86]">
          {detail ? 'SUBSTANCE' : 'MIX'}
        </div>

        {detail ? (
          <div className="flex flex-col gap-2 text-sm">
            <div className="flex items-center gap-2">
              <span className="h-8 w-8 shrink-0 border border-white/20"
                    style={{ background: liquidColour(detail.name, detail.hazard) }} />
              <div className="min-w-0">
                <div className="truncate">{detail.name}</div>
                <div className="font-mono text-[11px]" style={{ color: hazardColour(detail.hazard) }}>
                  {detail.hazard}
                </div>
              </div>
            </div>
            <div className="font-mono text-xs text-[#86a9b6]">
              {detail.quantity} {detail.unit}{detail.concentration ? ` · ${detail.concentration}` : ''}
            </div>
            {detail.storage_advice && (
              <div className="border-l-2 px-2 py-1 text-[11px] text-[#86a9b6]"
                   style={{ borderColor: hazardColour(detail.hazard) }}>
                {detail.storage_advice}
              </div>
            )}
            <button onClick={() => setSelected(null)}
                    className="border border-[#163a46] px-2 py-1 text-xs">
              Back to mix
            </button>
          </div>
        ) : (
          <>
            <div className="text-sm">{mix?.name ?? '—'}</div>
            <ul className="flex flex-col gap-1 text-xs">
              {(mix?.liquids ?? []).map((l) => (
                <li key={l.name} className="flex items-center gap-2">
                  <span className="h-3 w-3 shrink-0"
                        style={{ background: liquidColour(l.name, l.hazard) }} />
                  <span className="min-w-0 flex-1 truncate">{l.name}</span>
                  <span className="font-mono text-[#86a9b6]">{l.amount}{l.unit}</span>
                </li>
              ))}
              {!mix?.liquids.length && <li className="text-[#5b7a86]">Empty.</li>}
            </ul>

            {shortfall.length > 0 && (
              <div className="border-l-2 border-[#ffb340] bg-[#0c222b] px-2 py-1.5 text-[11px] text-[#ffb340]">
                {shortfall.map((s, i) => <div key={i}>{s}</div>)}
              </div>
            )}
            {other.length > 0 && (
              <div className="border-l-2 border-[#ff9a4c] bg-[#0c222b] px-2 py-1.5 text-[11px] text-[#ff9a4c]">
                {other.map((w, i) => <div key={i}>{w}</div>)}
              </div>
            )}

            <p className="mt-auto text-[11px] leading-snug text-[#5b7a86]">
              Say <span className="text-[#86a9b6]">&ldquo;send this mix to the lab&rdquo;</span> to
              turn the canvas into an ordered procedure — solvent first, most reactive last —
              and watch it run on the bench.
            </p>
          </>
        )}
      </aside>

      {dialog?.kind === 'new' && (
        <HudPrompt
          title="Name this mix"
          value="Untitled mix"
          onConfirm={(v) => { setDialog(null); void newMix(v) }}
          onCancel={() => setDialog(null)}
        />
      )}
      {dialog?.kind === 'rename' && mix && (
        <HudPrompt
          title="Rename this mix"
          value={mix.name}
          onConfirm={(v) => { setDialog(null); void rename(v) }}
          onCancel={() => setDialog(null)}
        />
      )}
      {dialog?.kind === 'use-stock' && (
        <HudPrompt
          title={`Use how much ${dialog.name}? (${dialog.unit})`}
          value="100"
          confirmLabel="Use"
          onConfirm={(v) => {
            const amount = Number(v)
            setDialog(null)
            if (amount > 0) void useStock(dialog.name, amount)
          }}
          onCancel={() => setDialog(null)}
        />
      )}
      {dialog?.kind === 'delete-mix' && mix && (
        <HudConfirm
          title={`Delete "${mix.name}"? Its canvas goes with it.`}
          onConfirm={() => { setDialog(null); void deleteMix() }}
          onCancel={() => setDialog(null)}
        />
      )}
      {dialog?.kind === 'remove-shelf' && (
        <HudConfirm
          title={`Take ${dialog.name} off the shelf entirely?`}
          confirmLabel="Remove"
          onConfirm={() => { setDialog(null); void removeFromShelf(dialog.name) }}
          onCancel={() => setDialog(null)}
        />
      )}
    </div>
  )
}

/** One liquid on the canvas: drag to move, edit its amount, remove it. */
function PlacedLiquid({ liquid, onMove, onAmount, onRemove }: {
  liquid: Placed
  onMove: (x: number, y: number) => void
  onAmount: (amount: number) => void
  onRemove: () => void
}) {
  const [pos, setPos] = useState({ x: liquid.x, y: liquid.y })
  const dragging = useRef<{ dx: number; dy: number } | null>(null)

  useEffect(() => setPos({ x: liquid.x, y: liquid.y }), [liquid.x, liquid.y])

  return (
    <div
      style={{ left: pos.x, top: pos.y, borderColor: hazardColour(liquid.hazard) }}
      className="absolute w-28 cursor-grab select-none border bg-[#08181f]/90 p-2 active:cursor-grabbing"
      onPointerDown={(e) => {
        const box = (e.currentTarget.parentElement as HTMLElement).getBoundingClientRect()
        dragging.current = { dx: e.clientX - box.left - pos.x, dy: e.clientY - box.top - pos.y }
        e.currentTarget.setPointerCapture(e.pointerId)
      }}
      onPointerMove={(e) => {
        if (!dragging.current) return
        const box = (e.currentTarget.parentElement as HTMLElement).getBoundingClientRect()
        setPos({
          x: Math.max(0, e.clientX - box.left - dragging.current.dx),
          y: Math.max(0, e.clientY - box.top - dragging.current.dy),
        })
      }}
      onPointerUp={() => {
        if (dragging.current) { dragging.current = null; onMove(pos.x, pos.y) }
      }}
    >
      <div className="mb-1 h-8 w-full border border-white/10"
           style={{ background: liquidColour(liquid.name, liquid.hazard) }} />
      <div className="truncate text-[11px]" title={liquid.name}>{liquid.name}</div>
      <div className="mt-1 flex items-center gap-1">
        <input
          type="number"
          value={liquid.amount}
          onPointerDown={(e) => e.stopPropagation()}
          onChange={(e) => onAmount(Number(e.target.value) || 0)}
          className="min-w-0 flex-1 border border-[#163a46] bg-[#00060a] px-1 text-[11px] outline-none"
        />
        <span className="text-[10px] text-[#5b7a86]">{liquid.unit}</span>
        <button
          onPointerDown={(e) => e.stopPropagation()}
          onClick={onRemove}
          className="px-1 text-[11px] text-[#ff4d6a]"
          title="Remove"
        >
          ×
        </button>
      </div>
    </div>
  )
}
