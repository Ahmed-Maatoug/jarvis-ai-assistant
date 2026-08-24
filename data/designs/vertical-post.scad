
// Vertical Post with foot flange
// 20x20mm post, 80mm tall, 40x40mm foot flange

post_w   = 20;
post_h   = 80;
flange_w = 40;
flange_t = 4;
hole_d   = 3.2;
$fn      = 64;

// Foot flange
difference() {
    cube([flange_w, flange_w, flange_t]);
    // Bolt holes
    for (x = [8, flange_w-8])
        for (y = [8, flange_w-8])
            translate([x, y, -1])
                cylinder(d=hole_d, h=flange_t+2);
}

// Post
translate([(flange_w - post_w)/2, (flange_w - post_w)/2, flange_t])
    cube([post_w, post_w, post_h]);
