# 共用仪表与遥测

板端、网页和插件总览共用一套显示代码。更改驾驶布局时，从 [race_ui.c](display/race_ui.c) 开始。三页共用头部、转速灯、驾驶数据与两排轮胎，右侧切换区起点为 (544, 106)，尺寸为 256 × 235 像素。

| 目录 | 职责 |
|---|---|
| [display](display/) | LVGL 对象、配色、触控翻页与双缓冲缓存 |
| [telemetry](telemetry/) | [遥测帧](telemetry/race_packet.h)、车辆模型、赛道分块及车手排序 |
| [themes](themes/) | [主题表](themes/themes.json) 和 [RGB565 图形生成器](themes/liveries.py) |
| [tracks](tracks/) | 公开的 iRacing 离线路线，详见[来源与处理过程](../licenses/tracks/README.md) |
| [samples](samples/) | 斯帕行驶和进站示例，共 2,599 帧，仅保留匿名代号 |
| [tests](tests/) | 无需设备的 C 模型和协议测试 |

## 一帧数据如何到达屏幕

1. [SimHub 映射器](../apps/simhub/src/TelemetryMapper.cs)或[独立管理器](../apps/manager/src/telemetry.py)将可用数据编码为 ASCII 帧。不可用的单个通道写作 `?`。
2. [race_packet.c](telemetry/race_packet.c) 验证并解析 `RACE` 和 `REPLAY` 帧。地图独立使用 `MAP1` 分块传输，收到完整布局后才切换路线。
3. [race_ui.c](display/race_ui.c) 更新 LVGL 画面。[ESP32-S3](../firmware/main/)、[浏览器](../apps/simulator/src/browser.c)和 [SimHub 预览](../apps/simhub/native/dashboard.c)分别将画面交给屏幕、Canvas 和 WPF。预览仅接收数据，翻页动作由宿主处理。

改动布局、配色或协议后，按[构建与测试](../docs/BUILD.md)重建受影响的端和预览图。原始游戏日志、个人路线缓存和第三方商标图形请留在仓库之外。
