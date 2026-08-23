
$fn = 64;
pin_d = 5; pin_len = 12; head_d = 12; head_t = 4;
cylinder(d = head_d, h = head_t);
translate([0, 0, head_t]) cylinder(d = pin_d, h = pin_len);
