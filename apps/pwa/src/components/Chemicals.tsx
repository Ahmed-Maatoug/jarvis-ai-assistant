import { useEffect, useMemo, useState } from 'react'
import { useStore } from '../store'

/* The shelf.

   The materials panel counts parts; this counts substances, and adds the one
   thing a parts bin never needs — what may not stand next to what. Hazard
   colour is the same language the lab bench uses, so an oxidiser looks like an
   oxidiser in both places. */

interface Chemical {
  id: number
  name: string
  formula?: string | null
  cas?: string | null
  quantity: number
  unit: string
  concentration?: string | null
  hazard: string
  location?: string | null
  notes?: string | null
  storage_advice?: string
}

// Matches formulations.py, so the shelf and the bench never disagree.
const HAZARD_COLOUR: Record<string, string> = {
  oxidiser: '#ffb340',
  flammable: '#f2738c',
  acid: '#e6d973',
  base: '#6be0ad',
  water_reactive: '#ff4d6a',
  toxic: '#a69ef2',
  corrosive: '#ff9a4c',
  peroxide: '#52c7e6',
  inert: '#8fb6c4',
  unknown: '#5b7a86',
}

const colourOf = (h: string) => HAZARD_COLOUR[h] ?? HAZARD_COLOUR.unknown

export function isChemicalTool(tool?: string): boolean {
  return !!tool && (tool.includes('add_chemical') || tool.includes('use_chemical')
    || tool.includes('remove_chemical'))
}

export default function Chemicals() {
  const [items, setItems] = useState<Chemical[]>([])
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<Chemical | null>(null)
  const activity = useStore((s) => s.activity)

  const refresh = () =>
    fetch('/api/lab/chemicals')
      .then((r) => r.json())
      .then(setItems)
      .catch(() => undefined)

  useEffect(() => { void refresh() }, [])

  // Stock changes whenever Jarvis adds or consumes something, so follow along
  // rather than making the user reload to see their own shelf.
  useEffect(() => {
    const ev = [...activity].reverse().find((a) => isChemicalTool(a.tool))
    if (ev && ev.kind === 'tool_result') void refresh()
  }, [activity])

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return items
    return items.filter((c) =>
      [c.name, c.formula, c.cas, c.hazard, c.location]
        .filter(Boolean)
        .some((v) => String(v).toLowerCase().includes(q)),
    )
  }, [items, query])

  const byHazard = useMemo(() => {
    const counts: Record<string, number> = {}
    for (const c of items) counts[c.hazard] = (counts[c.hazard] ?? 0) + 1
    return Object.entries(counts).sort((a, b) => b[1] - a[1])
  }, [items])

  return (
    <div className="pointer-events-auto absolute inset-0 z-20 flex gap-3 p-4 pt-20 text-[#dcf0f8]">
      <section className="hud-panel hud-clip flex min-w-0 flex-1 flex-col gap-3 p-3">
        <div className="flex items-center gap-3">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search by name, formula, CAS or hazard..."
            className="min-h-9 flex-1 border border-[#163a46] bg-[#08181f] px-2 text-[13px] outline-none placeholder:text-[#5b7a86] focus:border-[#00d9ff]/60"
          />
          <span className="font-mono text-xs text-[#5b7a86]">
            {shown.length} of {items.length}
          </span>
        </div>

        <div className="flex flex-wrap gap-2">
          {byHazard.map(([hazard, count]) => (
            <span
              key={hazard}
              className="flex items-center gap-1.5 border border-[#163a46] px-2 py-0.5 font-mono text-[10px] uppercase tracking-[0.12em]"
              style={{ color: colourOf(hazard) }}
            >
              <span className="inline-block h-2 w-2" style={{ background: colourOf(hazard) }} />
              {hazard} {count}
            </span>
          ))}
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto">
          {shown.length === 0 ? (
            <p className="p-4 text-sm text-[#5b7a86]">
              The shelf is empty. Tell Jarvis what you have.
            </p>
          ) : (
            <ul className="flex flex-col">
              {shown.map((c) => (
                <li
                  key={c.id}
                  onClick={() => setSelected(c)}
                  className={
                    'flex cursor-pointer items-center gap-3 border-b border-[#163a46]/60 px-2 py-2 transition-colors hover:bg-[#0c222b] ' +
                    (selected?.id === c.id ? 'bg-[#0c222b]' : '')
                  }
                >
                  <span
                    className="h-6 w-1 shrink-0"
                    style={{ background: colourOf(c.hazard) }}
                    title={c.hazard}
                  />
                  <span className="min-w-0 flex-1 truncate text-sm">
                    {c.name}
                    {c.concentration && (
                      <span className="ml-2 text-[#5b7a86]">{c.concentration}</span>
                    )}
                  </span>
                  {c.formula && (
                    <span className="hidden font-mono text-xs text-[#5b7a86] sm:inline">
                      {c.formula}
                    </span>
                  )}
                  <span className="w-24 shrink-0 text-right font-mono text-sm tabular-nums">
                    {c.quantity.toLocaleString()} {c.unit}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <aside className="hud-panel hud-clip w-72 shrink-0 overflow-y-auto p-3">
        <h3 className="mb-2 font-mono text-[0.66rem] uppercase tracking-[0.16em] text-[#5b7a86]">
          {selected ? 'Substance' : 'Shelf'}
        </h3>

        {!selected ? (
          <p className="text-sm text-[#86a9b6]">
            Select a substance for its hazard class and storage advice.
          </p>
        ) : (
          <div className="flex flex-col gap-3 text-sm">
            <div>
              <div className="text-base">{selected.name}</div>
              <div className="font-mono text-xs" style={{ color: colourOf(selected.hazard) }}>
                {selected.hazard}
              </div>
            </div>

            <dl className="flex flex-col gap-1 text-xs text-[#86a9b6]">
              <div className="flex justify-between gap-2">
                <dt>In stock</dt>
                <dd className="font-mono text-[#dcf0f8]">
                  {selected.quantity.toLocaleString()} {selected.unit}
                </dd>
              </div>
              {selected.concentration && (
                <div className="flex justify-between gap-2">
                  <dt>Concentration</dt><dd className="font-mono">{selected.concentration}</dd>
                </div>
              )}
              {selected.formula && (
                <div className="flex justify-between gap-2">
                  <dt>Formula</dt><dd className="font-mono">{selected.formula}</dd>
                </div>
              )}
              {selected.cas && (
                <div className="flex justify-between gap-2">
                  <dt>CAS</dt><dd className="font-mono">{selected.cas}</dd>
                </div>
              )}
              {selected.location && (
                <div className="flex justify-between gap-2">
                  <dt>Location</dt><dd>{selected.location}</dd>
                </div>
              )}
            </dl>

            {selected.storage_advice && (
              <div
                className="border-l-2 px-2 py-1.5 text-xs"
                style={{ borderColor: colourOf(selected.hazard), color: '#86a9b6' }}
              >
                {selected.storage_advice}
              </div>
            )}

            {selected.notes && (
              <p className="text-xs text-[#5b7a86]">{selected.notes}</p>
            )}
          </div>
        )}
      </aside>
    </div>
  )
}
