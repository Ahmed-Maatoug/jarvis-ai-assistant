/* Icons for physical parts.

   Drawn as SVG rather than shipped as image files, so a part you invent by
   voice at 2am still gets a picture. The shape is inferred from the name, and
   the colour from the shape — so every bolt is the same blue wherever it
   appears, and you recognise what you're dragging without reading it.

   Everything renders in one accent colour rather than realistic materials:
   these read at a glance on a dark HUD, which photographic icons do not. */

export type PartKind =
  | 'bolt' | 'nut' | 'washer' | 'screw' | 'nail'
  | 'wire' | 'resistor' | 'led' | 'battery' | 'switch' | 'pcb' | 'sensor' | 'motor'
  | 'bearing' | 'gear' | 'spring' | 'rod' | 'tube' | 'sheet' | 'bracket'
  | 'filament' | 'nozzle' | 'belt' | 'pulley' | 'magnet' | 'adhesive' | 'generic'

/* Longest/most specific patterns first — "bolt" would otherwise swallow
   "eye bolt", and "nut" would match "nutdriver". */
const RULES: [RegExp, PartKind][] = [
  [/\b(m\d|hex|allen|cap)?\s*bolts?\b/i, 'bolt'],
  [/\bnuts?\b|\bnyloc\b/i, 'nut'],
  [/\bwashers?\b/i, 'washer'],
  [/\bscrews?\b|\bself[- ]tap/i, 'screw'],
  [/\bnails?\b|\brivets?\b/i, 'nail'],
  [/\bfilaments?\b|\bpla\b|\bpetg\b|\babs\b|\basa\b|\btpu\b|\bresin\b/i, 'filament'],
  [/\bnozzles?\b|\bhot ?end\b|\bheat ?break\b/i, 'nozzle'],
  [/\bbelts?\b|\bgt2\b/i, 'belt'],
  [/\bpulley|\bidler/i, 'pulley'],
  [/\bbearings?\b|\b608\b|\blm8uu\b/i, 'bearing'],
  [/\bgears?\b|\bsprocket|\bcog\b/i, 'gear'],
  [/\bsprings?\b/i, 'spring'],
  [/\bmagnets?\b/i, 'magnet'],
  [/\bglue\b|\badhesive|\bepoxy|\btape\b/i, 'adhesive'],
  [/\bwires?\b|\bawg\b|\bcable|\bjumper/i, 'wire'],
  [/\bresistors?\b|\bcapacitor|\bdiode\b/i, 'resistor'],
  [/\bleds?\b|\bneopixel|\bws2812/i, 'led'],
  [/\bbatter(y|ies)\b|\bcell\b|\b18650\b|\blipo\b/i, 'battery'],
  [/\bswitch(es)?\b|\bbutton\b|\brelay\b|\bendstop\b/i, 'switch'],
  [/\bpcb\b|\bboard\b|\barduino|\braspberry|\bpi\b|\besp32|\bmcu\b/i, 'pcb'],
  [/\bsensors?\b|\bthermistor|\bimu\b|\bgyro|\bencoder\b/i, 'sensor'],
  [/\bmotors?\b|\bservo|\bstepper|\bnema\b|\bactuator/i, 'motor'],
  [/\brods?\b|\bshaft|\bdowel|\baxle|\bextrusion|\b20\d0\b/i, 'rod'],
  [/\btub(e|ing)\b|\bpipe\b|\bptfe\b|\bbowden/i, 'tube'],
  [/\bsheets?\b|\bplate\b|\bpanel\b|\bplywood|\bacrylic|\bmdf\b/i, 'sheet'],
  [/\bbrackets?\b|\bmount\b|\bcorner\b|\bclamp\b/i, 'bracket'],
]

const COLOR: Record<PartKind, string> = {
  bolt: '#5aa9ff', nut: '#5aa9ff', washer: '#5aa9ff', screw: '#5aa9ff', nail: '#5aa9ff',
  wire: '#ffb340', resistor: '#ffb340', led: '#ffd24a', battery: '#ffb340',
  switch: '#ffb340', pcb: '#3bffb0', sensor: '#3bffb0', motor: '#3bffb0',
  bearing: '#9fb4c7', gear: '#9fb4c7', spring: '#9fb4c7', rod: '#9fb4c7',
  tube: '#9fb4c7', sheet: '#c98a4b', bracket: '#c98a4b',
  filament: '#ff7ac6', nozzle: '#ff7ac6', belt: '#ff7ac6', pulley: '#ff7ac6',
  magnet: '#ff6b6b', adhesive: '#b98cff', generic: '#00d9ff',
}

export function kindOf(name: string): PartKind {
  for (const [pattern, kind] of RULES) if (pattern.test(name)) return kind
  return 'generic'
}

export function colorOf(name: string): string {
  return COLOR[kindOf(name)]
}

/* Roughly how large each thing is in the real world, in millimetres along its
   longest axis. A NEMA 17 is not the same size as an M3 bolt, and drawing them
   identically throws away information you already have in your hands. */
const REAL_MM: Record<PartKind, number> = {
  washer: 7, nut: 6, screw: 16, bolt: 20, nail: 40,
  resistor: 6, led: 5, sensor: 20, pcb: 60, battery: 65, switch: 20, motor: 42,
  bearing: 22, gear: 30, spring: 25, pulley: 18, magnet: 10,
  rod: 200, tube: 300, sheet: 300, bracket: 60, belt: 400, wire: 500,
  filament: 200, nozzle: 13, adhesive: 90, generic: 30,
}

/** Explicit dimensions in the name beat the per-kind default. */
function realMm(name: string): number {
  if (/\bnema\s*17\b/i.test(name)) return 42
  if (/\bnema\s*23\b/i.test(name)) return 57
  if (/\b18650\b/i.test(name)) return 65
  if (/\b608\b/i.test(name)) return 22
  const m = name.match(/\bm(\d{1,2})\b/i)          // M3, M4, M5…
  if (m) return Math.max(8, Number(m[1]) * 6)
  const mm = name.match(/(\d{1,4})\s*mm\b/i)
  if (mm) return Number(mm[1])
  return REAL_MM[kindOf(name)]
}

/**
 * On-screen size for a part, scaled by its real dimensions.
 *
 * Compressed with a cube root rather than linearly: a 500mm cable is 25x an
 * M3 bolt, and at true scale the bolt would be a single invisible pixel. This
 * keeps the ordering honest while keeping everything visible.
 */
export function scaledSize(name: string, base = 26, min = 0.55, max = 2.1): number {
  const ratio = realMm(name) / 30
  const compressed = Math.cbrt(ratio)
  return Math.round(base * Math.min(max, Math.max(min, compressed)))
}

/** Icon geometry per kind. Stroke-based so one colour drives the whole shape. */
function shape(kind: PartKind, c: string) {
  const s = { stroke: c, strokeWidth: 1.6, fill: 'none', strokeLinejoin: 'round' as const }
  const fill = { fill: c, opacity: 0.22 }
  switch (kind) {
    case 'bolt':
      return (<>
        <path d="M9 3.5 14 6v5l-5 2.5L4 11V6z" {...s} /><path d="M9 3.5 14 6v5l-5 2.5L4 11V6z" {...fill} />
        <rect x="7.6" y="13" width="2.8" height="7.5" {...s} />
        <path d="M7.6 15.5h2.8M7.6 17.5h2.8M7.6 19.5h2.8" stroke={c} strokeWidth="1" />
      </>)
    case 'nut':
      return (<>
        <path d="M12 3.5 19 7.5v9l-7 4-7-4v-9z" {...s} /><path d="M12 3.5 19 7.5v9l-7 4-7-4v-9z" {...fill} />
        <circle cx="12" cy="12" r="3.6" {...s} />
      </>)
    case 'washer':
      return (<><circle cx="12" cy="12" r="8" {...s} /><circle cx="12" cy="12" r="8" {...fill} /><circle cx="12" cy="12" r="3.4" {...s} /></>)
    case 'screw':
      return (<>
        <path d="M8 3h8l-1.5 4h-5z" {...s} /><path d="M8 3h8l-1.5 4h-5z" {...fill} />
        <path d="M10 7h4l-2 13z" {...s} />
        <path d="M10.2 10h3.6M10.6 13h2.8M11 16h2" stroke={c} strokeWidth="1" />
      </>)
    case 'nail':
      return (<><ellipse cx="12" cy="4.5" rx="5" ry="1.8" {...s} /><path d="M10.6 5.5 12 20l1.4-14.5z" {...s} /></>)
    case 'wire':
      return <path d="M3 16c3 0 3-8 6-8s3 8 6 8 3-8 6-8" {...s} strokeWidth="2.2" strokeLinecap="round" />
    case 'resistor':
      return (<><path d="M2 12h4l1.5-4 3 8 3-8 1.5 4h4" {...s} strokeWidth="1.8" strokeLinecap="round" /></>)
    case 'led':
      return (<>
        <path d="M8 13V8a4 4 0 0 1 8 0v5z" {...s} /><path d="M8 13V8a4 4 0 0 1 8 0v5z" {...fill} />
        <path d="M9.5 13v6M14.5 13v8" {...s} />
        <path d="M18 5l2.5-2M19 9h3" stroke={c} strokeWidth="1.2" strokeLinecap="round" />
      </>)
    case 'battery':
      return (<>
        <rect x="3" y="7" width="16" height="10" rx="1.6" {...s} />
        <rect x="5" y="9" width="8" height="6" {...fill} />
        <path d="M19 10.5h2v3h-2z" {...s} />
      </>)
    case 'switch':
      return (<>
        <rect x="3" y="8" width="18" height="8" rx="4" {...s} />
        <circle cx="8.5" cy="12" r="2.6" {...s} /><circle cx="8.5" cy="12" r="2.6" {...fill} />
      </>)
    case 'pcb':
      return (<>
        <rect x="3.5" y="4.5" width="17" height="15" rx="1.5" {...s} />
        <rect x="8" y="9" width="8" height="6" {...s} /><rect x="8" y="9" width="8" height="6" {...fill} />
        <path d="M3.5 8h3M3.5 12h3M3.5 16h3M17.5 8h3M17.5 12h3M17.5 16h3" stroke={c} strokeWidth="1.1" />
      </>)
    case 'sensor':
      return (<>
        <rect x="5" y="8" width="14" height="9" rx="1.4" {...s} />
        <circle cx="12" cy="12.5" r="2.6" {...s} /><circle cx="12" cy="12.5" r="2.6" {...fill} />
        <path d="M8 17v3M16 17v3" {...s} />
      </>)
    case 'motor':
      return (<>
        <rect x="4" y="6" width="12" height="12" rx="1.6" {...s} />
        <rect x="4" y="6" width="12" height="12" rx="1.6" {...fill} />
        <circle cx="10" cy="12" r="3" {...s} /><path d="M16 12h5" {...s} strokeWidth="2.4" />
      </>)
    case 'bearing':
      return (<>
        <circle cx="12" cy="12" r="8.5" {...s} /><circle cx="12" cy="12" r="4" {...s} />
        <circle cx="12" cy="5.6" r="1.3" {...fill} /><circle cx="12" cy="18.4" r="1.3" {...fill} />
        <circle cx="5.6" cy="12" r="1.3" {...fill} /><circle cx="18.4" cy="12" r="1.3" {...fill} />
      </>)
    case 'gear':
      return (<>
        <circle cx="12" cy="12" r="6" {...s} /><circle cx="12" cy="12" r="2.4" {...s} />
        <path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.2 5.2l2.1 2.1M16.7 16.7l2.1 2.1M18.8 5.2l-2.1 2.1M7.3 16.7l-2.1 2.1" {...s} strokeWidth="2" strokeLinecap="round" />
      </>)
    case 'spring':
      return <path d="M7 4h10M7 4c0 2 10 2 10 4s-10 2-10 4 10 2 10 4M7 20h10" {...s} strokeLinecap="round" />
    case 'rod':
      return (<><rect x="2.5" y="9.5" width="19" height="5" rx="2.5" {...s} /><rect x="2.5" y="9.5" width="19" height="5" rx="2.5" {...fill} /></>)
    case 'tube':
      return (<>
        <rect x="2.5" y="8" width="19" height="8" rx="4" {...s} />
        <ellipse cx="5.5" cy="12" rx="1.6" ry="3.4" {...s} />
      </>)
    case 'sheet':
      return (<>
        <path d="M3 7l9-3 9 3-9 3z" {...s} /><path d="M3 7l9-3 9 3-9 3z" {...fill} />
        <path d="M3 7v4l9 3 9-3V7" {...s} />
      </>)
    case 'bracket':
      return (<>
        <path d="M5 4v16h14" {...s} strokeWidth="3" strokeLinecap="round" />
        <circle cx="9.5" cy="16.5" r="1.2" {...s} /><circle cx="14" cy="16.5" r="1.2" {...s} />
      </>)
    case 'filament':
      return (<>
        <circle cx="12" cy="12" r="8.5" {...s} /><circle cx="12" cy="12" r="3" {...s} />
        <circle cx="12" cy="12" r="6" {...s} strokeWidth="1" opacity={0.6} />
        <path d="M20.5 12c0 4.7-3.8 8.5-8.5 8.5" {...s} strokeWidth="2.4" strokeLinecap="round" />
      </>)
    case 'nozzle':
      return (<>
        <path d="M8 4h8v6l-2 4h-4l-2-4z" {...s} /><path d="M8 4h8v6l-2 4h-4l-2-4z" {...fill} />
        <path d="M11 14v4M13 14v4M11.4 18h1.2v2h-1.2z" {...s} />
      </>)
    case 'belt':
      return (<>
        <path d="M4 8h16v8H4z" {...s} strokeWidth="1.4" />
        <path d="M4 8v8M7 8v8M10 8v8M13 8v8M16 8v8M19 8v8" stroke={c} strokeWidth="1" opacity={0.8} />
      </>)
    case 'pulley':
      return (<>
        <circle cx="12" cy="12" r="8" {...s} /><circle cx="12" cy="12" r="2.4" {...s} />
        <circle cx="12" cy="12" r="5.6" {...s} strokeWidth="1" opacity={0.6} />
      </>)
    case 'magnet':
      return (<>
        <path d="M6 4v9a6 6 0 0 0 12 0V4h-4v9a2 2 0 0 1-4 0V4z" {...s} />
        <path d="M6 4h4v3H6zM14 4h4v3h-4z" {...fill} />
      </>)
    case 'adhesive':
      return (<>
        <path d="M9 3h6v4l2 3v11H7V10l2-3z" {...s} />
        <path d="M7 12h10" stroke={c} strokeWidth="1.2" /><path d="M10.6 3V1.5h2.8V3" {...s} />
      </>)
    default:
      return (<>
        <rect x="4.5" y="4.5" width="15" height="15" rx="2" {...s} />
        <rect x="4.5" y="4.5" width="15" height="15" rx="2" {...fill} />
        <path d="M9 12h6M12 9v6" stroke={c} strokeWidth="1.4" strokeLinecap="round" />
      </>)
  }
}

export default function PartIcon({
  name,
  size,
  scale = true,
}: {
  name: string
  /** Base size. With `scale`, the drawn size is derived from real dimensions. */
  size?: number
  /** Off for list rows, where uniform sizing scans better. */
  scale?: boolean
}) {
  const kind = kindOf(name)
  const px = scale ? scaledSize(name, size ?? 26) : (size ?? 26)
  return (
    <svg
      width={px}
      height={px}
      viewBox="0 0 24 24"
      aria-hidden="true"
      // Glow only — no box, no plate. The silhouette is the thing.
      style={{ filter: `drop-shadow(0 0 5px ${COLOR[kind]}66)`, flexShrink: 0, overflow: 'visible' }}
    >
      {shape(kind, COLOR[kind])}
    </svg>
  )
}
