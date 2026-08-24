
// Base Plate
// 100 x 80 mm, 4mm thick, M3 corner holes

width    = 100;
depth    = 80;
thick    = 4;
hole_d   = 3.2;   // M3 clearance
margin   = 8;
$fn      = 64;

difference() {
    cube([width, depth, thick]);
    // Corner holes
    for (x = [margin, width - margin])
        for (y = [margin, depth - margin])
            translate([x, y, -1])
                cylinder(d=hole_d, h=thick+2);
}
