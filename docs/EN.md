# Pitwall DDU

[中文首页](../README.md) · [Build instructions](BUILD.md) · [Print guide](../hardware/print/Pitwall-DDU-3D-Print-v0.29.pdf) · [Hardware files](../hardware/README.md) · [Validation](VALIDATION.md)

A 7-inch sim racing display for the **Waveshare ESP32-S3-Touch-LCD-7 N16R8**, with a SimHub plugin, a standalone iRacing manager, a browser simulator and a printable enclosure for the Fanatec GT DD Pro. The board uses an 800 × 480 ST7262 RGB panel and GT911 touch. Check your exact model before flashing. The 7B is outside this target.

![SimHub overview with the full live dashboard and a 20-car simulation](images/simhub-demo.png)

## Getting started

- **Try it offline.** Extract the Desktop package and open `RaceDisplay.html` in a WebAssembly-capable browser. `Circuits.html` displays the offline track gallery. Use the [standalone manager](../apps/manager/README.md) on Windows to read the iRacing SDK.
- **Use SimHub.** Exit SimHub completely. Back up the previous plugin files. Copy `WaveshareRaceDisplay.SimHubPlugin.dll`, `Pitwall.Dashboard.x64.dll`, `Pitwall.Dashboard.x86.dll` and `WaveshareRaceDisplay.lvgl.html` from the SimHub package next to `SimHubWPF.exe`. Restart and enable Pitwall. The [plugin](../apps/simhub/README.md) displays version 2.1.1. Start the simulation to try all three panels.
- **Connect the board.** Follow the [firmware and backup guide](../firmware/README.md). Existing `2.1.0-pitwall` firmware already works with the updated plugin. Connect the native USB port and use one serial sender at a time.

The board, web preview and plugin use the same LVGL scene. Shifting lights, speed, gear and the two rows of tire data stay in place. Swipe or use the arrow controls to switch the right panel between lap timing, driver gaps and track position. A negative gap means the other car is ahead. An `L` denotes whole laps. Missing channels show `--`.

SimHub looks for new local iRacing `.ibt` telemetry and SimHub `.shtl` maps about every five seconds. Matching local data takes precedence over the [389 included iRacing layout IDs](../licenses/tracks/README.md). Availability varies by game, car and session.

## Printing

All six STL files are part of the Git repository and the source ZIP. Extract the whole folder and open [the offline build guide](MAKE.html) (Chinese). To get prebuilt firmware, desktop software and the plugin along with the printable parts, extract `Pitwall-DDU-2.1.1-Complete.zip` and open `START-HERE.html`.

Print one [shell](../hardware/print/stl/01_monolithic_DDU_shell.stl) and one [adapter](../hardware/print/stl/02_base_mount_DDPro.stl) at 100% in millimetres. Start with pages 4–7 of the guide at actual size. Check each 100 mm calibration line, try the [fit gauges](../hardware/print/stl/gauges/) and review the [parts list](../hardware/BOM.csv). The shell needs about 199 mm of usable Z travel.

**Fit prototype only.** The design assumes 192.96 × 110.76 mm glass. A reference drawing gives a height of 107.76 mm. Check the panel, 126.20 × 65.65 mm standoff pattern and 55.65 mm base spacing. Physical fit, strength and vibration resistance remain unverified. External LEDs are a mechanical provision only. Use the [closed outline](../hardware/cad/cut/03_U_diffuser_outline_1mm.dxf) for the optional 1 mm diffuser.

## Licensing

Software and software documentation are [MIT licensed](../licenses/MIT.txt). The [mechanical designs and physical parts](../hardware/LICENSE.md) are for non-commercial use only. Sales, paid fabrication, commercial services and promotional use require separate written permission. See the [license scope](../LICENSE) and [third-party notices](../licenses/README.md). This is an independent community project.
