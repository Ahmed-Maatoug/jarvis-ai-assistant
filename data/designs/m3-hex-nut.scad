// M3 hex nut
difference() {
  cylinder(h=2.4, d=6.35, $fn=6);
  translate([0,0,-1]) cylinder(h=4.4, d=3.0, $fn=32);
}
