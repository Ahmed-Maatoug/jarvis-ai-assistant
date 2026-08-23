
$fn = 64;
plate_x = 60; plate_y = 40; plate_t = 6; hole_d = 5;
difference() {
  cube([plate_x, plate_y, plate_t]);
  translate([15, 20, -1]) cylinder(d = hole_d, h = plate_t + 2);
  translate([45, 20, -1]) cylinder(d = hole_d, h = plate_t + 2);
}
