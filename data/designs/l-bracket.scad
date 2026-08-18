
// Parametric L-bracket with M3 mounting holes
length     = 40;
width      = 20;
thickness  = 4;
height     = 30;
hole_d     = 3.2;
hole_spacing = 25;
$fn = 64;

module plate(l, w, t) { cube([l, w, t]); }

difference() {
    union() {
        plate(length, width, thickness);
        rotate([0,-90,0]) translate([0,0,-thickness]) plate(height, width, thickness);
    }
    for (i = [0:1]) {
        translate([length/2 - hole_spacing/2 + i*hole_spacing, width/2, -1])
            cylinder(d=hole_d, h=thickness+2);
    }
    translate([-thickness-1, width/2, height/2])
        rotate([0,90,0]) cylinder(d=hole_d, h=thickness+2);
}
