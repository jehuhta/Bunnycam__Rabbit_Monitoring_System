# Bunnycam ESP32 camera mount

`esp32_s3_ai_cam_v1_1_wall_mount.scad` is a first printable fixed-position mount for the DFRobot DFR1154 ESP32-S3 AI Camera V1.1. The board is 42 × 42 mm; the model places its four PCB supports on a 35 mm square pattern. The product dimensions and camera specifications are in [DFRobot's DFR1154 reference](https://wiki.dfrobot.com/dfr1154/); the mounting pattern is shown in its [dimension drawing](https://dfimg.dfrobot.com/wiki/21147/DFR1154_esp32-s3-ai-camera-module_dimension_v1.pdf).

## Fit and mounting

- The board sits on four screw bosses. Secure it with four M2 × 8 mm screws through the PCB mounting holes.
- The backplate has four 4.5 mm wall-screw holes and two 5.2 × 18 mm slots for cable ties.
- The carrier leaves the camera face open and has generous edge notches for cables, buttons, the card slot, and headers.
- The default camera pitch is 25° down from vertical. Change `tilt_deg` near the top of the SCAD file and render again to adjust the view before printing both mounts.
- Print two copies so both poopy boxes use the same geometry. Align each backplate against a reference edge or template when installing; the mount repeats the angle, while the installation marks repeat its position.

## Print

Open the SCAD file in OpenSCAD. First set `part = "fit_test"`, render with **F6**, and export an STL to check the board outline and hole pitch. Then set `part = "mount"`, render again, and export the mount STL. Print with the wall plate flat on the bed, supports enabled from the build plate for the angled carrier, 4 perimeters, and 25% infill. PETG is a good starting material for the screw and tie slots. Treat the first full mount as a fit check before making the second copy.

The case is an open camera carrier, rather than a sealed enclosure, so the lens view and board connectors stay unobstructed. Keep it mounted out of the rabbits' reach.
