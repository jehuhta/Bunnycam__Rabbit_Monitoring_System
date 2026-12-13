// Bunnycam closed enclosure for DFRobot DFR1154 ESP32-S3 AI Camera V1.1
// Units: mm. Export each part with -D 'part="rear"' / "cover" / "bracket".
$fn = 64;
part = "rear";

board = 42;
hole_pitch = 35;
angle_deg = 20;             // selectable indexed angle: 0, 10, 20, 30, or 40
fixed_angle = 20;           // fixed wall bracket's downward camera angle
detent_angles = [0,10,20,30,40];
usb_side = "south";         // orient board so its USB-C port faces this side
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
pivot_z = 30;               // adjustable mount offset for clearance through full tilt range
fixed_pivot_z = 20;         // compact wall clearance for the fixed 20-degree mount
detent_r = 24;
sector_r = 29;
lock_r = 34;
ear_x = 30.0;               // extend hinge ears 0.5 mm inward toward case wall
ear_thickness = 7.5;
ear_outer_x = ear_x + ear_thickness;
hinge_clearance = 0.0;       // mating faces touch; pivot screws clamp them together
cheek_inner_x = ear_outer_x + hinge_clearance;
cheek_x = cheek_inner_x + 2;
wall_w = 96;
wall_h = 94;

module rounded_box(x,y,z,r=3) {
    hull() for (a=[-1,1], b=[-1,1])
        translate([a*(x/2-r),b*(y/2-r),0]) cylinder(h=z,r=r,center=true);
}

module case_shell() {
    difference() {
        translate([0,0,(rear_thickness+body_height)/2])
            rounded_box(outer,outer,rear_thickness+body_height,3);
        translate([0,0,rear_thickness + body_height/2])
            rounded_box(inner,inner,body_height+0.2,1.5);
        // The only side opening is the power/data USB-C port.
        if (usb_side == "south") translate([0,-(outer-wall)/2,15.2]) cube([15,wall+1,9],center=true);
        if (usb_side == "north") translate([0, (outer-wall)/2,15.2]) cube([15,wall+1,9],center=true);
        if (usb_side == "west")  translate([-(outer-wall)/2,0,15.2]) cube([wall+1,15,9],center=true);
        if (usb_side == "east")  translate([ (outer-wall)/2,0,15.2]) cube([wall+1,15,9],center=true);
    }
}

module board_bosses() {
    for (x=[-hole_pitch/2,hole_pitch/2], y=[-hole_pitch/2,hole_pitch/2])
        difference() {
            translate([x,y,rear_thickness + (board_floor-0.3)/2])
                cylinder(h=board_floor+0.3,d=boss_d,center=true);
            translate([x,y,rear_thickness-0.1])
                cylinder(h=board_floor+0.2,d=board_screw_d);
        }
}

module cover_bosses() {
    for (x=[-25,25], y=[-25,25])
        difference() {
            translate([x,y,rear_thickness+body_height-3.0])
                cylinder(h=6,d=8.4,center=true);
            translate([x,y,rear_thickness+body_height-6.1])
                cylinder(h=6.2,d=2.2);
        }
}

module rear() {
    union() {
        case_shell();
        board_bosses();
        cover_bosses();
        // Indexed hinge sectors: the bracket's spring pins click into these holes.
        for (side=[-1,1]) {
            // Hinge ears sit outside the sealed case, so their pivot bores stay clear.
            difference() {
                multmatrix([[0,0,side,side*ear_x],[1,0,0,0],[0,1,0,0],[0,0,0,1]])
                linear_extrude(height=ear_thickness)
                    union() {
                    difference() {
                        polygon(points=concat([[0,0]], [for (a=[-15:2:55]) [sector_r*sin(a),sector_r*cos(a)]]));
                        circle(d=4.5);
                        for (a=concat(detent_angles,[fixed_angle]))
                            translate([detent_r*sin(a),detent_r*cos(a)]) circle(d=4.2);
                    }
                    // Unique radial key tab: the fixed bracket can only engage at fixed_angle.
                    difference() {
                        polygon(points=[
                            [22*sin(fixed_angle)-3*cos(fixed_angle),22*cos(fixed_angle)+3*sin(fixed_angle)],
                            [(lock_r+4)*sin(fixed_angle)-3*cos(fixed_angle),(lock_r+4)*cos(fixed_angle)+3*sin(fixed_angle)],
                            [(lock_r+4)*sin(fixed_angle)+3*cos(fixed_angle),(lock_r+4)*cos(fixed_angle)-3*sin(fixed_angle)],
                            [22*sin(fixed_angle)+3*cos(fixed_angle),22*cos(fixed_angle)-3*sin(fixed_angle)]
                        ]);
                        translate([lock_r*sin(fixed_angle),lock_r*cos(fixed_angle)]) circle(d=4.2);
                    }
                    }
                // Captive M4 nut pocket, open from the outside of each ear.
                translate([side*(ear_outer_x+0.1),0,0]) rotate([0,-side*90,0]) cylinder(h=3.6,d=8.2,$fn=6);
            }
            // Broad gusset overlaps the case wall and hinge ear to close the side gap.
            translate([side*31,20,16]) cube([6,14,12],center=true);
    }
}
}

module bracket(flexible=true) {
    mount_pivot_z = flexible ? pivot_z : fixed_pivot_z;
    union() {
        // Wall plate; screw holes only (the electronics case itself has no extra openings).
        difference() {
            translate([0,0,2]) rounded_box(wall_w,wall_h,4,3);
            for (x=[-23,23], y=[-35,35]) translate([x,y,-1]) cylinder(h=6,d=4.5);
        }
        // Two side cheeks support the hinge and leave the case edges clear.
        for (side=[-1,1]) {
            difference() {
                translate([side*cheek_x,0,(3.7+mount_pivot_z+38)/2]) cube([4,72,mount_pivot_z+34.3],center=true);
                translate([side*cheek_x,0,mount_pivot_z]) rotate([0,90,0]) cylinder(h=6,d=4.5,center=true);
                if (flexible)
                    // Clearance slot leaves the adjustable detent beam free to flex.
                    translate([side*cheek_x,-3.8,mount_pivot_z+detent_r]) cube([4.2,15.2,4.0],center=true);
            }
            if (flexible) {
                // Compliant cantilever and rounded pin form the snap detent.
                translate([side*(cheek_inner_x+0.8),-3.5,mount_pivot_z+detent_r]) cube([1.6,15,3.2],center=true);
                translate([side*(cheek_inner_x+1.2),5.3,mount_pivot_z+detent_r]) cube([3.2,3,4],center=true);
                translate([side*(cheek_inner_x-0.2),0,mount_pivot_z+detent_r]) rotate([0,-side*90,0])
                    cylinder(h=4.2,d=3.6,center=false);
            } else {
                // Rigid pins and the unique case tab lock the chosen fixed angle.
                translate([side*(cheek_inner_x-0.2),0,mount_pivot_z+detent_r]) rotate([0,-side*90,0])
                    cylinder(h=4.2,d=3.9,center=false);
                translate([side*(cheek_inner_x-0.2),0,mount_pivot_z+lock_r]) rotate([0,-side*90,0])
                    cylinder(h=4.2,d=3.9,center=false);
            }
        }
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

// The wall bracket is fixed; the case clicks into indexed 10-degree positions.
if (part == "rear") rear();
else if (part == "cover") cover();
else if (part == "fit_test") fit_test();
else if (part == "bracket") bracket();
else if (part == "fixed_bracket") bracket(false);
else if (part == "preview") {
    color("dimgray") bracket();
    color("gray") translate([0,0,pivot_z]) rotate([angle_deg,0,0]) rear();
    color("silver") translate([0,0,pivot_z]) rotate([angle_deg,0,0])
        translate([0,0,rear_thickness+body_height-cover_thickness]) cover();
}
else if (part == "fixed_preview") {
    color("dimgray") bracket(false);
    color("gray") translate([0,0,fixed_pivot_z]) rotate([fixed_angle,0,0]) rear();
    color("silver") translate([0,0,fixed_pivot_z]) rotate([fixed_angle,0,0])
        translate([0,0,rear_thickness+body_height-cover_thickness]) cover();
}
