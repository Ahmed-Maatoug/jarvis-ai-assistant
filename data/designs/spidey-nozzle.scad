
$fn = 64;
base_d = 9; base_l = 10; tip_d = 4.5; tip_l = 14; bore_d = 1.8;

difference() {
  union() {
    cylinder(h = base_l, d = base_d, center = false);
    translate([0, 0, base_l]) cylinder(h = tip_l, d1 = base_d, d2 = tip_d, center = false);
  }
  // The fluid channel, all the way through.
  cylinder(h = base_l + tip_l + 1, d = bore_d, center = false);
}
