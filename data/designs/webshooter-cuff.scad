
$fn = 64;
cuff_len = 70; outer_d = 62; wall = 3; hole_d = 4.2; hole_span = 40;
difference() {
  // Half-shell that wraps the forearm.
  difference() {
    cylinder(h = cuff_len, d = outer_d, center = true);
    cylinder(h = cuff_len + 1, d = outer_d - 2 * wall, center = true);
    translate([-outer_d, -outer_d, -cuff_len/2 - 1])
      cube([outer_d, outer_d * 2, cuff_len + 2]);
  }
  // Strap holes through the flat face.
  for (y = [-hole_span/2, hole_span/2])
    translate([0, y, 0]) rotate([0, 90, 0])
      cylinder(h = outer_d + 2, d = hole_d, center = true);
}
// Mounting boss the cartridge pins into.
translate([0, 0, 0]) rotate([0, 90, 0])
  cylinder(h = outer_d/2 + 4, d = 10, center = false);
