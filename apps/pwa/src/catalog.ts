/* A starter catalog of parts a 3D-printing workshop actually runs through.

   Exists so the inventory isn't an empty box on day one: tap an item and it's
   added to stock with a sensible unit, rather than being typed out by hand.
   Quantities are left to you — this is a list of what things *are*, not how
   many you have. */

export interface CatalogItem {
  name: string
  unit: string
  category: string
  hint?: string
}

export const CATALOG: Record<string, CatalogItem[]> = {
  'Printing': [
    { name: 'PLA filament', unit: 'g', category: 'printed', hint: 'general purpose, easiest' },
    { name: 'PETG filament', unit: 'g', category: 'printed', hint: 'tougher, outdoor-safe' },
    { name: 'TPU filament', unit: 'g', category: 'printed', hint: 'flexible' },
    { name: 'ABS filament', unit: 'g', category: 'printed', hint: 'heat resistant, needs enclosure' },
    { name: '0.4mm nozzle', unit: 'pcs', category: 'printed' },
    { name: '0.6mm nozzle', unit: 'pcs', category: 'printed', hint: 'faster, chunkier layers' },
    { name: 'PTFE bowden tube', unit: 'm', category: 'printed' },
    { name: 'GT2 belt', unit: 'm', category: 'printed' },
    { name: 'Build plate adhesive', unit: 'pcs', category: 'printed' },
  ],
  'Fasteners': [
    { name: 'M3 bolts', unit: 'pcs', category: 'fasteners', hint: 'the default for printed parts' },
    { name: 'M4 bolts', unit: 'pcs', category: 'fasteners' },
    { name: 'M5 bolts', unit: 'pcs', category: 'fasteners' },
    { name: 'M3 nuts', unit: 'pcs', category: 'fasteners' },
    { name: 'M3 heat-set inserts', unit: 'pcs', category: 'fasteners', hint: 'threads in plastic' },
    { name: 'M3 washers', unit: 'pcs', category: 'fasteners' },
    { name: 'Self-tapping screws', unit: 'pcs', category: 'fasteners' },
  ],
  'Motion': [
    { name: '608 bearings', unit: 'pcs', category: 'metal', hint: 'skate bearings' },
    { name: 'LM8UU linear bearings', unit: 'pcs', category: 'metal' },
    { name: '8mm smooth rod', unit: 'mm', category: 'metal' },
    { name: '2020 aluminium extrusion', unit: 'mm', category: 'metal' },
    { name: 'GT2 pulley', unit: 'pcs', category: 'metal' },
    { name: 'Compression springs', unit: 'pcs', category: 'metal' },
  ],
  'Electronics': [
    { name: 'NEMA 17 stepper motor', unit: 'pcs', category: 'electronics' },
    { name: 'SG90 servo', unit: 'pcs', category: 'electronics' },
    { name: 'Arduino Nano', unit: 'pcs', category: 'electronics' },
    { name: 'ESP32 board', unit: 'pcs', category: 'electronics', hint: 'wifi + bluetooth' },
    { name: 'Raspberry Pi', unit: 'pcs', category: 'electronics' },
    { name: '22awg wire', unit: 'm', category: 'electronics' },
    { name: 'Dupont jumper wires', unit: 'pcs', category: 'electronics' },
    { name: 'WS2812 LED strip', unit: 'm', category: 'electronics' },
    { name: 'Limit switch', unit: 'pcs', category: 'electronics' },
    { name: '18650 battery', unit: 'pcs', category: 'electronics' },
    { name: 'Resistors', unit: 'pcs', category: 'electronics' },
    { name: 'Thermistor', unit: 'pcs', category: 'electronics' },
  ],
  'Materials': [
    { name: 'Plywood sheet', unit: 'sheets', category: 'wood' },
    { name: 'Acrylic sheet', unit: 'sheets', category: 'wood' },
    { name: 'Aluminium sheet', unit: 'sheets', category: 'metal' },
    { name: 'Neodymium magnets', unit: 'pcs', category: 'general' },
    { name: 'Super glue', unit: 'pcs', category: 'general' },
    { name: 'Epoxy', unit: 'pcs', category: 'general' },
    { name: 'Double-sided tape', unit: 'm', category: 'general' },
  ],
}
