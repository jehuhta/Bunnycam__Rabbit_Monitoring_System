# Camera color comparison

Use the calibration build for one camera and leave the other collecting as usual. The build uses the same camera clock, frame size, JPEG quality, and Wi-Fi settings as the regular capture sketch. It drives the DFR1154 onboard IR illuminator (GPIO47) low during the comparison. The visible status LED is off while taking comparison frames.

- Box 1 build: `dfr1154_color_calibration`
- Box 2 build: `dfr1154_cam2_color_calibration`
- Leave the camera and a matte gray card in fixed positions. Use the same USB supply throughout.
- After Wi-Fi connects, the camera waits 120 seconds. Leave the room lights on during this wait. When the status LED goes off, the camera takes three alternating pairs tagged `cal_lit_sat0` and `cal_lit_sat_m2`.
- When the status LED comes back on after the lit capture, turn the room lights off. The camera waits 90 seconds, then takes three dark pairs tagged `cal_dark_sat0` and `cal_dark_sat_m2`.
- The LED comes back on and normal `sample` uploads resume. The comparison runs once after each reboot of this firmware.
- Compare multiple frames within each phase. If the test still shows tint or bands, repeat on a known-good 5 V USB supply before changing the sensor clock.

DFRobot specifies 5 V at the USB-C input, and its timed-photo example uses the same 20 MHz XCLK as this sketch. Those are nominal settings. This comparison does not measure the USB supply under load or the clock at the sensor. See the [board documentation](https://wiki.dfrobot.com/dfr1154/) and [DFRobot timed-photo example](https://wiki.dfrobot.com.cn/SKU_DFR1154_Application_Example).
