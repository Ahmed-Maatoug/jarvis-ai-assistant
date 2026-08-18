
// ─────────────────────────────────────────
//  Simple Phone Stand
//  Width  : 70 mm
//  Angle  : 60 ° from horizontal
// ─────────────────────────────────────────

// ── Parameters ──
width    = 70;   // mm  stand width
t        = 4;    // mm  wall thickness
base_d   = 65;   // mm  base depth (front to back)
angle    = 60;   // °   phone angle from horizontal
sup_len  = 110;  // mm  back support length
lip_h    = 14;   // mm  front lip height
lip_d    = 6;    // mm  front lip depth
$fn      = 64;

tilt = 90 - angle;  // 30° lean from vertical

// ── Base plate ──
cube([width, base_d, t]);

// ── Front lip — cradles phone bottom ──
translate([0, 0, t])
  cube([width, lip_d, lip_h]);

// ── Back support — leans backward at 60° from horizontal ──
translate([0, base_d, t])
  rotate([tilt, 0, 0])
  cube([width, t, sup_len]);
