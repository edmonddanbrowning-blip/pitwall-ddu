# 第三方材料与来源 / Third-party notices

Pitwall DDU 是独立玩家项目。软件原创部分沿用 [MIT](MIT.txt)。以下内容保留各自的版权和许可。软件发行包同时包含共用的声明文件，具体适用范围取决于所用组件。

## 固件和预览

- [ESP-IDF 5.4.2](https://github.com/espressif/esp-idf/tree/v5.4.2) 及 Espressif 的 esp_lvgl_port、esp_lcd_touch_gt911、esp_lcd_touch。版本和组件摘要见源项目的 `firmware/dependencies.lock`。随附 [Apache-2.0](firmware/Apache-2.0.txt)、[FreeRTOS](firmware/FreeRTOS.txt)、[TLSF](firmware/TLSF.txt)、[Newlib](firmware/Newlib.txt)、[Mbed TLS](firmware/Mbed-TLS.txt)、[GCC 运行库例外](firmware/GCC-runtime-exception.txt)及其[配套文本](firmware/GPL-3.0.txt)。
- [LVGL 9.2.2](https://github.com/lvgl/lvgl/tree/v9.2.2) 用于板端和浏览器，[MIT 声明](LVGL.txt)。仪表数字包含 Montserrat 位图片段。Copyright 2011 The Montserrat Project Authors，详见 [SIL OFL 1.1](Montserrat.txt)。
- 浏览器 WebAssembly 由 [Zig](web/Zig.txt) 0.13.0 编译。随附 [wasi-libc 说明](web/wasi-LICENSE.txt)、[Apache](web/wasi-LICENSE-APACHE.txt)、[Apache with LLVM exceptions](web/wasi-LICENSE-APACHE-LLVM.txt)、[MIT](web/wasi-LICENSE-MIT.txt)、[cloudlibc](web/cloudlibc.txt) 和 [musl](web/musl.txt) 通知。
- SimHub 的 Windows 预览组件使用相同版本的 Zig、LVGL 和随 Zig 分发的 [MinGW-w64 运行库](windows/MinGW-w64.txt)，分别为 x86 与 x64 构建。
- 板端 RGB 时序、引脚与 CH422G 配置参考[微雪 ESP32-S3-Touch-LCD-7 官方资料](https://www.waveshare.com/wiki/ESP32-S3-Touch-LCD-7)。项目未附带整套原厂示例或原厂板卡数模。

## 赛道与遥测

[赛道库来源及修改记录](tracks/README.md)列出 389 个布局的数据来源、采样方式和清单摘要。SIMRacingApps Server，Copyright (C) 2015 - 2024 Jeffrey Gilliam。保留上游 [Apache License 2.0](tracks/SIMRacingApps-LICENSE.txt) 与 [NOTICE](tracks/SIMRacingApps-NOTICE.txt)。本项目转换了路线坐标和采样密度。离线赛道图册从同一份数据渲染。

行驶和进站回放是项目提供的斯帕示例，仅保存仪表使用的数值和匿名车手代号 `DRIVER`。板载斯帕演示轨迹单独保存在源文件 `shared/telemetry/spa_trace.inc` 中。展示用车手和比赛为模拟数据。未随包分发游戏、SimHub 运行环境、用户原始遥测、用户本机地图或 iRacing 官网地图图层。

## 另行安装的工具与参考

- [SimHub](https://www.simhubdash.com/) 是独立软件。插件构建从用户安装目录引用所需程序集。请按相应软件的许可获取和使用。
- 可选独立管理器使用 [pyirsdk](https://github.com/kutu/pyirsdk)、[pySerial](https://pyserial.readthedocs.io/) 和 [PyYAML](https://pyyaml.org/)，由用户在虚拟环境中安装。CAD 重建工具 CadQuery、Open CASCADE、trimesh、ezdxf、CairoSVG、pypdf 与 Blender 也需另行安装。
- 底座接口和位置参数来自项目原有的测量记录。`MagSafe_Phone_Holder2.stl` 仅作为孔距与安装高度参考。板卡 STEP 用于局部干涉复核。上述第三方参考原件和私人照片均未包含在项目中。
- Pitwall 的图形标识由项目脚本生成。车队、汽车品牌、Waveshare、Fanatec、SimHub、iRacing 和各赛道名称及商标归相应权利人所有，仅用于描述适配对象和配色。相关权利人未为本项目背书。
