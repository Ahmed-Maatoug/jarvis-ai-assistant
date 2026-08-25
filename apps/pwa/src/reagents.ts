/* A starter shelf of reagents, and what they actually look like.

   Exists so the chemical inventory isn't an empty box on day one: tap an item
   and it's on the shelf with a sensible unit and concentration, rather than
   being typed out by hand. Quantities are left to you — this says what things
   *are*, not how much you have.

   Colours are the real ones. Copper sulfate solution is that blue, permanganate
   is that violet, ferric chloride is that brown. Getting them right matters
   more than it sounds: the bench renders liquid in these colours, so a
   formulation that looks wrong on screen is a formulation you'll question. */

export interface Reagent {
  name: string
  formula?: string
  unit: string
  concentration?: string
  hazard: string
  colour: string
  category: string
}

export const REAGENTS: Reagent[] = [
  // --- vividly coloured solutions, the ones that make a bench look like one
  { name: 'copper(II) sulfate', formula: 'CuSO4', unit: 'ml', concentration: '0.5M', hazard: 'toxic', colour: '#1f7fd4', category: 'solutions' },
  { name: 'potassium permanganate', formula: 'KMnO4', unit: 'ml', concentration: '0.1M', hazard: 'oxidiser', colour: '#7b2d8e', category: 'solutions' },
  { name: 'iron(III) chloride', formula: 'FeCl3', unit: 'ml', concentration: '1M', hazard: 'corrosive', colour: '#c2621d', category: 'solutions' },
  { name: 'nickel(II) sulfate', formula: 'NiSO4', unit: 'ml', concentration: '0.5M', hazard: 'toxic', colour: '#2fa86b', category: 'solutions' },
  { name: 'potassium dichromate', formula: 'K2Cr2O7', unit: 'ml', concentration: '0.1M', hazard: 'oxidiser', colour: '#e08a1e', category: 'solutions' },
  { name: 'cobalt(II) chloride', formula: 'CoCl2', unit: 'ml', concentration: '0.5M', hazard: 'toxic', colour: '#d1457a', category: 'solutions' },
  { name: 'methylene blue', unit: 'ml', concentration: '1%', hazard: 'inert', colour: '#1a3fb8', category: 'indicators' },
  { name: 'phenolphthalein', unit: 'ml', concentration: '1%', hazard: 'flammable', colour: '#e85fa8', category: 'indicators' },
  { name: 'bromothymol blue', unit: 'ml', concentration: '0.04%', hazard: 'inert', colour: '#2f9fa8', category: 'indicators' },
  { name: 'universal indicator', unit: 'ml', hazard: 'flammable', colour: '#5fa832', category: 'indicators' },

  // --- acids
  { name: 'hydrochloric acid', formula: 'HCl', unit: 'ml', concentration: '1M', hazard: 'acid', colour: '#d9e86a', category: 'acids' },
  { name: 'sulfuric acid', formula: 'H2SO4', unit: 'ml', concentration: '1M', hazard: 'acid', colour: '#c8b83a', category: 'acids' },
  { name: 'acetic acid', formula: 'CH3COOH', unit: 'ml', concentration: '5%', hazard: 'acid', colour: '#dde2a0', category: 'acids' },
  { name: 'citric acid', formula: 'C6H8O7', unit: 'g', hazard: 'acid', colour: '#e8e0b0', category: 'acids' },

  // --- bases
  { name: 'sodium hydroxide', formula: 'NaOH', unit: 'g', hazard: 'base', colour: '#8fe6c4', category: 'bases' },
  { name: 'ammonia', formula: 'NH3', unit: 'ml', concentration: '10%', hazard: 'base', colour: '#7fe0b8', category: 'bases' },
  { name: 'sodium bicarbonate', formula: 'NaHCO3', unit: 'g', hazard: 'base', colour: '#e4f2ea', category: 'bases' },

  // --- solvents
  { name: 'distilled water', formula: 'H2O', unit: 'ml', hazard: 'inert', colour: '#bfe4f0', category: 'solvents' },
  { name: 'ethanol', formula: 'C2H5OH', unit: 'ml', concentration: '96%', hazard: 'flammable', colour: '#e6f0f5', category: 'solvents' },
  { name: 'isopropyl alcohol', unit: 'ml', concentration: '99%', hazard: 'flammable', colour: '#e0eef5', category: 'solvents' },
  { name: 'acetone', formula: 'C3H6O', unit: 'ml', hazard: 'flammable', colour: '#eaf2f6', category: 'solvents' },
  { name: 'glycerol', formula: 'C3H8O3', unit: 'ml', hazard: 'inert', colour: '#f0ead8', category: 'solvents' },

  // --- oxidisers and peroxides
  { name: 'hydrogen peroxide', formula: 'H2O2', unit: 'ml', concentration: '6%', hazard: 'peroxide', colour: '#cfeef7', category: 'oxidisers' },
  { name: 'sodium hypochlorite', formula: 'NaClO', unit: 'ml', concentration: '5%', hazard: 'oxidiser', colour: '#e8f0c0', category: 'oxidisers' },

  // --- polymer and craft chemistry
  { name: 'PVA glue', unit: 'ml', hazard: 'inert', colour: '#f2f2f7', category: 'polymers' },
  { name: 'borax', formula: 'Na2B4O7', unit: 'g', hazard: 'inert', colour: '#eef4f7', category: 'polymers' },
  { name: 'sodium alginate', unit: 'g', hazard: 'inert', colour: '#e8e4cf', category: 'polymers' },
  { name: 'calcium chloride', formula: 'CaCl2', unit: 'g', hazard: 'inert', colour: '#eff3f5', category: 'polymers' },
  { name: 'cornstarch', unit: 'g', hazard: 'inert', colour: '#f5f0e2', category: 'polymers' },

  // --- salts
  { name: 'sodium chloride', formula: 'NaCl', unit: 'g', hazard: 'inert', colour: '#f0f4f6', category: 'salts' },
  { name: 'potassium nitrate', formula: 'KNO3', unit: 'g', hazard: 'oxidiser', colour: '#f2eecc', category: 'salts' },
  { name: 'magnesium sulfate', formula: 'MgSO4', unit: 'g', hazard: 'inert', colour: '#eff4f4', category: 'salts' },
]

export const CATEGORIES = [...new Set(REAGENTS.map((r) => r.category))]

const BY_NAME = new Map(REAGENTS.map((r) => [r.name.toLowerCase(), r]))

/** Hazard-class colours, matching hazards.py. Used for the class chips and
 *  bottle labels — never for the liquid, which has its own real colour. */
export const HAZARD_COLOUR: Record<string, string> = {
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

export const hazardColour = (h: string): string => HAZARD_COLOUR[h] ?? HAZARD_COLOUR.unknown

/** A stable, vivid hue for anything not in the catalogue.
 *
 *  Hashed from the name so the same substance is the same colour every time —
 *  a bottle that changes colour between sessions would be worse than a dull
 *  one. Saturation and lightness are pinned to the range real solutions
 *  occupy, so nothing comes out neon or muddy. */
function hashedColour(name: string): string {
  let hash = 0
  for (let i = 0; i < name.length; i++) hash = (hash * 31 + name.charCodeAt(i)) | 0
  const hue = Math.abs(hash) % 360
  return `hsl(${hue}, 62%, 55%)`
}

/** What the liquid actually looks like in the glass. */
export function liquidColour(name: string, hazard = 'unknown'): string {
  const known = BY_NAME.get(name.trim().toLowerCase())
  if (known) return known.colour
  // Partial match catches "copper sulfate solution" against "copper(II) sulfate".
  const lowered = name.toLowerCase()
  for (const r of REAGENTS) {
    const stem = r.name.split('(')[0].trim().toLowerCase()
    if (stem.length > 3 && lowered.includes(stem)) return r.colour
  }
  return hazard === 'unknown' ? hashedColour(name) : hashedColour(name)
}

export function findReagent(name: string): Reagent | undefined {
  return BY_NAME.get(name.trim().toLowerCase())
}
