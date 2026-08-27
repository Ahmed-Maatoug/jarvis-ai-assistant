/* What a workshop actually runs through.

   Exists so the inventory isn't an empty box on day one: tap an item and it's
   in stock with a sensible unit, rather than being typed out by hand.
   Quantities are left to you — this says what things *are*, not how many you
   have.

   Raw stock is named the way the materials knowledge names it — "aluminium
   6061-T6 sheet", not "metal sheet" — because the build review reads the
   material out of the part name. Calling a thing what it is means the bench
   knows its density, its service temperature, and what it must not be bolted
   to. Renaming these breaks that link silently. */

export interface CatalogItem {
  name: string
  unit: string
  category: string
  hint?: string
}

/* Screws in the sizes a metric workshop keeps, rather than every size that
   exists. Generated because forty hand-written lines of the same shape is
   forty chances to fat-finger one. */
const screwSizes: [string, number[]][] = [
  ['M2', [6, 8, 10, 12, 16]],
  ['M2.5', [6, 8, 10, 12, 16, 20]],
  ['M3', [6, 8, 10, 12, 16, 20, 25, 30]],
  ['M4', [8, 10, 12, 16, 20, 25, 30, 40]],
  ['M5', [10, 12, 16, 20, 25, 30, 40]],
  ['M6', [12, 16, 20, 25, 30, 40, 50]],
  ['M8', [16, 20, 25, 30, 40, 50]],
]

const screws: CatalogItem[] = screwSizes.flatMap(([size, lengths]) =>
  lengths.map((mm) => ({
    name: `${size}×${mm} socket cap screw`,
    unit: 'pcs',
    category: 'fasteners',
    hint: 'stainless or black oxide',
  })),
)

const nutsAndWashers: CatalogItem[] = ['M2', 'M2.5', 'M3', 'M4', 'M5', 'M6', 'M8'].flatMap(
  (size) => [
    { name: `${size} hex nut`, unit: 'pcs', category: 'fasteners' },
    { name: `${size} nyloc nut`, unit: 'pcs', category: 'fasteners', hint: 'resists vibration' },
    { name: `${size} washer`, unit: 'pcs', category: 'fasteners' },
    {
      name: `${size} heat-set insert`,
      unit: 'pcs',
      category: 'fasteners',
      hint: 'melts into a print for a real thread',
    },
  ],
)

export const CATALOG: Record<string, CatalogItem[]> = {
  Printing: [
    { name: 'PLA filament', unit: 'g', category: 'printed', hint: 'easiest, softens in a hot car' },
    { name: 'PETG filament', unit: 'g', category: 'printed', hint: 'tougher, outdoor-safe' },
    { name: 'ABS filament', unit: 'g', category: 'printed', hint: 'tough, warps, needs an enclosure' },
    { name: 'ASA filament', unit: 'g', category: 'printed', hint: 'ABS that survives sunlight' },
    { name: 'TPU 95A filament', unit: 'g', category: 'printed', hint: 'flexible, print it slowly' },
    { name: 'nylon PA12 filament', unit: 'g', category: 'printed', hint: 'gears; dry before use' },
    { name: 'polycarbonate filament', unit: 'g', category: 'printed', hint: 'nearly unbreakable' },
    { name: 'PC-ABS blend filament', unit: 'g', category: 'printed' },
    { name: 'HIPS filament', unit: 'g', category: 'printed', hint: 'dissolves in limonene' },
    { name: 'PEEK filament', unit: 'g', category: 'printed', hint: 'needs a 400°C hotend' },
    { name: 'carbon-filled nylon filament', unit: 'g', category: 'printed', hint: 'abrasive — hardened nozzle' },
    { name: 'standard resin', unit: 'ml', category: 'printed', hint: 'brittle; gloves, always' },
    { name: 'tough resin', unit: 'ml', category: 'printed' },
    { name: 'flexible resin', unit: 'ml', category: 'printed' },
    { name: 'castable resin', unit: 'ml', category: 'printed', hint: 'burns out for metal casting' },
    { name: 'isopropyl alcohol', unit: 'ml', category: 'consumable', hint: 'resin washing, bed cleaning' },
    { name: 'brass nozzle 0.4mm', unit: 'pcs', category: 'consumable' },
    { name: 'hardened steel nozzle 0.4mm', unit: 'pcs', category: 'consumable', hint: 'for filled filaments' },
    { name: 'PTFE bowden tube', unit: 'mm', category: 'consumable' },
    { name: 'PEI build sheet', unit: 'pcs', category: 'consumable' },
  ],

  'Metal stock': [
    { name: 'aluminium 6061-T6 sheet', unit: 'mm', category: 'metal', hint: 'the workshop aluminium' },
    { name: 'aluminium 6061-T6 bar', unit: 'mm', category: 'metal' },
    { name: 'aluminium 6063-T5 extrusion', unit: 'mm', category: 'metal', hint: '2020 profile' },
    { name: 'aluminium 5052-H32 sheet', unit: 'mm', category: 'metal', hint: 'bends without cracking' },
    { name: 'aluminium 7075-T6 plate', unit: 'mm', category: 'metal', hint: 'strong, do not weld' },
    { name: 'steel 1018 mild bar', unit: 'mm', category: 'metal' },
    { name: 'steel A36 structural angle', unit: 'mm', category: 'metal' },
    { name: 'steel 4140 alloy round', unit: 'mm', category: 'metal', hint: 'shafts and gears' },
    { name: 'steel 304 stainless sheet', unit: 'mm', category: 'metal', hint: 'kitchen and outdoor' },
    { name: 'steel 316 stainless sheet', unit: 'mm', category: 'metal', hint: 'marine grade' },
    { name: 'steel O1 tool flat', unit: 'mm', category: 'metal', hint: 'knives, punches' },
    { name: 'spring steel 1095 strip', unit: 'mm', category: 'metal' },
    { name: 'brass C360 round', unit: 'mm', category: 'metal', hint: 'cuts like butter' },
    { name: 'copper C110 sheet', unit: 'mm', category: 'metal' },
    { name: 'bronze phosphor bushing stock', unit: 'mm', category: 'metal' },
    { name: 'titanium grade 2 sheet', unit: 'mm', category: 'metal' },
    { name: 'cast iron grey plate', unit: 'mm', category: 'metal', hint: 'damps vibration' },
  ],

  'Plastic & sheet': [
    { name: 'PMMA acrylic sheet', unit: 'mm', category: 'plastic', hint: 'laser cuts, cracks if stressed' },
    { name: 'polycarbonate sheet', unit: 'mm', category: 'plastic', hint: 'does not shatter' },
    { name: 'POM delrin rod', unit: 'mm', category: 'plastic', hint: 'best machining plastic' },
    { name: 'acetal copolymer sheet', unit: 'mm', category: 'plastic' },
    { name: 'HDPE sheet', unit: 'mm', category: 'plastic', hint: 'nothing glues it' },
    { name: 'UHMWPE strip', unit: 'mm', category: 'plastic', hint: 'wear strips, chain guides' },
    { name: 'PTFE teflon rod', unit: 'mm', category: 'plastic', hint: 'nothing sticks to it' },
    { name: 'PVC rigid sheet', unit: 'mm', category: 'plastic' },
    { name: 'polypropylene sheet', unit: 'mm', category: 'plastic', hint: 'living hinges' },
    { name: 'PVDF sheet', unit: 'mm', category: 'plastic', hint: 'chemical resistant' },
    { name: 'FR4 fibreglass board', unit: 'mm', category: 'plastic', hint: 'cut it wet' },
    { name: 'carbon fibre epoxy plate', unit: 'mm', category: 'composite', hint: 'splinters conduct' },
    { name: 'glass fibre epoxy plate', unit: 'mm', category: 'composite' },
    { name: 'silicone rubber sheet', unit: 'mm', category: 'rubber' },
    { name: 'nitrile rubber sheet', unit: 'mm', category: 'rubber', hint: 'oil resistant' },
    { name: 'EPDM rubber strip', unit: 'mm', category: 'rubber', hint: 'weather seals' },
    { name: 'cork sheet', unit: 'mm', category: 'natural', hint: 'gaskets and grip' },
  ],

  Wood: [
    { name: 'birch plywood sheet', unit: 'mm', category: 'wood', hint: 'strong both ways, laser cuts' },
    { name: 'pine softwood board', unit: 'mm', category: 'wood' },
    { name: 'oak hardwood board', unit: 'mm', category: 'wood', hint: 'pre-drill or it splits' },
    { name: 'maple hardwood board', unit: 'mm', category: 'wood' },
    { name: 'walnut hardwood board', unit: 'mm', category: 'wood' },
    { name: 'bamboo laminate panel', unit: 'mm', category: 'wood' },
    { name: 'MDF sheet', unit: 'mm', category: 'wood', hint: 'swells with any water; dust is nasty' },
    { name: 'OSB board', unit: 'mm', category: 'wood' },
    { name: 'balsa sheet', unit: 'mm', category: 'wood', hint: 'crushes under a thumbnail' },
    { name: 'dowel rod', unit: 'mm', category: 'wood' },
  ],

  Fasteners: [
    ...screws,
    ...nutsAndWashers,
    { name: 'M3 countersunk screw', unit: 'pcs', category: 'fasteners' },
    { name: 'M4 countersunk screw', unit: 'pcs', category: 'fasteners' },
    { name: 'M3 grub screw', unit: 'pcs', category: 'fasteners', hint: 'pulleys and collars' },
    { name: 'wood screw 4×30', unit: 'pcs', category: 'fasteners' },
    { name: 'self-tapping screw 3×12', unit: 'pcs', category: 'fasteners' },
    { name: 'pop rivet 3.2mm', unit: 'pcs', category: 'fasteners' },
    { name: 'dowel pin 3×16', unit: 'pcs', category: 'fasteners', hint: 'alignment, not load' },
    { name: 'circlip 8mm', unit: 'pcs', category: 'fasteners' },
    { name: 'zip tie 200mm', unit: 'pcs', category: 'fasteners' },
  ],

  'Bearings & motion': [
    { name: '608 bearing', unit: 'pcs', category: 'motion', hint: 'skate bearing, 8mm bore' },
    { name: '625 bearing', unit: 'pcs', category: 'motion' },
    { name: '6001 bearing', unit: 'pcs', category: 'motion' },
    { name: 'MR105 bearing', unit: 'pcs', category: 'motion', hint: '5mm bore, small' },
    { name: 'thrust bearing 8mm', unit: 'pcs', category: 'motion' },
    { name: 'linear rail MGN12', unit: 'mm', category: 'motion' },
    { name: 'LM8UU linear bearing', unit: 'pcs', category: 'motion' },
    { name: 'smooth rod 8mm', unit: 'mm', category: 'motion' },
    { name: 'lead screw T8', unit: 'mm', category: 'motion', hint: 'with brass nut' },
    { name: 'GT2 belt 6mm', unit: 'mm', category: 'motion' },
    { name: 'GT2 pulley 20T', unit: 'pcs', category: 'motion' },
    { name: 'compression spring', unit: 'pcs', category: 'motion' },
    { name: 'extension spring', unit: 'pcs', category: 'motion' },
    { name: 'shaft coupler 5×8', unit: 'pcs', category: 'motion' },
    { name: 'igus bushing 8mm', unit: 'pcs', category: 'motion', hint: 'quieter than a linear bearing' },
  ],

  Electronics: [
    { name: 'Raspberry Pi 5', unit: 'pcs', category: 'electronics' },
    { name: 'Raspberry Pi Pico', unit: 'pcs', category: 'electronics' },
    { name: 'ESP32 dev board', unit: 'pcs', category: 'electronics', hint: 'wifi and bluetooth' },
    { name: 'Arduino Nano', unit: 'pcs', category: 'electronics' },
    { name: 'NEMA 17 stepper motor', unit: 'pcs', category: 'electronics' },
    { name: 'A4988 stepper driver', unit: 'pcs', category: 'electronics' },
    { name: 'TMC2209 stepper driver', unit: 'pcs', category: 'electronics', hint: 'quiet' },
    { name: 'SG90 servo', unit: 'pcs', category: 'electronics' },
    { name: 'DC gearmotor 12V', unit: 'pcs', category: 'electronics' },
    { name: 'limit switch', unit: 'pcs', category: 'electronics' },
    { name: 'DS18B20 temperature sensor', unit: 'pcs', category: 'electronics' },
    { name: 'HC-SR04 ultrasonic sensor', unit: 'pcs', category: 'electronics' },
    { name: 'OLED display 128×64', unit: 'pcs', category: 'electronics' },
    { name: 'WS2812B LED strip', unit: 'mm', category: 'electronics', hint: 'addressable' },
    { name: 'relay module', unit: 'pcs', category: 'electronics' },
    { name: 'buck converter', unit: 'pcs', category: 'electronics' },
    { name: '18650 cell', unit: 'pcs', category: 'electronics', hint: 'never puncture or short' },
    { name: 'LiPo battery 3S', unit: 'pcs', category: 'electronics', hint: 'store at storage charge' },
    { name: 'silicone wire 22AWG', unit: 'mm', category: 'electronics' },
    { name: 'JST-XH connector', unit: 'pcs', category: 'electronics' },
    { name: 'Dupont jumper', unit: 'pcs', category: 'electronics' },
    { name: 'heat shrink tubing', unit: 'mm', category: 'electronics' },
    { name: 'perfboard', unit: 'pcs', category: 'electronics' },
    { name: 'solder 0.8mm', unit: 'g', category: 'consumable', hint: 'lead-free needs more heat' },
    { name: 'flux paste', unit: 'g', category: 'consumable' },
  ],

  'Adhesives & finishing': [
    { name: 'cyanoacrylate glue', unit: 'ml', category: 'adhesive', hint: 'bonds skin instantly too' },
    { name: 'two-part epoxy', unit: 'ml', category: 'adhesive', hint: 'bonds almost anything' },
    { name: 'polyurethane glue', unit: 'ml', category: 'adhesive', hint: 'foams as it cures' },
    { name: 'PVA wood glue', unit: 'ml', category: 'adhesive' },
    { name: 'contact adhesive', unit: 'ml', category: 'adhesive', hint: 'for rubber and laminate' },
    { name: 'silicone sealant', unit: 'ml', category: 'adhesive', hint: 'the only thing that sticks to silicone' },
    { name: 'threadlocker blue', unit: 'ml', category: 'adhesive', hint: 'removable' },
    { name: 'acetone', unit: 'ml', category: 'consumable', hint: 'ABS welding; flammable' },
    { name: 'sandpaper 120 grit', unit: 'pcs', category: 'abrasive' },
    { name: 'sandpaper 400 grit', unit: 'pcs', category: 'abrasive' },
    { name: 'sandpaper 1000 grit', unit: 'pcs', category: 'abrasive' },
    { name: 'wet-and-dry paper 2000 grit', unit: 'pcs', category: 'abrasive' },
    { name: 'cutting fluid', unit: 'ml', category: 'consumable' },
    { name: 'spray primer', unit: 'ml', category: 'finish' },
    { name: 'spray paint', unit: 'ml', category: 'finish' },
    { name: 'clear coat', unit: 'ml', category: 'finish' },
    { name: 'danish oil', unit: 'ml', category: 'finish', hint: 'oily rags can self-ignite' },
    { name: 'masking tape', unit: 'mm', category: 'consumable' },
  ],

  'Tools & consumables': [
    { name: 'HSS drill bit set', unit: 'pcs', category: 'tool' },
    { name: 'cobalt drill bit 3mm', unit: 'pcs', category: 'tool', hint: 'for stainless' },
    { name: 'M3 tap', unit: 'pcs', category: 'tool' },
    { name: 'M4 tap', unit: 'pcs', category: 'tool' },
    { name: 'countersink bit', unit: 'pcs', category: 'tool' },
    { name: 'end mill 6mm', unit: 'pcs', category: 'tool' },
    { name: 'hacksaw blade', unit: 'pcs', category: 'tool' },
    { name: 'scalpel blade #11', unit: 'pcs', category: 'tool' },
    { name: 'deburring blade', unit: 'pcs', category: 'tool' },
    { name: 'nitrile gloves', unit: 'pcs', category: 'safety', hint: 'examination grade, not chemical' },
    { name: 'safety goggles', unit: 'pcs', category: 'safety' },
    { name: 'P2 dust mask', unit: 'pcs', category: 'safety', hint: 'for MDF and composite dust' },
    { name: 'lint-free cloth', unit: 'pcs', category: 'consumable' },
  ],
}
