# Pitwall DDU

[中文首页](../README.md) · [Print guide](../hardware/Pitwall-DDU-3D-Print-v0.29.pdf) · [Mechanical files](../hardware/README.md) · [Build](BUILD.md)

A 7-inch telemetry display for the **Waveshare ESP32-S3-Touch-LCD-7 N16R8**, with a SimHub plugin, standalone iRacing bridge, browser simulator and a printable enclosure for a Fanatec GT DD Pro base. The firmware targets the 800 × 480 ST7262 RGB panel with GT911 touch. Check the exact board model before flashing. The 7B is outside this target.

![Simulated race](../SimHub/assets/positions.png)

Swipe to switch between timing, driver gaps and track positions on the right. Gear, speed, shift lights and front/rear tyre rows stay in place. The data available from a live session depends on the game, car and session. A missing value appears as `--`.

## Try it

- **Desktop**. Extract the Desktop release and open `RaceDisplay.html` locally. It includes two anonymized recordings and simulated races. No device or Python installation is needed for this preview. Open `verification/Circuits.html` for the offline track gallery.
- **SimHub**. Close SimHub and back up any previous plugin. Copy `WaveshareRaceDisplay.SimHubPlugin.dll` and `WaveshareRaceDisplay.lvgl.html` into the SimHub installation directory. Enable Pitwall, select the native USB serial port under 设备设置 and open 仪表主题 to select one of ten palettes. Keep only one serial client connected.
- **Maps**. When a matching route is available, the plugin uses local iRacing or SimHub records. It periodically checks for new files. The public library contains [389 layout IDs](../assets/iracing/SOURCES.md). Local telemetry, add-on maps and user settings are excluded.
- **Firmware**. Check the model, flash capacity and backup procedure in [the firmware guide](FLASH.md). The app version is `2.1.0-pitwall`. Source archives contain source and CAD files. Prebuilt binaries are separate release assets.

## Make the case

Print one [shell](../hardware/stl/01_monolithic_DDU_shell.stl) and one [adapter](../hardware/stl/02_base_mount_DDPro.stl) in millimetres at 100%. First print pages 4–7 of the guide at actual size. Confirm each 100 mm reference line with a ruler, check the [fit gauges](../hardware/stl/gauges/) and read the [parts list](../hardware/BOM.csv). The shell's print orientation needs about 199 mm of usable Z travel.

**Fit prototype only.** The design assumes 192.96 × 110.76 mm glass. A reference drawing gives a height of 107.76 mm. Measure your panel, 126.20 × 65.65 mm standoff pattern and 55.65 mm base hole spacing before making full parts. Physical fit, strength and vibration resistance are unverified. External LEDs are a mechanical provision only. Use the [closed outline](../hardware/cut/03_U_diffuser_outline_1mm.dxf) for the optional 1 mm diffuser. The A3 sheets show multiple views.

[Software MIT](../LICENSES/MIT.txt) · [Mechanical designs and physical parts are for non-commercial use only](../hardware/LICENSE.md) · [Third-party credits](../THIRD_PARTY.md). Paid fabrication, commercial use, sales and bundling require separate written permission. Independent community project.
