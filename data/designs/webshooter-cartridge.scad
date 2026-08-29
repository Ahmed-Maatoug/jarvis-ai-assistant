
$fn = 64;
body_d = 22; body_len = 46; wall = 2; pin_d = 9.6; pin_len = 8;
difference() {
  cylinder(h = body_len, d = body_d, center = true);
  translate([0, 0, wall]) cylinder(h = body_len, d = body_d - 2 * wall, center = true);
}
// Pin that seats into the cuff boss.
translate([0, 0, -body_len/2 - pin_len/2 + 0.01])
  cylinder(h = pin_len, d = pin_d, center = true);
// Nozzle end.
translate([0, 0, body_len/2])
  cylinder(h = 10, d1 = body_d, d2 = 7, center = false);
