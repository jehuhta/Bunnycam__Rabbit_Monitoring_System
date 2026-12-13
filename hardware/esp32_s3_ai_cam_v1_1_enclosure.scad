// Bunnycam closed enclosure for DFRobot DFR1154 ESP32-S3 AI Camera V1.1
// Units: mm. Export each part with -D 'part="rear"' / "cover" / "fit_test".
$fn = 64;
part = "rear";

board = 42;
hole_pitch = 35;
tilt_deg = 25;              // fixed downward pitch from vertical
outer = 60;
rear_thickness = 2.4;
wall = 2.4;
body_height = 18;
inner = outer - 2*wall;
board_floor = 12.8;         // keeps the wide-angle lens close to the cover aperture
boss_d = 6.5;
board_screw_d = 2.0;
cover_thickness = 2.4;
cover_lip = 1.4;
cover_screw_d = 2.8;
mount_w = 76;
mount_h = 94;

module rounded_box(x,y,z,r=3) {
    hull() for (a=[-1,1], b=[-1,1])
        translate([a*(x/2-r),b*(y/2-r),0]) cylinder(h=z,r=r,center=true);
}

module case_shell() {
    difference() {
        union() {
            translate([0,0,(rear_thickness+body_height)/2])
                rounded_box(outer,outer,rear_thickness+body_height,3);
            // Wider rear flange is the wall-facing mounting plate.
            translate([0,0,rear_thickness/2])
                rounded_box(mount_w,mount_h,rear_thickness,3);
        }
        translate([0,0,rear_thickness + body_height/2])
            rounded_box(inner,inner,body_height+0.2,1.5);
        // Connector and card access windows on each side.
        for (a=[-1,1]) {
            translate([a*(outer/2-wall/2),0,11]) cube([wall+1,24,10],center=true);
            translate([0,a*(outer/2-wall/2),11]) cube([24,wall+1,10],center=true);
        }
        // Wall fasteners and tie slots in the rear mounting flange.
        for (x=[-23,23], y=[-35,35])
            translate([x,y,-1]) cylinder(h=rear_thickness+2,d=4.5);
        for (x=[-15,15])
            translate([x,0,-1]) hull() {
                translate([0,-5,0]) cylinder(h=rear_thickness+2,d=5);
                translate([0,5,0]) cylinder(h=rear_thickness+2,d=5);
            }
    }
}

module board_bosses() {
    for (x=[-hole_pitch/2,hole_pitch/2], y=[-hole_pitch/2,hole_pitch/2])
        difference() {
            translate([x,y,rear_thickness + board_floor/2])
                cylinder(h=board_floor,d=boss_d,center=true);
            translate([x,y,rear_thickness-0.1])
                cylinder(h=board_floor+0.2,d=board_screw_d);
        }
}

module cover_bosses() {
    for (x=[-25,25], y=[-25,25])
        difference() {
            translate([x,y,rear_thickness+body_height-3.0])
                cylinder(h=6,d=7,center=true);
            translate([x,y,rear_thickness+body_height-6.1])
                cylinder(h=6.2,d=2.2);
        }
}

module rear() {
    union() {
        case_shell();
        board_bosses();
        cover_bosses();
    }
}

module cover() {
    difference() {
        union() {
            translate([0,0,cover_thickness/2]) rounded_box(outer,outer,cover_thickness,3);
            // Locating lip nests inside the case opening.
            translate([0,0,-cover_lip/2]) difference() {
                rounded_box(inner-0.35,inner-0.35,cover_lip,1.2);
                rounded_box(inner-2*wall,inner-2*wall,cover_lip+0.2,1);
            }
        }
        // Wide tapered camera opening to reduce clipping of the wide-angle lens.
        translate([0,0,-cover_lip-0.1]) cylinder(h=cover_thickness+cover_lip+0.2,d1=23,d2=34);
        for (x=[-25,25], y=[-25,25])
            translate([x,y,-cover_lip-0.1]) cylinder(h=cover_thickness+cover_lip+0.2,d=cover_screw_d);
    }
}

module fit_test() {
    difference() {
        cube([board+4,board+4,1.6],center=true);
        for (x=[-hole_pitch/2,hole_pitch/2], y=[-hole_pitch/2,hole_pitch/2])
            translate([x,y,0]) cylinder(h=2,d=2.2,center=true);
    }
}

// Render the whole enclosure at the fixed camera angle; exported parts stay flat.
if (part == "rear") rotate([tilt_deg,0,0]) rear();
else if (part == "cover") cover();
else if (part == "fit_test") fit_test();
else if (part == "preview") rotate([tilt_deg,0,0]) {
    color("dimgray") rear();
    color("silver") translate([0,0,rear_thickness+body_height-cover_thickness]) cover();
}
