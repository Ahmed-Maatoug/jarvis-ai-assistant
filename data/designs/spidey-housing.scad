
$fn = 64;
h_l = 44; h_w = 24; h_h = 18; bore_d = 19; bolt_d = 3.4; noz_d = 9;

difference() {
  // Rounded slab, so it reads as a device rather than a brick.
  hull() {
    for (x = [-h_l/2 + 5, h_l/2 - 5])
      for (z = [-h_h/2 + 5, h_h/2 - 5])
        translate([x, 0, z]) rotate([90, 0, 0])
          cylinder(h = h_w, d = 10, center = true);
  }
  // Transverse bore for the cartridge carousel.
  rotate([0, 90, 0]) cylinder(h = h_l + 2, d = bore_d, center = true);
  // Spinneret port out of the front face.
  translate([0, -h_w/2 - 1, -2]) rotate([-90, 0, 0])
    cylinder(h = 12, d = noz_d, center = false);
  // Bolt holes down into the cuff platform.
  for (x = [-15, 15])
    translate([x, 0, -h_h/2 - 1]) cylinder(h = 12, d = bolt_d, center = false);
  // Window so the cartridges are visible, which is most of the look.
  translate([0, h_w/2 - 1, 3]) cube([26, 6, 8], center = true);
  // Socket for the trigger stem, on the palm side.
  translate([0, 0, h_h/2 - 3]) rotate([0, 0, 0]) cylinder(h = 8, d = 5.2, center = false);
}
