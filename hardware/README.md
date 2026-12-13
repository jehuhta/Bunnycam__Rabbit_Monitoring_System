# Bunnycam ESP32 camera enclosure

`esp32_s3_ai_cam_v1_1_enclosure.scad` is a two-part closed enclosure and fixed-angle wall mount for the DFRobot DFR1154 ESP32-S3 AI Camera V1.1. The board is 42 × 42 mm with a 35 mm mounting-hole pattern. See [DFRobot's reference](https://wiki.dfrobot.com/dfr1154/) and [dimension drawing](https://dfimg.dfrobot.com/wiki/21147/DFR1154_esp32-s3-ai-camera-module_dimension_v1.pdf).

## Parts

- `rear`: housing, board standoffs, mounting flange, and cable/card access windows on all four sides.
- `cover`: screw-on front cover with a flared camera opening for the wide-angle lens.
- `fit_test`: small board outline and hole-pitch gauge to print before the full case.
- `preview`: assembled view in OpenSCAD.

The camera board mounts lens-side toward the cover using four M2 × 16 mm screws. Four M2.5 × 8 mm screws hold the cover to its corner bosses. The rear flange has four 4.5 mm wall-screw holes and two cable-tie slots. The default pitch is 25°; change `tilt_deg` to set the camera angle before printing both units.

## Export and print

In OpenSCAD, set `part` to `"fit_test"`, `"rear"`, or `"cover"`, render with F6, and export each as STL. The CLI can also render each part:

```sh
openscad -o hardware/stl/esp32_s3_ai_cam_v1_1_fit_test.stl -D 'part="fit_test"' hardware/esp32_s3_ai_cam_v1_1_enclosure.scad
openscad -o hardware/stl/esp32_s3_ai_cam_v1_1_rear_case_mount.stl -D 'part="rear"' hardware/esp32_s3_ai_cam_v1_1_enclosure.scad
openscad -o hardware/stl/esp32_s3_ai_cam_v1_1_front_cover.stl -D 'part="cover"' hardware/esp32_s3_ai_cam_v1_1_enclosure.scad
```

Print the fit gauge first. Print the rear housing with its mounting flange flat on the bed and the open side facing up; print the cover flat. PETG, four perimeters, and 25% infill are a reasonable starting point. The lens protrusion and connector placement should be checked against the actual board before making both final copies; adjust the case height or lens aperture if the lens touches the cover or the field of view is clipped.
