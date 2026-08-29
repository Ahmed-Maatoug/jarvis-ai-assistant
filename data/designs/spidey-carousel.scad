
$fn = 64;
drum_d = 18.5; drum_l = 20; cart_d = 6.5; cart_ring = 5.4; axle_d = 4;

difference() {
  union() {
    cylinder(h = drum_l, d = drum_d, center = true);
    // Axle stubs at both ends, riding in the housing bore.
    for (s = [-1, 1])
      translate([0, 0, s * (drum_l/2 + 3)])
        cylinder(h = 6, d = axle_d, center = true);
  }
  // Four fluid cartridges around the axis.
  for (a = [0 : 90 : 359])
    rotate([0, 0, a]) translate([cart_ring, 0, 0])
      cylinder(h = drum_l + 2, d = cart_d, center = true);
  // Indexing notch, so it clicks round one cartridge at a time.
  translate([0, drum_d/2, 0]) cube([2, 3, drum_l + 2], center = true);
}
