
$fn = 64;
band_od = 64; band_id = 56; band_w = 26;
gap_w = 24; plat_l = 44; plat_t = 8; plat_w = 24; bolt_d = 3.4;

difference() {
  union() {
    difference() {
      cylinder(h = band_w, d = band_od, center = true);
      cylinder(h = band_w + 2, d = band_id, center = true);
    }
    // Flat platform on the back of the wrist for the housing to bolt to.
    translate([0, band_od/2 - 2, 0]) cube([plat_l, plat_t, plat_w], center = true);
  }
  // Opening on the palm side, so it clips over the wrist.
  translate([0, -band_od/2 - gap_w/2 + 7, 0])
    cube([gap_w, band_od, band_w + 2], center = true);
  // Bolt holes up through the platform.
  for (x = [-15, 15])
    translate([x, band_od/2, 0]) rotate([90, 0, 0])
      cylinder(h = 24, d = bolt_d, center = true);
}
