// Bunnycam fixed-position mount for DFRobot DFR1154 ESP32-S3 AI Camera V1.1.
// Print one per camera. Adjust tilt_deg and regenerate before printing if needed.

$fn = 48;
part = "mount";             // Set to "fit_test" to print the small PCB hole-pattern check first.

// PCB dimensions are 42 x 42 mm with a 35 mm mounting-hole pattern.
board_size = 42;
hole_pitch = 35;
tilt_deg = 25;              // Camera points down by this many degrees from vertical.

wall_width = 70;
wall_height = 90;
wall_thickness = 4;
carrier_size = 54;
carrier_thickness = 7;
carrier_center_z = 34;
standoff_d = 7;
standoff_h = 3.2;
pcb_screw_pilot_d = 1.7;    // For M2 self-tapping screws through the PCB mounting holes.
wall_screw_d = 4.5;         // Clearance for M4 wall screws.
zip_tie_slot_d = 5.2;
zip_tie_slot_length = 18;
cable_notch_width = 20;
cable_notch_depth = 14;
fit_test_hole_d = 2.8;

module slot_y(x, y, d, length, h) {
    hull() {
        translate([x, y-(length-d)/2, -1]) cylinder(d=d, h=h+2);
        translate([x, y+(length-d)/2, -1]) cylinder(d=d, h=h+2);
    }
}

module wall_plate() {
    difference() {
        translate([-wall_width/2, -wall_height/2, 0])
            cube([wall_width, wall_height, wall_thickness]);

        for (x=[-18,18], y=[-37,37])
            translate([x,y,-1]) cylinder(d=wall_screw_d, h=wall_thickness+2);

        for (x=[-14,14])
            slot_y(x, 0, zip_tie_slot_d, zip_tie_slot_length, wall_thickness);
    }
}

module carrier_plate() {
    difference() {
        union() {
            difference() {
                translate([-carrier_size/2, -carrier_size/2, 0])
                    cube([carrier_size, carrier_size, carrier_thickness]);

                // Relief for components on the back of the PCB. The corner lands remain solid.
                translate([-17,-17,1.8]) cube([34,34,carrier_thickness]);

                // Wide exits on all four edges keep USB-C, microSD, buttons and headers accessible.
                translate([ carrier_size/2-cable_notch_depth/2, -cable_notch_width/2, -1])
                    cube([cable_notch_depth, cable_notch_width, carrier_thickness+2]);
                translate([-carrier_size/2-cable_notch_depth/2, -cable_notch_width/2, -1])
                    cube([cable_notch_depth, cable_notch_width, carrier_thickness+2]);
                translate([-cable_notch_width/2,  carrier_size/2-cable_notch_depth/2, -1])
                    cube([cable_notch_width, cable_notch_depth, carrier_thickness+2]);
                translate([-cable_notch_width/2, -carrier_size/2-cable_notch_depth/2, -1])
                    cube([cable_notch_width, cable_notch_depth, carrier_thickness+2]);
            }

            // PCB mounting bosses: screws enter from the camera side into these pilots.
            for (x=[-hole_pitch/2,hole_pitch/2], y=[-hole_pitch/2,hole_pitch/2])
                translate([x,y,carrier_thickness]) cylinder(d=standoff_d, h=standoff_h);
        }

        for (x=[-hole_pitch/2,hole_pitch/2], y=[-hole_pitch/2,hole_pitch/2])
            translate([x,y,2.2])
                cylinder(d=pcb_screw_pilot_d, h=carrier_thickness+standoff_h-2.0);
    }
}

module side_gusset(x) {
    // Hull joins the wall plate to the angled carrier without crossing the camera view.
    hull() {
        translate([x-2,-38,0.5]) cube([4,76,3]);
        translate([x-2,0,carrier_center_z])
            rotate([tilt_deg,0,0]) translate([0,-carrier_size/2,0])
                cube([4,carrier_size,3]);
    }
}

module mount() {
    union() {
        wall_plate();
        for (x=[-28,28]) side_gusset(x);
        translate([0,0,carrier_center_z])
            rotate([tilt_deg,0,0]) carrier_plate();
    }
}

module pcb_fit_test() {
    difference() {
        translate([-board_size/2,-board_size/2,0]) cube([board_size,board_size,1.2]);
        for (x=[-hole_pitch/2,hole_pitch/2], y=[-hole_pitch/2,hole_pitch/2])
            translate([x,y,-1]) cylinder(d=fit_test_hole_d,h=3.2);
    }
}

if (part == "fit_test") pcb_fit_test();
else mount();
