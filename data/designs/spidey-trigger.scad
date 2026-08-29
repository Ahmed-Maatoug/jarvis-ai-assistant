
$fn = 64;
pad_l = 26; pad_w = 16; pad_t = 4; stem_l = 14; stem_d = 5;

union() {
  // Dished pad, so two fingertips sit in it.
  difference() {
    hull() {
      for (x = [-pad_l/2 + 5, pad_l/2 - 5])
        translate([x, 0, 0]) cylinder(h = pad_t, d = pad_w, center = true);
    }
    translate([0, 0, pad_t/2 + 5]) scale([1.6, 1, 1]) sphere(d = 12);
  }
  // Stem back up to the housing.
  translate([0, 0, -stem_l]) cylinder(h = stem_l, d = stem_d, center = false);
}
