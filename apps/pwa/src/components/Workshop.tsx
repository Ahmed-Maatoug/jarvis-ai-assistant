import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import PartIcon, { colorOf } from './PartIcon'
import PlacedPart, { type Placed, type Shortfall } from './PlacedPart'
import { CATALOG } from '../catalog'

/* The workshop.

   Left: what you own. Right: what you're building. Drag from one to the other.

   The thing that makes it useful rather than decorative is that the shortfall
   is computed live against real stock as you drag — you find out you're three
   bolts short while you're designing, not when you're holding a screwdriver.

   Placement is deliberately free-form. This is a thinking surface for working
   out what a build needs, not a CAD tool; snapping and constraints would add
   friction to the one thing it's for. */

interface Material {
  id: number
  name: string
  quantity: number
  unit: string
  category: string
  location?: string | null
}

export default function Workshop({ onAsk }: { onAsk: (q: string) => void }) {
  const { t } = useTranslation()
  const [materials, setMaterials] = useState<Material[]>([])
  const [placed, setPlaced] = useState<Placed[]>([])
  const [missing, setMissing] = useState<Shortfall[]>([])
  const [buildName, setBuildName] = useState('Untitled build')
  const [projectId, setProjectId] = useState('')
  const [projects, setProjects] = useState<{ id: string; name: string; part_count: number }[]>([])
  const [showProjects, setShowProjects] = useState(false)
  const [editingStock, setEditingStock] = useState<number | null>(null)
  const [dragging, setDragging] = useState<string | null>(null)
  const [showCatalog, setShowCatalog] = useState(false)
  // What the last action did. Shown under the toolbar, because a button
  // that silently succeeds or silently fails is the same button.
  const [note, setNote] = useState('')
  const canvasRef = useRef<HTMLDivElement>(null)
  const saveTimer = useRef<number | null>(null)
  const draggingPart = useRef(false)

  const refreshMaterials = useCallback(async () => {
    try {
      const res = await fetch('/api/workshop/materials')
      if (res.ok) setMaterials(await res.json())
    } catch {
      /* core not reachable; the panel simply stays empty */
    }
  }, [])

  // Reload periodically so anything added by voice shows up without a refresh.
  useEffect(() => {
    void refreshMaterials()
    const id = setInterval(refreshMaterials, 5000)
    return () => clearInterval(id)
  }, [refreshMaterials])

  const refreshProjects = useCallback(async () => {
    try {
      const res = await fetch('/api/workshop/projects')
      if (res.ok) setProjects(await res.json())
    } catch {
      /* ignore */
    }
  }, [])

  const loadCurrent = useCallback(async () => {
    try {
      const res = await fetch('/api/workshop/projects/current')
      if (!res.ok) return
      const data = await res.json()
      setProjectId(data.id ?? '')
      setBuildName(data.name ?? 'Untitled build')
      setPlaced(data.parts ?? [])
    } catch {
      /* start empty */
    }
  }, [])

  useEffect(() => {
    void loadCurrent()
    void refreshProjects()
  }, [loadCurrent, refreshProjects])

  // Poll the open project so parts Jarvis adds by voice appear on the canvas.
  useEffect(() => {
    const id = setInterval(async () => {
      if (draggingPart.current) return   // never fight the user's hand
      try {
        const res = await fetch('/api/workshop/projects/current')
        if (!res.ok) return
        const data = await res.json()
        if (data.id !== projectId) {
          setProjectId(data.id)
          setBuildName(data.name)
          setPlaced(data.parts ?? [])
          return
        }
        const incoming = JSON.stringify((data.parts ?? []).map((p: Placed) => p.uid).sort())
        const mine = JSON.stringify(placed.map((p) => p.uid).sort())
        if (incoming !== mine) setPlaced(data.parts ?? [])
      } catch {
        /* ignore */
      }
    }, 3000)
    return () => clearInterval(id)
  }, [projectId, placed])

  // Recheck stock whenever the build changes — this is the live feedback.
  useEffect(() => {
    if (!placed.length) {
      setMissing([])
      return
    }
    const needs: Record<string, number> = {}
    for (const p of placed) needs[p.name] = (needs[p.name] ?? 0) + p.qty

    const timer = setTimeout(() => {
      void (async () => {
        try {
          const res = await fetch('/api/workshop/can-build', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ needs }),
          })
          if (res.ok) setMissing((await res.json()).missing ?? [])
        } catch {
          /* leave the previous verdict rather than flashing */
        }
      })()
    }, 250)
    return () => clearTimeout(timer)
  }, [placed])

  // Persist the arrangement, debounced so dragging doesn't hammer the disk.
  useEffect(() => {
    if (saveTimer.current) window.clearTimeout(saveTimer.current)
    saveTimer.current = window.setTimeout(() => {
      if (!projectId) return
      void fetch(`/api/workshop/projects/${projectId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: buildName, parts: placed }),
      })
        .then(() => refreshProjects())
        .catch(() => {})
    }, 600)
  }, [placed, buildName, projectId, refreshProjects])

  const sendToAssembly = async () => {
    if (!projectId) return
    const res = await fetch(`/api/workshop/projects/${projectId}/assemble`, { method: 'POST' })
      .catch(() => null)
    if (!res?.ok) {
      const detail = res ? (await res.json().catch(() => null))?.detail : null
      setNote(detail || 'Could not send to assembly')
      return
    }
    const out = await res.json()
    if (!out.assembled) {
      // The bench is full, just not of things that can be fitted together. Say
      // which and why rather than failing silently.
      const stuck = [...(out.not_built ?? []), ...(out.no_anchors ?? [])]
      setNote(
        stuck.length
          ? `Nothing to assemble yet — ${stuck.slice(0, 3).join(', ')} ${
              out.not_built?.length ? 'not built yet' : 'have no anchors'
            }`
          : 'Nothing on this bench can be assembled yet',
      )
      return
    }
    const skipped = (out.not_built?.length ?? 0) + (out.no_anchors?.length ?? 0)
    setNote(
      `Assembled ${out.ready.length} part${out.ready.length === 1 ? '' : 's'}` +
        (skipped ? `, ${skipped} left on the bench` : ''),
    )
  }

  const newProject = async () => {
    const res = await fetch('/api/workshop/projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: `Build ${projects.length + 1}` }),
    })
    if (res.ok) {
      await loadCurrent()
      await refreshProjects()
      setShowProjects(false)
    }
  }

  const openProject = async (id: string) => {
    await fetch(`/api/workshop/projects/${id}/open`, { method: 'POST' }).catch(() => {})
    await loadCurrent()
    setShowProjects(false)
  }

  const duplicateProject = async (id: string) => {
    await fetch(`/api/workshop/projects/${id}/duplicate`, { method: 'POST' }).catch(() => {})
    await loadCurrent()
    await refreshProjects()
  }

  const deleteProject = async (id: string) => {
    await fetch(`/api/workshop/projects/${id}`, { method: 'DELETE' }).catch(() => {})
    await loadCurrent()
    await refreshProjects()
  }

  const setStock = async (m: Material, quantity: number) => {
    await fetch(`/api/workshop/materials/${encodeURIComponent(m.name)}/quantity`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ quantity: Math.max(0, quantity), unit: m.unit }),
    }).catch(() => {})
    await refreshMaterials()
  }

  const addFromCatalog = async (item: { name: string; unit: string; category: string }) => {
    // Quantity 0: this records that the part exists, not that you have any.
    // The shortfall indicator then tells you what to buy.
    await fetch('/api/workshop/materials', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...item, quantity: 0 }),
    }).catch(() => {})
    await refreshMaterials()
  }

  const addAt = (mat: Material, x: number, y: number) => {
    setPlaced((prev) => [
      ...prev,
      {
        uid: Math.random().toString(36).slice(2, 9),
        name: mat.name,
        qty: 1,
        unit: mat.unit,
        x,
        y,
      },
    ])
  }

  /** Place a part in the next free grid slot.
   *  Everything landed on one spot before, so parts added without dragging
   *  stacked into an unreadable pile. */
  const addNext = (mat: Material) => {
    const i = placed.length
    addAt(mat, 40 + (i % 5) * 160, 40 + Math.floor(i / 5) * 120)
  }

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault()
    setDragging(null)
    const name = e.dataTransfer.getData('text/jarvis-material')
    const mat = materials.find((m) => m.name === name)
    const rect = canvasRef.current?.getBoundingClientRect()
    if (!mat || !rect) return
    addAt(mat, e.clientX - rect.left - 60, e.clientY - rect.top - 24)
  }

  const movePart = (uid: string, dx: number, dy: number) =>
    setPlaced((prev) =>
      prev.map((p) => (p.uid === uid ? { ...p, x: Math.max(0, p.x + dx), y: Math.max(0, p.y + dy) } : p)),
    )

  const changeQty = (uid: string, delta: number) =>
    setPlaced((prev) =>
      prev.map((p) => (p.uid === uid ? { ...p, qty: Math.max(1, p.qty + delta) } : p)),
    )

  const removePart = (uid: string) => setPlaced((prev) => prev.filter((p) => p.uid !== uid))

  const askAboutBuild = () => {
    if (!placed.length) {
      onAsk('What could I build with the materials I have?')
      return
    }
    const parts = placed.map((p) => `${p.qty} ${p.unit} of ${p.name}`).join(', ')
    onAsk(
      `I'm designing "${buildName}" using ${parts}. ` +
        `Suggest improvements, anything I've missed, and a better way to assemble it.`,
    )
  }

  const canBuild = placed.length > 0 && missing.length === 0

  return (
    <div className="pointer-events-auto absolute inset-0 z-20 flex gap-4 p-4 pt-20">
      {/* ── stock ─────────────────────────────────────────────── */}
      <aside className="hud-panel hud-clip flex w-64 shrink-0 flex-col gap-2 p-3">
        <div className="tracking-hud flex items-center justify-between text-[10px] text-cyan/50">
          <span>{t('inventory')}</span>
          <button
            onClick={() => setShowCatalog((v) => !v)}
            className={`border px-2 py-0.5 text-[10px] transition ${
              showCatalog
                ? 'border-gold bg-gold/15 text-gold'
                : 'border-cyan/25 text-cyan/60 hover:border-cyan hover:text-cyan'
            }`}
          >
            {showCatalog ? t('close') : t('addParts2')}
          </button>
        </div>

        {showCatalog && (
          <div className="flex flex-col gap-3 overflow-y-auto">
            {Object.entries(CATALOG).map(([group, items]) => (
              <div key={group} className="flex flex-col gap-1">
                <div className="tracking-hud text-[9px] text-cyan/35">{group}</div>
                {items.map((item) => {
                  const owned = materials.some(
                    (m) => m.name.toLowerCase() === item.name.toLowerCase(),
                  )
                  return (
                    <button
                      key={item.name}
                      disabled={owned}
                      onClick={() => void addFromCatalog(item)}
                      title={item.hint}
                      className={`flex items-center gap-2 border px-2 py-1 text-left transition ${
                        owned
                          ? 'cursor-default border-cyan/10 opacity-35'
                          : 'border-cyan/15 hover:border-cyan/60 hover:bg-cyan/10'
                      }`}
                    >
                      <PartIcon name={item.name} size={20} />
                      <span className="min-w-0 flex-1 truncate text-[12px] text-cyan-100">
                        {item.name}
                      </span>
                      <span className="font-mono text-[9px] text-cyan/30">
                        {owned ? '✓' : item.unit}
                      </span>
                    </button>
                  )
                })}
              </div>
            ))}
          </div>
        )}

        <div className={`flex flex-col gap-1.5 overflow-y-auto ${showCatalog ? 'hidden' : ''}`}>
          {materials.length === 0 && (
            <p className="px-1 py-4 text-[12px] leading-relaxed text-cyan/40">{t('noStock')}</p>
          )}
          {materials.map((m) => (
            <div
              key={m.id}
              draggable
              onDragStart={(e) => {
                e.dataTransfer.setData('text/jarvis-material', m.name)
                setDragging(m.name)
              }}
              onDragEnd={() => setDragging(null)}
              onDoubleClick={() => addNext(m)}
              className={`cursor-grab border px-2 py-1.5 transition active:cursor-grabbing ${
                dragging === m.name
                  ? 'border-cyan bg-cyan/20'
                  : 'border-cyan/20 bg-void/40 hover:border-cyan/60 hover:bg-cyan/10'
              }`}
              style={{ borderLeftColor: colorOf(m.name), borderLeftWidth: 2 }}
            >
              <div className="flex items-center gap-2">
                <PartIcon name={m.name} size={24} scale={false} />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[13px] text-cyan-100">{m.name}</div>
                  {editingStock === m.id ? (
                    <input
                      autoFocus
                      type="number"
                      defaultValue={m.quantity}
                      onBlur={(e) => {
                        void setStock(m, Number(e.target.value))
                        setEditingStock(null)
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
                        if (e.key === 'Escape') setEditingStock(null)
                      }}
                      onClick={(e) => e.stopPropagation()}
                      className="w-20 border border-cyan/40 bg-void px-1 font-mono text-[11px] text-cyan outline-none"
                    />
                  ) : (
                    <div className="flex items-center gap-1">
                      <button
                        onClick={(e) => { e.stopPropagation(); void setStock(m, m.quantity - 1) }}
                        className="h-4 w-4 border border-cyan/20 text-[10px] leading-none text-cyan/60 hover:border-cyan hover:text-cyan"
                      >-</button>
                      <button
                        onClick={(e) => { e.stopPropagation(); setEditingStock(m.id) }}
                        title={t('editStock')}
                        className="min-w-[3.4rem] font-mono text-[10px] tabular-nums text-cyan/60 hover:text-cyan"
                      >
                        {m.quantity}{m.unit}
                      </button>
                      <button
                        onClick={(e) => { e.stopPropagation(); void setStock(m, m.quantity + 1) }}
                        className="h-4 w-4 border border-cyan/20 text-[10px] leading-none text-cyan/60 hover:border-cyan hover:text-cyan"
                      >+</button>
                    </div>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
      </aside>

      {/* ── build canvas ──────────────────────────────────────── */}
      <section className="flex min-w-0 flex-1 flex-col gap-2">
        <div className="flex items-center gap-3">
          <div className="relative flex min-w-0 flex-1 items-center gap-2">
            <button
              onClick={() => setShowProjects((v) => !v)}
              title={t('projects')}
              className="hud-clip min-h-10 border border-cyan/30 px-3 text-[11px] text-cyan/70 transition hover:border-cyan hover:text-cyan"
            >
              &#9776; {projects.length}
            </button>
            <input
              value={buildName}
              onChange={(e) => setBuildName(e.target.value)}
              className="hud-panel hud-clip min-h-10 min-w-0 flex-1 bg-transparent px-3 text-[15px] text-cyan-100 outline-none"
            />
            {showProjects && (
              <div className="hud-panel hud-clip absolute left-0 top-12 z-30 flex w-80 flex-col gap-1 p-2">
                <button
                  onClick={() => void newProject()}
                  className="tracking-hud border border-[color:var(--color-ok)]/40 px-2 py-1.5 text-[11px] text-[color:var(--color-ok)] transition hover:bg-[color:var(--color-ok)]/10"
                >
                  + {t('newProject')}
                </button>
                <div className="max-h-72 overflow-y-auto">
                  {projects.map((pr) => (
                    <div
                      key={pr.id}
                      className={`flex items-center gap-1 border-l-2 px-2 py-1.5 transition ${
                        pr.id === projectId
                          ? 'border-l-cyan bg-cyan/10'
                          : 'border-l-transparent hover:bg-cyan/5'
                      }`}
                    >
                      <button
                        onClick={() => void openProject(pr.id)}
                        className="min-w-0 flex-1 text-left"
                      >
                        <div className="truncate text-[12px] text-cyan-100">{pr.name}</div>
                        <div className="font-mono text-[9px] text-cyan/35">
                          {pr.part_count} {t('parts')}
                        </div>
                      </button>
                      <button
                        onClick={() => void duplicateProject(pr.id)}
                        title={t('duplicate')}
                        className="px-1 text-[11px] text-cyan/40 hover:text-cyan"
                      >&#9099;</button>
                      <button
                        onClick={() => void deleteProject(pr.id)}
                        title={t('deleteProject')}
                        className="px-1 text-[11px] text-cyan/40 hover:text-[color:var(--color-danger)]"
                      >&#10005;</button>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
          <button
            onClick={askAboutBuild}
            className="tracking-hud hud-clip min-h-10 border border-gold/50 px-4 text-[11px] font-semibold text-gold transition hover:bg-gold/15 active:scale-95"
          >
            {t('askJarvis')}
          </button>
          {placed.length > 0 && (
            <button
              onClick={sendToAssembly}
              title="Fit the parts on this bench together and open the assembly"
              className="tracking-hud hud-clip min-h-10 border border-[#6be0ad]/60 px-4 text-[11px] font-semibold text-[#6be0ad] transition hover:bg-[#6be0ad]/15 active:scale-95"
            >
              Send to assembly
            </button>
          )}
          {placed.length > 0 && (
            <button
              onClick={() => setPlaced([])}
              className="tracking-hud hud-clip min-h-10 border border-cyan/25 px-3 text-[11px] text-cyan/60 transition hover:border-[color:var(--color-danger)] hover:text-[color:var(--color-danger)]"
            >
              {t('clear')}
            </button>
          )}
        </div>

        {note && (
          <div className="tracking-hud px-1 text-[11px] text-[#6be0ad]">{note}</div>
        )}

        <div
          ref={canvasRef}
          onDragOver={(e) => e.preventDefault()}
          onDrop={onDrop}
          className="hud-panel hud-clip hud-edge relative flex-1 overflow-hidden"
          style={{
            backgroundImage:
              'linear-gradient(rgb(0 217 255 / 0.06) 1px, transparent 1px),' +
              'linear-gradient(90deg, rgb(0 217 255 / 0.06) 1px, transparent 1px)',
            backgroundSize: '32px 32px',
          }}
        >
          {placed.length === 0 && (
            <div className="pointer-events-none absolute inset-0 grid place-items-center">
              <p className="tracking-hud text-[12px] text-cyan/30">{t('dropHere')}</p>
            </div>
          )}

          {placed.map((p) => {
            const short = missing.find((m) => m.name.toLowerCase() === p.name.toLowerCase())
            return (
              <PlacedPart
                key={p.uid}
                part={p}
                short={short}
                onMove={movePart}
                onQty={changeQty}
                onRemove={removePart}
                onDragState={(d) => (draggingPart.current = d)}
              />
            )
          })}
        </div>

        {/* live verdict */}
        <div
          className={`hud-panel hud-clip flex items-center gap-3 px-3 py-2 text-[12px] ${
            placed.length === 0
              ? 'text-cyan/40'
              : canBuild
                ? 'text-[color:var(--color-ok)]'
                : 'text-[color:var(--color-danger)]'
          }`}
        >
          {placed.length === 0 ? (
            <span>{t('addParts')}</span>
          ) : canBuild ? (
            <span>✓ {t('haveEverything')}</span>
          ) : (
            <span className="truncate">
              ⚠ {missing.map((m) => `${m.name}: short ${m.short}${m.unit ?? ''}`).join(' · ')}
            </span>
          )}
        </div>
      </section>
    </div>
  )
}
