import { useEffect, useMemo, useState } from 'react'
import { CATEGORIES, REAGENTS, hazardColour, liquidColour } from '../reagents'
import { useStore } from '../store'

/* The shelf.

   Left: a catalogue to stock from, so the inventory isn't an empty box that
   has to be typed into on day one. Middle: what you actually own. Right: what
   the selected substance is and what it must not stand next to.

   Same arrangement as the workshop, for the same reason — you are always
   either adding to stock or reading it, and those want to be side by side. */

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

export function isChemicalTool(tool?: string): boolean {
  return !!tool && (tool.includes('add_chemical') || tool.includes('use_chemical')
    || tool.includes('remove_chemical') || tool.includes('make_formulation'))
}

export default function Chemicals() {
  const [items, setItems] = useState<Chemical[]>([])
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<Chemical | null>(null)
  const [category, setCategory] = useState<string>(CATEGORIES[0])
  const [busy, setBusy] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const activity = useStore((s) => s.activity)

  const refresh = () =>
    fetch('/api/lab/chemicals')
      .then((r) => r.json())
      .then(setItems)
      .catch(() => undefined)

  useEffect(() => { void refresh() }, [])

  // Stock changes whenever Jarvis adds or consumes something, so follow along
  // rather than making you reload to see your own shelf.
  useEffect(() => {
    const ev = [...activity].reverse().find((a) => isChemicalTool(a.tool))
    if (ev && ev.kind === 'tool_result') void refresh()
  }, [activity])

  const stock = async (name: string, quantity: number) => {
    const preset = REAGENTS.find((r) => r.name === name)
    setBusy(name)
    setNote(null)
    try {
      const res = await fetch('/api/lab/chemicals', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name,
          quantity,
          unit: preset?.unit ?? 'ml',
          formula: preset?.formula ?? '',
          concentration: preset?.concentration ?? '',
          hazard: preset?.hazard ?? '',
        }),
      })
      if (!res.ok) throw new Error(await res.text())
      await refresh()
      setNote(`Added ${quantity} ${preset?.unit ?? 'ml'} of ${name}`)
    } catch {
      setNote(`Could not add ${name}`)
    } finally {
      setBusy(null)
    }
  }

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

  const owned = useMemo(() => new Set(items.map((c) => c.name.toLowerCase())), [items])
  const catalogue = REAGENTS.filter((r) => r.category === category)

  return (
    <div className="pointer-events-auto absolute inset-0 z-20 flex gap-3 p-4 pt-20 text-[#dcf0f8]">
      {/* --------------------------------------------------- catalogue */}
      <aside className="hud-panel hud-clip flex w-64 shrink-0 flex-col gap-2 p-3">
        <div className="font-mono text-[0.66rem] uppercase tracking-[0.16em] text-[#5b7a86]">
          Add to shelf
        </div>

        <select
          className="border border-[#163a46] bg-[#08181f] px-2 py-1 text-xs"
          value={category}
          onChange={(e) => setCategory(e.target.value)}
        >
          {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>

        <div className="min-h-0 flex-1 overflow-y-auto">
          <ul className="flex flex-col gap-1">
            {catalogue.map((r) => (
              <li key={r.name}>
                <button
                  disabled={busy === r.name}
                  onClick={() => stock(r.name, r.unit === 'g' ? 100 : 500)}
                  title={`Add 500 ${r.unit} of ${r.name}`}
                  className="flex w-full items-center gap-2 border border-[#163a46] px-2 py-1.5 text-left text-xs transition hover:border-[#00d9ff]/60 hover:bg-[#0c222b] disabled:opacity-40"
                >
                  <span
                    className="h-4 w-4 shrink-0 rounded-sm border border-white/20"
                    style={{ background: r.colour }}
                  />
                  <span className="min-w-0 flex-1 truncate">
                    {r.name}
                    {r.concentration && (
                      <span className="ml-1 text-[#5b7a86]">{r.concentration}</span>
                    )}
                  </span>
                  <span
                    className="shrink-0 font-mono text-[9px] uppercase"
                    style={{ color: hazardColour(r.hazard) }}
                  >
                    {owned.has(r.name.toLowerCase()) ? '+' : r.unit}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>

        {note && <div className="text-[11px] text-[#6be0ad]">{note}</div>}
        <p className="text-[10px] leading-snug text-[#5b7a86]">
          Adds 500 ml (or 100 g). Say &ldquo;add 2 litres of ethanol&rdquo; for an exact amount.
        </p>
      </aside>

      {/* --------------------------------------------------- the shelf */}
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
              style={{ color: hazardColour(hazard) }}
            >
              <span className="inline-block h-2 w-2" style={{ background: hazardColour(hazard) }} />
              {hazard} {count}
            </span>
          ))}
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto">
          {shown.length === 0 ? (
            <p className="p-4 text-sm text-[#5b7a86]">
              The shelf is empty. Add something from the catalogue, or tell Jarvis what you have.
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
                  {/* The liquid's real colour, then its hazard class. */}
                  <span
                    className="h-5 w-5 shrink-0 rounded-sm border border-white/15"
                    style={{ background: liquidColour(c.name, c.hazard) }}
                  />
                  <span
                    className="h-6 w-1 shrink-0"
                    style={{ background: hazardColour(c.hazard) }}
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

      {/* --------------------------------------------------- detail */}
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
            <div className="flex items-center gap-3">
              <span
                className="h-10 w-10 shrink-0 rounded-sm border border-white/20"
                style={{ background: liquidColour(selected.name, selected.hazard) }}
              />
              <div className="min-w-0">
                <div className="truncate text-base">{selected.name}</div>
                <div
                  className="font-mono text-xs"
                  style={{ color: hazardColour(selected.hazard) }}
                >
                  {selected.hazard}
                </div>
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

            <div className="flex gap-2">
              <button
                onClick={() => stock(selected.name, selected.unit === 'g' ? 100 : 500)}
                className="flex-1 border border-[#163a46] px-2 py-1 text-xs transition hover:border-[#00d9ff]/60"
              >
                Restock
              </button>
            </div>

            {selected.storage_advice && (
              <div
                className="border-l-2 px-2 py-1.5 text-xs"
                style={{ borderColor: hazardColour(selected.hazard), color: '#86a9b6' }}
              >
                {selected.storage_advice}
              </div>
            )}

            {selected.notes && <p className="text-xs text-[#5b7a86]">{selected.notes}</p>}
          </div>
        )}
      </aside>
    </div>
  )
}
