# Bunnycam ESP32 camera enclosure

`esp32_s3_ai_cam_v1_1_enclosure.scad` models a closed case and adjustable wall bracket for the DFRobot DFR1154 ESP32-S3 AI Camera V1.1. The board is 42 × 42 mm with a 35 mm mounting-hole pattern. See [DFRobot's reference](https://wiki.dfrobot.com/dfr1154/) and [dimension drawing](https://dfimg.dfrobot.com/wiki/21147/DFR1154_esp32-s3-ai-camera-module_dimension_v1.pdf).

## Choose a mount

| Adjustable bracket | Fixed bracket |
| --- | --- |
| ![Adjustable bracket and camera enclosure](images/adjustable-mount.png) | ![Fixed downward camera mount](images/fixed-down-mount.png) |
| Five indexed positions from 0° to 40° in 10° steps. | A compact bracket for a repeatable 20° downward view. |

Both brackets use the same rear housing and front cover. Start with the fit gauge to check your board before printing the full enclosure.

[Printable STL files](stl/) · [OpenSCAD source](esp32_s3_ai_cam_v1_1_enclosure.scad)

## Parts and angle adjustment

- `rear`: board housing with indexed hinge sectors.
- `cover`: screw-on front cover with a flared camera opening.
- `bracket`: wall plate, hinge supports, and flexible detent tabs.
- `fixed_bracket`: wall plate with rigid locating pins and screw locks for a fixed 20° downward angle.
- `fit_test`: board outline and hole-pitch gauge.
- `preview`: assembled adjustable case and bracket. Set `angle_deg` to 0, 10, 20, 30, or 40 degrees.
- `fixed_preview`: assembled fixed-downward wall mount.

The spring tabs click into the case's indexed sectors at five repeatable angles. Each side has two mechanical attachment points: an M4 pivot screw and an M3 angle-lock screw through the selected indexed hole. The M4 screws with washers thread into captive M4 nuts in the case ears; the M3 × 14 mm lock screws use washers and nuts on the inner side of the ears. To change the angle, loosen the M3 locks and M4 pivots slightly, rotate the case until the detents seat at the desired click, then retighten all four screws. The wall plate uses four 4.5 mm screws. The case uses four M2 × 14 mm board screws and four M2.5 × 6 mm cover screws.

The hinge ears meet the bracket cheeks flush in the assembled model; the pivot screws clamp these faces together. The adjustable bracket's 30 mm wall offset leaves a tapered gap behind the case so it can sweep through its full angle range. The fixed bracket uses a 20 mm offset to bring the case closer to the wall.

For a fixed installation, print `fixed_bracket` and assemble it with the rear case. The rigid locators seat the 20° detents; the M3 lock screws provide the second attachment point on each side and prevent rotation. The default is 20° downward. To choose another fixed angle, change `fixed_angle` in the SCAD file and regenerate both parts together. Use the same M4 pivot screws and M3 lock screws as on the adjustable version.

The case is closed except for the camera aperture and one USB-C opening. Set `usb_side` to `"north"`, `"south"`, `"east"`, or `"west"` to put that opening on the board edge where the USB-C connector sits. Orient the board accordingly before assembly. Buttons and microSD are enclosed.

## Enclosure and fasteners

![Rear enclosure showing the board mounts, USB-C opening, and hinge ears](images/enclosure-rear.png)

| Location | Hardware |
| --- | --- |
| Wall plate | Four 4.5 mm screws |
| Board | Four M2 × 14 mm screws |
| Front cover | Four M2.5 × 6 mm screws |
| Pivots | Two M4 screws, washers, and captive nuts |
| Angle locks | Two M3 × 14 mm screws, washers, and nuts |

## Export and print

In OpenSCAD, set `part` to `"fit_test"`, `"rear"`, `"cover"`, `"bracket"`, or `"fixed_bracket"`, render with F6, and export each as STL. CLI commands:

```sh
openscad -o hardware/stl/esp32_s3_ai_cam_v1_1_fit_test.stl -D 'part="fit_test"' hardware/esp32_s3_ai_cam_v1_1_enclosure.scad
openscad -o hardware/stl/esp32_s3_ai_cam_v1_1_rear_case_mount.stl -D 'part="rear"' hardware/esp32_s3_ai_cam_v1_1_enclosure.scad
openscad -o hardware/stl/esp32_s3_ai_cam_v1_1_front_cover.stl -D 'part="cover"' hardware/esp32_s3_ai_cam_v1_1_enclosure.scad
openscad -o hardware/stl/esp32_s3_ai_cam_v1_1_wall_bracket.stl -D 'part="bracket"' hardware/esp32_s3_ai_cam_v1_1_enclosure.scad
openscad -o hardware/stl/esp32_s3_ai_cam_v1_1_fixed_down_bracket.stl -D 'part="fixed_bracket"' hardware/esp32_s3_ai_cam_v1_1_enclosure.scad
```

Print the fit gauge before the full case. Print the rear housing with its flat back on the bed, cover flat, and wall bracket with its wall plate flat on the bed. PETG, four perimeters, and 25% infill are starting points; the adjustable bracket's detent tabs need some flex, so avoid brittle material. Check the lens clearance, USB connector position, and detent engagement on one assembled prototype before printing the second camera's set.
